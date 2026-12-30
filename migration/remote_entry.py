"""Test one-shot USB Remote entry from a v008 photo-start camera.

Set LEGACY8 and pass --candidate-remote [MODULE]. To replay the same hold on
the previous build, pass --expect-legacy with the exact 0.3.6 module.
Only the switches, cable, virtual controllers and synthetic card are inputs.
The host checks descriptors but never mounts or writes a volume.
"""
import argparse
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from checked_boot import check
from pack import fingerprint
from remote_input import CONTACTS
from remote_usb import Host, cursor, module_path, settle
from shooting import MENU, PHOTO, START
from usb_start import Link, POWER, RESET


PREVIOUS = "f45046684ac81f2edcc23f53f8d92945a1760656815def1a17a61b1c93d65391"
# Top 14 RGB565 rows with "REMOTE - CONNECT USB" at (17, 3) in yellow on black.
BANNER = "9627b92a6eb109ee54764e970fbe2b778f82cd54ff98d853f6609bc8529eb9de"
PROBE, DISK, DIRECT = 0x655c, 0x11fb28, 0x1a2130


def photo_menu(module):
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[9] = 1  # Start in Photo.
    cfg[4:8] = fingerprint(cfg[8:]).to_bytes(4, "little")
    g, reads = check(module, {"HACKMERA.DAT": bytes(cfg)}, target=PHOTO)
    assert reads and g.mode == PHOTO
    before = len(g.card.commands), g.card.changes.copy()
    g.power = 0x20
    g.stream = True
    g.advance(136, 66000)
    assert len(g.preview.displayed) >= 6
    g.stream = False
    h = Host(g, "candidate")
    banners = []

    def submitted(cpu, pc, n, data):
        if g.mode == MENU:
            frame = cpu.reg_read(UC_ARM_REG_R0)
            top = cpu.mem_read(frame, 160 * 14 * 2)
            banners.append(sha256(top).hexdigest() == BANNER)

    # Inspect only the current Menu header at the native display submission.
    g.cpu.hook_add(UC_HOOK_CODE, submitted, None, 0x153cc, 0x153cc)
    # Use the actual switch and wait for a displayed Menu frame.
    g.power = 0x21
    g.advance(38)
    g.power = 0x20
    g.advance(201)
    assert g.states == [START, PHOTO, MENU] and not g.stopped
    assert banners and not banners[-1] and cursor(g) == 1
    return h, before, banners


def disk(h, probes=1):
    g = h.g
    initial = h.clocks
    assert h.transitions == [PROBE]*probes and g.get(DIRECT) and not g.get(DISK)
    h.event(RESET)
    h.request(1, 18, capture=False)
    g.advance(170)
    assert h.transitions == [PROBE]*probes + [0x21eac, 0x6670] and h.clocks == initial + 1
    assert g.get(DISK) == 1 and not g.get(DIRECT)
    with patch.object(h, "event", Link.event.__get__(h)):
        h.event(RESET)
        device = h.request(1, 18)
        cfg = h.request(2, 32)
    assert device[8:12] == bytes.fromhex("3f1b0183") and cfg[13:17] == bytes((2, 8, 6, 80))


def remote(h, banners):
    g = h.g
    assert not h.transitions, "Ordinary disk probe started despite the Menu hold"
    h.event(RESET)
    h.enumerate()
    h.ready()
    assert not banners[-1]
    assert h.selection == cursor(g) == 1 and h.controls & 0x10
    h.send(h.packet(4))  # Play must open the selected Photo preview.
    settle(h, 4)
    h.status(3)
    assert h.result == 2 and not h.locked and g.states == [START, PHOTO, MENU, PHOTO]
    assert not h.transitions and h.clocks == 1 and not g.get(DISK)


def run(module, case):
    h, (commands, saved), banners = photo_menu(module)
    g = h.g
    if case == "tap":
        g.button(4, 38, 201)
        assert cursor(g) == 3
    elif case == "simultaneous":
        g.set(CONTACTS, 4)  # Up and Down together must never arm Remote.
        g.advance(241)
        g.set(CONTACTS, 28)
        g.advance(201)
    elif case != "ordinary":
        # The guest clock is 100 Hz. advance(n) supplies n-1 timer interrupts.
        g.button(4, 241, 201)
        assert g.mode == MENU and cursor(g) == 1
        if case != "legacy":
            assert banners[-1], "Missing Menu prompt after holding Up"
    if case == "cancel":
        g.button(3, 38, 101)  # Down cancels the invitation and still moves the cursor.
        assert cursor(g) == 2
    if case == "late":
        # The long press arms around tick 190 in this fixture. Connect at
        # tick 2160. The native 18-sample probe finishes after the deadline.
        g.advance(1721)
    if case == "expired":
        g.advance(1901)  # Over 20 seconds after release, and longer since arming.
    if case == "chatter":
        # Neither edge lasts long enough to reach the camera's USB probe.
        g.power = POWER
        g.advance(11)
        g.power = 0x20
        g.advance(11)
    assert g.get(CONTACTS) & 28 == 28 and g.power == 0x20
    assert not h.clocks and not h.transitions and not g.get(DISK)
    if case in ("legacy", "ordinary", "tap", "simultaneous"):
        assert not any(banners)
    expect_remote = case in ("armed", "late", "chatter")
    assert banners[-1] == expect_remote
    g.power = POWER
    g.advance(120)
    assert h.clocks == 1, f"No USB controller startup for {case}"
    if expect_remote:
        remote(h, banners)
    else:
        disk(h)
    if case == "chatter":
        # The invitation must be spent. A new cable must restore ordinary USB.
        h.send(h.packet(5))
        settle(h, 5)
        g.power = 0x20
        g.advance(201)
        assert not g.get(DIRECT) and not g.get(DISK)
        g.power = POWER
        g.advance(120)
        disk(h)
    assert not g.stopped and not g.storage.pending and not g.storage.left
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    mode = "Remote and Play opened Photo" if expect_remote else "storage"
    if case == "chatter":
        mode += ", second connection opened storage"
    print(f"PASS  Photo to Menu, {case}, {mode}, no SD writes", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    profile = parser.add_mutually_exclusive_group(required=True)
    profile.add_argument("--candidate-remote", type=Path, nargs="?", metavar="MODULE",
                         const=module_path("candidate"))
    profile.add_argument("--expect-legacy", type=Path, metavar="MODULE")
    args = parser.parse_args()
    path = args.expect_legacy or args.candidate_remote
    assert path.is_file() and path.stat().st_size == 65536
    module = path.read_bytes()
    if args.expect_legacy:
        assert sha256(module).hexdigest() == PREVIOUS
        run(module, "legacy")
    else:
        for case in ("armed", "cancel", "ordinary", "tap", "simultaneous",
                     "chatter", "late", "expired"):
            run(module, case)
