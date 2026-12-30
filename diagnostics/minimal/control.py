"""Client for the control-only startup lab. No firmware or memory access.

A transport supplies read(kind, op, value, index, length) and
write(kind, op, value, index, data). A successful write is an acknowledgement
only. A later report must establish which build actually ran.
"""
from dataclasses import dataclass
import struct
from report import fingerprint, records

TAG = 0x484d
STATUS = 0x6a
RESTART = 0x6b
HEADER = struct.Struct("<4s8sIIBBBB")
word = struct.Struct("<I")


@dataclass(frozen=True)
class Boot:
    session: bytes
    cycle: int
    next_sector: int
    result: int
    ready: bool
    steps: list

    @property
    def returned(self):
        return next((r["build"] for r in self.steps if r["step"]=="ran"
                     and r["result"]=="ok" and r["build"]==r["returned"]), None)


def status(link, session):
    data = link.read(0xc0, STATUS, 1, TAG, 256)
    if not data or len(data)<28:
        raise ValueError("Missing startup report")
    tag, key, cycle, end, count, result, ready, pad = HEADER.unpack_from(data)
    steps = records(data[24:-4])
    if (tag!=b"HMS1" or not any(key) or session!=key or cycle>6 or end>64
            or pad or ready>1 or not 1<=count<=6 or len(data)!=28+32*count
            or len(steps)!=count or steps[0]["step"]!="entry"
            or any(r["path"]!="reset model" for r in steps)
            or fingerprint(data[:-4])!=word.unpack(data[-4:])[0]):
        raise ValueError("Invalid or unrelated startup report")
    boot = Boot(key, cycle, end, result, bool(ready), steps)
    if ready:
        expected = ["entry","load","selected","ran"]
        if count==6:
            expected += ["updating","staged"]
        if (result or cycle>=6 or not 12+count<=end<=58 or boot.returned not in (1,2)
                or [r["step"] for r in steps]!=expected
                or any(r["result"]!=("pending" if r["step"] in ("load","updating") else "ok")
                       for r in steps)
                or steps[2]["build"]!=boot.returned
                or any(r["trial"]!=(boot.returned==2) for r in steps[2:4])):
            raise ValueError("Inconsistent readiness")
    return boot


def restart(link, boot, ticket):
    if not boot.ready or len(ticket)!=16 or not any(ticket):
        raise ValueError("Restart unavailable for this session")
    raw = struct.pack("<4s8sII16s", b"HMRB", boot.session, boot.cycle, boot.next_sector, ticket)
    if not link.write(0x40, RESTART, 1, TAG, raw+word.pack(fingerprint(raw))):
        raise RuntimeError("Restart not acknowledged. Check status before continuing.")


def confirm(before, after, expected):
    if (before.session!=after.session or after.cycle!=before.cycle+1
            or after.next_sector!=before.next_sector+len(after.steps)
            or after.result or after.returned!=expected
            or after.steps[-1]["step"]!="ran"):
        raise ValueError("Requested startup was not confirmed")
    return after
