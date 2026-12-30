"""Run the actual ARM build of the candidate clock port against a byte bridge."""
from datetime import datetime
import os,subprocess
from virtual_clock import connect,counter
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

symbol = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm", "build/clock.elf"],text=True)
entry = int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T exercise_arm")),16)
code=Path("build/clock.code").read_bytes()
def run(mode):
    cpu=Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,code)
    cpu.reg_write(UC_ARM_REG_R0,mode)
    cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    events,offered=connect(cpu,mode)
    expect=counter(datetime(2028,2,29,23,59,59))
    cpu.emu_start(entry,0x7ff000,timeout=5000000,count=4000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    result=cpu.reg_read(UC_ARM_REG_R0)
    assert result=={0:0x484d5443,1:1,2:1,3:3,4:3,5:0x484d5443}[mode],(mode,result)
    if mode in [0,4,5]:
        assert events==list(range(0x10,0x16)) and int.from_bytes(offered,"little")==expect
    else: assert not events

for state in range(6): run(state)
print("PASS  ARM clock bridge, 32,768 Hz ticks, torn reads, absent reply, busy, read-only and lost update")
