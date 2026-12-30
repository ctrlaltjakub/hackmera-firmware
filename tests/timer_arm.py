"""Check the timer against real relative samples and long synthetic intervals."""
import json
import os
from pathlib import Path
import random
import struct
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from board_samples import board, usb, root

symbols = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/timer.elf"],text=True)
entry = int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(" T exercise_arm")),16)
unit = Uc(UC_ARCH_ARM,UC_MODE_ARM)
unit.mem_map(0x10000,0x7f0000)
unit.mem_write(0x10000,Path("build/timer.code").read_bytes())
BASE,REF=0xc0020000,0x701000
unit.mem_map(BASE,4096)
races=0


def put(addr,value):
    unit.mem_write(addr,struct.pack("<I",value&0xffffffff))


def race(cpu,_,addr,size,val,ctx):
    global races
    assert size==4 and addr in (BASE+96,BASE+112)
    if addr==BASE+112 and races:
        put(REF,races)
        races-=1


def write(*_):
    raise AssertionError("Unexpected timer modification")


unit.hook_add(UC_HOOK_MEM_READ,race,None,BASE,BASE+4095)
unit.hook_add(UC_HOOK_MEM_WRITE,write,None,BASE,BASE+4095)


def run(op,addr=REF):
    unit.reg_write(UC_ARM_REG_R0,op)
    unit.reg_write(UC_ARM_REG_R1,addr)
    unit.reg_write(UC_ARM_REG_SP,0x7efff8)
    unit.reg_write(UC_ARM_REG_LR,0x7ff000)
    unit.emu_start(entry,0x7ff000,count=4000)
    assert unit.reg_read(UC_ARM_REG_PC)==0x7ff000
    return unit.reg_read(UC_ARM_REG_R0)


def set_pair(coarse,fine):
    put(REF,coarse)
    put(BASE+112,fine&65535)


assert not run(0) and not run(0,0)
put(BASE+96,usb["idle"]["timer_control"])
assert abs(usb["rates"]["timer_hz"]/usb["rates"]["system_hz"]-5625)<5
assert not run(0,REF+1)
races=4
assert not run(0)
races=2
assert run(0)
record=json.loads((root/"timing-9109.json").read_text())
snapshots=[(x["ticks"],x["timer"]) for x in board["snapshots"]]
for seq in (snapshots,record["original"],record["reduced"]):
    initial,first=seq[0]
    for index,(coarse,low) in enumerate(seq):
        set_pair(coarse,low)
        assert run(int(index!=0))
        relative=(low-first)&65535
        # Compare with an absolute timestamp, independent of how many
        # intermediate samples were supplied.
        count=round(((coarse-initial)*5625-relative)/65536)*65536+relative
        assert run(2)==count*16//9 and run(3)==count*16//9000 and run(4)

rng=random.Random(9109)
start=0xfffffffc
set_pair(start,65534)
assert run(0)
total=0
for interval in ([1]*97+[65536]*4+[5625*24000]*22+
                 [rng.randrange(5000000) for _ in range(220)]):
    total+=interval
    set_pair(start+total//5625,65534+total)
    assert run(1)
    assert run(2)==(total*16//9)&0xffffffff and run(3)==total*16//9000
assert total*16//9 > 0xffffffff
for jumps in [[(1,0),(2,0)],[(0,10000)],[(24001,0)],[(0xffffffff,65535)],[(0,65535)]]:
    set_pair(0,0)
    assert run(0)
    for pair in jumps:
        set_pair(*pair)
        status=run(1)
    assert not status and not run(4)
    set_pair(2,11250)
    assert not run(1)
assert run(0)
put(BASE+96,0)
assert not run(1)
print("PASS  ARM timer, 99 measured samples, long operations, counter rollover, torn timestamps and clock faults")
