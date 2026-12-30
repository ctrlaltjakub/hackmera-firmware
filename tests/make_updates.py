"""Generate ephemeral signed test vectors. No production key or bootable image."""
from hashlib import sha512
from pathlib import Path
from struct import pack_into
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

out = Path("build/updates")
out.mkdir(parents=True,exist_ok=True)
keys = Ed25519PrivateKey.generate()
pub = keys.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
(out/"test.pub").write_bytes(pub)

def make(name,build,profiles,length=4100,sign=keys):
    label = b"SIMULATION ONLY. This is not a camera program. "
    data = ((label+bytes([build]))*(length//(len(label)+1)+1))[:length]
    h = bytearray(192)
    pack_into("<4sIII4BH",h,0,b"HMX1",len(profiles),build,len(data),1,0,build,1,1)
    for i,parts in enumerate(profiles):
        pack_into("<4H",h,32+i*8,*parts)
    h[128:192] = sha512(data).digest()
    (out/(name+".hmx")).write_bytes(h+sign.sign(bytes(h))+data)

a = (0xface,0x140a,0x9109,2048)
b = (0xf00d,0x9732,0x9107,2048)
make("old",1,[a])
make("new",2,[a,b])
make("next",3,[a,b])
make("other",4,[b])
make("duplicate",5,[a,a])
make("untrusted",6,[a],sign=Ed25519PrivateKey.generate())
make("maximum",7,[a],512*1024-4096)
