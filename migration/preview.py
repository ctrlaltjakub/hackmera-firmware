"""Synthetic preview path on a model GPCV2247. Track numbered test frames.

There is no image decoder, display, serial hardware or asset extraction.
The only generated image data is the scaler's own test pattern. We check the
guest's completed viewfinder row just before rotation, then track the job by
its output address as far as the display transfer. Rotation is not emulated.
"""
ENCODER = 0xd0700000
RESIZE = 0xd1300000
DMA = 0xd0300000
SCALER = 0xd1400000
PANEL = 0xc0090000
ROTATE = 0xc0240000
PARK = 0xf8500000


def surface(p):
    assert 0x200000 <= p <= 0x230000-25600 and not p & 31


class Preview:
    def __init__(self):
        self.queued = self.done = self.serial = self.number = 0
        self.patterns = {}
        self.jobs = {}
        self.displayed = []
        self.strips = 0
        self.armed = False

    def feed(self, board):
        # The second scaler generates a strip rather than a whole viewfinder
        # frame. Let the test withhold its completion independently.
        r = board.reg
        if not self.armed or not r.get(RESIZE, 0) & 1:
            return
        assert not board.get(0xd0100054) & 1
        board.set(RESIZE+0x84, 0x8000 | (0x20 << (self.strips & 1)))
        self.strips += 1
        board.pending.append(32)

    def frame(self, board):
        r = board.reg
        if not r.get(SCALER, 0) & 1:
            return
        assert not board.get(0xd0100054) & 2
        # Two alternating scaler destinations. The guest controls the
        # switch from a parked output to an actual RAM buffer.
        slot = self.number & 1
        self.number += 1
        p = r[SCALER+40+4*slot]
        if p != PARK:
            surface(p)
            assert r[SCALER+8] == 111 and r[SCALER+12] & 65535 == 79
            ink = bytes(((37*self.number+3) & 255, 128))
            self.patterns[p] = (self.number, ink)
            board.cpu.mem_write(p, ink*(112*80))
        # Include the preview latch and the paired full-size outputs.
        board.set(SCALER+0x84, 0x28000 | (0x40020 << slot))
        board.pending.append(31)

    def transfer(self, board, addr, control):
        mask = 1 << ((addr-DMA)//64)
        if control == 0x200:
            self.queued &= ~mask
            return
        r = board.reg
        src, dst, size = (r[addr+i] for i in (4,8,12))
        if dst == 0xc00e0004:
            assert control == 0x554d  # completion only, no audio read
        elif src == PANEL+16:
            assert control == 0x2498d and size == 25600
        else:
            assert control == 0x2454d and size == 25600 and dst == PANEL+8
            surface(src)
            if src in self.jobs:
                self.displayed.append(self.jobs.pop(src))
        self.queued |= mask

    def complete(self, board):
        if self.queued and not board.get(0xd0100030) & (1 << 8):
            self.done |= self.queued
            self.queued = 0
            board.pending.append(56)

    def rotate(self, board):
        r = board.reg
        src, dst = r[ROTATE], r[ROTATE+4]
        self.jobs.pop(dst, None)
        if src not in self.patterns:
            return
        surface(src)
        surface(dst)
        assert abs(src-dst) >= 25600
        assert r[ROTATE+8] == 160 and r[ROTATE+12] == 80
        label, ink = self.patterns.pop(src)
        row = bytes(board.cpu.mem_read(src+40*320, 320))
        assert row[48:272] == ink*112, (label, row.find(ink*32))
        self.jobs[dst] = label

    def io(self, board, addr, value):
        if value is not None:
            if addr in (ENCODER+0x12c4, ENCODER+0x12cc):
                # Both dimensions for this mode are multiples of 16.
                board.set(addr+20, value)
            elif DMA <= addr < DMA+256 and not addr & 63:
                self.transfer(board, addr, value)
            elif addr == DMA+0x1fc:
                self.done &= ~value
            elif addr == PANEL+8:
                self.serial = 1
            elif addr == ROTATE+20 and value:
                self.rotate(board)
        elif addr == DMA+0x1fc:
            board.set(addr, self.done)
        elif addr == PANEL+12:
            board.set(addr, 0x8000 | self.serial)
        elif addr == PANEL+16:
            self.serial = 0

    def shutter(self, board):
        get = board.get
        assert not get(ENCODER+0x23c0) & 1
        board.set(0xc0000040, 0x7f)
        board.advance(36, 68000)
        board.set(0xc0000040, 0xff)
        for _ in range(40):
            board.advance(11, 68000)
            if get(RESIZE) & 1:
                break
        assert not get(ENCODER+0x23c0) & 1
        assert get(RESIZE) & 1 and not self.strips
        assert [get(RESIZE+i)+1 for i in (32,36)] == [800,600]
        assert [(get(RESIZE+i) & 65535)+1 for i in (8,12)] == [960,720]
        strip = 960*32*3//2
        a, b = get(RESIZE+40), get(RESIZE+44)
        assert b-a == strip and 0x200000 <= a < b <= 0x800000-strip
        self.armed = True
        board.advance(19, 68000)
        assert self.strips and get(ENCODER+0x23c0) == 0x50a1
        assert get(ENCODER+0x2380) == a and get(ENCODER+0x238c) == 0x80000000 | strip
        assert get(ENCODER+0x23d8) == 960*720*3//2
        assert get(ENCODER+0x23c4) == 716800 and get(ENCODER+0x23e0) == 0x49
        assert [get(ENCODER+i) for i in (0x12c4, 0x12cc)] == [960,720]
