"""Reattach USB power during a v008 Remote save. Candidate only.

Run with LEGACY8 and build/hybrid/remote-candidate.lab. The virtual host
requests disk descriptors, never mounts a volume or issues block I/O.
Timing and controller completions are synthetic. Check both file allocation
tables and the guest's primary file chains without repairing them.
"""
import struct
from unittest.mock import patch

from pack import fingerprint
from preview import RESIZE
from remote_input import PHOTO_BUSY, single_jpeg
from remote_usb import menu, settle
import remote_video
from shooting import PHOTO, VIDEO
from usb_start import Link, POWER, RESET


PROBE, DISK, DIRECT = 0x655c, 0x11fb28, 0x1a2130


def protected_files(card):
    return (card.read_file(card.root, b"HACK    BIN", 65536),
            card.read_file(card.root, b"HACKMERADAT", 65536))


def verify_tables(card):
    # Card construction verifies the pristine copies. Check every
    # subsequent change, including writes to the secondary table.
    sectors={(k-card.first)%card.length for k in card.changes if card.first<=k<card.root}
    assert sectors
    for i in sectors:
        assert card.read(card.first+i)==card.read(card.first+card.length+i), i
    return len(sectors)


def check_photo(card):
    single_jpeg(card)
    dcim, _ = card.entry(card.root, b"DCIM       ")
    _, size = card.entry(dcim, b"PICT0000JPG")
    meta, _ = card.entry(card.root, b"HMETA      ", limit=127)
    record = card.read_file(meta, b"PICT0000HMR", 100)
    assert len(record) == 100 and record[:4] == b"HMR1" and record[18] == 0
    assert struct.unpack_from("<II", record, 4) == (fingerprint(record[8:]), size)


def capture_state(g):
    assert g.mode in (PHOTO, VIDEO)
    if g.mode == VIDEO:
        return g.get(remote_video.VIDEO_STATUS) & 10
    return g.get(PHOTO_BUSY) & 255


def probe(h, delay, *, busy):
    g = h.g
    g.advance(delay)
    assert h.clocks == 2 and g.get(DIRECT) and not g.get(DISK)
    assert h.transitions == [PROBE]
    assert bool(capture_state(g)) == busy
    h.transitions.clear()  # From now on, watch for the actual disk handoff.
    h.event(RESET)
    h.request(1, 18, capture=False)


def disk(h):
    # The control-only probe is over. The next controller setup must
    # run the native disk service, which schedules the normal USB task.
    g = h.g
    g.advance(175)
    assert h.transitions == [0x21eac, 0x6670] and h.clocks == 3
    assert g.get(DISK) == 1 and not g.get(DIRECT)
    with patch.object(h, "event", Link.event.__get__(h)):
        h.event(RESET)
        device = h.request(1, 18)
        config = h.request(2, 32)
    assert device[8:12] == bytes.fromhex("3f1b0183")
    assert config[13:17] == bytes([2, 8, 6, 80])
    assert not g.stopped and not g.storage.pending and not g.storage.left


def run(case, *, brief=False):
    video = case == "recording"
    h = remote_video.start("candidate") if video else menu(trial="candidate")
    g, card = h.g, h.g.card
    h.status(2)
    h.send(h.packet(4))
    settle(h, 4)
    h.status(4 if video else 3)
    assert not h.locked and h.result == 2
    original = protected_files(card)
    touched = verify_tables(card)
    h.send(h.packet(1))

    if video:
        remote_video.advance(h, 1, 1)
    else:
        for _ in range(40):
            g.advance(11)
            if g.get(RESIZE) & 1:
                break
        assert g.get(RESIZE) & 1 and capture_state(g)

    dropped = g.get(g.clock)
    g.power = 0x20
    if case == "writing":
        # Deliver the synthetic encoder completion so reattachment
        # lands inside actual card writes. The guest owns all timing.
        if not brief:
            g.advance(85)
        previous = card.commands.count(25)
        g.preview.armed = True
        g.advance(52 if brief else 43)
        assert g.preview.sent and card.commands.count(25) > previous
    else:
        g.advance(52 if brief else 130)
    assert not h.transitions and not g.get(DISK) and not g.get(DIRECT)
    assert capture_state(g) == (2 if video else 1)
    gap = g.get(g.clock) - dropped
    g.power = POWER
    if brief:
        # Remote exits on a short drop. No new cable event arrives, and
        # recording continues until the user presses the physical shutter.
        g.advance(168 if video else 625)
        assert h.clocks == 1 and not h.transitions
        assert not g.get(DIRECT) and not g.get(DISK)
        if video:
            assert capture_state(g) == 2
            g.set(0xc0000040, 0x7f)
            g.advance(36)
            g.set(0xc0000040, 0xff)
            g.advance(365)
        assert not capture_state(g)
    else:
        probe(h, 84 if case == "writing" else 95, busy=True)
        if case == "encoding":
            # Hold the scaler until well after the host identifies itself.
            g.advance(105)
            assert capture_state(g) and not g.preview.sent
            g.preview.armed = True

    for _ in range(350):
        assert not g.get(DISK) and not h.transitions and not g.stopped
        if not capture_state(g):
            break
        g.advance(2)
    else:
        raise AssertionError("Guest did not finish capture before disk service")
    if video:
        # Immediate handoff can precede the next idle CMD13. The final
        # read-back of the secondary FAT then leaves its completed CMD17
        # reply in the virtual controller. Verify that exact case only.
        if card.reply:
            assert not brief and card.commands[-2:] == [24, 17]
            assert card.first + card.length <= card.block - 1 < card.root
        remote_video.verify(h, final_read=not brief)
    else:
        check_photo(card)
    verify_tables(card)

    # Count commands too, so rewriting a sector with identical data fails.
    assert not card.data and card.operation not in (24, 25)
    saved = card.changes.copy()
    commands = len(card.commands)
    if brief:
        g.power = 0x20
        g.advance(130)
        g.power = POWER
        probe(h, 95, busy=False)
    disk(h)
    assert not {24, 25}.intersection(card.commands[commands:])
    assert card.changes == saved and protected_files(card) == original
    route = "local stop and retry" if video and brief else "retry" if brief else "busy probe"
    print(f"PASS  {case}, {gap} ticks off, {route}, saved before disk, no more card writes, "
          f"matching changed FAT sectors {touched} -> {verify_tables(card)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    for case in ("recording", "encoding", "writing"):
        run(case)
    for case in ("recording", "writing"):
        run(case, brief=True)
