"""Offline v008 Photo input experiment. Run after make hybrid-kit with LEGACY8.

The original guest runs its scheduler, switch scanner, UI queue, Photo task
and FAT writer, with the built hybrid card extension. Python models a future
dedicated connection and its two adapters, posting and consuming a single
intent. No USB protocol, electrical attachment or disk export is exercised.
The card, scene, peripheral timing and encoded scan are synthetic.
"""
from pathlib import Path
import subprocess

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)

from checked_boot import check
from pack import fingerprint
from preview import RESIZE
from shooting import PHOTO
from virtual_card import SCAN, CLUSTER, SECTOR


# v008 sites already used by the hybrid extension and delayed_mount.
CABLE_CALL, PHOTO_RECEIVE = 0x7a20, 0x1d614
SEND, QUEUE, PHOTO_BUSY = 0x25990, 0x110e48, 0x11033a
CONTACTS, SHUTTER_BANK = 0xc0000000, 0xc0000040
SHUTTER, DOWN, UP = 0x7001, 0x7002, 0x7003
INTENT = 0x70e4  # simulator only, never post a raw shutter event


def photo():
    module = Path("build/hybrid/legacy-033/v008.arm").read_bytes()
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[9] = 1
    cfg[4:8] = fingerprint(cfg[8:]).to_bytes(4, "little")
    g, reads = check(module, {"HACKMERA.DAT": bytes(cfg)}, target=PHOTO)
    assert [r for r in reads if r != 0xfd] == [2, 3, 3, 2, 2, 3]
    # Direct Photo startup skipped the menu where the model releases Power.
    g.power = 0x20
    g.stream = True
    g.advance(136, 66000)
    assert len(g.preview.displayed) >= 6 and g.mode == PHOTO
    return g


class Remote:
    def __init__(self, g):
        self.g = g
        offsets = {name: int(k, 16) for k, _, name in
                   (row.split() for row in Path("build/hybrid/legacy-033/v008.map").read_text().splitlines())}

        def target(site):
            call = g.get(site)
            assert call >> 24 == 0xeb
            return site + 8 + ((call & 0xffffff) << 2)

        base = target(PHOTO_RECEIVE) - offsets["receive"]
        assert target(CABLE_CALL) == base + offsets["usb_detect"]
        self.sym = {name: base + offset for name, offset in offsets.items()}
        self.generation = 0
        self.pending = self.saved_sp = None
        self.queued = False
        self.results = []
        self.actions = []
        # Observe the real hybrid film callbacks and the native shutter routine.
        actions = {self.sym["up"]: DOWN, self.sym["down"]: UP, 0x1d0a4: SHUTTER}
        for pc, key in actions.items():
            g.cpu.hook_add(UC_HOOK_CODE, lambda c, p, n, k: self.actions.append(k), key, pc, pc)
        g.cpu.hook_add(UC_HOOK_CODE, self.post, None, CABLE_CALL, CABLE_CALL)
        handle = self.sym["handle"]
        g.cpu.hook_add(UC_HOOK_CODE, self.receive, None, handle, handle)

    def invalidate(self):
        # Invalidate outstanding frames even when the button is now released
        # or a reconnect returns to the same Photo screen.
        self.generation += 1

    def frame(self):
        return self.generation, self.g.get(self.g.clock)

    def offer(self, key, frame=None, intervening=None):
        assert key in (DOWN, SHUTTER) and not self.pending and not self.queued
        self.pending = key, frame or self.frame(), intervening

    def post(self, cpu, pc, size, data):
        # Simulate one call by the periodic task before its normal cable poll.
        # As in checked_boot.delayed_mount, the guest itself posts to its
        # scheduler queue. The UI can receive the event before SEND returns.
        if self.saved_sp is not None:
            assert cpu.reg_read(UC_ARM_REG_R0) == 0
            assert cpu.reg_read(UC_ARM_REG_SP) == self.saved_sp - 8
            cpu.reg_write(UC_ARM_REG_SP, self.saved_sp)
            self.saved_sp = None
        elif self.pending and not self.queued:
            self.queued = True
            self.saved_sp = cpu.reg_read(UC_ARM_REG_SP)
            cpu.reg_write(UC_ARM_REG_SP, self.saved_sp - 8)
            self.g.set(self.saved_sp - 8, 0)
            cpu.reg_write(UC_ARM_REG_R0, self.g.get(QUEUE))
            cpu.reg_write(UC_ARM_REG_R1, INTENT)
            cpu.reg_write(UC_ARM_REG_R2, 0)
            cpu.reg_write(UC_ARM_REG_R3, 0)
            cpu.reg_write(UC_ARM_REG_LR, pc)
            cpu.reg_write(UC_ARM_REG_PC, SEND)

    def receive(self, cpu, pc, size, data):
        # Emulate only the proposed preflight at the hybrid handle() boundary.
        # An accepted gesture continues through handle and the normal UI.
        g = self.g
        address = cpu.reg_read(UC_ARM_REG_R0)
        code = g.get(address)
        if code != INTENT:
            if 0x7000 <= code <= 0x700a or 0x7060 <= code <= 0x7066 or code in (0x70e1, 0x70e2):
                self.invalidate()
            return
        assert self.queued and self.pending
        key, (generation, issued), intervening = self.pending
        self.pending = None
        self.queued = False
        if intervening:
            intervening()
        if (generation == self.generation and (g.get(g.clock) - issued) % (1 << 32) <= 150
                and g.mode == PHOTO and cpu.reg_read(UC_ARM_REG_R1) == PHOTO
                and g.get(self.sym["menu"]) == 0xffffffff and not g.get(self.sym["busy"])
                and not g.get(PHOTO_BUSY) & 255 and g.get(CONTACTS) & 28 == 28
                and g.get(SHUTTER_BANK) & 128 and not g.get(0xd0000068) & 1):
            self.results.append(key)
            self.invalidate()  # a successful tap consumes the offered frame
            g.set(address, key)
        else:
            self.results.append(None)
            # Same return as a consumed, cancelled boot_choice in handle().
            cpu.reg_write(UC_ARM_REG_R0, 1)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))


def single_jpeg(card):
    # Card.verify assumes an initially empty card. The hybrid files occupy
    # earlier clusters, so follow this guest's allocation instead.
    folder, _ = card.entry(card.root, b"DCIM       ")
    directory = b"".join(card.read(folder+i) for i in range(CLUSTER))
    images = [directory[i:i+32] for i in range(0, len(directory), 32)
              if directory[i+8:i+11] == b"JPG"]
    assert len(images) == 1 and images[0][:11] == b"PICT0000JPG"
    row = images[0]
    length = int.from_bytes(row[28:32], "little")
    first = int.from_bytes(row[26:28] + row[20:22], "little")
    assert len(SCAN) + 1424 == length and 3 <= first < 126
    fat = card.read(card.first)
    second = int.from_bytes(fat[4*first:4*first+4], "little")
    assert 3 <= second < 128 and int.from_bytes(fat[4*second:4*second+4], "little") == 0xfffffff
    jpeg = b"".join(card.read(card.root + (cluster-2)*CLUSTER+i)
                    for cluster in (first, second) for i in range(CLUSTER))[:length]
    assert jpeg[1424:] == SCAN
    subprocess.run(["python3", "-I", "-c",
                    "import sys,io; from PIL import Image; im=Image.open(io.BytesIO(sys.stdin.buffer.read())); "
                    "sys.exit(0 if im.size==(1440,1080) and im.getextrema()==((128,224),)*3 else 1)"],
                   input=jpeg, check=True, timeout=10)


def run():
    g = photo()
    r = Remote(g)
    active = r.sym["active"]
    assert g.get(active) == 0
    before = r.frame()
    g.button(3, 38, 75)  # physical Down contact
    assert r.actions == [DOWN] and g.get(active) == 1
    assert g.get(g.clock) - before[1] < 150  # rejected for local input, not age
    r.offer(SHUTTER, before)  # local release already dispatched
    g.advance(12)
    assert r.results == [None] and r.actions == [DOWN]
    g.button(4, 38, 75)
    assert g.get(active) == 0
    fresh = r.frame()
    r.offer(DOWN, fresh)
    g.advance(75)
    assert r.results[-1] == DOWN and g.get(active) == 1
    r.offer(DOWN, fresh)  # repeating a consumed frame must not advance twice
    g.advance(12)
    assert r.results[-1] is None and r.actions == [DOWN, UP, DOWN]
    g.button(4, 38, 75)
    assert g.get(active) == 0
    print("PASS  v008 hybrid Photo, physical and queued Down select the same film")

    # A contact closes between posting and consuming the remote shutter.
    # The scanner still sees the press and emits its own normal release.
    r.offer(SHUTTER, intervening=lambda: g.set(CONTACTS, 28 & ~(1 << 3)))
    g.advance(38)
    assert r.results[-1] is None
    g.set(CONTACTS, 28)
    g.advance(75)
    assert g.get(active) == 1 and r.actions[-1] == DOWN
    g.button(4, 38, 75)
    old = r.frame()
    g.advance(155)
    r.offer(SHUTTER, old)
    g.advance(12)
    r.offer(SHUTTER, intervening=r.invalidate)  # simulated unplug and reconnect
    g.advance(12)
    assert r.results == [None, DOWN, None, None, None, None]
    assert r.actions == [DOWN, UP] * 3 and g.get(active) == 0
    print("PASS  v008 local press and release win, stale frame and simulated reconnect cancel")

    r.offer(SHUTTER)
    for _ in range(40):
        g.advance(11)
        if g.get(RESIZE) & 1:
            break
    assert g.get(RESIZE) & 1 and g.get(PHOTO_BUSY) & 255
    assert r.results[-1] == SHUTTER
    r.offer(SHUTTER)  # the guest is busy acquiring the first image
    g.preview.armed = True
    g.advance(19)
    assert r.results[-1] is None
    previous = len(g.preview.displayed)
    g.advance(336)
    assert len(g.preview.displayed) >= previous + 6
    assert g.preview.sent and g.preview.strips == 34 and g.mode == PHOTO and not g.stopped
    assert not g.get(PHOTO_BUSY) & 255 and not r.pending and not r.queued and not r.saved_sp
    assert r.actions == [DOWN, UP] * 3 + [SHUTTER]
    single_jpeg(g.card)
    print("PASS  v008 queued shutter, busy retry discarded, one decoded synthetic 1440x1080 JPEG")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    run()
