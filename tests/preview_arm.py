"""Replay the exact same seek and LCD/audio rendering on ARM and desktop."""
from pathlib import Path
import os
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

symbol = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/preview.elf"],text=True)
entry=int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T exercise_arm")),16)
unit=Uc(UC_ARCH_ARM,UC_MODE_ARM)
unit.mem_map(0x10000,0x7f0000)
unit.mem_write(0x10000,Path("build/preview.code").read_bytes())
clip=Path("build/MOVI0099.AVI").read_bytes()
unit.mem_write(0x200000,clip)
unit.reg_write(UC_ARM_REG_R0,0x200000)
unit.reg_write(UC_ARM_REG_R1,len(clip))
unit.reg_write(UC_ARM_REG_SP,0x7efff8)
unit.reg_write(UC_ARM_REG_LR,0x7ff000)
unit.emu_start(entry,0x7ff000,timeout=30000000,count=250000000)
assert unit.reg_read(UC_ARM_REG_PC)==0x7ff000,hex(unit.reg_read(UC_ARM_REG_PC))
result=unit.reg_read(UC_ARM_REG_R0)
assert result==int(subprocess.check_output(["build/preview-host"])),hex(result)
print("PASS  ARM LCD pixels and audio samples match the desktop after a seek to a repeat")
