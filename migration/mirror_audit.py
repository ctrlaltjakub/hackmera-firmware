"""Small synthetic ARM fault lab. Never issues USB or external device operations."""
import os
from pathlib import Path
import struct
import sys
from hashlib import sha256
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0

sys.path.insert(0, "hybrid/tests")
from camera import Camera

CFG = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
CACHE, VOLUME, BLOCKS = 0x151620, 0x1a89fc, 0x151700
FIRST, SECOND, ROOT, SPAN = 9670, 17123, 24576, 7453
P0, LAST, OTHER = FIRST & ~63, SECOND & ~63, 9984
PAGE, SIZE, M = 64, 512, 0x0fffffff
CALL = 0xe0454
READ, WRITE = 0x26d10, 0x26f70
KIT = Path(os.environ.get("TEST_KIT", "build/hybrid"))
ORIG = Path(os.environ["LEGACY8"]).read_bytes()
assert sha256(ORIG).hexdigest() == "5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f"


def u32(v):
    return struct.pack('<I',v)


def put(buf, offset, v):
    buf[offset*4:offset*4+4] = u32(v)


class Sim(Camera):
    def __init__(self, deny=False):
        stock = bytearray(ORIG)
        stock[0x21824:0x218d0] = (KIT/'loader.arm').read_bytes()
        files = {'HACK.BIN':(KIT/'v008.arm').read_bytes(), 'HACKMERA.DAT':CFG}
        super().__init__('v008',bytes(stock),files,symbol_file=KIT/'v008.map')
        self.deny = deny
        self.denied = False
        self.faults = {}
        self.reads, self.writes = [], []
        self.disk = {}
        self.stub(READ, 'READ_SD')
        self.stub(WRITE,'WRITE_SD')
        assert self.run(0x21624)==0
        self.hooked = self.get(CALL) != 0x1bfd1ac5
        assert self.run('hm_mounted') == 1
        for off, v in [(12,2),(16,FIRST),(36,0),(48,ROOT),(52,953856),(56,SPAN),(72,0)]:
            self.put(VOLUME+off,v)
        for off, v in [(20,SPAN),(32,FIRST),(36,SECOND)]:
            self.put(CACHE+off,v)
        self.mu.mem_write(CACHE+3,bytes([1,32]))
        self.disk[FIRST]=self.disk[SECOND]=struct.pack('<III',M-7,M,M).ljust(SIZE,b'\0')

    def at(self, lba):
        return self.disk.get(lba,bytes(SIZE))

    def region(self, lba, n):
        return b''.join(self.at(i) for i in range(lba,lba+n))

    def stats(self):
        return struct.unpack('<16I',self.mu.mem_read(self.symbols['mirrors'],64))[3:15]

    def trap(self, m, pc, length, data):
        _, block, addr, n = [self.reg(i) for i in range(4)]
        if pc == self.fw['MALLOC'] and self.reg(0) == 33824 and self.deny:
            self.denied=True
        elif pc == READ:
            self.reads.append((block,n))
            b = self.region(block, n)
            key = (block,n)
            amount = self.faults.pop(key,len(b))
            if amount:
                m.mem_write(addr,b[:amount])
        elif pc == WRITE:
            self.writes.append((block,n))
            for i in range(n):
                self.disk[block+i] = bytes(m.mem_read(addr+SIZE*i,SIZE))
        else:
            return super().trap(m,pc,length,data)
        m.reg_write(UC_ARM_REG_R0,0)
        m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))

    def fill(self,base,slot=0):
        pos = CACHE+40+16*slot
        addr = BLOCKS+slot*PAGE*SIZE
        self.put(pos,base)
        self.put(pos+4,addr)
        self.mu.mem_write(pos+13,b'\x01')
        self.mu.mem_write(addr,self.region(base,PAGE))
        return addr

    def flush(self,base,addr):
        method = 'mirror_gate' if self.hooked else WRITE
        assert self.run(method,0,base,addr,PAGE) == 0

    def set(self,addr,base,lba,i,v):
        self.put(addr+(lba-base)*SIZE+i*4,v)


def updates(c, addr):
    for i in range(128):
        c.set(addr,P0,FIRST+1,i,129+i)
    for entry in (1396,1833):
        c.set(addr,P0,FIRST+entry//128,entry%128,0)


def seed(c):
    for entry in (1396,1833):
        for start in (FIRST,SECOND):
            offset = start+entry//128
            b = bytearray(c.at(offset))
            put(b,entry%128,M)
            c.disk[offset] = bytes(b)


def divergence(c):
    return [i for i in range(58) if c.at(FIRST+i)!=c.at(SECOND+i)]


def noncontiguous():
    c=Sim()
    seed(c)
    last=c.fill(LAST,1)
    first=c.fill(P0)
    updates(c,first)
    c.flush(P0,first)
    assert c.writes == [(FIRST,58), (SECOND+1,1), (SECOND+10,1), (SECOND+14,1)]
    assert not divergence(c) and c.stats()[:5] == (1,1,1,3,3)
    prefix = c.region(SECOND,29)
    c.set(last,LAST,SECOND-1,1,M)
    c.flush(LAST,last)
    assert c.writes[-2:] == [(LAST,35),(ROOT-1,1)]
    assert c.region(SECOND,29)==prefix and not divergence(c)
    assert c.stats()[:5]==(1,2,2,4,4)
    for slot in range(10):
        addr=c.fill(OTHER,slot)
        c.set(addr,OTHER,OTHER+37,8,slot+321)
        c.flush(OTHER,addr)
    assert c.stats()[:5]==(1,12,12,14,14)
    print('PASS  130 changes across sectors 1, 10 and 14, stale tail prefix, reuse in all ten cache slots')


def stale(deny=False, invalidate=False):
    c=Sim(deny=deny)
    assert c.denied==deny
    a=c.fill(LAST,1)
    if deny:
        c.disk[SECOND+1]=c.disk[FIRST+1]=b'v'*SIZE
    else:
        first=c.fill(P0)
        c.set(first,P0,FIRST+1,1,123)
        c.flush(P0,first)
    prefix=c.region(SECOND,29)
    assert c.mu.mem_read(a+35*SIZE,29*SIZE) != prefix
    if invalidate:
        c.mu.mem_write(CACHE+40+16+13,b'\0')
    c.set(a,LAST,SECOND-1,1,M)
    c.flush(LAST,a)
    return c, c.region(SECOND,29) == prefix


def hidden():
    # A short read only replaces the first word of the compare buffer.
    c=Sim()
    a=c.fill(P0)
    c.disk[SECOND+10]=bytes(124*4)+u32(M)+bytes(12)
    c.set(a,P0,FIRST+10,1,258)
    c.faults[(SECOND+10,1)]=4
    c.flush(P0,a)
    return c, c.at(SECOND+10)[496:500] == u32(M)


def reuse():
    # First flush stores a preimage. A second read claims success without
    # supplying the sector at offset 10. Only FAT2 still has the old word.
    c=Sim()
    seed(c)
    a=c.fill(P0)
    c.set(a,P0,FIRST+10,1396%128,0)
    c.flush(P0,a)
    assert c.at(FIRST+10) == c.at(SECOND+10) == bytes(SIZE)
    # The next pre-read completes too early, leaving the first call's
    # old page in scratch. The old allocation is created again.
    c.set(a,P0,FIRST+10,1396%128,M)
    c.set(a,P0,FIRST+1,0,129)
    c.faults[(FIRST,58)]=10*SIZE
    c.flush(P0,a)
    return c, c.stats()[0]==3 and c.stats()[6]>0


def stale_primary():
    # Force an illegal concurrent flush while native USB storage owns
    # the card. The ordinary handoff is tested by usb_ownership.py.
    c=Sim()
    a=c.fill(P0)
    c.put(0x11fb28,1)
    c.disk[FIRST+10]=c.disk[SECOND+10]=u32(M)+bytes(SIZE-4)
    c.set(a,P0,FIRST+1,0,129)
    assert c.run('mirror_gate',0,P0,a,PAGE)!=0
    return c, not c.writes and c.at(SECOND+10)[:4] == u32(M) and not divergence(c)


def test():
    noncontiguous()
    for name, run in [('denied allocation',lambda:stale(deny=True)), ('invalid slot',lambda:stale(invalidate=True)),
                      ('short secondary read',hidden), ('old preimage reuse',reuse), ('host writes behind cache',stale_primary)]:
        c,ok=run()
        assert ok, (name,c.stats(),c.writes,divergence(c))
        print('PASS' if ok else 'FAIL',name,'stats',c.stats(),'writes',c.writes,'diff',divergence(c))


if __name__ == '__main__':
    test()
