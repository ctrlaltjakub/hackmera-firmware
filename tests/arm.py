"""Execute the Cortex-independent ARMv4T test image, then compare to the host."""
import os
from pathlib import Path
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0

nm = os.getenv("CROSS", "arm-none-eabi-") + "nm"
symbols = subprocess.check_output([nm, "build/test.elf"], text=True).splitlines()
entry = int(next(sym.split()[0] for sym in symbols if sym.endswith(" T exercise_arm")), 16)
emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
emu.mem_map(0x10000, 0x7f0000)
emu.mem_write(0x10000, Path("build/test.code").read_bytes())
data = Path("tests/data/v2.hmf").read_bytes()
emu.mem_write(0x400000, data)
emu.reg_write(UC_ARM_REG_R0, 0x400000)
emu.reg_write(UC_ARM_REG_SP, 0x7ffff8)
emu.reg_write(UC_ARM_REG_LR, 0x7fff00)
emu.emu_start(entry, 0x7fff00, timeout=10000000, count=50000000)
assert emu.reg_read(UC_ARM_REG_PC) == 0x7fff00
actual = emu.reg_read(UC_ARM_REG_R0)
expected = int(subprocess.check_output(["build/host"], input=data), 16)
assert actual and actual == expected, (hex(actual), hex(expected))
print(f"PASS  ARM7TDMI instruction and native display/audio results agree ({actual:08x})")
