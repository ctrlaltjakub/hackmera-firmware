"""Read two local copies only. The original must come from the trusted lab.

The signed program binds a result to an experiment. The card report itself
is a consistency check, not an authenticated measurement of a remote device.
"""
import argparse
from hashlib import sha512
from pathlib import Path
import struct
from report import fingerprint, records

SIZE = 64 * 512
START = 62 * 512
ROOT = 8192 + 1478 + 2 * 7453
pack = struct.Struct("<I").pack


def sealed(data):
    block = data.ljust(508, b"\0")
    return block + pack(fingerprint(block))


def checkpoints():
    """Expected record bytes built independently from the test contract."""
    data = b""
    for cycle, build in enumerate((1, 2, 1)):
        for step in range(1, 7 if not cycle else 5):
            n = build if step >= 3 else 0
            status = 255 if step in (2, 5) else 0
            record = struct.pack("<4s4B5I", b"HMB1", step, status, n-1 if n else 255,
                                 2 if n == 2 else 0, 0x8c1d, 0x8005, n,
                                 n if step == 4 else 0, len(data)//32+1)
            data += record + pack(fingerprint(record))
    return data


class Reference:
    """One trusted, unused file from the host, kept separately from the card."""
    def __init__(self, original):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        if len(original) != SIZE or any(original[:256]):
            raise ValueError("Expected the original unused 32 KiB startup test")
        header = original[256:512]
        key = original[START+264:START+296]
        self.build, size = struct.unpack_from("<II", header, 8)
        if (header[:8] != b"HMX1"+pack(1) or not self.build or size % 512 or
                not 4096 <= size <= 28672 or header[16] == 0 or header[19:22] != b"\1\1\0"
                or any(header[22:32]) or header[32:40] != struct.pack("<4H", 0xface, 0x140a, 0x9109, 2048)
                or any(header[40:128]) or len(set(key)) == 1 or key == b"\xff"+bytes(31)
                or header[128:192] != sha512(original[512:512+size]).digest()
                or any(original[512+size:START])):
            raise ValueError("Wrong test profile or changed program")
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(header[192:], header[:192])
        except InvalidSignature as exc:
            raise ValueError("Invalid reference signature") from exc
        expected = b"".join(sealed(b"HMT0"+pack(n)+header+key) for n in (62, 63))
        if original[START:] != expected:
            raise ValueError("The reference must contain two unused report sectors")
        self.original = bytes(original)
        self.header = header
        self.key = key

    def inspect(self, data):
        if len(data) != SIZE or data[:START] != self.original[:START]:
            raise ValueError("Incomplete file or different test program")
        if data == self.original:
            return "unused", []
        sector = struct.unpack_from("<I", data, START+296)[0]
        if not ROOT < sector <= 61071360-64 or (sector-ROOT) % 64:
            raise ValueError("Invalid card location or partial claim")
        claim = sealed(b"HMT1"+pack(62)+self.header+self.key+pack(sector))
        if data[START:-512] != claim:
            raise ValueError("Incomplete or unrelated claim")
        if data[-512:] == self.original[-512:]:
            return "claimed", []
        log = checkpoints()
        summary = b"H\3\16\0"+pack(fingerprint(log))
        summary += pack(fingerprint(summary))
        expected = sealed(b"HMT2"+pack(self.build)+self.header[128:160]+summary+
                          pack(sector)+pack(14)+log)
        if data[-512:] != expected:
            raise ValueError("Incomplete or inconsistent result")
        return "returned", records(log)


def copy(path):
    if not path.is_file() or path.stat().st_size != SIZE:
        raise ValueError("Expected a saved 32 KiB file")
    with path.open("rb") as f:
        return f.read(SIZE+1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="Trusted, unused lab copy")
    parser.add_argument("result", type=Path, help="Copy recovered from the card")
    args = parser.parse_args()
    try:
        if args.original.samefile(args.result):
            raise ValueError("Use the original and a separate copy of the result")
        ref = Reference(copy(args.original))
        status, _ = ref.inspect(copy(args.result))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Test", ref.build)
    print({"unused": "No claim recorded. No evidence that this program ran.",
           "claimed": "Reserved before launch. No confirmed return. Do not retry automatically.",
           "returned": "All 14 checkpoints match. Build 1, trial 2 and fallback 1 returned."}[status])
    return 0 if status == "returned" else 1


if __name__ == "__main__":
    raise SystemExit(main())
