"""Model of the observed single-lane polled flash reads.
Only three non-modifying commands exist in this test peripheral.
"""
import struct
from board_samples import board

sample=board["snapshots"][-1]
id_code=int(board["flash_trials"][0]["replies"][1][2],16)
assert id_code==0x856015
assert [x[-1] for x in board["early"]]==["zero","zero","856015","856015","856015"]
TIMER=0xc0020000
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE

BASE=0xc0010000

class Flash:
    def __init__(self,cpu,image,fail=""):
        self.cpu=cpu
        self.image=image
        self.fail=fail
        self.accesses=0
        self.ops=[]
        self.pages=[]
        self.pending=b""
        self.word_due=False
        self.stall=False
        self.wait=0
        cpu.mem_map(BASE,4096)
        for off, value in zip([0,4,8,44],sample["flash"]):
            self.set(off,value)
        self.ticks=65532 if fail=="wrap" else sample["timer"]
        self.command_time=self.pop_time=self.ticks
        self.stale=0
        cpu.mem_map(TIMER,4096)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.timer,None,TIMER,TIMER+4095)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.io,None,BASE,BASE+4095)

    def timer(self,cpu,access,addr,size,value,ctx):
        assert access!=UC_MEM_WRITE and size==4 and addr-TIMER in (0x60,0x70)
        self.accesses+=1
        if addr==TIMER+0x60:
            value=0 if self.fail=="gated" else sample["timer_control"]
        else:
            if self.fail!="stopped": self.ticks+=1
            value=self.ticks&65535
        cpu.mem_write(addr,struct.pack("<I",value))

    def set(self,index,value):
        self.cpu.mem_write(BASE+index,struct.pack("<I",value))

    def get(self,index):
        return struct.unpack("<I",self.cpu.mem_read(BASE+index,4))[0]

    def submit(self,command):
        op=command&255
        assert op in (3,5,0x9f),hex(op)
        assert not self.pending and not self.word_due
        assert self.get(28)==self.get(48)==0
        assert not self.get(44)&0xff00
        assert self.get(0)&0x5fc==0x100
        assert command&0x2300==0
        self.ops.append(op)
        self.command_time=self.ticks
        address=self.get(12)|(self.get(16)<<16)
        n=self.get(32)
        if op==3:
            assert self.get(8)&0x7fff==0x4000
            assert address%256==0 and n==256 and address+n<=len(self.image)
            self.pages.append(address)
            self.pending=bytes(self.image[address:address+n])
            self.stall=self.fail=="mid-read" and len(self.pages)==2
        else:
            assert self.get(8)&0x7fff==0x5000 and n==4 and not address
            if op==5:
                flags={"chip busy":1,"armed":2,"protected":0x3c}.get(self.fail,0)
                if self.fail=="busy later" and self.ops.count(5)>1: flags=1
                self.pending=bytes([flags])*4
            else:
                code={"other":0x852015,"float":0xffffff,"grounded":0,"density":0x856016}.get(self.fail,id_code)
                if self.fail=="changed" and self.ops.count(op)==2: code=0x856014
                self.pending=code.to_bytes(3,"big")+bytes([code>>16])
        self.wait=3

    def io(self,cpu,access,addr,size,value,ctx):
        self.accesses+=1
        i=addr-BASE
        assert size==4 and not i%4
        if access==UC_MEM_WRITE:
            assert i in (0,4,8,12,16,24,28,32,44,48),hex(i)
            if i==4: self.submit(value)
            if i==24:
                assert value==0 and self.pending and not self.word_due and not self.wait
                self.word_due=True
                self.pop_time=self.ticks
            return
        assert i in (0,4,8,24,44),hex(i)
        if i==0:
            reg=(self.get(0)&~0x4000)|1
            if self.fail=="absent": reg=0xffffffff
            elif self.fail=="idle":reg&=~1
            elif self.wait or self.stall or (self.fail=="empty" and self.pending):
                if self.wait==3:reg&=~1
                else:reg|=0x4000
                if self.wait:self.wait-=1
            elif self.ops and not self.pending:
                reg=0x6101
                if self.fail=="unfinished":reg=0x100
                if self.fail=="extra data":reg&=~0x4000
            self.set(i,reg)
        elif i==24:
            assert self.word_due and self.pending
            self.word_due=False
            result=self.pending[:4]
            # Replay the early status/ID crossover on back-to-back reads.
            # Synthetic settle threshold, not a measured minimum delay.
            if (self.fail=="early" and len(self.ops)<=5 and
                    (self.ticks-self.command_time<5 or self.ticks-self.pop_time<2)):
                op,_,_,reply=board["early"][len(self.ops)-1]
                assert self.ops[-1]==op
                result=bytes(4) if reply=="zero" else bytes.fromhex(reply+"85")
                self.stale+=1
            cpu.mem_write(addr,result)
            self.pending=self.pending[4:]
            if self.pending:self.wait=1
