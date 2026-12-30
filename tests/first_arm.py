"""Exercise the isolated first reset destination on a synthetic board.

No file, hardware, device boot headers or existing operating system required.
Writes to the service port are counted, never forwarded to hardware.
"""
import json
import struct
from pathlib import Path
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                     UC_PROT_READ, UC_PROT_EXEC, UC_PROT_WRITE, UC_PROT_ALL)
from unicorn.arm_const import (UC_ARM_REG_R4, UC_ARM_REG_CPSR, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_SP)
from return_arm import load_trial, fingerprint, records

sym,code,ticket,room,F,_,_=load_trial(pulsed=True)

word=struct.Struct("<I").pack
SYS=0xd0000000
GATE,TRIAL,REPORT=0x10fc00,0x111000,0x1fc
SETUP=[(0xff000000,0),(0xd0100038,1),
       *((0xd0300000+64*i,512) for i in range(4)),
       (0xd05001fc,0),(0xd07023c0,0)]
observation=json.loads(Path("diagnostics/observed/first-9109.json").read_text())
expected=bytes.fromhex(observation["early"]["result_hex"])


def reconstruct(clock):
    # Independent host prediction from the protocol, including the attempt
    # flags. The physical early return preserves only the 12-byte summary.
    log=bytearray()
    for launch,build in enumerate((1,2,1)):
        for step in (range(1,7) if launch==0 else range(1,5)):
            selected=0 if step<=2 else build
            row=struct.pack("<4s4B5I",b"HMB1",step,255 if step in (2,5) else 0,
                            selected-1 if selected else 255,2 if selected==2 else 0,
                            clock,0x8005,selected,selected if step==4 else 0,len(log)//32+1)
            log.extend(row+word(fingerprint(row)))
    head=b"H"+bytes((3,14,0))+word(fingerprint(log))
    return head+word(fingerprint(head)),log


cold,reference_log=reconstruct(0x8c1d)
late,_=reconstruct(0x8f1d)
assert cold==expected and late!=cold
assert late[4:8]==word(int(observation["separate_card_control"]["full_records_digest"],16))
first=Path("build/first.code").read_bytes()
gate=Path("build/qualify.code").read_bytes()
assert len(first)==132 and len(gate)<=960 and gate[-4:]==bytes(4)
assert len(code)%8==0
program=code[:F]+ticket
gate=gate[:-4]+word(fingerprint(program))


def run(case,power=0x21):
    c=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    c.reg_write(UC_ARM_REG_CPSR,0xd3)
    saved=[UC_ARM_REG_R4+i for i in range(9)]+[UC_ARM_REG_SP,UC_ARM_REG_LR]
    for i,r in enumerate(saved): c.reg_write(r,0x99990008+256*i)
    before=[c.reg_read(r) for r in saved]
    rw=UC_PROT_READ|UC_PROT_WRITE
    c.mem_map(0,4096,UC_PROT_ALL)
    c.mem_write(60,first)
    c.mem_map(0x10f000,0x11000,rw)
    c.mem_write(GATE,gate)
    c.mem_write(TRIAL,program)
    if case=="unassigned": c.mem_write(GATE+len(gate)-4,bytes(4))
    if case=="damaged": c.mem_write(TRIAL+F,bytes([program[F]^1]))
    if case!="short":
        c.mem_write(0x11fdfc,b"EHM1")
        c.mem_protect(0x10f000,4096,UC_PROT_ALL)
    if case in ("match","limit"):
        c.mem_protect(TRIAL,room,UC_PROT_READ|UC_PROT_EXEC)
        c.mem_protect((TRIAL+sym["launch_area"])&~4095,4096,UC_PROT_ALL)
    c.mem_map(0x17e000,4096,UC_PROT_READ)
    c.mem_write(0x17ee00,bytes(4) if case=="saved" else b"\xff"*4)
    for page in {SYS,*(reg&~4095 for reg,_ in SETUP)}: c.mem_map(page,4096,rw)
    c.mem_write(SYS+0x68,word(power))
    c.mem_write(SYS+0x28,word(0 if case=="timer" else 0x8005))
    c.mem_write(SYS+0x5c,word(0x8f1d if case=="clock" else 0x8c1d))
    c.mem_write(SYS+0x10,word(0 if case=="gates" else 0xffff))
    writes=[]
    pulses=0

    def track(cpu,kind,addr,size,value,_):
        nonlocal pulses
        assert size==4
        if addr!=SYS+0x2c:
            writes.append((addr,value))
            return
        assert value==0xa005 and cpu.mem_read(SYS+0x28,4)==word(0x8005)
        pulses+=1
        if case=="changed": cpu.mem_write(SYS+0x28,bytes(4))

    def exhaust(cpu,pc,size,_):
        # Simulate reaching the service limit immediately on the first call.
        cpu.mem_write(TRIAL+sym["service_count"],word(131072))

    c.hook_add(UC_HOOK_MEM_WRITE,track,None,0xc0000000,0xffffffff)
    if case=="limit":
        target=TRIAL+sym["__gnu_mcount_nc"]
        c.hook_add(UC_HOOK_CODE,exhaust,None,target,target)
    c.emu_start(60,0xc0,count=65000000,timeout=20000000)
    assert c.reg_read(UC_ARM_REG_PC)==0xc0 and c.reg_read(UC_ARM_REG_CPSR)&255==0xd3
    assert [c.reg_read(r) for r in saved]==before and writes==SETUP
    result=bytes(c.mem_read(REPORT,12))
    if case in ("match","limit"):
        assert result==expected and c.mem_read(TRIAL+room+18688+448,12)==expected
        observed=bytes(c.mem_read(TRIAL+room+18688,448))
        assert observed==reference_log
        log=records(observed)
        assert [x["returned"] for x in log if x["step"]=="ran"]==[1,2,1]
    elif case in ("power","short"):
        assert result==bytes(12) and pulses==0
    else:
        why={"timer":1,"clock":2,"gates":3,"saved":4,"unassigned":5,"damaged":6,"changed":6}
        assert result==word(0x70+why[case])+bytes(8)
        if case=="changed": assert pulses==1
        if why[case]<6: assert pulses==0
    return pulses


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    assert run("match")>100
    print("PASS  Reset destination, ordered hardware setup, 14 records and intact continuation")
    for value in (0x20,0x24,0x25,0,1,0x1021): run("power",value)
    for fault in ("short","saved","timer","clock","gates","unassigned","changed"): run(fault)
    print("PASS  USB-like states, short load, existing settings and changed profile skip trial")
    assert 1<run("limit")==run("damaged")<32
    print("PASS  Corrupt image refused, service cap stops check-ins even during continued work")
