"""Decode minimal startup checkpoints without accepting an incomplete tail."""
import struct

STEPS = ("", "entry", "load", "selected", "ran", "updating", "staged", "skipped")
RESULTS = ("ok", "unknown", "header", "signature", "mismatch", "truncated",
           "hash", "power", "storage", "unapproved", "old", "missing fallback",
           "pending", "self-test")
RECORD = struct.Struct("<4s4B6I")


def fingerprint(data):
    h = 2166136261
    for b in data:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def records(data):
    """Report only the unbroken, checksummed prefix of this session."""
    result = []
    for pos in range(0, len(data)-31, 32):
        chunk = data[pos:pos+32]
        tag, step, status, bank, flags, clock, watchdog, build, ran, seq, check = RECORD.unpack(chunk)
        if (tag != b"HMB1" or seq != len(result)+1 or check != fingerprint(chunk[:28])
                or not 1 <= step < len(STEPS) or flags & ~3 or bank not in (0, 1, 255)
                or status != 255 and status >= len(RESULTS)):
            break
        result.append(dict(sequence=seq, step=STEPS[step],
                           result="pending" if status == 255 else RESULTS[status],
                           bank=None if bank == 255 else bank, trial=bool(flags & 2),
                           path="warm" if flags & 1 else "reset model", build=build,
                           returned=ran, clock=clock, watchdog=watchdog))
    return result


def card_reports(content):
    """Read the report journal in a copied 32 KiB test file.

    A good sector contains the full prefix of one startup. A bad sector
    cannot prove that the following boot belongs to the same sequence.
    Preserve a partially observed startup and begin again at a new entry.
    """
    if (len(content) != 64*512 or content[:4] != b"HMD1"
            or fingerprint(content[:508]) != int.from_bytes(content[508:512], "little")):
        raise ValueError("Unrecognized minimal startup report")
    key = content[4:36]
    sessions, damaged = [], []
    current = []
    for i in range(12, 64):
        block = content[512*i:512*(i+1)]
        if not any(block):
            continue
        tag, sector, stamp, count = struct.unpack_from("<4sI32sI", block)
        group = records(block[44:508])
        if (tag != b"HMR1" or sector != i or stamp != key or
                fingerprint(block[:508]) != int.from_bytes(block[508:], "little")
                or not 1 <= count <= 6 or len(group) != count
                or any(block[44+32*count:508]) or group[0]["step"] != "entry"
                or any(r["path"] != "reset model" for r in group)):
            damaged.append(i)
            current = []
            continue
        if count == 1 or not current or group[:-1] != current:
            sessions.append(group)
        else:
            sessions[-1] = group
        current = group
    return dict(starts=sessions, damaged=damaged)


def summary(group):
    if not group:
        return "No readable checkpoint"
    record = group[-1]
    result = record["result"]
    step = record["step"]
    chosen = record["build"]
    success = next((r["returned"] for r in group if r["step"] == "ran"
                    and r["result"] == "ok" and r["build"] == r["returned"]), 0)
    prefix = f"Build {success} returned. " if success else ""
    if step == "skipped":
        return prefix+"Update skipped. Storage unavailable."
    if result not in ("ok", "pending"):
        return prefix+f"Failure during {step} ({result})."
    if step == "selected":
        return f"Build {chosen} selected. No return recorded."
    if step == "staged":
        return prefix+"Test update staged. A separate boot must verify execution."
    if success:
        if step == "updating":
            return prefix+"No record of a completed update."
        return prefix.strip()
    return f"Last checkpoint was {step}. No return recorded."


def main():
    import argparse
    from pathlib import Path
    p = argparse.ArgumentParser(description="Read a saved minimal startup report from the SD test.")
    p.add_argument("copy", type=Path)
    path = p.parse_args().copy
    if not path.is_file() or path.stat().st_size != 64*512:
        p.error("Expected a saved 32 KiB test report")
    try:
        log = card_reports(path.read_bytes())
    except ValueError as exc:
        p.error(str(exc))
    for k, group in enumerate(log["starts"], 1):
        print(f"Start {k}   {summary(group)}")
    if log["damaged"]:
        print("Incomplete record sectors", *log["damaged"])
    if not log["starts"]:
        print("No readable checkpoints")


if __name__ == "__main__":
    main()
