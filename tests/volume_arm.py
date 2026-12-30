"""Run the complete firmware storage layer on ARM with a copy-on-write card."""
import os
import sys
import time
from pathlib import Path
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_QUERY_TIMEOUT
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

from virtual_clock import connect

protocol = "--bridge" in sys.argv
updating = "--update" in sys.argv or "--update-bridge" in sys.argv
remote = "--remote" in sys.argv or "--remote-bridge" in sys.argv
video = "--video" in sys.argv
still = "--still" in sys.argv
runtime = still or remote or protocol or updating or video or "--runtime" in sys.argv
program = "runtime" if runtime else "volume"
symbol = subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm", f"build/{program}.elf"],text=True)
entry = int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T exercise_arm")),16)
unit=Uc(UC_ARCH_ARM,UC_MODE_ARM)
unit.mem_map(0x10000,0x7f0000)
unit.mem_write(0x10000,Path(f"build/{program}.code").read_bytes())
unit.reg_write(UC_ARM_REG_SP,0x7efff8)
unit.reg_write(UC_ARM_REG_LR,0x7ff000)
if runtime:
    events,offered=connect(unit)
image_path=Path("build/system.img" if runtime else "build/test-cards/media.img" if sys.argv[1:]==["--matrix"] else "build/library.img")
sectors=image_path.stat().st_size//512
unit.reg_write(UC_ARM_REG_R0,sectors)
if updating:
    for i,reg in enumerate([UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3]):
        fixture = ("test.pub","old.hmx","new.hmx")[i]
        address = 0x710000+8192*i
        content = Path("build/updates",fixture).read_bytes()
        assert len(content)==(32 if not i else 4356)
        unit.mem_write(address,content)
        unit.reg_write(reg,address)
changed={}
def transfer(uc,pc,length,data):
    start,ptr,n=(uc.reg_read(x) for x in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
    assert 0< n <= 256 and start+n <= sectors and 0x10000<=ptr<0x7ff000
    for i in range(n):
        pos=ptr+i*512
        k=start+i
        if pc==0x7ff200:
            changed[k]=bytes(uc.mem_read(pos,512))
        else:
            sector=changed[k] if k in changed else os.pread(image.fileno(),512,k*512)
            assert len(sector)==512
            uc.mem_write(pos,sector)
    uc.reg_write(UC_ARM_REG_R0,1)
    uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
for addr in (0x7ff100,0x7ff200):
    unit.hook_add(UC_HOOK_CODE,transfer,begin=addr,end=addr)
def call(address):
    unit.reg_write(UC_ARM_REG_LR,0x7ff000)
    started=time.monotonic()
    # Linked runs have a second, independent deadline in Android. Counting
    # every instruction at the same time as emulating the phone can triple
    # host latency. Keep the 30 s bound and count the standalone cases.
    limit=0 if "--remote-bridge" in sys.argv else 800000000 if updating or remote or still else 250000000
    unit.emu_start(address,0x7ff000,timeout=30000000,count=limit)
    pc=unit.reg_read(UC_ARM_REG_PC)
    if pc!=0x7ff000:
        cause="time limit" if unit.query(UC_QUERY_TIMEOUT) else "instruction limit or unexpected stop"
        raise AssertionError(f"ARM {cause} after {time.monotonic()-started:.2f} s at {pc:#x}, entry {address:#x}")
    return unit.reg_read(UC_ARM_REG_R0)

with image_path.open("rb") as image:
    result=call(entry)
    assert result==0x484d5041,result
    assert changed and (min(changed)>63 or sys.argv[1:]==['--matrix'] or runtime)
    if runtime:
        assert not events
        control=int(next(i.split()[0] for i in symbol.splitlines() if i.endswith(" T control_arm")),16)
        from virtual_usb import Endpoint
        def event(code,ms):
            unit.reg_write(UC_ARM_REG_R0,code)
            unit.reg_write(UC_ARM_REG_R1,ms)
            return call(control)
        ep=Endpoint(unit,event)
        ep.enumerate()
        if still:
            from virtual_still import check
            check(unit,event,ep,changed)
            sys.exit(0)
        if video:
            from virtual_jpeg import check
            check(unit,event,ep,changed)
            sys.exit(0)
        if remote:
            from virtual_remote import check, bridge
            (bridge if "--remote-bridge" in sys.argv else check)(unit,event,ep)
            sys.exit(0)
        if updating:
            from virtual_update import submit, phone, approve
            direct = "--update-bridge" in sys.argv
            (phone if direct else submit)(ep)
            approve(unit,event,ep)
            if not direct:
                print("PASS  Signed test package over packet-level USB, held key at detach ignored, recorded pins, verified trial and confirmation")
            sys.exit(0)
        if not protocol:
            ep.check_webcam()
            ep.staging()
            print("PASS  ARM control pipe, deferred address, byte lanes, multi-packet webcam, 8 interrupt points, timeout and bus reset")
        def channel(op,payload=b""):
            if op=="R":
                return ep.read(0xc0,0x48,1)
            if op=="W":
                assert len(payload)==32
                return bytes([ep.write(0x40,0x54,1,0,payload)])
            assert op=="Q"
            return bytes([event(ord("Q"),0)])
        if protocol:
            while op:=sys.stdin.buffer.read(1):
                assert op in (b"R",b"W")
                response=channel(op.decode("ascii"),sys.stdin.buffer.read(32) if op==b"W" else b"")
                sys.stdout.buffer.write(response)
                sys.stdout.buffer.flush()
        else:
            import zlib
            state=channel("R")
            assert state[:4]==b"HMU1" and state[29]==26
            stamp=b"HMT1"+state[20:24]+state[16:20]+state[52:56]+bytes([42,0,0,0])
            stamp+=(2028).to_bytes(2,"little")+bytes([2,29,23,59,59,0])
            stamp+=zlib.crc32(stamp).to_bytes(4,"little")
            assert channel("W",stamp)==b"\x01"
            assert channel("W",stamp)==b"\x00"
            readback=channel("R")
            assert readback[30:37]==stamp[20:27] and readback[52:56]==stamp[16:20]
            assert events==list(range(0x10,0x16))
        assert channel("Q")==b"\x01"
        if not protocol:
            print("PASS  ARM camera startup, preview, JPEG playback, live USB clock sync, replay refusal and return to menu")
        sys.exit(0)
print(f"PASS  Independent ARM USB sector transfer, card re-mount, data protection, preferences and paired deletion ({len(changed)} changed sectors)")
