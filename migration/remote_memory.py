"""Exercise the v008 allocator in a hybrid guest.

By default this simulates a two-buffer reservation with the standard module.
Use --bench to measure the three live slots in build/hybrid/remote.lab.
The scheduler, ordinary allocations and shutter are the guest's own.
RAW delivery and sustained video are unmodeled.
No camera is accessed, and all synthetic photographs stay in the virtual card.
"""
from contextlib import contextmanager
from pathlib import Path
import sys

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

from checked_boot import check
from pack import fingerprint
from preview import ENCODER, RESIZE
from remote_frame import HUD_CALL, HUD_RETURN, SIZE
from shooting import MENU, PHOTO, VIDEO


MALLOC, FREE = 0x544, 0x560  # hybrid/firmware/tools/fwaddrs.py
POOL = 0x10b094
VIDEO_ALLOCATED = 0xc760  # return from the fourth allocation, before audio transfers
# one/capture.c, raw_probe.c, detail.c and core/film.h. Hold even the two
# short-lived workspaces together to overestimate their simultaneous use.
RAW_WORK = (1600*(720+8) + 2*65536 + 32, 960*720*3//2 + 32,
            4*1280*2 + 2*2880 + 3*1024, 20480)


def pool(g):
    """Bounded, conservative 32-byte gap estimate from mods/scan.h plus node layout."""
    p = g.get(POOL+0x70)
    top = g.get(POOL+0x78)
    assert 0x1a0000 <= p == g.get(POOL+0x74) < top-80 and top == 0x800000
    blocks = []
    largest = 0
    for _ in range(512):
        end, following = g.get(p+36), g.get(p)
        assert not (p | end | following) & 3
        assert p+40 <= following <= top-40 and p+36 <= end < following
        blocks.append((p, end))
        largest = max(largest, following - ((end+44+31) & ~31))
        if following == top-40:
            assert not g.get(following)
            return largest, blocks
        p = following
    raise AssertionError("Invalid v008 pool")


@contextmanager
def paused(g, pc=HUD_RETURN):
    """Stop at a known task boundary, outside guest memory management."""
    def stop(cpu, address, size, data):
        cpu.emu_stop()

    token = g.cpu.hook_add(UC_HOOK_CODE, stop, None, pc, pc)
    try:
        g.advance(100, 68000, pc)
        yield
    finally:
        g.cpu.hook_del(token)


def service(g, routine, arg):
    """Call genuine malloc/free on the paused task and restore its registers."""
    cpu = g.cpu
    pc, sp = cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_SP)
    assert pc in (HUD_RETURN, VIDEO_ALLOCATED) and routine in (MALLOC, FREE)
    context = cpu.context_save()
    try:
        cpu.reg_write(UC_ARM_REG_R0, arg)
        cpu.reg_write(UC_ARM_REG_LR, pc)
        cpu.emu_start(routine, pc, count=1000000, timeout=1000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == pc and cpu.reg_read(UC_ARM_REG_SP) == sp
        result = cpu.reg_read(UC_ARM_REG_R0)
        if routine == MALLOC and result:
            assert 0x1a0000 <= result <= 0x800000-arg and not result & 3
        return result
    finally:
        cpu.context_restore(context)


def release(g, blocks):
    for p in reversed(blocks):
        service(g, FREE, p)


def mirror(g):
    """Proposed fallback: give back any partial reservation and stay local."""
    buffers = []
    for _ in range(2):
        p = service(g, MALLOC, SIZE)
        if not p:
            release(g, buffers)
            return [], len(buffers)
        buffers.append(p)
    assert abs(buffers[0]-buffers[1]) >= SIZE
    return buffers, 2


def pressure(g):
    baseline = pool(g)
    for count, spare in enumerate((22000, 43000)):
        load = service(g, MALLOC, baseline[0]-spare)
        assert load
        tight = pool(g)
        assert mirror(g) == ([], count)
        assert pool(g) == tight
        service(g, FREE, load)
        assert pool(g) == baseline


def jpeg(g):
    for _ in range(40):
        g.advance(11)
        if g.get(RESIZE) & 1:
            break
    assert g.get(RESIZE) & 1 and not g.get(ENCODER+0x23c0) & 1
    largest, _ = pool(g)
    g.preview.armed = True
    g.advance(19)
    assert g.get(ENCODER+0x23c0) & 1
    g.advance(336)
    assert g.preview.sent and g.preview.strips == 34 and not g.preview.flags
    assert not g.get(ENCODER+0x23c0) & 1
    assert any(block.startswith(b"\xff\xd8") for block in g.card.changes.values())
    return largest


def run(module, name):
    mode = VIDEO if name == "Video" else PHOTO
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[9], cfg[12], cfg[17] = 0, int(name == "RAW"), 0
    cfg[4:8] = fingerprint(cfg[8:]).to_bytes(4, "little")
    g, _ = check(module, {"HACKMERA.DAT": bytes(cfg)}, target=MENU)
    assert g.get(HUD_CALL) != 0xebfff851
    if mode == VIDEO:
        g.button(3, 38, 70)
    g.button(2, 38, 160)
    g.stream = True
    g.advance(136, 66000)
    assert g.mode == mode and len(g.preview.displayed) >= 6

    with paused(g):
        baseline = pool(g)
        if name == "RAW":
            pressure(g)
        buffers, count = mirror(g)
        assert count == 2
        mirrored = pool(g)
        for i, p in enumerate(buffers):
            g.cpu.mem_write(p, bytes([0x33+i])*SIZE)
        work = []
        if name == "JPEG with RAW reservations":
            work = [service(g, MALLOC, n) for n in RAW_WORK]
            assert all(work)

    if mode == VIDEO:
        sizes = []

        def observe(cpu, pc, size, data):
            sizes.append(cpu.reg_read(UC_ARM_REG_R1))

        g.cpu.hook_add(UC_HOOK_CODE, observe, None, 0x635a8, 0x635a8)

    # Real button scan in the model. The RAW warning covers the synthetic
    # centre row. Suspend its pixel comparison only while the warning clears.
    g.preview.closing = name == "RAW"
    g.set(0xc0000040, 0x7f)
    g.advance(36)
    g.set(0xc0000040, 0xff)
    if name == "RAW":
        g.advance(600)
        assert any(b"camera not ready for RAW" in block for block in g.card.changes.values())
        g.preview.closing = False
        stage = "RAW declined, both low-memory cases rolled back"
    elif mode == PHOTO:
        stage = f"{jpeg(g)} at JPEG scaler"

    if mode == PHOTO:
        before = len(g.preview.displayed)
        g.advance(80)
        assert len(g.preview.displayed) >= before+6

    with paused(g, VIDEO_ALLOCATED if mode == VIDEO else HUD_RETURN):
        if mode == VIDEO:
            assert sizes == [0x2d000, 0x140, 0x1cc010, 0x31da0]
            assert 0x1a0000 <= g.cpu.reg_read(UC_ARM_REG_R0) <= 0x800000-sizes[-1]
            stage = f"{pool(g)[0]} after initial recording allocations"
        assert g.mode == mode and not g.stopped
        for i, p in enumerate(buffers):
            assert g.cpu.mem_read(p, SIZE) == bytes([0x33+i])*SIZE
        release(g, work)
        if mode == PHOTO:
            assert pool(g) == mirrored
        occupied = len(pool(g)[1])
        release(g, buffers)
        assert len(pool(g)[1]) == occupied-2
        if mode == PHOTO:
            assert pool(g) == baseline
    print(f"PASS  v008 {name}, largest aligned gap {baseline[0]} bytes, "
          f"{mirrored[0]} with two LCD buffers, {stage}")


def bench(case, trial=False):
    """Measure remote.lab's own live allocations, including the third slot."""
    from remote_input import single_jpeg
    from remote_usb import menu, module_path, settle

    video = case == "Video"
    h = menu(2 if video else 1, trial=trial)
    g = h.g
    symbols = {name: int(k, 16) for k, _, name in
               (row.split() for row in module_path(trial).with_suffix('.map').read_text().splitlines())}
    # Resolve the position-independent module using its Photo receive call.
    call = g.get(0x1d614)
    assert call >> 24 == 0xeb
    base = 0x1d61c + ((call & 0xffffff) << 2) - symbols["receive"]
    start = g.get(base + symbols["pool"])
    config = g.get(base + symbols["remote_settings"])
    slot = SIZE + 16  # RGB565 and four u32 metadata fields in bench/remote.c
    slots = {start+i*slot for i in range(3)}
    initial, blocks = pool(g)
    # end is the last allocated word. The 40-byte node precedes the payload.
    allocated = {p+40: end+4-(p+40) for p, end in blocks}
    assert allocated[start] == 3*slot+1024
    if "hm_grade_workspace" in symbols:
        assert allocated[config] == 8864+2880+12*112  # private RAW log
        assert g.get(base+symbols["hm_grade_workspace"]) == config+8864
    else:
        assert allocated[config] == 8864
    latest = base + symbols["latest"]
    seen = {g.get(latest)}

    def publish(cpu, kind, addr, size, value, data):
        assert size == 4 and value in slots
        seen.add(value)

    g.cpu.hook_add(UC_HOOK_MEM_WRITE, publish, None, latest, latest)
    h.status(2)
    assert not h.locked
    h.send(h.packet(4))
    settle(h, 4)
    h.status(4 if video else 3)
    assert not h.locked and h.result == 2
    frozen = g.get(base + symbols["frozen"])
    assert frozen in slots
    pinned = bytes(g.cpu.mem_read(frozen, slot))
    with paused(g):
        baseline = pool(g)
        # Reserve the RAW workspaces without simulating sensor delivery.
        work = []
        if case == "JPEG with RAW reservations":
            work = [service(g, MALLOC, n) for n in RAW_WORK]
            assert all(work)
    h.send(h.packet(1))
    if video:
        g.advance(240, 68000, VIDEO_ALLOCATED)
        assert 0x1a0000 <= g.cpu.reg_read(UC_ARM_REG_R0) <= 0x800000-0x31da0
        during = pool(g)[0]
        stage = "after four video allocations, before audio"
    else:
        during = jpeg(g)
        single_jpeg(g.card)
        with paused(g):
            release(g, work)
            assert pool(g) == baseline
        stage = "at JPEG scaler"
    assert 0 < during < baseline[0]
    assert seen == slots and g.cpu.mem_read(frozen, slot) == pinned
    assert not h.transitions and not g.get(0x11fb28) and not g.stopped
    print(f"PASS  v008 {module_path(trial).name} {case}, three slots and pinned frame intact, "
          f"largest aligned gap {initial} at menu, {baseline[0]} at preview, {during} {stage}")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    if sys.argv[1:] in (["--bench"], ["--candidate-remote"]):
        for case in ("JPEG", "JPEG with RAW reservations", "Video"):
            bench(case, "candidate" if sys.argv[1] == "--candidate-remote" else False)
    else:
        assert len(sys.argv) == 1
        program = Path("build/hybrid/legacy-033/v008.arm").read_bytes()
        for case in ("JPEG", "RAW", "JPEG with RAW reservations", "Video"):
            run(program, case)
