"""Independent decode and visual record of a synthetic end-to-end shot."""
from io import BytesIO
from pathlib import Path
import struct
import sys
from PIL import Image

def screen(raw):
    rgb=[((p>>11)*255//31,((p>>5)&63)*255//63,(p&31)*255//31)
         for p in struct.unpack("<12800H",raw)]
    picture=Image.new("RGB",(160,80))
    picture.putdata(rgb)
    assert len(set(rgb))>2
    return picture

frames=[screen(sys.stdin.buffer.read(25600)) for i in range(5)]
assert len({im.tobytes() for im in frames})==5
encoded=sys.stdin.buffer.read()
picture=Image.open(BytesIO(encoded))
picture.load()
# No card in this profile. Internal photos use the native 4:3 crop.
assert picture.format=="JPEG" and picture.size==(960,720),picture.size
# The scene increases in blue to the right, red fades to the right and
# green increases downwards. Check the rendered previews independently.
def check_gradient(image):
    w,h=image.size
    lt,rt,lb,rb=[image.getpixel((x*w//10,y*h//10))
                 for x,y in ((1,2),(9,2),(1,7),(9,7))]
    for a,b in ((lt,rt),(lb,rb)):
        assert a[0]>b[0]+12 and b[2]>a[2]+46 and abs(a[1]-b[1])<12,(a,b)
    for a,b in ((lt,lb),(rt,rb)):
        assert b[1]>a[1]+50 and abs(a[0]-b[0])<14 and abs(a[2]-b[2])<14,(a,b)
check_gradient(picture)
for frame in frames[3:]:
    preview=frame.crop((27,0,133,80))
    check_gradient(preview)
    reference=picture.resize(preview.size,Image.Resampling.BOX)
    diff=[abs(a-b) for y in range(12,62) for x in range(6,100)
          for a,b in zip(reference.getpixel((x,y)),preview.getpixel((x,y)))]
    print("Mean display channel error vs JPEG",round(sum(diff)/len(diff),2))
    assert sum(diff)<7*len(diff)
board=Image.new('RGB',(496,176),(41,30,51))
for i,im in enumerate(frames):
    board.paste(im,(4+(i%3)*164,4+(i//3)*88))
picture.thumbnail((160,80))
board.paste(picture,(332+(160-picture.width)//2,92))
board.resize((board.width*2,board.height*2),Image.Resampling.NEAREST).save('build/reset.png')
Path('build/reset.jpg').write_bytes(encoded)
