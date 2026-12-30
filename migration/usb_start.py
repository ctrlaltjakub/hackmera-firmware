"""Follow cable detection through two standard descriptor requests.

The unmodified reference runs from reset. Only local, previously identified
inputs are accepted by startup.reference. There is no USB host or device IO.
"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import struct
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_PROT_READ, UC_PROT_WRITE
from startup import PROFILES
from shooting import MENU, START
from virtual_card import Guest, blank

USB=0xd1100000
IRQ=53
MEASURED=json.loads(Path("diagnostics/observed/usb-9109.json").read_text())
PHASES=json.loads(Path("diagnostics/observed/usb-attach-9109.json").read_text())
REQUEST,READY=1<<29,1<<30
POWER=MEASURED["idle"]["power"][-1]
MASK=0xd0100030
RESET,SETUP=1,4


class Link:
    """Controller acknowledgements and CPU interrupt deliveries only."""
    def __init__(self,guest):
        self.g=guest
        self.pending={i:0 for i in [0x88,0x400,0x410,0x420]}
        self.wait={}
        self.ack=Counter()
        self.requests=[]
        self.receiving=False
        self.output=bytearray()
        self.lanes=0
        self.clocks=0
        self.indirect=[]
        self.settings={}
        self.readbacks=[]
        self.completed=None
        guest.cpu.mem_map(USB,4096,UC_PROT_READ|UC_PROT_WRITE)
        guest.cpu.hook_add(UC_HOOK_MEM_WRITE|UC_HOOK_MEM_READ,self.io,None,USB,USB+4095)

    def port(self,offset):
        # One possible model for the two observed phases. Software can
        # set a request. Only the controller can indicate completion.
        value=self.g.get(USB+offset)&~READY
        return value|READY if self.completed==offset else value

    def compare_ports(self,stage):
        recorded={int(k,16):int(v,16) for k,v in zip(PHASES["usb_offsets"],PHASES[stage]["usb"])}
        for offset in (0,0x10):
            assert self.port(offset)==recorded[offset]
        for offset in (0x20,0x24):
            assert self.g.get(USB+offset)==recorded[offset]

    def io(self,cpu,kind,address,size,value,_):
        offset=address-USB
        assert size==4 and not offset%4
        if kind==UC_MEM_READ:
            if offset in self.pending:
                self.g.set(address,self.pending[offset])
            elif offset==0x348:
                assert self.requests
                self.g.set(address,self.requests.pop(0))
            elif offset in self.wait:
                self.wait[offset]-=1
                if not self.wait[offset]:
                    self.ack[offset]+=1
                    del self.wait[offset]
                    x=self.g.get(address)
                    if offset==0x80: x&=~0x40000
                    elif offset==0x20:
                        # Keep a byte per indirect index. The earlier model
                        # cleared BUSY but left the read command's zero byte
                        # in DATA even after a different value was written.
                        data=self.g.get(USB+0x24)
                        index=data>>8
                        if x==7:
                            self.settings[index]=data&255
                        else:
                            assert x==5 and not data&255 and index in self.settings
                            result=data|self.settings[index]
                            self.g.set(USB+0x24,result)
                            self.readbacks.append(result)
                        x&=~1
                    else:
                        x&=~REQUEST
                        self.completed=offset
                    self.g.set(address,x)
            if offset in (0,0x10):
                self.g.set(address,self.port(offset))
            return
        if offset in self.pending:
            self.pending[offset]&=~value
        if offset==0x80 and value&0x40000:
            self.clocks+=1
            self.wait[offset]=4
        if offset in (0,0x10) and value&REQUEST and not self.g.get(address)&REQUEST:
            self.completed=None
            self.wait[offset]=4
        if offset==0x20 and value&1:
            assert not self.wait
            self.indirect.append(value&3)
            self.wait[offset]=4
        if self.receiving and offset==0x340:
            assert not self.lanes and value in (1,3,7,15)
            self.lanes=value.bit_count()
        if self.receiving and offset==0x354:
            assert self.lanes
            self.output.extend(struct.pack("<I",value)[:self.lanes])
            self.lanes=0

    def wait_for_reset(self):
        # SD completion timing shifts the provisional USB window. Detect the
        # first ready state instead of advancing past it by a fixed delay.
        g=self.g
        for i in range(500):
            if i:
                g.signal()
            g.advance(1)
            if self.clocks==1 and g.get(USB+0x404)&RESET and not g.get(MASK)&(1<<(64-IRQ)):
                return
        raise AssertionError("Guest did not enable the initial USB reset interrupt")

    def event(self,bit):
        g=self.g
        assert not g.get(MASK)&(1<<(64-IRQ))
        assert not self.pending[0x400] and g.get(USB+0x404)&bit
        for _ in range(12):
            g.signal()
            if g.pending:
                g.pending.appendleft(IRQ)
                break
            g.advance(1)
        else:
            raise AssertionError("Guest did not reach an interruptible point")
        self.pending[0x400]=bit
        g.advance(9)
        assert not self.pending[0x400] and not self.wait

    def request(self,descriptor,length,*,capture=True):
        self.g.set(USB+0x34c,2)
        assert not self.requests
        self.requests.extend([descriptor<<24|0x0680,length<<16])
        self.receiving=capture
        self.output.clear()
        self.event(SETUP)
        self.receiving=False
        assert not self.requests and not self.lanes
        if capture:
            assert len(self.output)==self.g.get(USB+0x350)==length
            assert self.g.get(USB+0x404)&16 and self.g.get(USB+0x34c)&0x109==0x109
            return bytes(self.output)


def replay(number,path,volume,guest_type=Guest):
    g=guest_type(number,path,volume)
    link=Link(g)
    g.set(0xd000005c,0x8c1d)
    g.set(0xd0000010,0xffff)
    _,_,main,root,_,display=PROFILES[number]
    for pc in (main,root,display):
        g.advance(1,6000000,pc)
    g.advance(230,60000,g.ui)
    g.advance(600)
    assert g.states==[START,MENU] and not link.clocks
    g.power=POWER
    link.wait_for_reset()
    assert link.clocks==1 and link.indirect==[3,1]*6
    link.event(RESET)
    # The first contact triggers a change of service. Neither use nor
    # retain any provisional response before the second initialization.
    link.request(1,18,capture=False)
    g.advance(150)
    assert link.clocks==2 and link.indirect==[3,1]*12
    assert len(link.settings)==6 and len(link.readbacks)==12
    assert link.readbacks[:6]==link.readbacks[6:]
    link.compare_ports("before_drive_start")
    link.event(RESET)
    link.compare_ports("drive_session")
    device=link.request(1,18)
    config=link.request(2,32)
    assert link.ack[0x80]==2 and link.ack[0x20]==24 and link.ack[0x10]==2
    assert link.ack[0]==4
    assert (device[0],device[1],device[7])==(18,1,64)
    assert config[4]==1 and config[13:16]==bytes((2,8,6))
    assert hashlib.sha256(device+config).hexdigest()==MEASURED["identification"]["sha256"]
    print(f"PASS  v{number:03} reset to menu, two USB setups, 24 indirect operations, "
          "50 descriptor bytes match one observed SP140A",flush=True)
    return link


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    empty=blank()
    for number in PROFILES:
        variable=f"LEGACY{number}"
        if number==6 and variable not in os.environ: continue
        replay(number,Path(os.environ[variable]),empty)
