"""Read a single signed test file at reset on an isolated FAT32/SD model."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                     UC_HOOK_MEM_READ, UC_MEM_READ, UC_PROT_READ, UC_PROT_EXEC,
                     UC_PROT_WRITE, UC_PROT_ALL)
from unicorn.arm_const import (UC_ARM_REG_R4, UC_ARM_REG_CPSR, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_SP)
from virtual_slot import attach
sys.path.insert(0,"diagnostics/minimal")
from report import fingerprint, records

rw=UC_PROT_READ|UC_PROT_WRITE
pack=struct.Struct("<I").pack
GATE,BASE,TAG=0x10fc00,0x111000,0x11fdfc
SYS,IO,TICK=0xd0000000,0xc0000000,0xc0020000
CODE=Path("build/rescue.code").read_bytes()
first=Path("build/rescue-first.code").read_bytes()
gate=Path("build/rescue-qualify.code").read_bytes()
lines=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/rescue.elf"],
                              text=True).splitlines()
sym={s[2]:int(s[0],16) for line in lines if len(s:=line.split())==3}
assert "write_blocks" not in sym and sym["return_vector"]==BASE and TAG-BASE>60416
assert sym["card_memory"]==BASE+32768 and sym["service_count"]==BASE+53248-16
assert CODE[-544:]==bytes([255])+bytes(543) and len(CODE)<=32768
a,b=[CODE[sym[n]-BASE:sym[n]-BASE+k] for n,k in (("hma",24),("hmb",32))]
assert len(gate)<900 and gate[-4:]==bytes(4) and len(first)==132


def summary(card_check):
    prefix=bytes.fromhex("52030e009e5b8dd3")
    return prefix+pack(fingerprint(prefix)^card_check)


def assign(ticket,nonce):
    assert len(ticket)==544 and len(nonce)==216
    # Public key and first header in ROM. Second header on the card alone.
    program=CODE[:-544]+ticket[:288]+bytes(256)
    assert ticket[288:] not in program
    guard=gate[:-4]+pack(fingerprint(program))
    raw=ticket[288:]+b+b"HMRT"+nonce
    package=raw+pack(fingerprint(raw))
    result=summary(fingerprint(raw))
    assert len(package)==512 and result not in program and result not in package
    return program,guard,package,result


class Card:
    sectors=61071360
    offset=8192
    root=offset+32+2*7500
    data=root+9*64

    def __init__(self,package,fault):
        self.seen=[]
        mbr=bytearray(512)
        struct.pack_into("<B3xII",mbr,450,12,self.offset,self.sectors-self.offset)
        mbr[510:]=bytes.fromhex("55aa")
        fat=bytearray(512)
        struct.pack_into("<HBHB",fat,11,512,64,32,2)
        struct.pack_into("<III",fat,32,self.sectors-self.offset,7500,0)
        fat[44:48]=pack(2)
        fat[510:]=bytes.fromhex("55aa")
        root=bytearray(512)
        root[:11]=b"HRBOOT  ID "
        root[11]=32
        struct.pack_into("<HI",root,26,11,len(package))
        if fault=="partition": mbr[454:458]=pack(0xfffffffe)
        if fault=="volume": fat[36:40]=pack(0x80000000)
        if fault=="cluster": root[20:22]=b"\xff\xff"
        if fault=="duplicate": root[32:64]=root[:32]
        if fault=="missing": root[0]=0
        if fault=="size": root[28:32]=pack(511)
        self.map={0:bytes(mbr), self.offset:bytes(fat), self.root:b"\xe5"+bytes(31),
                  self.root+1:bytes(root), self.data:package}
        self.map[self.root]*=16

    @property
    def reads(self): return len(self.seen)

    def read(self,s):
        assert s in self.map and s not in self.seen
        self.seen.append(s)
        return self.map[s]


def run(assignment,fault=""):
    program,guard,package,expected=assignment
    if fault in ("signature","body","torn"):
        damaged=bytearray(package)
        damaged[{"signature":240,"body":260,"torn":400}[fault]]^=1
        if fault!="torn": damaged[508:]=pack(fingerprint(damaged[:508]))
        package=bytes(damaged)
    card=Card(package,fault)
    c,result,calls,history=execute(program,guard,card,fault)
    if not fault:
        assert result==expected and calls==[1,2,1],(result.hex(),history,calls)
        assert card.seen==[0,card.offset,card.root,card.root+1,card.data]
        assert [x["returned"] for x in records(bytes(c.mem_read(BASE+32768+18688,448)))
                if x["step"]=="ran"]==calls
    elif fault=="signature":
        assert result[0]==ord("R") and result[3] and calls==[1]
    else:
        assert not calls and result!=expected, (fault,calls,result.hex())
        if fault in ("cable","repeat","occupied","pins","enabled","freeze"): assert not history
    if fault=="slow": assert result[:4]==bytes([ord("S"),6,17,4]) and card.seen==[0]
    if history: assert history[-1]=="off"
    return result


def execute(program,guard,card,fault,*,bundle=None):
    """Stop before the first instruction of the continuation. There are
    no legacy camera services or executable firmware in this address space."""
    c=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    c.reg_write(UC_ARM_REG_CPSR,0xd3)
    saved=[UC_ARM_REG_R4+i for i in range(9)]+[UC_ARM_REG_SP,UC_ARM_REG_LR]
    for i,r in enumerate(saved): c.reg_write(r,0x99110008+256*i)
    before=[c.reg_read(r) for r in saved]
    c.mem_map(0,4096,UC_PROT_ALL)
    c.mem_write(60,first)
    c.mem_map(0x10f000,0x11000,rw)
    c.mem_write(0x10f000,bytes([0x93])*0x11000)
    c.mem_write(GATE,guard)
    c.mem_write(TAG,b"EHM2")
    c.mem_write(BASE,program)
    c.mem_protect(0x10f000,4096,UC_PROT_ALL)
    c.mem_protect(BASE,32768,UC_PROT_READ|UC_PROT_EXEC)
    if bundle is None:
        app=sym["launch_area"]
        c.mem_protect(app&~4095,4096,UC_PROT_ALL)
        c.mem_map(0x17e000,4096,UC_PROT_READ)
        c.mem_write(0x17ee00,bytes(4) if fault=="repeat" else b"\xff"*4)
    else:
        app=bundle(c,card,fault)
    for page in [SYS,IO,TICK,0xff000000,0xd0100000,0xd0300000,0xd0500000,0xd0702000]:
        c.mem_map(page,4096,rw)
    initial={SYS+0x68:0x24 if fault=="cable" else 0x21,SYS+0x28:0x8005,
             SYS+0x5c:0x8c1d,SYS+0x10:0xffff,IO+0x44:0xc0,IO+0x48:0x41 if fault=="pins" else 0x40,
             IO+0x4c:0x40,IO+0x108:0x8000}
    for reg,val in initial.items(): c.mem_write(reg,pack(val))
    history,_=attach(c,0,32,{},fault,card,read_only=bundle is None,trial=bundle is not None)
    time=0
    ctl=0 if fault!="occupied" else 0x2061
    calls=[]
    def io(uc,kind,addr,size,val,_):
        nonlocal time,ctl
        assert size==4
        if kind==UC_MEM_READ:
            if addr==TICK+0x70:
                if fault!="freeze": time+=200 if fault=="slow" else 45
                uc.mem_write(addr,pack(time&65535))
            if addr==TICK+0x60: uc.mem_write(addr,pack(ctl))
            return
        if addr==TICK+0x60:
            assert val in (0x8000,0xa061)
            ctl=val&0x7fff
        elif addr==SYS+0x2c:
            assert val==0xa005
        elif addr in (IO+0x44,IO+0x4c,IO+0x108):
            assert val in (initial[addr],{IO+0x44:0xfd,IO+0x4c:0x42,IO+0x108:0x608000}[addr])
        elif addr==0xd0100038: assert val==1
        elif 0xd0300000<=addr<=0xd03000c0: assert val==512
        else: assert addr in (0xff000000,0xd05001fc,0xd07023c0) and val==0,hex(addr)
    for page in (SYS,IO,TICK,0xff000000,0xd0100000,0xd0300000,0xd0500000,0xd0702000):
        c.hook_add(UC_HOOK_MEM_WRITE|UC_HOOK_MEM_READ,io,None,page,page+4095)
    def launch(cpu,pc,n,_):
        body=bytes(cpu.mem_read(app,4096))
        assert body in (a.ljust(4096,b"\0"),b.ljust(4096,b"\0"))
        calls.append(1 if body.startswith(a) else 2)
    c.hook_add(UC_HOOK_CODE,launch,None,app,app)
    c.emu_start(60,0xc0,count=65000000,timeout=20000000)
    result=bytes(c.mem_read(0x1fc,12))
    assert c.reg_read(UC_ARM_REG_PC)==0xc0 and [c.reg_read(k) for k in saved]==before
    assert all(c.mem_read(reg,4)==pack(v) for reg,v in initial.items())
    assert c.mem_read(TAG,4)==b"EHM2" and c.mem_read(BASE+53248,96)==b"\x93"*96
    assert ctl==(0x2061 if fault=="occupied" else 0)
    return c,result,calls,history


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    obs=json.loads(Path("diagnostics/observed/recovery-read-9109.json").read_text())["early"]
    assert summary(int(obs["file_first_508_fnv1a"],16))==bytes.fromhex(obs["result_hex"])
    ticket=subprocess.check_output(["python3","diagnostics/minimal/examples.py"],input=a+b)
    setups=[assign(ticket,os.urandom(216)) for _ in range(2)]
    assert setups[0][:2]==setups[1][:2] and run(setups[0])!=run(setups[1])
    print("PASS  Two independent card challenges, fixed signed recovery trial 1/2/1, no writes")
    for case in ("signature","torn","body","partition","volume","cluster","duplicate","missing","size",
                 "absent","crc","read-timeout-2","occupied","pins","enabled","freeze","repeat","cable","slow"):
        run(setups[0],case)
    print("PASS  19 refusal cases return to the continuation with original registers and pins")
