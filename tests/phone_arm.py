"""Use the optional reverse-order edit produced by NativeSettingsTest."""
import os,subprocess,struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

symbol = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm", "build/phone.elf"],text=True)
entry = int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T exercise_arm")),16)
unit=Uc(UC_ARCH_ARM,UC_MODE_ARM)
unit.mem_map(0x10000,0x7f0000)
unit.mem_write(0x10000,Path("build/phone.code").read_bytes())
original=Path("build/HMSET0.CFG").read_bytes()
edited=Path(os.environ["HACKMERA_TEST_RESULT"]).read_bytes()
assert len(original)==9504 and len(edited) in [8864,9504]
unit.mem_write(0x700000,original)
unit.mem_write(0x710000,edited)
for key,value in ((UC_ARM_REG_R0,0x700000),(UC_ARM_REG_R1,0x710000),(UC_ARM_REG_R2,len(edited)),
                  (UC_ARM_REG_SP,0x7efff8),(UC_ARM_REG_LR,0x7ff000)):
    unit.reg_write(key,value)
unit.emu_start(entry,0x7ff000,count=4000000)
result=unit.reg_read(UC_ARM_REG_R0)
assert unit.reg_read(UC_ARM_REG_PC)==0x7ff000 and result==struct.unpack_from("<I",edited,4)[0],result
print("PASS  Firmware to phone to ARM, order, artwork, photo and video time, startup and audio")
