"""Replay the Android InstallProviderTest hardware check on virtual v008.

INSTALL_CHECK_DIR is a local copy of the disposable emulator's InstallProbe
folder after LegacyChecks.begin. Set INSTALL_PROBE to the original prepared
folder for a schema 2 or 3 installation. Set INSTALL_DELAYED_STARTUP=1 only
for schema 3 (delayed startup sound). INSTALL_CHECK_RESULT must be a new sibling
directory. Use a private scratch parent and the LEGACY8 reference required by
install_cycle.py. No camera, device USB, owner backup or physical card is used.

The installed program, scheduler, file services, helper and reply run in ARM
code. Sensor replies, display ID, USB registers, SD card and chip are modeled.
This starts from the verified Android install image. For reserved outputs,
replay the original helper on an unreserved copy for comparison. Hold SD
read-stop completion low on the original helper for a negative control.
Only the successful run on the submitted fixture can export results.
"""
from hashlib import sha256
import os
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0

from install_cycle import (CONFIG, DELAYED, DELAYED_CONFIG, LOG, MEDIA, NEW, UPGRADE,
                           card_image, check_provider_log, checked_file, delayed_startup, file_on_card,
                           install_markers, installation_program, retained_markers, start, verify_media)
from loader_scope import reference
from pack import fingerprint
from shooting import MENU, START
from usb_start import Link, POWER, RESET, SETUP, USB
from virtual_card import Card, CLUSTER, SECTOR


SIZE = 0x200000
HELPER = "1fce7b875fe0f4a5fc9228e9932156b068bfe468253da63d345bdd623821547d"
RESERVED = "6c15453d236d3377be17d19d1461593a5b6dd78c600706d17a95fc4e99990d98"
RESULTS = {"HMSENSE.ID", "HMCOPY.HMB", "HMCOPY.OK"}
MODULE = "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"


class CheckCard(Card):
    """Fold completed transfers into the 12 MiB synthetic disk in RAM.

    The ordinary photo overlay holds 1024 changed sectors. This check writes
    4096 sectors plus metadata. Keep all the usual per-transfer DMA checks.
    """
    def __init__(self, base):
        super().__init__(base)
        self.base = bytearray(base)
        self.written = set()

    def read(self, sector):
        return bytes(super().read(sector))

    def transfer(self, board, port, value):
        ok = super().transfer(board, port, value)
        for sector, data in self.changes.items():
            self.written.add(sector)
            pos = sector * SECTOR
            assert len(data) == SECTOR and pos + SECTOR <= len(self.base)
            self.base[pos:pos+SECTOR] = data
        self.changes.clear()
        return ok


def helper(reserved):
    path = Path("build/reserved-8.module" if reserved else "build/checks-8.module")
    data = checked_file(path, 65536)
    assert sha256(data).hexdigest() == (RESERVED if reserved else HELPER)
    return data


def reservations(files):
    request = files["HMSNAP.REQ"]
    return {"HMSENSE.ID": files["HMSENSE.REQ"], "HMCOPY.OK": request,
            "HMCOPY.HMB": request * (SIZE // 64)}


def inputs(root, delayed):
    # Schemas 2 and 3 retain both settings slots and rename the tag to HMLINK.ID.
    # Without a probe, accept only the old unpadded fixture.
    markers = {}
    if "INSTALL_PROBE" in os.environ:
        markers = retained_markers(install_markers(Path(os.environ["INSTALL_PROBE"])))
    sizes = {"HACK.BIN": 65536, "HMPARK.MOD": 65536, "HACKMERA.DAT": 9504,
             LOG: SECTOR if markers else 244, "HMSENSE.REQ": 64, "HMSNAP.REQ": 64}
    sizes.update({name: len(data) for name, data in markers.items()})
    names = {p.name for p in root.iterdir()}
    expected = set(sizes) | {"DCIM", "SPIDCIM"}
    reserved = names == expected | RESULTS
    assert reserved or names == expected
    for sub in ("DCIM", "SPIDCIM"):
        directory = root / sub
        assert not directory.is_symlink() and directory.is_dir() and not directory.is_mount()
        assert {p.name for p in directory.iterdir()} == ({"PICT0001.JPG"} if sub == "DCIM" else set())
    assert checked_file(root/"DCIM/PICT0001.JPG", len(MEDIA)) == MEDIA
    files = {name: checked_file(root/name, size) for name, size in sizes.items()}
    config = DELAYED_CONFIG if delayed else CONFIG
    for name, digest in (("HMPARK.MOD", MODULE), ("HACKMERA.DAT", config)):
        assert sha256(files[name]).hexdigest() == digest, name
    assert files["HACK.BIN"] == helper(reserved)
    assert files["HMPARK.MOD"] == Path("build/hybrid/v008.arm").read_bytes()
    check_provider_log(files[LOG], files["HACKMERA.DAT"], padded=bool(markers))
    for name, data in markers.items():
        assert files[name] == data, name
    sensor, copy = files["HMSENSE.REQ"], files["HMSNAP.REQ"]
    assert sensor[:24] == b"HMSQ"+bytes([1, 8])+bytes(18) and any(sensor[24:60])
    assert copy[:16] == b"HMCP"+bytes([1, 8, 1, 0])+struct.pack("<II", SIZE, 0) and any(copy[16:60])
    for request in (sensor, copy):
        assert request[60:] == struct.pack("<I", fingerprint(request[:60]))
    if reserved:
        for name, data in reservations(files).items():
            assert checked_file(root/name, len(data)) == data, name
            files[name] = data
    return files


def read_file(card, name, size, allocation, *, missing_end=False):
    """Follow the first FAT for data, recording both allocation maps."""
    stem, ext = name.split(".")
    first, count = file_on_card(card, card.root, f"{stem:8}{ext:3}".encode())
    assert count == size
    cluster = (first-card.root)//CLUSTER + 2
    data = bytearray()
    while len(data) < size:
        sector = card.root + (cluster-2)*CLUSTER
        assert 3 <= cluster and (sector+CLUSTER)*SECTOR <= len(card.base)
        for i in range(CLUSTER):
            data.extend(card.read(sector+i))
        table, offset = divmod(cluster*4, SECTOR)
        assert cluster not in allocation
        first, mirror = (struct.unpack_from("<I", card.read(lba+table), offset)[0] & 0x0fffffff
                         for lba in (card.first, card.first+card.length))
        allocation[cluster] = (name, first, mirror)
        cluster = first
    # Only the fault injection may read a directory entry whose first
    # cluster is still marked free. Such an output must never be exported.
    if missing_end:
        assert name == "HMCOPY.OK" and size == 64 and cluster == mirror == 0
    else:
        assert cluster >= 0x0ffffff8
    return bytes(data[:size])


def verify_reserved(card, initial, outputs):
    """Allow only the reserved bytes and their directory write timestamps."""
    # The fresh test image places these three short names in the first
    # directory sector and mcopy allocates the reserved image contiguously.
    before = Card(initial)
    expected = bytearray(initial)
    allowed = {1, card.root}  # The guest rewrites FSInfo byte-for-byte.
    for name in RESULTS:
        stem, ext = name.split(".")
        short = f"{stem:8}{ext:3}".encode()
        row, = (i for i in range(0, SECTOR, 32) if before.read(card.root)[i:i+11] == short)
        timestamp = card.root * SECTOR + row + 22
        expected[timestamp:timestamp+4] = card.base[timestamp:timestamp+4]
        sector, size = file_on_card(before, before.root, short)
        assert size == len(outputs[name])
        pos = sector * SECTOR
        expected[pos:pos+size] = outputs[name]
        allowed.update(range(sector, sector + (size + SECTOR - 1) // SECTOR))
    assert card.written <= allowed, sorted(card.written - allowed)
    # Includes both entire FATs, old files, directory names, sizes and clusters.
    assert card.base == expected


def live_id(g):
    link = Link(g)
    g.power = POWER
    link.wait_for_reset()
    link.event(RESET)
    link.request(1, 18, capture=False)
    g.advance(150)
    assert link.clocks == 2
    link.event(RESET)
    assert link.request(1, 18)[8:12] == bytes.fromhex("3f1b0183")
    g.set(USB+0x34c, 2)
    link.requests.extend([0x00014ac0, 0x0040484d])
    link.receiving = True
    link.output.clear()
    link.event(SETUP)
    assert not link.requests and not link.lanes and len(link.output) == g.get(USB+0x350) == 64
    return bytes(link.output)


def exercise(source, *, legacy=False, stuck=False):
    delayed = delayed_startup()
    files = inputs(source, delayed)
    if legacy:
        files = {name: data for name, data in files.items() if name not in RESULTS}
        files["HACK.BIN"] = helper(False)
    reserved = RESULTS <= files.keys()
    assert not (reserved and stuck)
    installed = installation_program(reference(8), delayed)
    if "INSTALL_PROBE" in os.environ:
        probe = Path(os.environ["INSTALL_PROBE"])
        assert checked_file(probe/(DELAYED if delayed else NEW), len(installed)) == installed
        assert checked_file(probe/"HACKMERA.DAT", 9504) == files["HACKMERA.DAT"]
    chip = installed.ljust(0x180000, b"\xff") + b"\x6d"*0x80000
    initial = card_image(files)
    with patch("virtual_card.Card", CheckCard):
        g = start(chip, initial, files["HACK.BIN"])
    g.card.stuck_stop = stuck
    reads, started, page = g.board
    pages, snapshots, stops, flushes = [], [], [], []

    def observe(cpu, pc, length, _):
        # Record only helper calls to v008's real read_page, not unrelated
        # startup reads of graphics or settings. Never supply the read data.
        if pc == 0x2740c:  # Return from v008's SD stop wait at 0x2b258.
            stops.append(cpu.reg_read(UC_ARM_REG_R0))
        elif started and started[0] <= cpu.reg_read(UC_ARM_REG_LR) < started[0]+16384:
            if pc == 0xe23cc:
                flushes.append(cpu.reg_read(UC_ARM_REG_R0))
                return
            pos = cpu.reg_read(UC_ARM_REG_R0)
            if pos == 0:
                snapshots.append(bytes(g.storage.data))
            pages.append(pos)

    for pc in (0x119c, 0xe23cc, 0x2740c):
        g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)
    g.advance(2000)
    assert g.states == [START, MENU] and len(started) == 1 and page() == 1
    assert [r for r in reads if r != 0xfd] == [2, 3, 3, 2, 2, 3]
    assert pages == list(range(0, SIZE, 256))*2
    assert flushes == [2, 2, 2]  # Sensor report, chip copy, receipt.
    assert stops and set(stops) == ({0xffffffff} if stuck else {0})
    live = live_id(g)
    allocation = {}
    report = read_file(g.card, "HMSENSE.ID", 64, allocation)
    image = read_file(g.card, "HMCOPY.HMB", SIZE, allocation)
    receipt = read_file(g.card, "HMCOPY.OK", 64, allocation, missing_end=stuck)
    assert report[:12] == b"HMSI"+bytes([1, 8, 1, 5, 0x3c, 1, 1, ord("D")])
    assert struct.unpack_from("<6H", report, 12) == (0x140a,)*3 + (0x9109,)*3
    assert report[24:60] == files["HMSENSE.REQ"][24:60]
    assert report[60:] == struct.pack("<I", fingerprint(report[:60]))
    # The camera initialized a settings page before starting the helper.
    # Compare both reads with the simulated chip at the start of each pass.
    assert snapshots == [image, image]
    assert image[:0x17f000] == chip[:0x17f000] and image[0x17f200:] == chip[0x17f200:]
    expected = bytearray(files["HMSNAP.REQ"])
    expected[7] = 2
    struct.pack_into("<I", expected, 12, fingerprint(image))
    struct.pack_into("<I", expected, 60, fingerprint(expected[:60]))
    assert receipt == expected
    assert live == report
    assert UPGRADE not in g.calls and not g.storage.erases and not g.storage.pages
    assert g.storage.data[:0x170000] == chip[:0x170000] and g.storage.data[0x180000:] == chip[0x180000:]
    verify_media(g.card)
    for name, data in files.items():
        if name in RESULTS:
            continue
        assert read_file(g.card, name, len(data), allocation) == data, name
    outputs = {"HMSENSE.ID": report, "HMCOPY.HMB": image, "HMCOPY.OK": receipt, "live.id": live}
    stale = [(name, mirror) for name, first, mirror in allocation.values() if first != mirror]
    if reserved:
        assert not stale
        verify_reserved(g.card, initial, outputs)
        print("PASS  reserved outputs filled in place, both FATs and all other files unchanged")
        return outputs
    # As in virtual_card.Card.differences, new allocations update the
    # first map only. Never export this test volume or a repaired map.
    expected = RESULTS - {"HMCOPY.OK"} if stuck else RESULTS
    assert len(stale) == (65 if stuck else 66) and {name for name, _ in stale} == expected
    assert all(mirror == 0 for _, mirror in stale)
    if stuck:
        print("PASS  stuck SD stop, three flushes and intact bytes but an unallocated receipt")
        return None
    print("PASS  SD stop completed, all 66 clusters allocated in first FAT only")
    return outputs


def main():
    source = Path(os.environ["INSTALL_CHECK_DIR"]).absolute()
    result = Path(os.environ["INSTALL_CHECK_RESULT"]).absolute()
    assert source.resolve(strict=True) == source and source.is_dir() and not source.is_mount()
    assert source.parent == result.parent and source != result
    assert not result.exists() and not result.is_symlink()
    outputs = exercise(source)
    if (source/"HMCOPY.HMB").exists():
        assert exercise(source, legacy=True) == outputs
        print("PASS  all four results match the original unreserved helper")
    assert exercise(source, legacy=True, stuck=True) is None
    result.mkdir(mode=0o700, exist_ok=False)
    for name, data in outputs.items():
        path = result/name
        with path.open("xb") as f:
            f.write(data)
        assert checked_file(path, len(data)) == data
    print("PASS  Android provider check, two full chip reads, matched card and live ID, original files intact")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    main()
