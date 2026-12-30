"""Replay a v008 Remote trial against the single known LAB runtime.

Opt in from the firmware root with LEGACY8 and OWNER_DIAGNOSTIC_IMAGE set
to the private local references, after building the isolated trial described
in docs/REMOTE.md. Run python3 -B migration/remote_owner.py.

Read only the pinned program prefix of the LAB image. The guest has
synthetic preferences, media and card, no installer and no restore file.
install_cycle.start models the short RAM handoff, which skips the early
diagnostic. The host checks USB descriptors, status and one frame. It
never mounts a volume or sends a gesture. This simulation cannot confirm
physical power-on, continued video, host support or real USB timings.
"""
from hashlib import sha256
import os
from pathlib import Path
import struct
from unittest.mock import patch

from battery_live import report
from checked_boot import delayed_mount
from install_cycle import card_image, file_on_card, start, verify_media, UPGRADE
from loader_scope import LOADER
from pack import fingerprint
from remote_usb import Host, module_path
from shooting import MENU, PHOTO, START
from update_evidence import LENGTH
from usb_start import Link, POWER, RESET


LAB = "2447244ada4a993e2563a58017d21cbb1007b0e0f9e561a711475cdf0c824da0"
DISK, DIRECT = 0x11fb28, 0x1a2130
CONTACTS, UP_ONLY, RELEASED = 0xc0000000, 12, 28
BUILD = Path("build/hybrid")


def inputs(candidate=False):
    if not os.getenv("OWNER_DIAGNOSTIC_IMAGE") or not os.getenv("LEGACY8"):
        raise SystemExit("Set OWNER_DIAGNOSTIC_IMAGE and LEGACY8 to the local reference files")
    path = Path(os.environ["OWNER_DIAGNOSTIC_IMAGE"])
    if not path.is_file() or path.stat().st_size not in (LENGTH, 0x200000):
        raise ValueError("Expected a regular local LAB program or chip image")
    with path.open("rb", buffering=0) as f:
        image = f.read(LENGTH)
    if len(image) != LENGTH or sha256(image).hexdigest() != LAB:
        raise ValueError("Unrecognized LAB program")
    assert image[LOADER] == (BUILD / "loader.arm").read_bytes()
    module_file = module_path("candidate" if candidate else True)
    symbols = module_file.with_suffix(".map").read_text().split()
    assert "remote_prepare" in symbols and ("restore_apply" in symbols) == candidate
    module = module_file.read_bytes()
    expected = b"0.3.14-dev" if candidate else b"0.3.3-dev"
    assert len(module) == 65536 and expected+b"\0" in module
    print(f"v008 LAB with {module_file.name} SHA-256 {sha256(module).hexdigest()}", flush=True)
    return image.ljust(0x180000, b"\xff") + b"\x6d"*0x80000, module


def boot(chip, module, screen, late=False):
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[9] = {MENU: 0, PHOTO: 1}[screen]
    struct.pack_into("<I", cfg, 4, fingerprint(cfg[8:]))
    volume = card_image({"HACK.BIN": module, "HACKMERA.DAT": cfg})
    g = start(chip, volume, module)
    if late:
        delayed_mount(g)
    g.advance(780)
    expected = [START, MENU, PHOTO] if late and screen == PHOTO else [START, screen]
    assert g.states == expected and not g.stopped, g.states
    reads, started, page = g.board
    assert reads and len(started) == 1 and page() == 1
    assert g.calls.count(0x21624) == 1 and UPGRADE not in g.calls
    sector, n = file_on_card(g.card, g.card.root, b"HACKLOG TXT")
    assert 0 < n <= 512
    log = g.card.read(sector)[:n]
    version = b"0.3.14-dev" if b"0.3.14-dev\0" in module else b"0.3.3-dev"
    assert log.startswith(b"Hackmera "+version+b" ") and b"Ready. Films " in log
    assert b"Applied config %08x." % fingerprint(cfg[8:]) in log
    if screen == PHOTO:
        # Direct startup skips the menu where the model releases Power.
        g.power = 0x20
        g.stream = True
        g.advance(136, 66000)
        g.stream = False
        assert len(g.preview.displayed) >= 6 and g.mode == PHOTO
    return g, log


def quiet(g, chip, before):
    first, sectors = before
    assert not {24, 25}.intersection(g.card.commands[first:]) and g.card.changes == sectors
    assert not g.storage.erases and not g.storage.pages
    assert not g.storage.left and not g.storage.pending and not g.stopped
    assert g.storage.data[:0x170000] == chip[:0x170000]
    assert g.storage.data[0x180000:] == chip[0x180000:]
    verify_media(g.card)


def disk(h, log, *, up="none"):
    g = h.g
    clocks = h.clocks
    assert up in ("none", "held", "probe", "disk")
    if up == "held":
        assert g.mode == PHOTO
        g.set(CONTACTS, UP_ONLY)
        g.advance(32)
        assert g.mode == PHOTO
    g.power = POWER
    if clocks == 0:
        h.wait_for_reset()
    else:
        g.advance(95)  # As in remote_replug, the trial already started USB once.
    assert h.clocks == clocks + 1 and not g.get(DISK)
    if up == "probe":
        # The ordinary probe has started. A late Up press cannot select Remote.
        g.set(CONTACTS, UP_ONLY)
        g.advance(32)
    h.event(RESET)
    h.request(1, 18, capture=False)
    g.advance(170)
    if up in ("held", "probe"):
        g.set(CONTACTS, RELEASED)
        g.advance(50)
    assert h.clocks == clocks + 2 and g.get(DISK) == 1 and not g.get(DIRECT)
    h.event(RESET)
    assert h.request(1, 18)[8:12] == bytes.fromhex("3f1b0183")
    assert h.request(2, 32)[13:17] == bytes((2, 8, 6, 80))
    report(h, 0x30e if log.startswith(b'Hackmera 0.3.14-dev ') else 0x303)
    if up == "disk":
        # Drive the contact directly. The disk task may suspend key scans.
        g.set(CONTACTS, UP_ONLY)
        g.advance(38)
        g.set(CONTACTS, RELEASED)
        g.advance(50)
        assert h.clocks == clocks + 2 and not g.get(DIRECT)
        report(h, 0x30e if log.startswith(b'Hackmera 0.3.14-dev ') else 0x303)
    panel, sensor, config, link = struct.unpack_from("<HH4xII", h.output, 4)
    assert (panel, sensor) == (0x9109, 0x140a)
    assert link and b"Link %08x." % link in log
    assert b"Applied config %08x." % config in log


def ordinary(chip, module, screen, *, late=False, up="none"):
    g, log = boot(chip, module, screen, late)
    before = len(g.card.commands), g.card.changes.copy()
    disk(Link(g), log, up=up)
    quiet(g, chip, before)
    mode = "Photo" if screen == PHOTO else "Menu"
    print(f"PASS  LAB {mode}, late card={late}, Up={up}, disk + same-boot HLK1", flush=True)


def menu(chip, module, screen):
    g, log = boot(chip, module, screen)
    if screen == PHOTO:
        # A simulated short Power press returns from preview to the menu.
        g.power = 0x21
        g.advance(38)
        g.power = 0x20
        g.advance(200)
        assert g.states == [START, PHOTO, MENU] and not g.stopped
    return g, log


def remote(chip, module, screen):
    g, log = menu(chip, module, screen)
    before = len(g.card.commands), g.card.changes.copy()
    h = Host(g, trial=True)
    h.connect()
    h.ready()
    h.snapshot(2)
    g.advance(160)
    assert not h.command and not h.transitions and not g.get(DISK)
    quiet(g, chip, before)
    idle, _ = menu(chip, module, screen)
    idle.advance(g.get(g.clock) - idle.get(idle.clock) + 4)
    assert idle.storage.preference_pages == g.storage.preference_pages == [0x170000, 0x170100]
    assert idle.storage.data == g.storage.data
    route = "Photo to Menu" if screen == PHOTO else "Menu"
    print(f"PASS  LAB {route} + Up, HMR1 frame, no disk, chip matches idle", flush=True)

    g.power = 0x20
    g.advance(215)
    assert not g.get(0x11998c) and not g.get(DIRECT) and not g.get(DISK)
    # The disk service uses scheduled USB events.
    with patch.object(h, "event", Link.event.__get__(h)):
        disk(h, log)
    quiet(g, chip, before)
    print("PASS  LAB replug without Up, disk + same-boot HLK1, no SD writes", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    import argparse
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--candidate-remote", action="store_true")
    chip, module = inputs(parser.parse_args().candidate_remote)
    ordinary(chip, module, PHOTO)
    ordinary(chip, module, PHOTO, late=True)
    ordinary(chip, module, PHOTO, up="held")
    ordinary(chip, module, MENU)
    ordinary(chip, module, MENU, up="probe")
    ordinary(chip, module, MENU, up="disk")
    remote(chip, module, MENU)
    remote(chip, module, PHOTO)
