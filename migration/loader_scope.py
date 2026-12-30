"""Measure the existing v008 loader changes against the normal updater.

Run from the firmware root after make hybrid-kit, with LEGACY8 and, for
the cross-version comparison, LEGACY6 and LEGACY12. Only the pinned v008
updater runs, with the virtual card and flash services in update_evidence.
No camera access or output files. The loader region alone is not an update.
"""
from hashlib import sha256
import os
from pathlib import Path
from unittest.mock import patch

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

import update_evidence as update
from startup import PROFILES


SECTOR = 0x10000
PAGE = 256
LOADER = slice(0x21824, 0x218d0)
STAMP = slice(0x218d0, 0x218dc)
CLOCK = slice(0x1fae8, 0x1faec)
SOUND = slice(0x63bc, 0x63c0)


def reference(number):
    path = Path(os.environ[f"LEGACY{number}"])
    assert path.is_file() and path.stat().st_size <= 0x200000
    data = path.read_bytes()
    assert sha256(data).hexdigest() == PROFILES[number][0]
    return data[:update.LENGTH]


def differences(left, right):
    assert len(left) == len(right)
    return sum(a != b for a, b in zip(left, right))


def updater(before, after):
    # Reuse the stock updater test and observe its emulated flash calls.
    # No changes to the guest or its virtual flash service responses.
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    calls = {"FLASH_ERASE64K": [], "FLASH_PROGRAM": [], "FLASH_READ": []}

    def record(cpu, pc, size, addresses):
        addresses.append(cpu.reg_read(UC_ARM_REG_R0))

    for op, addresses in calls.items():
        address = update.BUILDS["v008"]["addr"][op]
        cpu.hook_add(UC_HOOK_CODE, record, addresses, address, address)
    with patch.object(update, "Uc", return_value=cpu):
        update.check(before, after)
    # The final call addresses 0x179000, inside the settings sector.
    erased = [a // SECTOR * SECTOR for a in calls["FLASH_ERASE64K"]]
    assert erased == list(range(0, 0x180000, SECTOR))
    assert calls["FLASH_PROGRAM"] == calls["FLASH_READ"] == list(range(0, update.LENGTH, PAGE))


def check():
    stock = reference(8)
    loader = Path("build/hybrid/loader.arm").read_bytes()
    normal = update.program(stock)
    assert len(loader) == 172 and normal[LOADER] == loader
    assert LOADER.start // PAGE == (LOADER.stop - 1) // PAGE
    assert differences(stock[LOADER], loader) == 127
    assert differences(stock[STAMP], normal[STAMP]) == 8
    assert differences(stock[CLOCK], normal[CLOCK]) == 4

    # Compare both existing Android HybridKit.install outputs in memory.
    delayed = bytearray(normal)
    delayed[SOUND] = (0xe3a00001).to_bytes(4, "little")
    assert sha256(delayed).hexdigest() == "988fd7e1ec2476ed635c7c802016a54545836b29261cc8a83fbce0e1cc0c5b62"
    for label, image, count, pages in (
            ("normal", normal, 139, {0x1fa00, 0x21800}),
            ("delayed", bytes(delayed), 143, {0x6300, 0x1fa00, 0x21800})):
        changed = [i for i, (a, b) in enumerate(zip(stock, image)) if a != b]
        assert len(changed) == count and {i // PAGE * PAGE for i in changed} == pages
        sectors = sorted({i // SECTOR * SECTOR for i in changed})
        print(f"PASS  v008 {label}, {count} changed bytes, sectors {', '.join(map(hex, sectors))}")
        updater(stock, image)
    updater(normal, stock)
    print("PASS  v008 loader differs in 127 of 172 bytes. Both installs and normal restore "
          "erase 24 sectors including settings, write 5776 pages and verify each page.")

    for number, total, site in ((6, 920126, 136), (12, 762455, 10)):
        if f"LEGACY{number}" not in os.environ:
            continue
        other = reference(number)
        assert stock[:512] == other[:512]
        assert differences(stock, other) == total
        assert differences(stock[LOADER], other[LOADER]) == site
        print(f"PASS  v{number:03} vs v008, same header, {total} differences in first "
              f"{len(stock)} bytes, {site} at the v008 loader site")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    check()
