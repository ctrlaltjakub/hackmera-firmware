"""Check a saved journal against the host's reference for exactly one run.

The card contains cumulative snapshots. A readable history alone cannot
prove that all the writes survived, or that it was the intended update.
The records are diagnostic evidence, not a signature by the device.
"""
from hashlib import sha256, sha512
from pathlib import Path
import struct
from report import fingerprint

SIZE = 64 * 512
REF = struct.Struct("<4sB32s32s")
pack = struct.Struct("<I").pack


def sector(data):
    block = data.ljust(508, b"\0")
    return block + pack(fingerprint(block))


def reference(initial, update, battery):
    """Use only the original lab inputs kept on the host before startup."""
    key = initial[4:36]
    if (len(update) != 4352 or len(key) != 32 or len(set(key)) == 1 or
            initial != sector(b"HMD1"+key) + b"\xff"*5120 + bytes(53*512)):
        raise ValueError("Expected the unused lab journal and original test update")
    return REF.pack(b"HMC1", 1 if battery else 2, key, sha256(update).digest())


def snapshots(key, battery):
    """Derive every committed prefix from the prescribed three starts."""
    index = 12
    for turn, build in enumerate((1, 2, 1)):
        clock = 0x8c1d if battery or turn == 0 else 0x8d1d
        prefix = b""
        for step in range(1, 7 if not turn else 5):
            n = 0 if step < 3 else build
            record = struct.pack("<4s4B5I", b"HMB1", step, 255 if step in (2, 5) else 0,
                                 n-1 if n else 255, 2 if n == 2 else 0, clock, 0x8005,
                                 n, n if step == 4 else 0, step)
            prefix += record + pack(fingerprint(record))
            yield sector(b"HMR1"+pack(index)+key+pack(step)+prefix)
            index += 1


def verify(ref, journal):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if len(ref) != REF.size or len(journal) != SIZE:
        raise ValueError("Wrong length for the session reference or journal")
    tag, mode, key, digest = REF.unpack(ref)
    if tag != b"HMC1" or mode not in (1, 2) or len(set(key)) == 1:
        raise ValueError("Invalid host reference")
    if journal[:512] != sector(b"HMD1"+key):
        raise ValueError("Journal belongs to another test or has a damaged first sector")
    header, body = journal[512:768], journal[1536:5632]
    if sha256(header+body).digest() != digest:
        raise ValueError("The complete signed update from this test is missing or changed")
    fields = struct.pack("<4sIII4BH", b"HMX1", 1, 2, 4096, 1, 0, 2, 1, 1)
    target = struct.pack("<4H", 0xface, 0x140a, 0x9109, 2048)
    if header[:192] != fields.ljust(32, b"\0") + target.ljust(96, b"\0") + sha512(body).digest():
        raise ValueError("Unexpected update profile or payload")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(header[192:], header[:192])
    except InvalidSignature as exc:
        raise ValueError("Invalid update signature") from exc
    marks = b"".join((label+pack(2)+header[128:192]).ljust(256, b"\xff")
                     for label in (b"HMPR", b"HMTR"))
    if journal[768:1536] != marks + b"\xff"*256:
        raise ValueError("Expected a prepared, tried and unconfirmed build 2")
    if any(journal[5632:6144]) or any(journal[26*512:]):
        raise ValueError("Unexpected data outside the 14 checkpoints")
    for pos, expected in enumerate(snapshots(key, mode == 1), 12):
        if journal[pos*512:(pos+1)*512] != expected:
            raise ValueError(f"Missing or inconsistent checkpoint at sector {pos}")
    return "battery" if mode == 1 else "USB"


def read(path, size):
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"Expected a saved {size}-byte file")
    with path.open("rb") as f:
        return f.read(size+1)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Trusted pre-run .ref from the host")
    parser.add_argument("journal", type=Path, help="Separate saved copy of HMBOOT.ID")
    args = parser.parse_args()
    try:
        mode = verify(read(args.reference, REF.size), read(args.journal, SIZE))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified the {mode} journal. All 14 checkpoints match build 1, trial 2 and fallback 1.")


if __name__ == "__main__":
    main()
