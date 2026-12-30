"""Cross the normal v008 installation and restore boundaries in a RAM-only guest.

Use the Android JVM fixtures, or the exact synthetic InstallProbe files from
the disposable emulator. Never use a mounted volume as input or output. The
only optional output is a virtual camera's startup log and USB status.
INSTALL_DELAYED_STARTUP=1 selects the delayed-sound provider fixture only.

OWNER_DIAGNOSTIC_IMAGE selects the pinned private LAB restore rehearsal.
Add OWNER_INSTALL_CYCLE=1 to boot that restored chip and rehearse a new
Android install on a separate synthetic card. Both steps are offline only.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from checked_boot import attach_board
from loader_scope import SOUND, reference
from pack import fingerprint
from shooting import MENU, SPI, START, Storage
from startup import PROFILES
from stock_backup import Stock
from update_evidence import BUILDS, LENGTH, program
from usb_start import Link, POWER, RESET, SETUP, USB
from virtual_card import Card, blank, CLUSTER, SECTOR, SECTORS


NEW = "JH_5408202612250101_0852BD42.bin"
DELAYED = "JH_5408202612250101_0852BCD7.bin"
OLD = "JH_5408202505201029_0852C329.bin"
UPGRADE = BUILDS["v008"]["addr"]["UPGRADE"]
FINISH = BUILDS["v008"]["addr"]["UPD_FINISHED"]
MEDIA = b"test\n"
LOG = "HACKLOG.TXT"
STATES = ("HMST0.DAT", "HMST1.DAT")
CONFIG = "bdbf80a62866c084c3651fa6ef42fc36827e9eff368ed3402b85a28c2dcf0448"
DELAYED_CONFIG = "a3e9533c62b99f1791558b2cc7a2fcb1071e00da17bec98867d436b2a96961f6"


def delayed_startup():
    choice = os.getenv("INSTALL_DELAYED_STARTUP", "0")
    assert choice in ("0", "1")
    if choice == "1":
        assert "INSTALL_PROBE" in os.environ and "OWNER_DIAGNOSTIC_IMAGE" not in os.environ
    return choice == "1"


def installation_program(stock, delayed):
    normal = program(stock)  # Also verifies the normal installer digest.
    if not delayed:
        return normal
    image = bytearray(normal)
    image[SOUND] = struct.pack("<I", 0xe3a00001)
    assert sha256(image).hexdigest() == "988fd7e1ec2476ed635c7c802016a54545836b29261cc8a83fbce0e1cc0c5b62"
    return bytes(image)


class Scratch(Storage):
    """Additional SPI chip commands observed in the updater only."""
    def __init__(self, image):
        super().__init__(image, 8)
        self.erases, self.pages, self.reads = [], [], []

    def write(self, offset, value, registers):
        cmd = value & 255
        if offset == 4 and cmd:
            addr = registers[SPI+16] << 16 | registers[SPI+12]
            if cmd == 216 or (cmd == 2 and addr < 0x170000):
                assert self.pending and not self.left and not self.fifo and not registers[SPI+32]
                self.pending = False
                if cmd == 216:
                    block = addr & ~65535
                    assert block == len(self.erases)*65536 and block <= 0x170000
                    self.erases.append(block)
                    self.data[block:block+65536] = b"\xff"*65536
                else:
                    assert registers[SPI+28] == 256 and addr == len(self.pages)*256 < LENGTH
                    assert self.data[addr:addr+256] == b"\xff"*256
                    self.left, self.pos = 256, addr
                    self.pages.append(addr)
                return
            if cmd == 3 and addr < 0x170000:
                self.reads.append(addr)
        super().write(offset, value, registers)


def card_image(files):
    with tempfile.TemporaryDirectory() as work:
        volume = Path(work)/"scratch.fat"
        with volume.open("xb") as f:
            f.truncate(SECTORS*SECTOR)
            f.seek(0)
            f.write(blank())
        subprocess.run(["mmd", "-i", volume, "::DCIM", "::SPIDCIM"], check=True)
        for name, data in {"DCIM/PICT0001.JPG": MEDIA, **files}.items():
            subprocess.run(["mcopy", "-i", volume, "-", "::"+name], check=True, input=data)
        with volume.open("rb") as f:
            return f.read(12 << 20)


def file_on_card(card, directory, name):
    """The program file alone occupies more than 40 clusters."""
    for sector in range(directory, directory+CLUSTER):
        data = card.read(sector)
        for offset in range(0, SECTOR, 32):
            row = data[offset:offset+32]
            if row[:11] == name:
                cluster = (int.from_bytes(row[20:22], "little") << 16) | int.from_bytes(row[26:28], "little")
                start = card.root + CLUSTER*(cluster-2)
                assert cluster >= 2 and start < SECTORS
                return start, int.from_bytes(row[28:32], "little")
    raise AssertionError(name)


def verify_media(card):
    photos, _ = file_on_card(card, card.root, b"DCIM       ")
    sector, size = file_on_card(card, photos, b"PICT0001JPG")
    assert card.read(sector)[:size] == MEDIA and size == len(MEDIA)


def start(chip, volume, module=None, display=0x9109, *, startup_sounds=None):
    g = Stock(8, Path(os.environ["LEGACY8"]), volume)
    g.storage = Scratch(chip)
    g.cpu.mem_write(0, chip[512:512+PROFILES[8][1]])
    g.reply = display
    g.set(0xd000005c, 0x8c1d)
    g.set(0xd0000010, 0xffff)
    if module:
        g.board = attach_board(g, module)
    if startup_sounds is not None:
        # Observe v008's play request (index 2) and whether HACK.BIN has
        # started at that instant. No audio service is replaced or sampled.
        def observe(cpu, pc, n, ctx):
            if cpu.reg_read(UC_ARM_REG_R0) == 2:
                startup_sounds.append(bool(module and g.board[1]))
        g.cpu.hook_add(UC_HOOK_CODE, observe, None, 0x1e850, 0x1e850)
    _, _, main, root, _, display_task = PROFILES[8]
    for pc in (main, root, display_task):
        g.advance(1, 6000000, pc)
    g.advance(230, 60000, g.ui)
    return g


def update(g, target, name):
    # The original mount task must find the update and start the updater.
    # No substitute file service, updater call, or assumed directory result.
    progress = []
    def observe(cpu, pc, n, ctx):
        if pc == FINISH:
            if not progress:
                return  # The same button poll also runs before the update.
            assert progress[-1] == (1, 99)
            cpu.emu_stop()
        else:
            progress.append((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))

    for pc in (FINISH, 0x208f0):
        g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)
    g.advance(4000, 68000, UPGRADE)
    pointer = BUILDS["v008"]["addr"]["DIRENT"] + 18
    assert bytes(g.cpu.mem_read(pointer, 33)) == name.encode()+b"\0"
    assert not g.storage.erases and not g.storage.pages
    # Startup reads art and sound resources. Count only the verification pass.
    g.storage.reads.clear()
    g.advance(5000, 68000, FINISH)
    assert g.cpu.reg_read(UC_ARM_REG_PC) == FINISH and progress[-1] == (1, 99)
    assert g.calls.count(UPGRADE) == 1 and any(x.endswith(name.encode()) for x in g.opens)
    flash = g.storage
    assert flash.erases == list(range(0, 0x180000, 65536))
    assert flash.pages == flash.reads == list(range(0, LENGTH, 256))
    assert flash.data[:LENGTH] == target and not flash.left
    assert flash.data[LENGTH:0x180000] == b"\xff"*(0x180000-LENGTH)
    assert flash.data[0x180000:] == b"\x6d"*0x80000
    verify_media(g.card)
    print("PASS  native card search, progress, 24 erases, 5776 written and verified pages", name, flush=True)
    return bytes(flash.data)

def handoff(g, film_count=1):
    link = Link(g)
    g.power = POWER
    link.wait_for_reset()
    link.event(RESET)
    link.request(1, 18, capture=False)
    g.advance(150)
    assert link.clocks == 2
    link.event(RESET)
    disk = link.request(1, 18)
    assert disk[8:12] == bytes.fromhex("3f1b0183")
    g.set(USB+0x34c, 2)
    link.requests.extend([0x00014bc0, 0x0040484d])
    link.receiving = True
    link.output.clear()
    link.event(SETUP)
    ans = bytes(link.output)
    assert len(ans) == 64 and ans[:4] == b"HLK1"
    assert fingerprint(ans[:60]) == int.from_bytes(ans[60:], "little")
    assert struct.unpack_from("<HH", ans, 4) == (0x9109, 0x140a)
    sector, n = file_on_card(g.card, g.card.root, b"HACKLOG TXT")
    assert 0 < n <= SECTOR
    log = g.card.read(sector)[:n]
    assert b"Link %08x." % int.from_bytes(ans[16:20], "little") in log
    assert b"Applied config %08x." % int.from_bytes(ans[12:16], "little") in log
    assert 0 <= film_count <= 16 and b"Ready. Films %d." % film_count in log
    verify_media(g.card)
    print("PASS  first boot, card log and live USB response from the same startup", flush=True)
    return ans, log


def checked_file(path, size):
    assert not path.is_symlink() and path.is_file() and path.stat().st_size == size, path.name
    data = path.read_bytes()
    assert len(data) == size
    return data


def provider_tag(path, prefix, header):
    assert path.resolve(strict=True) == path.absolute() and path.is_dir() and not path.is_mount()
    tag, = path.glob(prefix+"??????.TAG")
    token = checked_file(tag, len(header)+36)
    assert token.startswith(header)
    uid = token[len(header):]
    assert re.fullmatch(rb"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", uid)
    assert tag.name == prefix + uid[:6].decode().upper() + ".TAG"
    return tag.name, token, uid


def install_markers(probe):
    tag, token, uid = provider_tag(probe, "HI", b"Hackmera ")
    markers = {tag: token, LOG: (b"!HML "+uid).ljust(SECTOR),
               STATES[0]: b"!S0 "+uid[:24], STATES[1]: b"!S1 "+uid[:24]}
    for name in (LOG, *STATES):
        assert checked_file(probe/name, len(markers[name])) == markers[name], name
    return markers


def retained_markers(installation):
    """Android finishes by renaming the exact installation tag to HMLINK.ID."""
    tag, = (name for name in installation if name.endswith(".TAG"))
    return {"HMLINK.ID": installation[tag], **{name: installation[name] for name in STATES}}


def check_provider_log(data, cfg, *, padded):
    """The provider's one-film v008 fixture, with no trailing stale bytes."""
    assert len(data) == (SECTOR if padded else 244)
    body = data.rstrip(b" ") if padded else data
    assert re.fullmatch(
        rb"Hackmera " + re.escape(Path("hybrid/firmware/VERSION").read_bytes().strip()) +
        rb" v008 at [0-9a-f]{8}\r\nLink [0-9a-f]{8}\.\r\n"
        rb"Remote available\.\r\nPhoto stamp 0\.\r\nVolume 954004 clusters of 32768 bytes\.\r\n"
        rb"Applied config %08x\.\r\nSensor family SP140A\. Deferred power sound %d\.\r\n"
        rb"Ready\. Films 1\. RAW support 1\. Startup 0\.\r\n" % (fingerprint(cfg[8:]), cfg[20]), body)


def verify_install_slots(card, installation, log):
    check_provider_log(log, installation["HACKMERA.DAT"], padded=True)
    # Compare both complete guest FATs with the original, before any repair.
    before = Card(card.base)
    for i in range(card.first, card.first+card.length):
        assert card.read(i) == card.read(i+card.length) == before.read(i), i
    tag, = (name for name in installation if name.endswith(".TAG"))
    for name in (tag, LOG, *STATES):
        stem, ext = name.split(".")
        short = f"{stem:8}{ext:3}".encode()
        assert before.entry(before.root, short, limit=127) == card.entry(card.root, short, limit=127)
        assert before.read_file(before.root, short, SECTOR) == installation[name]
        expected = log if name == LOG else installation[name]
        assert card.read_file(card.root, short, SECTOR) == expected, name
    print("PASS  padded report in the reserved slot, both states and FATs unchanged", flush=True)


def inputs(delayed=False):
    if "INSTALL_PROBE" in os.environ:
        path = Path(os.environ["INSTALL_PROBE"])
        assert (path/"DCIM/PICT0001.JPG").read_bytes() == MEDIA
        markers = install_markers(path)
        keys = {"HACK.BIN": 65536, "HACKMERA.DAT": 9504, (DELAYED if delayed else NEW): LENGTH}
        assert {a.name for a in path.iterdir()} == set(keys) | set(markers) | {"DCIM", "SPIDCIM"}
        return {**markers, **{key: checked_file(path/key, size) for key, size in keys.items()}}
    phone = Path(os.environ["HYBRID_TEST_OUTPUT"])
    return {"HI678ABC.TAG": b"synthetic transaction",
            "HACK.BIN": (phone/"extension.arm").read_bytes(),
            "HACKMERA.DAT": (phone/"first-install.cfg").read_bytes(),
            NEW: (phone/"normal.image").read_bytes()}


def restore_inputs(module, cfg, stock, installation):
    expected = {"HACK.BIN": module, "HACKMERA.DAT": cfg, OLD: stock}
    if "INSTALL_RESTORE" not in os.environ:
        return expected
    path = Path(os.environ["INSTALL_RESTORE"])
    assert (path/"DCIM/PICT0001.JPG").read_bytes() == MEDIA
    tag, token, _ = provider_tag(path, "HR", b"Hackmera restore ")
    expected[tag] = token
    if LOG in installation:
        expected.update(retained_markers(installation))
    assert {a.name for a in path.iterdir()} == set(expected) | {LOG, "DCIM", "SPIDCIM"}
    for name, data in expected.items():
        assert checked_file(path/name, len(data)) == data, name
    expected[LOG] = checked_file(path/LOG, SECTOR if LOG in installation else 244)
    check_provider_log(expected[LOG], cfg, padded=LOG in installation)
    return expected


def refuse_restore(chip, files, display, label):
    guest = start(chip, card_image(files), files["HACK.BIN"], display=display)
    guest.advance(1150)
    assert guest.states == [START, MENU] and UPGRADE not in guest.calls
    assert not guest.storage.erases and not guest.storage.pages
    assert guest.storage.data[:LENGTH] == chip[:LENGTH]
    verify_media(guest.card)
    print("PASS  refused restore before erasing any program pages", label, flush=True)


def owner_chip(path):
    # This one experimental v008 program already contains the same loader.
    # Do not import its preferences, internal pictures, or card contents.
    assert path.is_file() and path.stat().st_size in (LENGTH, 0x200000)
    with path.open("rb", buffering=0) as f:
        image = f.read(LENGTH)
    assert sha256(image).hexdigest() == "2447244ada4a993e2563a58017d21cbb1007b0e0f9e561a711475cdf0c824da0"
    assert image[0x21824:0x218d0] == Path("build/hybrid/loader.arm").read_bytes()
    return image.ljust(0x180000, b"\xff")+b"\x6d"*0x80000


def owner_rehearsal(path, stock, module, cfg):
    chip = owner_chip(path)
    volume = card_image({"HACK.BIN": module, "HACKMERA.DAT": cfg, OLD: stock})
    guest = start(chip, volume, module)
    restored = update(guest, stock, OLD)
    assert restored[:LENGTH] == stock and not guest.card.changes
    print("PASS  diagnostic program can reach a virtual v008 restore through the normal card module")
    return restored, volume


def unchanged(g, chip):
    assert not g.stopped and UPGRADE not in g.calls
    assert not g.storage.erases and not g.storage.pages
    assert not g.storage.pending and not g.storage.left
    # The guest can save preferences between the program and internal media.
    assert g.storage.data[:0x170000] == chip[:0x170000]
    assert g.storage.data[0x180000:] == chip[0x180000:]
    verify_media(g.card)


def owner_stock_boot(restored, restore_volume):
    # Leave the original restore file on the same virtual card. Stock must
    # run its own version check and reach the menu without loading HACK.BIN.
    stock_boot = start(restored, restore_volume)
    stock_boot.advance(800)
    assert stock_boot.states == [START, MENU] and stock_boot.calls.count(0x21624) == 1
    assert not any(b"HACK.BIN" in name.upper() for name in stock_boot.opens)
    unchanged(stock_boot, restored)
    print("PASS  LAB to v008 cold boot, no repeat restore or media changes", flush=True)

    return stock_boot


def owner_reinstall(stock_boot, volume, installation):
    module, cfg = installation["HACK.BIN"], installation["HACKMERA.DAT"]
    assert sha256(cfg).hexdigest() == CONFIG
    installer = start(bytes(stock_boot.storage.data), volume)
    installed = update(installer, installation[NEW], NEW)
    assert not installer.card.changes

    # Keep the new installer present too. The guest must check the sensor,
    # load the Android settings and identify this exact startup over USB.
    hybrid = start(installed, volume, module)
    hybrid.advance(780)
    assert hybrid.states == [START, MENU]
    reads, started, page = hybrid.board
    assert len(started) == 1 and page() == 1
    assert [r for r in reads if r != 0xfd] == [2, 3, 3, 2, 2, 3]
    status, log = handoff(hybrid)
    version = Path("hybrid/firmware/VERSION").read_bytes().strip()
    major, minor, revision = map(int, version.split(b"-")[0].split(b"."))
    assert log.startswith(b"Hackmera " + version + b" ")
    assert status[8:12] == bytes((revision, minor, major, 0))
    assert status[12:16] == cfg[4:8] and any(status[16:20])
    for name, data in ((b"HACK    BIN", module), (b"HACKMERADAT", cfg)):
        assert hybrid.card.read_file(hybrid.card.root, name, len(data)) == data
    unchanged(hybrid, installed)
    print(f"PASS  reinstalled Android {version.decode()}, current settings and live hardware, no repeat", flush=True)
    return hybrid, status


def owner_install_cycle(restored, restore_volume, installation):
    """Cold-start the resulting chip twice, each time with a new virtual CPU.

    As in start(), the CPU begins at the modeled v008 program handoff.
    No physical reset or Android permission to restore a LAB unit is implied.
    """
    stock_boot = owner_stock_boot(restored, restore_volume)
    # Change cards, not chips. Carry forward even preferences saved by the
    # stock boot. Use the already verified Android installer and its own tag.
    owner_reinstall(stock_boot, card_image(installation), installation)


def verify_chime_settings(stock, module, cfg):
    """Replay two subsequent starts per program without rewriting guest flash."""
    assert sha256(cfg).hexdigest() == CONFIG
    for delayed in (False, True):
        image = installation_program(stock, delayed).ljust(0x200000, b"\xff")
        silent = bytearray(cfg)
        silent[13] &= ~1
        silent[20] = int(delayed)
        struct.pack_into("<I", silent, 4, fingerprint(silent[8:]))
        for mounted in (False, True):
            files = {"HACK.BIN": module, "HACKMERA.DAT": bytes(silent)} if mounted else {}
            sounds = []
            guest = start(image, card_image(files), module if mounted else None,
                          startup_sounds=sounds)
            guest.advance(780)
            assert guest.states == [START, MENU] and not guest.storage.erases
            # A normal installation plays before it can read the card. The
            # delayed program can only play if its card requests sound.
            assert sounds == ([] if delayed else [False]), (delayed, mounted, sounds)
            if mounted:
                status, _ = handoff(guest)
                assert status[12:16] == silent[4:8]
            else:
                verify_media(guest.card)
    print("PASS  startup with mute selected and with the card module absent for both sound timings", flush=True)


def exercise():
    reinstall = os.getenv("OWNER_INSTALL_CYCLE") == "1"
    if reinstall and not os.getenv("OWNER_DIAGNOSTIC_IMAGE"):
        raise SystemExit("OWNER_INSTALL_CYCLE=1 requires OWNER_DIAGNOSTIC_IMAGE")
    stock = reference(8)
    delayed = delayed_startup()
    name = DELAYED if delayed else NEW
    installation = inputs(delayed)
    module = installation["HACK.BIN"]
    cfg = installation["HACKMERA.DAT"]
    target = installation_program(stock, delayed)
    assert module == Path("build/hybrid/v008.arm").read_bytes()
    assert installation[name] == target and len(cfg) == 9504
    assert sha256(cfg).hexdigest() == (DELAYED_CONFIG if delayed else CONFIG)
    assert cfg[20] == delayed and cfg[13] == 31
    assert cfg[:4] == b"HMF2" and fingerprint(cfg[8:]) == int.from_bytes(cfg[4:8], "little")
    assert cfg[36:46] == b"TRY-X 400\0"
    if "INSTALL_PROBE" not in os.environ and "OWNER_DIAGNOSTIC_IMAGE" not in os.environ:
        verify_chime_settings(stock, module, cfg)
    initial = stock.ljust(0x180000, b"\xff")+b"\x6d"*0x80000
    volume = card_image(installation)
    first = start(initial, volume)
    installed = update(first, target, name)
    assert not first.card.changes
    sounds = []
    second = start(installed, volume, module, startup_sounds=sounds)
    second.advance(780)
    assert second.states == [START, MENU] and not second.storage.erases
    assert sounds == [delayed], sounds
    print("PASS  one startup sound request", "after" if delayed else "before", "the card module started", flush=True)
    status, log = handoff(second)
    assert status[12:16] == cfg[4:8]
    if LOG in installation:
        verify_install_slots(second.card, installation, log)
    if "INSTALL_REPORT" in os.environ:
        report = Path(os.environ["INSTALL_REPORT"])
        report.mkdir(mode=0o700, exist_ok=False)
        for name, data in (("status.bin", status), ("HACKLOG.TXT", log)):
            with (report/name).open("xb") as f:
                f.write(data)

    # Fresh virtual volume for the next transfer. Require the exact Android
    # files whenever a provider output directory was supplied.
    files = restore_inputs(module, cfg, stock, installation)
    refuse_restore(installed, files, 0x9107, "different panel")
    refuse_restore(installed, dict(files, **{OLD: stock[:-512]}), 0x9109, "missing final sector")
    damaged = bytearray(stock)
    damaged[-1] ^= 1
    refuse_restore(installed, dict(files, **{OLD: bytes(damaged)}), 0x9109, "damaged final byte")
    restore = card_image(files)
    third = start(installed, restore, module)
    restored = update(third, stock, OLD)
    if "HMLINK.ID" in files:
        for name, data in retained_markers(installation).items():
            stem, ext = name.split(".")
            assert third.card.read_file(third.card.root, f"{stem:8}{ext:3}".encode(), SECTOR) == data
    fourth = start(restored, restore)
    fourth.advance(800)
    assert fourth.states == [START, MENU] and UPGRADE not in fourth.calls
    assert not fourth.storage.erases
    verify_media(fourth.card)
    print("PASS  wrong panel refuses restore, original starts without repeating the update")
    if "OWNER_DIAGNOSTIC_IMAGE" in os.environ:
        restored, volume = owner_rehearsal(Path(os.environ["OWNER_DIAGNOSTIC_IMAGE"]), stock, module, cfg)
        if reinstall:
            owner_install_cycle(restored, volume, installation)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    exercise()
