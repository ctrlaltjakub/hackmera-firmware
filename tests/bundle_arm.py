"""Signed returning build on a single simulated 32 KiB cluster.
Only independent code is mapped. No disk, camera or flash writer."""
from pathlib import Path
import os
import struct
import subprocess
from unicorn import UC_HOOK_CODE, UC_PROT_ALL, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_SP
import rescue_arm as early
from report import fingerprint, records

pack=early.pack
folder=Path("build")
first=(folder/"bundle-first.code").read_bytes()
guard=(folder/"bundle-qualify.code").read_bytes()
built=(folder/"bundle.code").read_bytes()
returning=(folder/"pulsed.code").read_bytes()
rounds=(folder/"rounds.code").read_bytes()
symbols=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm",folder/"rounds.elf"],
                                text=True).splitlines()
sample=int(next(s.split()[0] for s in symbols if s.endswith(" T round_sample")),16)
assert first==early.first and guard[-4:]==bytes(4) and len(guard)<=512
assert len(built)<=32768 and built[-32:]==b"\xff"+bytes(31)
assert rounds[-544:]==returning[-544:]==b"\xff"+bytes(543)
assert rounds[:-544]!=returning[:-544] and max(len(rounds),len(returning))<=28672
BODY=0x130000
SECTOR=512
CARD_BYTES=32768


def examples():
    # A disposable key signs both lab builds. Never serialize the key or
    # read a host program from a user-controlled file.
    sign="""
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from hashlib import sha512
import os
import struct,sys
k=Ed25519PrivateKey.generate()
sys.stdout.buffer.write(k.public_key().public_bytes(serialization.Encoding.Raw,
                                                     serialization.PublicFormat.Raw))
for v in (1,2):
    b=sys.stdin.buffer.read(28672)
    assert len(b)==28672
    h=bytearray(192)
    struct.pack_into('<4sIII4BH',h,0,b'HMX1',1,v,len(b),1,0,v,1,1)
    struct.pack_into('<4H',h,32,0xface,0x140a,0x9109,2048)
    h[128:192]=sha512(b).digest()
    sys.stdout.buffer.write(h+k.sign(bytes(h)))
"""
    bodies=[]
    for program in (returning,rounds):
        test=subprocess.check_output(["python3","diagnostics/minimal/examples.py"],input=early.a+early.b)
        bodies.append((program[:-544]+test).ljust(28672,b"\0"))
    signed=subprocess.check_output(["python3","-c",sign],input=b"".join(bodies))
    assert len(signed)==544 and bodies[0]!=bodies[1]
    key=signed[:32]
    image=built[:-32]+key
    gate=guard[:-4]+pack(fingerprint(image))
    files=[]
    for i,body in enumerate(bodies):
        header=signed[32+i*256:288+i*256]
        raw=(bytes(256)+header+body).ljust(62*512,b"\0")
        for sector in (62,63):
            p=(b"HMT0"+pack(sector)+header+key).ljust(508,b"\0")
            raw+=p+pack(fingerprint(p))
        assert len(raw)==32768
        files.append(raw)
    return image,gate,files


class Card:
    sectors=61071360
    offset=8192
    table=offset+1478
    root=table+2*7453
    data=root+259*64

    def __init__(self, content, fault=""):
        self.fault=fault
        self.reads=self.pass_id=self.launches=0
        self.writes=[]
        self.map={}
        mbr=bytearray(512)
        struct.pack_into("<B3xII",mbr,450,12,self.offset,self.sectors-self.offset)
        mbr[510:]=bytes.fromhex("55aa")
        fat=bytearray(512)
        struct.pack_into("<HBHB",fat,11,512,64,1478,2)
        struct.pack_into("<III",fat,32,self.sectors-self.offset,7453,0)
        fat[44:48]=pack(2)
        fat[67:71]=pack(0x01234567)
        fat[510:]=mbr[510:]
        if fault=="dirty": fat[65]=1
        if fault=="table": fat[40]=0x81
        if fault=="oversized": fat[36:40]=pack(0xfffffffe)
        for copy in (0,7453):
            for cluster in (2,261):
                page=bytearray(512)
                if cluster==2:
                    page[:8]=pack(0x0ffffff8)+pack(0x0fffffff)
                    if fault=="unclean" and not copy: page[7]&=~8
                    if fault=="io_error" and copy: page[7]&=~4
                    if fault=="media" and copy: page[0]=0
                last=0x0fffffff
                if copy and fault==("root" if cluster==2 else "split"): last=5
                struct.pack_into("<I",page,4*(cluster%128),last)
                self.map[self.table+copy+cluster//128]=bytes(page)
        root=bytearray(512)
        root[:11]=b"HTSTART ID "
        root[11]=32
        struct.pack_into("<HI",root,26,261,len(content))
        if fault=="readonly": root[11]|=1
        if fault=="missing": root[0]=0
        if fault=="duplicate": root[32:64]=root[:32]
        if fault=="wrongsize": root[28:32]=pack(32767)
        if fault=="root_alias": root[26:28]=b"\2\0"
        self.map.update({0:bytes(mbr), self.offset:bytes(fat),self.root:(b"\xe5"+bytes(31))*16,
                         self.root+1:bytes(root)})
        for i in range(64):
            self.map[self.data+i]=content[512*i:512*i+512]

    def read(self,s):
        assert s in self.map,(s,self.pass_id)
        self.reads+=1
        if not s: self.pass_id+=1
        raw=self.map[s]
        if s==self.offset and self.fault=="reformat" and self.pass_id==2:
            return raw[:67]+pack(1234)+raw[71:]
        if (s==self.data and self.fault=="changed" and self.pass_id==2 or
            s==self.data+62 and self.fault=="claim_lost" and self.pass_id==3):
            return bytes(512)
        return raw

    def write(self,s,raw):
        n=s-self.data
        assert n in (62,63) and len(raw)==512 and self.map[s][:4]==b"HMT0"
        assert self.pass_id==n-60 and self.launches==n-62
        assert raw[:4]==(b"HMT1" if n==62 else b"HMT2")
        assert raw[508:]==pack(fingerprint(raw[:508]))
        self.writes.append(n)
        if self.fault==("torn_begin" if n==62 else "torn_end"):
            raw=raw[:17]+self.map[s][17:]
        if self.fault==("lost_begin" if n==62 else "lost_end"): return
        self.map[s]=raw

    def file(self):
        return b"".join(self.map[self.data+i] for i in range(64))


class PowerCut(Exception):
    pass


def prepare(cpu,card,fault):
    cpu.mem_map(BODY-4096,65536+4096,UC_PROT_READ|UC_PROT_WRITE)
    cpu.mem_write(BODY-4096,b"\x63"*(65536+4096))
    cpu.mem_protect(BODY,28672,UC_PROT_ALL)
    app=BODY+28672+14592
    cpu.mem_protect(app&~4095,4096,UC_PROT_ALL)
    card.rounds=[]
    card.inner=0
    def inner(uc,pc,length,data):
        card.inner+=1
        if fault==f"cut-{card.inner}": raise PowerCut
    def sample_round(uc,pc,length,data):
        number=uc.reg_read(UC_ARM_REG_R4)
        assert number==len(card.rounds) and number in range(3)
        sp=uc.reg_read(UC_ARM_REG_SP)
        assert sp==BODY+60416-40
        start=BODY+49152
        assert uc.mem_read(start,sp-start)==bytes(sp-start)
        card.rounds.append(number)
    cpu.hook_add(UC_HOOK_CODE,inner,None,app,app)
    def before(uc,pc,length,data):
        assert not card.launches and card.pass_id==2 and card.writes==[62]
        assert card.file()[-1024:-1020]==b"HMT1"
        assert uc.mem_read(BODY,28672)==card.file()[512:512+28672]
        if fault=="cut": raise PowerCut
        if card.file()[264:268]==pack(2):
            cpu.hook_add(UC_HOOK_CODE,sample_round,None,BODY+sample,BODY+sample)
        uc.mem_protect(BODY,28672,UC_PROT_READ|UC_PROT_EXEC)
        card.launches+=1
    cpu.hook_add(UC_HOOK_CODE,before,None,BODY,BODY)
    return app


def check_receipt(raw,sector=Card.data):
    assert len(raw)==32768
    trial,report=raw[-1024:-512],raw[-512:]
    assert trial[:8]==b"HMT1"+pack(62) and trial[8:264]==raw[256:512]
    assert trial[296:300]==pack(sector) and trial[508:]==pack(fingerprint(trial[:508]))
    assert report[:4]==b"HMT2" and report[4:8]==raw[264:268]
    assert report[8:40]==raw[384:416] and report[40:52]==bytes.fromhex("48030e009e5b8dd3f9342036")
    assert report[52:60]==pack(sector)+pack(14) and pack(fingerprint(report[:508]))==report[508:]
    log=records(report[60:508])
    assert len(log)==14 and fingerprint(report[60:508])==int.from_bytes(report[44:48],"little")
    assert [r["returned"] for r in log if r["step"]=="ran"]==[1,2,1]
    assert all(r["clock"]==0x8c1d and r["watchdog"]==0x8005 for r in log)
    expected=b"T"+report[41:48]
    return expected+pack(fingerprint(expected)^fingerprint(raw[256:512]))


def attempt(image,gate,raw,fault=""):
    card=Card(raw,fault)
    prior=card.map.copy()
    try:
        cpu,out,calls,history=early.execute(image,gate,card,fault,bundle=prepare)
    except PowerCut:
        assert card.writes==[62]
        if fault=="cut":
            assert not card.launches
        else:
            assert card.launches==1 and fault==f"cut-{card.inner}"
        return card.file()
    if history:
        assert history[-1]=="off" and history.count(24)==len(card.writes)
    assert all(prior[s]==b for s,b in card.map.items() if s-card.data not in card.writes)
    if not fault:
        assert card.writes==[62,63] and calls==[1,2,1],(out.hex(),card.writes,calls,card.pass_id)
        assert out==check_receipt(card.file()) and history.count("off")==3
        assert card.rounds==([0,1,2] if raw[264:268]==pack(2) else [])
        assert 0<int.from_bytes(cpu.mem_read(early.BASE+53248-16,4),"little")<131072
    elif fault in ("torn_end","lost_end","claim_lost"):
        assert calls==[1,2,1] and card.writes==([62] if fault=="claim_lost" else [62,63])
        assert out[0]==ord("E")
    else:
        expected=[62] if fault in ("torn_begin","lost_begin") else []
        assert not calls and not card.launches and card.writes==expected,(fault,calls,out.hex(),card.writes)
        if fault in ("signature","body","otherkey"): assert out[:1]==b"V"
    return card.file()


def readback(original,result,other):
    # The system Python used for the signer also checks saved copies.
    script="""
from bundle_report import Reference, sealed, START, checkpoints
import sys
fresh,result,other=[sys.stdin.buffer.read(32768) for i in range(3)]
ref=Reference(fresh)
def refused(action,*args):
    try: action(*args)
    except ValueError: return
    raise AssertionError("Inconsistent report accepted")
assert ref.inspect(fresh)==("unused",[])
assert ref.inspect(result[:-512]+fresh[-512:])==("claimed",[])
status,items=ref.inspect(result)
assert status=="returned" and [i["returned"] for i in items if i["step"]=="ran"]==[1,2,1]
refused(Reference,result)
refused(Reference,fresh[:500]+bytes([fresh[500]^1])+fresh[501:])
refused(ref.inspect,other[:-1024]+result[-1024:])
refused(ref.inspect,result[:-1])
refused(ref.inspect,result[:513]+bytes([result[513]^1])+result[514:])
refused(ref.inspect,fresh[:-512]+result[-512:])
for i in range(START,32768):
    wrong=bytearray(result)
    wrong[i]^=1
    refused(ref.inspect,wrong)
    if i%512<508:
        begin=i//512*512
        wrong[begin:begin+512]=sealed(bytes(wrong[begin:begin+508]))
        refused(ref.inspect,wrong)
"""
    subprocess.run(["python3","-c",script],input=original+result+other,
                   cwd="diagnostics/minimal",check=True)


def main():
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    image,gate,files=examples()
    raw=files[0]
    for fresh in files:
        result=attempt(image,gate,fresh)
        readback(fresh,result,files[1] if fresh==raw else raw)
        assert attempt(image,gate,result,"spent")==result
        assert attempt(image,gate,result[:62*512]+fresh[-1024:-512]+result[-512:],"spent")[-512:]==result[-512:]
    for n in (1,2,3):
        aborted=attempt(image,gate,files[1],f"cut-{n}")
        assert aborted[-512:]==files[1][-512:] and aborted[-1024:-1020]==b"HMT1"
        assert attempt(image,gate,aborted,"spent")==aborted
    print("PASS  Fresh stack across all three launches, no repeat after a stop inside any launch")
    print("PASS  Saved copies distinguish unused, claimed and complete, 4080 report mutations refused")
    print("PASS  Two signed card builds, unchanged entry, 14 records per build before any continuation")
    for key in (built[-32:],bytes(32),b"\xff"*32):
        draft=built[:-32]+key
        cpu,out,calls,history=early.execute(draft,gate[:-4]+pack(fingerprint(draft)),
                                            Card(raw),"",bundle=prepare)
        assert not calls and not history and out==b"B"+bytes(11)
    for mode in ("dirty","unclean","io_error","media","swap","bad_id","reformat","table","oversized","root","split","readonly","missing","duplicate",
                 "wrongsize","root_alias","enabled","absent","slow","cable","occupied","pins",
                 "freeze","changed","read-timeout-11","read-timeout-52","lost_begin"):
        assert attempt(image,gate,raw,mode)==raw,mode
    for where,mode in ((500,"signature"),(513,"body"),(62*512+301,"scratch"),(63*512+511,"scratch")):
        bad=bytearray(raw)
        bad[where]^=128
        if mode=="signature":
            for n in (62,63):
                start=n*512
                bad[start+8:start+264]=bad[256:512]
                bad[start+508:start+512]=pack(fingerprint(bad[start:start+508]))
        assert attempt(image,gate,bytes(bad),mode)==bad
    print("PASS  Invalid file maps, card faults, changed headers, damaged signature and body fail closed")
    for mode in ("cut","torn_begin","torn_end","lost_end","claim_lost"):
        interrupted=attempt(image,gate,raw,mode)
        assert interrupted!=raw and attempt(image,gate,interrupted,"spent")==interrupted
    for mode in ("write-delay","write-crc","write-stuck"):
        card=Card(raw)
        _,reply,runs,history=early.execute(image,gate,card,mode,bundle=prepare)
        assert history[-1]=="off" and history.count(24)==len(card.writes)
        assert ("busy at shutdown" in history)==(mode=="write-stuck")
        if mode=="write-delay":
            assert card.writes==[62,63] and runs==[1,2,1] and reply==check_receipt(card.file())
        else:
            assert card.writes==[62] and not runs and reply[:3]==b"D\x0e\x18"
            assert reply[3]==(2 if mode=="write-crc" else 4)
            assert attempt(image,gate,card.file(),"spent")==card.file()
    print("PASS  Long post-write busy, late data error and permanently busy controller")
    print("PASS  No second dispatch after power loss, incomplete claim or lost result")


if __name__=="__main__":
    main()
