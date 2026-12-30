"""Offline one-card LAB -> v008 -> Android 0.3.14-dev rehearsal.

Run with LEGACY8, OWNER_DIAGNOSTIC_IMAGE and HYBRID_TEST_OUTPUT as in
install_cycle.py. Only the pinned program prefix is used. No physical card,
phone history, private camera settings or user media are inputs or outputs.
The host-side archive, cleanup and transfer are simulated, not Android
authorizations. Each boot begins after the modeled processor handoff.
"""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from zipfile import ZipFile

from install_cycle import (MEDIA, NEW, OLD, card_image, fingerprint, inputs,
                           owner_chip, owner_reinstall, owner_stock_boot,
                           program, reference, start, update)
from virtual_card import Card, CLUSTER, SECTOR, SECTORS


# Sentinels check file preservation, not media decoding. Include files
# spanning multiple clusters and an unrelated item at the volume root.
KEEP = {
    "DCIM/PICT0001.JPG": MEDIA,
    "DCIM/MOVI0002.AVI": b"RIFF"+b"movie"*17000,
    "RAW/PICT0001.DNG": b"II*\0"+bytes(range(256))*257,
    "HMETA/PICT0001.HMR": b"HMR1"+bytes(range(96)),
    "NOTES.TXT": b"unrelated user file\n",
}
DIRS = {"DCIM/", "SPIDCIM/", "RAW/", "HMETA/"}
STAGE = "HI678ABC.TMP"


def state(cfg, sequence):
    # mods/state.c keeps two generations tied to the settings hash.
    data = cfg[4:8]+struct.pack("<II8B", sequence, 0, 0, 0, 1, 0, 31, 0, 1, 0)
    return b"HMS1"+struct.pack("<I", fingerprint(data))+data


def tool(volume, name, *args, data=b""):
    return subprocess.run([name, "-i", volume, *args], input=data, stdout=subprocess.PIPE,
                          check=True, timeout=15).stdout


def contents(volume):
    listing = tool(volume, "mdir", "-b", "-s", "::/").decode().splitlines()
    assert all(s.startswith("::/") for s in listing)
    names = [s[3:] for s in listing]
    assert len({s.upper() for s in names}) == len(names)
    assert {s for s in names if s.endswith("/")} == DIRS
    return {s: tool(volume, "mcopy", "::"+s, "-") for s in names if s not in DIRS}


def read_volume(volume):
    with volume.open("rb") as f:
        data = f.read(12 << 20)
    Card(data)  # require both FAT copies to agree before each firmware boot
    return data


def prepare(volume, prior, installation, keep_settings):
    # Re-read a complete off-volume archive and the card against the fixed
    # fixture before deleting anything. Never derive deletion targets from
    # names supplied by a directory listing, receipt or archive.
    expected = {**KEEP, **prior}
    before = contents(volume)
    assert before == expected
    archive = BytesIO()
    with ZipFile(archive, "w") as saved:
        for name, data in before.items():
            saved.writestr(name, data)
    with ZipFile(archive) as saved:
        assert {k: saved.read(k) for k in saved.namelist()} == expected
    assert contents(volume) == expected
    remove = [OLD] if keep_settings else list(prior)
    for name in remove:
        tool(volume, "mdel", "::"+name)
        del expected[name]
    assert contents(volume) == expected

    if not keep_settings:
        for name, data in installation.items():
            if name != NEW:
                tool(volume, "mcopy", "-", "::"+name, data=data)
                expected[name] = data
    tool(volume, "mcopy", "-", "::"+STAGE, data=installation[NEW])
    assert contents(volume) == {**expected, STAGE: installation[NEW]}
    tool(volume, "mren", "::"+STAGE, "::"+NEW)
    expected[NEW] = installation[NEW]
    assert contents(volume) == expected
    return expected, archive


def check_maps(card, keep_settings):
    # v008 may update only the first of two FATs. Do not repair either.
    # Only the single-cluster startup log may explain a difference here.
    offsets = {((i-card.first) % card.length) for i in card.changes
               if card.first <= i < card.root}
    stale = set()
    for offset in offsets:
        a = card.read(card.first+offset)
        b = card.read(card.first+offset+card.length)
        stale.update(128*offset+i for i, (x, y) in
                     enumerate(zip(struct.unpack("<128I", a), struct.unpack("<128I", b))) if x != y)
    logs = [card, Card(card.base)] if keep_settings else [card]
    last = (len(card.base)//SECTOR-card.root)//CLUSTER + 1
    clusters = {(c.entry(c.root, b"HACKLOG TXT", limit=last)[0]-c.root)//CLUSTER+2 for c in logs}
    assert stale <= clusters, (stale, clusters)
    print(f"INFO  {len(stale)} differing FAT entries after guest startup (log only)", flush=True)


def check_run(work, stock_boot, prior, installation, keep_settings):
    # Fork the exact post-stock sector image for each independent trial.
    # No reformat, new volume ID, repaired FAT or reset of guest preferences.
    base = stock_boot.card.base
    volume = work/"scratch.fat"
    with volume.open("xb") as f:
        f.truncate(SECTORS*SECTOR)
        f.write(base)
    assert read_volume(volume) == base
    expected, archive = prepare(volume, prior, installation, keep_settings)
    staged = read_volume(volume)
    assert staged[:SECTOR] == base[:SECTOR]
    hybrid, status = owner_reinstall(stock_boot, staged, installation)
    assert int.from_bytes(status[32:36], "little") == (2 if keep_settings else 0)
    card = hybrid.card
    with volume.open("r+b") as f:
        for sector, data in card.changes.items():
            assert 0 <= sector < len(staged)//SECTOR and len(data) == SECTOR
            f.seek(sector*SECTOR)
            f.write(data)
    # Inspect the actual guest changes, including any newly allocated log.
    current = contents(volume)
    log = current.pop("HACKLOG.TXT")
    assert log == card.read_file(card.root, b"HACKLOG TXT", SECTOR)
    assert log != prior["HACKLOG.TXT"]
    check_maps(card, keep_settings)
    expected.pop("HACKLOG.TXT", None)
    assert current == expected
    with ZipFile(archive) as saved:
        assert {k: saved.read(k) for k in saved.namelist()} == {**KEEP, **prior}
    mode = "only original installer removed" if keep_settings else "verified app files replaced"
    print(f"PASS  one volume, {mode}, original archive and all media intact", flush=True)


def exercise():
    assert "INSTALL_PROBE" not in os.environ
    stock = reference(8)
    installation = inputs()
    module, cfg = installation["HACK.BIN"], installation["HACKMERA.DAT"]
    assert Path("hybrid/firmware/VERSION").read_text().strip() == "0.3.14-dev"
    assert module == Path("build/hybrid/v008.arm").read_bytes()
    assert sha256(module).hexdigest() == "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"
    assert sha256(cfg).hexdigest() == "bdbf80a62866c084c3651fa6ef42fc36827e9eff368ed3402b85a28c2dcf0448"
    assert installation[NEW] == program(stock)
    chip = owner_chip(Path(os.environ["OWNER_DIAGNOSTIC_IMAGE"]))
    prior = {
        "HACK.BIN": module, "HACKMERA.DAT": cfg,
        "HMST0.DAT": state(cfg, 2), "HMST1.DAT": state(cfg, 1),
        "HMLINK.ID": b"Hackmera 01234567-89ab-4cde-8123-456789abcdef",
        "HACKLOG.TXT": b"Hackmera 0.3.14-dev (v008)\r\nLink 00000001.\r\nReady. Films 1.\r\n",
        OLD: stock,
    }
    with tempfile.TemporaryDirectory() as work:
        volume = Path(work)/"scratch.fat"
        with volume.open("xb") as f:
            f.truncate(SECTORS*SECTOR)
            f.write(card_image(prior))
        tool(volume, "mmd", "::RAW", "::HMETA")
        for name, data in KEEP.items():
            if name != "DCIM/PICT0001.JPG":
                tool(volume, "mcopy", "-", "::"+name, data=data)
        assert contents(volume) == {**KEEP, **prior}
        base = read_volume(volume)
    lab = start(chip, base, module)
    restored = update(lab, stock, OLD)
    assert not lab.card.changes
    stock_boot = owner_stock_boot(restored, base)
    # A stock mount can rewrite the FAT32 free-space hint identically.
    # Require all sector contents, including that hint, to be unchanged.
    assert all(data == base[i*SECTOR:(i+1)*SECTOR]
               for i, data in stock_boot.card.changes.items())
    for keep_settings in (True, False):
        with tempfile.TemporaryDirectory() as work:
            check_run(Path(work), stock_boot, prior, installation, keep_settings)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    exercise()
