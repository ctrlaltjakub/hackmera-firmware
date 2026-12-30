"""Interruption model for replacing only an already installed lab trial.

This accepts synthetic fragments in RAM. It has no firmware image, chip
transport, command encoder, output file or install operation. The tested
device must already have the returning entry with an EHM2 gate.
"""
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_WRITE
from unicorn.arm_const import UC_ARM_REG_PC
from bundle_arm import examples, first, early, pack
from report import fingerprint

PAGE,UNIT=256,4096
TOTAL=17*UNIT
ARMED=b"EHM2"
CHECK=0xe00
BODY=0x2200
LAST=TOTAL-UNIT
# Unit 1 contains a continuation workspace. Leave it and all memory
# outside this interval alone. The code check lives in a separate unit.
EDITABLE={0,*range(2,10)}
ENTRY=Path("build/rescue-first.code").read_bytes()
assert first==ENTRY and len(first)==132 and first.count(ARMED)==1


def layout(image,guard):
    assert len(guard)<=512 and len(image)<=32768-512 and len(image)%8==0
    assert guard[-4:]==pack(fingerprint(image))
    result=bytearray(TOTAL)
    result[CHECK:CHECK+len(guard)]=guard
    result[BODY:BODY+len(image)]=image
    result[-4:]=ARMED
    return bytes(result)


def route(tag, power=0x21):
    """Run the actual 132 bytes. The entire middle region, including
    the gate, is unmapped. A branch into it can only stop at the guard."""
    u=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    u.mem_map(0,UNIT,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_write(60,ENTRY)
    for page in [early.SYS,0xff000000,0xd0100000,0xd0300000,0xd0500000,0xd0702000]:
        u.mem_map(page,UNIT,UC_PROT_READ|UC_PROT_WRITE)
    u.mem_write(early.SYS+0x68,pack(power))
    u.mem_map(early.TAG&~4095,UNIT,UC_PROT_READ)
    u.mem_write(early.TAG,tag)
    stop=early.GATE if power==0x21 and tag==ARMED else 0xc0
    u.emu_start(60,stop,count=64)
    assert u.reg_read(UC_ARM_REG_PC)==stop
    return stop


def transfers(old,new):
    assert len(old)==len(new)==TOTAL and old[-4:]==new[-4:]==ARMED
    assert old[LAST:-4]==new[LAST:-4]==bytes(UNIT-4)
    changed={i for i in range(TOTAL//UNIT) if old[i*UNIT:i*UNIT+UNIT]!=new[i*UNIT:i*UNIT+UNIT]}
    assert 0 in changed and changed<=EDITABLE
    # Invalidate first. The first readback must cover the surrounding
    # region too, to distinguish a 4 KiB erase from an aliased 64 KiB one.
    yield LAST,b"\xff"*UNIT
    for i in sorted(changed,reverse=True):
        at=i*UNIT
        yield at,b"\xff"*UNIT
        for n in range(at,at+UNIT,PAGE):
            yield n,new[n:n+PAGE]
    for n in range(LAST,TOTAL,PAGE):
        yield n,new[n:n+PAGE]


def classify(old,new,current):
    if current[-4:]!=ARMED:
        return "skip"
    # The activation unit only contains padding, an unused part of the
    # returning stack and a tag. Neither body verifies or executes padding.
    if current[:LAST]==old[:LAST]:
        return "before"
    assert current[:LAST]==new[:LAST], "An incomplete trial became reachable"
    return "after"


class Review:
    """Simulation of a confirm-before-next policy. No hardware callback.

    The initial comparison and every subsequent comparison cover the
    complete laboratory area. On any fault this instance is spent. The
    plan cannot advance by replaying the previous successful response.
    """
    def __init__(self,old,new):
        self.target=new
        self.expected=old
        self.pending=iter(transfers(old,new))
        self.seen=0
        self.finished=False
        self.stop=False

    def observe(self,sequence,first,second,*,ready=True,power=True):
        if self.stop or self.finished:
            return None
        self.stop=True
        if not ready or not power or sequence!=self.seen or first!=self.expected or second!=first:
            return None
        op=next(self.pending,None)
        if op is None:
            self.finished=self.expected==self.target
            return None
        address,data=op
        if address==TOTAL-PAGE:
            if self.expected!=self.target[:-PAGE]+b"\xff"*PAGE:
                return None
        elif address!=LAST and self.expected[-4:]!=b"\xff"*4:
            return None
        self.expected=self.expected[:address]+data+self.expected[address+len(data):]
        self.seen+=1
        self.stop=False
        return op


def refusals(old,new):
    from copy import copy
    # Snapshots end immediately before an observation. An interrupted or
    # failed compare must never issue a further simulated command.
    check=Review(old,new)
    total=0
    region=old
    sequence=0
    last=None
    while True:
        def refuse(a,b,number=sequence,**kwargs):
            nonlocal total
            probe=copy(check)
            assert probe.observe(number,a,b,**kwargs) is None
            assert probe.stop and not probe.finished and probe.seen==sequence
            assert probe.observe(sequence,region,region) is None and not probe.finished
            total+=1
        # Both observations must agree with the intended data. Include a
        # failure outside the last addressed part but inside the lab area.
        for pos in [CHECK,UNIT+3,BODY,TOTAL-1]:
            bad=region[:pos]+bytes([region[pos]^1])+region[pos+1:]
            refuse(region,bad)
            refuse(bad,region)
            refuse(bad,bad)
        refuse(region[:-1],region)
        refuse(region,None)
        refuse(region,region,ready=False)
        refuse(region,region,power=False)
        refuse(region,region,sequence+1)
        if last is not None:
            refuse(last,last,sequence-1)
            if last!=region:
                refuse(last,last)
        if sequence==1:
            wrong=old[:UNIT]+b"\xff"*(TOTAL-UNIT)
            assert classify(old,new,wrong)=="skip"
            refuse(wrong,wrong)
        step=check.observe(sequence,region,region)
        if step is None: break
        at,data=step
        last=region
        region=region[:at]+data+region[at+len(data):]
        sequence+=1
    assert check.finished and region==new and sequence==len(list(transfers(old,new)))
    assert check.observe(sequence,new,new) is None
    return total


def prove(old,new,observe=None):
    state=bytearray(old)
    outcomes=dict(before=0,skip=0,after=0)
    operations=0
    for address,data in transfers(old,new):
        previous=bytes(state)
        erase=len(data)==UNIT
        assert address%len(data)==0 and len(data) in (UNIT,PAGE)
        if not erase: assert previous[address:address+PAGE]==b"\xff"*PAGE
        if address==TOTAL-PAGE:
            assert previous[:address]==new[:address] and previous[address:]==b"\xff"*PAGE
        result=previous[:address]+data+previous[address+len(data):]
        # Reconstruct the changed prefix one byte at a time. Exercise
        # every byte boundary, including the identical end points of
        # consecutive commands. The predicate also holds for arbitrary
        # bit patterns within a single changed unit. While the gate or
        # body can be incomplete, their disjoint marker stays erased.
        if address<LAST:
            assert previous[-4:]==result[-4:]==b"\xff"*4
        else:
            assert previous[:LAST]==result[:LAST]
        outcomes[classify(old,new,state)]+=1
        for offset,byte in enumerate(data):
            state[address+offset]=byte
            outcomes[classify(old,new,state)]+=1
        assert state==result
        if observe:
            half=address+len(data)//2
            torn=result[:half]+previous[half:]
            observe(operations,torn,classify(old,new,torn))
        operations+=1
        assert classify(old,new,state)==("after" if address==TOTAL-PAGE else "skip")
        if observe: observe(operations,bytes(state),classify(old,new,state))
    assert state==new and outcomes["after"]==1
    return operations,outcomes


def main():
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    assert route(ARMED)==early.GATE
    for i in range(32):
        assert route(pack(int.from_bytes(ARMED,"little")^(1<<i)))==0xc0
    for power in (0x20,0x24,0x25,0x8021,1,0):
        assert route(ARMED,power)==0xc0
    assert route(b"\xff"*4)==route(bytes(4))==0xc0
    old=layout(early.CODE,early.gate[:-4]+pack(fingerprint(early.CODE)))
    from chain_volume import fixtures
    image,guard,_=examples()
    stage=fixtures(battery=True)
    for name,new in (("returning",layout(image,guard)),
                     ("card startup",layout(stage.image,stage.gate))):
        for start,end in ((old,new),(new,old)):
            operations,counts=prove(start,end)
            refusals_count=refusals(start,end)
            print(f"PASS  {name}, {refusals_count} invalid observations stop before the next change")
            print(f"PASS  {operations} simulated mutations, {sum(counts.values())} byte cuts, {counts}")
        # Deliberately disordered changes cannot pass the state predicate.
        try:
            classify(old,new,new[:BODY]+old[BODY:])
            raise RuntimeError("Reachable partial image")
        except AssertionError:
            pass
    print("PASS  All single-bit marker changes bypass the trial, USB power bypasses an intact marker")


if __name__=="__main__":
    main()
