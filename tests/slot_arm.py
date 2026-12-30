"""Run the ARM register driver. Model status flags and wire data per word."""
from pathlib import Path
import os
from virtual_slot import attach, OCCUPIED
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

symbol = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm", "build/slot.elf"],text=True)
entry = int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T exercise_arm")),16)
code=Path("build/slot.code").read_bytes()
def run(channel,gb,inject=""):
    unit=Uc(UC_ARCH_ARM,UC_MODE_ARM)
    unit.mem_map(0x10000,0x7f0000)
    unit.mem_write(0x10000,code)
    sectors=gb*2097152
    unit.reg_write(UC_ARM_REG_R0,channel)
    unit.reg_write(UC_ARM_REG_R1,sectors)
    unit.reg_write(UC_ARM_REG_R2,{"timer":1,"after":2}.get(inject,0))
    unit.reg_write(UC_ARM_REG_SP,0x7efff8)
    unit.reg_write(UC_ARM_REG_LR,0x7ff000)
    blocks={}
    history,drains=attach(unit,channel,gb,blocks,inject)
    unit.emu_start(entry,0x7ff000,timeout=5000000,count=10000000)
    assert unit.reg_read(UC_ARM_REG_PC)==0x7ff000,hex(unit.reg_read(UC_ARM_REG_PC))
    result=unit.reg_read(UC_ARM_REG_R0)
    if inject in OCCUPIED:
        assert result==105 and not history and not blocks, (inject,result,history)
        return
    if inject=="absent":
        assert result==101 and history==["clock",0,8,55] and not blocks
        return
    if inject.startswith("word-"):
        assert drains()==1 and len(blocks)==2
        if inject=="word-wait":
            assert history.count(17)==2 and result==0x484d5041
        else:
            assert history.count(17)==1 and result==5
        return
    assert result=={"":0x484d5041,"delay":0x484d5041,"late":5,"stuck":5,"crc":102,"data":5,"silence":106,"timer":105,"after":105}[inject],(result,history)
    # Silence allows one legacy negotiation. A high-capacity response then
    # contradicts the legacy path and must abort before addressing the card.
    if inject=="timer": assert not history
    if inject=="after": assert history==["clock",0]
    if inject=="silence": assert history==["clock",0,8,55,41]
    if inject in ('delay','late','stuck'):
        assert drains()==history.count(17)==(2 if inject=='delay' else 1)
    if inject in ('','delay'): assert len(blocks)==2 and history.count(17)==2 and history.count(24)==2
    elif inject not in ("data","late","stuck"): assert not blocks
for i,gb in enumerate((1,2,4,8,16,32,64,128)): run(i%2,gb)
for fail in ("word-crc","word-index","word-timeout","word-wait","crc","data","silence","timer","after","late","delay","stuck"): run(0,128,fail)
for channel in (0,1):
    for fault in (*OCCUPIED,"absent"): run(channel,32,fault)
print("PASS  Occupied SD controllers untouched, absent card stops after negotiation")
print("PASS  ARM register-level SD model, both ports, byte and block addressing, delayed drain, late CRC and timeout")
