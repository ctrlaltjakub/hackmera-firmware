"""Offline v008 playback and Delete Current regression for the 0.3.15-dev module.

Run python3 -B hybrid/tests/playback.py after make hybrid-kit with LEGACY8 set.
The reference is used only in RAM. All media and file operations are synthetic.
Adapted from the web project's tests/playback.py.
"""
from hashlib import sha256
import os
from pathlib import Path
import struct

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

from camera import Camera, KIT, MODULE, ROOT, u32
from dng_header import build as dng_header


CURRENT = "afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"
LOADER = "e7fc1eaa9dd1c6a9b44d4f17b9a89545b2fb381715ffc3f9ceb53e733d411810"
ORIGINAL = "5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f"
JPG, AVI = r"DCIM\PICT0123.jpg", r"DCIM\MOVI0123.avi"
RAW, META = r"RAW\PICT0123.DNG", r"HMETA\PICT0123.HMR"


class Playback(Camera):
    locked = False
    fail = None

    def trap(self, cpu, pc, length, data):
        kind = self.io[pc]
        if kind in ("WIDTH","HEIGHT") or (kind == "MALLOC" and getattr(self,"low_memory",False)):
            value = self.image_size[kind=="HEIGHT"] if kind != "MALLOC" else 0
            cpu.reg_write(UC_ARM_REG_R0, value)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
            return
        if kind not in ("UNLINK", "STAT"):
            return super().trap(cpu, pc, length, data)
        path = bytes(cpu.mem_read(self.reg(0), 64)).split(b"\0", 1)[0].decode("ascii")
        assert path.startswith("C:\\")
        name = path[3:]
        result = 0
        if kind == "STAT":
            cpu.mem_write(self.reg(1), bytes([self.locked])+bytes(15))
        else:
            assert not self.open
            self.attempts.append(name)
            if name == self.fail or name not in self.card:
                result = -1
            else:
                del self.card[name]
        cpu.reg_write(UC_ARM_REG_R0, result & 0xffffffff)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def select(self, name):
        self.mu.mem_write(self.fw["PHOTO_PATH"], ("C:\\"+name+"\0").encode("ascii"))

    def delete(self, name, expected, *, locked=False, fail=None, damaged_preview=None):
        self.attempts = []
        self.locked, self.fail = locked, fail
        self.select(name)
        before = self.card.copy()
        caller = damaged_preview or 0x5e30
        self.run(caller, end=caller+4)
        assert not self.open and self.attempts == expected, (name, self.attempts, expected)
        removed = set(expected) - {fail}
        assert self.card == {k:v for k,v in before.items() if k not in removed}
        if not locked:
            assert self.saved == self.card

    def record(self, raw=True, mode=0, width=800):
        self.select(JPG)
        self.card[JPG] = b"synthetic JPEG"
        self.mu.mem_write(self.symbols["state"]+23, bytes([raw]))
        self.run("record_select", mode, width)
        self.run("record_finish", 0)
        data = self.card[META]
        assert len(data) == 100 and data[:4] == b"HMR1" and data[16] == mode
        return data


def check_hint(c, frame):
    # Decode the words using the compiled font and check the Play symbol.
    pixels = struct.unpack("<12800H", frame)
    for x, y, label in ((1, 55, "HOLD"), (11, 65, "2S")):
        for i, char in enumerate(label):
            glyph = " -0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ".index(char)
            bits = c.mu.mem_read(c.symbols["font"]+7*glyph, 7)
            for row, mask in enumerate(bits):
                pos = (y+row)*160+x+6*i
                assert pixels[pos:pos+5] == tuple(0xffff if mask & (16>>j) else 0 for j in range(5))
    for y, width in enumerate((1, 3, 5, 7, 5, 3, 1)):
        pos = (65+y)*160+2
        assert pixels[pos:pos+7] == (0xf609,)*width+(0,)*(7-width)
    assert sum(pixels[y*160:y*160+24].count(0xf609) for y in range(42, 52)) > 30


def display(c):
    # Follow the native thumbnail post, frame copy, icon compositor and
    # hybrid display handoff. Supply a virtual LCD and frame pool.
    browser = c.get(0x91a4)
    src, frame, dest, slot = 0x300000, 0x310000, 0x320000, 0x240000
    c.stub(0x144b0, "FRAME_SLOT")
    for pc, value in ((0xf0a24, 160), (0xf0a60, 80), (0xf0a9c, 1)):
        c.mu.mem_write(pc, u32(0xe3a00000+value)+u32(0xe12fff1e))
    c.put(c.get(0xa780), src)
    c.put(c.get(0x15c04)+24, slot)
    c.put(slot, dest)
    c.put(slot+4, 0)
    table, flags = c.get(0x147a8), c.get(0x147a0)

    def draw(media=1, flag=0, count=1, ready=1, screen=0x104, shade=0):
        c.put(c.get(0x7be4), screen)
        for loc, value in ((browser+1, ready), (browser+4, flag), (c.get(0x9b74)+8, media)):
            c.mu.mem_write(loc, bytes([value]))
        c.mu.mem_write(browser+10, struct.pack("<H", count))
        edge = struct.pack("<H", shade)*24
        original = (edge+b"AB"*112+edge)*80
        c.mu.mem_write(src, original)
        c.mu.mem_write(frame-4, b"HEAD"+bytes(25600)+b"TAIL")
        # Give each stock icon visible pixels in its real position.
        expected = bytearray(original)
        icons = [] if screen == 0x102 else [1, 8, 0x18]+([0x3a] if media == 3 else [])
        c.mu.mem_write(flags, bytes(16))
        for icon in icons:
            p = c.get(0x147ac)+12*icon
            w, h, x, y = [c.get(p+j, 2) for j in (0, 2, 8, 10)]
            c.put(table+4*icon, 0x340000)
            c.mu.mem_write(0x340000, b"XY"*(w*h))
            pos = flags+4*(icon//32)
            c.put(pos, c.get(pos) | (1 << (icon % 32)))
            for row in range(y, y+h):
                start = 320*row+2*x
                expected[start:start+2*w] = b"XY"*w
        c.events.clear()
        c.run(0xa584, 0, 0, 0, 0, 0, c.get(0xa780), 0, 0, 0, 0, 0, c.get(0x94a4), end=0xa5a0)
        [(kind, _, message)] = c.events
        assert kind == "POST" and message == 0x27000000+src
        c.events.clear()
        c.put(0x250000, frame)
        c.run(0x16c2c, message, end=0x153cc)
        assert [c.reg(i) for i in range(4)] == [frame, dest, 1, 0]
        assert c.mu.mem_read(src, 25600) == original
        assert c.mu.mem_read(frame-4, 4) == b"HEAD" and c.mu.mem_read(frame+25600, 4) == b"TAIL"
        out = c.mu.mem_read(frame, 25600)
        # Only the bottom-left hint rectangle may differ.
        for y in range(80):
            start = y*320+(48 if 40 <= y < 76 else 0)
            assert out[start:(y+1)*320] == expected[start:(y+1)*320]
        return out if out != expected else None

    before = c.card.copy()
    for media in (1, 3):
        for shade in (0, 0x0841, 0xffff):
            image = draw(media, shade=shade)
            assert image is not None
            check_hint(c, image)
    assert not draw(media=8) and not draw(media=3, flag=4) and not draw(flag=8)
    assert not draw(count=0) and not draw(ready=0)
    assert not draw(screen=0x105) and not draw(screen=0x102)
    c.run(0x220d8, 255)
    assert not draw()
    c.run(0x220d8, 2)
    assert c.card == before
    print("PASS  HOLD, Play, 2S and bin on photo and stopped video, stock image and icons intact")


def rotations(c):
    """Exercise all 12,800 pixels plus bounds, stale metadata and low memory."""
    frame = 0x300000
    media = c.get(0x9b74)
    note = r"HMETA\PICT0123.ROT"
    jpg = bytes(range(251))*133
    original = struct.pack("<12800H", *range(1, 12801))
    c.run(0x220d8, 2)
    c.put(c.get(0x7be4), 0x104)
    c.put(media+16, c.fw["PHOTO_PATH"])
    c.put(media+12, len(jpg))
    c.select(JPG)
    c.card[JPG] = jpg
    c.stub(0x9a3c, "LABEL")
    c.stub(0x86e48, "WIDTH")
    c.stub(0x86e60, "HEIGHT")
    c.put(0x11fb28, 0)
    c.put(0x151610, 0)

    def fingerprint(data):
        h = 2166136261
        for b in data:
            h = ((h ^ b) * 16777619) & 0xffffffff
        return h

    def marker(turns=1, data=jpg, length=None):
        body = struct.pack("<III", len(data) if length is None else length,
                           fingerprint(data), turns) + sha256(data).digest()
        return b"HRT1" + struct.pack("<I", fingerprint(body)) + body

    def shown(data, turns=0, size=(1440,1080), media_type=1, low_memory=False):
        if data is None: c.card.pop(note,None)
        else: c.card[note] = data
        c.image_size = size
        c.low_memory = low_memory
        c.mu.mem_write(media+8,bytes([media_type]))
        c.mu.mem_write(frame-4,b"HEAD"+original+b"TAIL")
        before = c.card.copy()
        c.events.clear()
        c.run(0xa580,1,frame,end=0xa584)
        assert not c.open and c.card == before
        assert c.events[-1] == ("LABEL",1,frame)
        assert c.mu.mem_read(frame-4,4) == b"HEAD" and c.mu.mem_read(frame+25600,4) == b"TAIL"
        out = bytes(c.mu.mem_read(frame,25600))
        if not turns:
            assert out == original
            return
        assert len([e for e in c.events if e[0] == "FREE"]) == 1
        if turns == 2:
            assert out == struct.pack("<12800H", *range(12800,0,-1))
            return
        src, dst = {(1440,1080):(112,60), (720,960):(64,106)}.get(size,(160,40))
        target = [0]*12800
        # The scaler uses fixed-point increments rounded down. Fractional
        # pitches take the lower pixel on an exact tie between two centres.
        def nearest(i, extent, count):
            return ((2*i+1)*extent - (extent%count != 0))//(2*count)
        for y in range(80):
            for x in range(dst):
                sx = (160-src)//2 + nearest(y, src, 80)
                sy = 79 - nearest(x, 80, dst)
                target[y*160 + (160-dst)//2 + x] = sy*160 + sx + 1
        if turns == 3: target.reverse()
        assert out == struct.pack("<12800H", *target), (size, turns)

    for size in ((1440,1080), (720,960), (1080,1080)):
        for t in (1,2,3): shown(marker(t),t,size)
    for invalid in (None, b"", marker()[:-1], marker()+b"x", b"X"+marker()[1:],
                    marker()[:-1]+bytes([marker()[-1]^1]), marker(0), marker(4),
                    marker(0xffffffff), marker(data=jpg[::-1]), marker(length=len(jpg)+1)):
        shown(invalid)
    shown(marker(), low_memory=True)
    for media_type in (3,8): shown(marker(),media_type=media_type)
    for state in (0x11fb28,0x151610):
        c.put(state,1)
        shown(marker())
        c.put(state,0)
    for replacement in (jpg[:-1], jpg+b'trailing'):
        c.card[JPG]=replacement
        shown(marker())
    c.card[JPG]=jpg
    c.run(0x220d8,255)
    shown(marker())
    c.run(0x220d8,2)
    c.card.pop(note)
    c.card.pop(JPG)
    print("PASS  Quarter turns pixel-for-pixel, portrait, landscape, bounds, no card, storage ownership, missing, stale or invalid hints, short and trailing reads, low memory")


def deletions(c):
    assert c.fw["PHOTO_PATH"] == c.get(0x2ba8)
    c.stub(c.fw["UNLINK"], "UNLINK")
    c.stub(0xe2ff0, "STAT")
    for addr in (0x2634, 0x2410, 0x2224, 0x21ac):
        c.stub(addr, "RESCAN")
    head, offsets = dng_header()
    label = offsets[270]
    data = bytes(1280*720*2)
    c.card[AVI] = b"synthetic movie"
    c.record()
    c.card[RAW] = head+data
    c.delete(JPG, [], locked=True)
    c.delete(JPG, [JPG], fail=JPG)
    assert c.get(0xa778) == c.get(0xa77c) == 0x7063
    for pc in (0xa350, 0xa3e0, 0xa46c, 0xa4dc, 0xa620):
        c.delete(JPG, [], damaged_preview=pc)
    c.card[JPG] = b"synthetic JPEG"
    c.delete(AVI, [AVI])
    c.card[AVI] = b"same number"
    c.delete(JPG, [JPG, RAW, META])
    c.record()
    c.delete(JPG, [JPG, META])  # Missing DNG.
    c.record(raw=False)
    c.card[RAW] = head+data
    c.delete(JPG, [JPG, META])
    assert c.record()[18] == 0  # Reused number with an existing DNG.
    c.delete(JPG, [JPG, META])

    c.card.pop(RAW)
    pair = c.record(mode=12, width=960)
    prefix = bytearray(head)
    prefix[label+10:label+16] = b"960/12"
    prefix[label+17:label+36] = pair[20:39].rstrip(b"\0").ljust(19)
    prefix[label+37:label+149] = pair[40:96].hex().encode()
    full = bytes(prefix)+data
    for wrong in (full[:-1], bytes(len(full)), full[:label+10]+b"800"+full[label+13:],
                  full[:label+14]+b"01"+full[label+16:], full[:label+37]+b"x"+full[label+38:]):
        c.card[META], c.card[JPG], c.card[RAW] = pair, b"synthetic JPEG", wrong
        c.delete(JPG, [JPG, META])
    c.card[RAW] = full
    for invalid in (None, pair[:-1]+bytes([pair[-1]^1]), pair):
        c.card[JPG] = b"synthetic JPEG"
        if invalid is None:
            c.card.pop(META, None)
        else:
            c.card[META] = invalid
            if invalid == pair:
                c.card[JPG] += b"new contents"
        c.delete(JPG, [JPG])
    c.card[JPG] = b"synthetic JPEG"
    c.delete(JPG, [JPG, RAW, META])
    print("PASS  Delete Current, matching pairs, locked or failed JPEG, same-number video and invalid records")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for the playback test")
    reference = Path(os.environ["LEGACY8"])
    assert reference.is_file() and reference.stat().st_size <= 0x200000
    original = reference.read_bytes()[:0x169000]
    module = MODULE.read_bytes()
    loader = (KIT/"loader.arm").read_bytes()
    assert sha256(original).hexdigest() == ORIGINAL and sha256(loader).hexdigest() == LOADER
    assert sha256(module).hexdigest() == CURRENT
    cfg = (ROOT/"tests/fixtures/web-normal.cfg").read_bytes()
    camera = Playback("v008", original, {"HACK.BIN": module, "HACKMERA.DAT": cfg})
    camera.mu.mem_write(0x21624, loader)
    camera.run(0x21624)
    assert camera.card["HACKLOG.TXT"].startswith(b"Hackmera 0.3.15-dev v008 ")
    assert b"Ready." in camera.card["HACKLOG.TXT"]
    camera.run(0x220d8, 2)
    assert camera.key(0x104, 48) == [0x7008] and camera.key(0x104, 4) == [0x7061]
    assert camera.handle(0x7008, 0x104) == 0
    print("PASS  0.3.15-dev", CURRENT, "long Play reaches stock playback")
    display(camera)
    rotations(camera)
    deletions(camera)
