"""Replay a physical board in ARM code and check the matching Linux client."""
import os
from pathlib import Path
import struct
import subprocess
import sys
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)
from board_samples import board, usb, registers, connected

sys.path.insert(0, str(Path("diagnostics").resolve()))
from client import decode
from buttons import Controls, scenarios
from edge_cases import regressions
from verify_usb import verify
import json
from extract import sample
from record_usb import state

nm = os.getenv("CROSS", "arm-none-eabi-") + "nm"
symbols = subprocess.check_output([nm, "build/lab.elf"], text=True)
entry = int(next(i.split()[0] for i in symbols.splitlines() if i.endswith(" T exercise_arm")), 16)
cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
cpu.mem_map(0x10000, 0x7f0000)
cpu.mem_write(0x10000, Path("build/lab.code").read_bytes())
dst = 0x400000
addresses = registers(board["snapshots"][0])
touched = []


def access(unit, kind, address, size, value, ctx):
    assert size == 4 and address in addresses
    touched.append(address)


def reject_write(*_):
    raise AssertionError("A diagnostic wrote to a hardware register")


for page in {x & ~4095 for x in addresses}:
    cpu.mem_map(page, 4096)
    cpu.hook_add(UC_HOOK_MEM_WRITE, reject_write, None, page, page+4095)
    cpu.hook_add(UC_HOOK_MEM_READ, access, None, page, page+4095)


def apply(data):
    for address, value in data.items():
        cpu.mem_write(address, struct.pack("<I", value))


def run(action, arg=0, data=b""):
    cpu.mem_write(dst, data + bytes(1024-len(data)))
    cpu.reg_write(UC_ARM_REG_R0, action)
    cpu.reg_write(UC_ARM_REG_R1, dst)
    cpu.reg_write(UC_ARM_REG_R2, arg)
    cpu.reg_write(UC_ARM_REG_SP, 0x7e0000)
    cpu.reg_write(UC_ARM_REG_LR, 0x7ff000)
    cpu.emu_start(entry, 0x7ff000, count=1300000)
    assert cpu.reg_read(UC_ARM_REG_PC) == 0x7ff000
    return cpu.reg_read(UC_ARM_REG_R0)


assert not run(4)
for observed, keys in zip(board["snapshots"], (1,0,0)):
    apply(registers(observed))
    touched.clear()
    assert run(2, observed["ticks"]) == 1
    assert len(touched) == len(set(touched)) == 47 and set(touched) == set(addresses)
    assert sample(cpu.mem_read(dst, 1024), 0) == observed
    assert run(3) == keys
buttons = json.loads(Path("diagnostics/observed/buttons-9109.json").read_text())
for _, low, high, power, mask in buttons["samples"]:
    apply({0xc0000000: low, 0xc0000040: high, 0xd0000068: power})
    assert run(3) == mask
apply(connected())
assert run(3) == 32
ticket = b"simulate"
assert not run(0, 0, bytes(8))
assert run(0, 0xfffffffe, ticket)


def packet(op, arg, kind=0xc0, tag=0x484d, n=60):
    return struct.pack("<BBHHH", kind, op, arg, tag, n)


class Bridge:
    seq = 0

    @property
    def sequence(self):
        return self.seq

    def ask(self, op, arg=0):
        assert run(1, self.seq, packet(op, arg))
        reply = bytes(cpu.mem_read(dst, 60))
        seq, tick, data = decode(reply, ticket, op, arg, self.seq)
        assert tick == self.seq and seq == tick+1
        self.seq = seq
        return data


def rejects(fn, *arg):
    try:
        fn(*arg)
    except ValueError:
        return
    raise AssertionError("Invalid packet accepted")


b = Bridge()
assert b.ask(0x70, 0x1995)[:12] == b"Hackmera Lab"
assert state(b) == usb["idle"]
matches, delays = verify(b, pause=0)
assert matches == 980 and len(delays) == 1028
print("PASS  Live query sequence replayed, 980 exact calculation matches in 1028 consecutive replies")
for op in range(256):
    if op < 0x70 or op > 0x7d:
        assert not run(1, b.seq, packet(op, 0))
for bad in (packet(0x70, 0, 0x40), packet(0x70, 0, 0xc1), packet(0x70, 0, tag=0),
            packet(0x75, 0, n=59), packet(0x76, 65535), packet(0x72, 4), packet(0x70, 0, n=65535)):
    assert not run(1, b.seq, bad)
tone = b"".join(b.ask(0x75, start) for start in range(0, 1024, 32))
assert tone[0] == 0 and tone[-1] == 255 and bytes(sorted(tone)) == tone
assert b.ask(0x75, 65535) == b"\xff"*32
for effect in range(5):
    assert any(b.ask(0x76, (effect << 12) | 96))
    assert not any(b.ask(0x76, (effect << 12) | 4095))
assert not any(b.ask(0x77, 3)) and not any(b.ask(0x77, 793))
assert b.ask(0x77, 240)[:3] == bytes((0x3c,8,4))
assert b.ask(0x77, 0x8000 | 240)[:3] == bytes((0x36,16,4))
reply = bytes(cpu.mem_read(dst, 60))
rejects(decode, reply, ticket, 0x77, 0x80f0, b.seq)
rejects(decode, reply[:-1], ticket, 0x77, 0x80f0, 0)
rejects(decode, reply, b"oldticket", 0x77, 0x80f0, 0)
for i in range(len(reply)):
    damaged = bytearray(reply)
    damaged[i] ^= 1
    rejects(decode, damaged, ticket, 0x77, 0x80f0, 0)
for op,arg in [(0x79,128),(0x7a,0),(0x7b,0),(0x7c,0),(0x7d,0)]:
    assert not run(1, b.seq, packet(op, arg))
touched.clear()
controls = Controls(b)
steps, checks = scenarios(controls)
assert controls.compared == 11
assert not run(1, b.seq, packet(0x7c, 1))
assert not run(1, b.seq, packet(0x7d, 0))
assert b.ask(0x7c)[:4] == b"LCD1"
for arg in (800, 801, 65535):
    assert not run(1, b.seq, packet(0x7d, arg))
assert len(b.ask(0x7d, 799)) == 32
b.ask(0x7a)
assert not run(1, b.seq, packet(0x7d, 0))
print(f"PASS  Every RGB565 pixel matched across {controls.compared} synthetic camera screens")
assert not touched
for arg in (0,1,13,0x8005,0xff04):
    assert not run(1, b.seq, packet(0x7b, arg))
print(f"PASS  {steps} isolated firmware replay steps matched ARM and desktop, {checks} control checks, no peripheral access")
steps, checks = regressions(Controls(b))
assert not touched
print(f"PASS  All 128 startup combinations, button timing, busy jobs and overlapping confirmations ({steps} samples, {checks} checks)")
assert b.ask(0x78) == bytes(32)
assert not run(1, 150, packet(0x70, 0))
assert run(0, 99, ticket)
assert not run(1, 99+45*60*100, packet(0x70, 0))
assert not run(1, 100, packet(0x70, 0))
print("PASS  Three measured startup phases, live USB state, fixed query limits, stale replies and session expiry")
