"""Battery sampling across v008 USB disk startup with synthetic inputs.

The guest owns the ADC callback, scheduler, rolling average and USB service.
Only conversion completion, cable state and the usual virtual controllers
are modeled. No calibration, physical charge level or safe update threshold
can be inferred from these counts. No real device or host drive is opened.
"""
from hashlib import sha256
import os
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

import checked_boot
from pack import fingerprint
from usb_start import Link, MASK, POWER, RESET, SETUP, USB, replay
from virtual_card import Guest, blank


CONTROL, RESULT, ADC_IRQ = 0xc00d0004, 0xc00d0008, 61
BASE, BARS, RING, DISK = 0x10cd18, 0xffa15, 0x10cd8c, 0x11fb28
SNAPSHOT = "d0b61b87fad468ce6c286b9dcbe21a7f4401489133d928f3040399832e083556"
UNKNOWN = 255


class Battery(Guest):
    def __init__(self, *args):
        super().__init__(*args)
        self.counts = 2250
        self.vary = False
        self.samples = []
        self.updates = []

        def converted(cpu, kind, addr, size, value, data):
            # The stock interrupt handler reads RESULT and tags the channel.
            if size == 2:
                assert cpu.reg_read(UC_ARM_REG_PC) == 0x6bb8 and value & 15 == 1
                self.samples.append(value >> 4)

        def averaged(cpu, pc, size, data):
            # After the native processing call. Check its early-out guard
            # and the latch which would set the guard for the next call.
            assert not self.get(BASE+0x14) & 255 and not self.get(BASE+0x26) & 65535
            assert self.get(BASE+0x50) == len(self.updates) % 4
            self.updates.append(self.get(self.clock))

        self.cpu.hook_add(UC_HOOK_MEM_WRITE, converted, None, BASE+0x32, BASE+0x32)
        self.cpu.hook_add(UC_HOOK_CODE, averaged, None, 0x71d4, 0x71d4)

    def signal(self):
        super().signal()
        if self.counts is None or not self.pending or ADC_IRQ in self.pending:
            return
        control = self.get(CONTROL)
        if not control & 0x40 or self.get(MASK) & (1 << (64-ADC_IRQ)):
            return
        assert not control & 7  # channel 1
        # A five-sample cycle avoids synchronizing with the four-tick task.
        delta = (0, 1, -1, 2, -2)[len(self.samples) % 5] if self.vary else 0
        self.set(RESULT, (self.counts+delta) << 4)
        self.set(CONTROL, (control & ~0x70) | 0x8080)
        self.pending.append(ADC_IRQ)

    def levels(self):
        return tuple(self.cpu.mem_read(BARS, 3))

    def verify_ring(self, counts):
        assert self.get(DISK) == 1 and self.get(BASE+0x15) & 255 == 1
        assert all(abs(self.get(RING+4*i)-counts) <= 2 for i in range(4))

    def stall(self):
        # Interrupts stop with the last correctly tagged word still in RAM.
        self.counts = None
        before, updates = len(self.samples), len(self.updates)
        mailbox = self.get(BASE+0x32) & 65535
        self.advance(680)
        assert before == len(self.samples) and mailbox == self.get(BASE+0x32) & 65535
        assert len(self.updates)-updates >= 4
        return len(self.updates)-updates


def stock():
    # Normal cold boot and early cable attachment. The guest completes its
    # first average after external power is present.
    h = replay(8, Path(os.environ["LEGACY8"]), blank(), Battery)
    g = h.g
    g.advance(300)
    g.verify_ring(2250)
    assert g.levels() == (3, 0, 5)
    advances = g.stall()
    g.verify_ring(2250)
    print(f"PASS  v008 disk, cold bars 3 and display 5 at 2250, "
          f"{advances} rolling updates without new conversions", flush=True)


def attach(g):
    h = Link(g)
    g.power = POWER
    h.wait_for_reset()
    h.event(RESET)
    h.request(1, 18, capture=False)
    g.advance(150)
    assert h.clocks == 2
    h.event(RESET)
    assert h.request(1, 18)[8:12] == bytes.fromhex("3f1b0183")
    assert h.request(2, 32)[13:17] == bytes((2, 8, 6, 80))
    assert g.get(DISK) == 1
    return h


def report(h, version):
    g = h.g
    assert not h.requests and not h.lanes and g.get(DISK) == 1
    g.set(USB+0x34c, 2)
    h.requests.extend([0x00014bc0, 0x0040484d])  # read-only HLK1 status
    h.receiving = True
    h.output.clear()
    h.event(SETUP)
    g.set(USB+0x34c, 0)
    h.event(16)
    h.receiving = False
    data = bytes(h.output)
    assert len(data) == 64 and data[:4] == b"HLK1"
    assert fingerprint(data[:60]) == int.from_bytes(data[60:], "little")
    assert int.from_bytes(data[8:12], "little") == version
    return data[31]


def linked(module, version):
    cfg = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
    with patch.object(checked_boot, "Guest", Battery):
        g, reads = checked_boot.check(module, {"HACKMERA.DAT": cfg})
    # Let the first average complete on battery for the linked comparison.
    g.advance(200)
    assert reads and g.levels() == (1, 0, 1)
    h = attach(g)
    before = g.card.changes.copy()
    observed = []

    def expect(fresh):
        # 0.3.2 retains the one-bar snapshot from USB startup.
        value = report(h, version)
        observed.append(value)
        assert value == (1 if version == 0x302 else fresh), (hex(version), observed, fresh)

    expect(UNKNOWN)  # Every sample since connection has been identical.
    g.vary = True
    for counts, bars in ((2250, 1), (2710, 3), (2480, 2), (2080, 0)):
        g.counts = counts
        g.advance(30)
        expect(UNKNOWN)  # Too few distinct spaced samples after a large jump.
        g.advance(760)
        expect(bars)
        assert set(g.samples[-10:]) == set(range(counts-2, counts+3))
        g.verify_ring(counts)
        assert g.levels() == (1 if counts == 2250 else 3, 0, 1)
    advances = g.stall()
    expect(UNKNOWN)
    g.counts = 2480
    g.advance(240)
    expect(2)
    # A perfectly constant signal is indistinguishable from a stalled ADC.
    g.vary = False
    g.advance(260)
    assert len(set(g.samples[-10:])) == 1
    expect(UNKNOWN)
    assert g.card.changes == before and not g.stopped
    print(f"PASS  0.3.{version & 255} disk, ±2 counts, "
          f"{advances} stale rolling updates, HLK1 bars {observed}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    stock()
    if "HACKMERA_MODULE_032" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_032"]).read_bytes()
        assert sha256(previous).hexdigest() == SNAPSHOT
        linked(previous, 0x302)
    previous = Path("build/hybrid/legacy-033/v008.arm").read_bytes()
    assert sha256(previous).hexdigest() == "68386a1e61e55efa80cae325528510355c348810ac43e13081789fed312e40d0"
    linked(previous, 0x303)
    if "HACKMERA_MODULE_034" in os.environ:
        pilot = Path(os.environ["HACKMERA_MODULE_034"]).read_bytes()
        assert sha256(pilot).hexdigest() == "a063315d32bb1727c7479b5b9bfe252bc725a49d250dbb8c72409c9631a6c4f5"
        linked(pilot, 0x304)
    if "HACKMERA_MODULE_035" in os.environ:
        awake = Path(os.environ["HACKMERA_MODULE_035"]).read_bytes()
        assert sha256(awake).hexdigest() == "1c9baf1dd2f5db36d771546da73d3003d94e735301ff8e0fd19354ddc8d8346b"
        linked(awake, 0x305)
    if "HACKMERA_MODULE_036" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_036"]).read_bytes()
        assert sha256(previous).hexdigest() == "f45046684ac81f2edcc23f53f8d92945a1760656815def1a17a61b1c93d65391"
        linked(previous, 0x306)
    if "HACKMERA_MODULE_037" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_037"]).read_bytes()
        assert sha256(previous).hexdigest() == "0305f1c46d5f8eb52960410e383e12073cd6823799a9389ccd2874ca449548b6"
        linked(previous, 0x307)
    if "HACKMERA_MODULE_038" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_038"]).read_bytes()
        assert sha256(previous).hexdigest() == "bebf8cfc7bdc7405c6eaae8810e92422ca55d24ac68278bbf70026886cfde6b9"
        linked(previous, 0x308)
    if "HACKMERA_MODULE_039" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_039"]).read_bytes()
        assert sha256(previous).hexdigest() == "0d71c438a6aca7982f1671c9d555ce2abec2f92edd493562da32c52dcd670106"
        linked(previous, 0x309)
    if "HACKMERA_MODULE_0310" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_0310"]).read_bytes()
        assert sha256(previous).hexdigest() == "29082e284282567d3060d7aa09ffa85200cd8a044b7b384979218019f15e4534"
        linked(previous, 0x30a)
    if "HACKMERA_MODULE_0311" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_0311"]).read_bytes()
        assert sha256(previous).hexdigest() == "4bddf521d66b5dd70ae8a4b65aba815d6c2877c6d7a61552f3b17b35eab2b55b"
        linked(previous, 0x30b)
    if "HACKMERA_MODULE_0312" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_0312"]).read_bytes()
        assert sha256(previous).hexdigest() == "26b510e5fd1cfecb94a771d0609ffd0b1980211afff8427b5a4f06c49fc3ab44"
        linked(previous, 0x30c)
    if "HACKMERA_MODULE_0313" in os.environ:
        previous = Path(os.environ["HACKMERA_MODULE_0313"]).read_bytes()
        assert sha256(previous).hexdigest() == "27e6b66a2b7d05d28a0172c828c90ddf5344189ee27b74bc4f2ef33fa2e71d66"
        linked(previous, 0x30d)
    if "HACKMERA_PREVIOUS_MODULE" in os.environ:
        previous = Path(os.environ["HACKMERA_PREVIOUS_MODULE"]).read_bytes()
        assert sha256(previous).hexdigest() == "5b94e2420bfd6438e11c669465a4e839a2779eb1418abc9c820733021690ae37"
        linked(previous, 0x30e)
    linked(Path("build/hybrid/v008.arm").read_bytes(), 0x30f)
