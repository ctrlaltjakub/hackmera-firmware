"""Execute the GP display driver. Check every data byte against a matrix transpose."""
import os,struct,subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_LR,UC_ARM_REG_SP,UC_ARM_REG_PC
from virtual_panel import Panel, CS, DC, GPIO
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from virtual_panel_id import Identity, pack
from board_samples import board

nm=os.getenv('CROSS','arm-none-eabi-')+'nm'
symbols=subprocess.check_output([nm,'build/display.elf'],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(' T exercise_arm')),16)
binary=Path('build/display.code').read_bytes()

def trial(layout,fault='',status=0):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,binary)
    panel=Panel(cpu,fault)
    rows=[list(range(y*160+1,(y+1)*160+1)) for y in range(80)]
    if layout in (1,4): rows.reverse()
    if layout in (2,4): rows=[row[::-1] for row in rows]
    pixels=[p for line in zip(*rows) for p in line]
    if not layout: pixels[-1]^=1
    cpu.mem_write(0x400000,struct.pack('<12800H',*pixels))
    cpu.reg_write(UC_ARM_REG_R0,0x9107 if fault=="other" else 0x9109)
    cpu.reg_write(UC_ARM_REG_R1,layout)
    cpu.reg_write(UC_ARM_REG_R2,0x400000)
    cpu.reg_write(UC_ARM_REG_R3,int(fault!="notowned"))
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    cpu.emu_start(entry,0x7ff000,timeout=5000000,count=4000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    actual=cpu.reg_read(UC_ARM_REG_R0)
    assert actual==status,(actual,status)
    assert panel.pin==panel.previous
    if not status:
        panel.check(struct.pack('>12800H',*pixels))
    elif isinstance(fault,int):
        assert panel.total==fault and panel.polls==fault+1024 and not panel.selected
    else:
        assert not panel.wire

for orientation in range(1,5): trial(orientation)
trial(0,status=1)
for name in ('notowned','other'): trial(1,name,1)
for name in ('select','input','reset'): trial(1,name,2)
trial(1,'pending',3)
for index in (1,3,11,120,25611): trial(1,index,4)
print("PASS  ARM panel, 4 rotations, all 12800 pixels, stuck SPI, wrong ID, busy bus, reset and GPIO isolation")

def identify(replies, fault="", stop=0, expected=0):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,binary)
    cpu.mem_map(GPIO,4096)
    cpu.mem_map(0xc0020000,4096)
    cpu.mem_write(0xc0020060,pack(0 if fault=="timer" else 0xa061))
    pins=board['snapshots'][-1]['gpio']
    for addr,group in ((CS,3),(DC,1)):
        for i in range(3):
            cpu.mem_write(addr+i*4,pack(pins[group][i+1]))
    for name,address in (("selected",CS),("reset",DC),("input",CS+4),
                         ("drive",CS+8),("control",DC+4),("mode",DC+8)):
        if fault==name:cpu.mem_write(address,pack(0))
    model=Identity(cpu,replies)
    ticks=0xfffd
    def timer(c,access,addr,size,val,_):
        nonlocal ticks
        if not stop or model.writes<stop:ticks=(ticks+1)&65535
        c.mem_write(addr,pack(ticks))
    cpu.hook_add(UC_HOOK_MEM_READ,timer,None,0xc0020070,0xc0020070)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,model.io,None,GPIO,GPIO+255)
    cpu.reg_write(UC_ARM_REG_R1,0xffffffff)
    cpu.reg_write(UC_ARM_REG_R3,int(fault!="owner"))
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    cpu.emu_start(entry,0x7ff000,timeout=5000000,count=2000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    actual=cpu.reg_read(UC_ARM_REG_R0)
    assert actual==expected,(stop,fault,hex(actual),hex(expected))
    model.verify(not stop)
    if fault:assert not model.writes
    if expected:assert model.finished==3
    return model.writes

for reply in (0x9107,0x9109,0x5a9109):
    identify([reply]*3,expected=reply)
for fault in ("owner","timer","reset","selected","input","drive","control","mode"):
    identify([],fault)
for replies in ([0],[0xffffff],[0x9109,0x9107],[0x9109,0x9109,0x5a9109]):
    identify(replies)
for stop in (1,9,17,20,21,24,44,55,63,68,71,81,120,190):
    identify([0x9109]*3, stop=stop)
print("PASS  Three full display IDs, mismatched manufacturer, absent, bus ownership, 14 interrupted transfers and pin restoration")

def wake(fault="", success=False):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,binary)
    panel=Panel(cpu,fault)
    if fault=="routing": panel.word(0xc0090014,0)
    cpu.mem_map(0xc0020000,4096)
    timer=0xc0020060
    elapsed=0
    transactions=[]
    def count(unit,access,addr,size,value,_):
        nonlocal elapsed
        if addr==timer:
            ready=not(fault=="mode" and elapsed>=127500)
            panel.word(addr,0xa061 if ready else 0)
        elif addr==timer+16:
            if fault=="jump":elapsed+=2048
            elif fault!="stuck" and not(fault=="late" and elapsed>=125000):elapsed+=113
            panel.word(addr,(65500+elapsed)&65535)
        else:
            assert addr==0xc0090008
            transactions.append((value,elapsed))
    cpu.hook_add(UC_HOOK_MEM_READ,count,begin=timer,end=timer+16)
    cpu.hook_add(UC_HOOK_MEM_WRITE,count,begin=0xc0090008,end=0xc0090008)
    cpu.reg_write(UC_ARM_REG_R0,0x9107 if fault=="other" else 0x9109)
    cpu.reg_write(UC_ARM_REG_R1,0xfffffffe)
    cpu.reg_write(UC_ARM_REG_R2,0 if fault=="calibration" else 1)
    cpu.reg_write(UC_ARM_REG_R3,int(fault!="notowned"))
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    cpu.emu_start(entry,0x7ff000,timeout=5000000,count=4000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    assert cpu.reg_read(UC_ARM_REG_R0)==success,fault
    assert panel.pin==panel.previous and not panel.selected
    if success:
        assert panel.wire==[(False,b'\x3a'),(True,b'\x05'),(False,b'\x36'),
                            (True,b'\xd8'),(False,b'\x11'),(False,b'\x29')]
        assert transactions[0][1]>=67500 and transactions[-1][1]-transactions[-2][1]>=67500
    elif fault in ("late","mode"):
        assert len(transactions)==5 and transactions[-1][0]==0x11
    elif isinstance(fault,int):
        assert panel.total==len(transactions)==fault
    else:
        assert not transactions

wake(success=True)
for cause in ("other","notowned","calibration","select","reset","input","routing",
              "pending","stuck","late","mode","jump",*range(1,7)):
    wake(cause)
print("PASS  Panel wake, wrapped timer, no calibration, mode change, lost clock and all six interrupted bytes")
