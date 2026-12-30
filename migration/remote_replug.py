"""Reconnect a v008 hybrid test camera to the ordinary disk.

For the longer idle Menu replay, use --missed-replug with the current
candidate or supply the path to the exact 0.3.5-dev or 0.3.6-dev card module.

The camera software runs against virtual controllers. The host checks disk
descriptors but never mounts or writes the volume. A normal descriptor reply
cannot prove electrical attachment, media reliability or a safe restart.
"""
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from checked_boot import check

from preview import RESIZE
from remote_idle import COUNTER, CURRENT, CURSOR, FILES, KEEP_AWAKE, SCREEN_FLAG
from remote_input import single_jpeg
from remote_restart import DIRECT, DISK
from remote_usb import Host, menu, module_path, select_build, settle
from shooting import MENU
from usb_start import Link, POWER, RESET


def disk_replug(h):
    g = h.g
    # No Up contact on the second attachment. The camera's ordinary probe
    # and disk service initialize the controller separately.
    g.power = POWER
    g.advance(95)
    assert h.clocks == 2 and h.transitions == [0x655c] and g.get(DIRECT) and not g.get(DISK)
    h.event(RESET)
    h.request(1, 18, capture=False)
    g.advance(170)
    assert h.clocks == 3 and g.get(DISK) == 1 and not g.get(DIRECT)
    # Switch the host to the regular model that delivers timer interrupts
    # during each request. The disk service uses the guest task scheduler.
    with patch.object(h, "event", Link.event.__get__(h)):
        h.event(RESET)
        device = h.request(1, 18)
        config = h.request(2, 32)
    assert device[8:12] == bytes.fromhex("3f1b0183") and config[13:17] == bytes([2, 8, 6, 80])
    assert not g.storage.left and not g.storage.pending


def missed_replug(path):
    """Stop polling in Menu, lose DC briefly, then recover with a full unplug.

    Reproduce the failure on four pinned builds. Gap length and host timing
    are synthetic. No forced menu state, clock jumps or preference changes.
    """
    assert path.is_file() and path.stat().st_size == 65536
    module = path.read_bytes()
    digest = sha256(module).hexdigest()
    assert digest in (KEEP_AWAKE, CURSOR, FILES, CURRENT)
    cfg = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
    g, reads = check(module, {"HACKMERA.DAT": cfg})
    assert reads and g.mode == MENU
    h = Host(g, "candidate")
    h.connect()
    h.ready()
    for _ in range(5):
        g.advance(50)
        h.status(2)
    assert not h.locked and g.get(DIRECT) and not g.get(COUNTER)

    # v008 cable scanner. A differing reading increments the count at
    # +0x58. The 18th consecutive one is accepted at 0x7a50, updating
    # the stable input at +0x64. Observe only, including the screen timer.
    base = g.get(0x7334)
    assert base == 0x10cd18 and g.get(base + 0x64) == 1
    edges, blanks = [], []
    start = g.get(g.clock)

    def observe(cpu, pc, n, data):
        if pc == 0x7a50:
            edges.append((cpu.reg_read(UC_ARM_REG_R0), g.get(base + 0x58)))
        else:
            blanks.append((g.get(g.clock) - start, g.get(COUNTER)))

    for pc in (0x7a50, 0x7610):
        g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)

    states = g.states.copy()
    saved = g.card.changes.copy()
    commands = len(g.card.commands)
    g.advance(7801)
    dropped = g.get(g.clock)
    assert g.get(DIRECT) and g.get(COUNTER) > 7700 and not blanks
    g.power = 0x20
    g.advance(52)
    gap = g.get(g.clock) - dropped
    low = g.get(base + 0x58)
    assert 0 < low < 18 and g.get(base + 0x64) == 1 and not edges
    assert not g.get(0x11998c) and not g.get(DIRECT) and not g.get(DISK)

    # Remote ended, but the scanner never accepted a disconnect. There
    # must be no provisional USB probe, even one that timed out on its own.
    g.power = POWER
    g.advance(8011)
    assert not edges and not g.get(base + 0x58) and g.get(base + 0x64) == 1
    assert not h.transitions and h.clocks == 1
    assert not g.get(0x11998c) and not g.get(DIRECT) and not g.get(DISK)
    assert len(blanks) == 1 and blanks[0][1] == 15488
    assert g.get(SCREEN_FLAG) & 255 and g.states == states and not g.stopped

    # A full unplug and one short physical Power press wake the same menu.
    g.power = 0x20
    g.advance(221)
    assert edges == [(0, 18)] and g.get(SCREEN_FLAG) & 255
    g.power = 0x21
    g.advance(36)
    g.power = 0x20
    g.advance(220)
    assert not (g.get(SCREEN_FLAG) & 255) and g.states == states and not g.stopped
    disk_replug(h)
    assert edges == [(0, 18), (1, 18)] and not g.stopped
    assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
    print(f"PASS  {path.name}, stopped polling for {dropped-start} ticks, "
          f"{gap} ticks off, {low}/18 low samples, no probe, "
          f"screen off at {blanks[0][0]} ticks, disk after full unplug, no SD writes")


def run(idle, unplug_during=False, *, trial=False):
    h = menu(trial=trial)
    g = h.g
    # The timing of the guest's first settings save affects whether
    # switching to disk later requires another pair of pages.
    if idle:
        g.advance(idle)
    assert g.storage.preference_pages == [0x170000, 0x170100] and not g.storage.left
    first = bytes(g.storage.data[0x170000:0x170200])
    assert g.storage.data[0x170200:0x170400] == b"\xff"*512
    h.status(2)
    assert not h.locked
    h.send(h.packet(4))
    settle(h, 4)
    h.status(3)
    assert not h.locked and h.result == 2
    h.send(h.packet(1))
    if unplug_during:
        for _ in range(40):
            g.advance(11)
            if g.get(RESIZE) & 1:
                break
        assert g.get(RESIZE) & 1 and g.get(0x11033a) & 255
        g.power = 0x20
        g.preview.armed = True
        g.advance(370)
        assert not g.get(0x11033a) & 255
    else:
        settle(h, 1)
    single_jpeg(g.card)
    assert not h.transitions and not g.get(0x11fb28)
    before = g.card.changes.copy()
    g.power = 0x20
    g.advance(215)
    assert not g.get(0x11998c) and not g.get(0x1a2130)
    assert not g.get(0x11fb28) and not g.stopped
    assert g.storage.data[0x170000:0x170200] == first
    assert g.storage.data[0x170200:0x170400] == b"\xff"*512

    disk_replug(h)
    pages = g.storage.preference_pages
    assert pages in ([0x170000, 0x170100], [0x170000, 0x170100, 0x170200, 0x170300])
    assert g.storage.data[0x170000:0x170200] == first
    second = g.storage.data[0x170200:0x170400]
    if len(pages) == 4:
        changed = {i for i in range(512) if first[i] != second[i]}
        assert 3 in changed and changed <= {3, 252, 253, 254, 255}
    else:
        assert second == b"\xff"*512
    # The native writer may already have left inconsistent FAT copies.
    # Check that replug does not change any sector, without repairing them.
    assert g.card.changes == before
    single_jpeg(g.card)
    timing = "during" if unplug_during else "after"
    print(f"PASS  v008 unplug {timing} capture, JPEG unchanged on disk replug, settings pages {len(pages)}")
    return len(pages)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    import argparse
    ap = argparse.ArgumentParser(allow_abbrev=False)
    select_build(ap)
    ap.add_argument("--missed-replug", nargs="?", type=Path, const=module_path("candidate"),
                    metavar="MODULE", help="reproduce a short disconnect in Menu instead of capture")
    args = ap.parse_args()
    trial = args.profile
    if args.missed_replug:
        if trial:
            ap.error("--missed-replug takes a pinned module directly, omit the profile flag")
        missed_replug(args.missed_replug)
        raise SystemExit(0)
    counts = [run(0, trial=trial), run(120, unplug_during=True, trial=trial)]
    assert 4 in counts, "Second settings record was not exercised"
