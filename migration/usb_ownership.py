"""Offline USB ownership check. Run python3 migration/usb_ownership.py with LEGACY8.

The sample USB controller handles the storage probe and two descriptors.
Emulate the effect of an already committed host file by copying changed sectors
from an offline FAT image into the virtual card. Do not send block transfers,
edit the guest cache or trigger a guest function. A fresh CPU in the second
test is an independent hypothetical next boot, not a result of unplugging.
"""
from unittest.mock import patch
from hashlib import sha256
from unicorn.arm_const import UC_ARM_REG_PC

import mirror as m
from log_state import cluster, boot, fixture, volume
from owner_same_card import contents, read_volume, tool, KEEP
from remote_entry import DISK, DIRECT
from remote_probe import STABLE, BATTERY
from remote_restart import TERMINAL
from remote_usb import Host
from shooting import MENU, PHOTO
from usb_start import POWER
from virtual_card import SCAN, SLOT, SECTOR, Card, RESIZE, ENCODER

CACHE = 0x151620   # ten slots, see migration/mirror_audit.py
NAME = 'USBTEST.BIN'
HOST_DATA = bytes(range(256)) * 11 + b'test marker'
MODULE = m.LAB.read_bytes()


def snapshot(card):
    image = bytearray(card.base)
    for sector, block in card.changes.items():
        assert len(block) == SECTOR and 0 <= sector < len(image) // SECTOR
        image[sector * SECTOR:(sector + 1) * SECTOR] = block
    return bytes(image)


def cache_image(g):
    # Observations only. Identify the slot containing the first page by
    # address and valid byte, then compare its actual first FAT sector.
    for slot in range(10):
        pos = CACHE + 40 + 16 * slot
        start = g.get(pos)
        if start <= g.card.first < start + 64 and g.cpu.mem_read(pos+13, 1)[0]:
            addr = g.get(pos + 4) + (g.card.first - start) * SECTOR
            return bytes(g.cpu.mem_read(addr, SECTOR))
    return None


def host_file(g):
    card = g.card
    assert g.get(DISK) == 1 and not g.get(DIRECT) and g.get(STABLE)
    assert not g.stopped and not card.operation and not card.data
    original = m.inspect(card, check_files=True)
    assert NAME not in original and all(original[name] == data for name, data in KEEP.items())
    before = snapshot(card)
    cached = cache_image(g)
    assert cached == card.read(card.first)
    with volume(before) as tmp:
        tool(tmp, 'mcopy', '-', '::' + NAME, data=HOST_DATA)
        assert contents(tmp) == {**original, NAME: HOST_DATA}
        after = read_volume(tmp)
    # mtools updates the filesystem on a sparse temporary image. Commit only
    # its delta to the in-memory card, with guest execution paused.
    written = []
    for i in range(0, len(before), SECTOR):
        if before[i:i+SECTOR] != after[i:i+SECTOR]:
            card.changes[i//SECTOR] = after[i:i+SECTOR]
            written.append(i//SECTOR)
    assert snapshot(card) == after
    assert card.first in written and card.first + card.length in written
    k = cluster(card, NAME)
    assert 2 < k < 128 and cached[4*k:4*k+4] == bytes(4)
    assert int.from_bytes(card.read(card.first)[4*k:4*k+4], 'little') & 0x0fffffff >= 0x0ffffff8
    assert cache_image(g) == cached != card.read(card.first)
    assert m.inspect(card, check_files=True) == {**original, NAME: HOST_DATA}
    print('Host committed', NAME, 'cluster', k, 'sectors', written, 'cached allocation still free')
    return after, k


def no_change(card, pos, image):
    assert not {24, 25}.intersection(card.commands[pos:]), card.commands[pos:]
    assert not card.data and card.operation is None
    assert snapshot(card) == image and not m.mismatches(card)


def unplug(base, brief=False):
    g = boot(MODULE, base)
    assert g.get(m.CALL) != m.ORIGINAL and g.mode == MENU
    card = g.card
    original = snapshot(card)
    pos = len(card.commands)
    h = Host(g, 'candidate')
    g.power = POWER
    g.advance(120)
    m.disk(h)
    counters = m.read_reports(h)
    assert counters[3] == 1 and counters[4] == counters[5] > 0
    assert counters[6] == counters[7] > 0 and not any(counters[8:15])
    no_change(card, pos, original)
    pos = len(card.commands)
    image, k = host_file(g)
    g.advance(601)
    assert g.get(DISK) and g.get(STABLE) and m.read_reports(h) == counters
    assert cache_image(g)[4*k:4*k+4] == bytes(4)
    no_change(card, pos, image)
    if brief:
        g.power = BATTERY
        g.advance(51)
        assert g.get(DISK) and g.get(STABLE) and not g.stopped
        g.power = POWER
        g.advance(301)
        assert g.get(DISK) and g.get(STABLE) and not g.stopped
        assert m.read_reports(h) == counters
        assert cache_image(g)[4*k:4*k+4] == bytes(4)
        no_change(card, pos, image)
        print('PASS 50-tick interruption and return still serve disk diagnostics, guest writes 0')
    t0 = g.get(g.clock)
    g.power = BATTERY
    g.advance(401)
    assert not g.get(STABLE) and g.stopped == 2, (g.states, g.stopped, g.get(DISK))
    assert not g.get(SLOT + 24) & 2048 and g.get(0xd0100038) & 1
    assert g.cpu.reg_read(UC_ARM_REG_PC) == TERMINAL
    t1 = g.get(g.clock)
    g.advance(11)
    assert g.cpu.reg_read(UC_ARM_REG_PC) == TERMINAL and g.get(g.clock) == t1
    no_change(card, pos, image)
    assert m.inspect(card, check_files=True)[NAME] == HOST_DATA
    print('PASS disconnect, shutdown in', t1 - t0, 'model ticks, SD disabled, guest writes 0, '
          'SD commands after host commit', card.commands[pos:], 'disk flag', g.get(DISK))
    return image, k


def cold_boot(image, k):
    # Observe the actual SD data reads from reset onwards. Do not synthesize
    # remount status or apply Card.populated(), which would repair the FAT.
    baseline = Card(image)
    before = m.inspect(baseline, check_files=True)
    calls = []
    original = Card.transfer
    def track(card, board, port, value):
        action, at = card.operation, card.block
        ok = original(card, board, port, value)
        if ok and at is not None and at <= card.first < card.block:
            calls.append((action, at, card.block - at))
        return ok
    with patch.object(Card, 'transfer', track):
        g = boot(MODULE, image)
    card = g.card
    assert calls and calls[0][0] in (17, 18)
    assert g.mode == MENU and cache_image(g) == card.read(card.first)
    assert cluster(card, NAME) == k and m.inspect(card, check_files=True)[NAME] == HOST_DATA
    assert all(card.read(card.first+i)[4*k:4*k+4] == baseline.read(card.first)[4*k:4*k+4]
               for i in (0, card.length))
    print('PASS separate fresh boot read first allocation sector', calls, 'host file intact')
    old_fat = card.read(card.first)
    g.button(2, 38, 160)
    assert g.mode == PHOTO
    g.stream = True
    g.advance(136, 66000)
    assert len(g.preview.displayed) >= 6
    g.set(0xc0000040, 0x7f)
    g.advance(36)
    g.set(0xc0000040, 0xff)
    for _ in range(40):
        g.advance(11)
        if g.get(RESIZE) & 1:
            break
    assert g.get(RESIZE) & 1 and not g.get(ENCODER+0x23c0) & 1
    g.preview.armed = True
    g.advance(701)
    assert g.preview.sent and not g.preview.flags and g.mode == PHOTO and not g.stopped
    after = m.inspect(card, check_files=True)
    new = after.keys() - before.keys()
    assert len([n for n in new if n.startswith('DCIM/') and n.endswith('.JPG') and after[n][1424:] == SCAN]) == 1, new
    assert all(after[n] == v for n, v in before.items() if n != 'HACKLOG.TXT')
    assert cluster(card, NAME) == k
    fat = card.read(card.first)
    assert old_fat != fat and old_fat[4*k:4*k+4] == fat[4*k:4*k+4]
    print('PASS new camera files', sorted(new), 'changed same FAT sector, old files preserved, both FATs equal and fsck.fat -n clean')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    assert sha256(MODULE).hexdigest() == '5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37'
    base = fixture(MODULE)
    image, k = unplug(base)
    cold_boot(image, k)
    unplug(base, brief=True)
