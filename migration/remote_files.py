"""Simulate explicit Remote to Files handoff without a physical cable edge.

Run with LEGACY8 and a built candidate. The USB host, buttons, card and
controller are simulated. The disk is never mounted. These checks do not
establish whether a phone sees an electrical disconnect.
"""
import argparse
from contextlib import redirect_stdout
import struct
import sys
import zlib

from remote_entry import DIRECT, DISK, PROBE, disk
from remote_idle import SCREEN_FLAG
from remote_probe import BATTERY, STABLE
from remote_timing import read
from remote_usb import menu, settle, single_jpeg
from shooting import MENU
from usb_start import USB, RESET

CONTROL = USB+0x80


def packet(h):
    body = struct.pack("<4sIIII", b"HMF1", h.session, h.frame, h.command+1, 2 << 16)
    return body + struct.pack("<I", zlib.crc32(body))


def wait_probe(h):
    g = h.g
    # The app can close immediately after its completed OUT. Supply no
    # more Remote transfers and wait for the guest to release the port.
    for _ in range(90):
        g.advance(2)
        if not g.get(DIRECT):
            break
    assert not g.get(DIRECT) and g.get(CONTROL) >> 31 and not g.get(DISK)
    released = g.get(g.clock)
    for _ in range(90):
        g.advance(2)
        if g.get(DIRECT):
            break
    assert g.get(g.clock) - released >= 25
    assert g.get(STABLE) and g.mode == MENU and not g.get(SCREEN_FLAG) & 255
    assert not g.get(CONTROL) >> 31 and h.clocks == 2


def finish(h):
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    wait_probe(h)
    disk(h)
    g.advance(340)
    report = read(h, 2)
    assert report[:4] == b"HPR2"
    words = struct.unpack("<16I", report)
    assert not words[1] and not words[13] and h.clocks == 3
    assert not g.stopped and g.card.changes == saved
    assert not {24, 25}.intersection(g.card.commands[before:])
    print("PASS  Explicit Menu transfer, native disk descriptors, no power drop or SD write")


def bridge():
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        h = menu(trial="candidate")
        while header := stdin.read(7):
            op, value, index, size = struct.unpack(">BHHH", header)
            if op == 0x58:
                assert (value, index, size) == (1, 0, 24)
                h.send(stdin.read(24), files=True)
                stdout.write(b"\x01")
                stdout.flush()
                assert not stdin.read(1)
                finish(h)
                return
            assert op in (0x55, 0x56)
            stdout.write(h.transfer(op << 8 | 0xc0, value, index, size))
            stdout.flush()
        raise AssertionError("Missing Files command")


def fresh():
    h = menu(trial="candidate")
    assert h.files and h.controls == 0x9e and h.shortcuts == 0x1000
    return h


def run(case):
    if case == "baseline":
        h = menu(trial="candidate")
        assert not h.files
        h.send(packet(h), True, files=True)
        assert not h.transitions and h.g.get(DIRECT)
        print("PASS  No Files on the earlier kit")
        return

    h = fresh()
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    if case == "guards":
        body = packet(h)
        h.send(body, True)  # Not an HMK1 button, or vice versa.
        h.send(h.packet(4), True, files=True)
        for i in (0, 4, 8, 12, 16, 17, 18, 19, 20):
            bad = bytearray(body)
            bad[i] ^= 1
            if i < 20:
                struct.pack_into("<I", bad, 20, zlib.crc32(bad[:20]))
            h.send(bytes(bad), True, files=True)
        h.status(2)
        h.send(body, True, files=True)
        g.advance(170)
        h.send(packet(h), True, files=True)
        h.status(2)
        g.set(0xc0000000, 12)
        h.send(packet(h), True, files=True)
        h.status(2)
        assert h.locked and not h.files
        g.set(0xc0000000, 28)
        h.send(packet(h), True, files=True)
        h.status(2)
        stale = packet(h)
        g.button(3, 32, 90)
        h.send(stale, True, files=True)
        h.status(2)
        assert h.selection == 2 and h.files
        h.send(h.packet(2))
        h.status(2)
        assert h.locked and not h.files
        h.send(packet(h), True, files=True)
        g.advance(165)
        h.status(2)
        assert h.selection == 1 and h.files
        assert h.command == 1 and not h.transitions and g.get(DIRECT)

    if case == "capture":
        h.send(h.packet(4))
        settle(h, 4)
        h.status(3)
        assert not h.files
        h.send(packet(h), True, files=True)
        h.send(h.packet(1))
        g.preview.armed = True
        busy = False
        for _ in range(55):
            g.advance(9)
            h.status(3)
            assert not h.files
            if g.get(0x10cd21) & 255 == 0 and not busy:
                assert h.locked
                h.send(packet(h), True, files=True)
                busy = True
        assert busy and not h.locked and not h.transitions and g.get(DIRECT)
        single_jpeg(g.card)
        h.send(h.packet(5))
        settle(h, 5)
        h.status(2)
        assert h.files
        before, saved = len(g.card.commands), g.card.changes.copy()

    if case == "silent":
        h.send(packet(h), files=True)
        wait_probe(h)
        h.event(RESET)
        g.advance(335)
        assert g.mode == MENU and h.transitions == [PROBE]
        assert not g.get(DISK) and not g.get(DIRECT) and g.get(CONTROL) >> 31
    elif case in ("press", "late", "drop"):
        h.send(packet(h), files=True)
        g.advance(8)
        if case == "late":
            for _ in range(90):
                g.advance(2)
                if not g.get(DIRECT):
                    break
            assert not g.get(DIRECT) and not h.transitions
        if case != "drop":
            g.button(3, 34, 160)
        else:
            g.power = BATTERY
            g.advance(165)
        assert not h.transitions and not g.get(DISK) and not g.get(DIRECT)
    else:
        body = packet(h)
        h.send(body, files=True)
        if case == "guards":
            h.send(body, True, files=True)
            h.send(h.packet(4), True)
        if case == "release":
            h.transfer(0x0900, 0, 0, 0)  # App closes the old interface.
            h.event(RESET)
        finish(h)
    assert not g.stopped and g.card.changes == saved
    assert not {24, 25}.intersection(g.card.commands[before:])
    print("PASS  Files", case, flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--bridge", action="store_true")
    parser.add_argument("--candidate-remote", action="store_true")
    tests = ("success", "guards", "release", "press", "late", "drop", "silent", "capture")
    parser.add_argument("--case", choices=tests+("all", "baseline"), default="all")
    args = parser.parse_args()
    if args.bridge:
        assert args.candidate_remote
        bridge()
    else:
        for case in tests if args.case == "all" else (args.case,):
            run(case)
