"""Read the application banks and photo slots using only ARM register I/O."""
import os,struct,subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from virtual_nor import Flash

binary=Path("build/nor.code").read_bytes()
symbols=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/nor.elf"],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(" T exercise_arm")),16)
packages=Path("build/updates")
data=bytearray(b"\xff")*(2*1024*1024)
data[0x1200:0x1600]=bytes(range(256))*4
data[-1]=0x57
dest=0x500000
key=0x400000

def test(number=0,fail="",expected=3):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,binary)
    cpu.mem_write(key,(packages/"test.pub").read_bytes())
    cpu.mem_write(dest,b"\xaa"*8192)
    flash=Flash(cpu,data,fail)
    cpu.reg_write(UC_ARM_REG_R0,number)
    cpu.reg_write(UC_ARM_REG_R1,key)
    cpu.reg_write(UC_ARM_REG_R2,dest)
    cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
    cpu.reg_write(UC_ARM_REG_SP,0x7e0000)
    cpu.emu_start(entry,0x7ff000,timeout=20000000,count=320000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    result=cpu.reg_read(UC_ARM_REG_R0)
    assert result==expected,(number,fail,hex(result),expected)
    if number==1:assert not flash.accesses
    if fail=="early":assert not flash.stale
    if fail=="wrap":assert flash.ticks>=65536
    if fail=="gated":assert not flash.ops
    if not expected:assert not flash.pages
    out=cpu.mem_read(dest,8192)
    if expected in (2,3):
        assert flash.pages==[0x1200,0x1300,0x1400,0x1fff00][:2 if expected==2 else 4]
        assert out[0]==out[521]==0xaa
        if expected==2:assert out[1:520]==bytes(519)
        else:assert out[1:520]==data[0x12f9:0x1500] and out[520]==0x57
    if number==3:
        assert all(0x40000<=addr<0x140000 for addr in flash.pages)
        if expected>=10:
            body=(packages/("new.hmx" if expected==12 else "old.hmx")).read_bytes()[256:]
            assert out[:len(body)]==body
    if number==4:
        assert all(addr>=0x180000 for addr in flash.pages)
        for i in range(2):assert out[i*1000:i*1000+516]==pictures[i]

test()
test(1,expected=0)
test(fail="early")
test(fail="wrap")
for fault in ("gated","stopped","unfinished","extra data"):
    test(fail=fault,expected=0)
for problem in ("absent","idle","empty","chip busy","busy later","armed","other","float","grounded","changed","density"):
    test(fail=problem,expected=0)
test(fail="protected")
test(fail="mid-read",expected=2)

def bank(base,file,markers):
    package=(packages/file).read_bytes()
    data[base:base+256]=package[:256]
    data[base+4096:base+4096+len(package)-256]=package[256:]
    for i,tag in enumerate([b"HMPR",b"HMTR",b"HMOK"][:markers],1):
        offset=base+i*256
        data[offset:offset+72]=tag+package[8:12]+package[128:192]

bank(0x40000,"old.hmx",3)
bank(0xc0000,"new.hmx",1)
test(3,expected=11) # trial needs a durable marker and power
bank(0xc0000,"new.hmx",3)
test(3,expected=12)
data[0xc1500]^=4
test(3,expected=11)
data[0x40114]^=4
test(3,expected=7)

def fingerprint(b):
    h=2166136261
    for v in b:h=((h^v)*16777619)&0xffffffff
    return h

pictures=[]
for i in range(2):
    jpeg=b"\xff\xd8"+bytes([41+i])*512+b"\xff\xd9"
    p=0x180000+0x40000*i
    head=struct.pack("<4sIII",b"HMP1",i+4,len(jpeg),fingerprint(jpeg))
    data[p:p+21]=head+struct.pack("<IB",fingerprint(head),0)
    data[p+256:p+256+len(jpeg)]=jpeg
    pictures.append(jpeg)
test(4,expected=6)
print("PASS  ARM serial flash reads, stalls, identification, signed bank selection, isolated internal photos")
