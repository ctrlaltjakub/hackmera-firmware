"""Convert the private four-switch receipt to relative times and pin levels."""
import argparse
from pathlib import Path
import json
from struct import unpack_from
from extract import checked


def extract(request, data):
    checked(request, b"HMLQ", 64)
    checked(data, b"HMLI", 512)
    if (request[24:60] != data[24:60] or data[66:69] != bytes([3, 30, 30]) or
            data[73] != 4 or sorted(data[69:73]) != [2, 4, 8, 16]):
        raise ValueError("Incomplete switch recording")
    samples = []
    start = unpack_from("<I", data, 128)[0]
    for i in range(1, 10):
        offset = 96+32*i
        ticks, bank0, bank2, power = unpack_from("<IHHH", data, offset)
        buttons = data[offset+22]
        if buttons != (1 << (i-1) if 2 <= i <= 5 else 0):
            raise ValueError("Overlapping samples")
        samples.append([((ticks-start) & 0xffffffff)*10, bank0, bank2, power, buttons])
    samples.sort()
    downs = [r[4] for r in samples if r[4]]
    if downs != list(data[69:73]) or samples[-1][0] > 120000:
        raise ValueError("Switch order and firmware events disagree")
    return dict(schema=1, host="legacy-v008", samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    print(json.dumps(extract(args.request.read_bytes(), args.receipt.read_bytes()), indent=2))
