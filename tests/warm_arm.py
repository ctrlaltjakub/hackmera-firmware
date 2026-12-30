"""USB-paced ARM trial in 64 KiB. No USB hardware, disk or code uploads."""
import ctypes
import errno
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC, UC_PROT_ALL)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
                               UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_CPSR)
sys.path[:0] = ["diagnostics", "diagnostics/minimal"]
from client import decode as packet
from report import fingerprint
from warm import run, history, read, tokens

if not __debug__:
    raise RuntimeError("Run with assertions enabled")
image=Path("build/warm.code").read_bytes()
nm=os.getenv("CROSS","arm-none-eabi-")+"nm"
lines=subprocess.check_output([nm,"build/warm.elf"],text=True).splitlines()
sym={s[2]:int(s[0],16) for line in lines if len(s:=line.split())==3}
assert sym["warm_session"]==28672 and sym["warm_trial"]==29696 and sym["launch_area"]==44288
assert sym["fixture"]+544==len(image)<=28672 and not any(image[-544:])
a,b=[image[sym[n]:sym[n]+k] for n,k in (("hma",24),("hmb",32))]
pair=subprocess.check_output(["python3","diagnostics/minimal/examples.py"],input=a+b)
word=struct.Struct("<I").pack
ticket=bytes(range(1,33))
p=b"HMUQ\1\x08\0\0"+bytes(16)+ticket+bytes(4)
request=p+word(fingerprint(p))
values=tokens(request)
SYS,STACK,STOP=0xd0000000,0x601000,0x700000


class Lost(Exception):
    pass


class Target:
    def __init__(self, base=0x200000, fixture=pair):
        self.base=base
        self.ticket=ticket[:8]
        self.seq=0
        self.tick=0xffffff00
        self.drop=0
        self.calls=[]
        self.starts=0
        self.u=u=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        u.reg_write(UC_ARM_REG_CPSR,0xd3)
        u.mem_map(base,65536,UC_PROT_READ|UC_PROT_WRITE)
        u.mem_write(base,bytes([0xa3])*65536)
        u.mem_write(base,image[:-544]+fixture)
        u.mem_protect(base,28672,UC_PROT_READ|UC_PROT_EXEC)
        app=base+sym["launch_area"]
        u.mem_protect(app&~4095,4096,UC_PROT_ALL)
        u.mem_map(SYS,4096,UC_PROT_READ)
        u.mem_write(SYS+0x5c,word(0x8f1d))
        u.mem_write(SYS+0x28,word(0x8005))
        u.mem_map(STACK-4096,4096,UC_PROT_READ|UC_PROT_WRITE)
        def entry(cpu,pc,n,_):
            if pc==app:
                actual=bytes(cpu.mem_read(app,4096))
                assert actual in (a.ljust(4096,b"\0"),b.ljust(4096,b"\0"))
                self.calls.append(1 if actual.startswith(a) else 2)
            assert self.calls and app<=pc<app+(24 if self.calls[-1]==1 else 32)
        u.hook_add(UC_HOOK_CODE,entry,None,app&~4095,app|4095)
        for invalid in [bytes(32),ticket[:10]+ticket[8:30],ticket[:-2]+bytes(2)]:
            assert not self.call("warm_open",invalid)
        assert self.call("warm_open",ticket)

    def call(self,name,q):
        u=self.u
        # The previous host stack must be disposable between callbacks.
        u.mem_write(STACK-4096,bytes([self.tick&255])*4096)
        sp=STACK-8*(self.tick%8)
        u.mem_write(STACK-4096,q)
        saved=[UC_ARM_REG_R4+i for i in range(8)]
        vals=[0x92ab0000+100*i for i in range(8)]
        for r,v in zip(saved,vals):
            u.reg_write(r,v)
        u.reg_write(UC_ARM_REG_SP,sp)
        u.reg_write(UC_ARM_REG_LR,STOP)
        u.reg_write(UC_ARM_REG_R0,STACK-4096)
        u.reg_write(UC_ARM_REG_R1,self.tick)
        u.emu_start(self.base+sym[name],STOP,count=500000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==sp
        assert [u.reg_read(r) for r in saved]==vals and u.reg_read(UC_ARM_REG_CPSR)&255==0xd3
        self.tick=(self.tick+1)&0xffffffff
        return u.reg_read(UC_ARM_REG_R0)

    def transfer(self,op,arg,kind=0xc0,index=0x484d,size=60):
        return self.call("warm_request",struct.pack("<BBHHH",kind,op,arg,index,size))

    def ask(self,op,arg):
        addr=self.transfer(op,arg)
        assert self.base+28672<=addr<=self.base+29696-60,(op,arg,addr)
        seq,_,data=packet(bytes(self.u.mem_read(addr,60)),self.ticket,op,arg,self.seq)
        self.seq=seq
        self.starts+=op==0x71
        if self.drop==op:
            self.drop=0
            raise Lost
        return data


# The Linux adapter formerly applied the four-bank limit to cycle 5.
# Use a pipe instead of a device. An allowed request reaches ioctl, while
# a rejected one returns EINVAL before touching the supplied descriptor.
adapter=ctypes.CDLL("build/lab-linux.so",use_errno=True)
fd,write=os.pipe()
try:
    for fn,op,arg,ok in [(adapter.lab_get,0x72,4,False),(adapter.lab_trial_get,0x72,4,True),
                         (adapter.lab_trial_get,0x72,11,True),(adapter.lab_trial_get,0x72,12,False),
                         (adapter.lab_trial_get,0x73,6,False),(adapter.lab_trial_get,0x74,0,False)]:
        assert fn(fd,op,arg,ctypes.create_string_buffer(60))<0
        assert ctypes.get_errno()==(errno.ENOTTY if ok else errno.EINVAL)
finally:
    os.close(fd)
    os.close(write)
print("PASS  USB trial index and old button-bank limits remain separate")

observed=json.loads(Path("diagnostics/observed/usb-trial-9109.json").read_text())
target=Target()
assert target.ask(0x70,0x1995)[20:24]==b"RUN1"
for wrong in ((0x71,0),(0x71,values[1]),(0x72,0),(0x73,0),(0x71,values[0],0x40),
              (0x71,values[0],0xc0,0),(0x71,values[0],0xc0,0x484d,59),(0x74,0)):
    assert not target.transfer(*wrong)
for i in range(12):
    target.drop=(0x71,0x72,0x73,0x70)[i%4]
    try:
        run(target,request,i)
        raise AssertionError("Expected host interruption")
    except Lost:
        pass
    if i%4==0:
        assert not target.transfer(0x71,values[i])
        assert not target.transfer(0x72,i+1)
    done,raw=run(target,request,i)
    assert run(target,request,i)==(done,raw)
    assert done.completed==target.starts==len(target.calls)==i+1
    assert target.calls[-1]==done.expected==observed["returned"][i]
    assert fingerprint(raw)==int(observed["record_fnv1a"][i%3],16)
    assert not target.transfer(0x71,values[i]) and not target.transfer(0x72,i)
    assert not target.transfer(0x73,done.count)
    if i:
        try:
            run(target,request,i-1)
            raise AssertionError("Old cycle was accepted")
        except ValueError:
            pass
assert sum(observed["records"])==56
target.ask(0x78,0)
assert not target.transfer(0x70,0)
print("PASS  Twelve warm launches, four rollbacks, 56 matching physical checkpoints, no repeated starts")

for fault in ("clock","signature","expired","worker"):
    data=bytearray(pair)
    if fault=="signature":
        data[-1]^=1
    t=Target(0x2d0000,bytes(data))
    if fault=="clock":
        t.u.mem_write(SYS+0x5c,word(0x8c1d))
    if fault in ("expired","worker"):
        t.ask(0x71,values[0])
        t.ask(0x72,0)
        if fault=="expired":
            t.tick+=270000
            assert not t.transfer(0x72,0)
            continue
        t.u.mem_write(t.base+28672+4,word(STACK))
    try:
        run(t,request,0)
        raise AssertionError("Failure was not detected")
    except ValueError:
        pass
    assert not t.transfer(0x71,values[0])
    assert t.calls==([1] if fault=="signature" else [])
print("PASS  Wrong clock, bad signature, interrupted worker and expired session stop safely")
