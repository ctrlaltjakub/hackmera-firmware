"""Send ordinary USB control packets to the polling ARM program.

Keep one uninterrupted CPU, RAM, SD medium and USB controller per session.
Only the ARM reset branch can start a subsequent boot.
"""
import os
import struct
from unicorn import UC_HOOK_CODE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC
from virtual_mini import word
from virtual_usb import (Endpoint, BASE, header, RESET, SETUP, SENT, RECEIVED,
                         TIMER, PENDING, COMPLETE, STALL)
from board_samples import connected
from control import TAG, RESTART, STATUS

POWER = 0xd0000068


class Cable(Endpoint):
    unrelated = 0x1000
    expect_stop = False
    def __init__(self, lab, fault="", medium=None, enabled=True, prepare=None):
        self.sym = lab.sym
        self.poll = self.sym["poll_link"]
        self.medium = medium or lab.Medium()
        self.board = lab.boot(self.medium, update=True, invalid=fault)
        self.cpu = c = self.board.cpu
        self.session = os.urandom(8)
        self.ticket = os.urandom(16)
        self.wire(c)
        c.mem_write(POWER, word.pack(connected()[POWER]))
        address = self.sym["lab_link"]
        assert c.mem_read(address, 44)==b"\xff"*4+bytes(40)
        if enabled:
            # Reserved for this test machine only. No host USB path.
            c.mem_write(address, struct.pack("<4sHH8s16s", b"HSU1", 0xfefe, 0xfdfd,
                                              self.session, self.ticket))
        self.observe(c, 0)
        if prepare:
            prepare(self.board)
        self.advance(self.board.entry)
        assert len(self.vectors)==1
        assert self.pc()==(self.poll if enabled and not self.expect_stop else self.sym["mini_stop"])

    def wire(self, c):
        self.vectors = []
        self.visits = 0
        self.extra = 0
        self.saved = None
        super().__init__(c, self.run_event)
        self.reg[0x400] = self.unrelated

    def observe(self, c, base):
        self.base = base
        c.hook_add(UC_HOOK_CODE, self.vector, None, base, base+3)
        c.hook_add(UC_HOOK_CODE, self.wait, None, self.poll, self.poll)

    def pc(self):
        return self.cpu.reg_read(UC_ARM_REG_PC)

    def vector(self, c, pc, n, _):
        assert pc==self.base and not self.pending
        if self.vectors:
            assert self.board.history[-1]=="off"
            assert not self.board.timer.reg[0x60] and not self.reg[0x404]&29
        self.vectors.append(pc)

    def wait(self, c, pc, n, _):
        if self.skip:
            self.skip = False
        else:
            self.visits += 1
            c.emu_stop()

    def advance(self, pc):
        self.skip = pc==self.poll
        self.cpu.emu_start(pc, self.sym["mini_stop"], timeout=120000000, count=500000000)
        assert self.pc() in (self.poll,self.sym["mini_stop"]),hex(self.pc())
        assert self.reg[0x400]&0x1000==self.unrelated
        assert self.reg[0x404]&0x1800==self.retained_mask

    def io(self, cpu, kind, addr, size, value, ctx):
        off = addr-BASE
        if off==0x400:
            if kind==UC_MEM_READ:
                cpu.mem_write(addr, word.pack(self.reg[off]))
            else:
                assert value and not value&~29
                self.reg[off] &= ~value
                if value in (8,16):
                    self.ack = value
            return
        return super().io(cpu,kind,addr,size,value,ctx)

    def while_loading(self, callback):
        """One host event after the restart ACK but before the card closes."""
        entry = self.sym["__app_start"]
        def arrive(cpu, pc, size, _):
            cpu.hook_del(hook)
            assert not self.pending and not self.reg[0x404]&29
            assert self.board.history[-1]!="off"
            callback()
        hook = self.cpu.hook_add(UC_HOOK_CODE, arrive, None, entry, entry)

    def waiting_setup(self, packet):
        # The controller latches a new SETUP while the CPU is busy.
        assert not self.reg[0x400]&29
        self.latch_setup(packet)
        self.reg[0x34c] = 2
        self.reg[0x400] |= 4

    def waiting_report(self):
        assert self.board.history[-1]=="off" and self.pc()==self.poll
        assert self.reg[0x400]&4 and self.event(TIMER)==PENDING
        assert not self.setup and self.pending=="in"
        return self.finish_read(256)

    def run_event(self, event, t):
        assert self.pc()==self.poll
        old = len(self.vectors)
        assert self.reg[0x404]&5==5
        flag = {RESET:1,SETUP:4,SENT:16,RECEIVED:8,TIMER:0}[event]
        assert self.reg[0x404]&flag==flag
        self.reg[0x400] |= flag | self.extra
        self.extra = 0
        if event==RESET:
            self.pending = None
            self.outgoing.clear()
            self.reg[0x34c]=0
            self.reg[0x3bc]&=~1
        if event==SETUP: self.reg[0x34c] |= 2
        if event==RECEIVED: self.reg[0x34c] |= 64
        if event==SENT: self.reg[0x34c] &= ~16
        self.advance(self.poll)
        if len(self.vectors)>old:
            assert event==SENT and len(self.vectors)==old+1
        if self.reg[0x3bc]&1: return STALL
        return PENDING if self.pending else COMPLETE

    def enumerate(self):
        assert self.event(RESET)==COMPLETE
        d = self.read(0x80,6,0x100,n=255)
        assert len(d)==18 and d[7]==64 and d[8:12]==bytes.fromhex("fefefdfd")
        assert self.read(0x80,6,0x100,n=8)==d[:8]
        assert self.read(0x80,6,0x301,0x409,255)[2:].decode("utf-16le")=="Hackmera startup lab"
        assert self.write(0,5,43)
        cfg=self.read(0x80,6,0x200,n=64)
        assert len(cfg)==18 and cfg[4]==1 and cfg[13:15]==bytes([0,255])
        assert self.read(0xc0,0x6a,1,TAG,256) is None
        assert self.write(0,9,1)
        assert self.read(0x80,8,n=1)==bytes([1])
        assert self.read(0xa1,0xfe,n=1) is None

    def write(self,kind,op,val=0,idx=0,data=b""):
        if op==RESTART:
            self.saved = data
        return super().write(kind,op,val,idx,data)


def android(c, *, overlap=False):
    """Private, disposable process pipes for the Android JVM test only."""
    from report import fingerprint, card_reports
    import sys
    c.enumerate()
    i,o=sys.stdin.buffer,sys.stdout.buffer
    pair=struct.pack("<4sHH8s16s",b"HML1",0xfefe,0xfdfd,c.session,c.ticket)
    o.write(pair+word.pack(fingerprint(pair)))
    o.flush()
    def during_boot():
        # Acknowledge the write before completing the new boot. Use the
        # next actual client read to exercise the latched setup path.
        o.write(b"\1")
        o.flush()
        op,value,index,n=struct.unpack(">BHHH",i.read(7))
        assert (op,value,index,n)==(STATUS,1,TAG,256)
        c.waiting_setup(header(0xc0,op,value,index,n))

    while message:=i.read(7):
        op,value,index,n=struct.unpack(">BHHH",message)
        assert value==1 and index==TAG
        if op==0x6a and n==256:
            reply=c.read(0xc0,op,value,index,n)
            o.write(struct.pack(">H",len(reply))+reply)
        elif op==0x6b and n==40:
            body=i.read(n)
            assert len(body)==n
            if overlap:
                c.while_loading(during_boot)
                assert c.write(0x40,op,value,index,body)
                reply=c.waiting_report()
                o.write(struct.pack(">H",len(reply))+reply)
            else:
                o.write(bytes([int(c.write(0x40,op,value,index,body))]))
        else:
            raise ValueError("Unexpected startup test operation")
        o.flush()
    assert c.vectors==[c.base]*3 and c.board.calls==[1,2,1]
    result=card_reports(c.medium.check_host())
    assert len(result["starts"])==3 and not result["damaged"]
    return result["starts"]
