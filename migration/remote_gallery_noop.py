"""Reproduce the v008 static-screen lock after an ignored key. Run from
the firmware root with PYTHONPATH=migration and the simulated candidate kit.
The --baseline variant expects the lock. Otherwise it tests safe recovery.
"""
import argparse

from remote_gallery_recovery import gallery, GALLERY
from shooting import MENU


def run(baseline, movie, local):
    h = gallery(movie)
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    mask = h.controls
    stale = h.packet(5)
    views = len(h.visits)
    if local:
        # Short Play has no stock action on a stopped gallery item.
        g.button(2, 24, 70)
        h.send(stale)
        h.status(6)
        assert h.result in (3, 4)
    else:
        # A one-item list has nowhere to move. A revised candidate can
        # disable this gesture or leave it as a harmless no-op.
        assert movie
        h.send(h.packet(2))
    g.advance(215)
    h.snapshot(6)
    assert g.mode == GALLERY and not g.stopped and not h.transitions
    print("Physical Play" if local else "Remote Up", "state", hex(h.controls),
          "result", h.result, "new display frames", len(h.visits) - views, flush=True)
    if baseline:
        assert len(h.visits) == views and h.locked and h.controls == 0x80
    else:
        assert not h.locked and h.controls == mask
        h.send(h.packet(5))
        g.advance(250)
        h.snapshot(2)
        assert g.mode == MENU and h.result == 2
    assert g.card.changes == saved and not {24, 25}.intersection(g.card.commands[before:])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    args = argparse.ArgumentParser(allow_abbrev=False)
    args.add_argument("--baseline", action="store_true")
    args.add_argument("--case", choices=("single", "physical", "empty"), default="single")
    options = args.parse_args()
    run(options.baseline, options.case != "empty", options.case != "single")
