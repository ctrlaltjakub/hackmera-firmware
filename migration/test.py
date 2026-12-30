"""Exercise the SD snapshot utility in a simulated old Hackmera installation.

Only API fingerprints come from local files. The flash peripheral contains
invented bytes. Host file operations are forbidden inside the emulator.
"""
import hashlib
import os
from pathlib import Path
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
from pack import fingerprint
from test_live_id import check_usb

PROFILES = {
    8: "5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f",
    12: "63e396846f949600c2c1881920860821f2fcd70a70ac79ca54eebaee4a0ccb1c",
}
WORK, STACK, STOP = 0x2e1680, 0x700000, 0x720000
FLASH = b"SPII" + bytes(range(256))*8191 + bytes(range(252))
assert len(FLASH) == 2097152

def run(profile, mode, old, identity=False, bench=False, batch=False, reserved=False):
    name="identify" if identity else "snapshot"
    binary=Path(os.environ["SP_BENCH"]) if bench and not batch else Path(f"build/{name}-{profile}.module")
    if batch: binary=Path("build/reserved-8.module" if reserved else "build/checks-8.module")
    module = bytearray(binary.read_bytes())
    request = bytearray(64)
    request[:7] = b"HMCP" + bytes([1, profile, 1])
    request[16:60] = bytes(range(44))
    struct.pack_into("<I", request, 8, len(FLASH))
    if identity:
        request[:24]=b"HMSQ"+bytes([1,profile])+bytes(18)
    struct.pack_into("<I", request, 60, fingerprint(request[:60]))
    if mode == "request":
        request[57] ^= 128
    if mode == "damaged":
        module[460] ^= 128
    unit = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    unit.mem_map(0, 8388608)
    unit.mem_write(0, old[512:0x109200])
    unit.mem_write(WORK, bytes(module))
    if mode == "wrong":
        unit.mem_write(0x119c, bytes(48))
    # Reproduce the actual v008 mount window. UI has not yet been notified.
    shift = 0 if profile == 8 else 0x300
    drive = 0x10b4e7-shift
    unit.mem_write(0x110dc8-shift,b"\xff")
    unit.mem_write(drive,b"\x00" if mode == "unmounted" else b"\x02")
    unit.mem_write(0x1a8bdc-shift+2*0x110+0x108,struct.pack("<I",0x1a89fc-shift))
    unit.mem_write(0x1a89fc-shift,b"\x00" if mode == "wrong volume" else b"\x02")
    delayed=False
    background_ticks=0
    latency_ms=0
    posted=[]
    if batch:
        unit.mem_map(0xd0000000,4096)
        unit.mem_write(0xd0000068,struct.pack("<I",36 if mode=="usb boot" else 32))
        panel={"other display":0x9107,"no display":0,"floating display":65535}.get(mode,0x9109)
        unit.mem_write(0x107dfa,struct.pack("<H",panel))
        unit.mem_write(0x110dde,struct.pack("<H",0x100))
        if mode=="wrong service":unit.mem_write(0x6388,bytes(4))
        if mode=="usb incompatible":unit.mem_write(0x2aae0,bytes(4))
        usb_before=int.from_bytes(unit.mem_read(0x6730,4),"little")
        # Only the existing single-start menu and USB calls may change.
        unit.mem_protect(0,0x6000,UC_PROT_READ | UC_PROT_EXEC)
        unit.mem_protect(0x7000,0x1f9000,UC_PROT_READ | UC_PROT_EXEC)
        def guard(uc,access,addr,size,value,_):
            assert size==4 and ((addr==0x6388 and not posted) or
                (addr==0x6730 and delayed and "HMSENSE.ID" in folder))
        from unicorn import UC_HOOK_MEM_WRITE
        unit.hook_add(UC_HOOK_MEM_WRITE,guard,begin=0x6000,end=0x6fff)
        unit.hook_add(UC_HOOK_MEM_WRITE,guard,begin=0xd0000000,end=0xd0000fff)
    else:
        unit.mem_protect(0, 0x200000, UC_PROT_READ | UC_PROT_EXEC)
    unit.reg_write(UC_ARM_REG_R0, WORK)
    unit.reg_write(UC_ARM_REG_PC, WORK)
    unit.reg_write(UC_ARM_REG_SP, STACK)
    unit.reg_write(UC_ARM_REG_LR, STOP)
    folder = {("HMSENSE.REQ" if identity else "HMSNAP.REQ"): bytes(request)}
    if batch and not identity:
        id_req=bytearray(request)
        id_req[:24]=b"HMSQ"+bytes([1,profile])+bytes(18)
        struct.pack_into("<I",id_req,60,fingerprint(id_req[:60]))
        folder["HMSENSE.REQ"]=bytes(id_req)
    if reserved:
        assert batch
        folder["HMSENSE.ID"]=bytearray(folder["HMSENSE.REQ"])
        if not identity:
            folder["HMCOPY.HMB"]=bytearray(request*32768)
            folder["HMCOPY.OK"]=bytearray(request)
            if mode=="tail mismatch": folder["HMCOPY.HMB"][-1]^=1
            if mode=="short reservation": folder["HMCOPY.HMB"].pop()
            if mode=="long reservation": folder["HMCOPY.HMB"].append(0)
            if mode=="missing receipt": del folder["HMCOPY.OK"]
            if mode=="old receipt": folder["HMCOPY.OK"][17]^=1
            if mode=="wrong identity": folder["HMSENSE.ID"][25]^=1
    bank = 1 if mode == "banked" or batch else 0
    calls=0
    if mode=="exists": folder["HMSENSE.ID"]=b"preserve"
    if mode == "existing":
        folder["HMCOPY.HMB"] = b"private"
    untouched={k: bytes(v) for k,v in folder.items() if not k.endswith('.REQ')}
    files = {}
    pages = 0

    def dispatch(uc, pc, count, kind):
        nonlocal pages, bank, calls, background_ticks, latency_ms
        a, b, n = (uc.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        value = 0
        if kind == "open":
            name = bytes(uc.mem_read(a, 16)).split(b"\0")[0].decode("ascii")
            assert name.startswith("C:\\")
            name = name[3:]
            assert name in ("HMSENSE.REQ","HMSENSE.ID","HMSNAP.REQ","HMCOPY.HMB","HMCOPY.OK")
            if b == 2:
                assert reserved and delayed and name in folder and not name.endswith(".REQ")
            elif b == 0x602:
                assert not reserved
                if batch: assert delayed, "SD creation before the startup services were ready"
                assert name not in folder and not name.endswith(".REQ")
                folder[name] = bytearray()
            else:
                assert b == 0
            if name in folder:
                assert 3 not in files
                value = 3
                files[value] = [name, 0, b]
            else:
                value = -1
        elif kind == "close":
            name=files.pop(a)[0]
            if mode=="close error" and name=="HMCOPY.HMB":
                value=-1
        elif kind in ("read", "write"):
            name, position, flags = files[a]
            if mode=="slow" and name=="HMCOPY.HMB" and n==8192:
                assert delayed and background_ticks>=8
                latency_ms+=40
            if kind == "read":
                assert flags == 0
                data = folder[name][position:position+n]
                value = len(data)
                if value:
                    uc.mem_write(b, bytes(data))
            else:
                if reserved:
                    assert flags==2 and position+n<=len(folder[name])
                else:
                    assert flags == 0x602 and position == len(folder[name])
                if mode == "short" and position > 0:
                    n -= 1
                folder[name][position:position+n]=uc.mem_read(b,n)
                value = n
            files[a][1] += value
        elif kind in ("query","bank"):
            assert identity or batch
            ctx=uc.mem_read(a,16)
            assert ctx[:4]==bytes([17,0,18,0]) and ctx[6]==0 and ctx[8]==8
            assert ctx[7:10]==(bytes([8,8,0x78]) if profile==8 else bytes([16,8,0x6c]))
            assert struct.unpack_from("<I",ctx,12)[0]==128
            calls+=1
            if kind=="bank":
                assert bench and profile==8 and b==0xfd and n in (0,1)
                bank=n
            else:
                registers={0xfd:bank,2:0x14,3:0x0a} if profile==8 else {0x300a:0x97,0x300b:0x32}
                assert b in registers and (not bank or b==0xfd)
                reply=registers[b]
                if mode=="echo": reply=b&255
                if mode=="no reply": value=-1
                uc.mem_write(n,struct.pack("<H",reply))
        elif kind=="menu":
            assert delayed
            posted.append((a,b))
            value=23
        elif kind == "page":
            if batch:
                assert delayed and not posted
                if pages==45 and mode=="early cable":
                    uc.mem_write(0xd0000068,struct.pack("<I",36))
            assert not identity
            assert a == (pages * 256) % len(FLASH)
            assert WORK+16384 <= b < WORK+24576
            data = FLASH[a:a+256]
            if mode == "mismatch" and pages == 8207:
                data = bytes(256)
            uc.mem_write(b, data)
            pages += 1
            if mode == "read error" and pages == 73:
                value = -1
            if mode == "detach" and pages == 34:
                uc.mem_write(drive, b"\xff")
        elif kind == "yield":
            assert a == 1
            if batch:
                assert delayed and not posted
                background_ticks+=1
        elif kind == "sync":
            assert a == 2
        else:
            raise AssertionError(f"Unknown service {kind}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for addr, service in [(0x119c,"page"),(0xe2e48,"open"),(0xe28e0,"close"),(0xe2ea8,"read"),
                          (0xe3130,"write"),(0x90170,"yield"),(0xe23cc,"sync")]:
        address = addr + (0x428 if profile == 12 and service != "page" else 0)
        unit.hook_add(UC_HOOK_CODE, dispatch, service, begin=address, end=address)
    if identity or batch:
        for addr, service in [(0x2d85c,"query"),(0x2d834,"bank")]:
            unit.hook_add(UC_HOOK_CODE, dispatch, service, begin=addr, end=addr)
    unit.emu_start(WORK, STOP, timeout=30000000, count=160000000)
    assert unit.reg_read(UC_ARM_REG_PC) == STOP
    assert not files
    if batch:
        assert pages==0
        assert untouched=={k: bytes(v) for k,v in folder.items() if not k.endswith('.REQ')}
        def word(address):return int.from_bytes(unit.mem_read(address,4),"little")
        if mode in ("usb boot","wrong service","damaged","wrong volume"):
            assert word(0x6388)==(0 if mode=="wrong service" else 0xeb0223de) and not calls
            print("PASS  No deferred work /",mode)
            return
        assert word(0x6388)!=0xeb0223de
        assert bank==1 and calls==14
        assert unit.reg_read(UC_ARM_REG_SP)==STACK
        # The real startup task initializes scanning, then posts its menu.
        delayed=True
        if mode!="no scanner":unit.mem_write(0x10cd21,b"\x05")
        final_panel=0x9107 if mode=="changed display" else panel
        unit.mem_write(0x107dfa,struct.pack("<H",final_panel))
        if mode=="lost card":unit.mem_write(drive,b"\xff")
        if mode=="cable before":unit.mem_write(0xd0000068,struct.pack("<I",36))
        if mode=="changed request":folder["HMSENSE.REQ"]=bytes(64)
        unit.hook_add(UC_HOOK_CODE,dispatch,"menu",begin=0x8f308,end=0x8f308)
        unit.reg_write(UC_ARM_REG_R0,0x110100)
        unit.reg_write(UC_ARM_REG_R1,0x10d)
        # Execute the real notification call site and stop at its return.
        unit.emu_start(0x6388,0x638c,timeout=30000000,count=160000000)
        assert not files and posted==[(0x110100,0x10d)] and word(0x6388)==0xeb0223de
        assert unit.reg_read(UC_ARM_REG_R0)==23 and unit.reg_read(UC_ARM_REG_SP)==STACK
        if mode in ("no scanner","cable before","lost card","changed request","wrong identity"):
            assert not pages and untouched=={k: bytes(v) for k,v in folder.items() if not k.endswith('.REQ')}
            print("PASS  No deferred work /",mode)
            return
        if not identity and mode in ("normal","slow"):assert background_ticks>=32
        if mode=="slow":assert latency_ms==(30720 if reserved else 20480)
        assert folder["HMSENSE.ID"][6:11]==bytes((1,5,0x3c,1,1))
        assert struct.unpack_from("<HHH",folder["HMSENSE.ID"],12)==(0x140a,)*3
        assert folder["HMSENSE.ID"][24:60]==folder["HMSENSE.REQ"][24:60]
        output=folder["HMSENSE.ID"]
        assert output[11]==ord('D') and struct.unpack_from("<3H",output,18)==(panel,final_panel,final_panel)
        assert fingerprint(output[:60])==struct.unpack_from("<I",output,60)[0]
        if mode=="usb incompatible":
            assert word(0x6730)==usb_before
        if mode in ("normal","other display","usb taken","usb failed","changed display"):
            prior=(pages,calls,dict(folder))
            check_usb(unit,old,mode,WORK,STACK,STOP,output,usb_before)
            assert not files and prior==(pages,calls,folder)
        if identity and not mode.startswith("usb "):
            Path("build/display-"+mode.replace(" ","-")+".pair").write_bytes(folder["HMSENSE.REQ"]+output)
        print("PASS  Single-start sensor and display test",mode,"only" if identity else "with backup")
    if identity:
        assert pages==0
        if mode in ("damaged","unmounted","wrong","request","exists"):
            assert calls==0 and folder.get("HMSENSE.ID")== (b"preserve" if mode=="exists" else None)
        else:
            report=folder["HMSENSE.ID"]
            assert report[:4]==b"HMSI" and len(report)==64 and report[24:60]==request[24:60]
            assert fingerprint(report[:60])==struct.unpack_from("<I",report,60)[0]
            if mode=="normal" or bench:
                assert report[6:8]==bytes([1 if profile==8 else 2,5]),list(report[:20])
                expected=0x140a if profile==8 else 0x9732
                assert struct.unpack_from("<HHH",report,12)==(expected,)*3
            else: assert report[6]==0
            if mode=="banked": assert bank==1 and report[9]==1
        print(f"PASS  Legacy ID test v{profile:03d} / {mode} / {calls} sensor calls",flush=True)
        return
    if mode in ("normal","slow"):
        assert pages == 16384, pages
        assert folder["HMCOPY.HMB"] == FLASH
        ack = folder["HMCOPY.OK"]
        assert ack[:7] == request[:7] and ack[7] == 2 and ack[16:60] == request[16:60]
        assert struct.unpack_from("<I",ack,12)[0] == fingerprint(FLASH)
        assert struct.unpack_from("<I",ack,60)[0] == fingerprint(ack[:60])
    else:
        if reserved:
            assert folder.get("HMCOPY.OK")==untouched.get("HMCOPY.OK")
            if mode in ("short reservation","long reservation","tail mismatch","missing receipt","old receipt","close error","existing"):
                assert not pages and folder["HMCOPY.HMB"]==untouched["HMCOPY.HMB"]
        else:
            assert "HMCOPY.OK" not in folder
        if mode in ("unmounted","wrong volume","damaged","request","wrong","existing"):
            assert pages == 0
        if mode == "existing":
            assert folder["HMCOPY.HMB"] == b"private"
    print(f"PASS  Legacy SD snapshot v{profile:03d} / {mode} / {pages} pages",flush=True)

for profile, expected in PROFILES.items():
    old = Path(os.environ[f"LEGACY{profile}"]).read_bytes()
    assert hashlib.sha256(old).hexdigest() == expected
    for mode in ("unmounted","damaged","wrong","request","exists","no reply","echo","normal"):
        run(profile,mode,old,True)
    if profile==8:
        run(profile,"banked",old,True)
        for variant in ("normal","other display","changed display","no display","floating display",
                        "usb taken","usb failed","usb incompatible"):
            run(profile,variant,old,True,True,True)
        run(profile,"normal",old,False,True,True)
        run(profile,"short",old,False,True,True)
        for variant in ("usb boot","wrong service","damaged","wrong volume","no scanner",
                        "cable before","lost card","changed request","early cable","mismatch","detach","slow"):
            run(profile,variant,old,False,True,True)
        run(profile,"normal",old,True,True,True,True)
        for variant in ("normal","wrong identity","existing","short reservation","long reservation","tail mismatch",
                        "missing receipt","old receipt","short","read error","close error","detach","mismatch","early cable",
                        "cable before","changed request","slow"):
            run(profile,variant,old,False,True,True,True)
        print("PASS  reserved outputs, nonmatching and interrupted snapshots never issue a receipt")
        if os.getenv("SP_BENCH"): run(profile,"banked",old,True,True)
    for mode in ("unmounted","wrong volume","damaged","request","wrong","existing","short","read error","close error","detach","mismatch","normal"):
        run(profile,mode,old)
