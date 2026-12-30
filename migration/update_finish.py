"""Follow the native v008 updater past verification, entirely offline.

From the firmware root use the same LEGACY8, HYBRID_TEST_OUTPUT and
hybrid-kit prerequisites as make test-install-cycle. Run
python3 -B migration/update_finish.py. Neither a camera nor a mounted
drive is used. The Android fixtures, card and modeled chip are synthetic.

The test observes formatted progress, not actual LCD pixels. The virtual
board models no power latch, external reset, watchdog expiry or boot ROM.
Only the explicitly separate fresh-start test creates another CPU.
"""
from functools import partial
import os
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R3

import install_cycle as cycle
from install_cycle import FINISH, NEW, OLD, UPGRADE, Stock, card_image, verify_media
from loader_scope import reference
from pack import fingerprint
from shooting import MENU, START
from update_evidence import BUILDS, program
from usb_start import IRQ, Link, MASK, POWER, RESET, SETUP, USB
from virtual_card import SLOT


UPDATING = 0x108
SPRINTF = BUILDS["v008"]["addr"]["SPRINTF"]
PROGRESS_RETURN = 0x20934
POWER_INPUT, WATCHDOG = 0xd0000068, 0xd0000028
DISK, DIRECT = 0x11fb28, 0x1a2130


class Continuation(Stock):
    def __init__(self, *args, source):
        super().__init__(*args)
        self.release = source == "battery"
        self.power = 0x21 if self.release else POWER
        self.host = Link(self)
        self.query = source == "host"
        self.queried = False
        self.percentages = []
        self.pending_text = None
        for pc in (SPRINTF, PROGRESS_RETURN):
            self.cpu.hook_add(UC_HOOK_CODE, self.progress, None, pc, pc)

    def progress(self, cpu, pc, size, data):
        # The last two updater calls have arguments (0,99) and (1,99).
        # Check what the formatter actually produced, without exporting UI.
        if pc == SPRINTF:
            if cpu.reg_read(UC_ARM_REG_LR) == PROGRESS_RETURN:
                assert self.mode == UPDATING and self.pending_text is None
                self.pending_text = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R3)
        else:
            address, percent = self.pending_text
            self.pending_text = None
            assert 0 <= percent <= 100
            if percent >= 99:
                assert b"%d%%" % percent in cpu.mem_read(address, 16)
            self.percentages.append(percent)

    def signal(self):
        # As in virtual_card.entry_power, release the initial battery start.
        if self.release and self.get(self.clock) >= 80:
            self.release = False
            self.power = 0x20
        # Use the first provisional reset window. No bulk transport, mount
        # or write from this host. Link.event also calls signal().
        if (self.query and not self.queried and self.host.clocks == 1 and self.get(DIRECT)
                and not self.get(MASK) & (1 << (64-IRQ))
                and self.get(USB+0x404) & (RESET | SETUP) == (RESET | SETUP)):
            self.queried = True
            assert self.mode == UPDATING and not self.storage.pages
            self.host.event(RESET)
            self.host.request(1, 18, capture=False)
        super().signal()


def verified(g, target, name):
    # Reuse every install_cycle assertion. Its completion observer stops
    # the CPU at each button poll. Detach just the temporary observers it
    # registered, without changing guest execution, inputs or memory.
    add = g.cpu.hook_add
    observers = []

    def track(*args):
        token = add(*args)
        observers.append(token)
        return token

    try:
        with patch.object(g.cpu, "hook_add", track):
            return cycle.update(g, target, name)
    finally:
        for token in observers:
            g.cpu.hook_del(token)


def continue_polling(g, updated, source):
    assert g.cpu.reg_read(UC_ARM_REG_PC) == FINISH
    assert g.percentages[-2:] == [99, 100] and g.pending_text is None
    assert g.queried == (source == "host")
    released = 0x20 if source == "battery" else POWER
    assert g.power == released
    commands = len(g.card.commands)
    polls = []

    def observe(cpu, kind, address, size, value, data):
        if cpu.reg_read(UC_ARM_REG_PC) == FINISH+8:
            polls.append(g.get(POWER_INPUT))

    g.cpu.hook_add(UC_HOOK_MEM_READ, observe, None, POWER_INPUT, POWER_INPUT)
    # First wait for an automatic transition. Only after 100% and complete
    # readback, model a local two-second Power press and then its release.
    counts = []
    for level, ticks in ((released, 300), (released | 1, 200), (released, 300)):
        polls.clear()
        g.power = level
        before = g.get(g.clock)
        g.advance(ticks+1)
        assert g.get(g.clock) - before == ticks
        assert set(polls) == {level} and len(polls) >= ticks // 6
        counts.append(len(polls))
        assert g.states == [START, UPDATING] and not g.stopped
        assert g.get(WATCHDOG) == 5 and not g.get(DISK)
        assert g.host.clocks == (0 if source == "battery" else 1)
        assert not g.storage.pending and not g.storage.left and not g.storage.fifo
        assert g.storage.data == updated and g.calls.count(UPGRADE) == 1
        assert not g.card.changes and len(g.card.commands) == commands
        # A multi-block *read* is still selected. Do not equate complete
        # program verification with a closed card or a safe reset point.
        assert g.card.operation == 18 and g.get(SLOT+24) & 2048
    verify_media(g.card)
    print(f"PASS  {source}, formatted 100%, Power polls {counts}, "
          "still in updater, SD read selected, no disk or further writes", flush=True)


def exercise():
    stock = reference(8)
    folder = Path(os.environ["HYBRID_TEST_OUTPUT"])
    module = (folder/"extension.arm").read_bytes()
    cfg = (folder/"first-install.cfg").read_bytes()
    assert module == Path("build/hybrid/v008.arm").read_bytes()
    assert len(cfg) == 9504 and cfg[:4] == b"HMF2"
    assert fingerprint(cfg[8:]) == int.from_bytes(cfg[4:8], "little")
    assert cfg[36:46] == b"TRY-X 400\0"
    normal = program(stock)
    assert normal == (folder/"normal.image").read_bytes()
    # Each source starts at the same simulated processor handoff. 'power'
    # has a cable but no host traffic, 'host' issues a standard USB query.
    for name, old, target, extension, sources in (
        (OLD, normal, stock, module, ("battery", "power", "host")),
        (NEW, stock, normal, None, ("battery",)),
    ):
        initial = old.ljust(0x180000, b"\xff") + b"\x6d"*0x80000
        volume = card_image({"HACK.BIN": module, "HACKMERA.DAT": cfg, name: target})
        for source in sources:
            with patch.object(cycle, "Stock", partial(Continuation, source=source)):
                g = cycle.start(initial, volume, extension)
            updated = verified(g, target, name)
            continue_polling(g, updated, source)
            if source == "battery":
                # A separate assumption, never a branch to a resident vector.
                # No card sector changed. Reuse the exact original sector data.
                fresh = cycle.start(updated, volume, module if name == NEW else None)
                fresh.advance(800)
                assert fresh.states == [START, MENU] and UPGRADE not in fresh.calls
                assert not fresh.storage.erases and not fresh.storage.pages
                assert fresh.storage.data[:0x170000] == updated[:0x170000]
                verify_media(fresh.card)
                print("PASS  separate fresh start, menu without a repeated update", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    exercise()
