"""Check the exact 11-instruction observation with no legacy or board files."""
from pathlib import Path
import random
import struct
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_MEM_READ, UC_MEM_WRITE,
                     UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_CPSR)

SYS = 0xd0000000
LOC = 0x168800
INS = (Path(__file__).resolve().parents[1]/"build/witness.code").read_bytes()
FIELDS = (0x5c,0x28,0x10,0x68)
U32 = struct.Struct("<I")
REGS = [UC_ARM_REG_R0+i for i in range(13)] + [UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_CPSR]


def run(entry, fields, sample, rng):
    assert len(INS) == 44
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mem = entry & ~4095
    cpu.mem_map(mem,4096)
    cpu.mem_write(mem,b"\x59"*4096)
    cpu.mem_write(entry,INS)
    for page in [SYS,LOC & ~4095]:
        cpu.mem_map(page,4096,UC_PROT_READ)
    for offset,value in zip(FIELDS,fields):
        cpu.mem_write(SYS+offset,U32.pack(value))
    cpu.mem_write(LOC,U32.pack(sample))
    # No stack, scheduler, external callbacks or mapped interrupt vectors.
    cpu.reg_write(UC_ARM_REG_CPSR,rng.getrandbits(4)<<28 | 0xd3)
    for reg in REGS[:-1]:
        cpu.reg_write(reg,rng.getrandbits(32))
    keep = [cpu.reg_read(reg) for reg in REGS[4:]]
    before = cpu.mem_read(mem,4096)
    seen,addresses = [],[]

    def observe(uc,kind,addr,size,value,ctx):
        assert size == 4
        seen.append((kind,addr))

    def step(uc,pc,size,ctx):
        assert size == 4
        addresses.append(pc)

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,observe)
    cpu.hook_add(UC_HOOK_CODE,step)
    cpu.emu_start(entry,entry+44,count=12)
    assert addresses == list(range(entry,entry+44,4))
    assert cpu.reg_read(UC_ARM_REG_PC) == entry+44
    assert keep == [cpu.reg_read(reg) for reg in REGS[4:]]
    assert seen == ([(UC_MEM_READ,SYS+x) for x in FIELDS] + [(UC_MEM_READ,LOC)] +
                    [(UC_MEM_WRITE,entry+360+4*i) for i in range(3)])
    at = entry+360-mem
    before[at:at+12] = struct.pack("<4HI",*fields,sample)
    assert before == cpu.mem_read(mem,4096)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    rng = random.Random(9109)
    for entry in [0x94,0x2da8a0,0x330100]:
        for sample in [0,0xffffffff,0xadadadad,rng.getrandbits(32)]:
            run(entry,(0x8f1d,0x8005,0xfe7f,0x21),sample,rng)
            for _ in range(8):
                run(entry,[rng.getrandbits(16) for i in FIELDS],sample,rng)
    print("PASS  108 observations, exact access ranges, preserved stack and uninterrupted return")
