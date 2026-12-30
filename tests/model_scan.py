"""Model just the JPEG silicon, from GP420 planes to an entropy scan.
The ARM code makes the headers. Pillow supplies and decodes the content.
This script runs with the host's Python and never opens camera media.
"""
import io
import sys
import struct
from PIL import Image,ImageChops,ImageStat

def unpack(w,h,data):
    bands=[bytearray() for _ in range(3)]
    for row in range(h//2):
        chunk=data[row*w*3:(row+1)*w*3]
        bands[0]+=chunk[:w]+chunk[w*2:]
        bands[1]+=chunk[w:2*w:2]
        bands[2]+=chunk[w+1:2*w:2]
    lum=Image.frombytes("L",(w,h),bytes(bands[0]))
    def chroma(x):
        return Image.frombytes("L",(w//2,h//2),bytes(x)).resize((w,h),Image.Resampling.NEAREST)
    return Image.merge("YCbCr",(lum,chroma(bands[1]),chroma(bands[2])))

def mean_errors(a,b):
    return ImageStat.Stat(ImageChops.difference(a.convert("RGB"),b.convert("RGB"))).mean

if __name__=="__main__":
    w,h=map(int,sys.argv[1:3])
    source=sys.stdin.buffer
    table=list(source.read(128))
    plane=source.read(w*h*3//2)
    photo=unpack(w,h,plane)
    if len(sys.argv)==3:
        out=io.BytesIO()
        photo.save(out,format="JPEG",subsampling=2,qtables=[table[:64],table[64:]],optimize=False)
        image=out.getvalue()
        start=image.index(b"\xff\xda")
        size=struct.unpack_from(">H",image,start+2)[0]
        sys.stdout.buffer.write(image[start+2+size:])
    else:
        saved=Image.open(io.BytesIO(source.read()))
        saved.load()
        assert saved.size==(w,h) and saved.quantization=={0:table[:64],1:table[64:]}
        error=mean_errors(photo,saved)
        assert max(error)<4,error
        print(f"{w} x {h}, mean RGB error {max(error):.2f} or less")
