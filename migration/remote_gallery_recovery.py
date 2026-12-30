"""Replay post-Remote Gallery recovery and cases that must skip retry.

Set LEGACY8 and run from the firmware root with PYTHONPATH=migration,
using the candidate build. --case baseline expects the original Gallery miss
and verifies the next real cable edge works. No physical device access.
"""
import argparse
import struct
from unittest.mock import patch
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from preview import RESIZE
import remote_video
from remote_entry import DIRECT, DISK, PROBE, disk
from remote_probe import BATTERY, SAMPLES, STABLE
from remote_timing import read
from remote_usb import menu, settle
from usb_start import POWER, RESET

GALLERY = 0x104
GUARDS = ("late", "press", "chatter", "two")


def video_thumbnail(g):
    # The ordinary Movie model covers recording only. For the later
    # thumbnail, model aligned decoder dimensions and one completion per
    # engine. The guest decides when to decode, scale and display. No
    # application memory is written. Pixel contents are outside this test.
    decoder = 0xd0400000
    completed = []
    feed = g.preview.feed

    def dimensions(cpu, kind, addr, size, value, data):
        if addr in (decoder+0x12c4, decoder+0x12cc):
            g.set(addr+20, (value+15) & ~15)

    def complete(board):
        feed(board)
        if not completed and g.get(decoder+0x23c0) & 2:
            assert not g.get(0xd0100030) & (1 << 12)
            assert g.get(decoder+0x23e0) & 2
            g.set(decoder+0x23e4, 2)
            g.pending.append(52)
            completed.append("decode")
        elif len(completed) == 1 and g.get(RESIZE) & 1:
            assert not g.get(0xd0100054) & 1
            assert g.get(RESIZE+8) == 111 and g.get(RESIZE+12) == 79
            g.set(RESIZE+0x84, 0x28002)
            g.pending.append(32)
            completed.append("scale")

    hook = g.cpu.hook_add(UC_HOOK_MEM_WRITE, dimensions, None, decoder+0x12c4, decoder+0x12cc)
    with patch.object(g.preview, "feed", complete):
        g.button(2, 38, 295)
    g.cpu.hook_del(hook)
    assert completed == ["decode", "scale"]


def gallery(movie):
    if movie:
        h = remote_video.start("candidate")
        for i, key in enumerate((4, 1, 1)):
            h.send(h.packet(key))
            remote_video.advance(h, i, key)
            h.status((4, 5, 4)[i])
        remote_video.verify(h)
    else:
        h = menu(trial="candidate")
        h.send(h.packet(4))
        settle(h, 4)
        h.status(3)
    assert h.session and not h.locked and h.result == 2
    g = h.g
    g.stream = False
    if movie:
        video_thumbnail(g)
    else:
        g.button(2, 38, 295)
    h.status(6)
    browser, media = g.get(0x91a4), g.get(0x9b74)
    assert g.mode == GALLERY and g.get(browser+1) & 255 == 1 and not g.get(browser+4) & 255
    assert g.get(browser+10) & 65535 == int(movie)
    assert g.get(media+8) & 255 == (3 if movie else 0)
    if h.navigation:
        assert h.gallery == (0x30000 if movie else 0x40000)
        assert not h.locked and h.controls == (0xa2 if movie else 0xa0), (h.locked, hex(h.controls))
    else:
        assert h.locked and h.controls == 0x80
    return h


def run(case, movie):
    recover(gallery(movie), case, "video" if movie else "empty")


def recover(h, case, label):
    """Reconnect from an already verified, idle Remote Gallery frame."""
    assert h.navigation == (case != "baseline")
    g = h.g
    commands, saved = len(g.card.commands), g.card.changes.copy()
    g.power = BATTERY
    g.advance(502)
    assert h.clocks == 1 and not h.transitions
    assert g.mode == GALLERY and not g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)
    starts, ends, resets, setups = [], [], [], []

    def observe(cpu, pc, n, events):
        events.append(g.get(g.clock))

    for pc, log in ((PROBE, starts), (0x6668, ends), (0x2add8, resets), (0x652c, setups)):
        g.cpu.hook_add(UC_HOOK_CODE, observe, log, pc, pc)

    g.power = POWER
    for _ in range(90):
        g.advance(2)
        if g.get(DIRECT):
            break
    assert h.transitions == [PROBE] and g.get(DIRECT) and g.get(STABLE) and not g.get(DISK)
    assert len(starts) == 1 and g.mode == GALLERY
    if case == "late":
        g.advance(13)
    h.event(RESET)
    if case == "press":
        g.button(3, 20, 23)  # Physical Down, released before timeout.
    elif case == "chatter":
        g.power = BATTERY
        g.advance(13)
        assert g.get(STABLE) and 0 < g.get(SAMPLES) < 18  # A sampled dip without full disconnect.
        g.power = POWER
    elif case == "two":
        g.advance(52)
        h.event(RESET)

    # In the silent case repeat the same early reset timing, without
    # ever supplying SETUP. A recursive retry would produce a third probe.
    g.advance(129 if case == "silent" else 205)
    assert len(ends) == 1 and not setups and ends[0] - starts[0] == 102
    assert len(resets) == (2 if case == "two" else 1)
    assert resets[0] - starts[0] == (13 if case == "late" else 1)
    assert g.mode == GALLERY and g.get(STABLE) and not g.get(DISK)
    if case == "baseline" or case in GUARDS:
        g.advance(240)
        assert h.transitions == [PROBE] and h.clocks == 2
        assert not g.get(DIRECT) and not g.get(DISK) and g.get(STABLE)
    if case == "baseline":
        g.power = BATTERY
        g.advance(270)
        assert not g.get(STABLE)
        g.power = POWER
        g.advance(101)
    if case not in GUARDS:
        assert h.transitions == [PROBE, PROBE] and g.get(DIRECT), (case, starts, ends)
        assert h.clocks == 3 and not g.get(DISK)
        if case != "baseline":
            assert starts[1] - ends[0] == 25
    if case == "silent":
        h.event(RESET)
        assert resets[1] - starts[1] <= 5, (starts, resets)
        g.advance(400)
        assert h.transitions == [PROBE, PROBE] and len(ends) == 2 and not setups
        assert g.mode == GALLERY and not g.get(DIRECT) and not g.get(DISK)
    elif case in ("ready", "baseline"):
        disk(h, probes=2)
        g.advance(340)
        assert len(setups) == 1 and starts[1] <= setups[0] <= ends[1]
        assert h.clocks == 4 and g.get(DISK) and not g.get(DIRECT)
        report = read(h, 2)
        assert report[:4] == b"HPR2"
        words = struct.unpack("<16I", report)
        assert words[1] == 1 and words[3:8] == (starts[0], ends[0], 1, resets[0], 1), words
        assert words[9:14] == (starts[1], ends[1], 1, resets[1], 1 + (case == "baseline")), words
        assert (words[2] == words[8]) == (case != "baseline")
    assert not g.stopped and not g.storage.pending and not g.storage.left
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    print("PASS  Gallery", label, case, "starts", starts, "ends", ends, "SETUP", setups, "no SD writes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    args = argparse.ArgumentParser(allow_abbrev=False)
    args.add_argument("--case", choices=("baseline", "ready", "silent", *GUARDS), default="ready")
    args.add_argument("--video", action="store_true", help="Record a synthetic AVI and open its idle thumbnail")
    options = args.parse_args()
    run(options.case, options.video)
