"""Two real ARM still workflows on a disposable disk, using an emulated
JPEG peripheral. Verify FAT via mtools and all RAW samples independently."""
from pathlib import Path
import tempfile
import struct
import subprocess
from sparse import partition
from virtual_jpeg import Encoder
from virtual_remote import begin,info,key,commit,SHUTTER


def volume(changes,dest):
    image=Path("build/system.img")
    with image.open("rb") as f: start,n=struct.unpack_from("<II",f.read(512),454)
    partition(image,dest,start,n)
    with dest.open("r+b") as f:
        for i,b in changes.items():
            assert start<=i<start+n and len(b)==512
            f.seek((i-start)*512)
            f.write(b)
    subprocess.run(["fsck.fat","-n",str(dest)],check=True,stdout=subprocess.DEVNULL)


def read_card(disk,path):
    return subprocess.check_output(["mtype","-i",str(disk),"::/"+path])


def verify(changes,codec,ident,detail,paired,packed):
    with tempfile.TemporaryDirectory() as tmp:
        disk=Path(tmp)/"media.img"
        volume(changes,disk)
        name=f"PICT{ident:04d}."
        jp=read_card(disk,"DCIM/"+name+"JPG")
        assert jp[:4]==b"\xff\xd8\xff\xe1" and jp[6:12]==b"Exif\0\0"
        assert jp[436:438]==b"\xff\xdb" and jp[187:195]==b"Hackmera"
        timestamp=jp[204:223]
        assert timestamp[:5]==b"2026:" and timestamp[10:11]==b" "
        tag=jp[396:428]
        assert len(tag)==32 and int(tag,16)>0
        codec.validate(jp)
        meta=read_card(disk,"HMETA/"+name+"HMR")
        assert len(meta)==100 and meta[:4]==b"HMR1"
        assert int.from_bytes(meta[8:12],"little")==len(jp)
        assert meta[18]==paired and meta[19]==detail
        raw="RAW/"+name+"DNG"
        if not paired:
            assert subprocess.run(["mdir","-i",str(disk),"::/"+raw],stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode
            return
        dng=read_card(disk,raw)
        assert len(dng)==1024+1280*720*2
        assert dng[832:864]==tag and dng[432:451]==timestamp
        assert dng[512:662]==jp[236:386]
        samples=struct.iter_unpack("<H",dng[1024:])
        for i in range(0,len(packed),5):
            n=int.from_bytes(packed[i:i+5],"little")
            for shift in range(0,40,10):assert next(samples)[0]==(n>>shift)&1023
        assert next(samples,None) is None
        print("PASS  Single exposure, matching ID, timestamp and recipe, all 921600 DNG samples")


def check(cpu,run,ep,changes):
    def event(k,arg=0):return run(ord(k),arg)
    def press():
        assert commit(ep,key(info(ep),SHUTTER))
        assert event("J")==3
    begin(run,ep)
    codec=Encoder(cpu,event("s",3),photo=True)
    press()
    assert event("q")==0 and event("N")==1
    for i,options in enumerate((3,4),1):
        assert event("s",options)==codec.base
        codec.configure(0)
        press()
        assert event("q")==i and event("N")==1+i and codec.started
        verify(changes,codec,event("u"),bool(options&1),bool(options&2),bytes(cpu.mem_read(0x600000,1152000)))
    codec.configure(0,"overrun")
    prior=changes.copy()
    press()
    assert event("q")==3 and event("N")==3 and event("x")==1
    assert prior==changes and codec.started
    print("PASS  No double exposure and no card writes after encoder guard damage")
