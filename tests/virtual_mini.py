"""One disposable test volume and independent ARM boots. No physical I/O."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_CPSR
from virtual_handoff import handoff, Watchdog
from virtual_tick import TickPort, TIMER
from virtual_slot import attach

sys.path.insert(0, "diagnostics/minimal")
from report import fingerprint, records

HERE = Path("build")
word = struct.Struct("<I")


def model(name):
    image = (HERE / (name+".code")).read_bytes()
    nm = os.getenv("CROSS", "arm-none-eabi-")+"nm"
    lines = subprocess.check_output([nm, "-S", str(HERE/(name+".elf"))], text=True).splitlines()
    sym = {s[-1]: int(s[0], 16) for line in lines if len(s := line.split()) >= 3}
    app = sym["__app_start"]
    at = sym["assignment"]
    assert sym["reset"] == 0 and sym["init"] == 60 and app == 0x40000
    assert image[at:at+4] == b"\xff"*4
    a = image[sym["hma"]:sym["hma"]+24]
    b = image[sym["hmb"]:sym["hmb"]+32]
    tickets = subprocess.check_output(["python3", "diagnostics/minimal/examples.py"], input=a+b)
    assert len(tickets) == 544 and a != b[:24]
    package = tickets[288:] + b.ljust(4096, b"\0")
    key = tickets[:32]


    def create():
        header = (b"HMD1"+key).ljust(508, b"\0")
        content = header+word.pack(fingerprint(header))+b"\xff"*5120+bytes(53*512)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/"test.img"
            subprocess.run(["mkfs.fat", "-F", "16", "-s", "4", "-C", path, "16384"],
                           capture_output=True, check=True, timeout=20)
            for name, data in [("HMBOOT.ID", content), ("HMTEST.HMX", package)]:
                p = Path(work)/name
                p.write_bytes(data)
                subprocess.run(["mcopy", "-i", path, p, "::"+name], check=True, timeout=20)
            disk = path.read_bytes()
        start = disk.index(content)
        folder = disk.index(b"HMBOOT  ID ")
        assert start % 512 == 0
        return disk, start//512, folder//512


    clean, first, directory = create()


    class Medium:
        """Small FAT16 volume on an otherwise empty high capacity SD model."""
        def __init__(self, previous=None, fault=""):
            self.changes = {} if previous is None else previous.changes.copy()
            self.writes = []
            self.fault = fault
            self.fired = False

        def read(self, sector):
            if sector in self.changes:
                return self.changes[sector]
            assert 0 <= sector < len(clean)//512
            return clean[sector*512:sector*512+512]

        def write(self, sector, block):
            assert len(block) == 512
            if sector == directory:
                assert block[:11] == b"HMBOOT  ID " and block[32:] == self.read(sector)[32:]
            else:
                assert first < sector < first+64
            self.writes.append(sector)
            inject = ((self.fault=="bad bank" and sector==first+4)
                      or (self.fault=="bad header" and sector==first+1 and block[:4]==b"HMX1")
                      or (self.fault=="bad stage report" and sector==first+17)
                      or (self.fault=="bad entry" and sector==first+12)
                      or (self.fault=="bad attempt" and sector==first+2)
                      or (self.fault=="bad log" and block[:4]==b"HMR1" and block[40]==3))
            if inject and not self.fired:
                self.fired = True
                block = block[:17]+self.read(sector)[17:]
            self.changes[sector] = block

        def frames(self):
            frames = []
            for i in range(12, 64):
                p = self.read(first+i)
                if (p[:4] != b"HMR1" or p[4:8] != word.pack(i) or p[8:40] != key or
                        p[508:] != word.pack(fingerprint(p[:508]))):
                    continue
                n = word.unpack_from(p, 40)[0]
                r = records(p[44:508])
                assert len(r) == n and 1 <= n <= 6
                frames.append(r)
            return frames

        def check_host(self):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)/"readback.img"
                restored = bytearray(clean)
                for sector, data in self.changes.items():
                    restored[sector*512:sector*512+512] = data
                path.write_bytes(restored)
                subprocess.run(["fsck.fat", "-n", path], capture_output=True, check=True, timeout=20)
                back = subprocess.check_output(["mtype", "-i", path, "::HMBOOT.ID"], timeout=20)
                assert back == b"".join(self.read(first+i) for i in range(64))
                assert subprocess.check_output(["mtype", "-i", path, "::HMTEST.HMX"]) == package
                return back


    def boot(medium, *, update=False, cut=False, direct=False, invalid="", change=False):
        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        rw = UC_PROT_READ | UC_PROT_WRITE
        cpu.mem_map(0, 0x800000, rw)
        cpu.mem_write(0, b"\xac"*0x800000)
        cpu.mem_map(0xd0000000, 4096, rw)
        cpu.mem_map(TIMER, 4096, rw)
        cpu.reg_write(UC_ARM_REG_CPSR, 0xd3)
        source = bytearray(image)
        if invalid != "unassigned":
            struct.pack_into("<II", source, at, 0x314d4854, int(update))
            # Only the public key and first header are supplied to startup.
            # The second signature and complete update must come from the card.
            source[at+8:at+8+288] = tickets[:288]
        entry = handoff(cpu, bytearray(b"\xff"*0x200000), bytes(source), direct)
        cpu.mem_protect(0, (at+4095)&~4095, rw | UC_PROT_EXEC)
        cpu.mem_protect(app, 4096, rw | UC_PROT_EXEC)
        watchdog = Watchdog(cpu, invalid)
        timer = TickPort(cpu, SimpleNamespace(ticks=0), invalid)
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, timer.timer, None, TIMER, TIMER+4095)
        history, _ = attach(cpu, 0, 32, {}, invalid, medium)
        calls = []

        def launch(c, pc, n, ctx):
            body = bytes(c.mem_read(app, 4096))
            assert body in (a.ljust(4096, b"\0"), b.ljust(4096, b"\0"))
            calls.append(1 if body.startswith(a) else 2)
            if cut:
                c.emu_stop()
            if change:
                c.mem_write(0xd0000028, bytes(4))

        cpu.hook_add(UC_HOOK_CODE, launch, None, app, app)

        return SimpleNamespace(cpu=cpu, entry=entry, watchdog=watchdog, timer=timer,
                               history=history, calls=calls)

    return SimpleNamespace(boot=boot, Medium=Medium, sym=sym, app=app, clean=clean,
                           tickets=tickets, first=first, package=package, b=b)
