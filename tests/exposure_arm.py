"""Meter through the ARM driver down to each bit of two distinct streaming devices."""
from pathlib import Path
import os,struct,subprocess
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,
                               UC_ARM_REG_LR,UC_ARM_REG_SP,UC_ARM_REG_PC)
from virtual_sensor import SensorWire

sym=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/exposure.elf"],text=True)
entry=int(next(i.split()[0] for i in sym.splitlines() if i.endswith(' T exercise_arm')),16)
binary=Path('build/exposure.code').read_bytes()
STOP,OLD,WAIT,STABLE,MISSED,REJECT,CHANGED=range(7)
MASK=0xffffffff

class Sensor(SensorWire):
    def __init__(self,kind):
        cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        cpu.mem_map(0x10000,0x7f0000)
        cpu.mem_write(0x10000,binary)
        super().__init__(cpu,sp=kind==1,ov=kind==2)
        self.kind=kind
        self.width=kind
        self.address=0x78 if kind==1 else 0x6c
        self.writes=[]
        self.refusal=0
        self.skip=None
        self.modes=None
        assert self('i')==kind
        # The board profile must have established the stream beforehand.
        if kind==1:
            self.modes={0xfd:1,0x0d:16,0x0e:3,0x0f:32,3:0,4:200,0x24:16}
            self.allowed=(3,4,0x24,1)
        else:
            self.modes={0x3503:3,0x3500:0,0x350a:0,0x380e:3,0x380f:32,
                        0x3501:12,0x3502:128,0x350b:16}
            self.allowed=(0x3501,0x3502,0x350a,0x350b)

    def decode(self):
        if self.modes is None:return super().decode()
        tx=self.transaction
        assert tx and self.bits==1 and not self.byte and tx[0]&~1==self.address
        self.records.append(tuple(tx))
        if tx[0]&1:
            assert len(tx)==1 and (self.nack or self.last==1)
        else:
            assert len(tx) in (1+self.width,2+self.width)
            reg=int.from_bytes(tx[1:1+self.width],'big')
            if len(tx)==1+self.width:
                assert reg in self.modes and not self.nack
                self.pointers[tx[0]>>1]=reg
            else:
                index=len(self.writes)%4
                assert reg==self.allowed[index],(self.writes,tx)
                self.writes.append((reg,tx[-1]))
                if not self.nack and self.skip!=reg:
                    if reg==1:assert tx[-1]==1
                    else:self.modes[reg]=tx[-1]
        self.transaction=None
        self.reply=1

    def register(self,device,address):
        if self.modes is None:return super().register(device,address)
        return self.modes[address]

    def refuse(self,tx):
        if self.modes is not None and len(tx)==2+self.width and len(self.writes)+1==self.refusal:
            return True
        return super().refuse(tx)

    def __call__(self,command,frame=0,a=0,b=0):
        cpu=self.cpu
        for reg,val in ((UC_ARM_REG_SP,0x7efff8),(UC_ARM_REG_LR,0x7ff000),
                        (UC_ARM_REG_R0,ord(command)),(UC_ARM_REG_R1,frame&MASK),
                        (UC_ARM_REG_R2,a),(UC_ARM_REG_R3,b)):
            cpu.reg_write(reg,val)
        cpu.emu_start(entry,0x7ff000,timeout=5000000,count=2000000)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
        assert self.transaction is None and self.reg==self.initial
        return cpu.reg_read(UC_ARM_REG_R0)

    @property
    def report(self):
        return struct.unpack('<6I',self.cpu.mem_read(0x400000,24))

    def open(self,frame=10):
        assert self('s',0,self.kind,2)
        assert self('r',frame)==STABLE and self.report[:2]==(200,16)
        assert self('w',frame,5)

def check(kind):
    for fault in range(1,6):
        s=Sensor(kind)
        assert not s('s',fault,kind,2) and s('r',1)==STOP and not s.writes
    s=Sensor(kind)
    assert not s('s',0,3-kind,2)
    assert not s('s',0,kind,0) and not s('s',0,kind,5)
    if kind==1:assert not s('s',0,kind,1)
    for reg in ([0xfd,0x0d,0x0f,0x24] if kind==1 else [0x3503,0x3500,0x350a,0x3502,0x380e,0x350b]):
        s=Sensor(kind)
        s.modes[reg]^=17
        assert not s('s',0,kind,2) and not s.writes
    s=Sensor(kind)
    s.open(MASK-2)
    assert s('r',MASK-2)==OLD and s('r',MASK-3)==OLD
    for target in ((0,16),(793,16),(190,15),(200,129),(401,16),(99,16),(200,16)):
        assert s('a',MASK-2,*target)==REJECT
    assert s('w',4,5) and s('a',MASK-2,208,16)==OLD
    assert s('w',MASK-1,0) and s('a',MASK-2,208,16)==MISSED
    assert not s.writes
    assert s('w',MASK-1,5) and s('a',MASK-2,208,16)==CHANGED
    assert s('a',MASK-2,208,16)==OLD
    assert s('r',MASK-1)==WAIT and s('r',MASK)==WAIT and not any(s.report)
    assert s('r',0)==STABLE and s.report[:2]==(208,16)
    assert len(s.writes)==4
    assert s('a',0,210,16)==OLD
    s('w',0,5)
    s('p',0,0)
    assert s('a',0,210,16)==STOP and len(s.writes)==4
    for closed in [False,True]:
        for n in range(1,5):
            s=Sensor(kind)
            s.open()
            if closed:s('w',10,n)
            else:s.refusal=n
            assert s('a',10,301,17)==STOP
            count=len(s.records)
            assert s('r',17)==STOP and s('a',17,320,18)==STOP
            assert len(s.writes)==n and count==len(s.records)
    s=Sensor(kind)
    s.open()
    s.skip=s.allowed[1]
    assert s('a',10,209,18)==CHANGED and s('r',12)==STOP and not any(s.report)
    for action in ['mode','stale','stalled']:
        s=Sensor(kind)
        s.open()
        if action=='mode':s.modes[0xfd if kind==1 else 0x3503]=0
        if action=='stale':s.modes[4 if kind==1 else 0x3501]^=1
        if action=='stalled':s.fault='stopped'
        assert s('a',10,302,17)==STOP and not s.writes
    print(f"PASS  sensor {kind} timing, ownership, range, rollover, expiry, lost writes, all four refusals and interrupted windows")

def illuminate(kind):
    s=Sensor(kind)
    assert s('s',0,kind,2)
    frame=0
    exposure=(200,16)
    levels=[]
    for brightness in (3,8,600,18,190):
        start=frame
        for _ in range(25):
            rows,gain=exposure
            raw=min(1023,(brightness*rows*gain+1600)//3200)
            pixels=sum(raw<<(10*i) for i in range(4)).to_bytes(5,'little')
            s.cpu.mem_write(0x410000,pixels*230400)
            assert s('m',frame)==STABLE
            y,g,ny,ng,level,change=s.report
            assert (y,g)==exposure and ny*ng<=2*y*g and 2*ny*ng>=y*g
            if not change:
                if brightness==3:
                    # Even at maximum sensitivity this scene cannot reach
                    # middle grey without extra light.
                    assert exposure==(792,128) and raw==95 and level<110
                else:assert 110<=level<=128,(kind,brightness,exposure,raw,level)
                levels.append((brightness,level,(frame-start)//3))
                frame+=1
                break
            assert s('w',frame+1,5) and s('a',frame,ny,ng)==CHANGED
            values=[v for _,v in s.writes[-4:]]
            if kind==1:
                assert values==[ny>>8,ny&255,ng,1]
            else:assert values==[ny>>4,(ny&15)<<4,0,ng]
            assert s('m',frame+2)==WAIT and not any(s.report)
            exposure=ny,ng
            frame+=3
        else:raise AssertionError((brightness,exposure,raw,s.report))
    print(f'PASS  sensor {kind} 10-bit scene, metering, exposure, delayed samples, {len(s.writes)} acknowledged writes, scene/level/changes {levels}')

for candidate in (1,2):
    check(candidate)
    illuminate(candidate)
