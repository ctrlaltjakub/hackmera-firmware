"""USB interrupts for the direct-dispatch v008 bench only.

Between packets the host can advance the virtual camera clock explicitly.
Elapsed wall time here does not model USB throughput or command latency.
"""
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_SP, UC_ARM_REG_SPSR)

from usb_start import IRQ, MASK, USB, Link


class FastLink(Link):
    def event(self, bit):
        g, cpu = self.g, self.g.cpu
        # Finish outstanding work without issuing another timer interrupt.
        # Camera.advance(1) runs only the current slice.
        for _ in range(12):
            old = cpu.reg_read(UC_ARM_REG_CPSR)
            if not (old & 128 or g.get(0xd0100038) & 1 or g.pending):
                break
            g.advance(1)
        else:
            raise AssertionError("Guest did not reach an interruptible point")

        if g.get(0x1a2130) != 1:
            raise AssertionError("FastLink requires direct USB dispatch")
        assert not g.get(MASK) & (1 << (64-IRQ))
        assert not self.pending[0x400] and g.get(USB+0x404) & bit
        tick = g.get(g.clock)
        pc = cpu.reg_read(UC_ARM_REG_PC)
        sp = cpu.reg_read(UC_ARM_REG_SP)

        # The display task and the USB handler can both be inside the same
        # checksum loop. Matching the interrupted address alone stops too soon.
        def returned(c, address, size, data):
            if c.reg_read(UC_ARM_REG_CPSR) == old and c.reg_read(UC_ARM_REG_SP) == sp:
                c.emu_stop()

        token = cpu.hook_add(UC_HOOK_CODE, returned, None, pc, pc)
        try:
            # As in Camera.signal, enter through the ARM interrupt vector.
            # Queue only the USB source. The guest consumes and acknowledges it.
            self.pending[0x400] = bit
            g.pending.append(IRQ)
            cpu.reg_write(UC_ARM_REG_CPSR, (old & ~255) | 0xd2)
            cpu.reg_write(UC_ARM_REG_SPSR, old)
            cpu.reg_write(UC_ARM_REG_LR, pc+4)
            cpu.emu_start(24, 0x7ff000, count=68000, timeout=1000000)
        finally:
            cpu.hook_del(token)

        assert cpu.reg_read(UC_ARM_REG_PC) == pc and cpu.reg_read(UC_ARM_REG_SP) == sp
        assert cpu.reg_read(UC_ARM_REG_CPSR) == old and g.get(g.clock) == tick
        assert not g.pending and not self.pending[0x400] and not self.wait
