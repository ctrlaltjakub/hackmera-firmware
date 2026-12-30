"""A parked, active input stream for one lab board. All writes stay in the model."""
import struct
from board_samples import preview
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE

BASE=0xd0800000
CACHE=0xff000000
START=0x600000
LO=START-65536
LENGTH=1600*720
EXTENT=1600*728
HI=START+EXTENT+65536
PARK=0xf8500000
STATUS=0x164
AT_REST={
    0x18:0x8040,0xd0:0x1d3,0x180:0x3001e0,0x194:0x8f,
    0x228:0xa0,0x300:PARK,0x308:PARK,0x310:PARK,0x314:0,0x318:0,0x324:0,
    **{int(k,16):v for k,v in preview['registers'].items()}
}

def word(n):
    return struct.pack("<I",n)


class Receiver:
    def __init__(self,cpu,source,fault="",control=7):
        assert len(source)==LENGTH
        self.cpu=cpu
        self.source=source
        self.fault=fault
        self.control=control
        self.steps=0
        self.reads=0
        self.config=dict(AT_REST)
        self.writes=[]
        self.operations=[]
        self.produced=0
        self.pending=0x13  # two unrelated events and one stale end of frame
        self.lines=0
        self.cache_command=0
        self.fence=False
        if fault=="crop-off": self.config[0xd8]=0
        if fault=="off-centre": self.config[0xdc]+=1
        if fault=="short-crop": self.config[0xe0]-=2
        if fault=="different-height": self.config[0xe8]-=2
        if fault=="format-pending": self.config[0x240]=0xc020
        if fault=="control-pending": self.config[0x600]=0x110
        if fault=="occupied": self.config[0x308]=0x123400
        if fault=="unarmed": self.config[0x158]=1
        if fault=="wrong-shape": self.config[0x304]=0x2d0500
        for address,callback in [(BASE,self.image),(CACHE,self.cache)]:
            cpu.mem_map(address,4096)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,callback,None,address,address+4095)

    def cache(self,cpu,access,addr,size,value,unused):
        k=addr-CACHE
        assert size==4
        if access!=UC_MEM_WRITE:
            assert k==0
            cpu.mem_write(addr,word(self.control))
            return
        assert k in (16,28,32)
        if k==28:
            assert value==HI-LO and not self.fence
            self.lines=value
        elif k==32:
            assert self.lines==HI-LO and value&~0x80000003==LO
            self.lines=0
            op=value&3
            assert op in (1,2)
            if op==2: assert self.control==7 and self.config[0x310]==PARK
            if op==1 and self.control==7:
                assert self.cache_command, 'Missing writeback before first invalidation'
            self.cache_command=op
            self.fence=(self.control&3)==3
            self.operations.append(op)
        else:
            assert value==1 and self.control&3==3
            self.fence=False

    def edge(self):
        self.steps+=1
        r=self.config
        if self.fault in ("halted","clock") or (self.fault=="loss" and self.steps>=3):
            return
        self.pending|=16
        if self.fault=="crop-changed" and self.steps==2:
            r[0xdc]=159
        if self.fault=="race" and self.steps==2:
            r[0x230]=1
        if self.fault=="wrong-destination" and self.steps==2:
            r[0x310]=0x200000
        if self.fault=="cache-change" and self.steps==3:
            self.control=1
        if self.fault=="overflow" and self.steps==3:
            self.pending|=8
        if self.fault=="late" and self.steps==5:
            self.cpu.mem_write(START+6,b"\x77\x13")
        if r[0x240]==0xc301:
            assert self.cache_command==1 and not self.fence
            assert r[0x310]==START and r[0x314]==0x2d8320 and not r[0x318]
            assert r[0x230]==0x8f0 and r[0x208]==0x1500 and r[0x180]==0x300180
            assert not r[0x194] and r[0xd0]==0x53
            if self.fault!="empty":
                buf=self.source
                if self.fault=="truncated": buf=buf[:-1600]
                if self.fault=="gap":
                    buf=buf[:32000]+bytes(self.cpu.mem_read(START+32000,16))+buf[32016:]
                self.cpu.mem_write(START,buf)
                self.cpu.mem_write(START+LENGTH,b"\xed"*(EXTENT-LENGTH))
                self.produced+=1
            if self.fault=="before": self.cpu.mem_write(START-4,word(0))
            if self.fault=="after": self.cpu.mem_write(START+EXTENT,word(0))

    def image(self,cpu,access,addr,size,value,unused):
        k=addr-BASE
        assert k in AT_REST or k==STATUS,(hex(k),hex(value))
        assert size==4
        if access==UC_MEM_WRITE:
            self.writes.append((k,value))
            assert k in (STATUS,0x314,0x310,0x208,0x230,0x240,0x180,0x194,0xd0)
            if k==STATUS:
                assert value==16
                self.pending&=~value
                self.reads=0
            else:
                if k==0x310:
                    assert value in (PARK,START)
                    if value==START:
                        assert self.config[k]==PARK and self.config[0x314]==0x2d8320
                        assert self.cache_command==1 and not self.fence
                self.config[k]=value
            return
        if k==STATUS:
            self.reads+=1
            if self.reads%3==0 and not self.pending&16:
                self.edge()
            cpu.mem_write(addr,word(self.pending))
        else:
            cpu.mem_write(addr,word(self.config[k]))
