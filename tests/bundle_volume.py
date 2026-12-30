"""Advance the signed startup by replacing a file on a real FAT32 format.

The partition is always a new sparse file in a temporary directory.
No device path, installed firmware or input files are accepted.
"""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from bundle_arm import Card, SECTOR, examples, check_receipt, prepare, early


def run(*command):
    return subprocess.run(command, capture_output=True, check=True, timeout=30).stdout


class Volume:
    sectors,offset=Card.sectors,Card.offset

    def __init__(self,fd,package):
        self.fd=fd
        self.launches=self.pass_id=self.reads=0
        self.writes=[]
        self.mbr=bytearray(512)
        struct.pack_into("<B3xII",self.mbr,450,12,self.offset,self.sectors-self.offset)
        self.mbr[510:]=bytes.fromhex("55aa")
        area=os.pread(fd,12<<20,0)
        assert struct.unpack_from("<HBHB",area,11)==(512,64,1478,2)
        assert struct.unpack_from("<IIHHI",area,32)==(self.sectors-self.offset,7453,0,0,2)
        assert area.count(package)==1 and area.count(b"HTSTART ID ")==1
        self.index=area.index(package)
        assert self.index%32768==0 and self.index>=(16384+64)*SECTOR
        self.data=self.index//SECTOR+self.offset
        self.prior=area

    def read(self,s):
        self.reads+=1
        if s==0:
            self.pass_id+=1
            return bytes(self.mbr)
        assert self.offset<=s<self.sectors
        return os.pread(self.fd,SECTOR,(s-self.offset)*SECTOR)

    def write(self,s,raw):
        n=s-self.data
        assert n in (62,63) and self.pass_id==n-60 and self.launches==n-62
        assert self.writes==([] if n==62 else [62])
        assert len(raw)==SECTOR and self.read(s)[:4]==b"HMT0"
        assert os.pwrite(self.fd,raw,(s-self.offset)*SECTOR)==SECTOR
        self.writes.append(n)

    def file(self):
        return os.pread(self.fd,32768,self.index)

    def verify(self):
        after=os.pread(self.fd,len(self.prior),0)
        start=self.index+62*SECTOR
        assert after[:start]==self.prior[:start] and after[start+1024:]==self.prior[start+1024:]


def main():
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    image,guard,files=examples()
    with tempfile.TemporaryDirectory() as work:
        path=Path(work)/"volume.img"
        with path.open("xb") as f:
            f.truncate((Card.sectors-Card.offset)*SECTOR)
        run("mkfs.fat","-a","-R","1478","-F","32","-s","64","-h",str(Card.offset),
            "-i","12340001",path)
        # Exercise the actual short-name record after a long name and a directory.
        keep=Path(work)/"Existing file.bin"
        keep.write_bytes(bytes(range(256))*257)
        run("mmd","-i",path,"::DCIM")
        run("mcopy","-i",path,keep,"::")
        test=Path(work)/"HTSTART.ID"
        for number,package in enumerate(files,1):
            test.write_bytes(package)
            run("mcopy","-o","-i",path,test,"::")
            with path.open("r+b",buffering=0) as f:
                vol=Volume(f.fileno(),package)
                _,reply,runs,history=early.execute(image,guard,vol,"",bundle=prepare)
                assert reply==check_receipt(vol.file(),vol.data)
                assert runs==[1,2,1] and vol.writes==[62,63] and history.count("off")==3
                vol.verify()
                os.fsync(f.fileno())
                saved=vol.file()
            assert run("mtype","-i",path,"::HTSTART.ID")==saved
            assert run("mtype","-i",path,"::Existing file.bin")==keep.read_bytes()
            run("fsck.fat","-n",path)
            with path.open("rb") as f:
                done=Volume(f.fileno(),saved)
                _,reply,runs,history=early.execute(image,guard,done,"",bundle=prepare)
                assert not runs and not done.launches and not done.writes
                assert reply[0]==ord("C") and history[-1]=="off"
                done.verify()
            print(f"PASS  Signed test {number} on formatted FAT32, only two report sectors changed, "
                  "host file check, clean filesystem, no repeat launch")


if __name__=="__main__":
    main()
