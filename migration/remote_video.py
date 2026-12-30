"""Record and close a short movie through the emulated hybrid USB remote.

Only peripheral data and completion timing are synthetic. The guest builds
the JPEG headers, indexes frames, writes the AVI and closes it on FAT32.
Test-only pipe output is an in-memory synthetic movie, never a camera file.
"""
import argparse
import struct
import subprocess
from unittest.mock import patch

from preview import DMA, ENCODER
from shooting import VIDEO
import virtual_card
from remote_usb import bridge, menu, settle, select_build


# The guest supplies 4:2:0 JPEG headers for a 1440 by 1080 movie. Use two
# flat levels, each a different initial DC value. Subsequent blocks are
# unchanged. No input photograph or microphone recording is required.
_UNIT = "001010"*4 + "0000"*2
_COUNT = 90*68


def scan(light):
    bits = ("01011010"+_UNIT[6:] if light else _UNIT) + _UNIT*(_COUNT-1)
    bits += "1"*(-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits)//8, "big").replace(b"\xff", b"\xff\0")+b"\xff\xd9"


SCANS = scan(False), scan(True)
MIC = 0xc0200000
VIDEO_STATUS = 0x110294


class Movie(virtual_card.Photo):
    def __init__(self):
        super().__init__()
        self.audio = None
        self.chunks = []
        self.encoder_starts = 0
        self.encoded = 0
        self.ready_to_encode = False

    def io(self, board, addr, value):
        super().io(board, addr, value)
        if addr == ENCODER+0x23c0 and value is not None:
            # One explicit start grants one completion. At stop the last
            # control word stays latched while the card drains the buffer.
            self.ready_to_encode = value == 0x50a1
            if self.ready_to_encode:
                self.encoder_starts += 1

    def transfer(self, board, addr, control):
        if self.audio and addr == self.audio[0] and control == 0x200:
            self.audio = None
        if control != 0x698d:
            return super().transfer(board, addr, control)
        src, dst, words = [board.get(addr+i) for i in (4, 8, 12)]
        assert src == MIC+20 and words == 8000 and not self.audio
        self.audio = (addr, dst, board.get(board.clock)+100)

    def feed(self, board):
        tick = board.get(board.clock)
        if self.audio and tick >= self.audio[2]:
            port, dst, deadline = self.audio
            assert board.get(port) == 0x698d and board.get(port+12) == 8000
            assert 0x200000 <= dst <= 0x800000-32000 and dst % 4 == 0
            assert len(self.chunks) < 10
            # One second of 16 kHz mono. An identifying offset checks that
            # the native writer consumed the correct double-buffer in order.
            chunk = struct.pack("<h", 17+len(self.chunks))*16000
            board.cpu.mem_write(dst, chunk)
            self.chunks.append(chunk)
            self.audio = port, board.get(port+8), deadline+100
            self.queued |= 1 << ((port-DMA)//64)

        if not self.ready_to_encode or tick % 5 or not board.get(VIDEO_STATUS) & 2:
            return
        assert board.get(ENCODER+0x23c0) == 0x50a1
        assert not self.flags and not board.get(0xd0100030) & (1 << 9)
        assert board.get(ENCODER+0x23e0) == 0x49
        p = board.get(ENCODER+0x23cc)
        buf = SCANS[self.encoded % 2]
        assert 0x200000 <= p <= 0x800000-len(buf) and len(buf) <= board.get(ENCODER+0x23c4)
        assert bytes(board.cpu.mem_read(p-624, 11)) == bytes.fromhex("ffd8ffc0001108043805a0")
        board.cpu.mem_write(p, buf)
        board.set(ENCODER+0x23f4, len(buf))
        self.encoded += 1
        self.ready_to_encode = False
        self.flags = 1
        board.pending.append(55)


def start(trial):
    with patch.object(virtual_card, "Photo", Movie):
        h = menu(2, trial=trial)
    h.g.cpu.mem_map(MIC, 4096)
    h.g.card.sector_limit = 6144
    return h


def advance(h, index, key):
    g = h.g
    assert (4, 1, 1)[index] == key
    if index == 0:
        settle(h, key)
    else:
        g.advance(375)
    assert g.mode == VIDEO and not g.stopped and not h.transitions and not g.get(0x11fb28)
    assert g.get(VIDEO_STATUS) & 10 == (2 if index == 1 else 0)


def read_movie(card):
    # Follow the guest's primary chain directly. Do not repair its FAT copy.
    dcim, _ = card.entry(card.root, b"DCIM       ")
    data = card.read_file(dcim, b"MOVI0000AVI", 3*1024*1024)
    assert 65536 < len(data) < 3*1024*1024
    return data


def verify(h, *, final_read=False):
    g = h.g
    assert not g.stopped and not h.transitions and not g.get(0x11fb28)
    assert g.mode == VIDEO and not g.get(VIDEO_STATUS) & 10
    assert not g.preview.audio and not g.preview.flags and g.preview.encoded >= 10
    assert g.preview.encoded <= g.preview.encoder_starts
    if final_read:
        # The FAT rehearsal ends in a physical readback. The model leaves
        # CMD17's SD success word in the latch after the DMA has finished.
        card = g.card
        assert not card.data and card.operation is None
        assert not card.reply or (card.commands[-1] == 17 and
                                  list(card.reply) == [0x900] and card.status & 8)
    else:
        assert not g.card.data and not g.card.reply and g.card.operation not in (24, 25)
    avi = read_movie(g.card)
    def number(at):
        return struct.unpack_from("<I", avi, at)[0]

    assert avi[:4] == b"RIFF" and avi[8:12] == b"AVI " and number(4)+8 == len(avi)
    assert (number(64), number(68)) == (1440,1080)
    movi = avi.index(b"movi")
    index = movi + number(movi-4)
    assert avi[index:index+4] == b"idx1"
    size = number(index+4)
    assert 0 < size <= len(avi)-index-8 and size % 16 == 0
    count, frames, chunks = 0, {}, []
    for pos in range(index+8, index+8+size, 16):
        tag, flags, offset, length = struct.unpack_from("<4sIII", avi, pos)
        p = movi+offset
        assert movi+4 <= p and p+8+length <= index and length
        assert avi[p:p+4] == tag and number(p+4) == length
        packet = avi[p+8:p+8+length]
        if tag == b"01wb":
            chunks.append(packet)
        else:
            assert tag == b"00dc" and flags & 16 and packet.startswith(b"\xff\xd8")
            # Compare the exact encoded scan between the native 624-byte
            # header and 16 bytes of trailing padding, even across SD writes.
            assert packet[624:-16] in SCANS, f"Unexpected JPEG scan at AVI offset {p:#x}"
            frames[p] = packet
            count += 1
    assert len(chunks) >= 2 and chunks == g.preview.chunks[:len(chunks)]
    assert count == number(48) and 10 <= len(frames) <= g.preview.encoded
    packets = set(frames.values())
    assert 2 <= len(packets) <= 64
    # Feed the guest's unmodified packets, including its own headers and
    # padding, to an independent decoder. Identical repeated samples need
    # only be decoded once.
    decoded = []
    for packet in packets:
        decoded.append(subprocess.run(["python3", "-I", "-c",
            "import io,sys; from PIL import Image; im=Image.open(io.BytesIO(sys.stdin.buffer.read())); "
            "assert im.size==(1440,1080); print(im.getextrema())"],
            input=packet, stdout=subprocess.PIPE, timeout=10, check=True).stdout.strip())
    assert sorted(set(decoded)) == [str(((v,v),)*3).encode() for v in (128,130)]
    print(f"PASS  native AVI, {count} indexed frames, {len(frames)} stored, {len(chunks)} PCM blocks")
    return avi


def run(trial, stop):
    h = start(trial)
    g = h.g
    h.status(2)
    for i, key in enumerate((4, 1)):
        h.send(h.packet(key))
        advance(h, i, key)
        h.snapshot(i+4)
        assert h.result == 2 and not h.locked
        assert h.controls == (0xa2 if i == 0 else 0x82)
    before = len(g.preview.displayed)
    if stop == "remote":
        # A stale UI or another host must not exit the native recording.
        for key in (5, 4):
            h.send(h.packet(key))
            h.status(5)
            assert h.result == 5 and h.controls == 0x82 and not h.shortcuts
        h.send(h.packet(1))
        advance(h, 2, 1)
    else:
        if stop == "unplug":
            g.power = 0x20
            g.advance(130)
            assert not g.get(0x11998c) and not g.get(0x1a2130)
            assert g.get(VIDEO_STATUS) & 10 == 2
        g.set(0xc0000040, 0x7f)
        g.advance(36)
        g.set(0xc0000040, 0xff)
        g.advance(365)
    if stop != "unplug":
        h.snapshot(4)
        assert not h.locked and h.command == (5 if stop == "remote" else 2)
    assert len(g.preview.displayed) > before
    avi = verify(h)
    g.power = 0x20
    g.advance(175)
    assert read_movie(g.card) == avi and not g.get(0x11fb28)
    print(f"PASS  remote Video, {stop} stop, continued preview and closed movie after unplug")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    select_build(parser)
    parser.add_argument("--bridge", action="store_true")
    args = parser.parse_args()
    if args.bridge:
        bridge(args.profile, movie=(start, advance, verify))
    else:
        for stop in ("remote", "physical", "unplug"):
            run(args.profile, stop)
