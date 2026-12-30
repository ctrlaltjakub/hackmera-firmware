"""Card-backed shutter and shutdown test with original local camera images.

A fresh, sparse FAT32 volume provides the initial metadata. No user drive is
opened. All writes by the guest, including synthetic images, stay in RAM.
"""
from collections import deque
from hashlib import sha256
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from unicorn import UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC
from preview import DMA, ENCODER, RESIZE, Preview
from shooting import Camera, START, MENU, PHOTO
from startup import PROFILES

SLOT = 0xc0250000
SECTORS = 61071360
SECTOR = 512
CLUSTER = 64
# One 4:2:0 unit of vertical stripes. Four blocks alternate +128 and -128
# DC differences with no AC. Both chroma blocks are neutral. Repeat to
# cross a cluster boundary, avoiding any dependence on actual photo data.
SCAN = bytes.fromhex("fa02be7fafa02be7fa00") * (90*68) + b"\xff\xd9"


def blank():
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/"empty.img"
        with path.open("xb") as f:
            f.truncate(SECTORS*SECTOR)
        subprocess.run(["mkfs.fat", "-F", "32", "-s", str(CLUSTER), "-n", "TESTONLY", path],
                       capture_output=True, check=True, timeout=30)
        with path.open("rb") as f:
            # Sufficient for both allocation maps, directories and test files.
            return f.read(12 << 20)


class Card:
    sector_limit = 1024  # Still-image tests. The movie fixture explicitly reserves more.
    stuck_stop = False  # provider_check.py also exercises the timeout path.

    def __init__(self, base):
        self.base = base
        self.changes = {}
        self.first = int.from_bytes(base[14:16], "little")
        self.length = int.from_bytes(base[36:40], "little")
        self.root = self.first + 2*self.length
        assert base[13] == CLUSTER and base[16] == 2 and not base[40] & 128
        assert self.root + 10*CLUSTER < len(base)//SECTOR
        assert int.from_bytes(base[44:48], "little") == 2
        a, b = self.first*SECTOR, (self.first+self.length)*SECTOR
        assert base[a:b] == base[b:self.root*SECTOR]
        self.reply, self.data = deque(), deque()
        self.status = 0
        self.block = self.operation = None
        self.commands = []

    def read(self, sector):
        if sector in self.changes:
            return self.changes[sector]
        return self.base[sector*SECTOR:(sector+1)*SECTOR].ljust(SECTOR, b"\0")

    def io(self, board, offset, write, value):
        if write:
            if offset == 20:
                self.status &= ~value
            elif offset == 8 and value & 128:
                self.command(value, board.get(SLOT+12))
            else:
                assert offset in (8,12,24,28,32,36,40,44), (offset, hex(value), self.commands[-2:])
        elif offset == 8 and not self.stuck_stop and board.get(SLOT+8) == 0x40:
            # v008 waits for this standalone request to clear before CMD12
            # (0x2b258, called from 0x27408). Leaving it latched forces a
            # timeout and can drop a later FAT write. Completion on the first
            # poll models success only, not a measured controller latency.
            board.set(SLOT+8, 0)
        elif offset == 20:
            board.set(SLOT+20, self.status | (64 if self.reply else 0) | (128 if self.data else 0))
        elif offset == 16:
            board.set(SLOT+16, self.reply.popleft())
        elif offset == 4:
            board.set(SLOT+4, self.data.popleft() if self.data else 0)
            if not self.data:
                self.status |= 8

    def command(self, value, arg):
        code = value & 63
        self.commands.append(code)
        self.status = 4
        self.data.clear()
        self.reply.clear()
        if code == 0:
            return
        if code in (8, 55, 41, 3):
            self.reply.append({8:0x1aa, 55:0x920, 41:0xc0ff8000, 3:0xcafe0000}[code])
        elif code == 2:
            self.reply.extend((0x1234,2,3,4))
        elif code == 9:
            cap = SECTORS//1024 - 1
            self.reply.extend((0x40000032,0x90000 | (cap >> 16),(cap & 65535) << 16,0))
        elif code in (7,12,13,16,6):
            self.reply.append(0x900)
            if value & 256:
                self.data.extend([0]*16)
            if code == 12:
                self.operation = None
        elif code == 51:
            self.reply.append(0x920)
            self.data.extend((0x502,0))
        else:
            assert code in (17,18,24,25) and arg < SECTORS
            self.operation = code
            self.block = arg
            self.reply.append(0x900)
            self.status |= 256 if code >= 24 else 128

    def transfer(self, board, port, value):
        src, dst, words = (board.get(port+i) for i in (4,8,12))
        if dst != SLOT and src != SLOT+4:
            return False
        write = dst == SLOT
        assert value == (0x2654d if write else 0x2698d)
        assert self.operation in ((24,25) if write else (17,18))
        # v008 playback requested up to 153 sectors in one CMD18 when
        # reading a real six-second clip. Keep the old write bound and
        # continue to validate the mode, RAM destination and card extent.
        limit = 256 if self.operation == 18 else 128
        assert not words % 128 and 0 < words <= 128*limit
        count = words//128
        assert count == 1 or self.operation in (18,25)
        p = src if write else dst
        assert 0x100000 <= p <= 0x800000 - words*4 and not p & 3
        assert 0 <= self.block <= SECTORS-count
        for i in range(count):
            at = p+i*SECTOR
            sector = self.block+i
            if write:
                self.changes[sector] = bytes(board.cpu.mem_read(at, SECTOR))
                assert len(self.changes) <= self.sector_limit
            else:
                board.cpu.mem_write(at, self.read(sector))
        self.block += count
        # A single-block command ends at its one data transfer. Only a
        # multiblock read/write stays selected until an explicit CMD12.
        if self.operation in (17, 24):
            self.operation = None
        self.status = 4 | 8 | 256
        board.preview.queued |= 1 << ((port-DMA)//64)
        return True

    def entry(self, directory, name, *, limit=10):
        for i in range(CLUSTER):
            sector = self.read(directory+i)
            for k in range(0, SECTOR, 32):
                row = sector[k:k+32]
                if row[:11] == name:
                    cluster = int.from_bytes(row[26:28],"little") | int.from_bytes(row[20:22],"little") << 16
                    assert 3 <= cluster <= limit
                    return self.root + CLUSTER*(cluster-2), int.from_bytes(row[28:32],"little")
        raise AssertionError(name)

    def read_file(self, directory, name, maximum):
        """Read a small test file via the guest's primary FAT, without repair."""
        start, size = self.entry(directory, name, limit=127)
        assert 0 < size <= maximum
        cluster = (start-self.root)//CLUSTER+2
        data = bytearray()
        seen = set()
        table = self.read(self.first)
        while len(data) < size:
            assert 3 <= cluster < 128 and cluster not in seen
            seen.add(cluster)
            sector = self.root + (cluster-2)*CLUSTER
            for i in range(CLUSTER):
                data += self.read(sector+i)
            cluster, = struct.unpack_from("<I", table, 4*cluster)
            cluster &= 0xfffffff
        assert cluster >= 0xffffff8
        return bytes(data[:size])

    def verify(self, number, existing):
        dcim, _ = self.entry(self.root, b"DCIM       ")
        self.entry(self.root, b"SPIDCIM    ")
        sector, length = self.entry(dcim, b"PICT0001JPG" if existing else b"PICT0000JPG")
        header = 624 if number == 12 else 1424
        assert SECTOR*CLUSTER < length == header + len(SCAN) < SECTOR*CLUSTER*2
        cluster = (sector-self.root)//CLUSTER+2
        table = self.read(self.first)
        assert struct.unpack_from("<II", table, 4*cluster) == (cluster+1, 0xfffffff)
        assert sector == self.root + (5 if existing else 3)*CLUSTER
        if existing:
            start = (self.root+3*CLUSTER)*SECTOR
            assert not any(i in self.changes for i in range(start//SECTOR,start//SECTOR+2*CLUSTER))
        picture = b"".join(self.read(sector+i) for i in range(CLUSTER*2))[:length]
        assert picture[header:] == SCAN
        prefix = bytearray(picture[:header])
        if header == 1424:
            for field in (0x36c,0x50a,0x51e):
                prefix[field:field+19] = bytes(19)
        # Compare with the Android gallery's existing read-only format hints.
        expected = ("f69f612f151058f9e025d3a3c8456fd96cc60389dfe73182e9a489e424743b5f" if number == 12 else
                    "74e45dbc8ad30761dc0d7eeaf72a8ecf544df0eb9cf1c36f629f5d60228ca518")
        assert sha256(prefix).hexdigest() == expected
        subprocess.run(["python3", "-I", "-c",
                        "import sys,io; from PIL import Image; im=Image.open(io.BytesIO(sys.stdin.buffer.read())); "
                        "sys.exit(0 if im.size==(1440,1080) and im.getextrema()==((128,224),)*3 else 1)"],
                       input=picture, check=True, timeout=10)
        return header

    def differences(self):
        changed = sorted(k for k in self.changes if self.first <= k < self.root)
        assert changed and all(k < self.first+self.length for k in changed)
        stale = set()
        for k in changed:
            a = struct.unpack("<128I", self.read(k))
            b = struct.unpack("<128I", self.read(k+self.length))
            for i, (x, y) in enumerate(zip(a,b)):
                if x != y:
                    assert y == 0 and (x == (k-self.first)*128+i+1 or x >= 0xffffff8)
                    stale.add((k-self.first)*128+i)
        return stale

    def populated(self):
        # New in-memory fixture for a second, independent run. Both tables
        # start out consistent. There is no physical or writable image here.
        data = bytearray(self.base)
        for k, buf in self.changes.items():
            assert k < len(data)//SECTOR
            data[k*SECTOR:(k+1)*SECTOR] = buf
        a, b = self.first*SECTOR, (self.first+self.length)*SECTOR
        data[b:self.root*SECTOR] = data[a:b]
        return bytes(data)

class Photo(Preview):
    def __init__(self):
        super().__init__()
        self.sent = False
        self.closing = False
        self.flags = 0

    def rotate(self, board):
        # The shutdown overlay replaces the test viewfinder.
        if not self.closing:
            super().rotate(board)

    def io(self, board, addr, value):
        if addr == ENCODER+0x23e4:
            if value is None:
                board.set(addr, self.flags)
            else:
                self.flags &= ~value
            return
        super().io(board, addr, value)
        if addr == ENCODER+0x12cc and value == 1080:
            # At setup the legacy encoder sizes its transfer from this word.
            board.set(ENCODER+0x12e0, 1088)
        if addr == ENCODER+0x23c0 and value == 0x50a1:
            board.set(ENCODER+0x12e0, 1080)

    def feed(self, board):
        if self.strips != 34 or self.sent:
            return super().feed(board)
        assert not board.get(0xd0100030) & (1 << 9)
        assert board.get(ENCODER+0x23c0) == 0x50a1
        assert board.get(ENCODER+0x23e0) == 0x49
        p = board.get(ENCODER+0x23cc)
        assert 0x200000 <= p <= 0x800000-716800 and not p & 31
        board.cpu.mem_write(p, SCAN)
        board.set(ENCODER+0x23f4, len(SCAN))
        self.flags = 1
        board.set(RESIZE+0x84, 0x28000)
        board.pending.extend((32,55))
        self.sent = True
        self.armed = False


class Guest(Camera):
    def __init__(self, number, path, base):
        super().__init__(number, path)
        self.preview = Photo()
        self.card = Card(base)
        self.power = 0
        self.stopped = 0
        self.clock_changes = []

    def io(self, cpu, kind, addr, size, value, data):
        write = kind == UC_MEM_WRITE
        if addr == 0xd000005c and write:
            self.clock_changes.append((value, len(self.card.commands)))
        if SLOT <= addr < SLOT+128:
            return self.card.io(self, addr-SLOT, write, value)
        if write and DMA <= addr < DMA+256 and not addr & 63 and value != 512:
            if self.card.transfer(self, addr, value):
                return
        if self.power:
            if addr == 0xd0000068 and not write:
                self.set(addr, self.power)
            if addr == 0xd0000028 and write and value == 0x8003:
                self.stopped += 1
        super().io(cpu, kind, addr, size, value, data)

    def shoot(self, number, existing):
        # Apply the early values observed on one v008 unit to all three
        # virtual programs. Only v008 has a measured physical counterpart.
        self.set(0xd000005c,0x8c1d)
        self.set(0xd0000010,0xffff)
        _, _, main, root, _, display = PROFILES[number]
        for target in (main,root,display):
            self.advance(1,6000000,target)
        self.advance(230,60000,self.ui)
        self.advance(700)
        assert self.states == [START,MENU]
        assert len(self.clock_changes)==2 and self.clock_changes[0]==(0x8d1d,0)
        final,commands=self.clock_changes[1]
        assert final==0x8f1d and commands>0 and self.get(0xd0000010)==0xfe7f
        assert {0,8,55,41,2,3,7,9,13,51,6,17}.issubset(self.card.commands)
        self.button(2,38,160)
        self.stream = True
        self.advance(136,66000)
        assert self.states == [START,MENU,PHOTO]
        assert len(self.preview.displayed) >= 6
        self.set(0xc0000040,0x7f)
        self.advance(36)
        self.set(0xc0000040,0xff)
        for _ in range(40):
            self.advance(11)
            if self.get(RESIZE) & 1:
                break
        assert self.get(RESIZE) & 1 and not self.get(ENCODER+0x23c0) & 1
        assert [self.get(RESIZE+i)+1 for i in (32,36)] == [800,600]
        assert [(self.get(RESIZE+i)&65535)+1 for i in (8,12)] == [1440,1080]
        a, b = self.get(RESIZE+40), self.get(RESIZE+44)
        strip = 1440*32*3//2
        assert b-a == strip and 0x200000 <= a < b <= 0x800000-strip
        self.preview.armed = True
        self.advance(19)
        assert self.get(ENCODER+0x2380) == a
        assert self.get(ENCODER+0x238c) == 0x80000000 | strip
        assert self.get(ENCODER+0x23d8) == 34*strip
        assert self.get(ENCODER+0x23c4) == 716800
        assert [self.get(ENCODER+i) for i in (0x12c4,0x12cc,0x12d8,0x12e0)] == [1440,1080]*2
        before = len(self.preview.displayed)
        self.advance(336)
        assert self.preview.sent and not self.preview.flags and self.preview.strips == 34
        assert self.mode == PHOTO and len(self.preview.displayed) >= before+6
        assert not self.get(ENCODER+0x23c0) & 1
        header = self.card.verify(number, existing)
        stale = self.card.differences()
        self.preview.closing = True
        self.power = 33
        self.advance(290)
        self.power = 32
        self.advance(160)
        assert self.stopped == 2 and not self.get(SLOT+24) & 2048
        pc = self.cpu.reg_read(UC_ARM_REG_PC)
        self.advance(2)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == pc
        assert self.card.differences() == stale == ({7,8} if existing else {3,4,5,6})
        print(f"PASS  v{number:03} {'populated' if existing else 'fresh'} FAT32, decoded 1440x1080, "
              f"{header}-byte header, preview resumed, {len(stale)} stale file map entries at shutdown")


def entry_power(number, path, empty):
    """Compare the original continuation with different inputs at its own check.

    The scheduler starts after the signed stage gives back the processor.
    Its ticks do not include time spent in the independent test.
    """
    for level in (0x20,0x21,0x24):
        g = Guest(number,path,empty)
        g.set(0xd000005c,0x8c1d)
        g.set(0xd0000010,0xffff)
        g.power = level
        _, _, main, root, _, display = PROFILES[number]
        for target in (main,root,display):
            g.advance(1,6000000,target)
        for i in range(850):
            if i:
                g.signal()
            g.advance(1,60000)
            if g.stopped or g.mode == MENU:
                break
            if level == 0x21 and g.get(g.clock) >= 80:
                g.power = 0x20
        if level == 0x20:
            assert g.states == [START] and g.stopped == 2
            pc = g.cpu.reg_read(UC_ARM_REG_PC)
            g.advance(2)
            assert pc == g.cpu.reg_read(UC_ARM_REG_PC)
        else:
            assert g.states == [START,MENU] and not g.stopped
    print(f"PASS  v{number:03} released Power requests shutdown, held Power or cable reaches menu")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    empty = blank()
    for number in PROFILES:
        variable = f"LEGACY{number}"
        if number == 6 and variable not in os.environ:
            continue
        path = Path(os.environ[variable])
        entry_power(number, path, empty)
        first = Guest(number, path, empty)
        first.shoot(number, False)
        Guest(number, path, first.card.populated()).shoot(number, True)
