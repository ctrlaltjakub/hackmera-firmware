"""Exercise the original USB setup dispatcher with a virtual control endpoint."""
import struct
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_LR,UC_ARM_REG_SP

def check_usb(unit, old, mode, work, stack, stop, expected, before, link=None):
    def read(address):
        return int.from_bytes(unit.mem_read(address,4),"little")
    def write(address,n):
        unit.mem_write(address,struct.pack("<I",n))
    assert read(0x6730)!=before
    if link is None:assert bytes(unit.mem_read(work+65536-64,64))==expected
    for page in (0x119000,0x11a000):
        unit.mem_protect(page,4096,UC_PROT_ALL)
    def task(uc,pc,length,data):
        if pc==0x89eac: assert uc.reg_read(UC_ARM_REG_R0)==0xe00a8
        uc.reg_write(UC_ARM_REG_R0,0xffffffff if mode=="usb failed" and pc==0x2a020 else 0)
        uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
    # No tasks, physical interrupt sources or drive operations in this guest.
    for fn in (0x89f5c,0x2afd0,0x21ea0,0x29e28,0x2a020,0x29f1c,0x89f7c,
               0x8a1f4,0x89eac,0x28838,0x2a150,0x8a1dc):
        unit.hook_add(UC_HOOK_CODE,task,None,begin=fn,end=fn)
    def call(pc,arg=0):
        unit.reg_write(UC_ARM_REG_SP,stack)
        unit.reg_write(UC_ARM_REG_LR,stop)
        unit.reg_write(UC_ARM_REG_R0,arg)
        unit.emu_start(pc,stop,timeout=400000,count=250000)
        assert unit.reg_read(UC_ARM_REG_PC)==stop and unit.reg_read(UC_ARM_REG_SP)==stack
    write(0xd0000068,36)
    write(0x119980,0x652c if mode=="usb taken" else 0)
    call(0x6670)
    if mode=="usb failed":
        assert not read(0x119980)
        return
    assert read(0x6730)==before
    if mode=="usb taken":
        assert read(0x119980)==0x652c and read(0x11a2d8)==0xf3746
        return
    end=work+(16384 if link is None else 65536)
    assert work<read(0x119980)<end and work<read(0x11a2d8)<end
    unit.mem_map(0xd1100000,4096)
    incoming=bytearray()
    sent=bytearray()
    def io(uc,access,addr,size,value,_):
        i=addr-0xd1100000
        assert size==4
        if access==UC_MEM_WRITE:
            assert i in (0x340,0x34c,0x350,0x354,0x400,0x404),hex(i)
            if i==0x354:sent.extend(struct.pack("<I",value))
        elif i==0x348:
            assert len(incoming)>=4
            unit.mem_write(addr,bytes(incoming[:4]))
            del incoming[:4]
        else: assert i in (0x34c,0x404),hex(i)
    unit.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,io,None,begin=0xd1100000,end=0xd1100fff)
    def transfer(kind=0xc0,op=0x4a,val=1,idx=0x484d,length=64):
        assert not incoming
        incoming.extend(struct.pack("<BBHHH",kind,op,val,idx,length))
        sent.clear()
        write(0xd1100350,0)
        call(0x2acdc,1)
        n=read(0xd1100350)
        assert not incoming and n<=length and n<=len(sent)
        if n: call(0x2ad0c,0x15)
        assert not read(0x11a2ec)
        return bytes(sent[:n])
    assert transfer(0x80,6,0x0100,0,18)==old[512+0xffd14:512+0xffd14+18]
    label=("Hackmera ID" if link is None else "Hackmera Link").encode("utf-16le")
    assert transfer(0x80,6,0x0302,0x409,255)==bytes([len(label)+2,3])+label
    if link is not None:
        link(transfer)
        assert transfer(0xa1,0xfe,0,0,1)==bytes(1)
        return
    assert transfer(0xa1,0xfe,0,0,1)==bytes(1)
    assert transfer()==expected
    for bad in ((0x40,),(0xc0,0x49),(0xc0,0x4a,0),(0xc0,0x4a,1,1),
                (0xc0,0x4a,1,0x484d,63),(0xc0,0x4a,1,0x484d,65)):
        assert not transfer(*bad)
    assert transfer()==expected
    write(work+65536-64,0)
    assert not transfer()
    assert transfer(0xa1,0xfe,0,0,1)==bytes(1)
    print("PASS  Live USB ID matches the SD check and leaves disk requests intact",mode)
