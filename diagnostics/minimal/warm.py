"""Resume one numbered warm trial on the temporary RUN1 USB lab.

This client never installs anything or resets the camera. It can start one
of twelve prearranged tests, advance that test and read back its history.
"""
from dataclasses import dataclass
import struct
from report import fingerprint, records

IDLE, RUNNING, DONE = range(3)
LIMIT = 12


@dataclass(frozen=True)
class State:
    phase: int
    completed: int
    result: int
    count: int
    slices: int
    total: int
    expected: int


def decode(data):
    if len(data) != 32 or data[:4] != b"RUN1" or any(data[21:]):
        raise ValueError("Wrong USB test profile")
    phase, finished, code, count, steps, total, age, expected = struct.unpack_from("<4B3IB", data, 4)
    if (phase not in (IDLE, RUNNING, DONE) or finished > LIMIT or age > 270000
            or not steps <= total <= 4096 * LIMIT or steps > 4096):
        raise ValueError("Failed or inconsistent USB trial")
    if phase == IDLE:
        good = not (finished or code or count or steps or total or expected)
    elif phase == RUNNING:
        good = (finished < LIMIT and code == 255 and not count and steps < 4096
                and expected == (1, 2, 1)[finished % 3])
    else:
        good = (finished > 0 and not code and steps > 0 and
                count == (6, 4, 4)[(finished - 1) % 3] and
                expected == (1, 2, 1)[(finished - 1) % 3])
    if not good:
        raise ValueError("Inconsistent warm startup report")
    return State(phase, finished, code, count, steps, total, expected)


def tokens(request):
    if (len(request) != 64 or request[:8] != b"HMUQ\1\x08\0\0"
            or not any(request[24:28]) or
            fingerprint(request[:60]) != int.from_bytes(request[60:], "little")):
        raise ValueError("Invalid warm trial request")
    values = struct.unpack_from("<12H", request, 32)
    if 0 in values or len(set(values)) != LIMIT:
        raise ValueError("Missing or repeated start number")
    return values


def history(data, cycle):
    """Check all records. A successful launch must include an actual return."""
    if not 0 <= cycle < LIMIT:
        raise ValueError("Unknown cycle")
    expected = (1, 2, 1)[cycle % 3]
    steps = [("entry", "ok", None), ("load", "pending", None),
             ("selected", "ok", expected), ("ran", "ok", expected)]
    if cycle % 3 == 0:
        steps.extend([("updating", "pending", 1), ("staged", "ok", 1)])
    parsed = records(data)
    if len(parsed) != len(steps) or len(data) != 32 * len(steps):
        raise ValueError("Incomplete warm startup record")
    for record, (step, result, build) in zip(parsed, steps):
        if (record["step"] != step or record["result"] != result or
                record["path"] != "warm" or record["trial"] != (build == 2) or
                record["bank"] != (None if build is None else build - 1) or
                record["build"] != (build or 0) or record["clock"] != 0x8f1d or
                record["watchdog"] != 0x8005 or
                record["returned"] != (expected if step == "ran" else 0)):
            raise ValueError("Inconsistent trial checkpoints")
    return parsed


def read(link):
    return decode(link.ask(0x70, 0))


def run(link, request, cycle):
    """Reach exactly this cycle. On communication loss, close the host
    handle and call again with the same cycle. Never guess the next one.
    """
    values = tokens(request)
    if not 0 <= cycle < LIMIT or link.ticket != request[24:32]:
        raise ValueError("Unknown cycle or stale session")
    state = read(link)
    if state.completed == cycle and state.phase in (DONE, IDLE):
        previous = state
        state = decode(link.ask(0x71, values[cycle]))
        if (state.phase != RUNNING or state.slices or state.completed != cycle
                or state.total != previous.total):
            raise ValueError("Unexpected launch response")
    if state.phase == RUNNING and state.completed != cycle:
        raise ValueError("Another cycle is pending")
    while state.phase == RUNNING:
        prior = state
        state = decode(link.ask(0x72, cycle))
        if (state.phase not in (RUNNING, DONE) or state.completed != cycle + (state.phase == DONE)
                or state.slices != prior.slices + 1 or state.total != prior.total + 1):
            raise ValueError("Unexpected USB test progress")
    if state.phase != DONE or state.completed != cycle + 1:
        raise ValueError("Requested cycle unavailable")
    raw = b"".join(link.ask(0x73, i) for i in range(state.count))
    history(raw, cycle)
    if read(link) != state:
        raise ValueError("Concurrent change to warm session")
    return state, raw


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from client import Lab
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("device", type=Path)
    p.add_argument("request", type=Path)
    p.add_argument("cycle", type=int, choices=range(1, LIMIT + 1))
    args = p.parse_args()
    if not args.request.is_file() or args.request.stat().st_size != 64:
        p.error("Expected a private 64-byte session file")
    data = args.request.read_bytes()
    tokens(data)
    with Lab(args.device, data[24:32], startup=True) as usb:
        done, _ = run(usb, data, args.cycle - 1)
        print(f"Run {done.completed} confirmed build {done.expected} in {done.slices} steps.")
