"""Generate the Annex K baseline DHT segments from our own tiny blank JPEG.

No firmware file or recorded photograph is used to build the camera.
Regenerate with python3 tools/huffman.py > port/gp/huffman.inc.
"""
import io
import hashlib
from PIL import Image

def segments():
    out=io.BytesIO()
    Image.new("RGB",(16,16)).save(out,"JPEG",optimize=False,progressive=False)
    data=out.getvalue()
    offset=2
    table={}
    while data[offset:offset+2]!=b'\xff\xda':
        assert data[offset]==255
        size=2+int.from_bytes(data[offset+2:offset+4],"big")
        assert size>3 and offset+size<=len(data)
        if data[offset+1]==196:
            packet=data[offset:offset+size]
            assert len(packet)==21+sum(packet[5:21])
            table[packet[4]]=packet
        offset+=size
    encoded=b"".join(table[i] for i in [0,16,1,17])
    assert len(encoded)==432
    return encoded

if __name__=="__main__":
    data=segments()
    print("/* ITU T.81, Annex K, generated with tools/huffman.py */")
    print("/* SHA256", hashlib.sha256(data).hexdigest(),"*/")
    for start in range(0,len(data),16):
        print("    "+",".join(str(x) for x in data[start:start+16])+",")
