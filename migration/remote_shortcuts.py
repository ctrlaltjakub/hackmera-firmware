"""Compare HKS1 shortcuts to v008 button presses on a virtual card."""
from remote_navigation import acknowledge, press, symbols, watch_settings
from remote_usb import cursor, menu, settle
from shooting import MENU, PHOTO, VIDEO


def quick(physical):
    h = menu(2, trial="candidate")
    g = h.g
    addr = symbols(g)
    drawn = watch_settings(g)
    saved, start = g.card.changes.copy(), len(g.card.commands)
    assert h.shortcuts == 0x1000 and cursor(g) == 2

    if physical:
        g.button(2, 255, 100)
        g.stream = True
        g.advance(120)
    else:
        # A physical Menu move invalidates a hold, even when both
        # selections would open the same Quick settings page.
        stale = h.packet(4, 1)
        g.button(4, 38, 100)
        h.send(stale)
        g.advance(80)
        h.status(2)
        assert h.result in (3, 4) and cursor(g) == 1 and g.mode == MENU
        press(h, 3, 2, ticks=140)
        assert cursor(g) == 2
        h.send(h.packet(4, 1))
        settle(h, 4)
    h.status(11)
    assert h.shortcuts == 2 and h.controls == 0xbc
    assert g.mode == PHOTO and g.get(addr["menu"]) == 0 and 15 in drawn
    # If a real Shutter closes the panel, a delayed phone Shutter
    # must not take a picture on the newly visible Photo screen.
    stale = h.packet(1)
    g.set(0xc0000040, 0x7f)
    g.advance(36)
    g.set(0xc0000040, 0xff)
    g.advance(155)
    if not physical:
        assert h.result == 2
        h.send(stale)
        g.advance(90)
        h.status(3)
        assert h.result == 4 and g.get(addr["menu"]) == 0xffffffff
        press(h, 2, 11, held=1)
        press(h, 1, 3)
    h.status(3)
    assert h.shortcuts == 0x1000 and h.controls == 0xbe and g.mode == PHOTO
    assert g.get(addr["menu"]) == 0xffffffff
    assert saved == g.card.changes and not {24, 25}.intersection(g.card.commands[start:])

    def state():
        return bytes(g.cpu.mem_read(addr["state"], 28))

    before = state()
    if physical:
        g.button(2, 260, 480)
        h.status(3)
    else:
        # Expired and locked holds must never become taps into Gallery.
        g.advance(165)
        press(h, 4, 3, held=1, result=4)
        g.set(0xc0000000, 12)
        h.status(3)
        assert h.locked and not h.shortcuts
        g.set(0xc0000000, 28)
        press(h, 4, 3, held=1, result=5)
        assert state() == before and saved == g.card.changes
        hold = h.packet(4, 1)
        h.send(hold)
        h.send(hold, True)
        acknowledge(h, 4, 3)
    assert not h.locked and not h.transitions and not g.stopped
    assert state()[21] == (before[21] + 1) % 3 and saved != g.card.changes
    assert g.get(addr["state"] + 12) == int.from_bytes(before[12:16], "little") + 1
    return state()


def video(physical):
    h = menu(2, trial="candidate")
    g = h.g
    h.send(h.packet(4))
    settle(h, 4)
    h.status(4)
    assert h.shortcuts == 16 and h.controls == 0xa2 and g.mode == VIDEO
    saved, start = g.card.changes.copy(), len(g.card.commands)
    if not physical:
        press(h, 4, 4, held=1, result=5)
        g.advance(165)
        press(h, 4, 4, result=4)
    g.stream = False
    if physical:
        g.button(2, 38, 350)
    else:
        press(h, 4, 6, ticks=350)
    h.status(6)
    assert not h.locked and h.gallery == 0x40000 and h.controls == 0xa0 and not h.shortcuts
    press(h, 4, 6, held=1, result=5)
    assert not h.transitions and not g.stopped
    assert saved == g.card.changes and not {24, 25}.intersection(g.card.commands[start:])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    assert quick(True) == quick(False)
    print("PASS  Menu hold Play, close with Shutter, one flash change, stale and duplicate keys")
    for physical in (True, False):
        video(physical)
    print("PASS  Physical and remote Play open Gallery only from idle Video")
