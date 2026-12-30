"""Simulated hybrid v008 remote video controls. Set LEGACY8 and run from the
firmware root with PYTHONPATH=migration and the candidate kit built. No device,
disk export, UI state edits or hardware-derived camera data. The peripheral
model tests control and refresh behavior, not decoded pixels or audio quality.
"""
from contextlib import contextmanager
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE

from preview import DMA, RESIZE
from remote_gallery_recovery import GALLERY, gallery
from remote_video import read_movie
from shooting import MENU

DECODER, TIMER_B, SPEAKER = 0xd0400000, 0xc0020020, 0xc00e0004
SHUTTER, UP, DOWN, PLAY, BACK = 1, 2, 3, 4, 5


@contextmanager
def playback(g):
    pending, audio = set(), {}
    feed, transfer = g.preview.feed, g.preview.transfer

    def request(cpu, kind, addr, size, value, data):
        if addr in (DECODER+0x12c4, DECODER+0x12cc):
            g.set(addr+20, (value+15) & ~15)
        elif addr == DECODER+0x23c0 and value & 2:
            pending.add(52)
        elif addr == RESIZE and value & 1:
            pending.add(32)

    def speaker(board, addr, control):
        if control == 0x554d:
            assert board.get(addr+8) == SPEAKER
            audio[addr] = board.get(board.clock)+25
            return
        if control == 0x200:
            audio.pop(addr, None)
        transfer(board, addr, control)

    def complete(board):
        feed(board)
        # Approximate speaker buffer completion every quarter second. The
        # default preview model only completes the first submitted buffer.
        for addr, due in audio.items():
            if board.get(board.clock) >= due:
                audio[addr] += 25
                board.preview.queued |= 1 << ((addr-DMA)//64)
        # Timer B drives movie playback. Supply one event per simulated tick.
        if board.get(TIMER_B) & 0x6000 == 0x6000 and not board.get(0xd0100030) & (1<<15):
            board.set(TIMER_B, 0xe061)
            board.pending.append(49)
        if 52 in pending and board.get(DECODER+0x23e0) & 2:
            pending.remove(52)
            board.set(DECODER+0x23e4, 2)
            board.pending.append(52)
        if 32 in pending:
            pending.remove(32)
            board.set(RESIZE+0x84, 0x28002)
            board.pending.append(32)

    hooks = [g.cpu.hook_add(UC_HOOK_MEM_WRITE, request, None, addr, addr)
             for addr in (DECODER+0x12c4, DECODER+0x12cc, DECODER+0x23c0, RESIZE)]
    try:
        with patch.object(g.preview, "feed", complete), patch.object(g.preview, "transfer", speaker):
            yield
    finally:
        for hook in hooks:
            g.cpu.hook_del(hook)


def run():
    h = gallery(True)
    g = h.g
    before, saved = len(g.card.commands), g.card.changes.copy()
    avi = read_movie(g.card)
    browser = g.get(0x91a4)

    def flags():
        return g.get(browser+4) & 255

    def gesture(key, expect):
        h.send(h.packet(key))
        for _ in range(20):
            g.advance(9)
            h.status(6)
            if flags() == expect and not h.locked and h.result == 2:
                break
        assert h.result == 2 and not h.locked and flags() == expect, (key, expect, flags(), h.result, h.locked)
        assert h.controls == 0xa2 and h.gallery == (expect << 24 | 0x30000)
        h.snapshot(6)
        print("PASS  remote", key, "playback flags", expect, "controls", hex(h.controls), flush=True)

    def refuse(key, held=0):
        prior = flags()
        h.send(h.packet(key, held))
        h.status(6)
        assert h.result == 5 and not h.locked and flags() == prior

    thumb = h.snapshot(6)[2]
    refuse(PLAY)
    refuse(PLAY, 1)
    with playback(g):
        gesture(SHUTTER, 4)
        playing = len(h.visits)
        g.advance(53)
        h.status(6)
        assert g.mode == GALLERY and len(h.visits) > playing and h.controls == 0xa2
        refuse(UP)
        refuse(DOWN)
        refuse(PLAY)
        gesture(SHUTTER, 12)
        g.advance(34)
        paused = len(h.visits)
        g.advance(45)
        h.status(6)
        assert flags() == 12 and h.controls == 0xa2 and len(h.visits) == paused
        refuse(PLAY, 1)
        refuse(SHUTTER, 1)
        gesture(SHUTTER, 4)
        resumed = len(h.visits)
        g.advance(53)
        h.status(6)
        assert len(h.visits) > resumed and h.controls == 0xa2
        gesture(BACK, 0)
        # Video stop can briefly expose flag 0 before the gallery requests
        # its next thumbnail. Wait for that frame, never retry a gesture.
        g.advance(75)
        assert h.snapshot(6)[2] == thumb and h.controls == 0xa2 and not flags()
    h.send(h.packet(BACK))
    g.advance(250)
    h.snapshot(2)
    assert h.result == 2 and g.mode == MENU and not g.stopped and not h.transitions
    assert 0x105 not in g.states and read_movie(g.card) == avi
    assert not {24, 25}.intersection(g.card.commands[before:]) and g.card.changes == saved
    print("PASS  Shutter plays, pauses and resumes. Back stops then leaves. No SD writes.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    run()
