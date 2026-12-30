"""Optional, offline check of the handoff inferred from known legacy images.

No camera, executable firmware output, real host peripherals, system calls or
copied instructions. Supply a local image for each version to be compared.
The CPU model cannot establish how the chip reaches the reset vector.
"""
import hashlib
import os
from pathlib import Path
import struct
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ, UC_PROT_READ,
                     UC_PROT_WRITE, UC_PROT_EXEC)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R3,
                               UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)

# Local reference identities. Never execute arbitrary inputs in this test.
PROFILES = {
    6: ("75b911e9fc62cb3e4b461501916d1f1c336a28587296f03eba1f9d90cbc01082",
        0x10af30, 0x2db48, 0x2daac, 0x8ff2c, 0x16bd4),
    8: ("5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f",
        0x10aff0, 0x2db54, 0x2dab8, 0x8fbb8, 0x16bec),
    12: ("63e396846f949600c2c1881920860821f2fcd70a70ac79ca54eebaee4a0ccb1c",
         0x10acf0, 0x2db54, 0x2dab8, 0x8ffe0, 0x16bec),
}
HEADER = "5d0f3a7b8a6860725113e82b9939d398364015e43e4b407c34fc6d22ffd007a0"
PAGES = (0xc0000000, 0xc0020000, 0xc0030000, 0xc0040000, 0xc0050000,
         0xc00d0000, 0xc00e0000, 0xc0250000, 0xd0000000, 0xd0100000,
         0xd0200000, 0xd0300000, 0xd0500000, 0xd0702000, 0xf8400000, 0xff000000)
SIZE = 0x800000
RW = UC_PROT_READ | UC_PROT_WRITE


def word(value):
    return struct.pack("<I", value)


def reference(number, path, wide=False):
    expected, zero = PROFILES[number][:2]
    if not path.is_file() or path.stat().st_size > 0x200000:
        raise ValueError("Expected a regular local reference image")
    image = path.read_bytes()
    if hashlib.sha256(image).hexdigest() != expected:
        raise ValueError(f"Unknown input for v{number:03}")
    assert hashlib.sha256(image[:512]).hexdigest() == HEADER
    assert image[:4] == b"SPII" and image[20:24] == b"SRIy"
    # The memory copy in related 1248 and 4248 ports starts at the same
    # address. Compare a minimal copy with a possible longer handoff.
    source, _, _, span = struct.unpack_from("<4I", image, 4)
    offset = source - 0x30000000
    assert offset == 512 and image[offset+32:offset+36] == word(60)
    assert offset+zero <= len(image) and zero < span == 0x1b0000
    assert not any(image[0x1e0:offset])  # no offset table as on the projector camera
    c = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    c.mem_map(0, SIZE, RW)
    # Only the pages containing the program from the supplied image can
    # execute. Any callback into a separate CPU ROM stops the experiment.
    c.mem_protect(0, (zero+4095) & ~4095, RW | UC_PROT_EXEC)
    extent = span if wide else zero
    # v008 is a short update. Model the unsupplied region as erased.
    c.mem_write(0, image[offset:offset+extent].ljust(extent, b"\xff"))
    if not wide:
        c.mem_write(zero, b"\xad"*0xa3820)
    for page in PAGES:
        c.mem_map(page, 4096, RW)

    # Hypothetical post-loader state. No simulated DDR setup or real bus.
    # Initial levels represent battery power and inactive control buttons.
    # Compare only the two observations used in the startup tests.
    # Do not interpret the header as a script or forward its addresses.
    mode, watchdog, power, initial_power = struct.unpack_from("<4I", image, 0x38)
    assert (mode, watchdog) == (0xd0000028, 0x8005)
    assert (power, initial_power) == (0xd00000ac, 0x104)
    initial = {0xd000005c: 29, 0xd0000068: 0x21, 0xd0000028: watchdog,
               0xd00000ac: initial_power, 0xc0000000: 0x1c, 0xc0000020: 0x7f}
    for addr, value in initial.items():
        c.mem_write(addr, word(value))

    return image, c


def trace(number, path, reply=0x009109, wide=False, entry=0, clock=0x8e1d, watchdog=None):
    _, zero, main, root, create, display = PROFILES[number]
    _, c = reference(number, path, wide)
    c.mem_write(0xd000005c, word(clock))
    if watchdog is not None:
        c.mem_write(0xd0000028, word(watchdog))

    def load(addr):
        return int.from_bytes(c.mem_read(addr, 4), "little")

    tasks, events, selectors, inputs, mode_reads = [], [], [], [], []
    timer = 0
    serial_bits = 0
    command = 0

    def observe(cpu, kind, addr, size, value, _):
        nonlocal command
        # While the controller is selected in command mode, collect
        # outgoing bits on rising clock edges up to the first reply.
        if addr == 0xc0000064 and not serial_bits and not value & 0x400:
            if value & 0x800 and not load(addr) & 0x800 and not load(0xc0000024) & 16:
                command = ((command << 1) | ((value >> 12) & 1)) & 255
        # Compress repeated writes to a delay port. No command forwarded.
        if addr != 0xd0500380 or not value:
            events.append((addr, value))
        if addr == 0xc0250008 and value:
            cpu.emu_stop()  # First request to clock the virtual SD card

    def sample(cpu, kind, addr, size, value, _):
        nonlocal timer, serial_bits
        if addr == 0xd0000028:
            mode_reads.append(load(addr))
        if 0xc0000000 <= addr < 0xc0000100 and addr % 32 == 0:
            inputs.append(addr)
        if addr == 0xd000005c:
            selectors.append(load(addr))
        elif addr == 0xc0000060:
            assert command == 4 and serial_bits < 24
            assert load(0xc0000068) & 0x1c00 == 0xc00
            assert not load(0xc0000064) & 0xc00 and load(0xc0000024) & 16
            cpu.mem_write(addr, word(((reply >> (23-serial_bits)) & 1) << 12))
            serial_bits += 1
        elif addr == 0xc0020070 and load(0xc0020060) & 1:
            timer = (timer+200) & 65535
            cpu.mem_write(addr, word(timer))
        elif addr == 0xc0250014:
            cpu.mem_write(addr, word(0))  # idle up to the first request

    def task(cpu, addr, size, _):
        tasks.append((cpu.reg_read(UC_ARM_REG_R3), cpu.reg_read(UC_ARM_REG_R0)))

    c.hook_add(UC_HOOK_MEM_WRITE, observe, None, 0xc0000000, 0xffffffff)
    c.hook_add(UC_HOOK_MEM_READ, sample, None, 0xd000005c, 0xd000005c)
    c.hook_add(UC_HOOK_MEM_READ, sample, None, 0xc0020070, 0xc0020070)
    c.hook_add(UC_HOOK_MEM_READ, sample, None, 0xc0250014, 0xc0250014)
    c.hook_add(UC_HOOK_MEM_READ, sample, None, 0xc0000000, 0xc00000ff)
    c.hook_add(UC_HOOK_MEM_READ, sample, None, 0xd0000028, 0xd000002b)
    c.hook_add(UC_HOOK_CODE, task, None, create, create)
    c.reg_write(UC_ARM_REG_CPSR, 0xd3)

    def advance(start, end):
        c.emu_start(start, end, timeout=8000000, count=6000000)
        assert c.reg_read(UC_ARM_REG_PC) == end

    assert entry in (0, 60)
    advance(entry, main)
    assert c.mem_read(zero, 0xa3820) == bytes(0xa3820)
    assert c.reg_read(UC_ARM_REG_SP) == zero + 0xa3820 + 0x2360
    assert events[:2] == [(0xff000000, 0), (0xd0100038, 1)]
    assert events[2:6] == [(0xd0300000+64*i, 512) for i in range(4)]
    assert events[6:] == [(0xd05001fc, 0), (0xd07023c0, 0)]
    advance(main, root)
    assert tasks[-1] == (53, root)
    assert [v for a,v in events if a == 0xd000002c] == [0xa005, 0xa005]
    assert selectors == [clock, clock | 0x100]
    assert [v for a,v in events if a == 0xd000005c] == [clock | 0x100]
    assert load(0xd000005c) == clock | 0x100
    # Test the observed selector/reload relationship, not oscillator speed.
    reload = 65536 - ((clock & 63)+3)*4500000//25600
    assert load(0xc0020060) == 0x2061 and load(0xc0020068) == 0
    assert load(0xc0020000) == 0x6061 and load(0xc0020008) == reload
    advance(root, display)
    assert tasks[-1] == (7, display)
    c.emu_start(display, 0x7ff000, timeout=8000000, count=6000000)
    assert events[-1] == (0xc0250008, 0x800)
    # No timer mode setup observed here. Vary only the supplied mode
    # and compare the entire task, peripheral write and working RAM trace.
    assert not mode_reads and not any(a == 0xd0000028 for a, _ in events)
    assert load(0xd0000028) == (0x8005 if watchdog is None else watchdog)
    assert inputs == [0xc0000060] * 24  # only the serial display ID
    assert [load(a)&63 for a in (0xc0000044,0xc0000048,0xc000004c)] == [0x3d,0,2]
    routes = [value for addr,value in events if addr == 0xc0000108]
    assert routes[-1] ^ routes[-2] == 3<<21 and routes[-1] & (3<<21) == 3<<21
    assert load(0xd0000010) & 0x8014 == 0x8014
    # The observed divider is consistent with truncating to whole MHz
    # before the division. The independent port rounds the divisor up.
    mhz = ((clock & 63)+3)*9//2
    div = mhz*5//4 - 1
    assert [v for a,v in events if a == 0xc0250018] == [0x02000200|div, 0x02000a00|div]
    assert [v for a,v in events if a == 0xc0250008] == [0, 0x800]
    assert [p for p, _ in tasks] == [0, 53, 17, 7, 1, 52]
    assert c.reg_read(UC_ARM_REG_PC) < zero and serial_bits == 24
    saved_id = {6: 0x107d32, 8: 0x107dfa, 12: 0x107b02}[number]
    assert int.from_bytes(c.mem_read(saved_id, 2), "little") == (reply & 0xffff)
    print(f"PASS  v{number:03} reset, first task, display ID {reply:06x}, first SD clocks, timer load {reload} ({'long' if wide else 'short'} copy, entry {entry})")
    return tasks, events, bytes(c.mem_read(0, zero+0xa3820))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    for number in PROFILES:
        variable = f"LEGACY{number}"
        if number == 6 and variable not in os.environ:
            continue
        for panel in (0x009109, 0x5a9109, 0x009107):
            path = Path(os.environ[variable])
            baseline = trace(number, path, panel)
            if panel == 0x009109:
                for wide, entry in [(False, 60), (True, 0), (True, 60)]:
                    assert trace(number, path, panel, wide, entry) == baseline
                for mode in (0, 0x8003):
                    assert trace(number, path, watchdog=mode) == baseline
                print(f"PASS  v{number:03} inherited watchdog, only panel input before SD starts")
                for clock in (0x8c1d, 0x8e00, 0x8e11, 0x8e1c, 0x8e22, 0x8f1d):
                    trace(number, path, panel, clock=clock)
