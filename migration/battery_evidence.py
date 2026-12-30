"""Replay the v008 battery sampler in RAM, starting from cold boot defaults.

The scheduler, ADC, cable state and queue are simulated. Each eligible call
gets a constant channel-1 conversion and advances the clock by four ticks.
This isolates the initial battery indication. It cannot measure elapsed
startup time or establish a safe battery level for updating the camera.
"""
import os
from pathlib import Path
import struct

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from startup import PROFILES, reference


SAMPLER = 0x70ec
TICKS = 0x90344
RETURN = 0x78000
INITIAL = bytes((3, 1, 5))  # Bars, first-average flag, displayed level.


def check(path, counts, bars):
    # reference() verifies the full v008 SHA-256 and boot header before loading.
    _, cpu = reference(8, path, wide=True)
    cpu.mem_write(PROFILES[8][1], bytes(0xa3820))  # Normal startup clears these globals.

    def service(machine, pc, size, context):
        # Clock, channel selection, unplugged power, successful queue post
        # and ADC service. All peripheral interactions stay in the model.
        machine.reg_write(UC_ARM_REG_R0, step * 4 if pc == TICKS else 0)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    for address in (TICKS, 0x2de2c, 0x6d5c, 0x25990, 0x2dc94):
        cpu.hook_add(UC_HOOK_CODE, service, None, address, address)

    assert cpu.mem_read(0xffa15, 3) == INITIAL
    for step in range(1, 65):
        cpu.reg_write(UC_ARM_REG_SP, 0x180000)
        cpu.reg_write(UC_ARM_REG_LR, RETURN)
        cpu.mem_write(0x10cd18 + 0x32, struct.pack("<H", counts * 16 + 1))
        cpu.emu_start(SAMPLER, RETURN, count=3000)
        assert cpu.reg_read(UC_ARM_REG_PC) == RETURN
        actual = cpu.mem_read(0xffa15, 3)
        expected = INITIAL if step < 64 else bytes((bars, 0, bars))
        assert actual == expected, (counts, step, list(actual), list(expected))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    stock = Path(os.environ["LEGACY8"])
    for bars, counts in enumerate((2080, 2250, 2480, 2710)):
        check(stock, counts, bars)
    print("PASS  v008 battery: 4 simulated inputs, 3 bars through call 63, levels 0/1/2/3 on call 64")
