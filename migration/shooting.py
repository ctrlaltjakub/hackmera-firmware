"""Replay a button press from reset using a local reference image only.

The CPU runs the guest scheduler, key scanner, sensor setup and mode switch.
There is no physical I/O. No visual or audio assets are exported. Controller
responses represent simplified completion events, never real-time behavior.
"""
from collections import deque
import os
from pathlib import Path
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_SPSR, UC_ARM_REG_LR,
                               UC_ARM_REG_PC)
from preview import Preview
from startup import PROFILES, RW, reference, word

# Observed locations of the scheduler's counter, UI dispatch and mode word.
TASKS = {
    6: (0x1a20b8, 0x25668, 0x110d1e),
    8: (0x1a2178, 0x25674, 0x110dde),
    12: (0x1a1e78, 0x25674, 0x110ade),
}
EXTRA = (0xc0010000, 0xc0090000, 0xc0240000, 0xd0400000, 0xd0401000,
         0xd0402000, 0xd0403000, 0xd0404000, 0xd0700000, 0xd0701000, 0xd0703000, 0xd0704000,
         0xd0800000, 0xd0f00000, 0xd1300000, 0xd1400000)
START, MENU, PHOTO, VIDEO = 0x100, 0x10d, 0x102, 0x101
ISP, SPI = 0xd0800000, 0xc0010000


class Sensor:
    """An acknowledging sink. Count bus transactions without storing settings."""
    def __init__(self, number):
        self.address, self.length = (0x36, 4) if number == 12 else (0x3c, 3)
        self.last = 6
        self.count = 0
        self.active = False
        self.ack = False

    def latch(self, value, direction):
        prior, self.last = self.last, value & 6
        if prior == 6 and self.last == 2:
            assert not self.active
            self.active = True
            self.index = self.bits = self.byte = 0
        elif prior == 2 and self.last == 6 and self.active:
            assert self.index == self.length and self.bits == 1
            self.count += 1
            self.active = self.ack = False
        elif self.active and not prior & 2 and value & 2:
            self.ack = self.bits == 8
            if self.ack:
                assert not direction & 4
                if not self.index:
                    assert self.byte == self.address << 1  # write only
                self.index += 1
                self.byte = self.bits = 0
            else:
                assert direction & 4
                self.byte = self.byte * 2 + ((value >> 2) & 1)
                self.bits += 1


class Storage:
    """RAM-only scratch sectors. Guest settings cannot change the input image."""
    def __init__(self, image, version):
        self.data = bytearray(image.ljust(0x200000, b"\xff"))
        self.version = version
        self.preference_pages = []
        self.fifo = bytearray()
        self.pending = False
        self.left = 0

    def write(self, offset, value, registers):
        if offset == 20:
            assert self.left
            self.data[self.pos] &= value & 255
            self.pos += 1
            self.left -= 1
        if offset != 4 or not value & 255:
            return
        assert not self.left and not self.fifo
        cmd = value & 255
        addr = registers[SPI+16] << 16 | registers[SPI+12]
        n = registers[SPI+32]
        if cmd == 3:
            assert n == 256 and addr + n <= len(self.data)
            self.fifo[:] = self.data[addr:addr+n]
        elif cmd == 5:
            assert n == 4
            self.fifo[:] = bytes([2 if self.pending else 0]) * n
        elif cmd == 6:
            self.pending = True
        else:
            assert self.pending and not n
            self.pending = False
            if cmd == 32:
                assert addr == 0x17f000
                self.data[addr:addr+4096] = b"\xff"*4096
            else:
                assert cmd == 2 and registers[SPI+28] == 256, (cmd, hex(addr))
                if addr not in (0x17f000, 0x17f100):
                    # The v008 replug trace appends a second 512-byte
                    # preferences record, one 256-byte page at a time.
                    index = len(self.preference_pages)
                    assert index < (4 if self.version == 8 else 2)
                    assert addr == 0x170000 + 256*index, hex(addr)
                    if index >= 2:
                        assert self.data[addr:addr+256] == b"\xff"*256
                    self.preference_pages.append(addr)
                self.left, self.pos = 256, addr

    def read(self):
        assert len(self.fifo) >= 4
        value = int.from_bytes(self.fifo[:4], "little")
        del self.fifo[:4]
        return value


class Camera:
    def __init__(self, number, path):
        image, self.cpu = reference(number, path)
        self.preview = Preview()
        self.reply = 0x009109
        self.storage = Storage(image, number)
        self.sensor = Sensor(number)
        self.clock, self.ui, self.state = TASKS[number]
        self.mode = 0
        self.states = []
        self.pending = deque()
        self.reg = {}
        self.flags = {ISP+0x164: 0, ISP+0x67c: 0, ISP+0x248: 0}
        self.timer = self.serial = self.scans = self.frames = 0
        self.sd_wait = self.stream = False
        self.cropped = None
        for page in EXTRA:
            self.cpu.mem_map(page, 4096, RW)
        for addr, value in ((0xc0000020, 30), (0xc0000040, 255), (0xc0000080, 255),
                            (0xc00000a0, 255), (0xd0000088, 0xa12b), (0xd000008c, 0x2495)):
            self.set(addr, value)
        self.cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.io, None,
                          0xc0000000, 0xffffffff)
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, self.transition, None, self.state, self.state+1)
        self.cpu.reg_write(UC_ARM_REG_CPSR, 0xd3)

    def set(self, addr, value):
        self.cpu.mem_write(addr, word(value))

    def get(self, addr):
        return int.from_bytes(self.cpu.mem_read(addr, 4), "little")

    def transition(self, cpu, kind, addr, size, value, _):
        if addr == self.state and size == 2:
            self.states.append(value)
            self.mode = value

    def io(self, cpu, kind, addr, size, value, _):
        self.preview.io(self, addr, value if kind == UC_MEM_WRITE else None)
        if kind == UC_MEM_WRITE:
            self.reg[addr] = value
            if SPI <= addr < SPI+64:
                self.storage.write(addr-SPI, value, self.reg)
            elif addr == 0xc0000024:
                self.sensor.latch(value, self.reg.get(addr+4, 0))
            elif addr == 0xc0250008 and value & 128:
                self.sd_wait = True
            elif addr in self.flags:
                self.flags[addr] &= ~value
            elif addr == ISP+0x30c and value and self.cropped is None:
                self.cropped = self.frames
            return
        if addr == 0xd0100028:
            self.set(addr, self.pending.popleft() if self.pending else 0)
        elif addr == 0xc0000060 and self.serial < 24:
            self.set(addr, ((self.reply >> (23-self.serial)) & 1) << 12)
            self.serial += 1
        elif addr == 0xc0000020 and self.sensor.active:
            assert self.sensor.ack
            self.set(addr, 26)
        elif addr == 0xc0000000:
            self.scans += 1
        elif addr == SPI:
            self.set(addr, 0xa101 if self.storage.fifo else 0xe101)
        elif addr == SPI+24:
            self.set(addr, self.storage.read())
        elif addr == 0xc0250014:
            if self.sd_wait and not cpu.reg_read(UC_ARM_REG_CPSR) & 128:
                cpu.emu_stop()
            self.sd_wait = False
            self.set(addr, 576 if self.reg.get(0xc0250008, 0) & 128 else 0)
        elif addr == 0xc0020070 and self.reg.get(0xc0020060, 0) & 1:
            self.timer = (self.timer+200) & 65535
            self.set(addr, self.timer)
        elif addr in self.flags:
            self.set(addr, self.flags[addr])
        elif addr in (0xd04023dc, 0xd07023dc) and self.reg.get(addr) == 16:
            self.set(addr, 0)
        elif addr == 0xc0240014:
            self.set(addr, 0)


    def signal(self):
        c = self.cpu
        old = c.reg_read(UC_ARM_REG_CPSR)
        if old & 128 or self.get(0xd0100038) & 1 or self.pending:
            return
        assert not self.get(0xd0100030) & 128
        self.set(0xc0020000, 0xe061)
        self.pending.append(57)
        if self.reg.get(0xc0030008, 0) & 0x6000 == 0x6000 and not self.get(0xd0100054) & (1 << 13):
            self.set(0xc0030008, 0xe000)
            self.pending.append(19)
        self.preview.complete(self)
        self.preview.feed(self)
        # Approximate the measured v008 cadence in all three simulations.
        if self.stream and self.get(self.clock) % 5 == 0:
            assert self.reg[0xd0f00000] & 1 and self.reg[ISP+0x158] & 16
            assert not self.get(0xd0100030) & (1 << 20)
            self.flags[ISP+0x164] = 16
            self.flags[ISP+0x248] = 1
            self.pending.append(44)
            self.frames += 1
            self.preview.frame(self)
        if self.mode == MENU:
            self.set(0xd0000068, 32)
        # Deliver through the CPU's IRQ vector with the interrupted state saved.
        pc = c.reg_read(UC_ARM_REG_PC)
        c.reg_write(UC_ARM_REG_CPSR, (old & ~255) | 0xd2)
        c.reg_write(UC_ARM_REG_SPSR, old)
        c.reg_write(UC_ARM_REG_LR, pc+4)
        c.reg_write(UC_ARM_REG_PC, 24)

    def advance(self, steps, budget=68000, until=0x7ff000):
        for i in range(steps):
            if i:
                self.signal()
            # Unicorn chooses ARM or Thumb from bit 0 of the start address.
            # The stored PC is aligned even when paused in Thumb mode.
            pc = self.cpu.reg_read(UC_ARM_REG_PC)
            if self.cpu.reg_read(UC_ARM_REG_CPSR) & 0x20:
                pc |= 1
            self.cpu.emu_start(pc, until,
                               count=budget, timeout=8000000 if budget >= 1000000 else 1000000)
            if self.cpu.reg_read(UC_ARM_REG_PC) == until:
                return
        assert until == 0x7ff000

    def button(self, bit, held, released):
        before = self.scans
        self.set(0xc0000000, 28 & ~(1 << bit))
        self.advance(held)
        assert self.scans > before
        self.set(0xc0000000, 28)
        self.advance(released)

    def run(self, number, video):
        _, _, main, root, _, display = PROFILES[number]
        for target in (main, root, display):
            self.advance(1, 6000000, target)
        self.advance(210, 60000, self.ui)
        self.advance(365)
        assert self.serial == 24 and self.states == [START, MENU], self.states
        assert self.sensor.count == (171 if number == 12 else 70)
        if video:
            self.button(3, 38, 70)  # Down
            assert self.mode == MENU
        self.button(2, 38, 160)  # Play
        assert self.states == [START, MENU, VIDEO if video else PHOTO], self.states
        assert self.cropped is None and self.get(ISP+0x304) == (720 << 12) | 1280
        assert not self.get(ISP+0xd8) and not self.frames

        # No writes to application variables. Only frame interrupts change.
        self.stream = True
        self.advance(136, 66000)
        width, height = (960, 720) if video else (800, 600)
        assert self.cropped is not None and 0 < self.cropped < self.frames
        assert [self.get(ISP+offset) for offset in range(0xd8, 0xec, 4)] == [1,160,960,0,720]
        for offset in (0x304, 0x30c):
            assert self.get(ISP+offset) == (height << 12) | width
        assert self.states == [START, MENU, VIDEO if video else PHOTO]
        shown = self.preview.displayed
        assert len(shown) >= 6 and shown == sorted(set(shown)), shown
        seen = len(shown)
        if not video:
            self.preview.shutter(self)
            assert self.mode == PHOTO
        assert not self.sensor.active and not self.storage.left
        print(f"PASS  v{number:03} reset to {'Video' if video else 'Photo'} via physical button model, "
              f"{self.sensor.count} startup writes, 960x720 crop to {width}x{height}, {seen} frames"
              + ("" if video else ", Shutter to 960x720 encoder start"))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    for number in PROFILES:
        variable = f"LEGACY{number}"
        if number == 6 and variable not in os.environ:
            continue
        for video in (False, True):
            Camera(number, Path(os.environ[variable])).run(number, video)
