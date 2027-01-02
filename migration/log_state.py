"""Replay v008 startup and state writes on a synthetic, fragmented FAT32 card.

From the firmware root, set LEGACY8, then run with Unicorn, dosfstools and mtools:
    python3 -B migration/log_state.py
    python3 -B migration/log_state.py --baseline /path/to/older/module

The default checks the 0.3.15-dev two-step report. An optional 0.3.7-dev
baseline reproduces the stale allocation entries after truncation. All
inputs are pinned builds or synthetic test files. The simulator records SD
transfers and restricts a native write to its first bytes. It does not model
physical power failure or internal storage-controller reordering.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2

import checked_boot
from install_cycle import card_image, handoff
from owner_same_card import KEEP, contents, read_volume, state, tool
from pack import fingerprint
from shooting import MENU, PHOTO
from virtual_card import Card, CLUSTER, SECTOR, SECTORS


LOADER = "e7fc1eaa9dd1c6a9b44d4f17b9a89545b2fb381715ffc3f9ceb53e733d411810"
V0315 = "afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"
V037 = "0305f1c46d5f8eb52960410e383e12073cd6823799a9389ccd2874ca449548b6"
LOG = "HACKLOG.TXT"
STATES = ("HMST0.DAT", "HMST1.DAT")
CFG = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()


@contextmanager
def volume(base):
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/"test.fat"
        with path.open("xb") as f:
            f.truncate(SECTORS*SECTOR)
            f.write(base)
        yield path


def fixture(module, old=None, refusal=False, reserved=False):
    files = {"HACK.BIN": module}
    if not refusal:
        files["HACKMERA.DAT"] = CFG
    files[STATES[0]], files[STATES[1]] = state(CFG, 2), state(CFG, 1)
    if reserved:
        # Stand-ins for the host's invalid, nonempty reservation files.
        assert old is None
        files[STATES[0]] = files[STATES[1]] = b"!".ljust(28)
        files[LOG] = b"!".ljust(SECTOR)
    elif old is not None:
        files[LOG] = old
    # Allocate later files and leave an earlier gap. Truncating a log at
    # the end of a packed volume can accidentally reuse the same cluster.
    with volume(card_image({"PAD.TMP": b"gap", **files})) as path:
        tool(path, "mmd", "::RAW", "::HMETA")
        for name, data in KEEP.items():
            if name != "DCIM/PICT0001.JPG":
                tool(path, "mcopy", "-", "::"+name, data=data)
        tool(path, "mdel", "::PAD.TMP")
        assert contents(path) == {**KEEP, **files}
        return read_volume(path)


def boot(module, base, cuts=None, late=False):
    original = checked_boot.attach_board

    def observe(g, image):
        result = original(g, image)
        # Keep intermediate transfers. Card.changes normally retains only
        # the final bytes written to a sector, hiding an unflushed marker.
        class Journal(dict):
            def __setitem__(self, sector, data):
                if sector >= g.card.root:
                    g.transfers.append((sector, data))
                super().__setitem__(sector, data)
        g.transfers = []
        g.card.changes = Journal(g.card.changes)
        if cuts is not None:
            def shorten(cpu, pc, n, data):
                # v008 FW_WRITE. Let the native filesystem do the actual
                # write and return its byte count to the unmodified caller.
                p = cpu.reg_read(UC_ARM_REG_R1)
                size = cpu.reg_read(UC_ARM_REG_R2)
                if size == 28 and cpu.mem_read(p, 4) == b"HMS1" and "state" not in cuts:
                    cuts["state"] = 8
                    cpu.reg_write(UC_ARM_REG_R2, 8)
                if (9 <= size <= SECTOR and "log" not in cuts and
                        cpu.mem_read(p, 9) in (b"Hackmera ", b"!ackmera ")):
                    line = bytes(cpu.mem_read(p, size)).index(b"\r\n")+2
                    cuts["log"] = line
                    cpu.reg_write(UC_ARM_REG_R2, line)
            g.cpu.hook_add(UC_HOOK_CODE, shorten, None, 0xe3130, 0xe3130)
        return result

    with patch.object(checked_boot, "fat", return_value=base), \
            patch.object(checked_boot, "attach_board", observe):
        g, reads = checked_boot.check(module, {}, late=late)
    assert reads and g.mode == MENU and not g.stopped
    return g


def cluster(card, name):
    stem, ext = name.split(".")
    first, _ = card.entry(card.root, (stem.ljust(8)+ext).encode(), limit=127)
    return (first-card.root)//CLUSTER+2


def inspect(card, modified, expected, mirrored=0):
    # Compare both complete tables, without Card.populated() or any repair.
    stale = set()
    for i in range(card.length):
        first = card.read(card.first+i)
        second = card.read(card.first+card.length+i)
        if first != second:
            stale.update(128*i+k for k, (a, b) in enumerate(zip(
                struct.unpack("<128I", first), struct.unpack("<128I", second))) if a != b)
    with volume(card.base) as path:
        before = contents(path)
        with path.open("r+b") as f:
            for i, sector in card.changes.items():
                assert (i+1)*SECTOR <= len(card.base)
                f.seek(i*SECTOR)
                f.write(sector)
            f.seek(0)
            image = f.read(len(card.base))
        after = contents(path)
    assert {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} == modified
    prior = Card(card.base)
    old = {cluster(prior, name) for name in modified if name in before}
    new = {cluster(card, name) for name in modified}
    if mirrored:
        assert not stale and not expected and len(old ^ new)==mirrored
        # Matching damaged maps would also pass a plain equality check.
        delta=set()
        for i in range(card.length):
            a,b=prior.read(prior.first+i),card.read(card.first+i)
            if a!=b:
                delta.update(i*128+j for j,(x,y) in enumerate(zip(
                    struct.unpack("<128I",a),struct.unpack("<128I",b))) if x!=y)
        assert delta==old ^ new, (delta,old,new)
    else:
        assert len(stale) == expected and stale == old ^ new, (stale, old, new)
    # Only the FSInfo sector, root directory and the first sector of each
    # affected one-cluster file may be written outside the first FAT.
    sectors = {1, card.root} | {card.root+(c-2)*CLUSTER for c in new}
    written = {i for i in card.changes if not card.first <= i < card.first+card.length*(2 if mirrored else 1)}
    assert written == sectors, (written, sectors)
    if not expected and not mirrored:
        assert written == card.changes.keys()
    return after, image


def sequence(data):
    assert len(data) == 28 and data[:4] == b"HMS1" and data[8:12] == CFG[4:8]
    assert fingerprint(data[8:]) == int.from_bytes(data[4:8], "little")
    return int.from_bytes(data[12:16], "little")


def report_writes(g):
    first, _ = g.card.entry(g.card.root, b"HACKLOG TXT", limit=127)
    return [data for sector, data in g.transfers if sector == first]


def published(g, text):
    # A positive-length prefix of the first write starts with "!". The
    # second write changes only byte zero of the verified body. Zero bytes
    # reaching the card can always leave the entire old report in place.
    staged, final = report_writes(g)
    assert staged.startswith(b"!ackmera ") and final == b"H"+staged[1:]
    assert final[:len(text)] == text


def initial_reservations(module):
    g = boot(module, fixture(module, reserved=True), late=True)
    files, _ = inspect(g.card, {LOG}, 0)
    assert len(files[LOG]) == SECTOR and files[LOG].rstrip().endswith(b"Startup 0.")
    published(g, files[LOG])
    assert files[STATES[0]] == files[STATES[1]] == b"!".ljust(28)
    for bit in (2, 3, 4):
        g.button(bit, 38, 201)
    saved, disk = inspect(g.card, {LOG, *STATES}, 0)
    assert [sequence(saved[name]) for name in STATES] == [2, 1]
    reboot = boot(module, disk)
    live, log = handoff(reboot, film_count=CFG[8])
    assert len(log) == SECTOR and int.from_bytes(live[32:36], "little") == 2
    inspect(reboot.card, {LOG}, 0)
    print("PASS  reserved log and settings, late mount, two saves and restart without FAT writes")


def exercise(module, current):
    # A missing log still requires one allocation in either profile.
    g = boot(module, fixture(module))
    live, fresh = handoff(g, film_count=CFG[8])
    assert live[12:16] == CFG[4:8] and int.from_bytes(live[32:36], "little") == 2
    files, _ = inspect(g.card, {LOG}, 0 if current else 1, mirrored=int(current))
    assert files[LOG] == fresh and fresh.endswith(b"Startup 0.\r\n")
    header = fresh.split(b"\r\n", 1)[0]
    assert re.fullmatch(rb"Hackmera [\w.-]+ v008 at [0-9a-f]{8}", header)
    old = re.sub(rb"Link [0-9a-f]{8}\.", b"Link deadbeef.", fresh)
    old = old.replace(header.split()[1], b"0.3.06-dev" if current else b"0.3.6-dev")
    assert len(old) == len(fresh) and old != fresh
    print("PASS  fresh log and USB status, checked FAT entries on creation", flush=True)

    g = boot(module, fixture(module, old))
    files, _ = inspect(g.card, {LOG}, 0 if current else 2)
    assert files[LOG] == fresh
    if current:
        published(g, fresh)
    for bit in (2, 3, 4):  # Play opens Photo. Down then Up saves both generations.
        g.button(bit, 38, 201)
    assert g.mode == PHOTO and not g.stopped
    saved, disk = inspect(g.card, {LOG, *STATES}, 0 if current else 6)
    assert [sequence(saved[name]) for name in STATES] == [4, 3]
    assert saved[LOG].startswith(fresh+b"Mount ")
    if current:
        reboot = boot(module, disk)
        live, log = handoff(reboot, film_count=CFG[8])
        assert int.from_bytes(live[32:36], "little") == 4
        restarted, _ = inspect(reboot.card, {LOG}, 0)
        assert restarted[LOG] == log and len(log) == len(saved[LOG])
        published(reboot, log)
        assert re.sub(rb"Link [0-9a-f]{8}\.", b"Link.", log.rstrip(b" ")) == \
            re.sub(rb"Link [0-9a-f]{8}\.", b"Link.", fresh)
        initial_reservations(module)
    print(f"PASS  boot and two saves, {0 if current else 6} differing FAT entries, media intact", flush=True)

    g = boot(module, fixture(module, old, refusal=True))
    files, _ = inspect(g.card, {LOG}, 2)
    assert files[LOG] == header+b"\r\nHACKMERA.DAT invalid or missing. Stock mode.\r\n"
    if current:
        published(g, files[LOG])
    files, _ = inspect(boot(module, fixture(module, old.ljust(4096, b"x"))).card, {LOG},
                       0 if current else 2, mirrored=2 if current else 0)
    assert files[LOG] == fresh
    print("PASS  oversized log replaced, precise two-line refusal without stale text", flush=True)
    interrupted_writes(module, current, fresh, old, len(header)+2)


def interrupted_writes(module, current, fresh, old, header_length):
    cuts = {}
    g = boot(module, fixture(module, old), cuts)
    partial, _ = inspect(g.card, {LOG}, 0 if current else 2)
    n = cuts["log"]
    assert n == header_length and b"Link deadbeef." in old[n:] and b"Ready." in old[n:]
    if current:
        # This failure previously published the new version and stale success.
        assert partial[LOG] == b"!"+fresh[1:n]+old[n:]
        assert all(data.startswith(b"!") for data in report_writes(g))
        rejected = boot(module, fixture(module, old, refusal=True), {})
        files, _ = inspect(rejected.card, {LOG}, 2)
        assert files[LOG] == b"!"+fresh[1:n]
        print("PASS  no valid header after a short success or refusal write", flush=True)
    else:
        assert partial[LOG] == fresh[:n]
        print("PASS  short truncating write leaves only the new header", flush=True)

    g.button(2, 38, 201)
    g.button(3, 38, 201)
    assert g.mode == PHOTO and cuts["state"] == 8
    partial, disk = inspect(g.card, {LOG, STATES[1]}, 0 if current else 4)
    bad = partial[STATES[1]]
    assert partial[STATES[0]] == state(CFG, 2)
    assert len(bad) == (28 if current else 8)
    if current:
        assert fingerprint(bad[8:]) != int.from_bytes(bad[4:8], "little")
        # A reboot must select slot zero despite the interrupted write to slot one.
        reboot = boot(module, disk)
        live, _ = handoff(reboot, film_count=CFG[8])
        assert int.from_bytes(live[32:36], "little") == 2
        inspect(reboot.card, {LOG}, 0)
    g.button(4, 38, 201)
    retried, _ = inspect(g.card, {LOG, STATES[1]}, 0 if current else 4)
    assert retried[STATES[0]] == state(CFG, 2)
    assert sequence(retried[STATES[1]]) == 3
    print("PASS  short state write leaves good generation intact, retry saves the other slot")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--baseline", type=Path, metavar="MODULE", help="compare a pinned 0.3.7-dev build")
    args = parser.parse_args()
    path = args.baseline or Path("build/hybrid/v008.arm")
    assert path.is_file() and path.stat().st_size == 65536
    image = path.read_bytes()
    assert sha256(image).hexdigest() == (V037 if args.baseline else V0315), "Unknown module for this profile"
    assert sha256(Path("build/hybrid/loader.arm").read_bytes()).hexdigest() == LOADER
    exercise(image, args.baseline is None)
