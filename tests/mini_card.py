"""Independent ARM reset, real SD register path, in-memory FAT16 test card.

Every start gets new CPU state and memory. No host paths enter the guest.
The only writes allowed outside its working RAM are to virtual hardware.
"""
import json
from pathlib import Path
from unicorn.arm_const import UC_ARM_REG_PC
from virtual_mini import model, HERE, word
from virtual_slot import OCCUPIED
from report import card_reports, fingerprint, records, summary

lab = model("mini-card")
app, sym, Medium = lab.app, lab.sym, lab.Medium
clean, first, package, tickets, b = lab.clean, lab.first, lab.package, lab.tickets, lab.b


def run(label, medium, **options):
    board = lab.boot(medium, **options)
    cpu, entry, calls = board.cpu, board.entry, board.calls
    history, watchdog = board.history, board.watchdog
    invalid, cut = options.get("invalid"), options.get("cut")
    cpu.emu_start(entry, sym["mini_stop"], timeout=20000000)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    result = word.unpack(cpu.mem_read(sym["result"], 4))[0]
    progress = records(bytes(cpu.mem_read(sym["progress"], 192)))
    print(label, "status", result, "calls", calls, "writes", len(medium.writes),
          "frames", len(medium.frames()), "last", progress[-1]["step"] if progress else "-",
          "wd", watchdog.refreshes, flush=True)
    assert pc == (app if cut else sym["mini_stop"]), (hex(pc), history[-10:])
    if invalid in OCCUPIED:
        assert not history and not medium.writes
    if invalid=="absent":
        assert history==["clock",0,8,55] and not medium.writes
    return calls, result, progress


# The startup timer has to advance through seven milestones. A freeze
# before the first or just after the third must stop all further service.
for fault,limit in (("frozen",0),("freeze-third",3),("no-flag",7)):
    medium=Medium()
    board=lab.boot(medium,update=True,invalid=fault)
    board.cpu.emu_start(board.entry,sym["mini_stop"],timeout=20000000)
    assert board.cpu.reg_read(UC_ARM_REG_PC)==sym["mini_stop"]
    assert board.watchdog.refreshes==limit and not board.history and not medium.writes
print("PASS  Seven bounded timer checkpoints, no more service when time stops")

base = Medium()
calls, status, updates = run("stage", base, update=True)
assert calls == [1] and status == 0 and updates[-1]["step"] == "staged"
assert base.frames()[-1] == updates and base.read(first+1)[:256] == tickets[288:]
assert base.read(first+2) == b"\xff"*512
assert base.read(first+3)[:32] == b
trial = Medium(base)
calls, status, started = run("trial", trial, direct=True)
assert calls == [2] and status == 0 and started[-1]["trial"]
assert trial.frames()[-1] == started and trial.read(first+2)[:4] == b"HMTR"
completed = Medium(trial)
calls, status, back = run("automatic return", completed)
assert calls == [1] and status == 0 and not back[-1]["trial"]
readable = card_reports(completed.check_host())
assert readable == {"starts": [updates, started, back], "damaged": []}
physical = json.loads(Path("diagnostics/observed/minimal-restarts-9109.json").read_text())
assert physical["checkpoints"] == [[r[k] for k in ("step", "result", "build", "returned", "trial")]
                                    for r in updates+started+back]
assert physical["clock"] & 63 == 29 and physical["watchdog"] == 0x8005
assert physical["hz"] == 100 and all(t > 0 for t in physical["durations"])
print("PASS  Signed trial and fallback agree with three separate physical starts")
(HERE/"mini-complete.log").write_bytes(completed.check_host())

# Hold the same board request high across resets. It is an authorization
# for one session, not permission to re-stage an unconfirmed build.
held = base
for i,expected in enumerate([2,1,1,1]):
    held = Medium(held)
    calls, status, last = run(f"held request {i+2}", held, update=True)
    assert calls == [expected] and status == 0 and last[-1]["step"] == "ran"
    assert set(held.writes).isdisjoint(range(first+3,first+11))
    if i: assert first+2 not in held.writes
assert len(card_reports(held.check_host())["starts"]) == 5

for damage in ("bad entry", "bad stage report"):
    broken = Medium(fault=damage)
    calls, status, last = run(damage, broken, update=True)
    assert broken.fired and status == 8
    if damage=="bad stage report":
        assert broken.read(first+1)[:256] == tickets[288:]  # complete signed bank
    restart = Medium(broken)
    calls, status, last = run(damage+" held", restart, update=True)
    assert calls == [1] and status == 0 and last[-1]["step"] == "ran"
    assert set(restart.writes).isdisjoint(range(first+1,first+11))
    assert len(card_reports(restart.check_host())["damaged"]) == 1

lost = Medium(trial)
lost.changes[first+2] = b"\xff"*512
calls, status, last = run("lost attempt sector", lost, update=True)
assert calls == [1] and status == 0 and last[-1]["step"] == "ran"
assert set(lost.writes).isdisjoint(range(first+1,first+11))
print("PASS  One trial per session, including held requests, torn stage and lost attempt")

interrupted = Medium(base)
calls, _, partial = run("loss before instruction one", interrupted, cut=True)
assert calls == [2] and partial == started[:3] and interrupted.frames()[-1] == partial
reboot = Medium(interrupted)
calls, status, safe = run("restart", reboot)
assert calls == [1] and status == 0 and not safe[-1]["trial"]
assert reboot.frames()[-1] == safe and reboot.frames()[-5] == partial
readback = reboot.check_host()
report = card_reports(readback)
assert report == {"starts": [updates, partial, safe], "damaged": []}
assert "No return recorded" in summary(partial) and "staged" in summary(updates)
assert summary(safe) == "Build 1 returned."
(HERE/"mini-card.json").write_text(json.dumps(report, indent=2)+"\n")
(HERE/"mini-card.log").write_bytes(readback)
print("PASS  Fresh ARM resets with only the SD card retained, readable launch log and automatic return")

for name in ("bad bank", "bad header", "bad attempt", "bad log"):
    m = Medium(None if name in ("bad bank", "bad header") else base, name)
    stage = m.fault in ("bad bank", "bad header")
    calls, status, last = run(name, m, update=stage)
    assert m.fired and status == 8 and calls == ([1] if stage else [])
    assert last[-1]['result'] == 'storage', last[-1]
    assert m.frames()[-1][-1]["step"] == ("updating" if stage else "load")
    recovered = Medium(m)
    calls, status, log = run(name+" recovered", recovered)
    assert calls == [1] and status == 0 and log == recovered.frames()[-1]
    journal = card_reports(recovered.check_host())
    assert len(journal["damaged"]) == int(name == "bad log")
    assert journal["starts"][-1] == log

for name in (*OCCUPIED, "absent", "crc", "wrong key", "no space", "bad source", "unassigned", "watchdog-off"):
    medium = Medium()
    if name == "wrong key":
        h = bytearray(clean[512*first:512*first+512])
        h[7] ^= 17
        h[508:] = word.pack(fingerprint(h[:508]))
        medium.changes[first] = bytes(h)
    elif name == "no space":
        medium.changes[first+58] = bytes([0xab])*512
    elif name == "bad source":
        off = clean.index(package)
        assert not off % 512
        h = bytearray(medium.read(off//512))
        h[192] ^= 1
        medium.changes[off//512] = bytes(h)
    calls, status, history = run(name, medium, update=True, invalid=name)
    if name == "bad source":
        assert status == 3 and history[-1]["result"] == "signature"
        assert set(medium.writes).isdisjoint(range(first+1,first+11))
    elif name in ("unassigned", "watchdog-off"):
        assert not calls and not medium.writes and status == 1
    else:
        assert calls == [1] and not medium.writes
        assert status == 8 and history[-1]["step"] == "skipped" and history[-1]["result"] == "storage"
        assert summary(history) == "Build 1 returned. Update skipped. Storage unavailable."
print("PASS  Torn sectors, rejected signature, foreign card, full log, previous application intact")
