"""Disposable signed fixtures and switch-level approval after simulated detach."""
import sys
import struct
import json
from pathlib import Path
from unicorn import UC_HOOK_MEM_WRITE
from virtual_usb import checksum


def submit(ep):
    new = Path("build/updates/new.hmx").read_bytes()
    receipt = ep.read(0xc0,0x49,1)
    assert receipt[:4] == b"HMA1" and receipt[22:24] == bytes([0,1])
    ticket = bytes(range(16))
    msg = b"HMUP"+receipt[4:12]+new[8:12]+struct.pack("<I",len(new))+ticket
    msg += checksum(msg)
    assert ep.write(0x40,0x50,1,0,msg)
    for index,start in enumerate(range(0,len(new),496)):
        assert ep.write(0x40,0x51,1,index,ticket+new[start:start+496])
    status = ep.read(0xc0,0x49,1)
    assert status[22]==2 and status[56:60]==checksum(new)
    assert ep.write(0x40,0x52,1,0,msg+checksum(new))


def phone(ep):
    # Same pipe protocol as tests/download.c, with packet boundaries,
    # register access and ARM firmware between the phone and the receiver.
    while setup := sys.stdin.buffer.read(8):
        assert len(setup)==8 and setup[0] in (0x40,0xc0)
        n = int.from_bytes(setup[6:],"little")
        assert n<=512
        data = sys.stdin.buffer.read(n) if setup[0]==0x40 else b""
        reply = ep.transfer(setup,data)
        sys.stdout.buffer.write(bytes([255]) if reply is None else bytes([len(reply)])+reply)
        sys.stdout.buffer.flush()


def approve(cpu, event, ep):
    assert ep.read(0xc0,0x49,1)[22]==3
    raw = json.loads(Path("diagnostics/observed/buttons-9109.json").read_text())
    levels = {mask:(low,high,power) for _,low,high,power,mask in raw["samples"]}
    def fail(*_):
        raise AssertionError("A switch read wrote to a pin")
    for base in (0xc0000000,0xc0020000,0xd0000000):
        cpu.mem_map(base,4096)
        cpu.hook_add(UC_HOOK_MEM_WRITE,fail,None,base,base+4095)

    # Reconstruct the two hardware time bases. Simulate a known key held
    # across disconnect, then use measured press/release timestamps.
    cpu.mem_write(0xc0020060,struct.pack("<I",0xa061))
    origin=0xfffffff0
    assert event(ord("H"),origin)==1
    def switch(mask,ms):
        for addr,value in zip((0xc0000000,0xc0000040,0xd0000068), levels[mask]):
            cpu.mem_write(addr,struct.pack("<I",value))
        cpu.mem_write(0xc0020070,struct.pack("<I",((ms*1125+1)//2)&65535))
        return event(ord("K"),(origin+ms//10)&0xffffffff)

    assert [switch(n,i*30) for i,n in enumerate([8,8,0,0])] == [1,1,1,1]
    samples=raw["samples"]
    for state,mask in enumerate((8,2),1):
        index=next(j for j,s in enumerate(samples) if s[-1]==mask)
        t0,t1=samples[index][0],samples[index+1][0]
        assert switch(mask,t0)==switch(mask,t0+24)==state
        assert switch(0,t1)==state and switch(0,t1+24)==state+1
    assert event(ord("C"),0)==1
