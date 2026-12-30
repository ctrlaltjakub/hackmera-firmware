"""Run one ARM startup binary at several bases with only private RAM."""
import os
from pathlib import Path
import struct
import subprocess
import sys
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK,
                     UC_PROT_READ, UC_PROT_EXEC, UC_PROT_WRITE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP,
                               UC_ARM_REG_PC, UC_ARM_REG_CPSR, UC_ARM_REG_LR)

sys.path.insert(0,"diagnostics/minimal")
from report import fingerprint, records



def load_trial(pulsed):
    name = "pulsed" if pulsed else "return"
    room = 28672 if pulsed else 24576
    nm = os.getenv("CROSS","arm-none-eabi-")+"nm"
    lines = subprocess.check_output([nm,f"build/{name}.elf"],text=True).splitlines()
    sym = {s[2]:int(s[0],16) for line in lines if len(s:=line.split())==3}
    code = Path(f"build/{name}.code").read_bytes()
    assert sym["return_vector"]==0 and sym["return_init"]==60
    assert sym["card_memory"]==room and sym["launch_area"]==room+14592
    F = sym["fixture"]
    assert F+544==len(code)<=room and code[F:]==bytes([255])+bytes(543)
    a,b = [code[sym[n]:sym[n]+k] for n,k in (("hma",24),("hmb",32))]
    ticket = subprocess.check_output(["python3","diagnostics/minimal/examples.py"],input=a+b)
    assert len(ticket)==544
    return sym,code,ticket,room,F,a,b


STATUS, CLOCK, WDT = 0xd0000000,0xd000005c,0xd0000028
U32=struct.Struct("<I")


def run(base,entry,clock,mode=0x8005,issue=""):
    cpu=Uc(UC_ARCH_ARM, UC_MODE_ARM)
    saved=[UC_ARM_REG_R4+i for i in range(8)]+[UC_ARM_REG_SP]
    fallback=0x7ff000
    state=0x13 if base>=0x200000 else 0xd3
    cpu.reg_write(UC_ARM_REG_CPSR,state)
    for i,r in enumerate(saved):
        cpu.reg_write(r,0x99000400+i*8)  # The inherited stack is unmapped.
    old=[cpu.reg_read(r) for r in saved]
    cpu.reg_write(UC_ARM_REG_LR,fallback)
    cpu.mem_map(base,61440,UC_PROT_READ|UC_PROT_WRITE)
    cpu.mem_write(base,bytes([0xa3])*61440)
    img=bytearray(code)
    if issue!="missing": img[F:]=ticket
    if issue=="damaged": img[-1]^=1
    cpu.mem_write(base,bytes(img))
    cpu.mem_protect(base,room,UC_PROT_READ|UC_PROT_EXEC)
    cpu.mem_map(STATUS,4096,UC_PROT_READ | (UC_PROT_WRITE if pulsed else 0))
    cpu.mem_write(CLOCK,U32.pack(clock))
    cpu.mem_write(WDT,U32.pack(mode))
    app=base+sym["launch_area"]
    cpu.mem_protect(app&~4095,4096,UC_PROT_READ|UC_PROT_EXEC|UC_PROT_WRITE)
    reads,calls=[],[]

    services=0
    elapsed=maximum=total=0
    measure=pulsed and base==0 and clock==0x8c1d and not issue

    def service(uc,kind,addr,size,value,ctx):
        nonlocal services,elapsed,maximum
        assert pulsed and addr==STATUS+0x2c and size==4 and value==0xa005
        assert uc.mem_read(WDT,4)==U32.pack(0x8005)
        services+=1
        maximum=max(maximum,elapsed)
        elapsed=0

    def meter(uc,pc,size,ctx):
        nonlocal elapsed,total
        total+=size//4
        elapsed+=size//4

    def register(uc,kind,addr,size,value,ctx):
        assert addr in (CLOCK,WDT) and size==4
        reads.append(addr)
        if issue=="unstable" and len(reads)==2:
            cpu.mem_write(CLOCK,bytes(4))

    def monitor(uc,pc,size,ctx):
        if pc==app:
            block=bytes(uc.mem_read(app,4096))
            assert block in [a.ljust(4096,b"\0"),b.ljust(4096,b"\0")]
            calls.append(1 if block.startswith(a) else 2)
            if issue=="changed" and len(calls)==2:
                cpu.mem_write(WDT,bytes(4))
        assert calls and app<=pc<app+(24 if calls[-1]==1 else 32)

    if measure: cpu.hook_add(UC_HOOK_BLOCK,meter)
    cpu.hook_add(UC_HOOK_MEM_WRITE,service,None,STATUS,STATUS+4095)
    cpu.hook_add(UC_HOOK_MEM_READ,register,None,STATUS,STATUS+4095)
    cpu.hook_add(UC_HOOK_CODE,monitor,None,app&~4095,app|4095)
    cpu.emu_start(base+entry,fallback,count=65000000,timeout=20000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==fallback
    assert [cpu.reg_read(r) for r in saved]==old and cpu.reg_read(UC_ARM_REG_CPSR)&255==state
    if pulsed:
        assert sym["service_count"]==49152-16
        count,=U32.unpack(cpu.mem_read(base+sym["service_count"],4))
        assert cpu.mem_read(base+49152,128)==bytes([0xa3])*128
        assert cpu.mem_read(base+60416,1024)==bytes([0xa3])*1024
        if mode!=0x8005: assert services==0
        if not issue:
            assert 0<count<131072 and services==(count+3)//4, (services,count)
        if measure:
            assert max(elapsed,maximum)<150000, "Review service interval before changing toolchains"
            print(f"Measured {count} calls, {services} services, {total} instructions, "
                  f"max interval {max(elapsed,maximum)} instructions",flush=True)
    assert reads[:4]==[CLOCK,WDT]*2 and cpu.mem_read(base,len(img))==img
    p=bytes(cpu.mem_read(base+room+18688,460))
    result=p[-12:]
    assert result[0]==0x48 and U32.unpack(result[8:])[0]==fingerprint(result[:8])
    assert U32.unpack(result[:4])[0]==cpu.reg_read(UC_ARM_REG_R0)
    steps=records(p[:448])
    frames=p[:result[2]*32]
    assert len(steps)==result[2] and fingerprint(frames)==U32.unpack_from(result,4)[0]
    assert p[len(frames):448]==bytes(448-len(frames))
    if issue:
        assert result[3] and result[1]<3
        assert calls=={"changed":[1,2],"damaged":[1]}.get(issue,[])
    else:
        assert result[1:4]==bytes([3,14,0])
        assert all(r["clock"]==clock and r["watchdog"]==mode for r in steps)
        assert [r["returned"] for r in steps if r["step"]=="ran"]==calls==[1,2,1]
        assert [r["trial"] for r in steps if r["step"]=="ran"]==[False,True,False]
        assert all(r["result"] in ("ok","pending") for r in steps)
    return frames,result


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    pulsed="--pulse" in sys.argv
    sym,code,ticket,room,F,a,b=load_trial(pulsed)
    for clock in (0x8c1d,0x8f1d):
        frames,result=run(0,0,clock)
        assert run(0x10b000,60,clock)==run(0x2d9000,0,clock)==(frames,result)
        print(f"PASS  Independent RAM entry at three locations, clock {clock:04x}, 14 steps, digest {result.hex()}",flush=True)
    for problem in ("changed","damaged","missing","unstable","watchdog","clock"):
        run(0x10b000,0,0x8c1c if problem=="clock" else 0x8c1d,
            0 if problem=="watchdog" else 0x8005,issue=problem)
    print("PASS  Invalid assignments, changed or unstable hardware and rejected trial return safely")
