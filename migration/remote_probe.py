"""v008 + 0.3.7 through 0.3.15, return from Remote to storage with different host timings.

Set LEGACY8 and run migration/remote_probe.py [MODULE]. Only the virtual
camera, synthetic card and injected USB events are involved. A RESET is a
USB bus event, not a camera restart. The guest clock measures simulated
ticks. This test cannot tell us which events a physical phone delivered.
"""
import argparse
from hashlib import sha256
from pathlib import Path

from unicorn import UC_HOOK_CODE

from remote_entry import DIRECT, DISK, PROBE, disk, photo_menu
from remote_idle import SCREEN_FLAG
from remote_input import CONTACTS
from remote_usb import cursor, module_path
from shooting import MENU
from usb_start import POWER, RESET


V037 = "0305f1c46d5f8eb52960410e383e12073cd6823799a9389ccd2874ca449548b6"
V038 = "bebf8cfc7bdc7405c6eaae8810e92422ca55d24ac68278bbf70026886cfde6b9"
V039 = "0d71c438a6aca7982f1671c9d555ce2abec2f92edd493562da32c52dcd670106"
V0310 = "29082e284282567d3060d7aa09ffa85200cd8a044b7b384979218019f15e4534"
V0311 = "4bddf521d66b5dd70ae8a4b65aba815d6c2877c6d7a61552f3b17b35eab2b55b"
V0312 = "26b510e5fd1cfecb94a771d0609ffd0b1980211afff8427b5a4f06c49fc3ab44"
V0313 = "27e6b66a2b7d05d28a0172c828c90ddf5344189ee27b74bc4f2ef33fa2e71d66"
V0314 = "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"
V0315 = "afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"
BATTERY, STABLE, SAMPLES = 0x20, 0x10cd7c, 0x10cd70


def run(module, case):
    h, (commands, saved), banners = photo_menu(module)
    g = h.g
    if case != "no Remote":
        g.button(4, 241, 201)  # Hold Up, then release before connecting.
        assert banners[-1]
        g.power = POWER
        g.advance(120)
        h.event(RESET)
        h.enumerate()
        h.ready()
        h.snapshot(2)
        assert h.clocks == 1 and h.selection == 1 and not g.get(DISK)
    assert not h.transitions and g.get(CONTACTS) & 28 == 28
    assert not banners[-1] and cursor(g) == 1

    def unplug(ticks):
        then = g.get(g.clock)
        g.power = BATTERY
        g.advance(ticks + 1)
        # An interrupt can be masked at a slice boundary. Measure the
        # guest's elapsed time, bounding any extra slices if it stalls.
        for _ in range(8):
            if g.get(g.clock) - then >= ticks:
                break
            g.advance(2)
        assert g.get(g.clock) - then >= ticks
        assert not g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)

    # In the control the camera has been on battery the whole time.
    unplug(1000)
    initial = h.clocks
    start = g.get(g.clock)
    opened, waits, closed = [], [], []

    def observe(cpu, pc, n, data):
        data.append(g.get(g.clock) - start)

    # v008 0x655c enters its poll loop, calls delay(1) until a SETUP or
    # timeout, then stops the provisional controller. No guest state edits.
    for pc, log in ((0x65d0, opened), (0x65e8, waits), (0x65f8, closed)):
        g.cpu.hook_add(UC_HOOK_CODE, observe, log, pc, pc)

    g.power = POWER
    g.advance(101)
    assert h.clocks == initial + 1 and h.transitions == [PROBE]
    assert g.get(STABLE) and g.get(DIRECT) and not g.get(DISK)
    if case == "RESET only":
        h.event(RESET)
        g.advance(91)
        h.event(RESET)  # Even another RESET late in this window cannot renew it.
    elif case == "short drops":
        h.event(RESET)
        for _ in range(2):
            g.power = BATTERY
            g.advance(52)
            assert g.get(STABLE) and 0 < g.get(SAMPLES) < 18
            g.power = POWER
            g.advance(51)
    if case != "timely":
        g.advance(161)
        assert len(opened) == len(closed) == 1 and len(waits) == 101
        assert not g.get(DIRECT) and not g.get(DISK)
        visits = len(banners)
        g.advance(1001)
        assert len(banners) > visits and not any(banners[visits:])
        assert g.mode == MENU and cursor(g) == 1 and not (g.get(SCREEN_FLAG) & 255)
        assert g.get(STABLE) and not g.get(DIRECT) and not g.get(DISK)
        assert h.clocks == initial + 1 and h.transitions == [PROBE]
        # Only a fresh connection gets a fresh probe in this replay.
        unplug(140)
        h.transitions.clear()  # disk() checks the transitions of one attachment.
        g.power = POWER
        g.advance(101)
        assert h.clocks == initial + 2 and len(opened) == 2

    disk(h)  # RESET + GET_DESCRIPTOR, followed by the real disk descriptors.
    assert len(closed) == len(opened)
    assert not g.stopped and not g.storage.pending and not g.storage.left
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    outcome = "storage" if case == "timely" else "live Menu, storage on new connection"
    print(f"PASS  {case}, probe +{opened[0]} to +{closed[0]} ticks, {outcome}, no SD writes",
          flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("module", type=Path, nargs="?", default=module_path("candidate"))
    path = parser.parse_args().module
    assert path.is_file() and path.stat().st_size == 65536
    image = path.read_bytes()
    assert sha256(image).hexdigest() in (V037, V038, V039, V0310, V0311, V0312, V0313, V0314, V0315), "Expected a pinned 0.3.7 through 0.3.15 candidate"
    for case in ("timely", "silent", "RESET only", "short drops", "no Remote"):
        run(image, case)
