"""Simulate camera playback after Android writes a rotation to a FAT32 card.

v008 and the module run unchanged. As in remote_gallery_controls, this
model supplies the hardware image decoder's completion. Fill its decoded
frame with a known test pattern to check rotation and label ordering.
"""
import struct
from hashlib import sha256
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

import checked_boot
from log_state import CFG, volume
from owner_same_card import tool
from pack import fingerprint
from remote_gallery_controls import PLAY, UP, DOWN, SHUTTER, BACK, GALLERY, thumbnail
from remote_memory import pool
from remote_usb import menu, module_path, settle
from shooting import MENU
from virtual_card import blank


def marker(data, turns):
    payload = struct.pack("<III", len(data), fingerprint(data), turns) + sha256(data).digest()
    return b"HRT1" + struct.pack("<I", fingerprint(payload)) + payload


def sample():
    h = menu(trial="candidate")
    for key in (PLAY, SHUTTER):
        h.send(h.packet(key))
        settle(h, key)
        h.status(3)
    card = h.g.card
    dcim, _ = card.entry(card.root, b"DCIM       ")
    return card.read_file(dcim, b"PICT0000JPG", 200000)


def card_image():
    jpg = sample()
    photos = {
        11: marker(jpg, 1),
        12: marker(jpg, 2),
        13: marker(jpg, 3),
        14: marker(jpg[:-1] + b"\0", 1),  # Same length, different original.
        15: marker(jpg, 1)[:-1],
        16: None,
    }
    assert photos[14] != photos[11]
    with volume(blank()) as vol:
        tool(vol, "mmd", "::DCIM", "::SPIDCIM", "::RAW", "::HMETA")
        tool(vol, "mcopy", "-", "::HACK.BIN", data=module_path("candidate").read_bytes())
        tool(vol, "mcopy", "-", "::HACKMERA.DAT", data=CFG)
        for n, note in photos.items():
            tool(vol, "mcopy", "-", f"::DCIM/PICT{n:04}.JPG", data=jpg)
            if note:
                tool(vol, "mcopy", "-", f"::HMETA/PICT{n:04}.ROT", data=note)
        with vol.open("rb") as f:
            return f.read(12 << 20)


def run():
    with patch.object(checked_boot, "fat", return_value=card_image()):
        h = menu(trial="candidate")
    g = h.g
    h.send(h.packet(PLAY))
    settle(h, PLAY)
    h.status(3)
    g.stream = False
    before, saved = len(g.card.commands), g.card.changes.copy()
    # Four quadrants, with nonzero margins to detect accidental cropping.
    pixels = [0x1000 if x < 24 or x >= 136 else 1 + (x >= 80) + 2*(y >= 40)
              for y in range(80) for x in range(160)]
    chart = struct.pack("<12800H", *pixels)
    results, opened = [], []
    stacks, times, heaps = [], [], []
    active = False
    # In v008 the UI task starts at SP 0x11c398. The adjacent task's
    # stack top is 0x11b398. Only count writes in the UI stack range.
    def watch(cpu, access, addr, size, value, data):
        if active and addr <= stacks[-1][0]:
            sp = cpu.reg_read(UC_ARM_REG_SP)
            if 0x11b398 < sp <= addr < sp+512:
                stacks[-1][1] = min(sp,stacks[-1][1])
    g.cpu.hook_add(UC_HOOK_MEM_WRITE, watch, None, 0x11b39c, 0x11c398)
    def observe(cpu, pc, n, data):
        nonlocal active
        if pc == 0xe2e48:
            path = bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R0), 36)).split(b"\0")[0]
            opened.append(path)
            return
        frame = cpu.reg_read(UC_ARM_REG_R1)
        if pc == 0xa580:
            cpu.mem_write(frame, chart)
            stacks.append([cpu.reg_read(UC_ARM_REG_SP)]*2)
            times.append(g.get(g.clock))
            heaps.append(pool(g))
            active = True
        else:
            active = False
            times[-1] = g.get(g.clock)-times[-1]
            assert pool(g) == heaps[-1]
            image = bytes(cpu.mem_read(frame, 25600))
            pix = struct.unpack("<12800H", image)
            corners = [pix[y*160+x] for y in (5, 74) for x in (55, 104)]
            results.append((corners, image))
    for pc in (0xa580, 0x9a3c, 0xe2e48):
        g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)

    for i, index in enumerate((16, 15, 14, 13, 12, 11, 12, 13, 14, 15, 16)):
        key = PLAY if not i else UP if i <= 5 else DOWN
        opened.clear()
        h.send(h.packet(key))
        thumbnail(g, lambda: g.advance(400 if not i else 300))
        h.status(6)
        assert not h.locked and h.gallery == (1 << 16 | index)
        assert len(results) == i+1
        corners, image = results[-1]
        turns = {11: 1, 12: 2, 13: 3}.get(index, 0)
        expected = [[1,2,3,4], [3,1,4,2], [4,3,2,1], [2,4,1,3]][turns]
        assert corners == expected, (index, corners, opened)
        if not turns:
            assert image == chart
        if turns & 1:
            for y in range(80):
                assert image[y*320:y*320+100] == image[y*320+220:(y+1)*320] == bytes(100)
        assert opened.count(f"C:\\HMETA\\PICT{index:04}.ROT".encode()) == 1, opened
        if index in (15, 16):
            assert sum(p.lower().endswith(b'.jpg') for p in opened) == 1, opened
        h.snapshot(6)
        print("PASS  before icons and Remote, PICT%04d, %d degrees" % (index, turns*90), flush=True)
    assert 0 < min(times) and max(times[0], times[-1]) <= 4
    peak = 0x11c398 - min(bottom for _, bottom in stacks)
    assert 0 < peak < 3072, peak
    print("PASS  Heap restored, observed peak UI stack", peak, "bytes, model ticks", times, flush=True)
    h.send(h.packet(BACK))
    g.advance(250)
    h.snapshot(2)
    assert h.result == 2 and not h.locked and g.mode == MENU and not g.stopped
    assert g.card.changes == saved and not {24,25}.intersection(g.card.commands[before:])
    print("PASS  No SD writes, no persistent changes, normal Back")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    run()
