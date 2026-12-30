"""Rehearse FAT32 mirroring in the isolated v008 test build only.

Use make test-hybrid-mirror with LEGACY8 pointing at the known v008
reference. Test fixtures never access hardware. Reads from the two
allocation tables are compared directly without Card.populated(), which
would hide a stale copy by rebuilding its fixture from the primary.
"""
from pathlib import Path
from hashlib import sha256
import os
import random
import sys
import struct
import subprocess
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_CPSR)

import checked_boot
import log_state
from log_state import CFG, boot, fixture, volume
from owner_same_card import KEEP, contents
import remote_busy_replug
from functools import partial
import remote_raw
import remote_usb
import remote_video
from remote_entry import disk
from remote_timing import read
from usb_start import POWER
from virtual_card import Card, SECTOR, SECTORS

sys.path.insert(0, "hybrid/tests")
from camera import Camera

KIT = Path("build/hybrid")
LAB = KIT/"v008.arm"
STANDARD = KIT/"single-map.lab"
CALL = 0xe0454
ORIGINAL = 0x1bfd1ac5


def mismatches(card):
    result = set()
    for i in range(card.length):
        a = card.read(card.first+i)
        b = card.read(card.first+card.length+i)
        if a != b:
            result.update(i*128+j for j, (x, y) in enumerate(zip(
                struct.unpack("<128I", a), struct.unpack("<128I", b))) if x != y)
    return result


def inspect(card, *, check_files=False):
    # A completed CMD17 data transfer can leave its success word in the
    # virtual reply latch. No read or write may remain in progress.
    assert not card.data and card.operation is None
    assert not card.reply or (card.commands[-1] == 17 and list(card.reply) == [0x900])
    assert not mismatches(card)
    offset = getattr(card, 'partition', 0)
    with volume(card.base[offset*SECTOR:]) as path:
        with path.open('r+b') as f:
            if offset:
                f.truncate((SECTORS-offset)*SECTOR)
            for i, block in card.changes.items():
                assert offset <= i < (SECTORS if offset else len(card.base)//SECTOR)
                f.seek((i-offset)*SECTOR)
                f.write(block)
        report = subprocess.run(["fsck.fat", "-n", path], capture_output=True, timeout=30)
        assert not report.returncode, report.stdout + report.stderr
        if check_files:
            return {name.upper(): value for name, value in contents(path).items()}


def graded(build):
    """Run all three stages sharing the lab scratch buffer on ARM."""
    reference = Path(os.environ["LEGACY8"]).read_bytes()
    assert sha256(reference).hexdigest() == "5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f"
    stock = bytearray(reference)
    stock[0x21824:0x218d0] = (KIT/"loader.arm").read_bytes()
    c = Camera("v008", bytes(stock), {"HACK.BIN": build.read_bytes(), "HACKMERA.DAT": CFG},
               symbol_file=build.with_suffix(".map"))
    assert c.run(0x21624) == 0
    random_bytes = random.Random(995)
    gp, look, extra = 0x500000, 0x390000, 0x390100
    c.mu.mem_write(look, struct.pack("<16b", 0,10,5,0,20,20,0,0,0,0,24,3,14,0,4,0))
    c.mu.mem_write(extra, struct.pack("<40b", 1,3,0,1,1,0,10,30,4,12,16,5,20,7,5,10,*([8,1,0]*8)))
    for w, h in ((800, 600), (960, 720)):
        data = random_bytes.randbytes(w*h*3//2)
        c.mu.mem_write(gp, data)
        # Camera.run passes four register arguments and uses this initial stack.
        c.put(0x7d0000, extra)
        assert c.run("hm_grade", gp, w, h, look, budget=700000000)
        result = bytes(c.mu.mem_read(gp, len(data)))
        assert data != result
        yield result


def remove(g, name):
    """Invoke the native confirmed-delete call using the guest scheduler.

    Model the file selection and confirmation only. v008 runs its original
    unlink, the card module's pairing checks, native directory rescan and
    sync. The UI gesture itself is outside this test.
    """
    assert name in (b"PICT0000.JPG", b"MOVI0000.AVI")
    registers = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                 UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR]
    saved = []
    done = []

    def select(cpu, pc, n, data):
        if saved:
            return
        saved.extend(cpu.reg_read(k) for k in registers)
        cpu.mem_write(g.get(0x2ba8), b"C:\\DCIM\\"+name+b"\0")
        cpu.reg_write(UC_ARM_REG_PC, 0x5e30)

    def resume(cpu, pc, n, data):
        assert saved and not done and cpu.reg_read(UC_ARM_REG_SP) == saved[4]
        for k, value in zip(registers, saved):
            cpu.reg_write(k, value)
        done.append(True)
        cpu.reg_write(UC_ARM_REG_PC, 0x7a20)

    hooks = [g.cpu.hook_add(UC_HOOK_CODE, select, None, 0x7a20, 0x7a20),
             g.cpu.hook_add(UC_HOOK_CODE, resume, None, 0x5e34, 0x5e34)]
    g.advance(400)
    assert done and not g.stopped
    for hook in hooks:
        g.cpu.hook_del(hook)


def shots(build):
    with patch.object(remote_usb, "module_path", return_value=build):
        h = remote_raw.test_camera("candidate")
    g, card = h.g, h.g.card
    initial = mismatches(card)
    samples = (128, 512)
    source = remote_raw.capture(h, samples)
    # The display and the SD controller can complete at different times.
    g.advance(250)
    raw, jpeg, _ = remote_raw.verify(card, samples)
    if build == STANDARD:
        print(f"BASE  {len(initial)} differences at startup, {len(mismatches(card))} after RAW + JPEG", flush=True)
        return source, raw, jpeg
    assert g.get(CALL) != ORIGINAL and not initial
    files = inspect(card, check_files=True)
    assert files["RAW/PICT0000.DNG"] == raw and files["DCIM/PICT0000.JPG"] == jpeg
    remove(g, b"PICT0000.JPG")
    after = inspect(card, check_files=True)
    gone = {"DCIM/PICT0000.JPG", "RAW/PICT0000.DNG", "HMETA/PICT0000.HMR"}
    assert files.keys()-after.keys() == gone
    assert after == {k:v for k,v in files.items() if k not in gone}
    print("PASS  RAW + JPEG capture, confirmed paired deletion, both maps and read-only filesystem check", flush=True)
    return source, raw, jpeg


def movie():
    with patch.object(remote_usb, "module_path", return_value=LAB):
        h = remote_video.start("candidate")
    h.status(2)
    for i, key in enumerate((4, 1, 1)):
        h.send(h.packet(key))
        remote_video.advance(h, i, key)
        h.snapshot((4, 5, 4)[i])
    avi = remote_video.verify(h)
    g = h.g
    assert g.get(CALL) != ORIGINAL
    inspect(g.card)
    remove(g, b"MOVI0000.AVI")
    inspect(g.card)
    dcim, _ = g.card.entry(g.card.root, b"DCIM       ")
    assert b"MOVI0000AVI" not in g.card.read(dcim)
    assert avi.startswith(b"RIFF")
    print("PASS  indexed video, remote stop, deletion and both file maps", flush=True)


def startup():
    module = LAB.read_bytes()
    for old, refusal in [(None, False), (b"x"*4096, False), (b"x"*512, True)]:
        g = boot(module, fixture(module, old=old, refusal=refusal))
        assert (g.get(CALL) == ORIGINAL) == refusal
        if refusal:
            # Missing configuration must keep all experimental hooks off.
            # The original driver's two differences must belong precisely
            # to the old and new startup log allocations in this fixture.
            files, _ = log_state.inspect(g.card, {log_state.LOG}, 2)
        else:
            for bit in (2, 3, 4):
                g.button(bit, 38, 201)
            files = inspect(g.card, check_files=True)
        assert all(files[name] == value for name, value in KEEP.items())
        assert (b"Stock mode." in files["HACKLOG.TXT"]) == refusal
    print("PASS  fragmented card, missing or oversized log, refusal, settings and unrelated media", flush=True)


def probe(g):
    """Read the three diagnostic replies after the real disk transition."""
    h = remote_usb.Host(g, "candidate")
    g.power = POWER
    g.advance(120)
    disk(h)
    return read_reports(h)


def read_reports(h):
    g = h.g
    g.advance(601)
    card = g.card
    initial = card.changes.copy()
    chip = bytes(g.storage.data)
    position = len(card.commands)
    link = read(h, 1)
    assert link[:4] == b"HLK1" and read(h, 2)[:4] == b"HPR2"
    assert not read(h, 3, length=63) and not read(h, 3, index=0)
    data = read(h, 3)
    assert data[:4] == b"HFM1" and data == read(h, 3)
    assert data[4:8] == link[16:20] and data[8:12] == link[8:12]
    assert read(h, 1)[:20] == link[:20]
    assert not g.stopped and bytes(g.storage.data) == chip and card.changes == initial
    assert set(card.commands[position:]) <= {13}  # ordinary idle status polls only
    return struct.unpack("<16I", data)


def handover(case):
    """Reconnect during real guest recording or JPEG writes, before sync."""
    disk_start = remote_busy_replug.disk
    hosts = []

    def observe(h):
        disk_start(h)
        hosts.append(h)

    # The standard helper assumes v008 writes only the first table. Check
    # both complete copies instead. Retain the AVI, JPEG and USB checks.
    with patch.object(remote_usb, "module_path", return_value=LAB), \
            patch.object(Card, "differences", mismatches), \
            patch.object(remote_video, "verify", partial(remote_video.verify, final_read=True)), \
            patch.object(remote_busy_replug, "disk", observe):
        remote_busy_replug.run(case)
    h, = hosts
    values = read_reports(h)
    assert values[3] == 1 and not any(values[8:15])
    assert values[4] == values[5] and values[6] == values[7] > 3
    inspect(h.g.card)
    print(f"PASS  {case}, HFM1 reports {values[7]} verified sectors and no missed pages", flush=True)


def fault(kind):
    """Observe actual low-level calls and suppress one simulated transfer."""
    original = checked_boot.attach_board
    marks, calls = [], []

    def observe(g, image):
        result = original(g, image)
        card = g.card
        secondary = card.first+card.length
        if kind == "conflict":
            data = bytearray(card.base)
            struct.pack_into("<I", data, secondary*SECTOR+4*120, 0xfffffff)
            card.base = bytes(data)
        elif kind == "disabled":
            data = bytearray(card.base)
            at = getattr(card, 'partition', 0)*SECTOR
            data[at+40] = data[at+6*SECTOR+40] = 128
            card.base = bytes(data)

        def transfer(cpu, pc, n, user):
            block = cpu.reg_read(UC_ARM_REG_R1)
            count = cpu.reg_read(UC_ARM_REG_R3)
            lr = cpu.reg_read(UC_ARM_REG_LR)
            if not (result[1] and result[1][0] <= lr < result[1][0]+65536):
                return
            assert block in (card.first, secondary)
            dest = 1 if block == card.first else 2
            access = "write" if pc == 0x26f70 else "read"
            calls.append((access, dest, count))
            if marks:
                return
            if (kind == f"{access}{dest}" or
                    kind == f"silent{dest}" and access == "write"):
                marks.append(block)
                # A nonzero return is an explicit I/O error. Returning zero
                # without doing the transfer models a lying controller.
                cpu.reg_write(UC_ARM_REG_R0, 0 if kind.startswith("silent") else 1)
                cpu.reg_write(UC_ARM_REG_PC, lr)
        for pc in (0x26f70, 0x26d10):
            g.cpu.hook_add(UC_HOOK_CODE, transfer, None, pc, pc)
        return result

    with patch.object(checked_boot, "attach_board", observe):
        g, _ = checked_boot.check(LAB.read_bytes(), {"HACKMERA.DAT": CFG},
                                  display=0x9107 if kind == "display" else 0x9109)
    card = g.card
    assert (g.get(CALL) == ORIGINAL) == (kind == "display")
    if kind == "clean":
        assert not mismatches(card)
        count = 64-(card.first%64)
        sequence = [("read",1,count), ("write",1,count), ("read",1,1),
                    ("read",2,1), ("write",2,1), ("read",2,1)]
        assert calls == sequence*3, calls
        counters = probe(g)
        assert counters[3:8] == (1,3,3,3,3) and not any(counters[8:15])
        print("PASS  simulated SD operation order and checksummed HFM1, HLK1 and HPR2 reads", flush=True)
        return
    assert card.first in card.changes and mismatches(card)
    assert not any(card.first+card.length <= k < card.root for k in card.changes)
    assert bool(marks) == kind.startswith(("read", "write", "silent"))
    if kind == "conflict":
        assert 120 in mismatches(card)
    # A primary failure never feeds a new allocation to the second FAT.
    # A failed secondary write is attempted exactly once, then suspended.
    assert calls.count(("write",2,1)) == int(kind in ("write2", "silent2"))
    if kind != "display":
        counters = probe(g)
        index = {"disabled":8, "read1":9, "read2":9, "write1":10, "silent1":11,
                 "conflict":12, "write2":13, "silent2":14}[kind]
        assert counters[3] == 3 and not counters[7] and counters[index], counters
    print(f"PASS  {kind}, no secondary change or repeated attempt", flush=True)


CASES = ("clean", "conflict", "disabled", "read1", "read2", "write1", "write2",
         "silent1", "silent2", "display")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    startup()
    for case in CASES:
        fault(case)
    before = shots(STANDARD)
    assert shots(LAB) == before
    print("PASS  original samples, developed scene and JPEG identical", flush=True)
    movie()
    for case in ("writing", "recording"):
        handover(case)
    assert list(graded(STANDARD)) == list(graded(LAB))
    print("PASS  detail, colour mixer and grain at 800 and 960 match the standard ARM build")
