"""Sign the executable in memory for the virtual board for this run only."""
import struct
import sys
import hashlib
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

code=Path("build/system.code").read_bytes()
assert 4096<=len(code)<=0x7f000 and len(code)%4==0
key=Ed25519PrivateKey.generate()
out=sys.stdout.buffer
out.write(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))
for build in (1,2):
    header=bytearray(192)
    struct.pack_into("<4sIII4BH",header,0,b"HMX1",1,build,len(code),1,0,build,1,1)
    struct.pack_into("<4H",header,32,0xface,0x140a,0x9109,2048)
    header[128:192]=hashlib.sha512(code).digest()
    out.write(header)
    out.write(key.sign(bytes(header)))
