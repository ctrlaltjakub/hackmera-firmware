"""Simulate Photo -> Play on a mixed card with a gap in its file numbers.

Set LEGACY8 and build the candidate. --baseline expects the lock on 0.3.11.
Use --replug ready or --replug chatter to test USB recovery on MOVI0047.
The camera generates both media samples on separate synthetic cards. Only
temporary test volumes are used. No personal media or physical devices.
"""
import argparse
from unittest.mock import patch

import checked_boot
import remote_video
from log_state import CFG, volume
from owner_same_card import tool
from remote_gallery_controls import BACK, DOWN, GALLERY, PLAY, SHUTTER, UP, thumbnail
from remote_gallery_recovery import recover
from remote_usb import menu, module_path, settle
from shooting import MENU
from virtual_card import blank


def samples():
    h = remote_video.start("candidate")
    for i, key in enumerate((PLAY, SHUTTER, SHUTTER)):
        h.send(h.packet(key))
        remote_video.advance(h, i, key)
        h.status((4, 5, 4)[i])
    avi = remote_video.verify(h)
    h = menu(trial="candidate")
    for key in (PLAY, SHUTTER):
        h.send(h.packet(key))
        settle(h, key)
        h.status(3)
    card = h.g.card
    dcim, _ = card.entry(card.root, b"DCIM       ")
    return avi, card.read_file(dcim, b"PICT0000JPG", 200000)


def image(single):
    avi, jpg = samples()
    with volume(blank()) as vol:
        tool(vol, "mmd", "::DCIM", "::SPIDCIM", "::RAW", "::HMETA")
        tool(vol, "mcopy", "-", "::HACK.BIN", data=module_path("candidate").read_bytes())
        tool(vol, "mcopy", "-", "::HACKMERA.DAT", data=CFG)
        # 44 photos, three movies and two sidecar pairs. Omitting number
        # 17 leaves MOVI0047 as the 47th file, not a zero-based index 46.
        for n in ((47,) if single else range(48)):
            if n == 17:
                continue
            if n in (4, 25, 47):
                tool(vol, "mcopy", "-", f"::DCIM/MOVI{n:04}.AVI", data=avi)
            else:
                tool(vol, "mcopy", "-", f"::DCIM/PICT{n:04}.JPG", data=jpg)
            if n in (2, 3):
                tool(vol, "mcopy", "-", f"::RAW/PICT{n:04}.DNG", data=b"II*\0"+bytes(range(256))*257)
                tool(vol, "mcopy", "-", f"::HMETA/PICT{n:04}.HMR", data=b"HMR1"+bytes(range(96)))
        with vol.open("rb") as f:
            return f.read(24 << 20)  # Keep all three movies beyond the usual 12 MiB fixture.


def run(baseline, single, replug=None):
    with patch.object(checked_boot, "fat", return_value=image(single)):
        h = menu(trial="candidate")
    g = h.g
    h.send(h.packet(PLAY))
    settle(h, PLAY)
    h.status(3)
    assert not h.locked and h.controls == 0xbe
    g.stream = False
    before, saved = len(g.card.commands), g.card.changes.copy()
    browser, media = g.get(0x91a4), g.get(0x9b74)

    def check(number):
        h.status(6)
        movie = number == 47
        name = b"MOVI0047.avi" if movie else b"PICT0046.jpg"
        assert bytes(g.cpu.mem_read(0x10b568, 36)).split(b"\0")[0] == b"C:\\DCIM\\"+name
        assert g.mode == GALLERY and g.get(browser+1) & 255 == 1 and not g.get(browser+4) & 255
        assert g.get(browser+10) & 65535 == g.get(media+4) & 65535 == (1 if single else 47)
        assert g.get(media+2) & 65535 == number and g.get(media+8) & 255 == (3 if movie else 1)
        if baseline and movie:
            assert h.locked and h.controls == 0x80 and not h.gallery
        else:
            assert not h.locked and h.controls == (0xa2 if single else 0xae if movie else 0xac)
            assert h.gallery == (0x30000 if movie else 0x10000) | number

    h.send(h.packet(PLAY))
    thumbnail(g, lambda: g.advance(360))
    check(47)
    g.advance(1501)
    check(47)
    h.snapshot(6)
    if not single:
        for key, number in ((UP, 46), (DOWN, 47)):
            if baseline:
                # The locked movie does not allow remote arrows.
                thumbnail(g, lambda: g.button(4 if key == UP else 3, 38, 195))
            else:
                h.send(h.packet(key))
                thumbnail(g, lambda: g.advance(210))
            check(number)
    if not baseline and not replug:
        h.send(h.packet(BACK))
        g.advance(250)
        h.status(2)
        assert g.mode == MENU and h.result == 2 and not h.locked
    assert not g.stopped and not h.transitions and 0x105 not in g.states
    assert not {24, 25}.intersection(g.card.commands[before:]) and g.card.changes == saved
    kind = "single" if single else "mixed"
    if replug:
        assert not h.locked and h.gallery == 0x3002f
        recover(h, replug, f"{kind} MOVI0047")
    else:
        print("PASS  MOVI0047", kind, "locked baseline" if baseline else "unlocked", "no writes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--baseline", action="store_true")
    mode.add_argument("--replug", choices=("ready", "chatter"))
    parser.add_argument("--single", action="store_true")
    run(**vars(parser.parse_args()))
