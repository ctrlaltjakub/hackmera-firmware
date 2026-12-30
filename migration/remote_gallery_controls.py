"""Simulated hybrid v008 remote gallery gestures. Run with LEGACY8 set,
PYTHONPATH=migration and the candidate kit built. The sensor, decoder and
scaler supply synthetic data or completions. No physical I/O or image export.
"""
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE

from preview import RESIZE
from remote_usb import menu, settle
from shooting import MENU

GALLERY = 0x104
PLAY, UP, DOWN, BACK, SHUTTER = 4, 2, 3, 5, 1
DECODER = 0xd0400000


def thumbnail(g, action):
    # As in remote_gallery_recovery.video_thumbnail, simulate one decoder
    # and one scaler completion. Wait for fresh geometry on each selection
    # so a previous thumbnail's latched start bit cannot fire twice.
    completed = []
    feed = g.preview.feed

    def dimensions(cpu, kind, addr, size, value, data):
        if addr in (DECODER+0x12c4, DECODER+0x12cc):
            g.set(addr+20, (value+15) & ~15)
            if addr == DECODER+0x12cc:
                completed.append("geometry")

    def complete(board):
        feed(board)
        if completed == ["geometry"] and g.get(DECODER+0x23c0) & 2:
            assert not g.get(0xd0100030) & (1 << 12)
            assert g.get(DECODER+0x23e0) & 2
            g.set(DECODER+0x23e4, 2)
            g.pending.append(52)
            completed.append("decode")
        elif len(completed) == 2 and g.get(RESIZE) & 1:
            assert not g.get(0xd0100054) & 1
            assert g.get(RESIZE+8) == 111 and g.get(RESIZE+12) == 79
            g.set(RESIZE+0x84, 0x28002)
            g.pending.append(32)
            completed.append("scale")

    hook = g.cpu.hook_add(UC_HOOK_MEM_WRITE, dimensions, None, DECODER+0x12c4, DECODER+0x12cc)
    try:
        with patch.object(g.preview, "feed", complete):
            action()
    finally:
        g.cpu.hook_del(hook)
    assert completed == ["geometry", "decode", "scale"], completed


def run():
    h = menu(trial="candidate")
    g = h.g
    h.send(h.packet(PLAY))
    settle(h, PLAY)
    for index in range(3):
        h.status(3)
        assert not h.locked and h.controls == 0xbe and h.result == 2
        # The standard Photo model provides a scan for one shutter at a time.
        g.preview.sent, g.preview.strips = False, 0
        h.send(h.packet(SHUTTER))
        settle(h, SHUTTER)
        dcim, _ = g.card.entry(g.card.root, b"DCIM       ")
        assert g.card.read_file(dcim, f"PICT{index:04d}JPG".encode(), 200000)
    print("PASS  three synthetic JPEGs captured using remote Shutter", flush=True)
    commands, saved = len(g.card.commands), g.card.changes.copy()
    browser, media = g.get(0x91a4), g.get(0x9b74)

    def check(index, result=2):
        h.status(6)
        assert h.navigation and h.gallery == (1 << 16 | index)
        assert h.result == result and not h.locked and h.controls == 0xac, (index, h.result, h.locked, hex(h.controls))
        assert g.mode == GALLERY and g.get(browser+1)&255 == 1 and not g.get(browser+4)&255
        assert g.get(browser+10)&65535 == g.get(media+4)&65535 == 3
        assert g.get(media+8)&255 == 1 and g.get(media+2)&65535 == index
        name = bytes(g.cpu.mem_read(0x10b568, 36)).split(b"\0")[0]
        assert name == f"C:\\DCIM\\PICT{index:04d}.jpg".encode(), name

    def tap(key, index):
        h.send(h.packet(key))
        thumbnail(g, lambda: g.advance(325 if key == PLAY else 145))
        check(index)
        print("PASS  remote", key, "selected index", index, flush=True)

    h.status(3)
    g.stream = False
    tap(PLAY, 2)
    h.snapshot(6)
    for key, hold in ((PLAY, 1), (PLAY, 0), (SHUTTER, 0), (UP, 1), (BACK, 1), (0, 0)):
        h.send(h.packet(key, hold))
        g.advance(12)
        check(2, 5)
    print("PASS  holds, Play, Shutter and Power rejected on photo", flush=True)
    tap(UP, 1)
    tap(DOWN, 2)
    tap(DOWN, 0)
    tap(UP, 2)
    stale = h.packet(DOWN)
    tick = g.get(g.clock)
    thumbnail(g, lambda: g.button(4, 24, 93))
    assert 0 < g.get(g.clock) - tick < 150
    h.send(stale)
    g.advance(45)
    check(1, 4)
    h.snapshot(6)
    print("PASS  physical Up changed photo and expired the outstanding remote tap", flush=True)
    h.send(h.packet(BACK))
    g.advance(250)
    h.snapshot(2)
    assert h.result == 2 and not h.locked and g.mode == MENU and not g.stopped
    assert not h.transitions and 0x105 not in g.states
    assert g.card.changes == saved and not {24, 25}.intersection(g.card.commands[commands:])
    print("PASS  Back to menu, no deletion screen or SD writes", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    run()
