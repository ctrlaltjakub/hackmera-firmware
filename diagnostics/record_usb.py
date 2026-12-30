"""Record only the named, non-identifying readings supported by the lab."""
import argparse
import json
from pathlib import Path
import struct
import time

from client import Lab
from extract import checked


def state(link):
    def values(op, arg=0):
        return list(struct.unpack("<8I", link.ask(op, arg)))

    power = values(0x71)
    banks = [values(0x72, i) for i in range(4)]
    if not all(b[1] == 1 and not b[0] and not b[7] for b in banks):
        raise ValueError("This capture requires an idle USB connection with keys released")
    display = values(0x73)
    timing = values(0x74)
    return {
        "power": power, "gpio": [bank[2:7] for bank in banks],
        "display": display[:5], "timer_control": timing[0],
        "adc": timing[2:5], "sd_control": timing[5],
    }


def rates(link, count):
    ticks = []
    for i in range(count):
        if i:
            time.sleep(.01)
        start = time.monotonic_ns()
        packet = link.ask(0x74)
        finish = time.monotonic_ns()
        counter = struct.unpack_from("<I", packet, 4)[0]
        if finish-start > 20_000_000:
            raise TimeoutError("Sample delayed")
        ticks.append(((start+finish) * 0.5e-9, link.ticks, counter))
    delta = [b[0]-a[0] for a, b in zip(ticks, ticks[1:])]
    if not delta or min(delta) <= 0 or max(delta) > .05:
        raise TimeoutError("Ambiguous timer interval")
    duration = ticks[-1][0] - ticks[0][0]
    steps = (ticks[-1][1] - ticks[0][1]) % (1 << 32)
    fine = sum((b[2]-a[2]) % 65536 for a, b in zip(ticks, ticks[1:]))
    return {"samples": count, "system_hz": round(steps/duration, 2),
            "timer_hz": round(fine/duration)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=Path)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    request = args.request.read_bytes()
    checked(request, b"HMUQ", 64)
    with Lab(args.device, request[24:32]) as link:
        record = {"schema": 1, "idle": state(link), "rates": rates(link, 401)}
    print(json.dumps(record, indent=2))
