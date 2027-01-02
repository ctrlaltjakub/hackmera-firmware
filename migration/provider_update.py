"""Rehearse a 0.3.14 → 0.3.15 card transfer using two emulated v008 starts.

Called from the disposable Android provider test. Only read fixed synthetic
fixtures and verified project extensions. No physical hardware, firmware
installation or user photograph is needed.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import struct

from install_cycle import MEDIA, UPGRADE, card_image, handoff, start
from loader_scope import reference
from shooting import MENU, START
from update_evidence import program

OLD = "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"
NEW = "afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"
SETTINGS = "bdbf80a62866c084c3651fa6ef42fc36827e9eff368ed3402b85a28c2dcf0448"


def run(root, after):
    chip = program(reference(8)).ljust(0x180000, b"\xff")+b"\x6d"*0x80000
    prefix = root/"before"
    if not after:
        prefix.mkdir()
        old = Path(os.environ["HACKMERA_PREVIOUS_MODULE"]).read_bytes()
        assert sha256(old).hexdigest() == OLD
        cfg = Path(os.environ["HYBRID_TEST_OUTPUT"], "first-install.cfg").read_bytes()
        assert sha256(cfg).hexdigest() == SETTINGS
        (prefix/"HACK.BIN").write_bytes(old)
        (prefix/"HACKMERA.DAT").write_bytes(cfg)
        files = {"HACK.BIN": old, "HACKMERA.DAT": cfg}
        out = prefix
    else:
        folder = root/"staged"
        saved, = folder.glob("HMP?????.MOD")
        assert re.fullmatch(r"HMP[0-9A-F]{5}\.MOD", saved.name)
        assert {f.name for f in folder.iterdir()} == {
            "DCIM", "SPIDCIM", "HACK.BIN", "HACKMERA.DAT", "HACKLOG.TXT", saved.name}
        assert (folder/"DCIM/PICT0001.JPG").read_bytes() == MEDIA
        assert list((folder/"SPIDCIM").iterdir()) == []
        files = {f.name: f.read_bytes() for f in folder.iterdir() if f.is_file()}
        assert sha256(files[saved.name]).hexdigest() == OLD
        assert sha256(files["HACK.BIN"]).hexdigest() == NEW
        assert sha256(files["HACKMERA.DAT"]).hexdigest() == SETTINGS
        assert files["HACKLOG.TXT"] == (prefix/"HACKLOG.TXT").read_bytes()
        out = root/"after"
        out.mkdir()
    guest = start(chip, card_image(files), files["HACK.BIN"])
    guest.advance(780)
    assert guest.states == [START, MENU] and not guest.stopped
    data, log = handoff(guest)
    assert UPGRADE not in guest.calls and not guest.storage.erases and not guest.storage.pages
    assert guest.storage.data[:0x170000] == chip[:0x170000]
    assert struct.unpack_from("<I", data, 8)[0] == (0x30f if after else 0x30e)
    (out/"status.bin").write_bytes(data)
    (out/"HACKLOG.TXT").write_bytes(log)
    print("PASS  verified virtual card startup without program writes", out.name)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    mode = os.environ["INSTALL_UPDATE_STAGE"]
    assert mode in ("before", "after")
    run(Path(os.environ["INSTALL_UPDATE_ROOT"]), mode == "after")
