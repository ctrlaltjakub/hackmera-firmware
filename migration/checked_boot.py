"""Run v008 from reset with a synthetic FAT32 card and the Android helper.

The guest owns its virtual controller and uses its native scheduler, FAT
code, card loader and pre-menu callback. The sensor ID bus is simulated.
"""
import os
from pathlib import Path
from hashlib import sha256
import struct
import subprocess
import tempfile
from unicorn import UC_HOOK_CODE, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_R3, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR, UC_ARM_REG_PC
from virtual_card import Guest, blank, SECTORS, SECTOR
from startup import PROFILES
from shooting import START, MENU, PHOTO, VIDEO
from pack import fingerprint


def fat(files):
    with tempfile.TemporaryDirectory() as work:
        folder=Path(work)
        vol=folder/"virtual.fat"
        with vol.open("xb") as f:
            f.truncate(SECTORS*SECTOR)
            f.seek(0)
            f.write(blank())
        for name,data in files.items():
            src=folder/name
            src.write_bytes(data)
            subprocess.run(["mcopy","-i",vol,src,"::"+name],check=True)
        with vol.open("rb") as f:
            return f.read(12<<20)


def delayed_mount(g):
    """Model the observed menu-before-card ordering.

    Supply a native no-card notification first and let the SD task wait
    40 ticks. The scheduler, menu, actual mount completion and transition
    run in the guest. No UI state, cursor or button is forced.
    """
    steps=iter(('notify','wait'))
    def before_loader(cpu,pc,n,ctx):
        step=next(steps,None)
        if step=='notify':
            frame=cpu.reg_read(UC_ARM_REG_SP)
            cpu.reg_write(UC_ARM_REG_SP,frame-8)
            g.set(frame-8,0)
            g.set(frame-4,255)
            cpu.reg_write(UC_ARM_REG_R0,g.get(0x110e48))
            cpu.reg_write(UC_ARM_REG_R1,0x5014)
            cpu.reg_write(UC_ARM_REG_R2,frame-4)
            cpu.reg_write(UC_ARM_REG_R3,1)
            cpu.reg_write(UC_ARM_REG_LR,pc)
            cpu.reg_write(UC_ARM_REG_PC,0x25990)
        elif step=='wait':
            cpu.reg_write(UC_ARM_REG_SP,cpu.reg_read(UC_ARM_REG_SP)+8)
            cpu.reg_write(UC_ARM_REG_R0,40)
            cpu.reg_write(UC_ARM_REG_LR,pc)
            cpu.reg_write(UC_ARM_REG_PC,0x90170)
    g.cpu.hook_add(UC_HOOK_CODE,before_loader,None,0x3070,0x3070)


def attach_board(g,module):
    page=1
    reads=[]
    started=[]
    def sensor(cpu,pc,n,ctx):
        nonlocal page
        if not started or not started[0]<=cpu.reg_read(UC_ARM_REG_LR)<started[0]+65536:
            return
        reg=cpu.reg_read(UC_ARM_REG_R1)
        value=cpu.reg_read(UC_ARM_REG_R2)
        if pc==0x2d85c:
            assert reg==0xfd or page==0
            reads.append(reg)
            cpu.mem_write(value,struct.pack("<H",{2:0x14,3:0x0a,0xfd:page}[reg]))
        else:
            assert reg==0xfd and value in (0,1)
            page=value
        cpu.reg_write(UC_ARM_REG_R0,0)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))

    def load(cpu,pc,n,ctx):
        start=cpu.reg_read(UC_ARM_REG_R0)
        assert not started and 0x200000<=start<0x7f0000
        assert cpu.mem_read(start,65536)==module
        started.append(start)
        size=int.from_bytes(module[4:8],"little")
        assert 64<=size<=65536
        base=start&~4095
        cpu.mem_protect(base,((start+size+4095)&~4095)-base,UC_PROT_ALL)
    for addr in (0x2d85c,0x2d834):
        g.cpu.hook_add(UC_HOOK_CODE,sensor,None,addr,addr)
    g.cpu.hook_add(UC_HOOK_CODE,load,None,0x21690,0x21690)
    return reads,started,lambda:page


def check(module,files,display=0x9109,late=False,target=MENU,program=None):
    g=Guest(8,Path(os.environ["LEGACY8"]),fat({"HACK.BIN":module, **files}))
    if late:delayed_mount(g)
    g.reply=display
    if program is None:
        g.cpu.mem_write(0x21624,Path("build/hybrid/loader.arm").read_bytes())
    else:
        # Only the exact default installer produced by the Android tests.
        assert sha256(program).hexdigest()=="57dd14bd4079f974118792096fbe1ea25c9657bd52500e7acde16f2cc00ea637"
        assert module==Path("build/hybrid/v008.arm").read_bytes()
        g.cpu.mem_write(0,program[512:512+PROFILES[8][1]])
    g.set(0xd000005c,0x8c1d)
    g.set(0xd0000010,0xffff)
    reads,started,page=attach_board(g,module)
    _,_,main,root,_,display_task=PROFILES[8]
    for pc in (main,root,display_task):
        g.advance(1,6000000,pc)
    g.advance(230,60000,g.ui)
    g.advance(780)
    expected=[START,MENU,target] if late and target!=MENU else [START,target]
    assert g.states==expected and len(started)==1 and page()==1,g.states
    return g,reads


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions for this test")
    req=b"HMSQ"+bytes([1,8])+bytes(18)+bytes(range(36))
    req+=struct.pack("<I",fingerprint(req))
    module=Path("build/checks-8.module").read_bytes()
    g,reads=check(module,{"HMSENSE.REQ":req,"HMPARK.MOD":bytes(65536)})
    assert [r for r in reads if r!=0xfd]==[2,3,3,2,2,3]
    assert g.get(0x6388)==0xeb0223de and g.get(0x6730)!=0xeb020ddd
    sector,length=g.card.entry(g.card.root,b"HMSENSE ID ")
    report=g.card.read(sector)[:length]
    assert length==64 and report[:4]==b"HMSI" and report[24:60]==req[24:60]
    assert struct.unpack_from("<6H",report,12)==(0x140a,)*3+(0x9109,)*3
    assert fingerprint(report[:60])==int.from_bytes(report[60:],"little")
    print("PASS  v008 reset to menu with checked card receipt and USB service")

    module=Path("build/hybrid/v008.arm").read_bytes()
    if "HYBRID_TEST_OUTPUT" in os.environ:
        phone=Path(os.environ["HYBRID_TEST_OUTPUT"])
        if (phone/"first-install.cfg").is_file():
            program=(phone/"normal.image").read_bytes()
            cfg=(phone/"first-install.cfg").read_bytes()
            assert cfg[8]==1 and cfg[12]==0 and cfg[17]==1 and cfg[20]==0
            assert cfg[36:46]==b"TRY-X 400\0"
            files={"HACKMERA.DAT":cfg,"HI678ABC.TAG":b"synthetic transaction",
                   "JH_5408202612250101_0852BD42.bin":program}
            for panel in (0x9107,0x9109):
                g,reads=check((phone/"extension.arm").read_bytes(),files,panel,program=program)
                logs=[v for v in g.card.changes.values() if v.startswith(b"Hackmera ")]
                if panel==0x9107:
                    assert not reads and not logs and g.get(0x7984)==0xea000018
                else:
                    assert len(logs)==1 and b"Link " in logs[0] and b"Ready. Films 1." in logs[0]
                    assert b"Applied config %08x."%fingerprint(cfg[8:]) in logs[0]
                print(f"PASS  Android first-install image, card and config, display {panel:04x}")
    settings=Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
    for display in (0x9107,0x9109):
        g,reads=check(module,{"HACKMERA.DAT":settings},display)
        logs=[v for v in g.card.changes.values() if v.startswith(b"Hackmera ")]
        if display==0x9107:
            assert not reads and not logs and g.get(0x7984)==0xea000018
        else:
            assert [r for r in reads if r!=0xfd]==[2,3,3,2,2,3]
            assert len(logs)==1 and b"Ready. Films 4." in logs[0] and g.get(0x7984)!=0xea000018
        print(f"PASS  v008 reset to menu with hybrid card, display {display:04x}")

    for preference,target in enumerate((MENU,PHOTO,VIDEO)):
        cfg=bytearray(settings)
        cfg[9]=preference
        struct.pack_into("<I",cfg,4,fingerprint(cfg[8:]))
        for late in ((True,) if target==MENU else (False,True)):
            g,_=check(module,{"HACKMERA.DAT":bytes(cfg)},late=late,target=target)
            assert not g.stopped and g.mode==target
            print(f"PASS  v008 {'late' if late else 'early'} card start {target:03x}")
