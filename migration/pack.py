"""Build the legacy SD backup utility, with a pre-execution integrity check."""
from pathlib import Path
import struct
import sys

def fingerprint(data):
    h = 2166136261
    for b in data:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h

def package(code):
    assert 64 <= len(code) <= 16384 and code[4:12] == bytes(8)
    data = bytearray(code)
    struct.pack_into("<I", data, 4, len(data))
    struct.pack_into("<I", data, 8, fingerprint(data))
    return bytes(data).ljust(65536, b"\0")

if __name__ == "__main__":
    Path(sys.argv[2]).write_bytes(package(Path(sys.argv[1]).read_bytes()))
