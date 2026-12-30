"""USB control transfers through emulated registers. Never opens a device."""
import struct
import zlib
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

BASE = 0xd1100000
SETUP, SENT, RECEIVED, TIMER, RESET = range(5)
IGNORED, PENDING, COMPLETE, ADDRESS, STALL = range(5)


def header(kind, op, value=0, index=0, n=0):
    return struct.pack("<BBHHH", kind, op, value, index, n)


def checksum(data):
    return struct.pack("<I", zlib.crc32(data))


class Endpoint:
    retained_mask = 0x1800
    def __init__(self, cpu, run):
        self.run = run
        self.setup = self.incoming = b""
        self.outgoing = bytearray()
        self.reg = {0x3bc: 0x20, 0x34c: 0, 0x350: 0, 0x404: self.retained_mask}
        self.t = 0
        self.sizes = []
        self.pending = None
        self.mask = self.ack = None
        cpu.mem_map(BASE, 4096)
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.io, None, BASE, BASE+4095)

    def io(self, cpu, kind, addr, size, value, _):
        off = addr-BASE
        assert size == 4 and off in (0x340,0x348,0x34c,0x350,0x354,0x3bc,0x400,0x404)
        if kind == UC_MEM_READ:
            if off == 0x348:
                assert len(self.setup) >= 4
                cpu.mem_write(addr, self.setup[:4])
                self.setup = self.setup[4:]
            elif off == 0x354:
                n = min(len(self.incoming), 4)
                assert n and self.mask == (1 << n)-1
                cpu.mem_write(addr, self.incoming[:n].ljust(4, b"\xaa"))
                self.incoming, self.mask = self.incoming[n:], None
            else:
                cpu.mem_write(addr, struct.pack("<I", self.reg[off]))
            return
        assert off != 0x348
        if off == 0x340:
            assert self.mask is None and value in (1, 3, 7, 15)
            self.mask = value
        elif off == 0x354:
            assert self.reg[0x34c] & 1 and self.mask
            n = self.mask.bit_length()
            assert value >> (8*n) == 0
            self.outgoing.extend(value.to_bytes(4,"little")[:n])
            self.mask = None
        elif off == 0x400:
            assert value in (8,16)
            self.ack = value
        elif off == 0x404:
            assert value & 0x1800 == self.retained_mask
        elif off == 0x34c:
            if value & 0x100:
                sending = bool(value & 1)
                assert self.ack == (16 if sending else 8)
                assert self.reg[0x404] & self.ack
                assert not self.pending and self.mask is None
                if sending:
                    assert value & 8 and len(self.outgoing) == self.reg[0x350] <= 64
                    self.sizes.append(len(self.outgoing))
                self.pending = "in" if sending else "out"
                self.ack = None
            value &= ~0x28  # one-shot FIFO readiness and consumption strobes
        elif off == 0x3bc:
            assert value == 0x21
        elif off == 0x350:
            assert not value or value == len(self.outgoing)
        self.reg[off] = value

    def event(self, event, delta=1):
        self.t = (self.t+delta) & 0xffffffff
        result = self.run(event, self.t)
        if result == STALL:
            assert self.reg[0x3bc] & 1
            self.pending = None
        return result

    def latch_setup(self, packet):
        assert len(packet) == 8
        self.setup = packet
        self.reg[0x3bc] &= ~1
        self.reg[0x34c] = 0
        self.reg[0x350] = 0
        self.mask = self.pending = self.ack = None
        self.incoming = b""
        self.outgoing.clear()
        self.sizes.clear()

    def start(self, packet):
        self.latch_setup(packet)
        result = self.event(SETUP)
        assert not self.setup
        return result

    def sent(self):
        assert self.pending == "in"
        self.outgoing.clear()
        self.pending = None
        return self.event(SENT)

    def push(self, data):
        assert self.pending == "out"
        self.pending = None
        self.incoming = data
        self.reg[0x350] = len(data)
        result = self.event(RECEIVED)
        assert result == STALL or not self.incoming
        return result

    def finish_read(self, length):
        result = bytearray()
        while self.pending == "in":
            result.extend(self.outgoing)
            assert len(result) <= length and len(self.sizes) < 10
            assert self.sent() == PENDING
        assert len(result) == length or self.sizes[-1] < 64
        assert self.push(b"") == COMPLETE
        return bytes(result)

    def transfer(self, packet, data=b""):
        if self.start(packet) == STALL:
            return None
        length = int.from_bytes(packet[6:8],"little")
        if packet[0] & 128 and length:
            return self.finish_read(length)
        assert len(data) == length
        for offset in range(0, length, 64):
            if self.push(data[offset:offset+64]) == STALL:
                return None
        assert not self.outgoing and self.sent() in (COMPLETE,ADDRESS)
        return b""

    def read(self, kind, op, val=0, idx=0, n=64):
        return self.transfer(header(kind, op, val, idx, n))

    def write(self, kind, op, val=0, idx=0, data=b""):
        return self.transfer(header(kind, op, val, idx, len(data)), data) is not None

    def enumerate(self):
        assert self.event(RESET) == COMPLETE
        device = self.read(0x80,6,0x100,n=255)
        assert len(device)==18 and device[7]==64
        for i in range(1,19):
            assert self.read(0x80,6,0x100,n=i) == device[:i]
        assert self.start(header(0,5,39)) == PENDING and self.run(ord("A"),0)==0
        assert self.read(0x80,6,0x100,n=8) == device[:8]
        assert self.run(ord("A"),0)==0  # new SETUP superseded address
        assert self.start(header(0,5,43)) == PENDING and self.run(ord("A"),0)==0
        assert self.sent() == ADDRESS and self.run(ord("A"),0)==43
        assert self.read(0x80,6,0x9999) is None
        assert self.read(0x80,6,0x302,0x409,255)[2:].decode("utf-16le") == "Hackmera Card"
        assert not self.write(0,5,128)
        assert self.write(0,9,1)
        assert self.read(0x80,8,n=1) == bytes([1])
        assert self.read(0xa1,0xfe,n=1) == bytes(1)
        assert self.event(SENT) == IGNORED

    def check_webcam(self):
        assert self.run(ord("V"),0)==1
        config = self.read(0x80,6,0x200,n=65535)
        assert len(config)==int.from_bytes(config[2:4],"little") and len(config)>128
        assert self.sizes==[64,64,len(config)-128]
        for n in (63,64,65,127,128,129):
            assert self.read(0x80,6,0x200,n=n)==config[:n]
        assert self.write(0,9,1)
        probe = self.read(0xa1,0x81,0x100,1,34)
        assert len(probe)==34 and self.write(0x21,1,0x100,1,probe[:26])
        assert self.write(0x21,1,0x200,1,probe) and self.write(1,11,1,1)
        assert self.run(ord("D"),0)==1

    def staging(self):
        assert self.run(ord("U"),0)==1
        def status():
            s = self.read(0xc0,0x49,1)
            assert s[:4]==b"HMA1" and checksum(s[:60])==s[60:]
            return s
        start = status()
        assert start[22:24]==bytes([0,1])
        ticket = bytes(range(16))
        image = b"HMX1"+bytes(4)+struct.pack("<II",2,4096)+bytes(4352-16)
        req = b"HMUP"+start[4:12]+struct.pack("<II",2,len(image))+ticket
        req += checksum(req)
        assert self.write(0x40,0x50,1,0,req)
        block = header(0x40,0x51,1,0,512)
        first = ticket+image[:496]
        for stop in range(8):
            assert self.start(block)==PENDING
            for i in range(stop):
                assert self.push(first[64*i:64*i+64])==PENDING
            # A different request aborts the partial transfer.
            assert status()[28:32]==bytes(4)
        for n in (0,1,63,65,513):
            assert self.start(block)==PENDING and self.push(bytes(n))==STALL
        assert self.start(header(0x40,0x51,1,0,513))==STALL
        self.t=0xffffff00
        assert self.start(block)==PENDING
        assert self.event(TIMER,999)==IGNORED and self.event(TIMER)==STALL
        assert status()[28:32]==bytes(4)
        for i,j in enumerate(range(0,len(image),496)):
            assert self.write(0x40,0x51,1,i,ticket+image[j:j+496])
            assert int.from_bytes(status()[28:32],"little")==min(j+496,len(image))
        assert status()[22]==2
        assert self.event(RESET)==COMPLETE and self.write(0,9,1)
        assert status()[22]==0
