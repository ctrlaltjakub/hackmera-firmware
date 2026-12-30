"""What can idle v008 Remote actually prove about restart?

Only the hash-checked reference, virtual USB, synthetic SD and modeled flash.
No vendor restart command exists in Remote. A separate emulator experiment
posts the native Power event and stops at shutdown. The two continuations
are counterfactuals, not a reset driver or evidence of hardware behavior.
"""
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP)

import checked_boot
from remote_input import CABLE_CALL, QUEUE, SEND
from remote_usb import boot, menu, select_build
from shooting import MENU
from usb_start import IRQ, MASK, POWER, RESET, SETUP, USB, Link
from virtual_card import Guest, SLOT


SHUTDOWN = 0x7006
TERMINAL = 0x30d28
LOADER_CALL = 0x3070
DISK, DIRECT = 0x11fb28, 0x1a2130


def fixture(trial):
    # The native writer updates only one allocation table on first use.
    # Prepare two synthetic generations so DCIM, SPIDCIM and the log are
    # already allocated. Only fixture setup copies a FAT to its mirror.
    first = boot(trial).card.populated()
    with patch.object(checked_boot, "fat", return_value=first):
        return boot(trial).card.populated()


def mirrors_match(card):
    return all(card.read(i) == card.read(i+card.length)
               for i in range(card.first, card.first+card.length))


def quiet(g):
    # Emulator observations only. They cannot establish that an actual
    # SD controller has flushed its cache or completed internal programming.
    assert g.card.operation not in (24, 25) and not g.card.data and not g.card.reply
    assert not g.storage.pending and not g.storage.left and not g.storage.fifo
    assert not g.get(DISK) and g.get(DIRECT) == 1
    assert mirrors_match(g.card)


def post_power(g):
    """Model one application task posting the same event as the key scanner.

    Reuse the periodic task boundary from remote_input. No USB input can
    select a code, function or software address in this experiment.
    """
    frame = None
    sent = False

    def queue(cpu, pc, n, data):
        nonlocal frame, sent
        if sent:
            return
        if frame is not None:
            assert cpu.reg_read(UC_ARM_REG_R0) == 0
            assert cpu.reg_read(UC_ARM_REG_SP) == frame-8
            cpu.reg_write(UC_ARM_REG_SP, frame)
            sent = True
            return
        frame = cpu.reg_read(UC_ARM_REG_SP)
        cpu.reg_write(UC_ARM_REG_SP, frame-8)
        g.set(frame-8, 0)
        cpu.reg_write(UC_ARM_REG_R0, g.get(QUEUE))
        cpu.reg_write(UC_ARM_REG_R1, SHUTDOWN)
        cpu.reg_write(UC_ARM_REG_R2, 0)
        cpu.reg_write(UC_ARM_REG_R3, 0)
        cpu.reg_write(UC_ARM_REG_LR, pc)
        cpu.reg_write(UC_ARM_REG_PC, SEND)

    token = g.cpu.hook_add(UC_HOOK_CODE, queue, None, CABLE_CALL, CABLE_CALL)
    try:
        g.advance(460)
    finally:
        g.cpu.hook_del(token)
    assert sent


def shutdown(base, trial, physical):
    with patch.object(checked_boot, "fat", return_value=base):
        h = menu(trial=trial)
    g = h.g
    # The current remote reserves Power for the camera. The separate
    # minimal startup lab's restart service is also unavailable here.
    h.transfer(0x6ac0, 1, 0x484d, 256, True)
    h.transfer(0x6b40, 1, 0x484d, 40, True)
    h.send(h.packet(0, 1))
    h.status(2)
    assert h.result == 5 and not h.locked
    g.advance(110)
    assert g.mode == MENU and not g.stopped and not h.transitions
    assert g.get(SLOT+24) & 2048 and g.get(0xd0000028) == 0x8005
    quiet(g)
    sectors = g.card.changes.copy()
    commands = len(g.card.commands)
    chip = bytes(g.storage.data)
    observed = []

    def sent(cpu, pc, n, data):
        if cpu.reg_read(UC_ARM_REG_R1) == SHUTDOWN:
            assert cpu.reg_read(UC_ARM_REG_R0) == g.get(QUEUE)
            assert not cpu.reg_read(UC_ARM_REG_R2) and not cpu.reg_read(UC_ARM_REG_R3)
            assert not g.get(cpu.reg_read(UC_ARM_REG_SP))
            observed.append(SHUTDOWN)

    token = g.cpu.hook_add(UC_HOOK_CODE, sent, None, SEND, SEND)
    g.preview.closing = True
    if physical:
        g.power = POWER | 1
        g.advance(290)
        g.power = POWER
        g.advance(180)
    else:
        post_power(g)
    g.cpu.hook_del(token)
    assert observed == [SHUTDOWN] and g.stopped == 2 and not h.transitions
    assert not g.get(SLOT+24) & 2048 and g.get(0xd0000028) == 0x8003
    assert g.cpu.reg_read(UC_ARM_REG_PC) == TERMINAL
    ticks = g.get(g.clock)
    g.advance(4)
    assert g.cpu.reg_read(UC_ARM_REG_PC) == TERMINAL and g.get(g.clock) == ticks
    # The interrupt controller is masked. The direct USB callback remains
    # registered. There was no normal USB teardown or new session.
    assert g.get(0xd0100038) & 1 and g.get(0x11998c)
    assert not {24, 25}.intersection(g.card.commands[commands:])
    assert g.card.changes == sectors and g.storage.data == chip
    quiet(g)
    print("PASS  simulated", "button" if physical else "queue",
          "reaches v008 shutdown with SD disabled, no writes or observed restart", flush=True)
    return g


def warm(g):
    """What if the CPU simply entered the old vector in resident memory?"""
    sites = (0x36a00, 0x16368, CABLE_CALL, 0x2511c, 0x1d614, 0x7984, 0x6730)
    prior = {site: g.get(site) for site in sites}
    assert all(word >> 24 == 0xeb for word in prior.values())
    targets = {site: site+8+((word & 0xffffff) << 2) for site, word in prior.items()}
    assert all(0x200000 <= addr < 0x800000 for addr in targets.values())
    signature = {site: bytes(g.cpu.mem_read(addr, 32)) for site, addr in targets.items()}

    # Stop before the card loader runs again or any old module entry is
    # reached. Do not fetch a fresh program or reset peripherals for this case.
    def stop(cpu, pc, size, data):
        cpu.emu_stop()

    limits = set(targets.values()) | {LOADER_CALL}
    for addr in limits:
        g.cpu.hook_add(UC_HOOK_CODE, stop, None, addr, addr)
    g.cpu.reg_write(UC_ARM_REG_CPSR, 0xd3)
    g.cpu.emu_start(0, 0x7ff000, count=12000000, timeout=10000000)
    for _ in range(600):
        if g.cpu.reg_read(UC_ARM_REG_PC) in limits:
            break
        g.signal()
        g.advance(1)
    assert g.cpu.reg_read(UC_ARM_REG_PC) == LOADER_CALL
    assert all(g.get(site) == previous for site, previous in prior.items())
    # install(0) requires this exact original cable call in mods/main.c.
    assert g.get(CABLE_CALL) != 0xebfffccd
    changed = [site for site, addr in targets.items()
               if bytes(g.cpu.mem_read(addr, 32)) != signature[site]]
    print("PASS  resident restart still has seven stale hooks at loader entry,",
          "sites with changed targets", [hex(site) for site in changed], flush=True)


def cable_boot(g, trial):
    """Independently assume a full fresh startup, keeping the cable attached."""
    # Materialize the exact current sectors without repairing the FAT.
    sectors = bytearray(g.card.base)
    for i, block in g.card.changes.items():
        assert (i+1)*512 <= len(sectors)
        sectors[i*512:(i+1)*512] = block

    class Attached(Guest):
        def __init__(self, *args):
            super().__init__(*args)
            self.storage.data[:] = g.storage.data
            self.power = POWER
            self.host = Link(self)
            self.requested = False

        def advance(self, steps, budget=68000, until=0x7ff000):
            if self.requested or until != 0x7ff000:
                return super().advance(steps, budget, until)
            for i in range(steps):
                if i:
                    self.signal()
                super().advance(1, budget, until)
                if (not self.requested and self.host.clocks == 1 and self.get(DIRECT)
                        and not self.get(MASK) & (1 << (64-IRQ))
                        and self.get(USB+0x404) & (RESET | SETUP) == (RESET | SETUP)):
                    self.requested = True
                    self.host.event(RESET)
                    self.host.request(1, 18, capture=False)

    with patch.object(checked_boot, "Guest", Attached), patch.object(
            checked_boot, "fat", return_value=bytes(sectors)):
        fresh = boot(trial)
    assert fresh.requested and fresh.host.clocks == 2 and fresh.get(DISK) == 1
    assert not fresh.get(DIRECT)
    fresh.host.event(RESET)
    device = fresh.host.request(1, 18)
    config = fresh.host.request(2, 32)
    assert device[8:12] == bytes.fromhex("3f1b0183") and config[13:17] == bytes((2, 8, 6, 80))
    print("PASS  hypothetical fresh cable boot exposes the ordinary USB disk, host did not mount it")


if __name__ == "__main__":
    import argparse
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    ap = argparse.ArgumentParser(allow_abbrev=False)
    select_build(ap)
    trial = ap.parse_args().profile
    base = fixture(trial)
    button = shutdown(base, trial, physical=True)
    queued = shutdown(base, trial, physical=False)
    assert queued.card.changes == button.card.changes and queued.storage.data == button.storage.data
    cable_boot(queued, trial)
    warm(queued)
