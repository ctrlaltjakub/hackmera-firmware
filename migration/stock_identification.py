"""What can an owner distinguish from an ordinary v008 photo or USB connection?

Replay the same original program with two different replies to its panel ID
read. Only the panel input changes within each pair. The sensor accepts the
usual setup writes and the encoder supplies a fixed synthetic scan. This tests
the stock file writer and USB descriptors, not real optics, a chip identity
read, live webcam streaming or every possible diagnostic path.
"""
from hashlib import sha256
import os
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE, UC_MEM_WRITE

from display import CONTROL, DATA, SERIAL
from shooting import Camera, MENU, START
from startup import PROFILES
from usb_start import IRQ, Link, MASK, MEASURED, POWER, RESET, SETUP, USB
from virtual_card import Guest, SECTOR, blank


PANELS = (0x9107, 0x9109)
# Device and configuration measured on one owner unit, without a card.
WEBCAM = "a3fd43f0c1ee3368c5a645a7040bd3d167004f9d67cfd9c2d5749bca097905d7"


def check_inputs(g, panel):
    assert g.serial == 24 and g.get(0x107df8) >> 16 == panel
    assert g.sensor.count == 70  # Sensor model accepts only write transactions.


def photo(path, volume, panel):
    g = Guest(8, path, volume)
    g.reply = panel
    commands = []

    def window(cpu, kind, addr, size, value, context):
        if not g.get(CONTROL) & DATA:
            commands.append(value)

    g.cpu.hook_add(UC_HOOK_MEM_WRITE, window, None, SERIAL, SERIAL)
    g.shoot(8, False)  # Includes decoding the synthetic JPEG and normal shutdown.
    check_inputs(g, panel)
    # Positive control from display.py. The two IDs genuinely select different
    # display paths. Only 0x9109 repeats window commands on this serial port.
    count = len(commands) // 3
    assert commands == [0x2a, 0x2b, 0x2c] * count
    assert (count > 0) == (panel == 0x9109)

    dcim, _ = g.card.entry(g.card.root, b"DCIM       ")
    sector, size = g.card.entry(dcim, b"PICT0000JPG")
    assert size > 1424
    header = b"".join(g.card.read(sector + i) for i in range((1424 + SECTOR - 1) // SECTOR))[:1424]
    assert len(header) == 1424 and b"Exif\0\0" in header
    return count, header, g.card.changes


class NoCard(Camera):
    """Use Camera's empty slot and the same cable signal as Guest."""
    power = 0

    def io(self, cpu, kind, addr, size, value, data):
        if self.power and addr == 0xd0000068 and kind != UC_MEM_WRITE:
            self.set(addr, self.power)
        super().io(cpu, kind, addr, size, value, data)


def descriptor(link, kind, length, index=0, language=0):
    # Standard device GET_DESCRIPTOR. Model the IN completions as well, so
    # the 225-byte webcam configuration arrives in four control packets.
    g = link.g
    g.set(USB + 0x34c, 2)
    assert not link.requests
    link.requests.extend([kind << 24 | index << 16 | 0x0680, length << 16 | language])
    link.output.clear()
    link.receiving = True
    link.event(SETUP)
    consumed = 0
    while consumed < len(link.output):
        chunk = len(link.output) - consumed
        assert chunk == g.get(USB + 0x350) and 0 < chunk <= 64
        consumed += chunk
        assert consumed <= length
        g.set(USB + 0x34c, 0)
        link.event(16)
    link.receiving = False
    assert not link.requests and not link.lanes
    assert len(link.output) >= 2 and link.output[1] == kind
    assert len(link.output) == (length if kind == 2 else link.output[0])
    return bytes(link.output)


def usb(path, volume, panel):
    webcam = volume is None
    g = NoCard(8, path) if webcam else Guest(8, path, volume)
    g.reply = panel
    link = Link(g)
    g.set(0xd000005c, 0x8c1d)
    g.set(0xd0000010, 0xffff)
    _, _, main, root, _, display = PROFILES[8]
    for pc in (main, root, display):
        g.advance(1, 6000000, pc)
    g.advance(230, 60000, g.ui)
    g.advance(600)
    assert g.states == [START, MENU] and not link.clocks
    g.power = POWER
    # No-card startup has a shorter initial host detection window.
    for _ in range(50):
        g.advance(5)
        if link.clocks and g.get(USB + 0x404) & RESET and not g.get(MASK) & (1 << (64-IRQ)):
            break
    assert link.clocks == 1
    link.event(RESET)
    link.request(1, 18, capture=False)
    g.advance(150)
    assert link.clocks == 2
    link.event(RESET)
    device = descriptor(link, 1, 18)
    config = descriptor(link, 2, 225 if webcam else 32)
    assert sha256(device + config).hexdigest() == (WEBCAM if webcam else MEASURED["identification"]["sha256"])
    languages = descriptor(link, 3, 255)
    assert languages == bytes((4, 3, 9, 4))
    # Disk reuses its product string for the serial. Webcam advertises no serial.
    assert device[14:17] == bytes((1, 2, 0 if webcam else 2))
    names = tuple(descriptor(link, 3, 255, i, 0x409) for i in (1, 2))
    check_inputs(g, panel)
    return device, config, languages, names


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    # Guest and Camera use startup.reference to check the full v008 digest.
    stock = Path(os.environ["LEGACY8"])
    empty = blank()
    a, b = [photo(stock, empty, panel) for panel in PANELS]
    assert a[1] == b[1] and a[2] == b[2]
    print(f"PASS  v008 panels 9107/9109 sent {a[0]}/{b[0]} serial windows, "
          f"identical 1424-byte EXIF headers and {len(a[2])} changed card sectors")
    for mode, volume in (("disk", empty), ("webcam", None)):
        first, second = [usb(stock, volume, panel) for panel in PANELS]
        assert first == second
        print(f"PASS  v008 panels 9107/9109 identical {mode} device, configuration and strings")
