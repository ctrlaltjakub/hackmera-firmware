"""Small independent startup exercise with no simulated screen, SD, USB or sensor."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_CPSR, UC_ARM_REG_SP
from virtual_handoff import handoff

sys.path.insert(0, "diagnostics/minimal")
from report import records

CLOCK, WATCHDOG = 0xd000005c, 0xd0000028
HERE = Path("build")
code = (HERE / "minimal.code").read_bytes()
nm = os.getenv("CROSS", "arm-none-eabi-")+"nm"
lines = subprocess.check_output([nm, "-S", "build/minimal.elf"], text=True).splitlines()
sym = {s[-1]: int(s[0], 16) for line in lines if len(s := line.split()) >= 3}
app = sym["__app_start"]
assert sym["reset"] == 0 and sym["init"] == 60 and app == 0x40000
assert len(code) < 0x10000 and code[sym["fixture"]:sym["fixture"]+4] == b"\xff"*4
a = code[sym["hma"]:sym["hma"]+24]
b = code[sym["hmb"]:sym["hmb"]+32]
signer = ["python3", "diagnostics/minimal/examples.py"]
tickets = subprocess.check_output(signer, input=a+b)
assert len(tickets) == 544 and a != b[:24]
BASE = sym["fixture"]+8+544
BANK = 5120
assert BASE+2*BANK <= len(code)
logs = {}


def run(name, store=None, *, action=0, direct=False, invalid="", stop=False, change=False):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    rw = UC_PROT_READ | UC_PROT_WRITE
    cpu.mem_map(0, 0x800000, rw)
    cpu.mem_write(0, b"\xa5" * 0x800000)
    cpu.reg_write(UC_ARM_REG_CPSR, 0xd3)
    cpu.mem_map(0xd0000000, 4096, UC_PROT_READ)
    c = 28 if invalid == "clock" else 0x8e1d
    w = 0 if invalid == "watchdog" else 0x8005
    cpu.mem_write(CLOCK, struct.pack("<I", c))
    cpu.mem_write(WATCHDOG, struct.pack("<I", w))
    reads, calls = [], []

    def observe(uc, kind, addr, size, value, _):
        assert size == 4 and addr in (CLOCK, WATCHDOG)
        if len(reads) < 4:
            assert uc.reg_read(UC_ARM_REG_SP) > 0x800000
            if invalid == "unstable" and len(reads) == 2:
                uc.mem_write(CLOCK, bytes(4))
        reads.append(addr)

    def transfer(uc, pc, size, _):
        body = bytes(uc.mem_read(app, 4096))
        assert body in (a.ljust(4096, b"\0"), b.ljust(4096, b"\0"))
        calls.append(1 if body.startswith(a) else 2)
        if stop:
            uc.emu_stop()
        if change:
            uc.mem_write(WATCHDOG, bytes(4))

    cpu.hook_add(UC_HOOK_MEM_READ, observe, None, 0xd0000000, 0xd0000fff)
    cpu.hook_add(UC_HOOK_CODE, transfer, None, app, app)
    source = bytearray(code)
    if invalid != "unassigned":
        struct.pack_into("<II", source, sym["fixture"], 0x314d4854, action)
        source[BASE-544:BASE] = tickets
        if store is not None:
            assert len(store) == 2*BANK
            source[BASE:BASE+2*BANK] = store
        if invalid == "signature":
            source[BASE-1] ^= 128
    start = handoff(cpu, bytearray(b"\xff"*0x200000), bytes(source), direct)
    cpu.mem_protect(0, (sym["fixture"]+4095)&~4095, rw | UC_PROT_EXEC)
    cpu.mem_protect(app, 4096, rw | UC_PROT_EXEC)
    cpu.emu_start(start, sym["mini_stop"], timeout=15000000)
    assert cpu.reg_read(UC_ARM_REG_PC) == (app if stop else sym["mini_stop"]), name
    assert reads[:4] == [CLOCK, WATCHDOG]*2
    raw = bytes(cpu.mem_read(sym["progress"], 192))
    log = records(raw)
    assert log and log[0]["step"] == "entry" and all(x["path"] == "reset model" for x in log)
    assert len(calls) <= 1 and calls == [x["build"] for x in log if x["step"] == "selected" and x["build"]]
    if not stop:
        assert log[-1]["result"] != "pending"
    for cut in range(0, len(log)*32):
        assert records(raw[:cut]) == log[:cut//32]
    logs[name] = log
    print(name, " ".join(f"{r['step']}-{r['build']}.{r['result']}" for r in log), flush=True)
    return bytes(cpu.mem_read(BASE, 2*BANK)), log[-1]


for error in ("unassigned", "clock", "watchdog", "unstable"):
    _, last = run(error, action=1, invalid=error)
    assert last["step"] == "entry" and last["result"] == "unknown"
one, r = run("original", action=1)
assert r["returned"] == 1 and r["bank"] == 0 and not r["trial"]
same, r = run("rejected", one, action=2, invalid="signature")
assert r["result"] == "signature" and same == one
both, r = run("update", one, action=2, direct=True)
assert r["result"] == "ok" and r["step"] == "staged"
assert both[:BANK] == one[:BANK] and both[BANK:] != one[BANK:]
trial, r = run("trial", both)
assert r["trial"] and r["bank"] == 1 and r["returned"] == 2
assert trial[:BANK] == one[:BANK]
aborted, r = run("lost-power", both, stop=True, direct=True)
assert r["trial"] and not r["returned"] and r["step"] == "selected" and aborted == trial
failed, r = run("self-test", both, change=True)
assert r["result"] == "self-test" and not r["returned"] and failed == trial
restored, r = run("fallback", aborted)
assert r["returned"] == 1 and not r["trial"] and restored == aborted
for name, offset in (("torn-install", 256), ("torn-trial", 512), ("bad-copy", 1024)):
    damaged = bytearray(both)
    damaged[BANK+offset+7] ^= 1
    after, r = run(name, damaged)
    assert r["returned"] == 1 and not r["trial"] and after == damaged
observed = json.loads(Path("diagnostics/observed/minimal-9109.json").read_text())
sequence = logs["update"] + logs["trial"] + logs["fallback"]
assert observed["checkpoints"] == [[r[k] for k in ("step", "result", "build", "returned", "trial")]
                                    for r in sequence]
assert observed["clock"] & 63 == 29 and observed["watchdog"] == 0x8005
assert observed["markers"] == sorted(set(observed["markers"])) and len(observed["markers"]) == 4
print("PASS  All 14 decisions agree with the temporary card test on one v008 unit")
(HERE/"minimal.json").write_text(json.dumps(logs, indent=2)+"\n")
print("PASS  Minimal reset, signed trial, ARM execution, interrupted reports and fallback")
