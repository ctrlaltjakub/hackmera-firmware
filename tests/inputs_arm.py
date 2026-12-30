"""Replay all button combinations and bound analogue conversion failures."""
import os,struct,subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM,UC_HOOK_MEM_WRITE,UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2

def word(x):
    return struct.pack('<I',x)
nm=os.getenv('CROSS','arm-none-eabi-')+'nm'
symbols=subprocess.check_output([nm,'build/inputs.elf'],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(' T exercise_arm')),16)
cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
cpu.mem_map(0x10000,0x7f0000)
cpu.mem_write(0x10000,Path('build/inputs.code').read_bytes())
GPIO=0xc0000000
ADC=0xc00d0000
PMU=0xd0000000
writes=[]
def write(_,a,address,length,value,ctx):
    assert address==ADC+4 and length==4
    writes.append(value)
armed=False
def ready(cpu,_,address,length,value,ctx):
    if armed and address==ADC+4 and len(writes)==1:
        cpu.mem_write(ADC+4,word(0x8070))
for page in (GPIO,PMU,ADC):
    cpu.mem_map(page,4096)
    cpu.hook_add(UC_HOOK_MEM_WRITE,write,None,page,page+4095)
cpu.hook_add(UC_HOOK_MEM_READ,ready,None,ADC,ADC+255)

def run(cmd=0,value=0,ms=0):
    cpu.reg_write(UC_ARM_REG_R0,cmd)
    cpu.reg_write(UC_ARM_REG_R1,value)
    cpu.reg_write(UC_ARM_REG_R2,ms)
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    cpu.emu_start(entry,0x7ff000,timeout=3000000,count=2000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    return struct.unpack('<i',word(cpu.reg_read(UC_ARM_REG_R0)))[0]

# Legacy v008 observations. The first and last samples were idle. Independent
# switch decoding and four legacy release events agreed in tap order.
for lo,hi,power,expected in [(28,255,32,0),(12,255,32,4),(20,255,32,8),
                             (24,255,32,16),(28,127,32,2),(28,255,32,0),(28,255,36,32)]:
    cpu.mem_write(GPIO,word(lo))
    cpu.mem_write(GPIO+64,word(hi))
    cpu.mem_write(PMU+104,word(power))
    assert run()==expected

for key in range(64):
    up,down,play=bool(key&4),bool(key&8),bool(key&16)
    cpu.mem_write(GPIO,word(0xffff-(up<<4)-(down<<3)-(play<<2)))
    cpu.mem_write(GPIO+64,word(0xffff-(bool(key&2)<<7)))
    cpu.mem_write(PMU+104,word(0xfffa+(key&1)+(bool(key&32)<<2)))
    assert run()==key
assert not writes
for ctrl,channel,owned in [(0,1,1),(0x8000,0,1),(0x8000,1,0),(0x8000,1,1),(0x8000,0x8000,1)]:
    cpu.mem_write(ADC,word(ctrl))
    cpu.mem_write(ADC+4,word(channel))
    cpu.mem_write(ADC+24,word(int(channel!=0)))
    assert run(1,owned)==-1 and not writes
cpu.mem_write(ADC+4,word(0))
assert run(1,1)==-1 and writes==[0x70]
armed=True
for raw in [0x10000,0x8abc,0xa2ef,0xffff]:
    writes.clear()
    cpu.mem_write(ADC+4,word(0))
    cpu.mem_write(ADC+8,word(raw))
    assert run(1,1)==(raw>>4 if raw<=65535 else -1) and writes==[0x70,0x8070]
for i in range(4):
    assert run(2,2700,i*240)==(3 if i==3 else 2)
assert run(3,0,721) and not run(3,0,2221)
assert run(2,2150,1020)==0 and not run(3,0,1021)
assert run(2,-1,1024)==-1
for t in range(5): assert run(2,2800,1100+t)==2
assert run(2,4095,1500)==-1
for i in range(4): assert run(2,2650,(0xfffffe00+300*i)&0xffffffff)==(3 if i==3 else 2)
assert run(2,2410,3000)==1
print("PASS  ARM inputs, 64 key/power states, ADC ownership, timeouts, critical and stale readings")
