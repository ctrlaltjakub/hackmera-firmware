"""Check a temporary lab session against the desktop implementation, read-only."""
import argparse
import ctypes
from pathlib import Path
import random
import statistics
import time
from client import Lab
from extract import checked


def requests():
    for index in range(0, 1024, 32):
        yield 0x75, index
    for cue, length in enumerate([2700, 2350, 2520, 615, 1760]):
        for offset in range(0, length+16, 16):
            yield 0x76, cue*4096 + offset
    rng = random.Random(457)
    for index in range(320):
        yield 0x77, rng.randrange(65536)
        if index % 10 == 0:
            yield 0x74, 0
        if index % 20 == 0:
            yield 0x70, rng.randrange(65536)


def verify(link, pause=0.0025):
    reference = Path(__file__).resolve().parents[1] / "build" / "lab-reference.so"
    calculate = ctypes.CDLL(str(reference)).reference_query
    calculate.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    calculate.restype = ctypes.c_bool
    first = link.sequence
    compared = 0
    latency = []
    for op, value in requests():
        expected = ctypes.create_string_buffer(32)
        if op >= 0x75 and not calculate(op, value, expected):
            raise ValueError("Reference rejected input")
        t0 = time.monotonic_ns()
        data = link.ask(op, value)
        latency.append((time.monotonic_ns()-t0)/1e6)
        if link.sequence != first + len(latency):
            raise ValueError("Interrupted sequence")
        if op >= 0x75:
            if data != expected.raw:
                raise ValueError(f"Mismatch on request {op:02x}/{value:04x}")
            compared += 1
        elif op == 0x74 and int.from_bytes(data[:4], "little") != 0xa061:
            raise ValueError("Timer profile changed")
        elif op == 0x70 and data[:12] != b"Hackmera Lab":
            raise ValueError("Unexpected device")
        if pause:
            time.sleep(pause)
    return compared, latency


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=Path)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    request = args.request.read_bytes()
    checked(request, b"HMUQ", 64)
    with Lab(args.device, request[24:32]) as link:
        compared, delays = verify(link)
    print(f"PASS  {len(delays)} replies, {compared} exact matches, "
          f"median {statistics.median(delays):.3f} ms, "
          f"95th percentile {statistics.quantiles(delays, n=20)[18]:.3f} ms")
