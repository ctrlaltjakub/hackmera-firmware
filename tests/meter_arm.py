"""Replay a packed grey sensor frame and count executed ARM instructions."""
import os,struct,subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM,UC_HOOK_BLOCK
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1
symbols=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/meter.elf"],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(' T exercise_arm')),16)
cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
cpu.mem_map(0x10000,0x7f0000)
cpu.mem_write(0x10000,Path("build/meter.code").read_bytes())
grey=190
unit=sum(grey<<(10*i) for i in range(4)).to_bytes(5,'little')
cpu.mem_write(0x300000,unit*230400)
length=0
def count(cpu,address,size,extra):
    global length
    length+=size//4
cpu.hook_add(UC_HOOK_BLOCK,count)
for sample,kind in [(3,"meter"),(0,"quick"),(1,"normal"),(2,"fine")]:
    cpu.reg_write(UC_ARM_REG_R0,0x300000)
    cpu.reg_write(UC_ARM_REG_R1,sample)
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    length=0
    cpu.emu_start(entry,0x7ff000,timeout=20000000,count=70000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    result=cpu.reg_read(UC_ARM_REG_R0)
    if sample==3:
        level=result
        assert 117<=level<=122
    else:
        frame=cpu.mem_read(result,224*168*3//2)
        assert frame==(bytes([level])*224+bytes([128])*224+bytes([level])*224)*84
    print(f"PASS  ARM7 {kind} {length:,} instructions on grey card")
