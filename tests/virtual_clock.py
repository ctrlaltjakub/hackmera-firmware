"""An emulated GP clock with selectable I/O faults."""
import struct
from datetime import datetime
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

def counter(time):
    return int((time-datetime(2025,1,1)).total_seconds())<<15


def connect(cpu,mode=0):
    base=0xc0050000
    cpu.mem_map(base,4096)
    ticks=counter(datetime(2026,2,17,3,43,42))+0x12fa
    snapshot=ticks.to_bytes(6,"little")
    offered=bytearray(6)
    events=[]
    reg=address=data=reply=busy=0
    sampled=0
    def io(uc,access,addr,size,value,_):
        nonlocal snapshot,sampled,reg,address,data,reply,busy
        assert size==4
        reg=addr-base
        if access==UC_MEM_READ:
            assert reg in (16,20)
            answer=reply if reg==20 else int(mode!=1)
            uc.mem_write(addr,struct.pack("<I",answer))
        elif reg==4: address=value
        elif reg==8: data=value
        elif reg==12:
            if value==2:
                if address==0:
                    reply=16 if (busy or mode==2) else 0
                    busy=max(busy-1,0)
                else:
                    assert 0x30<=address<=0x35
                    reply=snapshot[address-0x30]
                    if mode==5 and address==0x33 and not sampled:
                        reply^=1
                        sampled=1
            else:
                assert value==1 and not busy and 0x10<=address<=0x15
                events.append(address)
                offered[address-0x10]=data
                busy=1
                if address==0x15 and mode!=4: snapshot=bytes(offered)
        else: raise AssertionError(reg)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,io,begin=base,end=base+4095)
    return events,offered
