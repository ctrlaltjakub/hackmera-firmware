"""Two queued transfer descriptors driven by simulated audio peripherals."""
import struct
from board_samples import audio
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_WRITE

DMA=0xd0300000
IRQ=DMA+0x1fc
ROUTE=DMA+0x1f4
MIC=0xc0200014
DAC=0xc00e0004
CACHE=0xff000000
BASE=0x580000
PITCH=1088
SLOTS=8
def word(v):
    return struct.pack('<I',v)

def samples(sequence):
    return struct.pack('<512H',*((i*129+sequence*491+17001)&65535 for i in range(512)))

class Audio:
    def __init__(self,cpu,mode=7,shared=False):
        self.cpu=cpu
        self.mode=mode
        self.hardware={0xc0020080:0xa060,0xc0020088:0xf736,0xd0000070:audio['divider'],
                       MIC-4:audio['input'],DAC-4:0xb80f,DAC+4:0x180}
        self.reg={DMA:0,IRQ:8,ROUTE:0x76543218,DMA+0x1f8:5}
        self.buffers=[]
        self.received=[]
        self.started=False
        self.transfers=0
        self.fault=""
        self.length=0
        self.prepared=set()
        self.regwrites=[]
        self.fence=False
        regions={addr&~4095 for addr in [*self.hardware,DMA]}
        for base in regions:
            cpu.mem_map(base,4096)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.io,None,base,base+4095)
        if not shared:
            cpu.mem_map(CACHE,4096)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.cache,None,CACHE,CACHE+4095)

    def cache(self,cpu,access,addr,size,value,_):
        assert size==4 and addr-CACHE in (0,16,28,32)
        if access!=UC_MEM_WRITE:
            assert addr==CACHE
            return cpu.mem_write(addr,word(self.mode))
        if addr-CACHE==28:
            assert not self.fence and not self.length
            self.length=value
        elif addr-CACHE==16:
            assert value==1 and not self.length
            self.fence=False
        else:
            assert value&0x80000000 and not self.fence and self.length
            at=value&0x7ffffffc
            assert at>=BASE and at+self.length<=BASE+SLOTS*PITCH
            assert (at-BASE)%PITCH==0 and self.length in (PITCH,PITCH*SLOTS)
            assert all(not at<=b<at+self.length for b in self.buffers)
            if value&3==1:
                self.prepared.update(range(at,at+self.length,PITCH))
            else:assert value&3==2 and self.mode==7
            self.length=0
            self.fence=(self.mode&3)==3

    def queue(self):
        r=self.reg
        src,dest,n=r[DMA+4],r[DMA+8],r[DMA+12]
        if self.input:
            assert src==MIC and n==256 and r[ROUTE]==0x7654321f
            addr=dest
        else:
            assert dest==DAC and n==512 and r[ROUTE]==0x7654321a
            addr=src
        assert addr==BASE+32+PITCH*(self.transfers%SLOTS)
        assert not self.fence and addr-32 in self.prepared
        self.prepared.remove(addr-32)
        self.transfers+=1
        self.buffers.append(addr)
        assert len(self.buffers)<=2
        if self.fault=='late':r[IRQ]|=1

    def advance(self,source=None):
        assert self.started and len(self.buffers)==2
        at=self.buffers.pop(0)
        if self.input:
            assert len(source)==1024
            self.cpu.mem_write(at,source)
        else:
            assert source is None
            self.received.append(bytes(self.cpu.mem_read(at,1024)))
        self.reg[IRQ]|=1
        return at

    def io(self,cpu,access,addr,size,value,_):
        assert size==4
        r=self.reg
        if access!=UC_MEM_WRITE:
            if addr in self.hardware:v=self.hardware[addr]
            else:
                v=r[addr]
                if addr==DMA and self.started:
                    v|=2 if self.buffers else 0
                    if len(self.buffers)>1:v|=0x8000
            return cpu.mem_write(addr,word(v))
        assert addr-DMA in [0,4,8,12,16,24,0x1f4,0x1fc]
        self.regwrites.append((addr,value))
        if addr==IRQ:
            assert value==1
            r[IRQ]&=~17
            return
        if addr==ROUTE:
            assert (value^r[ROUTE])&~15==0
        r[addr]=value
        if addr==DMA:
            if value==512:
                self.started=False
                self.buffers.clear()
                self.transfers=0
            else:
                assert value in (0x554d,0x698d) and not self.started
                assert not r[DMA+16] and not r[DMA+24]
                self.input=value==0x698d
                self.started=True
                self.queue()
        if addr==DMA+12 and self.started:self.queue()
