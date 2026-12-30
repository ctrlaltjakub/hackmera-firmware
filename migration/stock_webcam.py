"""Cardless stock webcam identification, offline, using LEGACY6, LEGACY8 and LEGACY12.

Compare standard UVC replies before streaming. Guest software is the exact
reference checked in startup.reference. The sensor bus, panel ID, USB
controller and host are simulated. Both connection orders start at the
assumed processor handoff. Cable-first does not test whether plugging in
can power the board or bring it to that point. No real device, recorded
video or driver access. For the physical measurements see docs/WEBCAM.md.
"""
from hashlib import sha256
import os
from pathlib import Path
import struct

from unicorn import UC_HOOK_MEM_WRITE

from display import CONTROL, DATA, SERIAL
from shooting import MENU, START
from startup import PROFILES
from stock_identification import NoCard, PANELS, WEBCAM
from usb_start import IRQ, Link, MASK, POWER, RESET, SETUP, USB


# SHA-256 of the compression header only, with no compressed image samples.
MJPEG_HEADER = "a9135e8f827f3eabecdf5c1bfb534bcd42a40d7a7eeb0deaf6b54e302b00dc67"


def read(link, request_type, request, value, index, length):
    """Feed a standard device or class read to the simulated controller."""
    g = link.g
    assert request_type in (0x80, 0xa1) and not link.requests and not link.lanes
    setup = struct.pack("<BBHHH", request_type, request, value, index, length)
    g.set(USB + 0x34c, 2)
    g.set(USB + 0x3bc, 0)
    link.requests.extend(struct.unpack("<II", setup))
    link.output.clear()
    link.receiving = True
    link.event(SETUP)
    consumed = 0
    while consumed < len(link.output):
        packet = len(link.output) - consumed
        assert packet == g.get(USB + 0x350) and 0 < packet <= 64
        consumed += packet
        assert consumed <= length
        g.set(USB + 0x34c, 0)
        link.event(16)
    link.receiving = False
    assert not link.requests and not link.lanes
    if g.get(USB + 0x3bc) & 1:
        assert not consumed
        return None  # stalled request
    assert consumed
    return bytes(link.output)


def records(config):
    pos = 0
    while pos < len(config):
        width = config[pos]
        assert 2 <= width <= len(config) - pos
        yield config[pos:pos+width]
        pos += width


def descriptors(link):
    def get(kind, size, number=0, language=0):
        result = read(link, 0x80, 6, kind << 8 | number, language, size)
        assert result and result[1] == kind
        if kind not in (2, 7):
            assert result[0] == len(result)
        return result

    device = get(1, 18)
    assert device[16:] == bytes((0, 1))  # no serial number, one configuration
    config = get(2, 225)
    assert get(2, 9) == config[:9]
    assert sha256(device + config).hexdigest() == WEBCAM
    languages = get(3, 255)
    assert languages == bytes((4, 3, 9, 4))
    indices = set(device[14:17])
    vc = False
    controls, streams = [], []
    for entry in records(config):
        kind = entry[1]
        if kind == 2:
            indices.add(entry[6])
        elif kind == 11:
            indices.add(entry[7])
        elif kind == 4:
            vc = entry[5:7] == bytes((14, 1))
            indices.add(entry[8])
        elif kind == 36 and vc:
            subtype = entry[2]
            if subtype == 2:
                indices.add(entry[7])
                assert entry[14:] == bytes((2, 0, 0))  # no camera-terminal controls
            if subtype in (3, 4, 5):
                indices.add(entry[-1])
            if subtype == 5:
                controls.append((entry[3], entry[7:10]))
            assert subtype in range(1, 6)  # no extension unit
        elif kind == 36 and entry[2] == 7:
            streams.append(struct.unpack_from("<HH", entry, 5))
    assert controls == [(5, bytes((2, 1, 0)))] and streams == [(1280, 720)]
    assert indices - {0} == {1, 2, 4}
    names = tuple(get(3, 255, i, 0x409) for i in sorted(indices - {0}))
    qualifier = get(6, 10)
    other = get(7, 225)
    assert other[2:] == config[2:] and get(7, 9) == other[:9]
    return (device, config, languages, *names, qualifier, other)


def controls(link):
    # UVC 1.0, interface 0, processing unit 5. The advertised bit zero
    # maps to brightness (selector 2). No SET requests.
    brightness = []
    for code in (0x81, 0x82, 0x83, 0x87, 0x84, 0x86):
        size = 1 if code == 0x86 else 2
        val = read(link, 0xa1, code, 2 << 8, 5 << 8, size)
        assert len(val) == size
        brightness.append(int.from_bytes(val, "little"))
    assert brightness == [16, 1, 255, 16, 1, 3]  # current, min, max, default, step, info
    # Standard video streaming Probe and Commit, before host selection.
    values = tuple(read(link, 0xa1, code, selector << 8, 1, 26)
                   for selector, code in ((1, 0x81), (1, 0x82), (1, 0x83), (1, 0x87), (2, 0x81)))
    assert values[3] is None  # Probe GET_DEF is not supported
    assert values[0] == values[1] == values[2] == values[4] and len(values[0]) == 26
    assert struct.unpack_from("<BBI", values[0], 2) == (1, 1, 333333)
    return brightness, values


def header(path, version):
    # Compare one existing header table per build, accounting for the USB
    # output geometry and 4:2:0 sampling. The actual frame encoder is not
    # simulated. The digest covers all 624 header bytes through start of scan.
    offset = {6: 0x1079d8, 8: 0x107aa0, 12: 0x107538}[version]
    data = bytearray(path.read_bytes()[offset:offset+624])
    assert data[:4] == b"\xff\xd8\xff\xc0" and data[13] == 0x21
    struct.pack_into(">HH", data, 7, 720, 1280)
    data[13] = 0x22
    assert sha256(data).hexdigest() == MJPEG_HEADER


def compare(version, panel, cold=False):
    path = Path(os.environ[f"LEGACY{version}"])
    g = NoCard(version, path)
    header(path, version)
    g.reply = panel
    link = Link(g)
    commands = []

    def window(cpu, kind, addr, size, value, context):
        if not g.get(CONTROL) & DATA:
            commands.append(value)

    def wait_for_reset():
        # With power present from handoff, check each slice so we catch
        # the first opportunity for the host to deliver a bus reset.
        for i in range(1600 if cold else 50):
            if cold and i:
                g.signal()
            g.advance(1 if cold else 5)
            if link.clocks and g.get(USB + 0x404) & RESET and not g.get(MASK) & (1 << (64-IRQ)):
                return
        raise AssertionError("Webcam did not become ready for USB reset")

    g.cpu.hook_add(UC_HOOK_MEM_WRITE, window, None, SERIAL, SERIAL)
    g.set(0xd000005c, 0x8c1d)
    g.set(0xd0000010, 0xffff)
    if cold:
        g.power = POWER
    _, _, main, root, _, display = PROFILES[version]
    for pc in (main, root, display):
        g.advance(1, 6000000, pc)
    g.advance(230, 60000, g.ui)
    if cold:
        wait_for_reset()
    else:
        g.advance(600)
        assert not link.clocks
    assert g.states == [START, MENU] and g.serial == 24
    if version == 8:
        assert g.get(0x107df8) >> 16 == panel
    # Confirm different LCD paths and two different sensor drivers ran.
    assert commands == [0x2a, 0x2b, 0x2c] * (len(commands)//3)
    assert bool(commands) == (panel == 0x9109)
    sensor = (g.sensor.address, g.sensor.count)
    assert sensor == ((0x36, 171) if version == 12 else (0x3c, 70))
    if not cold:
        g.power = POWER
        wait_for_reset()
    assert link.clocks == 1
    link.event(RESET)
    link.request(1, 18, capture=False)
    g.advance(150)
    assert link.clocks == 2
    link.event(RESET)
    result = descriptors(link), controls(link)
    order = "cable at handoff" if cold else "cable after menu"
    print(f"PASS  v{version:03} panel {panel:04x}, {order}, {len(commands)//3} LCD windows, "
          f"{sensor[1]} sensor writes, webcam checks passed", flush=True)
    return result


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    cases = [compare(v, panel, cold) for cold in (False, True) for v in (6, 8, 12) for panel in PANELS]
    assert all(result == cases[0] for result in cases)
    print(f"PASS  {sum(map(len, cases[0][0]))} descriptor bytes and 11 control replies "
          f"identical across all {len(cases)} simulations")
