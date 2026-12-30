"""Exercise the 0.3.14 HPR2 USB probe history after a Remote session.

Run from the firmware root with LEGACY8 and build/hybrid/v008.arm.
Only the emulated camera, synthetic FAT card and injected host events are
used. Compare timestamps to independent v008 execution traces on that boot,
not wall time or observations of a physical USB host.
"""
from hashlib import sha256
from pathlib import Path
import struct

from unicorn import UC_HOOK_CODE

from pack import fingerprint
from remote_entry import DIRECT, DISK, PROBE, disk, photo_menu
from remote_probe import BATTERY, STABLE
from usb_start import Link, POWER, RESET, SETUP, USB


V0314 = "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"


def read(h, value, index=0x484d, length=64):
    h.g.set(USB+0x34c, 2)
    assert not h.requests
    h.requests.extend([value << 16 | 0x4bc0, length << 16 | index])
    h.receiving = True
    h.output.clear()
    Link.event(h, SETUP)  # Normal disk mode, not Remote's control endpoint.
    h.receiving = False
    assert not h.requests and not h.lanes
    data = bytes(h.output)
    if data:
        assert len(data) == length == 64
        assert fingerprint(data[:60]) == int.from_bytes(data[60:], "little")
    return data


def run(module, failures):
    h, (commands, saved), banners = photo_menu(module)
    g = h.g
    g.button(4, 241, 201)
    assert banners[-1]
    g.power = POWER
    g.advance(120)
    h.event(RESET)
    h.enumerate()
    h.ready()
    h.snapshot(2)
    assert h.clocks == 1 and not h.transitions

    starts, ends, resets, setups, waits = [], [], [], [], []

    def observe(cpu, pc, n, events):
        events.append(g.get(g.clock))

    # Native probe entry and return, bus reset handler, SETUP callback and
    # delay(1) inside the original bounded poll. No guest state changes.
    for pc, events in ((PROBE, starts), (0x6668, ends), (0x2add8, resets),
                       (0x652c, setups), (0x65e8, waits)):
        g.cpu.hook_add(UC_HOOK_CODE, observe, events, pc, pc)

    drops = 0
    failed = (0,)*6
    for attempt, case in enumerate((*failures, "storage")):
        g.power = BATTERY
        g.advance(226)
        drops += 1
        assert not g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)
        assert g.get(0x6a8c) == 0x2adfc
        h.transitions.clear()
        rise = g.get(g.clock)
        g.power = POWER
        g.advance(101)
        assert h.clocks == attempt+2 and h.transitions == [PROBE]
        assert g.get(DIRECT) and g.get(STABLE) and not g.get(DISK)
        if case == "storage":
            disk(h)
        else:
            if case == "resets":
                h.event(RESET)
                g.advance(31)
                h.event(RESET)
            elif case == "drops":
                h.event(RESET)
                for _ in range(2):
                    g.power = BATTERY
                    g.advance(31)
                    assert g.get(STABLE)
                    drops += 1
                    rise = g.get(g.clock)
                    g.power = POWER
                    g.advance(21)
            g.advance(161)
            assert not setups and len(waits) == 101*(attempt+1)
            assert not g.get(DIRECT) and not g.get(DISK) and g.get(STABLE)
        assert len(starts) == len(ends) == attempt+1 and g.get(0x6a8c) == 0x2adfc
        start, end = starts[-1], ends[-1]
        bus = [t for t in resets if start <= t <= end]
        assert len(bus) == {"silent": 0, "resets": 2, "drops": 1, "storage": 1}[case]
        sample = (rise, start, end, len(bus), bus[-1] if bus else 0, drops)
        if case != "storage":
            failed = sample

    assert len(setups) == 1 and start <= setups[0] <= end
    # The native disk transition can save preferences. Snapshot only after
    # that transition, then require read-only diagnostic queries.
    g.advance(601)
    assert not g.storage.pending and not g.storage.left
    chip = bytes(g.storage.data)
    link = read(h, 1)
    assert link[:4] == b"HLK1"
    assert not read(h, 4) and not read(h, 2, index=0) and not read(h, 2, length=63)
    counters = read(h, 3)
    assert counters[:12] == b"HFM1" + link[16:20] + link[8:12]
    data = read(h, 2)
    assert data[:4] == b"HPR2" and data == read(h, 2)
    words = struct.unpack("<16I", data)
    assert words[1] == len(failures) and words[14] == 0
    for offset, expected in ((2, failed), (8, sample)):
        # Power is sampled periodically. A short drop can place the most
        # recent observed high *after* entry into the provisional probe.
        if expected[0]:
            assert expected[0] <= words[offset] <= expected[0]+10
        else:
            assert words[offset] == 0
        assert words[offset+1:offset+6] == expected[1:]
    assert read(h, 1)[:20] == link[:20]
    assert not g.stopped and bytes(g.storage.data) == chip and not g.storage.pending and not g.storage.left
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    print("PASS  HPR2", failures or "clean", "then storage, original status intact", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    image = Path("build/hybrid/v008.arm").read_bytes()
    assert len(image) == 65536 and sha256(image).hexdigest() == V0314
    for cases in ((), ("silent",), ("resets",), ("silent", "drops")):
        run(image, cases)
