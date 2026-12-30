"""Pin-level model of the four-wire display ID command. No physical I/O."""
import struct
from unicorn import UC_MEM_READ
from virtual_panel import CS, DC

SDA, CLK, SELECT = 0x1000, 0x800, 0x400
CMD = 0x10


def pack(v):
    return struct.pack("<I", v)


class Identity:
    def __init__(self, cpu, replies):
        self.replies = replies
        self.finished = 0
        self.writes = 0
        self.sequence = []
        self.original = {addr: int.from_bytes(cpu.mem_read(addr,4), "little")
                         for addr in (DC, DC+4, DC+8, CS, CS+4, CS+8)}
        self.reg = self.original.copy()

    def io(self,cpu,access,addr,size,value,ctx):
        assert size == 4
        if access == UC_MEM_READ:
            if addr == CS-4:
                assert not self.reg[CS+4]&SDA and not self.reg[CS+8]&SDA
                assert not self.reg[CS]&(SELECT|CLK) and self.reg[DC]&CMD
                assert 9 <= self.clocks < 33 and self.bits == self.clocks-9
                sample = self.replies[self.finished] >> (23-self.bits)
                cpu.mem_write(addr,pack((sample&1)*SDA | 0x58a))
                self.bits += 1
            else:
                assert addr in self.reg,hex(addr)
                cpu.mem_write(addr,pack(self.reg[addr]))
            return
        self.writes += 1
        mask = {DC:CMD, CS:CLK|SELECT|SDA, CS+4:SDA, CS+8:SDA}
        assert addr in mask and not (self.original[addr]^value)&~mask[addr]
        last,self.reg[addr]=self.reg[addr],value
        if addr in (CS+4,CS+8):
            # Only give the pin back to the host after deselection.
            if value&SDA: assert self.reg[CS]&SELECT
            else: assert self.clocks == 8 and self.cmd == 4
        if addr != CS: return
        if last&SELECT and not value&SELECT:
            assert self.finished < len(self.replies)
            assert not self.reg[DC]&CMD
            self.bits = self.clocks = self.cmd = 0
        if not last&SELECT and value&SELECT:
            self.sequence.append((self.clocks,self.cmd,self.bits))
            self.finished += 1
        if value&SELECT or last&CLK or not value&CLK: return
        if self.clocks < 8:
            assert self.reg[CS+4]&self.reg[CS+8]&SDA and not self.reg[DC]&CMD
            self.cmd = self.cmd*2+bool(value&SDA)
        else:
            assert self.clocks < 33 and self.reg[DC]&CMD
            assert not (self.reg[CS+4]|self.reg[CS+8])&SDA
        self.clocks += 1

    def verify(self, complete=True):
        assert self.reg == self.original
        if complete:
            assert self.sequence == [(33,4,24)]*self.finished
