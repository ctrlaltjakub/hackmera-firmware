"""Remote movie -> idle thumbnail -> two missed probes -> successful storage.

Run from the firmware root with the candidate built, LEGACY8 and
PYTHONPATH=migration. --baseline expects the pause fix alone, before the
controller handoff was added during 0.3.13-dev development. Only synthetic media,
button levels and USB events are supplied. A register change in this model
does not establish an electrical disconnect or what a phone will observe.
"""
import argparse
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE

from remote_entry import DIRECT, DISK, PROBE
from remote_gallery_movie import GALLERY, SHUTTER, gallery, playback
from remote_idle import SCREEN_FLAG
from remote_probe import BATTERY, STABLE
from remote_timing import read
from shooting import MENU
from usb_start import Link, POWER, RESET, USB

CONTROL, HOLD = USB+0x80, 1 << 31


def thumbnail():
    h = gallery(True)
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    browser = g.get(0x91a4)
    with playback(g):
        for ticks, flags in ((130, 4), (122, 12)):
            h.send(h.packet(SHUTTER))
            g.advance(ticks)
            h.status(6)
            assert h.result == 2 and not h.locked and h.gallery == flags << 24 | 0x30000
        # Resume on the camera. Allow the synthetic movie to finish naturally.
        g.set(0xc0000040, 0x7f)
        g.advance(36)
        g.set(0xc0000040, 0xff)
        g.advance(48)
        assert g.get(browser+4) & 255 == 4
        for _ in range(25):
            g.advance(60)
            if not g.get(browser+4) & 255:
                break
        g.advance(140)
    h.status(6)
    assert h.gallery == 0x30000 and not h.locked and not g.get(browser+4) & 255
    return h, before, saved


def run(baseline, stay):
    h, before, saved = thumbnail()
    g = h.g
    starts, ends, resets, setups, writes = [], [], [], [], []

    def observe(cpu, pc, n, events):
        events.append(g.get(g.clock))

    def control(cpu, kind, addr, size, value, data):
        writes.append((g.get(g.clock), bool(value & HOLD)))

    for pc, events in ((PROBE, starts), (0x6668, ends), (0x2add8, resets), (0x652c, setups)):
        g.cpu.hook_add(UC_HOOK_CODE, observe, events, pc, pc)
    g.cpu.hook_add(UC_HOOK_MEM_WRITE, control, None, CONTROL, CONTROL)

    def inactive():
        assert not g.get(DIRECT) and not g.get(DISK)
        assert bool(g.get(CONTROL) & HOLD) == (not baseline), writes
        assert not g.stopped and not g.get(SCREEN_FLAG) & 255

    def open_probe():
        for _ in range(90):
            g.advance(2)
            if g.get(DIRECT):
                break
        assert g.get(STABLE) and g.get(DIRECT) and not g.get(DISK)
        assert not g.get(CONTROL) & HOLD

    assert h.clocks == 1 and g.get(DIRECT) and not g.get(CONTROL) & HOLD
    g.power = BATTERY
    g.advance(502)
    inactive()
    assert not g.get(STABLE) and g.mode == GALLERY and not h.transitions
    print("Remote unplug", hex(g.get(CONTROL)), flush=True)

    # Deliver one immediate reset and no SETUP on each native attempt.
    g.power = POWER
    open_probe()
    h.event(RESET)
    g.advance(111)
    inactive()
    assert len(ends) == 1 and not setups and g.get(STABLE)
    print("Between probes", hex(g.get(CONTROL)), flush=True)
    open_probe()
    assert starts[1]-ends[0] == 25
    # A pulse entirely inside the next controller init does not count.
    gap = [(t, high) for t, high in writes if ends[0] <= t < starts[1]]
    assert all(high for _, high in gap)
    if not baseline:
        assert gap and gap[0][0] <= ends[0]+1
    h.event(RESET)
    g.advance(155)
    inactive()
    assert g.mode == GALLERY and g.get(STABLE) and h.transitions == [PROBE, PROBE]
    assert len(ends) == len(resets) == 2 and not setups and h.clocks == 3
    for start, reset, end in zip(starts, resets, ends):
        assert 0 <= reset-start <= 5 and end-start == 102
    print("After second timeout", hex(g.get(CONTROL)), flush=True)

    # A fresh physical edge. Reproduce the brief Power tap to Menu, or
    # compare the same USB sequence while the thumbnail remains visible.
    g.power = BATTERY
    g.advance(220)
    if not stay:
        g.power = BATTERY | 1
        g.advance(38)
        g.power = BATTERY
    g.advance(245)
    assert not g.get(STABLE) and g.mode == (GALLERY if stay else MENU)
    g.power = POWER
    open_probe()
    h.event(RESET)
    h.event(RESET)
    g.advance(26)
    h.request(1, 18, capture=False)
    assert len(setups) == 1 and g.get(CONTROL) & HOLD
    g.advance(170)
    assert h.transitions == [PROBE]*3 + [0x21eac, 0x6670] and h.clocks == 5
    assert g.get(DISK) == 1 and not g.get(DIRECT) and not g.get(CONTROL) & HOLD
    with patch.object(h, "event", Link.event.__get__(h)):
        h.event(RESET)
        device, cfg = h.request(1, 18), h.request(2, 32)
    assert device[8:12] == bytes.fromhex("3f1b0183") and cfg[13:17] == bytes((2, 8, 6, 80))
    g.advance(340)
    report = read(h, 2)
    assert report[:4] == b"HPR2"
    words = struct.unpack("<16I", report)
    assert words[1] == 2 and words[3:8] == (starts[1], ends[1], 1, resets[1], 1)
    assert words[9:15] == (starts[2], ends[2], 2, resets[3], 2, 0)
    assert not {24, 25}.intersection(g.card.commands[before:]) and saved == g.card.changes
    print("PASS  Two missed probes then storage from", "Gallery" if stay else "Menu", "with no SD writes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--stay", action="store_true", help="Stay on the idle movie instead of tapping Power")
    run(**vars(parser.parse_args()))
