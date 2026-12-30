"""Power-on of two independently linked ARM programs in one address space.

No redirection of firmware calls. Supply virtual hardware through memory
mapped ports, raise real ARM exceptions and observe the resulting pixels.
"""
import json
import os
import struct
import subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM,UC_MEM_WRITE,UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0,UC_ARM_REG_R12,UC_ARM_REG_LR,UC_ARM_REG_SP,
    UC_ARM_REG_PC,UC_ARM_REG_CPSR,UC_ARM_REG_SPSR)
from virtual_panel import Panel,GPIO,DC,CS
from virtual_panel_id import Identity
from board_samples import board
from virtual_sensor import SensorWire,B
from virtual_nor import Flash
from virtual_handoff import handoff, Watchdog
from virtual_tick import TickPort
from virtual_clock import connect
from virtual_capture import Receiver, LO, HI, START, LENGTH, AT_REST

APP=0x40000
POCKET=0x500000
PM=0xd0000068
stage=Path("build/stage.code").read_bytes()
system=Path("build/system.code").read_bytes()
def symbols(name):
    nm=os.getenv('CROSS','arm-none-eabi-')+'nm'
    data=subprocess.check_output([nm,'build/'+name+'.elf'],text=True)
    return {p[2]:int(p[0],16) for p in (line.split() for line in data.splitlines()) if len(p)==3}
boot=symbols('stage')
app=symbols('system')
assert boot['reset']==0 and app['application_entry']==APP and app['__image_end']==APP+len(system)
assert len(stage)<0x30000 and app['__bss_end']<=POCKET
signed=subprocess.check_output(['python3','tests/machine/sign.py'])
assert len(signed)==544
public=signed[:32]
buttons=json.loads(Path("diagnostics/observed/buttons-9109.json").read_text())["samples"]
idle,up,down,play,shutter=buttons[0],*buttons[1::2]
assert [s[4] for s in (idle,up,down,play,shutter)]==[0,4,8,16,2]

def prepared(fault):
    # No extra fake peripheral. This copy is ephemeral. On disk, the
    # program has no board assignment and cannot even reach the timer.
    at=boot["provision"]
    assert 60 < at <= len(stage)-44 and stage[at:at+44]==b'\xff'*4+bytes(40)
    if fault=="missing":return stage
    key=bytes(32) if fault=="empty" else b'\xff'*32 if fault=="erased" else public
    panel=0x9107 if fault=="profile" else 0x9109
    record=struct.pack("<I4H",0x31564d48,0xface,0x140a,panel,2048)+key
    return stage[:at]+record+stage[at+44:]


def word(value):
    return struct.pack("<I",value)
def at(cpu,address):
    return int.from_bytes(cpu.mem_read(address,4),"little")
def bank(memory,b,build,marks=3):
    header=signed[32+(build-1)*256:32+build*256]
    start=0x40000+0x80000*b
    memory[start:start+256]=header
    for i,tag in enumerate([b'HMPR',b'HMTR',b'HMOK'][:marks]):
        offset=start+(i+1)*256
        memory[offset:offset+72]=tag+word(build)+header[128:192]
    memory[start+4096:start+4096+len(system)]=system
def scene():
    # Smooth RGB bands encoded as packed BGGR10. All 1280x720 samples
    # are generated here. No recorded camera images enter the test.
    raw=bytearray()
    for y in range(720):
        row=bytearray()
        for x in range(0,1280,32):
            a=90+x//2
            g=60+y*4//5
            v=(a,g) if not y%2 else (g,720-a//2)
            pair=v[0]+(v[1]<<10)
            row.extend((pair+(pair<<20)).to_bytes(5,'little')*8)
        raw.extend(row)
    assert len(raw)==1152000
    return bytes(raw)
raw=scene()

class SharedPanel(Panel):
    def identify(self, fault):
        pins=board['snapshots'][-1]["gpio"]
        self.word(CS+8,pins[3][3])
        self.word(DC+8,pins[1][3])
        ids={"panel":[0x9107]*3, "different-maker":[0x5a9109]*3,
             "unstable-panel":[0x9109,0x9109,0x9107]}
        self.reader=Identity(self.cpu,ids.get(fault,[0x9109]*3))
    def io(self,cpu,access,addr,size,value,ctx):
        r=self.reader
        if addr in (DC,DC+4,DC+8,CS,CS+4,CS+8,CS-4) and (
            r.finished<3 or r.reg!=r.original or addr==CS+8):
            return r.io(cpu,access,addr,size,value,ctx)
        # The display and the sensor share a bank. Check pin isolation
        # on every transition instead of suppressing all GPIO assertions.
        if addr in (GPIO,GPIO+64,B,B+12):
            if addr!=B+12:assert access!=UC_MEM_WRITE
            return
        if addr==DC and access==UC_MEM_WRITE and (value^self.pin[DC])&~6==0:
            assert not self.selected
            self.pin[DC]=value
            return
        if addr==DC+4 and access==UC_MEM_WRITE:
            assert not self.selected
            return
        super().io(cpu,access,addr,size,value,ctx)

class SharedWire(SensorWire):
    def handle(self,cpu,access,addr,size,val,ctx):
        if addr==DC and access==UC_MEM_WRITE and (val^self.reg[DC])&16:
            assert self.transaction is None and (val^self.reg[DC])==16
            self.reg[DC]=val
            return
        super().handle(cpu,access,addr,size,val,ctx)

class BootFlash(Flash):
    def timer(self,*args):self.port.timer(*args)
    def submit(self,command):
        super().submit(command)
        page={"unstable":0x41000,"reload":0xc1000}.get(self.fail)
        if page and command&255==3 and self.pages[-1]==page and self.pages.count(page)==2:
            # The first inspection succeeded. Damage only the copy to RAM.
            self.pending=bytes([self.pending[0]^1])+self.pending[1:]

class Machine:
    def __init__(self,fault=""):
        self.fault=fault
        c=self.cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        c.mem_map(0,0x800000)
        # Expose uninitialized BSS, dependence on a preinstalled app,
        # missing stacks, bad loads and writes beside the program.
        c.mem_write(0,b'\xa5'*0x800000)
        c.mem_write(POCKET,b'\xff'*0x80000)
        self.capture=Receiver(c,raw)
        c.mem_map(PM&~4095,4096)
        c.reg_write(UC_ARM_REG_CPSR,0xd3)
        self.watchdog=Watchdog(c,fault)
        self.rtc=connect(c)
        self.panel=SharedPanel(c)
        contents=bytearray(b'\xff'*0x200000)
        bank(contents,0,1)
        if fault=="signature":contents[0x40000+192]^=1
        if fault=="torn":contents[0x40000+768+18]^=1
        if fault=="program":contents[0x41000+len(system)-1]^=1
        if fault=="fallback":bank(contents,1,2,2)
        if fault=="reload":bank(contents,1,2,3)
        self.entry=handoff(c,contents,prepared(fault),fault in ("reload","program","wide"))
        self.guard=bytes(c.mem_read(0x30000,128))
        self.untouched=bytes(c.mem_read(APP,64))
        self.flash=BootFlash(c,contents,"other" if fault=="memory" else fault)
        self.flash.port=self.port=TickPort(c,self.flash,fault)
        self.sensor=SharedWire(c,sp=fault!="sensor",ov=fault=="sensor",shared=True,shared_timer=True)
        self.panel.identify(fault)
        self.levels(idle)
        # Reusing a translated loop with different emu_start end addresses
        # can skip an instruction boundary. Stop at a precise instruction.
        c.hook_add(UC_HOOK_CODE,self.boundary,None,app['wait_tick'],app['wait_tick']+4)
        c.hook_add(UC_HOOK_CODE,lambda cpu,*_:cpu.emu_stop(),None,app['stopped'],app['stopped'])
    def boundary(self,c,addr,size,ctx):
        if addr==self.end:c.emu_stop()
    def levels(self,sample):
        _,lo,hi,power,_=sample
        c=self.cpu
        c.mem_write(GPIO,word(lo))
        c.mem_write(GPIO+64,word(hi))
        c.mem_write(PM,word(power))
    def run(self,pc,end,timeout=30000000):
        c=self.cpu
        self.end=end
        c.emu_start(pc,boot["exception"],timeout=timeout)
        actual=c.reg_read(UC_ARM_REG_PC)
        assert actual==end,(self.fault,hex(actual),hex(end),at(c,boot['boot_result']),len(self.flash.pages))
    def start(self):
        bad=self.fault not in ("","fallback","reload","wide")
        c=self.cpu
        self.run(self.entry,boot["exception"] if bad else app["wait_tick"])
        self.panel.reader.verify()
        status=at(c,boot["boot_result"])
        if self.fault=="unstable":
            assert status==6 and c.mem_read(APP,0x7f000)==bytes(0x7f000)
            assert not self.panel.wire
            return
        if bad:
            assert status==(1 if self.fault in ("missing","empty","erased","profile","panel","different-maker","unstable-panel","memory","sensor","selector","timer-occupied","routing","frozen","no-flag","watchdog-off") else 11),status
            assert c.mem_read(APP,64)==self.untouched and not self.panel.wire
            if self.fault in ('missing','empty','erased','profile','selector','watchdog-off'):
                assert not self.watchdog.refreshes and not self.flash.ops
            if self.fault in ("missing","empty","erased","profile","selector","timer-occupied","watchdog-off"):assert not self.port.writes
            if self.fault in ("panel","different-maker","unstable-panel"):
                assert self.panel.reader.finished==3 and not self.flash.ops and not self.sensor.records
            if self.fault in ("selector","timer-occupied","routing","frozen","no-flag"):
                assert not self.flash.ops and self.port.deadline is None
            return
        if self.fault=="reload":
            assert self.flash.pages.count(0xc1000)==2 and self.flash.pages.count(0x41000)>=2
        assert status==0 and at(c,boot['irq_target'])==app["tick"]
        assert c.mem_read(APP,len(system))==system
        assert c.reg_read(UC_ARM_REG_CPSR)&255==0x53
        assert c.reg_read(UC_ARM_REG_SP)%8==0 and c.reg_read(UC_ARM_REG_SP)>0x7e0000
        assert c.mem_read(0x30000,128)==self.guard
        assert self.watchdog.refreshes>3 and self.panel.reader.finished==3
        assert self.capture.produced==1 and self.capture.config==AT_REST
        assert bytes(c.mem_read(START,LENGTH))==raw
        assert self.port.ack==0 and self.port.deadline is not None
        self.count=0
        assert self.panel.wire[:5]==[(False,b'\x3a'), (True,b'\x05'), (False,b'\x36'),
                                     (True,b'\xd8'), (False,b'\x11')]
        assert self.panel.wire[11:12]==[(False,b'\x29')]
        del self.panel.wire[11]
        del self.panel.wire[:5]
        state=self.check()
        assert state[2]==1 and state[6]==0x140a and state[8:10]==(2026,1),state
    def check(self):
        c=self.cpu
        record=struct.unpack('<11I',c.mem_read(app['observed'],44))
        assert record[0]==self.count and not self.rtc[0]
        if self.panel.wire:
            assert not len(self.panel.wire)%6
            pixels=struct.unpack('<12800H',c.mem_read(record[-1],25600))
            column=[pixels[y*160+159-x] for x in range(160) for y in range(80)]
            self.panel.wire=self.panel.wire[-6:]
            self.panel.check(struct.pack('>12800H',*column))
            self.panel.wire.clear()
        assert self.panel.pin==self.panel.previous
        return record
    def tick(self):
        c=self.cpu
        # ARM exception entry banks r13/r14, saves CPSR in SPSR_irq,
        # arranges LR_irq and enters the vector with I set. The ARM image
        # itself must save remaining registers and return to the right PC.
        pc=app["wait_tick"]+4
        self.run(pc-4,pc)
        before=c.reg_read(UC_ARM_REG_CPSR)
        assert before&255==0x53
        registers=list(range(UC_ARM_REG_R0,UC_ARM_REG_R12+1))+[UC_ARM_REG_SP,UC_ARM_REG_LR]
        saved=[c.reg_read(i) for i in registers]
        c.reg_write(UC_ARM_REG_CPSR,(before&~255)|0xd2)
        assert c.reg_read(UC_ARM_REG_SP)==boot["__irq_top"]
        c.reg_write(UC_ARM_REG_SPSR,before)
        c.reg_write(UC_ARM_REG_LR,pc+4)
        self.port.advance()
        self.count+=1
        self.run(0x18,pc)
        assert c.reg_read(UC_ARM_REG_CPSR)==before
        assert at(c,app["observed"])==self.count-1
        changed=[(i,x,c.reg_read(i)) for i,x in zip(registers,saved) if x!=c.reg_read(i)]
        if self.port.fault in ("spurious","sticky"):
            assert not changed and self.port.ack==self.count-1
            assert self.port.mask[0x38] and at(c,app['ticks'])==self.count-1
            self.port.fast_skip=32
            self.run(pc,app["stopped"])
            return
        assert not changed and self.port.ack==self.count,(self.count,changed,self.port.ack)
        before=self.watchdog.refreshes
        if self.watchdog.mode!=0x8005:
            self.run(pc,app["stopped"])
            assert self.port.mask[0x38] and self.watchdog.refreshes==before
            return
        self.run(pc,app["wait_tick"])
        assert self.watchdog.refreshes==before+(self.count%10==0)
        return self.check()
    def photo(self):
        c=self.cpu
        assert c.mem_read(POCKET,4)==b'HMP1' and c.mem_read(POCKET+20,1)==b'\0'
        n=at(c,POCKET+8)
        assert 128<n<0x40000-256
        image=bytes(c.mem_read(POCKET+256,n))
        assert image[:2]==b'\xff\xd8' and image[-2:]==b'\xff\xd9'
        return image

def exercise():
    m=Machine()
    m.start()
    changes={s[0]:s for s in buttons}
    expected={100:(1,0),700:(2,0),3980:(2,0),4010:(2,2),5460:(2,0),6950:(3,0)}
    snapshots=[]
    for ms in range(10,8201,10):
        if ms in changes:m.levels(changes[ms])
        state=m.tick()
        mode,option,photos,shots,sensor,frame=state[2:8]
        assert sensor==0x140a and abs(state[1]-ms)<15
        if ms in expected:assert (mode,option)==expected[ms],(ms,state)
        if ms<8020:assert photos==shots==0,(ms,state)
        if ms in (120,900,4090,7260):
            snapshots.append(bytes(m.cpu.mem_read(state[-1],25600)))
    assert (mode,photos,shots,frame)==(3,1,1,2)
    assert m.capture.produced==2 and m.capture.config==AT_REST
    assert m.cpu.mem_read(LO-32,32)==m.cpu.mem_read(HI,32)==b'\xa5'*32
    photo=m.photo()
    for _ in range(14):m.levels(play);m.tick()
    m.levels(idle)
    for _ in range(6):state=m.tick()
    assert state[2:6]==(6,0,1,1)
    assert m.photo()==photo
    snapshots.append(bytes(m.cpu.mem_read(state[-1],25600)))
    assert m.cpu.mem_read(0x3e000,64)==b'\xa5'*64
    assert m.cpu.mem_read(0x7e0000,64)==b'\xa5'*64
    frames=m.panel.total-6  # exclude setup, wake and display-on
    assert frames%25611==0 and frames>=5*25611
    subprocess.run(['python3','tests/machine/verify.py'],input=b''.join(snapshots)+photo,check=True)
    print("PASS  reset at 0, authenticated ARM launch, 840 IRQ returns, timed button replay, two sensor transfers, one photo, playback")
    # After a good capture, feed a damaged frame. No stale JPEG, no slot
    # erased, no unsafe reuse when the shutter is pressed a second time.
    saved=bytes(m.cpu.mem_read(POCKET,0x80000))
    def press(key):
        m.levels(key)
        for _ in range(8): m.tick()
        m.levels(idle)
        for _ in range(6): result=m.tick()
        return result
    assert press(play)[2]==3
    m.capture.fault="gap"
    for _ in range(2):
        assert press(shutter)[2:6]==(2,0,1,1)
        assert m.capture.produced==3
        assert bytes(m.cpu.mem_read(POCKET,0x80000))==saved
    assert press(play)[2:6]==(6,0,1,1)
    assert press(play)[2:6]==(2,0,1,1)
    print("PASS  No stale photo after partial receive, no reuse of unsafe memory and unchanged saved files")
    m.port.fault="sticky"
    m.tick()
    assert bytes(m.cpu.mem_read(POCKET,0x80000))==saved
exercise()
for fault in ("selector","timer-occupied","routing","frozen","no-flag","watchdog-off"):
    Machine(fault).start()
for fault in ("spurious","lost"):
    m=Machine()
    m.start()
    m.port.fault=fault
    if fault=="spurious":m.tick()
    else:
        m.port.fast_skip=32
        m.run(app["wait_tick"],app["stopped"])
    assert m.port.mask[0x38] and m.port.ack==0
    assert m.cpu.mem_read(POCKET,0x80000)==b'\xff'*0x80000
print("PASS  Timer setup, occupied and frozen counters, wrong clock, masking, missing, spurious and stuck interrupt")
m=Machine("wide")
m.start()
for _ in range(9):m.tick()
m.watchdog.change(m.cpu)
m.tick()
print("PASS  Short and extended loads, reset at 0 and 60, progress-based watchdog, no refresh after mode mismatch")
for fault in ("missing","empty","erased","profile","panel","different-maker","unstable-panel","memory","sensor","signature","program","unstable","torn","fallback","reload"):
    Machine(fault).start()
print("PASS  Self-contained first stage, unprovisioned, empty or erased test profile stops before hardware access")
print("PASS  wrong, changed or matching-low-byte panel, wrong flash and sensor, malformed signature, damaged image, read instability, torn health marker, fallback after failed trial or bad RAM copy")
