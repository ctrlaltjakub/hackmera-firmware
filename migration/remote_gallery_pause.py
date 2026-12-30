"""Reproduce the v008 AVI pause with no new display after the pause flag.
Run with the same setup as remote_gallery_movie.py. --baseline expects the
0.3.12-dev lock. All recordings and control transfers are simulated.
"""
import argparse

from remote_gallery_movie import BACK, SHUTTER, gallery, playback
from remote_navigation import symbols
from shooting import MENU


def run(baseline, physical=False):
    h = gallery(True)
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    browser = g.get(0x91a4)
    latest = symbols(g)["latest"]

    def flags():
        return g.get(browser+4) & 255

    with playback(g):
        h.send(h.packet(SHUTTER))
        g.advance(130)
        h.status(6)
        assert not h.locked and h.gallery == 0x04030000 and flags() == 4
        h.send(h.packet(SHUTTER))
        g.advance(122)
        h.status(6)
        views = len(h.visits)
        g.advance(45)
        h.snapshot(6)
        # Native v008 committed flag 12 after publishing its last frame.
        # Read the untouched frame metadata to prove this is the race.
        assert len(h.visits) == views and flags() == 12 and h.result == 2
        assert g.get(g.get(latest)+25608) == 0x04030000
        if baseline:
            assert h.locked and h.controls == 0x80 and h.gallery == 0x04030000
        else:
            assert not h.locked and h.controls == 0xa2 and h.gallery == 0x0c030000
            if physical:
                # The earlier remote Shutter must expire on a physical
                # resume even though its age is below the safety timeout.
                stale, tick = h.packet(SHUTTER), g.get(g.clock)
                g.set(0xc0000040, 0x7f)
                g.advance(36)
                g.set(0xc0000040, 0xff)
                g.advance(48)
                assert flags() == 4 and 0 < g.get(g.clock)-tick < 150
                h.send(stale)
                g.advance(20)
            else:
                h.send(h.packet(SHUTTER))
                g.advance(65)
            h.status(6)
            assert h.result == (4 if physical else 2) and not h.locked and h.gallery == 0x04030000
            assert flags() == 4 and len(h.visits) > views
            h.send(h.packet(BACK))
            g.advance(150)
            h.status(6)
            assert h.result == 2 and not h.locked and h.gallery == 0x30000 and not flags()

    if not baseline:
        h.send(h.packet(BACK))
        g.advance(250)
        h.status(2)
        assert h.result == 2 and g.mode == MENU and not h.locked
    assert not g.stopped and not h.transitions and 0x105 not in g.states
    assert not {24, 25}.intersection(g.card.commands[before:]) and g.card.changes == saved
    print("PASS  Pause without redraw,", "locked baseline" if baseline else "Resume, Stop and Back", "no SD writes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--baseline", action="store_true")
    mode.add_argument("--physical", action="store_true", help="Simulate native resume and an expired remote Shutter")
    run(**vars(parser.parse_args()))
