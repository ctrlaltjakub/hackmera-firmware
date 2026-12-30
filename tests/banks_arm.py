"""Check the signed dual-bank lifecycle on an ARM7 instruction emulator."""
from pathlib import Path
import subprocess,os
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_SP

nm=os.getenv("CROSS","arm-none-eabi-")+"nm"
symbols=subprocess.check_output([nm,"build/banks.elf"],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(" T exercise_arm")),16)
unit=Uc(UC_ARCH_ARM,UC_MODE_ARM)
unit.mem_map(0x10000,0x7f0000)
unit.mem_write(0x10000,Path("build/banks.code").read_bytes())
files=("test.pub","old.hmx","new.hmx")
for i,reg in enumerate([UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2]):
    offset=0x400000+i*8192
    unit.mem_write(offset,(Path("build/updates")/files[i]).read_bytes())
    unit.reg_write(reg,offset)
unit.reg_write(UC_ARM_REG_LR,0x7ff000)
unit.reg_write(UC_ARM_REG_SP,0x7e0000)
unit.emu_start(entry,0x7ff000,timeout=60000000,count=800000000)
assert unit.reg_read(UC_ARM_REG_PC)==0x7ff000, hex(unit.reg_read(UC_ARM_REG_PC))
result=unit.reg_read(UC_ARM_REG_R0)
assert result==0x484d4657,result
print("PASS  ARM7 signed update, trial boot, readback and confirmation")
