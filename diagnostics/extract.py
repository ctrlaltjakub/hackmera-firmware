"""Convert a local Hackmera diagnostic into a non-identifying emulator fixture.

This file knows the exact structure of the reviewed lab utility. Unknown
formats fail closed. It never works against a device and never writes a card.
"""
import argparse
import json
from pathlib import Path
from struct import unpack_from


def checksum(data):
    value = 2166136261
    for byte in data:
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return value


def checked(blob, magic, size):
    if (len(blob) != size or blob[:8] != magic + bytes([1, 8, 0, 0]) or
            checksum(blob[:-4]) != int.from_bytes(blob[-4:], "little")):
        raise ValueError(f"Invalid {magic.decode()} record")


def sample(blob, n):
    words = unpack_from("<48I", blob, 128 + 192*n)
    return {
        "ticks": words[0],
        "timer": words[1] & 0xffff,
        "timer_control": words[2],
        "sd_control": words[3],
        "power": list(words[4:17]),
        "gpio": [list(words[i:i+5]) for i in range(17, 37, 5)],
        "display": list(words[37:41]),
        "adc": list(words[41:44]),
        "flash": list(words[44:48]),
    }



def early(req, reply):
    checked(req, b"HMVQ", 64)
    checked(reply, b"HMVI", 512)
    if req[8:60] != reply[8:60] or req[24:60] == bytes(36) or reply[67] != 5:
        raise ValueError("Unexpected short-word observation")
    early = []
    for i, op in enumerate((5, 159, 159, 159, 5)):
        cmd, ok, before, after, seen, _, _, word = unpack_from("<BB5HI", reply, 144+16*i)
        if ok != 1 or cmd != op or seen != op:
            raise ValueError("Bad command receipt")
        early.append([cmd, before, after, reply_name(word)])
    return early


def reply_name(data):
    return {0: "zero", 0x85156085: "856015", 0x85152085: "852015"}.get(data, "other")


def extract(request, blob):
    checked(request, b"HMPQ", 64)
    checked(blob, b"HMPF", 1024)
    if blob[8:60] != request[8:60] or request[24:60] == bytes(36):
        raise ValueError("Request does not match")
    if blob[66:68] != bytes([5, 4]) or blob[104] != 1:
        raise ValueError("Measurement did not finish")
    snapshots = [sample(blob, i) for i in range(3)]
    result = {
        "schema": 1,
        "host": "legacy-v008",
        "lcd": unpack_from("<H", blob, 64)[0],
        "cpu_hz": unpack_from("<I", blob, 120)[0],
        "snapshots": snapshots,
    }
    modes = []
    for i, method in enumerate((3, 0, 1, 2)):
        off = 704 + 72*i
        if blob[off] != method or blob[off+1] != 6 or blob[off+2] not in (0, 3):
            raise ValueError("Unexpected sequence")
        responses = []
        for j in range(6):
            before, after, data = unpack_from("<HHI", blob, off+4+8*j)
            # Never include arbitrary last words from the chip.
            response = reply_name(data)
            responses.append([before, after, response])
        start, end = unpack_from("<HH", blob, off+64)
        modes.append({
            "wait_command": bool(method & 1), "wait_pop": bool(method & 2),
            "replies": responses,
            "pages": blob[off+2], "page_ticks": (end-start) & 0xffff
        })
    result["flash_trials"] = modes
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--early", type=Path, nargs=2)
    args = parser.parse_args()
    fixture = extract(args.request.read_bytes(), args.receipt.read_bytes())
    if args.early:
        fixture["early"] = early(*(p.read_bytes() for p in args.early))
    print(json.dumps(fixture, indent=2))
