"""Query an explicitly selected Hackmera Lab session on Linux.

Requires a live lab build, a private session ticket from its local setup and
access to that one USB node. No automatic discovery, permission or driver
changes. This protocol is deliberately absent from normal camera builds.
"""
import ctypes
import os
import stat
import struct
from pathlib import Path
from extract import checksum


def locate(path):
    node = Path(path)
    meta = node.stat(follow_symlinks=False)
    if not stat.S_ISCHR(meta.st_mode) or os.major(meta.st_rdev) != 189:
        raise ValueError("Expected a USB device node")
    sysfs = Path("/sys/dev/char") / f"189:{os.minor(meta.st_rdev)}"
    product = (sysfs / "product").read_text().strip()
    if product != "Hackmera Lab":
        raise ValueError("The camera did not start its temporary lab session")
    return meta.st_rdev


def decode(payload, ticket, op, arg, previous):
    if (len(payload) != 60 or payload[:5] != b"HMLB\1" or payload[5] != op or
            int.from_bytes(payload[6:8], "little") != arg or payload[8:16] != ticket):
        raise ValueError("Reply did not match this session and request")
    if checksum(payload[:56]) != int.from_bytes(payload[56:], "little"):
        raise ValueError("Damaged reply")
    seq, ticks = struct.unpack_from("<II", payload, 16)
    if seq <= previous:
        raise ValueError("Outdated reply")
    return seq, ticks, payload[24:56]


class Lab:
    def __init__(self, path, ticket, *, startup=False):
        if len(ticket) != 8 or not any(ticket):
            raise ValueError("Expected a session ticket")
        self.ticket = ticket
        self.sequence = 0
        self.ticks = None
        lib = Path(__file__).resolve().parents[1] / "build" / "lab-linux.so"
        adapter = ctypes.CDLL(str(lib), use_errno=True)
        self.read = adapter.lab_trial_get if startup else adapter.lab_get
        self.read.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
        self.read.restype = ctypes.c_int
        device = locate(path)
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            if os.fstat(self.fd).st_rdev != device or locate(path) != device:
                raise ValueError("USB device changed")
            self.limit = 0x78
            info = self.ask(0x70, 0x1995)
            if (info[20:24] == b"RUN1") != startup:
                raise ValueError("Wrong USB lab session type")
            if info[20:24] == b"KEY1":
                self.limit = 0x7d if info[24:28] == b"LCD1" else 0x7b
            if info[:12] != b"Hackmera Lab":
                raise ValueError("Unexpected device")
        except BaseException:
            self.close()
            raise

    def ask(self, op, arg=0):
        if self.fd is None or not 0x70 <= op <= self.limit or not 0 <= arg <= 65535:
            raise ValueError("Invalid request")
        pkt = ctypes.create_string_buffer(60)
        received = self.read(self.fd, op, arg, pkt)
        if received < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        if received != 60:
            raise ValueError("Short USB response")
        self.sequence, self.ticks, data = decode(pkt.raw, self.ticket, op, arg, self.sequence)
        return data

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
