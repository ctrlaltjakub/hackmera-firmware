"""Candidate timer pair and interrupt masking for the reset model.
Derive the interrupt period from the actual reload value written by ARM.
The emulator controls wall time. It does not predict execution speed.
"""
import struct
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from board_samples import registers,board,shutter
from virtual_nor import TIMER

VIC=0xd0100000
PLL=0xd000005c
RATE=board['cpu_hz']//256
MASK=1<<(64-57)
READING=registers(board['snapshots'][-1])
CAPTURE=shutter["timer"]
assert CAPTURE["fast_mask"]==15 and CAPTURE["hold"]==0
for (a,x,irq),(b,y,next_irq) in zip(shutter["samples"],shutter["samples"][1:]):
    # Snapshot pairs can straddle a 100 Hz edge. Account for 16-bit wraps.
    assert not (irq|next_irq)&MASK and b>a
    delta=(y-x-(b-a)*(RATE//100)+0x8000)%65536-0x8000
    assert abs(delta)<RATE//100

def word(x):return struct.pack("<I",x)

class TickPort:
    def __init__(self,cpu,flash,fault):
        self.fault=fault
        self.flash=flash
        self.reg={0:0,8:0,0x60:0,0x68:0}
        self.mask={0x30:0,0x54:0,0x38:0,0x34:0}
        self.writes=[]
        self.deadline=None
        self.ack=0
        self.fast_skip=0
        if fault=="timer-occupied":self.reg[0x60]=0x2061
        cpu.mem_write(PLL,word(0 if fault=="selector" else READING[PLL]))
        cpu.mem_map(VIC,4096)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.controller,None,VIC,VIC+4095)

    def controller(self,cpu,access,addr,size,value,_):
        k=addr-VIC
        assert size==4 and k in self.mask
        if access!=UC_MEM_WRITE:
            cpu.mem_write(addr,word(self.mask[k]))
            return
        self.writes.append((addr,value))
        if k==0x38 and value==0:
            assert self.mask[0x30]==0xffffffff^MASK and self.mask[0x34]==15
            assert self.mask[0x54]==0xffffffff
            assert self.deadline is not None
        elif k!=0x38:assert self.mask[0x38]==1
        self.mask[k]=0 if k==0x54 and self.fault=="routing" else value

    def timer(self,cpu,access,addr,size,value,_):
        k=addr-TIMER
        r=self.reg
        assert size==4 and k in (0,8,0x60,0x68,0x70)
        if access!=UC_MEM_WRITE:
            if k==0x70:
                assert r[0x60]&0x2000
                t=self.flash.ticks
                if self.fault!="frozen" and not (self.fault=="freeze-third" and t>=24576):
                    # Skip at most a fraction of a ms while waiting for the
                    # first wrap. Preserve individual ticks for all port tests.
                    self.flash.ticks+=self.fast_skip or (1 if t>=65536 else 89)
                if self.flash.ticks>>16!=t>>16 and self.fault!="no-flag":
                    r[0x60]|=0x8000
                value=self.flash.ticks&65535
            else:
                value=r[k]
            cpu.mem_write(addr,word(value))
            return
        self.writes.append((addr,value))
        if k in (8,0x68):
            assert not r[k-8] and 0<=value<=65535
            r[k]=value
        elif k==0x60 and value==0x8000:
            assert self.mask[0x38] and not r[0] and r[k]==0xa061
            if self.fault!="held-timer": r[k]=0
        elif k==0x60:
            assert self.mask[0x38] and r[0x68]==0 and not r[k] and value==0x2061
            r[k]=value
            self.flash.ticks=0
        elif k==0 and not r[k]:
            assert self.mask[0x38] and value==0x6061 and r[0x60]==READING[TIMER+0x60]
            assert value==CAPTURE["control_a"] and r[8]==CAPTURE["reload_a"]
            assert r[0x60]==CAPTURE["control_d"] and r[0x68]==CAPTURE["reload_d"]
            self.period=65536-r[8]
            assert self.period*100==RATE
            self.deadline=self.flash.ticks+self.period
            r[k]=value
        else:
            assert k==0 and r[k]==value==0xe061
            if self.fault!="sticky":
                r[k]&=~0x8000
                self.ack+=1
    def advance(self):
        assert self.mask[0x38]==0 and self.mask[0x30]&MASK==0
        assert self.reg[0]==0x6061 and self.flash.ticks<=self.deadline
        self.flash.ticks=self.deadline
        self.deadline+=self.period
        if self.fault!="spurious":self.reg[0]|=0x8000
