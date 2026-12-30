"""Build the two Hackmera components, without any vendor firmware."""
import hashlib
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "firmware"
OUT = HERE.parent / "build" / "hybrid"
sys.path.insert(0, str(SRC / "tools"))
from fwaddrs import BUILDS

def build():
    OUT.mkdir(parents=True, exist_ok=True)
    extension = OUT / "v008.arm"
    subprocess.run([sys.executable, SRC / "build_payload.py", "-o", extension], check=True)
    a = BUILDS["v008"]["addr"]
    symbols = ["--defsym=fw_" + n + "=" + hex(a[n.upper()])
               for n in ("open", "read", "close", "malloc", "free")]
    with tempfile.TemporaryDirectory() as work:
        def arm(tool, *args):
            subprocess.run(["arm-none-eabi-" + tool, *args], cwd=work, check=True)
        arm("as", "-mcpu=arm7tdmi", "-o", "loader.o", SRC / "loader.S")
        arm("ld", "-Ttext=" + hex(a["LOADER"]), "--no-warn-mismatch", "-e", "loader",
            *symbols, "-o", "loader.elf", "loader.o")
        arm("objcopy", "-O", "binary", "-j", ".text", "loader.elf", "loader.dat")
        raw = (pathlib.Path(work) / "loader.dat").read_bytes()
    size = a["LOADER_END"] - a["LOADER"]
    loader = raw.ljust(size, b"\0")
    expected = "e7fc1eaa9dd1c6a9b44d4f17b9a89545b2fb381715ffc3f9ceb53e733d411810"
    if len(loader) != 172 or hashlib.sha256(loader).hexdigest() != expected:
        raise ValueError("Loader differs from the verified v008 baseline")
    (OUT / "loader.arm").write_bytes(loader)
    for artifact in (OUT / "loader.arm", extension):
        print(hashlib.sha256(artifact.read_bytes()).hexdigest(), artifact.name)

if __name__ == "__main__":
    build()
