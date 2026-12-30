"""Replay a missed USB setup on returning from Remote on the Fairphone 6.

The physical card reported stable power, one early bus reset, no SETUP,
and the end of the original probe at tick 107. Only the USB controller,
cable and buttons are inputs. Do not mount or write the guest disk.
"""
from pathlib import Path
from hashlib import sha256
import struct
from remote_entry import DIRECT, DISK, PROBE, disk, photo_menu
from remote_probe import BATTERY, STABLE, V038
from remote_timing import read
from shooting import MENU
from usb_start import POWER, RESET


def run(module, case):
    h, (commands, saved), banners = photo_menu(module)
    g = h.g
    if case != "no Remote":
        g.button(4, 241, 201)
        assert banners[-1]
        g.power = POWER
        g.advance(120)
        h.event(RESET)
        h.enumerate()
        h.ready()
        h.snapshot(2)
        assert h.clocks == 1 and not h.transitions
    g.power = BATTERY
    g.advance(502)
    assert not g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)
    g.power = POWER
    for _ in range(90):
        g.advance(2)
        if g.get(DIRECT):
            break
    assert h.transitions == [PROBE] and g.get(DIRECT) and not g.get(DISK)
    h.event(RESET)
    if case == "press":
        g.button(3, 20, 23)
    if case == "power loss":
        g.power = BATTERY
    if case == "two resets":
        g.advance(53)
        h.event(RESET)
    g.advance(205)
    again = case in ("host ready", "stays silent")
    assert h.transitions == [PROBE]*(1+again), (case, h.transitions, g.mode, g.get(DIRECT))
    if again:
        assert g.get(STABLE) and g.get(DIRECT) and not g.get(DISK)
        if case == "host ready":
            disk(h, probes=2)
            g.advance(340)
            words = struct.unpack("<16I", read(h, 2))
            assert words[1] == 1 and words[5] == 1 and 100 <= words[4]-words[3] < 170 and words[6]-words[3] <= 5, words
            assert words[7] == words[13] == 1, words
            print("  missed and connected", words[2:14], flush=True)
        else:
            h.event(RESET)
            g.advance(400)
            assert h.transitions == [PROBE, PROBE] and not g.get(DIRECT) and not g.get(DISK)
    else:
        g.advance(240)
        assert h.transitions == [PROBE] and not g.get(DIRECT) and not g.get(DISK)
        assert g.mode == MENU
    assert not g.stopped and not g.storage.pending and not g.storage.left
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    print("PASS", case, flush=True)


if __name__ == "__main__":
    import sys
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    if len(sys.argv)>1:
        image=Path(sys.argv[1]).read_bytes()
        assert sha256(image).hexdigest()==V038
        run(image, "baseline miss")
    else:
        image=Path("build/hybrid/v008.arm").read_bytes()
        for case in ("host ready", "stays silent", "power loss", "press", "two resets", "no Remote"):
            run(image, case)
