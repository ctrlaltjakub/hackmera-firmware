"""Reproduce the v008 inactivity shutdown on 0.3.4 and test the guarded modules.

Run with LEGACY8 and the candidate built. An optional module path accepts
one of the pinned builds. Only the synthetic card, controller
responses, physical pin levels and host requests are supplied. There are
no writes to the guest's timers or clock jumps. These observations cannot
establish the duration or cause of a physical disconnect.
"""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import io
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R1

from checked_boot import check
from remote_input import SEND
from remote_restart import DIRECT, DISK, SHUTDOWN, TERMINAL
from remote_usb import Host, cursor, module_path, settle
from shooting import MENU
from usb_start import POWER
from virtual_card import SLOT


COUNTER, SCREEN_FLAG = 0x10cd88, 0x10ce42
PILOT = "a063315d32bb1727c7479b5b9bfe252bc725a49d250dbb8c72409c9631a6c4f5"
KEEP_AWAKE = "1c9baf1dd2f5db36d771546da73d3003d94e735301ff8e0fd19354ddc8d8346b"
CURSOR = "f45046684ac81f2edcc23f53f8d92945a1760656815def1a17a61b1c93d65391"
INVITE = "0305f1c46d5f8eb52960410e383e12073cd6823799a9389ccd2874ca449548b6"
TIMING = "bebf8cfc7bdc7405c6eaae8810e92422ca55d24ac68278bbf70026886cfde6b9"
RETRY = "0d71c438a6aca7982f1671c9d555ce2abec2f92edd493562da32c52dcd670106"
MIRROR = "29082e284282567d3060d7aa09ffa85200cd8a044b7b384979218019f15e4534"
NAVIGATION = "4bddf521d66b5dd70ae8a4b65aba815d6c2877c6d7a61552f3b17b35eab2b55b"
SPARSE = "26b510e5fd1cfecb94a771d0609ffd0b1980211afff8427b5a4f06c49fc3ab44"
FILES = "27e6b66a2b7d05d28a0172c828c90ddf5344189ee27b74bc4f2ef33fa2e71d66"
WAKE = "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"
CURRENT = "afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"


def run(path):
    assert path.is_file() and path.stat().st_size == 65536
    module = path.read_bytes()
    digest = sha256(module).hexdigest()
    assert digest in (PILOT, KEEP_AWAKE, CURSOR, INVITE, TIMING, RETRY, MIRROR, NAVIGATION, SPARSE, FILES, WAKE, CURRENT)
    current = digest != PILOT
    cfg = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
    g, reads = check(module, {"HACKMERA.DAT": cfg})
    assert reads and g.mode == MENU
    h = Host(g, "candidate")
    assert g.get(0x7334) + 0x70 == COUNTER and g.get(0x7378) == SCREEN_FLAG
    resets, events = [], []

    def reset(cpu, pc, n, data):
        resets.append((pc, g.get(COUNTER), g.get(g.clock)))

    def sent(cpu, pc, n, data):
        if cpu.reg_read(UC_ARM_REG_R1) == SHUTDOWN:
            events.append((cpu.reg_read(UC_ARM_REG_LR), g.get(g.clock)))
            g.preview.closing = True

    # Physical key, screen timeout and automatic power off.
    for pc in (0x747c, 0x7610, 0x757c):
        g.cpu.hook_add(UC_HOOK_CODE, reset, None, pc, pc)
    g.cpu.hook_add(UC_HOOK_CODE, sent, None, SEND, SEND)
    h.connect()
    h.ready()
    # From 0.3.6-dev, the module identifies the menu item in HMR1.
    # The two older versions must leave these four bytes zero.
    tagged = digest in (CURSOR, INVITE, TIMING, RETRY, MIRROR, NAVIGATION, SPARSE, FILES, WAKE, CURRENT)
    assert h.selection == (1 if tagged else 0)
    session = h.session
    assert resets and resets[-1][0] == 0x747c
    released = resets[-1][2]
    resets.clear()

    def press(key, mode):
        before = g.get(COUNTER)
        h.send(h.packet(key))
        if key == 3:
            g.advance(145)
        else:
            settle(h, key)
        assert g.get(COUNTER) > before
        h.status(mode)
        assert not h.locked and h.result == 2 and h.session == session
        assert (g.get(COUNTER) == 0) == current

    press(4, 3)  # Enter Photo and return, without taking any pictures.
    press(5, 2)
    assert cursor(g) == 1
    card = g.card.changes.copy()
    commands = len(g.card.commands)
    snapshots = 0
    last_press = None
    for poll in range(9000):
        # Request status about every 80 ms. To bound emulator costs, read
        # and verify all 400 display packets about every two modeled seconds.
        g.advance(9)
        assert g.power == POWER and not h.transitions and not g.get(DISK)
        if events:
            break
        assert g.mode == MENU and not g.stopped and g.get(DIRECT) == 1
        if poll % 25:
            h.status(2)
        else:
            with redirect_stdout(io.StringIO()):
                h.snapshot(2)
            snapshots += 1
        assert h.session == session and not h.locked
        assert h.selection == (cursor(g) if tagged else 0)
        if current:
            assert not g.get(COUNTER)
        elapsed = g.get(g.clock) - released
        if last_press is None and elapsed >= 35000:
            # Recording start and stop have their own activity handling.
            # Exercise only the remote navigation here.
            flag = g.get(SCREEN_FLAG) & 255
            assert flag == (0 if current else 1)
            press(3, 2)
            assert cursor(g) == 2
            press(4, 4)
            press(5, 2)
            assert cursor(g) == 2
            last_press = g.get(g.clock)
            assert (g.get(SCREEN_FLAG) & 255) == flag
        if elapsed >= 62000:
            break
    assert last_press is not None
    assert snapshots >= 250
    if current:
        assert not resets and not events and elapsed >= 62000
        # Stop polling. Neither a rejected status request nor fetching
        # an already frozen page is a new request to keep the camera awake.
        g.advance(210)
        count = g.get(COUNTER)
        assert count > 100
        h.transfer(0x55c0, 0, 0, 64, True)
        h.transfer(0x56c0, h.frame & 65535, 0, 512)
        assert g.get(COUNTER) == count
        h.status(2)
        assert not g.get(COUNTER)
        # The physical Power key must still work while the host polls.
        g.power = POWER | 1
        for _ in range(36):
            g.advance(9)
            if events:
                break
            h.status(2)
        g.power = POWER
        assert len(events) == 1 and events[0][0] == 0x7330
    else:
        # A separate native caller enqueues the same Power message at
        # timeout. The default v008 preferences are 2 at both sites. The
        # scanner compares (counter >> 7) > 60 * minutes, mapping 2 to
        # five minutes for power off. Record both native resets.
        assert len(events) == 1 and events[0][0] == 0x75cc
        assert [(pc, count) for pc, count, _ in resets] == [(0x7610, 15488), (0x757c, 38528)]
    g.advance(300)
    assert g.stopped == 2 and g.cpu.reg_read(UC_ARM_REG_PC) == TERMINAL
    assert not g.get(SLOT + 24) & 2048 and g.get(0xd0100038) & 1
    assert g.get(DIRECT) == 1 and g.get(0x11998c) and not h.transitions
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == card
    if current:
        print(f"PASS  0.3.{14 if digest == CURRENT else 13 if digest == FILES else 12 if digest == SPARSE else 11 if digest == NAVIGATION else 10 if digest == MIRROR else 9 if digest == RETRY else 8 if digest == TIMING else 7 if digest == INVITE else 6 if tagged else 5} still connected after {elapsed} ticks and {snapshots} frames,"
              " idle count resumes without status, physical Power works")
    else:
        print(f"PASS  0.3.4 reproduced native idle shutdown after {events[0][1] - released} ticks,"
              f" {events[0][1] - last_press} after returning to Menu, {snapshots} frames")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("module", type=Path, nargs="?", default=module_path("candidate"))
    run(parser.parse_args().module)
