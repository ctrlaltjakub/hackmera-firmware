#!/usr/bin/env python3
"""Build the v008 card extension in build/hybrid/v008.arm.

Usage:
  python3 build_payload.py                 # v008 card extension
  python3 build_payload.py --listing       # also print the disassembly
  python3 build_payload.py --legacy-033    # separate pre-Remote test fixture

Firmware addresses come from tools/fwaddrs.py, written into a generated fw_addrs.h. The payload
checks at start-up that it runs on the build it was made for and otherwise does nothing.
"""
import argparse
import glob
import hashlib
import struct
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import fwaddrs  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.expanduser("~/Library/Arduino15/packages/adafruit/tools/arm-none-eabi-gcc/9-2019q4/bin")
SDK = os.path.join(HERE, "sdk")
ROOT = os.path.dirname(os.path.dirname(HERE))
CFLAGS = ["-mcpu=arm7tdmi", "-marm", "-Os", "-fPIE", "-ffreestanding", "-fno-builtin",
          "-fno-tree-loop-distribute-patterns", "-ffunction-sections", "-fdata-sections", "-Wall", "-I", SDK,
          "-I", os.path.join(ROOT,"migration"), "-I", os.path.join(ROOT,"include"),
          "-I", os.path.join(ROOT,"src","imaging")]
MAX_SIZE = 0x10000  # the loader reads at most 64 KB
VERSION = open(os.path.join(HERE, "VERSION")).read().strip()
LEGACY_VERSION = "0.3.3-dev"
LEGACY_SHA256 = "68386a1e61e55efa80cae325528510355c348810ac43e13081789fed312e40d0"


def tool(name):
    """arm-none-eabi tool from PATH, or from the Adafruit Arduino board package."""
    return shutil.which("arm-none-eabi-" + name) or os.path.join(TOOLS, "arm-none-eabi-" + name)


def seal(path):
    """Writes the image size and checksum that crt0 checks before running (words 1 and 2)."""
    data = bytearray(open(path, "rb").read())
    if len(data) % 4 or data[4:12] != bytes(8) or struct.unpack_from("<I", data, 0)[0] >> 24 != 0xEA:
        sys.exit("payload does not start with crt0's check header")
    total = 0
    for (w,) in struct.iter_unpack("<I", data):
        total = (((total << 1) | (total >> 31)) + w) & 0xFFFFFFFF
    struct.pack_into("<II", data, 4, len(data), total)
    open(path, "wb").write(data)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--listing", action="store_true")
    experiment = ap.add_mutually_exclusive_group()
    experiment.add_argument("--bench-remote", action="store_true", help="simulated remote with synthetic USB identity")
    experiment.add_argument("--trial-remote", action="store_true", help="local v008 remote trial, no restore or installer")
    experiment.add_argument("--candidate-remote", action="store_true", help="isolated v008 remote with the normal recovery path")
    experiment.add_argument("--legacy-033", action="store_true", help="build the verified pre-Remote test fixture")
    experiment.add_argument("--single-map-lab", action="store_true", help="isolated unmodified FAT write baseline")
    experiment.add_argument("--bench-direct",action="store_true",help="simulator only, no hardware qualification")
    ap.add_argument("--fw", choices=["v008"], default="v008",
                    help="firmware build to target (default v008)")
    ap.add_argument("-o", "--output")
    args = ap.parse_args()
    # The current kit and its isolated candidate use the same compiler inputs.
    # Keep the older bench and trial profiles at their original version.
    combined = not (args.legacy_033 or args.bench_remote or args.trial_remote or args.bench_direct)
    remote = combined or args.bench_remote or args.trial_remote
    version = VERSION if combined else LEGACY_VERSION
    major, minor, revision = map(int, version.split("-")[0].split("."))
    assert all(0 <= n <= 255 for n in (major, minor, revision))
    CFLAGS.append(f'-DCEX_VERSION="{version}"')
    CFLAGS.append(f"-DHM_RELEASE={major<<16 | minor<<8 | revision}u")
    if args.bench_remote or args.trial_remote or args.candidate_remote:
        name = "remote-trial.lab" if args.trial_remote else "remote.lab"
        if args.candidate_remote:
            name = "remote-candidate.lab"
        if not args.output or not args.output.endswith("/"+name):
            ap.error(f"The remote experiment requires its own separate {name} output")
    if remote:
        CFLAGS.append("-DHM_REMOTE_BENCH")
        if args.trial_remote or combined:
            CFLAGS.append("-DHM_REMOTE_TRIAL")
        if combined:
            CFLAGS.append("-DHM_REMOTE_CANDIDATE")
    if args.single_map_lab:
        if not args.output or not args.output.endswith("/single-map.lab"):
            ap.error("The FAT baseline requires its own separate single-map.lab output")
    elif combined:
        CFLAGS.append("-DHM_MIRROR_LAB")
    if args.bench_direct:
        if args.fw!="v008" or not args.output or not args.output.endswith("/direct.lab"):
            ap.error("The direct experiment requires v008 and a separate direct.lab output")
        CFLAGS.append("-DHM_DIRECT_BENCH")
    if not args.output:
        name = "legacy-033/v008.arm" if args.legacy_033 else "v008.arm"
        args.output = os.path.join(ROOT, "build", "hybrid", name)
    folder = os.path.dirname(os.path.abspath(args.output))
    if args.legacy_033 and (os.path.basename(folder) != "legacy-033" or
                            os.path.basename(args.output) != "v008.arm" or os.path.islink(folder)):
        ap.error("The pre-Remote fixture requires its own separate legacy-033/v008.arm output")
    # A previous link could otherwise redirect the program or symbol map.
    for path in (args.output, os.path.splitext(args.output)[0]+".map"):
        if os.path.islink(path) or (os.path.exists(path) and os.stat(path).st_nlink != 1):
            ap.error("Choose an independent output and symbol map")
    os.makedirs(folder, exist_ok=True)

    srcs = sorted(glob.glob(os.path.join(HERE, "mods", "*.c")))
    if remote:
        srcs.append(os.path.join(HERE, "bench", "remote.c"))
        CFLAGS.extend(["-I", os.path.join(HERE, "mods")])
    srcs.extend([os.path.join(HERE,"board.c"), os.path.join(ROOT,"src","sensor.c")])
    with tempfile.TemporaryDirectory() as tmp:
        elf = os.path.join(tmp, "payload.elf")
        open(os.path.join(tmp, "fw_addrs.h"), "w").write(fwaddrs.c_header(args.fw))
        subprocess.run([tool("gcc"), *CFLAGS, "-I", tmp, "-nostdlib", "-Wl,--gc-sections", "-Wl,--no-warn-mismatch",
                        "-T", os.path.join(SDK, "payload.ld"), "-o", elf,
                        os.path.join(SDK, "crt0.S"), os.path.join(SDK, "lib.c"), *srcs, *sorted(glob.glob(os.path.join(HERE,"core","*.c"))), "-lgcc"], check=True)
        subprocess.run([tool("objcopy"), "-O", "binary", "-R", ".bss", elf, args.output], check=True)
        nm = subprocess.run([tool("nm"), elf], capture_output=True, text=True, check=True).stdout
        bss_end = int(next(l.split()[0] for l in nm.splitlines() if l.endswith(" __bss_end")), 16)
        open(os.path.splitext(args.output)[0] + ".map", "w").write(nm)  # symbols for emulate.py
        if args.listing:
            print(subprocess.run([tool("objdump"), "-d", "-h", elf], capture_output=True, text=True).stdout)
    seal(args.output)
    size = os.path.getsize(args.output)
    if bss_end <= MAX_SIZE:
        # Always 64 KB on the card: the loader reads up to 64 KB anyway (crt0's check covers only
        # the image, and .bss is zeroed after it). A file whose size never changes can be
        # updated in place, so its directory entry is never rewritten; updates made through
        # the camera's USB disk mode were seen to lose the new size (see docs).
        with open(args.output, "ab") as f:
            f.write(bytes(MAX_SIZE - size))
    if bss_end > MAX_SIZE:
        sys.exit(f"Payload needs {bss_end} bytes with .bss; the loader's buffer is {MAX_SIZE}.")
    if args.legacy_033:
        with open(args.output, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != LEGACY_SHA256:
                sys.exit("The pre-Remote module differs from the verified 0.3.3-dev fixture")
    print(f"Hackmera {version}: {args.output}  {size} bytes (+{bss_end - size} bytes .bss, padded to {MAX_SIZE}), firmware build {args.fw}")


if __name__ == "__main__":
    main()
