"""Check the first write of v008's normal card update using a virtual chip.

No USB access, physical media, private chip bytes or generated files. The
firmware runs only in Unicorn. The file, allocator, UI and flash are virtual.
Addresses come from the attributed Charmera EX table in hybrid/firmware.
"""
from pathlib import Path
import struct
import os
import sys
import hashlib
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC

sys.path.insert(0,str(Path.cwd()/"hybrid/firmware/tools"))
from fwaddrs import BUILDS

DIGEST="5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f"
LENGTH=0x169000

def program(stock):
    out=bytearray(stock)
    loader=Path("build/hybrid/loader.arm").read_bytes()
    assert len(loader)==172
    out[0x21824:0x218d0]=loader
    out[0x218d0:0x218dc]=b'202612250101'
    struct.pack_into('<I',out,0x1fae8,0xe1a00000)
    assert hashlib.sha256(out).hexdigest()=="57dd14bd4079f974118792096fbe1ea25c9657bd52500e7acde16f2cc00ea637"
    return bytes(out)

def check(before,after):
    assert len(before)==len(after)==LENGTH
    a=BUILDS['v008']['addr']
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0,0x800000)
    for page in (0xc0000000,0xd0000000,0xd0800000):
        cpu.mem_map(page,0x100000)
    original=before.ljust(0x170000,b'\xff')+bytes([0xa3])*65536+bytes([0x6d])*0x80000
    chip=bytearray(original)
    cpu.mem_write(0,original[512:0x1b0200])
    name=b'JH_5408'+after[0x218d0:0x218dc]+b'_%08X.bin'%sum(after)
    cpu.mem_write(a['DIRENT']+18,name+b'\0')
    offset=0
    heap=0x400000
    hits=[]
    seen=set()
    files=[]
    services=['OPEN','CLOSE','FSTAT','READ','LSEEK','WRITE','MALLOC','FREE','FLASH_READ',
              'FLASH_ERASE64K','FLASH_PROGRAM','UPD_FINISHED','LED','DELAY','CHDIR','TICKS']
    services.extend(f'UPD_NOP_{n}' for n in range(1,7))
    def call(m,pc,n,op):
        nonlocal offset,heap
        x,y,z=[m.reg_read(UC_ARM_REG_R0+i) for i in range(3)]
        result=0
        if op=='OPEN':
            path=bytes(m.mem_read(x,64)).split(b'\0')[0]
            assert path.endswith(name) and y==0,(path,y)
            files.append(path)
            result=7
        elif op=='FSTAT':
            m.mem_write(y+4,struct.pack('<I',len(after)))
        elif op=='READ':
            data=after[offset:offset+z]
            result=len(data)
            if result:m.mem_write(y,data)
            offset+=result
        elif op=='WRITE':
            raise AssertionError('unexpected SD export')
        elif op=='LSEEK':
            offset=result=y
        elif op=='MALLOC':
            result=heap
            heap+=(x+31)&~31
            assert heap<0x700000
        elif op=='FLASH_ERASE64K':
            block=x&~0xffff
            assert block<=0x170000
            chip[block:block+65536]=b'\xff'*65536
            hits.append((op,block))
        elif op=='FLASH_PROGRAM':
            assert x%256==0 and x<LENGTH
            assert chip[x:x+256]==bytes([255])*256
            chip[x:x+256]=m.mem_read(y,256)
            seen.add(x)
            hits.append((op,x))
        elif op=='FLASH_READ':
            assert x in seen,('read before programming',hex(x))
            m.mem_write(y,bytes(chip[x:x+256]))
            hits.append((op,x))
        elif op=='UPD_FINISHED':
            m.emu_stop()
            return
        m.reg_write(UC_ARM_REG_R0,result)
        m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    for op in services:
        cpu.hook_add(UC_HOOK_CODE,call,op,a[op],a[op])
    cpu.reg_write(UC_ARM_REG_SP,0x780000)
    cpu.reg_write(UC_ARM_REG_LR,0x790000)
    cpu.emu_start(a['UPGRADE'],0x790000,count=200000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==a['UPD_FINISHED'] and files
    assert hits[0]==('FLASH_ERASE64K',0) and hits[-1]==('FLASH_ERASE64K',0x170000)
    assert chip[:LENGTH]==after and chip[LENGTH:0x180000]==b'\xff'*(0x180000-LENGTH)
    assert chip[0x180000:]==original[0x180000:]
    print('PASS',name.decode(),'first chip call erases block zero,',len(seen),'program pages,',
          sum(k=='FLASH_READ' for k,_ in hits),'verification reads, settings cleared, media retained')

if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions")
    stock=Path(os.environ["LEGACY8"]).read_bytes()
    assert hashlib.sha256(stock).hexdigest()==DIGEST
    modified=program(stock)
    check(stock,modified)
    check(modified,stock)
