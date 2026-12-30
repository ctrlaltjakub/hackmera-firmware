"""ARM receiver and cache fences against simulated sensor, RAM, bus and interrupts."""
import os
from pathlib import Path
import subprocess
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_SP,UC_ARM_REG_PC
from board_samples import preview
from virtual_capture import Receiver,START,LO,LENGTH,HI,AT_REST

# Verify the observed coarse clock against the wrapping 16-bit timer before
# using the event count. This is the sensor interface, not LCD throughput.
samples=preview["samples"]
first=samples[0]
assert len(samples)==3
for sample in samples[1:]:
    expected=(sample["tick"]-first["tick"])*5625
    delta=(sample["counter"]-first["counter"]) & 65535
    actual=delta+65536*((expected-delta+32768)//65536)
    assert actual>0 and abs(actual-expected)<5625
    events=(sample["frames"]-first["frames"]) & 0xffffffff
    assert 19 < events*562500/actual < 21
print(f"PASS  Physical v008 preview timing, {events} frame events in {actual/562500:.3f} s")

code=Path("build/capture.code").read_bytes()
sym=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/capture.elf"],text=True)
entry=int(next(i.split()[0] for i in sym.splitlines() if i.endswith(" T exercise_arm")),16)
pattern=bytes(range(256))*(LENGTH//256)
def check(name,expected,case=0,mode=7):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,code)
    cpu.mem_write(LO-32,b"\xfc"*32)
    cpu.mem_write(HI,b"\xfe"*32)
    sensor=Receiver(cpu,pattern,name,mode)
    for count in range(2 if expected==0 else 1):
        cpu.reg_write(UC_ARM_REG_LR,0x7ff000)
        cpu.reg_write(UC_ARM_REG_SP,0x7efff8)
        cpu.reg_write(UC_ARM_REG_R0,count)
        cpu.reg_write(UC_ARM_REG_R1,case)
        cpu.emu_start(entry,0x7ff000,count=40000000,timeout=10000000)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000,(name,hex(cpu.reg_read(UC_ARM_REG_PC)))
        got=cpu.reg_read(UC_ARM_REG_R0)
        assert expected==got,(name,expected,got,sensor.config)
        assert cpu.mem_read(LO-32,32)==b"\xfc"*32 and cpu.mem_read(HI,32)==b"\xfe"*32
        if expected in (1,2,3) and name!="cache-change":
            assert not sensor.writes and not sensor.operations
        if not expected:
            assert bytes(cpu.mem_read(START,LENGTH))==sensor.source
            assert sensor.config==AT_REST and sensor.pending==3
            assert sensor.produced==count+1
            assert sensor.operations==(([2] if mode==7 else [])+[1,1,1])*(count+1)
            sensor.source=pattern[::-1]
    if name in ("overflow","loss","race"): assert sensor.config==AT_REST

for case in ("crop-off","off-centre","short-crop","different-height","format-pending","control-pending"):
    check(case,2)
check("crop-changed",6)
for mode in (0,1,3,7): check("ok",0,5,mode)
check("wrong-port",1,1)
check("unsupported",1,2)
check("changed-owner",6,3)
check("unknown-cache",3,0,9)
check("clock",4,4)
for case,rc in (("occupied",2),("unarmed",2),("wrong-shape",2),("halted",4),("loss",4),
                ("overflow",5),("race",6),("wrong-destination",6),("empty",7),
                ("truncated",7),("gap",7),("before",8),("after",8),("late",9),("cache-change",3)):
    check(case,rc)
print("PASS  ARM camera receive, two frames in each cache mode, full pixel comparison, 27 fault cases, no live hardware writes")
