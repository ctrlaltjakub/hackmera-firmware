"""SPI wire model for the warm 80 by 160 display profile."""
import struct
from board_samples import board
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

GPIO=0xc0000000
SPI=0xc0090000
DC=GPIO+0x24
CS=GPIO+0x64

class Panel:
    def __init__(self,cpu,fault=""):
        self.cpu=cpu
        self.fault=fault
        self.wire=[]
        self.selected=False
        self.rx=False
        self.total=0
        self.polls=0
        snapshot=board["snapshots"][-1]
        pins=snapshot["gpio"]
        self.previous={DC:pins[1][1],CS:pins[3][1]}
        if fault=="select": self.previous[CS]&=~0x400
        if fault=="reset": self.previous[DC]&=~0x8
        self.pin=self.previous.copy()
        for base in (GPIO,SPI):
            cpu.mem_map(base,4096)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.io,begin=base,end=base+4095)
        for offset,n in zip((0,4,12,20),snapshot["display"]):
            self.word(SPI+offset,n)
        for bank in (1,3):
            self.word(GPIO+32*bank+16,pins[bank][4])
        for address,n in self.pin.items():
            self.word(address,n)
            self.word(address+4,0 if fault=="input" else pins[1 if address==DC else 3][2])

    def word(self,addr,n):
        self.cpu.mem_write(addr,struct.pack("<I",n))

    def io(self,uc,access,addr,size,value,_):
        assert size==4
        if access==UC_MEM_READ:
            if addr==SPI+12:
                ready=self.rx and self.total!=self.fault
                self.polls+=1
                self.word(addr,int(ready or self.fault=="pending"))
            elif addr==SPI+16:
                assert self.rx and self.selected
                self.rx=False
                self.word(addr,0)
            else:
                assert addr in (DC,CS,DC+4,CS+4,DC+12,CS+12,SPI,SPI+4,SPI+20),hex(addr)
        elif addr==SPI+8:
            assert self.selected and not self.rx and 0<=value<256
            self.rx=True
            self.total+=1
            self.wire[-1][1].append(value)
        else:
            assert addr in (CS,DC),hex(addr)
            assert not (value^self.previous[addr])&~(0x400 if addr==CS else 0x10)
            if addr==CS:
                self.selected=not bool(value&0x400)
                if self.selected:
                    self.wire.append((bool(self.pin[DC]&0x10),bytearray()))
            else:
                assert not self.selected
            self.pin[addr]=value

    def check(self,expected):
        assert self.pin==self.previous and not self.selected
        assert not self.rx
        assert self.wire==[(False,b'\x2a'),(True,bytes((0,24,0,103))),
                           (False,b'\x2b'),(True,bytes((0,0,0,159))),
                           (False,b'\x2c'),(True,expected)]
