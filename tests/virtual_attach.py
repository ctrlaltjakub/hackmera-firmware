"""Control-only attach on a powered, idle model. No host USB access."""
from collections import Counter
import json
from pathlib import Path
from unicorn import UC_MEM_READ
from control import status, restart, confirm
from virtual_link import Cable, POWER
from virtual_mini import word
from virtual_usb import BASE, RESET, SETUP, TIMER, header, STALL, PENDING, COMPLETE
from control import TAG, STATUS, RESTART
from report import fingerprint

OBSERVED = json.loads(Path("diagnostics/observed/usb-attach-9109.json").read_text())
OFFSETS = [int(x, 16) for x in OBSERVED["usb_offsets"]]
DEVICE, REQUEST, READY = 1<<27, 1<<29, 1<<30
A, B, CMD, DATA, OWNER, INIT, OUT, IN = 0, 0x10, 0x20, 0x24, 0x80, 0x140, 0x330, 0x500
EXAMPLE = bytes(0xa5 ^ i for i in range(6))


def measured(sample):
    return dict(zip(OFFSETS, (int(x,16) for x in sample["usb"]), strict=True))


class Initial(Cable):
    """The ordinary USB tests inherit a link. Here it must be established."""
    retained_mask = unrelated = 0

    def controller(self, fault, snapshot=None):
        self.fault = fault
        self.expect_stop = snapshot is not None or fault not in (
            "", "both ready", "lost B", "bad B", "stale B", "lost pulse")
        self.values = dict.fromkeys((A, B, CMD, DATA, OWNER, INIT, OUT, IN), 0)
        self.waits, self.slots = {}, {}
        self.reads = Counter()
        self.writes = []
        self.commands = []

    def __init__(self, lab, cold, fault="", snapshot=None):
        self.controller(fault,snapshot)
        medium = lab.Medium()
        medium.reads = 0
        self.cold = cold(medium, observed=True)

        def prepare(board):
            self.cold(board)
            c = board.cpu
            c.mem_write(lab.sym["lab_link"], b"HSU2")
            at = lab.sym["attach_fixture"]
            assert c.mem_read(at,16)==b"\xff"*4+bytes(12)
            if fault!="missing":
                c.mem_write(at,b"HMV2"+EXAMPLE)
            if fault=="profile": c.mem_write(at+7,b"\0")
            if fault=="reserved": c.mem_write(at+10,b"\1")
            if fault=="stale": c.mem_write(at+12,word.pack(1))
            if fault=="busy": self.values[OWNER]=1
            if fault=="queued": self.reg[0x400]=4
            if fault=="enabled": self.reg[0x404]=4
            if fault=="half ready": self.values[A]=DEVICE
            if snapshot is not None:
                self.unrelated=measured(snapshot)[0x400]&0x1000
                self.retained_mask=measured(snapshot)[0x404]&0x1800
                for offset,value in measured(snapshot).items():
                    if offset in self.values: self.values[offset]=value
                    elif offset in self.reg: self.reg[offset]=value

        super().__init__(lab, "absent" if fault=="absent" else "", medium=medium, prepare=prepare)

    def complete(self,cpu,off):
        if off==OWNER:
            if self.fault=="owner stuck": return
            self.values[off]=0
        elif off in (A,B):
            if (off==A and self.fault=="lost A") or (off==B and self.fault=="lost B"): return
            if off==B and self.fault=="bad B":
                self.values[off]=0xffffffff
                return
            self.values[off]|=READY
            if off!=B or self.fault!="stale B":
                self.values[off]&=~REQUEST
        elif off==CMD:
            if self.fault=="command stuck": return
            key=self.values[DATA]>>8
            if self.values[CMD]==7:
                self.slots[key]=self.values[DATA]&255
            else:
                self.values[DATA]|=self.slots[key] ^ int(self.fault=="mismatch")
            self.values[CMD]&=~1
            if self.fault=="cable": cpu.mem_write(POWER,word.pack(0x20))
        else:
            raise AssertionError(off)

    def io(self,cpu,kind,address,size,value,ctx):
        off=address-BASE
        assert self.board.history[-1]=="off" and size==4
        if kind!=UC_MEM_READ:
            self.writes.append((off,value))
        if off not in self.values:
            if off==0x404 and kind!=UC_MEM_READ and value:
                assert not self.waits and len(self.commands)==12
            return super().io(cpu,kind,address,size,value,ctx)
        if kind==UC_MEM_READ:
            self.reads[off]+=1
            if off in self.waits:
                self.waits[off]-=1
                if not self.waits[off]:
                    del self.waits[off]
                    self.complete(cpu,off)
            cpu.mem_write(address,word.pack(self.values[off]))
            # Check both transient and retained indications for port A.
            if off==A and self.fault!="both ready": self.values[off]&=~READY
            return

        assert not self.waits
        if off==OWNER:
            assert value==1<<18 and len(self.writes)==1
            self.waits[off]=3
        if off in (A,B) and value&REQUEST:
            assert self.values[off]==value&~REQUEST
            self.waits[off]=3
        if off==CMD:
            assert value in (5,7)
            self.commands.append((value,self.values[DATA]>>8))
            self.waits[off]=3
        if off==IN and not value and self.fault=="lost pulse": return
        self.values[off]=value

    def stopped(self):
        assert self.pc()==self.sym["mini_stop"] and not self.pending
        if self.visits: assert not self.reg[0x404]&29
        else: assert self.vectors==[0]


def overlap(lab, cold):
    link=Initial(lab,cold)
    link.enumerate()
    before=status(link,link.session)
    query=header(0xc0,STATUS,1,TAG,256)
    link.while_loading(lambda: link.waiting_setup(query))
    restart(link,before,link.ticket)
    # A queued read gets the completed trial, never the old report.
    response=link.waiting_report()
    assert response==link.read(0xc0,STATUS,1,TAG,256)
    trial=confirm(before,status(link,link.session),2)

    # Even a correct ticket and predicted next cycle cannot authorize a
    # command whose setup was sent before the card closed.
    command=header(0x40,RESTART,1,TAG,40)
    link.while_loading(lambda: link.waiting_setup(command))
    restart(link,trial,link.ticket)
    assert link.event(TIMER)==PENDING and link.pending=="out"
    body=b"HMRB"+link.session+word.pack(trial.cycle+1)+word.pack(trial.next_sector+4)+link.ticket
    assert link.push(body+word.pack(fingerprint(body)))==STALL
    back=confirm(trial,status(link,link.session),1)
    assert link.board.calls==[1,2,1]

    # Reconfiguration has no payload, so the same guard must apply on
    # the setup event itself. A subsequent fresh request still works.
    link.while_loading(lambda: link.waiting_setup(header(0,9,0)))
    restart(link,back,link.ticket)
    assert link.event(TIMER)==STALL and link.read(0x80,8,n=1)==b"\1"
    before=confirm(back,status(link,link.session),1)

    def bus_reset():
        link.waiting_setup(query)
        link.reg[0x400]|=1
    link.while_loading(bus_reset)
    restart(link,before,link.ticket)
    assert link.event(TIMER)==COMPLETE and not link.pending
    assert link.read(0xc0,STATUS,1,TAG,256) is None
    link.enumerate()
    confirm(before,status(link,link.session),1)
    assert link.board.calls==[1,2,1,1,1] and len(link.commands)==12
    print("PASS  Early report, queued restart and configuration refused, bus reset supersedes setup",flush=True)

    for flag in (8,16,128):
        link=Initial(lab,cold)
        link.enumerate()
        before=status(link,link.session)
        link.while_loading(lambda: link.reg.update({0x400:flag}))
        restart(link,before,link.ticket)
        link.stopped()
        assert link.reg[0x400]==flag and link.board.calls==[1,2]
    print("PASS  Pending data and unrelated work still prevent controller re-entry",flush=True)


def exercise(lab, cold):
    overlap(lab,cold)
    before,drive=OBSERVED["before_drive_start"],OBSERVED["drive_session"]
    reads=OBSERVED["during_direct_reads"]["samples"]
    assert before["snapshots"]==1 and drive["samples_per_connection"]==[10,10]
    assert sum(r["count"] for r in reads)==24
    assert (measured(before)[A],measured(before)[B])==(DEVICE|READY,DEVICE)
    active=measured(drive)
    assert (active[A],active[B])==(DEVICE,DEVICE|READY)
    for sample in [before,drive,*reads]:
        link=Initial(lab,cold,snapshot=sample)
        link.stopped()
        assert not link.writes and link.board.calls==[1]
    for fault in ("missing","profile","reserved","stale","busy","queued","enabled",
                  "half ready","absent"):
        link=Initial(lab,cold,fault)
        link.stopped()
        assert not link.writes
    print("PASS  All measured USB states, outstanding work and incomplete fixtures left untouched",flush=True)

    for fault in ("owner stuck","lost A","command stuck","mismatch","cable"):
        link=Initial(lab,cold,fault)
        link.stopped()
        assert not link.visits and not link.reg[0x404] and max(link.reads.values())<=4098
        if fault=="mismatch": assert link.commands==[(7,0),(5,0)]
    for fault in ("lost B","bad B","stale B","lost pulse"):
        link=Initial(lab,cold,fault)
        link.event(RESET)
        link.stopped()
        assert link.vectors==[0] and link.reads[B]<=4100
    link=Initial(lab,cold)
    link.setup=header(0x80,6,0x100,n=18)
    link.event(SETUP)
    link.stopped()
    assert link.vectors==[0] and len(link.setup)==8
    print("PASS  Controller timeout, failed readback, disconnect and pre-reset setup stop the link",flush=True)

    for fault in ("","both ready"):
        link=Initial(lab,cold,fault)
        assert link.commands==[(op,i) for i in range(6) for op in (7,5)]
        assert bytes(link.slots.values())==EXAMPLE
        link.event(TIMER)
        link.enumerate()
        if not fault: assert all(link.values[i]==active[i] for i in (A,B))
        report=status(link,link.session)
        assert report.ready and report.returned==1
        for expected in [2,1]:
            restart(link,report,link.ticket)
            report=confirm(report,status(link,link.session),expected)
        assert len(link.commands)==12 and link.board.calls==[1,2,1]
        assert link.vectors==[0,0,0] and link.cold.writes==link.cold.transitions
        assert [x for x in link.writes if x[0]==IN]==[(IN,1),(IN,0)]
        link.enumerate()
        assert status(link,link.session)==report and len(link.commands)==12
        assert [x for x in link.writes if x[0]==IN]==[(IN,1),(IN,0)]*2
    print("PASS  Initial USB setup once, both ready patterns, two restarts and a second bus reset",flush=True)

    for bad in (0,0xffffffff,DEVICE|REQUEST):
        link=Initial(lab,cold)
        link.enumerate()
        report=status(link,link.session)
        link.values[A]=bad
        restart(link,report,link.ticket)
        link.stopped()
        assert len(link.commands)==12 and link.board.calls==[1,2]
    print("PASS  Lost controller on re-entry stops before any further restart request",flush=True)
