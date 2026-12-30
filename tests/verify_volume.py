"""Read the sparse camera card using independent desktop tools, offline."""
from pathlib import Path
import struct
import subprocess
from PIL import Image

def run(*cmd):
    subprocess.run(cmd,check=True)

from sparse import partition

image=Path("build/library.img")
root=Path("build/remount")
root.mkdir(exist_ok=True)
copy=root/"volume.img"
with image.open("rb") as src:
    header=src.read(512)
    assert header[510:]==b"\x55\xaa" and header[450] in [11,12]
    start,count=struct.unpack_from("<II",header,454)
    assert start>=1 and (start+count)*512==image.stat().st_size
    partition(image,copy,start,count)
    run("fsck.fat","-n",str(copy))
    for folder in ("DCIM","RAW","HMETA"):
        (root/folder).mkdir(exist_ok=True)
        run("mcopy","-o","-i",str(copy),"::/"+folder+"/*",str(root/folder))
    for name in ("HACKMERA.DAT","HMST0.DAT","HMST1.DAT"):
        run("mcopy","-o","-i",str(copy),"::/"+name,str(root/name))
jpg,=list((root/"DCIM").glob("*.[Jj][Pp][Gg]"))
video,=list((root/"DCIM").glob("*.[Aa][Vv][Ii]"))
with Image.open(jpg) as im:
    im.load()
    assert im.size==(1440,1080)
run("ffmpeg","-v","error","-xerror","-i",str(video),"-f","null","-")
print("PASS  Read-only FAT32 consistency check and external media playback")
