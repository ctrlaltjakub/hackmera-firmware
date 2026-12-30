"""Read the opt-in lab timing extension. A partial run stays incomplete."""
from pathlib import Path
import struct
from chain_report import REF, SIZE, sector, snapshots, verify, read

TIMING = struct.Struct("<4s6I")


def inspect(ref, data):
    if len(ref) != REF.size or len(data) != SIZE:
        raise ValueError("Wrong length for the reference or captured journal")
    tag, mode, key, _ = REF.unpack(ref)
    if (tag != b"HMC1" or mode != 1 or len(set(key)) == 1
            or data[:512] != sector(b"HMD1"+key) or any(data[5632:6144])
            or any(data[26*512:])):
        raise ValueError("Unexpected battery test reference or journal layout")
    result = []
    normalized = bytearray(data)
    for n, expected in enumerate(snapshots(key, True), 12):
        start = n*512
        block = data[start:start+512]
        if not any(block) and not any(data[start:]):
            break
        if block[:480] != expected[:480] or block != sector(block[:508]):
            raise ValueError(f"Damaged or missing checkpoint at sector {n}")
        tag, first, now, reads, begin, end, elapsed = TIMING.unpack_from(block, 480)
        if (tag != b"HMT2" or first not in (32,33) or now not in (32,33)
                or not reads or not 0 < begin < end <= elapsed):
            raise ValueError(f"Invalid timer or input sample at sector {n}")
        if n not in (12,18,22):
            prev = result[-1]
            if ((first,begin,end) != (prev["initial"],prev["begin"],prev["end"])
                    or reads <= prev["reads"] or elapsed <= prev["elapsed"]):
                raise ValueError(f"Discontinuous sample at sector {n}")
        result.append(dict(sector=n, initial=first, power=now, reads=reads,
                           begin=begin, end=end, elapsed=elapsed))
        normalized[start:start+512] = expected
    return result, bytes(normalized)


def complete(ref, data):
    samples, raw = inspect(ref, data)
    if len(samples) != 14:
        raise ValueError(f"Incomplete run with {len(samples)} of 14 checkpoints")
    return verify(ref, raw)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("copy", type=Path)
    args = parser.parse_args()
    try:
        ref = read(args.reference, REF.size)
        data = read(args.copy, SIZE)
        samples, _ = inspect(ref, data)
        for t in samples:
            print("sector {sector:2}  {reads:5} reads  inputs {initial:x}/{power:x}  "
                  "map {total} us  sampled {elapsed} us".format(total=t["end"]-t["begin"], **t))
        print("Verified", complete(ref,data), "trial, all 14 checkpoints and signed update")
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
