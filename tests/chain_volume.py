"""Disposable signed startup, two test applications and a real FAT32 layout."""
from pathlib import Path
import os
import struct
import subprocess
from types import SimpleNamespace
from virtual_mini import HERE, word
from virtual_attach import EXAMPLE
from report import fingerprint
from chain_report import reference

BASE=0x130000
LIMIT=64000
BLOCK=512
OFFSET=8192
SECTORS=61071360
TABLE=OFFSET+1478
SPAN=7453
ROOT=TABLE+2*SPAN
pack=word.pack


def sealed(data):
    data=data.ljust(508,b"\0")
    assert len(data)==508
    return data+pack(fingerprint(data))


def fixtures(*,battery=False,measured=False,survey=False):
    if (measured or survey) and (not battery or measured and survey):
        raise ValueError("Choose exactly one battery diagnostic")
    program="survey" if survey else "measured" if measured else "battery" if battery else "chain"
    bridge=(HERE/"bridge.code").read_bytes()
    first=(HERE/"bridge-first.code").read_bytes()
    guard=(HERE/"bridge-qualify.code").read_bytes()
    assert first==(HERE/"rescue-first.code").read_bytes() and len(first)==132
    assert len(bridge)<=32256 and bridge[-32:]==b"\xff"+bytes(31)
    assert guard[-4:]==bytes(4) and len(guard)<=512
    listing=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm",
                                     HERE/(program+".elf")],text=True)
    symbols={s[2]:int(s[0],16) for line in listing.splitlines() if len(s:=line.split())==3}
    assert symbols["reset"]==BASE and symbols["init"]==BASE+60
    assert symbols["__app_start"]==BASE+0x40000
    code=bytearray((HERE/(program+".code")).read_bytes())
    # The first zero-initialized variable can require 8-byte alignment.
    assert 0<=symbols["__bss_start"]-BASE-len(code)<8 and len(code)<=LIMIT
    def at(name): return symbols[name]-BASE
    def provision(name,data):
        n=at(name)
        assert 0<=n<=len(code)-len(data) and code[n:n+len(data)]==b"\xff"*4+bytes(len(data)-4)
        code[n:n+len(data)]=data
    a,b=[bytes(code[at(k):at(k)+n]) for k,n in (("hma",24),("hmb",32))]
    versions=subprocess.check_output(["python3","diagnostics/minimal/examples.py"],input=a+b)
    journal=sealed(b"HMD1"+versions[:32])+b"\xff"*5120+bytes(53*BLOCK)
    update=versions[288:]+b.ljust(4096,b"\0")
    record=reference(journal,update,battery)
    session,ticket=os.urandom(8),os.urandom(16)
    provision("assignment",b"THM1"+pack(1)+(versions if survey else versions[:288]))
    if battery:
        assert not {"mini_link","lab_link","attach_fixture","test_attach","gp_ep0_step"} & symbols.keys()
        assert word.unpack_from(code,at("saved"))[0]==1
        assert symbols["chain_restore"]==0x111004
    else:
        provision("lab_link",struct.pack("<4sHH8s16s",b"HSU2",0xfefe,0xfdfd,session,ticket))
        provision("attach_fixture",b"HMV2"+EXAMPLE)
    body=bytes(code).ljust(LIMIT,b"\0")
    # Use the same external signing library as the smaller returning tests.
    # This profile is test-only and distinct from both inner applications.
    signing="""
import sys,struct,hashlib
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
body=sys.stdin.buffer.read()
assert len(body)==64000
key=Ed25519PrivateKey.generate()
h=bytearray(192)
struct.pack_into('<4sIII4BH',h,0,b'HMX1',1,3,len(body),1,0,3,1,1)
struct.pack_into('<4H',h,32,0xfac1,0x140a,0x9109,2048)
h[128:192]=hashlib.sha512(body).digest()
sys.stdout.buffer.write(key.public_key().public_bytes(serialization.Encoding.Raw,
    serialization.PublicFormat.Raw)+h+key.sign(bytes(h)))
"""
    signed=subprocess.check_output(["python3","-c",signing],input=body)
    key,header=signed[:32],signed[32:]
    assert len(header)==256 and key!=versions[:32]
    image=bridge[:-32]+key
    gate=guard[:-4]+pack(fingerprint(image))
    package=bytes(256)+header+body+b"".join(sealed(b"HMT0"+pack(n)+header+key) for n in (126,127))
    assert len(package)==65536
    return SimpleNamespace(battery=battery,survey=survey,reference=record,image=image,gate=gate,first=first,stage=package,journal=journal,
                           update=update,key=key,session=session,ticket=ticket,sym=symbols,
                           builds=(a.ljust(4096,b"\0"),b.ljust(4096,b"\0")))


def run(*args):
    return subprocess.run(args,capture_output=True,check=True,timeout=30).stdout


def address(cluster):
    assert 2<=cluster<953858
    return ROOT+(cluster-2)*64


class Volume:
    """One sparse synthetic volume. Only changes in memory until a host audit."""
    sectors=SECTORS
    def __init__(self,tmp,f):
        self.f=f
        self.path=path=Path(tmp)/"volume.img"
        with path.open("xb") as file:
            file.truncate((SECTORS-OFFSET)*BLOCK)
        run("mkfs.fat","-a","-R","1478","-F","32","-s","64","-h",str(OFFSET),
            "-i","12340001",path)
        self.keep=bytes(range(256))*257
        for name,content in [("Existing file.bin",self.keep),("HTSTAGE.ID",f.stage),
                             ("HMBOOT.ID",f.journal),("HMTEST.HMX",f.update)]:
            p=Path(tmp)/name
            p.write_bytes(content)
            run("mcopy","-i",path,p,"::")
        with path.open("rb") as file:
            data=bytearray(file.read(18<<20))
        def location(text):
            return data.index(text)//BLOCK+OFFSET
        self.folder=location(b"HMBOOT  ID ")
        self.directory=location(b"HTSTAGE ID ")
        self.log=location(f.journal)
        self.start=location(f.stage)
        self.first=2+(self.start-ROOT)//64
        assert address(self.first)==self.start
        # Deliberately separate the two clusters, including their map pages.
        # Move the second cluster to free space on the synthetic volume.
        self.last=261
        self.second=address(self.last)
        assert self.second>self.start+128
        self.claim=self.second+62
        self.page=TABLE+self.first//128
        self.tail=TABLE+self.last//128
        for table in (TABLE,TABLE+SPAN):
            pos=(table-OFFSET)*BLOCK
            off=pos+self.first*4
            assert word.unpack_from(data,off)[0]==self.first+1
            assert not word.unpack_from(data,pos+self.last*4)[0]
            struct.pack_into("<II",data,off,self.last,0)
            word.pack_into(data,pos+self.last*4,0xfffffff)
        src=(self.start+64-OFFSET)*BLOCK
        dst=(self.second-OFFSET)*BLOCK
        assert dst+32768<=len(data)
        data[dst:dst+32768]=data[src:src+32768]
        data[src:src+32768]=bytes(32768)
        self.raw=bytes(data)
        self.mbr=bytearray(512)
        struct.pack_into("<B3xII",self.mbr,450,12,OFFSET,SECTORS-OFFSET)
        self.mbr[510:]=bytes.fromhex("55aa")
        self.clean()

    def clean(self, fault=""):
        self.changes={}
        self.reboot(fault)

    def reboot(self,fault=""):
        self.stage=False
        self.fault=fault
        self.reads=self.pass_id=0
        self.writes=[]
        self.transfers=[]

    def data(self,s):
        if not s: return bytes(self.mbr)
        if s in self.changes: return self.changes[s]
        p=(s-OFFSET)*BLOCK
        assert 0<=p<=len(self.raw)-BLOCK,s
        return self.raw[p:p+BLOCK]

    def read(self,s):
        if s==0: self.pass_id+=1
        self.reads+=1
        raw=self.data(s)
        fault=self.fault
        if self.stage:
            if s==OFFSET and fault=="new serial": return raw[:67]+pack(99)+raw[71:]
            return raw
        if s==self.folder and fault in ("no journal","moved journal","duplicate log",
                                          "shared log","log in stage","short log"):
            p=raw.index(b"HMBOOT  ID ")
            if fault=="no journal": return raw[:p]+b"\xe5"+raw[p+1:]
            if fault=="duplicate log": return raw[:p+32]+raw[p:p+32]+raw[p+64:]
            if fault=="short log": return raw[:p+28]+pack(512)+raw[p+32:]
            if fault=="moved journal" and self.pass_id!=2: return raw
            cl={"shared log":self.first,"log in stage":self.last,"moved journal":self.first+1}[fault]
            return raw[:p+26]+struct.pack("<H",cl)+raw[p+28:]
        if fault in ("long root","late root") and ROOT<=s<ROOT+64:
            # One full root cluster, deleted entries up to the final
            # sector, then the ordinary short-name record and end marker.
            if s!=ROOT+63: return (b"\xe5"+bytes(31))*16
            p=self.raw.index(b"HTSTAGE ID ",8<<20)
            j=self.raw.index(b"HMBOOT  ID ",8<<20)
            return self.raw[p:p+32]+self.raw[j:j+32]+bytes(448)
        if s==self.page+SPAN and fault=="split":
            p=4*(self.first%128)
            return raw[:p]+pack(self.last+1)+raw[p+4:]
        if s in (self.page,self.page+SPAN) and fault in ("root","loop","overflow","remap"):
            p=4*(self.first%128)
            new={"root":2,"loop":self.first,"overflow":0xff00000,
                 "remap":self.last+int(self.pass_id==2)}[fault]
            return raw[:p]+pack(new)+raw[p+4:]
        if s in (self.tail,self.tail+SPAN) and fault in ("tail","remap"):
            p=4*(self.last%128)+4*(fault=="remap")
            return raw[:p]+pack(0xfffffff if fault=="remap" else self.first)+raw[p+4:]
        if ((s==self.second+50 and fault=="body") or
                (s==self.claim+1 and fault=="reserved")):
            return bytes([raw[0]^4])+raw[1:]
        return raw

    def write(self,s,raw):
        assert len(raw)==BLOCK
        if not self.stage:
            assert self.pass_id==2 and not self.writes and s==self.claim
            assert raw==sealed(b"HMT1"+pack(126)+self.f.stage[256:512]+self.f.key+
                               pack(self.start)+pack(self.second))
            if self.fault=="torn": raw=raw[:17]+self.data(s)[17:]
        else:
            # The only eligible sectors, in the order expected for a
            # complete run. Directory and free-space hints are excluded.
            order=(*range(12,17),*range(1,11),1,17,18,19,2,*range(20,26))
            if self.f.survey:
                order=range(12,26)
            assert self.writes and self.writes[0]==self.claim
            assert s==self.log+order[len(self.writes)-1]
        self.transfers.append((s,bytes(raw)))
        self.changes[s]=raw
        self.writes.append(s)

    def journal(self):
        return b"".join(self.data(self.log+i) for i in range(64))

    def check_host(self):
        with self.path.open("r+b") as f:
            f.write(self.raw)
            for s,block in self.changes.items():
                f.seek((s-OFFSET)*BLOCK)
                f.write(block)
        run("fsck.fat","-n",self.path)
        def get(name):return run("mtype","-i",self.path,"::"+name)
        assert get("Existing file.bin")==self.keep
        assert get("HMTEST.HMX")==self.f.update
        assert get("HTSTAGE.ID")==self.f.stage[:-1024]+self.data(self.claim)+self.f.stage[-512:]
        journal=get("HMBOOT.ID")
        assert journal==self.journal()
        return journal
