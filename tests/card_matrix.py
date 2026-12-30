"""Exercise fresh and previously formatted media. Only disposable regular files."""
from pathlib import Path
import struct
import subprocess
import sys
from sparse import partition

root=Path("build/test-cards")
root.mkdir(exist_ok=True)
assert root.resolve()==Path.cwd()/"build"/"test-cards"
image=root/"media.img"
extract=root/"slice.img"

def run(*cmd):
    p=subprocess.run(cmd,capture_output=True,text=True)
    if p.returncode:
        raise AssertionError((cmd,p.stdout,p.stderr))
    return p.stdout

def test(gb,fs,existing=False,scheme="mbr",cluster=None,binary=False):
    for path in (image,extract):
        assert not path.is_symlink() and (not path.exists() or path.is_file())
        path.unlink(missing_ok=True)
    size=gb*(1024**3 if binary else 10**9)//512
    with image.open("xb") as disk: disk.truncate(size*512)
    name=f"{gb} {'GiB' if binary else 'GB'}  {fs}  {scheme}  " + ("desktop" if existing else "camera")
    if existing:
        if fs=="exfat":
            if scheme in ("none","hybrid"):
                run("mkfs.exfat","-L","KEEPTHIS","-c",cluster or "128K","-P",
                    "mbr" if scheme=="hybrid" else "none",image)
            else:
                start=2048
                count=size-start-2048
                table="gpt" if scheme=="gpt" else "dos"
                part_type="EBD0A0A2-B9E5-4433-87C0-68B6B72699C7" if table=="gpt" else "7"
                subprocess.run(["sfdisk","--no-reread","--no-tell-kernel",image],check=True,
                    input=f"label: {table}\nstart={start},size={count},type={part_type}\n",
                    capture_output=True,text=True)
                with extract.open("xb") as volume: volume.truncate(count*512)
                run("mkfs.exfat","-L","KEEPTHIS","-c",cluster or "128K","-P","none",extract)
                partition(extract,image,0,count,at=start)
        else:
            assert scheme=="none"
            run("mkfs.fat","-F",fs[3:],"-s",cluster or "64","-n","KEEPTHIS",image)
            sentinel=root/"host.txt"
            sentinel.write_bytes(b"already here\n")
            run("mcopy","-i",image,sentinel,"::/Precious data.txt")
    run("build/library","external" if existing else "format",str(size))
    with image.open("rb") as f:
        mbr=f.read(512)
        assert mbr[510:]==b"\x55\xaa"
        if scheme=="none":
            start,count=0,size
        elif scheme=="gpt":
            assert mbr[450]==238
            f.seek(512)
            header=f.read(512)
            assert header[:8]==b"EFI PART"
            f.seek(struct.unpack_from("<Q",header,72)[0]*512)
            start,last=struct.unpack_from("<QQ",f.read(64),32)
            count=last-start+1
        else:
            expected={"fat16":(4,6,14),"fat32":(11,12),"exfat":(7,)}
            assert mbr[450] in expected[fs],(name,hex(mbr[450]))
            start,count=struct.unpack_from("<II",mbr,454)
            assert (start>=1 or scheme=='hybrid') and (start+count)<=size
        f.seek(start*512)
        boot=f.read(512)
        if fs=="exfat":
            assert boot[3:11]==b"EXFAT   " and not boot[106]&6
        else:
            spc,reserved,fats,root_count=struct.unpack_from("<BH BH",boot,13)
            fat_size=struct.unpack_from("<H",boot,22)[0] or struct.unpack_from("<I",boot,36)[0]
            total=struct.unpack_from("<I",boot,32)[0]
            clusters=(total-reserved-fats*fat_size-(root_count+15)//16)//spc
            assert 4085<=clusters and ("fat16" if clusters<65525 else "fat32")==fs
    volume=image
    if start:
        partition(image,extract,start,count)
        volume=extract
    if fs=="exfat":
        run("fsck.exfat","-n",volume)
        if existing: assert "KEEPTHIS" in run("exfatlabel",volume)
    else:
        run("fsck.fat","-n",volume)
        if existing: assert run("mtype","-i",volume,"::/Precious data.txt")=="already here\n"
    if (gb,fs) in [(1,"fat16"),(32,"fat32"),(64,"exfat"),(128,"exfat")]:
        run(sys.executable,"tests/volume_arm.py","--matrix")
        name+=" + ARM"
    print("PASS ",name,flush=True)

for gb in (1,2,4,8,16,32,64,128):
    test(gb,"fat16" if gb<=2 else "fat32" if gb<=32 else "exfat")
for gb in (2,32,128):
    test(gb,"fat16" if gb==2 else "fat32" if gb==32 else "exfat",binary=True)
test(1,"fat16",True,"none","32")
test(8,"fat32",True,"none","8")
test(128,"fat32",True,"none","64")
for gb,layout,csize in [(16,"mbr","32K"),(32,"hybrid","32K"),(32,"none","32K"),(64,"mbr","128K"),(128,"gpt","128K")]:
    test(gb,"exfat",True,layout,csize)
extract.unlink(missing_ok=True)
image.unlink(missing_ok=True)
print("PASS  All 19 disk images, independent desktop checks and ARM replays")
