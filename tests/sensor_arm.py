"""Run the real ARM port against pin-level sensor models."""
from pathlib import Path
import os,subprocess
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_LR,UC_ARM_REG_SP,UC_ARM_REG_PC
from virtual_sensor import SensorWire

nm=os.getenv('CROSS','arm-none-eabi-')+'nm'
symbols=subprocess.check_output([nm,'build/sensor.elf'],text=True)
entry=int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(' T exercise_arm')),16)
binary=Path('build/sensor.code').read_bytes()

def trial(sp,ov,expected=0,page=0,warm=0,fault='',owner=1,hz=144000000):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    cpu.mem_map(0x10000,0x7f0000)
    cpu.mem_write(0x10000,binary)
    bus=SensorWire(cpu,sp,ov,page,fault)
    for r,v in [(UC_ARM_REG_R0,0x400000),(UC_ARM_REG_R1,hz),(UC_ARM_REG_R2,owner),(UC_ARM_REG_R3,warm),
                (UC_ARM_REG_SP,0x7efff8),(UC_ARM_REG_LR,0x7ff000)]:
        cpu.reg_write(r,v)
    cpu.emu_start(entry,0x7ff000,timeout=5000000,count=2000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x7ff000
    actual=cpu.reg_read(UC_ARM_REG_R0)
    assert actual==expected and bus.bank==page,(actual,bus.records)
    assert bus.initial==bus.reg and bus.transaction is None
    programs=[t for t in bus.records if t[:2]==(0x78,0xfd) and len(t)>2]
    if warm and expected and page:
        assert programs==[(0x78,0xfd,0),(0x78,0xfd,page)]
    else: assert not programs
    if not owner or hz>144000000 or fault in ('function','output','idle','divider','stuck','stopped'):
        assert not bus.records

trial(1,0,1)
trial(0,1,2)
trial(1,1)
for case in ('ack-sp','ack-ov','intermittent'):
    trial(1,1,fault=case)
trial(0,0)
trial(1,0,0,1)
trial(1,0,1,1,1)
trial(1,0,1,2,1)
trial(1,0,owner=0)
trial(1,0,hz=144000001)
for case in ('function','output','idle','divider','stuck','stopped','echo','nack'):trial(1,0,fault=case)
print("PASS  ARM sensor bus, 8/16-bit addressing, two correct IDs, partial and intermittent replies, simultaneous and missing replies, pin/timer faults, page restore")
