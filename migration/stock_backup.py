"""Test the normal v008 disk and card-update paths before installation.

Only a private local, hash-checked reference runs under Unicorn. This test
does not open a USB device, use a physical card or query service interfaces.
"""
import os
from pathlib import Path
import struct
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0
from checked_boot import fat
from pack import fingerprint
from usb_start import replay, USB, SETUP
from virtual_card import Guest, CLUSTER, SECTOR


class Stock(Guest):
    def __init__(self, number, path, volume):
        super().__init__(number, path, volume)
        self.calls = []
        self.opens = []

        def observe(cpu, pc, length, _):
            if pc == 0xe2e48:
                arg = cpu.reg_read(UC_ARM_REG_R0)
                data = bytes(cpu.mem_read(arg, 64)).split(b'\0')[0]
                self.opens.append(data)
            self.calls.append(pc)

        for pc in (0x21624, 0x2117c, 0xe2e48, 0xe3130):
            self.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)


def tag(data):
    assert len(data) == 60
    return data + struct.pack("<I", fingerprint(data))


def check():
    files = {
        "HACK.BIN": Path("build/checks-8.module").read_bytes(),
        "HMSENSE.REQ": tag(b"HMSQ" + bytes([1, 8]) + bytes(18) + bytes(range(36))),
        "HMSNAP.REQ": tag(b"HMCP" + bytes([1, 8, 1, 0]) +
                          struct.pack("<II", 0x200000, 0) + bytes(range(44))),
        "HMPARK.MOD": bytes(65536),
    }
    link = replay(8, Path(os.environ["LEGACY8"]), fat(files), guest_type=Stock)
    g = link.g
    # Standard USB Mass Storage Bulk-Only Transport GET_MAX_LUN.
    g.set(USB + 0x34c, 2)
    link.requests.extend([0xfea1, 1 << 16])
    link.receiving = True
    link.output.clear()
    link.event(SETUP)
    assert bytes(link.output) == bytes(1) and g.get(USB + 0x350) == 1
    assert g.calls.count(0x21624) == 1
    assert 0x2117c not in g.calls and 0xe3130 not in g.calls
    assert not any(b'HACK.BIN' in name.upper() for name in g.opens)
    # A normal boot creates media folders. Check root entries and file
    # contents independently of the observed file calls.
    observed = {}
    for i in range(CLUSTER):
        block = g.card.read(g.card.root + i)
        for k in range(0, SECTOR, 32):
            row = block[k:k+32]
            if row[0] in (0, 0xe5) or row[11] & 8:
                continue
            if row[11] & 16:
                assert row[:11] in (b'DCIM       ', b'SPIDCIM    ')
                continue
            name = row[:8].decode().rstrip() + '.' + row[8:11].decode().rstrip()
            sector, count = g.card.entry(g.card.root, row[:11])
            observed[name] = b''.join(g.card.read(sector + j)
                                      for j in range((count+511)//512))[:count]
    assert observed == files, list(observed)
    print("PASS  Stock v008 exposes one disk unit, leaves check requests untouched and exports no backup")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    check()
