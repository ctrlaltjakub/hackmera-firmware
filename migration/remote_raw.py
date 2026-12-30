"""Exercise the actual v008 capture and development paths over a virtual remote.

Only the sensor input and JPEG scan are synthetic. This test has no host
USB access and stores no pictures. Model ticks are not device benchmarks.
"""
import argparse
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0

from pack import fingerprint
import remote_usb
from shooting import ISP, PHOTO
from virtual_card import SCAN


def test_camera(trial):
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[12] = cfg[17] = 1  # RAW + JPEG, Extra detail
    struct.pack_into("<I", cfg, 4, fingerprint(cfg[8:]))
    boot = remote_usb.check
    with patch.object(remote_usb, "check", lambda program, _: boot(program, {"HACKMERA.DAT": cfg})):
        h = remote_usb.menu(trial=trial)
    h.g.card.sector_limit = 6144
    h.status(2)
    h.send(h.packet(4))
    remote_usb.settle(h, 4)
    h.status(3)
    assert h.g.mode == PHOTO and not h.locked and h.command == 1
    return h


def capture(h, samples):
    g = h.g
    # Explicit model assumptions for two ISP readbacks checked by normal_route.
    # No firmware branch, descriptor, camera control or file result is patched.
    assert (g.get(ISP+0x240), g.get(ISP+0x600)) == (0xc020, 0x110)
    g.set(ISP+0x240, 0xc320)
    g.set(ISP+0x600, 0x10)
    packed = b"".join(sum(v << (10*i) for i in range(4)).to_bytes(5, "little")*320
                      for v in samples)*360
    exposures, sources = [], []

    def sensor(cpu, kind, address, size, value, user):
        if value == 2 and g.get(0x1492ec) == 0x50000:
            dest = g.get(ISP+0x310)
            assert not exposures and 0x200000 <= dest <= 0x800000-len(packed)
            exposures.append(dest)
            cpu.mem_write(dest, packed)

    def scale(cpu, pc, size, user):
        params = cpu.reg_read(UC_ARM_REG_R0)
        w, height, out_w, out_h, p = struct.unpack("<5I", cpu.mem_read(params, 20))
        assert (w, height, out_w, out_h) == (960, 720, 1440, 1080)
        length = w*height*3//2
        assert exposures and not sources and 0x200000 <= p <= 0x800000-length
        assert p+length <= exposures[0] or exposures[0]+len(packed) <= p
        sources.append(bytes(cpu.mem_read(p, length)))

    g.cpu.hook_add(UC_HOOK_MEM_WRITE, sensor, None, 0x149338, 0x149338)
    g.cpu.hook_add(UC_HOOK_CODE, scale, None, 0x6beec, 0x6beec)
    h.send(h.packet(1))
    g.preview.armed = True
    # The guest replaces the numbered preview with a blank capture overlay.
    # Suspend only the model's pattern assertion during that interval.
    g.preview.closing = True
    waiting = 0
    for _ in range(180):
        g.advance(9, 180000)
        h.status(3)
        assert h.command == 2 and h.result == 2
        if not h.locked:
            break
        assert h.controls == 0x80
        waiting += 1
        if waiting in (3, 60):
            h.snapshot(3)
    assert waiting >= 60 and not h.locked and h.controls & 2
    assert len(exposures) == len(sources) == 1 and g.preview.strips == 34
    assert not g.stopped and not h.transitions and not g.get(0x11fb28)
    before = len(g.preview.displayed)
    g.preview.patterns.clear()
    g.preview.closing = False
    g.advance(90)
    h.snapshot(3)
    assert len(g.preview.displayed) > before and h.command == 2 and not h.locked
    return sources[0]


def verify(card, samples):
    def get(directory, name, maximum):
        folder, _ = card.entry(card.root, directory, limit=127)
        return card.read_file(folder, name, maximum)

    assert not card.data and not card.reply and card.operation not in (24, 25)
    log = card.read_file(card.root, b"RAWPAIR TXT", 2048)
    assert b"shots=1 pairs=1 skipped=0" in log and b"PICT0000: dng 1 jpg 1" in log
    dng = get(b"RAW        ", b"PICT0000DNG", 740+1280*720*2)
    assert dng.startswith(b"II*\0") and dng[400:417] == b"Hackmera2/960/00/"
    assert dng[740:] == b"".join(struct.pack("<H", v)*1280 for v in samples)*360
    jpg = get(b"DCIM       ", b"PICT0000JPG", 1424+len(SCAN))
    assert jpg[:11] == bytes.fromhex("ffd8ffc0001108043805a0") and jpg[1424:] == SCAN
    meta = get(b"HMETA      ", b"PICT0000HMR", 100)
    assert len(meta) == 100 and meta[:4] == b"HMR1" and meta[16] == 0
    assert struct.unpack_from("<II", meta, 4) == (fingerprint(meta[8:]), len(jpg))
    assert meta[18:20] == b"\1\1"
    return dng, jpg, meta


def run(trial, samples):
    h = test_camera(trial)
    source = capture(h, samples)
    # The LCD returns before the next SD status poll. After the last
    # single-sector transfer, the virtual controller can still have its
    # success word latched. Require no unfinished data or commands. Wait
    # for the guest to clear the word itself, with no more sector writes.
    card=h.g.card
    pending=card.changes.copy()
    position=len(card.commands)
    for _ in range(25):
        if not card.reply: break
        assert not card.data and card.operation is None and list(card.reply)==[0x900]
        assert card.commands[-1] in (17,24) and card.status & 8
        h.g.advance(10)
    assert card.changes==pending and not {24,25}.intersection(card.commands[position:])
    saved = verify(h.g.card, samples)
    h.send(h.packet(5))
    remote_usb.settle(h, 5)
    h.snapshot(2)
    assert verify(h.g.card, samples) == saved
    print("PASS  single remote exposure, exact DNG samples, high detail JPEG and matched record")
    return source


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    remote_usb.select_build(parser)
    profile = parser.parse_args().profile
    dim = run(profile, (128, 512))
    bright = run(profile, (360, 800))
    assert dim != bright and sum(dim[:960*720]) < sum(bright[:960*720])
    print("PASS  different sensor inputs changed the developed frame before the synthetic JPEG scan")
