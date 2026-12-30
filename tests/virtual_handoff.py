"""State at the application boundary only. No actual boot ROM or SPI header."""
import struct
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R12, UC_ARM_REG_LR, UC_ARM_REG_SP
from board_samples import registers, board

IMAGE = 512
CONTROL = 0xd0000028
SERVICE = CONTROL+4
VALUE = registers(board["snapshots"][-1])[CONTROL]
assert VALUE == 0x8005


def handoff(cpu, contents, stage, direct):
    # Both plausible entry points must work without inheriting registers
    # or zero-filled memory. The physical header is deliberately absent.
    assert contents[:IMAGE] == b"\xff"*IMAGE
    assert len(stage) < 0x30000 and stage[32:36] == struct.pack("<I", 60)
    contents[IMAGE:IMAGE+len(stage)] = stage
    # Simulate both a minimal copy and an over-copy. The extent word in
    # the observed header is ambiguous. A second copy must never be trusted.
    extent = 0x1b0000 if direct else len(stage)
    cpu.mem_write(0, bytes(contents[IMAGE:IMAGE+extent]))
    for reg in [*range(UC_ARM_REG_R0, UC_ARM_REG_R12+1), UC_ARM_REG_SP, UC_ARM_REG_LR]:
        cpu.reg_write(reg, 0x8252a900+reg)
    return 60 if direct else 0


class Watchdog:
    """Trace forward progress. The actual timeout remains uncharacterized."""
    def __init__(self, cpu, fault):
        self.refreshes = 0
        self.mode = 0 if fault == "watchdog-off" else VALUE
        cpu.mem_write(CONTROL, struct.pack("<I", self.mode))
        cpu.hook_add(UC_HOOK_MEM_WRITE, self.write, None, CONTROL, SERVICE+3)

    def write(self, cpu, kind, addr, size, value, _):
        assert self.mode == VALUE
        assert addr == SERVICE and size == 4 and value == 0xa005
        self.refreshes += 1

    def change(self, cpu):
        self.mode = VALUE ^ 1
        cpu.mem_write(CONTROL, struct.pack("<I", self.mode))
