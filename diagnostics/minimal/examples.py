"""Sign two fixed test bodies for one in-memory lab session. No key file."""
from hashlib import sha512
import struct
import sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def issue(a, b):
    if (len(a), len(b)) != (24, 32):
        raise ValueError("Unexpected diagnostic program length")
    k = Ed25519PrivateKey.generate()
    out = bytearray(k.public_key().public_bytes(serialization.Encoding.Raw,
                                               serialization.PublicFormat.Raw))
    for build, program in enumerate((a, b), 1):
        header = bytearray(192)
        struct.pack_into("<4sIII4BH", header, 0, b"HMX1", 1, build, 4096, 1, 0, build, 1, 1)
        struct.pack_into("<4H", header, 32, 0xface, 0x140a, 0x9109, 2048)
        header[128:192] = sha512(program.ljust(4096, b"\0")).digest()
        out.extend(header)
        out.extend(k.sign(bytes(header)))
    return bytes(out)


if __name__ == "__main__":
    bodies = sys.stdin.buffer.read(57)
    sys.stdout.buffer.write(issue(bodies[:24], bodies[24:]))
