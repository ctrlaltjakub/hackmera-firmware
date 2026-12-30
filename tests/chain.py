"""Battery start, signed card handoff, late cable arrival and two restarts.

One CPU, RAM, SD card, polling timer, USB peripheral and watchdog model.
No host USB, block device or existing camera software.
"""
import sys
import tempfile
from types import SimpleNamespace
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                     UC_HOOK_MEM_READ, UC_MEM_READ, UC_PROT_ALL, UC_PROT_READ,
                     UC_PROT_WRITE, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_SP, UC_ARM_REG_LR
from chain_volume import fixtures, Volume, BASE, LIMIT, pack, HERE, TABLE, SPAN
from chain_cuts import replay
from virtual_attach import Initial
from virtual_link import POWER
from virtual_handoff import Watchdog
from virtual_slot import attach
from virtual_tick import TickPort, TIMER, PLL
from report import card_reports, fingerprint
from control import status, restart, confirm

START,GATE,MARK,LOADER=60,0x10fc00,0x11fdfc,0x111000
IO,SYS,DMA=0xc0000000,0xd0000000,0xd0300000
CONTACTS={IO+0x44:0xc0, IO+0x48:0x40, IO+0x4c:0x40, IO+0x108:0x8000}
CHANNELS=[DMA+64*k for k in range(4)]
SETUP=[(0xff000000,0),(0xd0100038,1),*((a,512) for a in CHANNELS),
       (0xd05001fc,0),(0xd07023c0,0)]


class Timer(TickPort):
    """Same timer. Loader releases it before the independent stage starts."""
    def __init__(self,cpu,disk):
        super().__init__(cpu,SimpleNamespace(ticks=0),"")
        self.disk=disk
        self.wait=0
        self.inserted=False
        self.loader_visits=[]
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.timer,None,TIMER,TIMER+4095)

    def timer(self,cpu,access,addr,size,value,ctx):
        k=addr-TIMER
        if self.disk.stage:
            if k==0x70 and access==UC_MEM_READ and self.wait:
                self.wait+=1
                if self.wait==501 and self.disk.fault not in ("no cable","stalled"):
                    assert not self.inserted
                    cpu.mem_write(POWER,pack(0x24))
                    self.fast_skip=0
                    self.inserted=True
                    self.wait=0
            return super().timer(cpu,access,addr,size,value,ctx)
        assert k in (0x60,0x68,0x70) and size==4
        if access==UC_MEM_READ:
            if k==0x70:
                self.flash.ticks+=90 if self.disk.fault=="late root" else 45
                value=self.flash.ticks&65535
            else:
                value=self.reg[k]
            cpu.mem_write(addr,pack(value))
        else:
            assert k==0x60 and value in (0x8000,0xa061)
            self.reg[k]=value&0x7fff
            if value==0xa061: self.began=self.flash.ticks
            else: self.loader_visits.append((self.flash.ticks-self.began)*16//9)
            if value==0x8000 and self.disk.writes and self.disk.fault=="changed RAM":
                cpu.mem_write(BASE,b"\0")


class Boot(Initial):
    def __init__(self,disk):
        self.controller("")
        self.medium=disk
        f=disk.f
        self.session,self.ticket=f.session,f.ticket
        self.sym=f.sym
        self.poll=f.sym.get("poll_link")
        self.cpu=c=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        rw=UC_PROT_READ|UC_PROT_WRITE
        c.reg_write(UC_ARM_REG_CPSR,0xd3)
        c.reg_write(UC_ARM_REG_SP,0x99770000)
        c.reg_write(UC_ARM_REG_LR,0x99771111)
        # Keep low instructions immutable. The bridge may fill only
        # its working area, the mailbox and the fixed stage in upper RAM.
        c.mem_map(0,4096,UC_PROT_ALL)
        c.mem_write(START,f.first)
        c.mem_map(0x10f000,0x11000,rw)
        c.mem_write(0x10f000,b"\x93"*0x11000)
        c.mem_write(GATE,f.gate)
        c.mem_write(MARK,b"EHM2")
        c.mem_write(LOADER,f.image)
        c.mem_protect(0x10f000,4096,UC_PROT_READ|UC_PROT_EXEC)
        c.mem_protect(LOADER,32768,UC_PROT_READ|UC_PROT_EXEC)
        c.mem_map(BASE-4096,0x42000,rw)
        c.mem_write(BASE-4096,b"\xa3"*0x42000)
        c.mem_protect(BASE,0x10000,UC_PROT_ALL)
        c.mem_protect(f.sym["__app_start"],4096,UC_PROT_ALL)
        for page in [SYS,IO,TIMER,0xff000000,DMA,0xd0500000,0xd0702000]:
            c.mem_map(page,4096,rw)
        timer=Timer(c,disk)
        dog=Watchdog(c,"")
        history,_=attach(c,0,32,{},"",disk,trial=lambda: not disk.stage)
        self.board=SimpleNamespace(cpu=c,history=history,timer=timer,calls=[],watchdog=dog)
        level=0x24 if disk.fault=="plugged" else 0x21
        for address,val in {**CONTACTS,POWER:level,PLL:0x8c1d,SYS+0x10:0xffff}.items():
            c.mem_write(address,pack(val))
        if f.battery:
            # There is no USB mapping. Any access is a test failure.
            self.base=BASE
            self.vectors=[]
            self.pending=None
            self.reg={0x404:0}
            c.hook_add(UC_HOOK_CODE,self.vector,None,BASE,BASE+3)
        else:
            self.wire(c)
            self.observe(c,BASE)
        self.setup=[]
        self.low=[]
        self.pending_dma=set()
        c.hook_add(UC_HOOK_MEM_WRITE,self.low_write,None,0,4095)
        for page in [0xff000000,0xd0100000,DMA,0xd0500000,0xd0702000]:
            c.hook_add(UC_HOOK_MEM_WRITE|UC_HOOK_MEM_READ,self.initial,None,page,page+4095)
        if not f.battery:
            c.hook_add(UC_HOOK_CODE,self.link,None,f.sym["mini_link"],f.sym["mini_link"])
        c.hook_add(UC_HOOK_CODE,self.run_build,None,f.sym["__app_start"],f.sym["__app_start"])
        c.hook_add(UC_HOOK_CODE,self.skipped,None,0xc0,0xc0)
        c.emu_start(START,BASE,timeout=30000000,count=85000000)
        assert self.setup==SETUP and not timer.reg[0x60]
        assert c.mem_read(START,len(f.first))==f.first and c.mem_read(MARK,4)==b"EHM2"
        assert not self.writes and not self.vectors and not self.board.calls
        assert all(c.mem_read(a,4)==pack(v) for a,v in CONTACTS.items())
        if self.pc()==0xc0:
            assert c.reg_read(UC_ARM_REG_SP)==0x99770000 and c.reg_read(UC_ARM_REG_LR)==0x99771111
            assert not history or history[-1]=="off"
            assert all(0x1fc<=a<0x208 for a in self.low)
        else:
            assert self.pc()==BASE,(hex(self.pc()),bytes(c.mem_read(0x1fc,12)).hex())
            assert not self.low and c.mem_read(BASE,LIMIT)==f.stage[512:-1024]
            assert disk.writes==[disk.claim] and disk.data(disk.claim)[:4]==b"HMT1"
            assert history[-1]=="off" and history.count("off")==2 and history.count(24)==1
            assert c.mem_read(BASE+LIMIT,256)==b"\xa3"*256
            assert dog.refreshes and timer.mask[0x38]==1
        self.refreshes=dog.refreshes

    def initial(self,c,kind,addr,size,value,_):
        if kind==UC_MEM_READ:
            if addr in self.pending_dma:
                self.pending_dma.remove(addr)
                c.mem_write(addr,pack(0))
        elif not self.medium.stage:
            assert (addr,value)==SETUP[len(self.setup)]
            self.setup.append((addr,value))
            if addr in CHANNELS: self.pending_dma.add(addr)
        else:
            # Timer interrupt masks may change. The original eight-step
            # reset must never be repeated by a verified stage or restart.
            assert not self.medium.f.battery and 0xd0100000<=addr<0xd0101000

    def low_write(self,c,kind,addr,size,value,_):
        assert 0x1fc<=addr<=0x208-size
        if self.medium.stage:
            assert self.medium.f.battery
            assert self.board.calls==([] if self.medium.fault=="spare mismatch" else [1,2,1])
        self.low.append(addr)

    def skipped(self,c,pc,size,_):
        if self.medium.stage:
            assert self.medium.f.battery
            assert self.board.calls==([] if self.medium.fault=="spare mismatch" else [1,2,1])
        c.emu_stop()

    def run_build(self,c,pc,size,_):
        assert self.medium.stage and len(self.vectors)==len(self.board.calls)+1
        data=bytes(c.mem_read(pc,4096))
        self.board.calls.append(1+self.medium.f.builds.index(data))

    def link(self,c,pc,size,_):
        timer=self.board.timer
        assert self.board.history[-1]=="off" and not self.pending_dma
        if len(self.vectors)==1:
            assert c.mem_read(POWER,4)==pack(0x21)
            self.services_at_wait=self.board.watchdog.refreshes
            timer.wait=1
            timer.fast_skip=450
            if self.medium.fault=="stalled": timer.fault="frozen"
        else:
            assert timer.inserted and not timer.wait

    def enter(self):
        assert self.pc()==BASE and not self.medium.stage
        self.medium.stage=True
        self.advance(BASE)
        assert self.vectors==[BASE] and self.board.calls==[1]
        assert self.board.watchdog.refreshes>self.refreshes and not self.low


def check_rejections(disk):
    for fault in ("plugged","root","split","loop","overflow","tail","reserved",
                  "remap","body","torn","changed RAM","no journal","duplicate log",
                  "shared log","log in stage","moved journal","short log"):
        disk.clean(fault)
        link=Boot(disk)
        assert link.pc()==0xc0 and not link.vectors
        if fault in ("torn","changed RAM"):
            assert disk.writes==[disk.claim]
            disk.reboot()
            assert Boot(disk).pc()==0xc0 and not disk.writes
        else: assert not disk.writes
    print("PASS  Cable at power-on, broken chains, changed program, partial claim and RAM change")
    for fault in ("new serial","corrupt binding"):
        disk.clean(fault)
        link=Boot(disk)
        assert link.pc()==BASE
        if fault=="corrupt binding":
            link.cpu.mem_write(BASE-512,bytes(4))
        disk.stage=True
        link.cpu.emu_start(BASE,link.sym["mini_stop"],timeout=20000000,count=85000000)
        assert link.pc()==link.sym["mini_stop"] and not link.writes and not link.visits
        assert disk.writes==[disk.claim] and disk.journal()==disk.f.journal
        assert link.board.history[-1]=="off" and not link.board.timer.wait
        assert link.board.calls==[1]
    print("PASS  Missing, duplicate, short or shared log, changed volume and damaged handoff")
    disk.clean("long root")
    link=Boot(disk)
    fetch,claim=link.board.timer.loader_visits
    assert link.pc()==BASE and 2200000<fetch<3200000 and claim<2200000
    disk.clean("late root")
    late=Boot(disk)
    assert late.pc()==0xc0 and not disk.writes and late.board.timer.loader_visits[0]>=3200000
    print("PASS  Last root sector fits the larger fetch budget, slower card refused before claim")
    # Simulate loss at the very first stage instruction. The durable claim
    # must prevent a second attempt even though the stage wrote no report.
    disk.clean()
    assert Boot(disk).pc()==BASE and disk.journal()==disk.f.journal
    disk.reboot()
    assert Boot(disk).pc()==0xc0 and not disk.writes
    assert disk.check_host()==disk.f.journal
    print("PASS  Cut before first instruction, claimed file skipped on the next power-on")


def no_connection(disk):
    for fault in ("no cable","stalled"):
        disk.clean(fault)
        link=Boot(disk)
        link.enter()
        assert link.pc()==link.sym["mini_stop"] and not link.writes and not link.visits
        assert link.board.history[-1]=="off" and not link.board.timer.inserted
        services=link.board.watchdog.refreshes-link.services_at_wait
        if fault=="stalled": assert services==0 and link.board.timer.wait<=4100
        else: assert 95<=services<=100 and link.board.timer.wait<=12502
        journal=disk.check_host()
        check=card_reports(journal)
        assert not check["damaged"] and len(check["starts"])==1
        assert check["starts"][0][-1]["step"]=="staged"
        disk.reboot()
        assert Boot(disk).pc()==0xc0 and not disk.writes and disk.journal()==journal
    print("PASS  Missing cable and stalled timer preserve first report, no USB write or automatic retry")


def declined(disk, *, held=False):
    """The original loader can free a log in only one allocation map."""
    disk.clean("spare mismatch")
    cluster=825
    page=TABLE+SPAN+cluster//128
    p=4*(cluster%128)
    orig=disk.data(page)
    assert orig==disk.data(page-SPAN) and orig[p:p+4]==bytes(4)
    disk.changes[page]=stale=orig[:p]+pack(0xfffffff)+orig[p+4:]
    link=Boot(disk)
    assert link.pc()==BASE and disk.writes==[disk.claim]
    disk.stage=True
    c=link.cpu
    if held: link.board.timer.fault="held-timer"
    c.emu_start(BASE,link.sym["mini_stop"],timeout=120000000,count=500000000)
    assert link.vectors==[BASE] and not link.board.calls and not link.writes
    assert disk.writes==[disk.claim] and disk.journal()==disk.f.journal
    assert disk.data(page)==stale and disk.data(page-SPAN)==orig
    assert link.board.history[-1]=="off"
    if held:
        assert link.pc()==link.sym["mini_stop"] and not link.low
    else:
        assert link.pc()==0xc0 and link.low==[0x1fc,0x200,0x204]
        assert c.mem_read(0x1fc,12)==pack(0x14d)+pack(1)+pack(3)
        assert not link.board.timer.reg[0x60] and c.mem_read(PLL,4)==pack(0x8c1d)
        assert all(c.mem_read(a,4)==pack(v) for a,v in CONTACTS.items())
        assert c.reg_read(UC_ARM_REG_SP)==0x99770000 and c.reg_read(UC_ARM_REG_LR)==0x99771111
    disk.reboot()
    assert Boot(disk).pc()==0xc0 and not disk.writes
    assert disk.data(page)==stale and disk.data(page-SPAN)==orig
    print("PASS  Mismatched maps, intact journal,",
          "failed timer release prevents handback" if held else "explicit refusal returns to parent")


def battery(disk,*,power=0x21):
    link=Boot(disk)
    assert link.pc()==BASE and disk.f.battery
    disk.stage=True
    c=link.cpu
    c.mem_write(POWER,pack(power))
    c.emu_start(BASE,link.sym["mini_stop"],timeout=300000000,count=1500000000)
    assert link.pc()==0xc0,(hex(link.pc()),link.vectors,link.board.calls,link.board.history[-12:])
    assert link.vectors==[BASE]*3 and link.board.calls==[1,2,1]
    assert not link.writes and link.low==[0x1fc,0x200,0x204] and link.board.history.count("off")==5
    assert c.mem_read(link.sym["saved"],4)==pack(3)
    assert c.reg_read(UC_ARM_REG_SP)==0x99770000 and c.reg_read(UC_ARM_REG_LR)==0x99771111
    assert c.mem_read(START,len(disk.f.first))==disk.f.first and c.mem_read(MARK,4)==b"EHM2"
    assert all(c.mem_read(a,4)==pack(v) for a,v in CONTACTS.items())
    assert c.mem_read(PLL,4)==pack(0x8c1d) and link.board.timer.reg[0x60]==0
    assert link.board.timer.mask=={0x30:0,0x54:0,0x38:1,0x34:0}
    assert c.mem_read(0x1fc,8)==pack(0xe034a)+pack(26)
    assert c.mem_read(POWER,4)==pack(power)
    assert len(disk.writes)==27
    journal=disk.check_host()
    check=card_reports(journal)
    assert not check["damaged"] and [len(s) for s in check["starts"]]==[6,4,4]
    assert [s[0]["clock"] for s in check["starts"]]==[0x8c1d]*3
    assert c.mem_read(0x204,4)==pack(fingerprint(journal[25*512+44:25*512+44+4*32]))
    assert [s[3]["returned"] for s in check["starts"]]==[1,2,1]
    replay(disk,Boot)
    disk.reboot()
    assert Boot(disk).pc()==0xc0 and not disk.writes and disk.check_host()==journal
    (HERE/"battery.ref").write_bytes(disk.f.reference)
    (HERE/"battery.log").write_bytes(journal)
    print("PASS  Battery-only stage, no USB device, trial and fallback logged, cold retry skipped")


def phone():
    # The same sealed, fragmented volume, one simulated cable insertion and
    # a real Android debug client on the other end of the process pipes.
    from virtual_link import android
    with tempfile.TemporaryDirectory() as work:
        disk=Volume(work,fixtures())
        link=Boot(disk)
        link.enter()
        assert link.board.timer.inserted and not link.low
        reports=android(link,overlap=True)
        assert [r[0]["clock"] for r in reports]==[0x8c1d,0x8d1d,0x8d1d]
        assert [len(r) for r in reports]==[6,4,4] and len(link.commands)==12
        disk.reboot()
        assert Boot(disk).pc()==0xc0 and not disk.writes


def run():
    with tempfile.TemporaryDirectory() as work:
        # The real board reported 0x21 on entry and 0x20 later.
        disk=Volume(work,fixtures(battery=True))
        declined(disk)
        declined(disk,held=True)
        disk.clean()
        battery(disk,power=0x20)
    with tempfile.TemporaryDirectory() as work:
        disk=Volume(work,fixtures())
        assert disk.check_host()==disk.f.journal
        check_rejections(disk)
        no_connection(disk)
        disk.clean()
        link=Boot(disk)
        link.enter()
        assert link.pc()==link.poll and link.board.timer.inserted
        assert link.board.history.count("off")==3 and len(link.commands)==12
        link.enumerate()
        boot=status(link,link.session)
        assert boot.ready and boot.returned==1 and boot.steps[0]["clock"]==0x8c1d
        assert boot.steps[-1]["step"]=="staged"
        logs=[boot.steps]
        print("PASS  Signed high RAM handoff, closed card, delayed plug, first report over USB")
        for expected in [2,1]:
            restart(link,boot,link.ticket)
            boot=confirm(boot,status(link,link.session),expected)
            assert boot.steps[0]["clock"]==0x8d1d
            logs.append(boot.steps)
        assert link.vectors==[BASE]*3 and link.board.calls==[1,2,1]
        assert link.board.history.count("off")==5 and len(link.commands)==12
        assert not link.low
        journal=disk.check_host()
        assert len(disk.writes)==27
        assert card_reports(journal)=={"starts":logs,"damaged":[]}
        assert sum(map(len,logs))==14
        replay(disk,Boot)
        disk.reboot()
        assert Boot(disk).pc()==0xc0 and not disk.writes and disk.check_host()==journal
        (HERE/"chain.ref").write_bytes(disk.f.reference)
        (HERE/"chain.log").write_bytes(journal)
        print("PASS  Two USB restarts, 14 records from both transports, used program skipped on cold boot")


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run with assertions enabled")
    if sys.argv[1:]==["--android"]: phone()
    else: run()
