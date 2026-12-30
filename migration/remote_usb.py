"""An isolated v008 camera, real guest scheduler and virtual USB host.

Emulates SETUP, IN and OUT interrupts. No physical USB or card access.
No firmware, screen pixels or photographs are saved by this test.
"""
from pathlib import Path
import struct
import zlib

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from checked_boot import check
from remote_input import single_jpeg
from remote_link import FastLink
from usb_start import Link, POWER, RESET, SETUP, USB
from shooting import MENU, PHOTO, VIDEO


def select_build(ap):
    profiles = ap.add_mutually_exclusive_group()
    profiles.add_argument("--trial-remote", action="store_const", const="trial", dest="profile")
    profiles.add_argument("--candidate-remote", action="store_const", const="candidate", dest="profile")


def module_path(trial):
    name = "remote-candidate.lab" if trial == "candidate" else "remote-trial.lab" if trial else "remote.lab"
    return Path("build/hybrid", name)


def boot(trial=False):
    settings = Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes()
    module = module_path(trial)
    symbols = module.with_suffix(".map").read_text().split()
    assert "remote_prepare" in symbols and ("restore_apply" in symbols) == (trial == "candidate")
    g, reads = check(module.read_bytes(), {"HACKMERA.DAT": settings})
    assert reads and g.mode == MENU
    return g


class Host(FastLink):
    def __init__(self, g, trial=False):
        super().__init__(g)
        self.trial = trial
        self.frames = set()
        self.transitions = []
        self.visits = []
        def observe(cpu, pc, n, data):
            if pc == 0x153cc:
                p = cpu.reg_read(UC_ARM_REG_R0)
                data = bytes(cpu.mem_read(p, 25600))
                self.frames.add((g.mode, zlib.crc32(data)))
                self.visits.append((p, g.mode))
            else:
                self.transitions.append(pc)
        # Include the disk handler's bulk endpoint and queue startup calls.
        for pc in (0x153cc, 0x21eac, 0x6670, 0x6868, 0x655c, 0x673c, 0x88f0c, 0x2a20c):
            g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc)

    def io(self, cpu, kind, address, size, value, data):
        from unicorn import UC_MEM_READ
        super().io(cpu, kind, address, size, value, data)
        if kind==UC_MEM_READ and address==USB+0x354:
            self.g.set(address,self.outgoing.pop(0))

    def send(self, packet, reject=False, *, files=False):
        assert len(packet)==24
        g=self.g
        g.set(USB+0x3bc,0)
        g.set(USB+0x34c,2)
        assert not self.requests
        self.requests.extend([0x00015840 if files else 0x00015740,24<<16])
        self.event(SETUP)
        assert not self.requests
        if not (g.get(USB+0x3bc)&1):
            self.outgoing = list(struct.unpack("<6I",packet))
            g.set(USB+0x34c,0x40)
            g.set(USB+0x350,24)
            self.event(8)
            assert not self.outgoing
        assert bool(g.get(USB+0x3bc)&1)==reject
        if not reject:
            assert g.get(USB+0x350)==0
            g.set(USB+0x34c,0)
            self.event(16)

    def packet(self,key,held=0):
        b=struct.pack("<4sIIIBBBB",b"HMK1",self.session,self.frame,self.command+1,key,held,self.mode,0)
        return b+struct.pack("<I",zlib.crc32(b))

    def transfer(self, op, value, idx, n, reject=False, *, expected=None):
        g = self.g
        assert not self.requests and not self.lanes
        g.set(USB + 0x34c, 2)
        g.set(USB + 0x3bc, 0)
        self.requests.extend([op | value << 16, idx | n << 16])
        self.output.clear()
        self.receiving = True
        self.event(SETUP)
        assert not self.requests
        if reject:
            assert not self.output and g.get(USB + 0x3bc) & 1
        else:
            assert not g.get(USB + 0x3bc) & 1, (op,value,idx,n)
            if not n:
                # A no-data OUT request must return a zero-byte IN status.
                assert not self.output and not g.get(USB + 0x350)
                assert g.get(USB + 0x34c) & 0x109 == 0x109
                g.set(USB + 0x34c, 0)
                self.event(16)
            total = n if expected is None else expected
            assert 0 <= total <= n
            for i in range(0,total,64):
                length = min(64,total-i)
                assert g.get(USB + 0x350) == length and len(self.output) == i+length
                g.set(USB + 0x34c, 0)
                self.event(16)
            assert len(self.output) == total and not self.lanes
        self.receiving = False
        return bytes(self.output)

    def connect(self, hold=100, immediate_up=False):
        g = self.g
        selected = cursor(g)
        g.set(0xc0000000, 12)  # Up only
        g.advance(32)
        g.power = POWER
        g.advance(hold)
        assert cursor(g) == selected
        g.set(0xc0000000, 28)
        if immediate_up:
            g.advance(8)
            assert cursor(g) == selected
            g.button(4,38,95)
            assert selected == 1 and cursor(g) == 3
        else:
            g.advance(50)
            assert cursor(g) == selected
        assert self.clocks == 1 and not self.transitions
        g.advance(155)
        self.event(RESET)
        self.enumerate()
        print("PASS  isolated remote identity, standard USB controls, no drive or webcam",flush=True)

    def enumerate(self, controller=False):
        # The model verifies the standard requests and status stages. The
        # simulated controller does not model USB token address matching.
        assert self.transfer(0x0880, 0, 0, 1) == bytes(1)
        self.transfer(0x55c0, 1, 0, 64, True)
        head = self.transfer(0x0680, 0x100, 0, 8)
        self.transfer(0x0500, 7, 0, 0)
        d = self.transfer(0x0680, 0x100, 0, 64, expected=18)
        assert head == d[:8] and d[7] == 64 and not d[16]
        if self.trial:
            disk = bytes(self.g.cpu.mem_read(0xffd14,18))
            assert disk[8:12] == bytes.fromhex("3f1b0183") and disk[16] == 2
            assert d == disk[:16]+b"\0"+disk[17:]
        else:
            assert d[8:12] == b"\xff\xff\xfe\xff"
        header = self.transfer(0x0680, 0x200, 0, 9)
        cfg = self.transfer(0x0680, 0x200, 0, int.from_bytes(header[2:4],"little"))
        assert cfg[:9] == header and cfg[4] == 1 and cfg[9:17] == bytes([9,4,0,0,0,255,72,1])
        assert self.transfer(0x0680, 0x300, 0, 255, expected=4) == bytes([4,3,9,4])
        for i, name in enumerate(("Hackmera", "Hackmera Remote"),1):
            value = self.transfer(0x0680, 0x300+i, 0x409, 255, expected=2+len(name)*2)
            assert value[2:].decode("utf-16-le") == name
        assert self.transfer(0x0080, 0, 0, 2) == bytes(2)
        if controller:
            self.event(0x40000)  # v008 IRQ reports completed configuration as event 3
        else:
            self.transfer(0x0900, 1, 0, 0)
        assert self.transfer(0x0880, 0, 0, 1) == b"\1"
        assert self.transfer(0x0081, 0, 0, 2) == bytes(2)
        for endpoint in (0, 0x80):
            assert self.transfer(0x0082, 0, endpoint, 2) == bytes(2)
        self.transfer(0x0b01, 0, 0, 0)
        assert self.transfer(0x0a81, 0, 0, 1) == bytes(1)
        self.transfer(0xfea1, 0, 0, 1, True)  # no mass storage
        assert not self.transitions and not self.g.get(0x11fb28)

    def ready(self):
        # A reset invalidates frames including the one being drawn.
        self.g.advance(145)
        self.status(2)
        assert not self.locked and not self.command

    def status(self, mode):
        reply = self.transfer(0x55c0, 1, 0, 64)
        magic, session, frame, checksum, version, w, h, current, locked = struct.unpack_from("<4sIIIHHHBB",reply)
        self.session,self.frame,self.mode=session,frame,current
        self.command,self.result=struct.unpack_from("<IB",reply,28)
        self.locked=locked
        self.controls=reply[35]
        selection, = struct.unpack_from("<I", reply, 36)
        self.navigation = reply[40:44] == b"HNV1"
        self.gallery = int.from_bytes(reply[44:48], "little")
        self.shortcuts = int.from_bytes(reply[52:56], "little")
        self.files = reply[56:60] == b"HMF1"
        if reply[48:52] == b"HKS1":
            assert self.navigation
            extra = {2:0x1000, 3:0x1000, 4:16 if self.controls == 0xa2 else 0, 11:2}
            assert self.shortcuts == (0 if locked else extra.get(current, 0))
            if self.files:
                assert current == 2 and not locked and self.controls == 0x9e and selection
            else:
                assert not any(reply[56:60])
        else:
            assert not any(reply[48:60])
        assert not self.gallery or (current == 6 and self.navigation)
        assert self.navigation or not any(reply[40:44])
        if selection:
            assert current == 2 and selection in (0x31534d01, 0x31534d02, 0x31534d03)
        self.selection = selection & 255
        if self.selection and not locked:
            assert self.selection == cursor(self.g)
        assert self.controls & 0xc1 == 0x80 and (not locked or self.controls==0x80)
        assert locked in (0,1)
        assert magic == b"HMR1" and (version,w,h,current) == (1,160,80,mode), (mode,current)
        assert session and frame and zlib.crc32(reply[:60]) == int.from_bytes(reply[-4:],"little")
        return session, frame & 65535, checksum

    def snapshot(self, mode, during=None):
        session, number, checksum = self.status(mode)
        received = bytearray()
        for i in range(50):
            received += self.transfer(0x56c0, number, i, 512)
            if i == 9 and during:
                during()
        assert zlib.crc32(received) == checksum
        assert ({2:MENU,3:PHOTO,4:VIDEO,5:VIDEO,6:0x104,11:PHOTO}[mode],checksum) in self.frames
        assert not self.transitions and self.g.get(0x11fb28)==0
        print(f"PASS  all 400 packets match a displayed frame in mode {mode}",flush=True)
        return session, number, checksum


def cursor(g):
    return g.cpu.mem_read(g.get(0x25058)+1, 1)[0]


def menu(target=1, *, trial=False):
    g=boot(trial)
    h=Host(g,trial)
    assert target in (1,2) and cursor(g)==1
    if target==2:
        g.button(3,38,100)  # User chose Video before connecting.
    assert cursor(g)==target
    h.connect()
    h.ready()
    assert cursor(g)==target
    return h


def settle(h, key):
    # The guest receives the actual USB command. Supply elapsed time,
    # synthetic preview signals and scaler completions only.
    g=h.g
    if key==4:
        g.advance(190)
        assert g.mode in (PHOTO, VIDEO)
        g.stream=True
        g.advance(90)
    elif key==1 and g.mode==PHOTO:
        g.preview.armed=True
        g.advance(430)
        assert g.preview.strips==34 and not g.get(0x11033a)&255
    elif key==5 and g.mode in (PHOTO,VIDEO):
        selected=1 if g.mode==PHOTO else 2
        before=g.card.changes.copy()
        g.stream=False
        g.advance(250)
        assert not g.stopped and g.mode==MENU and cursor(g)==selected
        assert before==g.card.changes and not h.transitions
    else:
        raise AssertionError("Unexpected bridge gesture")


def gestures(h, stdin, stdout):
    """Serve the existing wire protocol. Each caller settles a single gesture
    before its acknowledgement is sent to the client."""
    while header := stdin.read(7):
        op, value, index, n = struct.unpack(">BHHH", header)
        if op == 0x57:
            assert (value, index, n) == (1, 0, 24)
            packet = stdin.read(24)
            h.send(packet)
            yield packet
            reply = bytes([1])
        else:
            assert op in (0x55, 0x56)
            reply = h.transfer(op << 8 | 0xc0, value, index, n)
        stdout.write(reply)
        stdout.flush()


def bridge(trial=False, *, movie=None, navigation=None):
    """Private, ordinary pipe to the Kotlin client. Keep diagnostics off stdout."""
    from contextlib import redirect_stdout
    import sys
    stdin, stdout=sys.stdin.buffer,sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        h=menu(trial=trial) if movie is None else movie[0](trial)
        packets=gestures(h,stdin,stdout)
        if navigation:
            navigation(h,packets)
            return
        keys=[]
        avi=None
        for packet in packets:
            key=packet[16]
            keys.append(key)
            if key==5 and movie is not None:
                assert keys==[4,1,1,5]
                avi=movie[2](h)
            if movie is None or key==5:
                settle(h,key)
            else:
                movie[1](h,len(keys)-1,key)
        assert not h.transitions and not h.g.stopped and h.g.mode==MENU
        if movie is None:
            assert keys==[4,1,5]
            single_jpeg(h.g.card)
        else:
            assert keys==[4,1,1,5] and avi is not None
            # After EOF, pass the closed virtual file to the Android AVI
            # reader over the test pipe. No such operation exists on USB.
            stdout.write(struct.pack(">I",len(avi)))
            stdout.write(avi)
            stdout.flush()


def enumeration(trial=False):
    h=menu(trial=trial)
    g=h.g
    stale=h.packet(4)
    h.transfer(0x0500, 2, 0, 0, True)  # address change while configured
    h.transfer(0x0900, 2, 0, 0, True)
    h.transfer(0x0900, 1, 1, 0, True)
    h.transfer(0x0b01, 1, 0, 0, True)
    h.transfer(0x0a81, 0, 1, 1, True)
    h.transfer(0x0082, 0, 1, 2, True)
    h.transfer(0x0880, 0, 0, 2, True)
    h.transfer(0x0900, 0, 0, 0)
    assert h.transfer(0x0880, 0, 0, 1)==bytes(1)
    h.transfer(0x0a81, 0, 0, 1, True)
    h.transfer(0x0500, 128, 0, 0, True)
    h.transfer(0x0500, 7, 1, 0, True)
    h.transfer(0x55c0, 1, 0, 64, True)
    h.send(stale,True)
    h.transfer(0x0900, 1, 0, 0)
    h.ready()
    round_trip=h.session
    h.event(0x40000)  # duplicate completion after a regular SET_CONFIGURATION
    h.status(2)
    assert h.session==round_trip and not h.transitions and not h.locked
    h.send(stale,True)
    h.send(h.packet(6),True)
    h.send(h.packet(4,2),True)
    for key,held in ((0,0),(0,1),(4,1),(2,1),(5,0),(5,1)):
        if key==4 and h.shortcuts&0x1000:
            continue  # Covered by remote_shortcuts.py.
        h.send(h.packet(key,held))
        h.status(2)
        assert h.result==5 and not h.locked
    g.advance(165)
    assert cursor(g)==1 and g.mode==MENU and not h.transitions
    print("PASS  deconfiguration, duplicate completion, invalid standard requests and local-only gestures")


def entry_release(trial=False):
    for hold,immediate in ((100,True),(230,True),(230,False)):
        g=boot(trial)
        h=Host(g,trial)
        # Very long Up can end without a native tap. A fresh press within
        # the release window must work, as must a later press after timeout.
        h.connect(hold,immediate)
        h.ready()
        if not immediate:
            assert cursor(g)==1
            g.button(4,38,125)
            h.status(2)
        assert cursor(g)==3 and not h.locked
        if h.navigation:
            assert h.controls==0x9e
        else:
            h.send(h.packet(4))
            h.status(2)
            assert h.result==5 and g.mode==MENU
        g.button(3,38,125)
        assert cursor(g)==1 and not h.transitions
    print("PASS  entry Up leaves the native selection intact, later physical Up and Down work")


def menu_animation(trial=False):
    """The selected icon pulses. Pixel equality cannot identify a menu item."""
    h = menu(trial=trial)
    g = h.g
    tagged = trial == "candidate"

    def pulse(where):
        sums = set()
        for _ in range(32):
            _, _, checksum = h.status(2)
            assert not h.locked and cursor(g) == where
            assert h.selection == (where if tagged else 0)
            sums.add(checksum)
            if len(sums) == 2:
                return sums
            g.advance(9)  # Normal phone cadence, about 80 ms.
        raise AssertionError("Expected the native menu icon to blink")

    first = pulse(1)
    # Physical Down changes the cursor before the next screen is ready.
    # The locked frame must retain the old selection until the redraw.
    g.set(0xc0000000, 20)
    g.advance(38)
    h.status(2)
    assert h.locked and h.selection == (1 if tagged else 0)
    g.set(0xc0000000, 28)
    for _ in range(40):
        g.advance(2)
        if cursor(g) == 2:
            break
    assert cursor(g) == 2
    h.status(2)
    assert h.locked and h.selection == (1 if tagged else 0)
    h.send(h.packet(4))  # A Play against that locked screen must do nothing.
    g.advance(125)
    second = pulse(2)
    assert h.result == 5 and h.controls == 0x9e
    h.send(h.packet(3))  # Fresh Down from the phone.
    g.advance(145)
    third = pulse(3)
    assert h.result == 2 and h.controls == (0x9e if h.navigation else 0x8c)
    # In the dim phase all three cursor positions can render identical pixels.
    assert len(first & second & third) == 1
    assert {(MENU, checksum) for checksum in first | second | third} <= h.frames
    assert g.mode == MENU and not h.transitions and not g.get(0x11fb28)
    print("PASS  animated menu, shared pixel checksum, physical and remote selection,",
          "frozen cursor tags" if tagged else "reserved cursor bytes clear")


def control(trial=False):
    h=menu(trial=trial)
    g=h.g
    h.snapshot(2)
    assert not h.locked and not h.command
    h.transfer(0x56c0, h.frame, 50, 512, True)
    h.transfer(0x56c0, h.frame-1, 0, 512, True)
    h.transfer(0x56c0, h.frame, 0, 511, True)
    # Reject corrupt, duplicate and prior-session keys.
    press=h.packet(4)
    h.send(press[:-1]+bytes([press[-1]^1]),True)
    h.event(RESET)
    h.send(press,True)
    h.enumerate(controller=True)
    h.ready()
    h.send(press,True)
    h.send(h.packet(4))
    h.event(RESET)  # cancel an accepted but undispatched intent
    h.enumerate()
    h.ready()
    assert g.mode==MENU and cursor(g)==1
    # Fresh choice followed by physical movement, including release.
    before=h.packet(4)
    g.button(3,38,70)
    h.send(before)
    g.advance(130)
    h.status(2)
    assert g.mode==MENU and cursor(g)==2 and h.result in (3,4)
    g.button(4,38,135)
    assert cursor(g)==1
    h.status(2)
    g.advance(180)
    h.send(h.packet(4))
    g.advance(90)
    h.status(2)
    assert g.mode==MENU and h.result==4
    print("PASS  invalid pages, checksum, bus reset, stale command and physical priority")
    h.send(h.packet(4))
    settle(h,4)
    h.snapshot(3,lambda:g.advance(96))
    assert h.result==2 and not h.locked
    b=h.packet(1)
    h.send(b)
    h.send(b,True)
    settle(h,1)
    h.snapshot(3)
    assert h.result==2 and not g.stopped and g.preview.displayed
    h.send(b,True)
    h.send(h.packet(1))
    g.power=0x20
    g.advance(195)
    assert not g.get(0x11998c) and not g.get(0x1a2130)
    assert not h.transitions and not g.get(0x11fb28)
    single_jpeg(g.card)
    print("PASS  remote Play and Shutter, one decoded JPEG, disconnect cancels another shot")


def saving(trial=False):
    """Do not wait for settle(). A busy card can outlive many phone polls."""
    h=menu(trial=trial)
    g=h.g
    h.status(2)
    assert h.controls==0x9e
    h.send(h.packet(4))
    settle(h,4)
    h.status(3)
    assert h.controls==(0xbe if h.navigation else 0xae)
    h.send(h.packet(1))
    g.preview.armed=True
    ticks=[]
    for _ in range(55):
        g.advance(9)  # About 80 ms between Android screen requests.
        state=g.get(0x10cd21)&255
        h.status(3)
        if not ticks or ticks[-1]!=state:
            ticks.append(state)
            h.snapshot(3)
        if state==0:
            assert h.locked and h.controls==0x80
        else:
            assert state==5
    assert ticks==[5,0,5] and not h.locked and h.command==2
    single_jpeg(g.card)
    print("PASS  status and all 400 packets stay readable while saving, controls locked")
    # Take a status read while physical Up is held. When the lock
    # expires the phone still cannot act on that old frame. A short physical
    # Down press exercises a competing input without creating a second photo.
    g.set(0xc0000000,12)
    h.status(3)
    assert h.locked and h.controls==0x80
    g.set(0xc0000000,28)
    h.send(h.packet(1))
    h.status(3)
    assert h.result==5 and not h.locked
    h.send(h.packet(5,1))
    h.status(3)
    assert h.result==5
    # The receiver re-checks physical priority before leaving the screen.
    h.send(h.packet(5))
    g.set(0xc0000000,20)
    g.advance(15)
    g.set(0xc0000000,28)
    g.advance(120)
    h.status(3)
    assert not h.locked and h.result in (3,4)
    h.send(h.packet(5))
    settle(h,5)
    h.snapshot(2)
    assert cursor(g)==1 and h.result==2
    single_jpeg(g.card)
    h.send(h.packet(3))
    g.advance(145)
    h.status(2)
    assert cursor(g)==2 and not h.locked and h.result==2
    h.send(h.packet(4))
    settle(h,4)
    h.snapshot(4)
    assert h.controls==0xa2
    print("PASS  locked, held and competing Back refused, idle Back returns to Menu and Video opens")


def video(trial=False):
    h=menu(2,trial=trial)
    g=h.g
    h.status(2)
    h.send(h.packet(4))
    settle(h,4)
    assert g.mode==VIDEO and not g.stopped
    h.snapshot(4,lambda:g.advance(78))
    assert h.result==2 and not h.locked
    h.send(h.packet(1))
    # Stop at the same fourth allocation as remote_memory. Audio is not
    # simulated. This is native recording setup only.
    from remote_memory import VIDEO_ALLOCATED
    g.advance(240,68000,VIDEO_ALLOCATED)
    assert 0x1a0000<=g.cpu.reg_read(UC_ARM_REG_R0)<0x800000 and not h.transitions
    print("PASS  remote Video selection, preview and start through recording allocations")


def normal(competing=False, *, trial=False):
    g=boot(trial)
    link=Link(g)
    if competing:
        g.set(0xc0000000,4)  # Up and Down together cannot request remote mode
        g.advance(32)
    g.power=POWER
    if competing:
        g.advance(98)
        g.set(0xc0000000,28)
        g.advance(52)
    else:
        g.advance(150)
    link.event(RESET)
    link.request(1,18,capture=False)
    g.advance(170)
    assert link.clocks==2 and g.get(0x11fb28)==1
    link.event(RESET)
    device=link.request(1,18)
    config=link.request(2,32)
    assert device[8:12]==bytes.fromhex("3f1b0183") and config[13:17]==bytes([2,8,6,80])
    print("PASS  original disk service with", "competing presses" if competing else "regular cable")


def trial_isolation(trial=True):
    g=boot(trial=trial)
    h=Host(g,trial=trial)
    first=len(g.card.commands)
    before=g.card.changes.copy()
    h.connect()
    h.ready()
    h.snapshot(2)
    for op,val,idx,n in ((0xff21,0,0,0), (0x4bc0,1,0x484d,64),
                         (0x4cc0,1,0,64), (0x4dc0,1,0,64), (0x5440,1,0,32)):
        h.transfer(op,val,idx,n,True)
    g.advance(160)
    assert not h.transitions and not g.get(0x11fb28)
    assert not {24,25}.intersection(g.card.commands[first:]) and g.card.changes==before
    # The stock scheduler writes a pair of preferences pages even when
    # disconnected. Compare the entire simulated chip with an idle run.
    idle=boot(trial=trial)
    idle.advance(g.get(g.clock)-idle.get(idle.clock)+4)
    assert idle.storage.preference_pages==g.storage.preference_pages==[0x170000,0x170100]
    assert g.storage.data==idle.storage.data and not g.storage.pending and not g.storage.left
    print("PASS  trial uses native v008 identity, no disk traffic or SD writes, chip matches idle")

    # Fault injection in the emulator only. Even a change to the original
    # serial index, which the trial does not advertise, must block entry.
    g=boot(trial=trial)
    h=Host(g,trial=trial)
    assert g.cpu.mem_read(0xffd14+16,1)==b"\x02"
    g.cpu.mem_write(0xffd14+16,b"\0")
    first=len(g.card.commands)
    g.set(0xc0000000,12)
    g.advance(32)
    g.power=POWER
    g.advance(100)
    g.set(0xc0000000,28)
    g.advance(210)
    assert not h.clocks and not h.transitions and not g.get(0x11fb28)
    assert not {24,25}.intersection(g.card.commands[first:])
    print("PASS  changed device descriptor blocks trial before USB startup")


if __name__=="__main__":
    import argparse
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    ap=argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--bridge",action="store_true")
    select_build(ap)
    args=ap.parse_args()
    trial=args.profile
    if args.bridge:
        bridge(trial)
    else:
        if trial:
            trial_isolation(trial)
        enumeration(trial)
        entry_release(trial)
        menu_animation(trial)
        control(trial)
        saving(trial)
        video(trial)
        normal(trial=trial)
        normal(competing=True,trial=trial)
