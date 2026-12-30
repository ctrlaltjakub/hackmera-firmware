"""Replug into USB storage during the first Remote settings save.

Use LEGACY8 and build/hybrid/remote-candidate.lab. Only synthetic FAT32
files, ordinary camera controls and virtual controllers are involved.
By default slow SD completions put SETUP inside the slot write. With
--immediate use normal SD timing and reconnect as soon as Remote stops.
Neither timing is a measurement on physical hardware.
"""
import argparse
from unittest.mock import patch

import checked_boot
from log_state import CFG, LOG, STATES, boot, fixture, inspect, sequence
from owner_same_card import state as initial_state
from pack import fingerprint
from preview import DMA, ROTATE
from remote_busy_replug import DIRECT, DISK, PROBE, disk
from remote_navigation import press, symbols
from remote_probe import BATTERY, STABLE
from remote_usb import menu, module_path, settle
from usb_start import POWER, RESET


def open_raw(module, reserved):
    # Both files are preallocated. Use existing valid generations or the
    # invalid reservations left by a fresh install, plus unrelated media.
    base = fixture(module, old=None if reserved else b"x"*512, reserved=reserved)
    with patch.object(checked_boot, "fat", return_value=base):
        h = menu(trial="candidate")
    g = h.g
    addr = symbols(g)
    rotate = g.preview.rotate

    def overlay(board):
        # Like remote_navigation, account for the Quick Settings page
        # replacing the normal synthetic viewfinder pattern.
        src = board.reg[ROTATE]
        if src in board.preview.patterns:
            if board.cpu.mem_read(src+79*320, 320) == b"\x09\xf6"*160:
                assert board.cpu.mem_read(src, 320) == bytes(320)
                del board.preview.patterns[src]
        rotate(board)

    g.preview.rotate = overlay
    h.send(h.packet(4))  # Menu -> Photo.
    settle(h, 4)
    h.status(3)
    press(h, 2, 11, held=1)  # Hold Up to open settings.
    press(h, 3, 11)  # Move to RAW.
    assert g.get(addr["menu"]) == 1 and h.controls == 0xbc
    assert not g.get(addr["saving_state"]) and not h.transitions
    return h, addr


def run(reserved=False, immediate=False):
    module = module_path("candidate").read_bytes()
    h, addr = open_raw(module, reserved)
    g, card = h.g, h.g.card
    initial = bytes(g.cpu.mem_read(addr["state"], 28))
    seq = 0 if reserved else 2
    assert int.from_bytes(initial[12:16], "little") == seq and initial[23] == 0
    target, size = card.entry(card.root, b"HMST1   DAT", limit=127)
    assert size == 28
    transfer, complete = card.transfer, g.preview.complete
    held = {}
    start = g.get(g.clock)

    def now():
        return g.get(g.clock) - start

    def saving():
        return g.get(addr["saving_state"])

    # Keep every SD command and transfer in the normal controller model.
    # Delay only the SD channel's completion interrupt, allowing preview,
    # button, cable and USB tasks to run on the usual scheduler.
    def slow_transfer(board, port, value):
        code, sector = card.operation, card.block
        used = transfer(board, port, value)
        if used and not immediate and saving():
            mask = 1 << ((port - DMA)//64)
            assert mask not in held and g.preview.queued & mask
            held[mask] = now() + 26, code, sector
        return used

    def slow_complete(board):
        for mask, (due, _, _) in list(held.items()):
            assert g.preview.queued & mask, "SD transfer cancelled before completion"
            if now() >= due:
                del held[mask]
            else:
                g.preview.queued &= ~mask
        complete(board)
        for mask in held:
            g.preview.queued |= mask

    with patch.object(card, "transfer", slow_transfer), patch.object(g.preview, "complete", slow_complete):
        h.send(h.packet(4))  # Play changes RAW exactly once.
        for _ in range(100):
            g.advance(2)
            if saving():
                break
        assert saving() and g.get(addr["state"]+23) & 255 == 1
        h.status(11)
        assert h.result == 2 and h.locked and h.controls == 0x80
        g.power = BATTERY
        if immediate:
            # One scheduler slice per timer interrupt, like advance(n).
            # Observe the controller after each slice without running
            # another button scan between Remote teardown and replug.
            g.advance(1)
            for _ in range(500):
                if not g.get(DIRECT):
                    break
                g.signal()
                g.advance(1)
        else:
            for _ in range(90):
                g.advance(2)
        assert saving() and not g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)
        assert h.clocks == 1 and not h.transitions
        plugged = now()
        g.power = POWER
        finished = None
        for _ in range(100):
            g.advance(2)
            if finished is None and not saving():
                finished = now()
            if g.get(DIRECT):
                break
        assert h.transitions == [PROBE] and h.clocks == 2 and g.get(STABLE) and g.get(DIRECT)
        assert not g.get(DISK)
        h.transitions.clear()  # disk() checks the handoff following this probe.
        h.event(RESET)
        setup = now()
        if immediate:
            assert not saving() and plugged < finished < setup
        else:
            assert saving() and finished is None
            assert any((code, sector) == (24, target) for _, code, sector in held.values())
        h.request(1, 18, capture=False)
        assert bool(saving()) == (not immediate)
        for _ in range(350):
            assert not h.transitions and not g.get(DISK) and not g.stopped
            if not saving():
                break
            g.advance(2)
        else:
            raise AssertionError("RAW settings write never finished")
        if finished is None:
            finished = now()
        assert not held and not card.data and card.operation is None

    # Both slot contents and the prior settings must be stable before disk
    # service. Any later write counts, even to a sector with identical bytes.
    commands, saved = len(card.commands), card.changes.copy()
    expected = bytearray(initial)
    expected[12:16] = (seq+1).to_bytes(4, "little")
    expected[23] = 1
    expected[4:8] = fingerprint(expected[8:]).to_bytes(4, "little")
    assert bytes(g.cpu.mem_read(addr["state"], 28)) == expected
    assert card.read_file(card.root, b"HMST1   DAT", 28) == expected
    disk(h)  # Native storage controller and real device/config descriptors.
    g.advance(350)
    assert not {24, 25}.intersection(card.commands[commands:]) and card.changes == saved
    assert not g.stopped and g.get(DISK) and not saving() and not g.get(addr["usb_shot"])

    # Compare both complete FATs, every file and every changed sector.
    # Reboot directly on this guest's bytes without rebuilding either FAT.
    files, image = inspect(card, {LOG, STATES[1]}, 0)
    prior = b"!".ljust(28) if reserved else initial_state(CFG, 2)
    assert files[STATES[0]] == prior and files[STATES[1]] == expected
    assert sequence(files[STATES[1]]) == seq+1
    assert files[LOG].startswith(b"Hackmera ") and b"\r\nMount " in files[LOG]
    reboot = boot(module, image)
    assert reboot.cpu.mem_read(symbols(reboot)["state"], 28) == expected
    print("PASS  RAW save", "reserved" if reserved else "existing", "slots, reconnect", plugged,
          "SETUP", setup, "saved", finished, "before disk, no later writes, both FATs and reboot")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--reserved", action="store_true")
    parser.add_argument("--immediate", action="store_true", help="Reconnect the moment Remote releases USB")
    run(**vars(parser.parse_args()))
