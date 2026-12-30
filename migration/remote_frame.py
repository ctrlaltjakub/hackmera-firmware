"""Check the v008 hybrid LCD snapshot point without exporting a screen.

The guest draws onto numbered synthetic previews. Compare temporary digests
before the model's rotation and follow the destination to the panel transfer.
Neither rotation nor panel output is simulated pixel by pixel.
"""
from hashlib import sha256
from pathlib import Path

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

from checked_boot import check
from pack import fingerprint
from preview import ROTATE, surface
from shooting import PHOTO, VIDEO


PREVIEW_CALL = 0x161a8
HUD_CALL = 0x162f8
HUD_RETURN = HUD_CALL + 4
SUBMIT = 0x153cc
ROW = 160 * 2
SIZE = 80 * ROW


def gutters(pixels):
    # The scaler supplies only x=24..135. Check each margin independently.
    return tuple(any(any(pixels[y+start:y+start+48]) for y in range(0, SIZE, ROW))
                 for start in (0, ROW-48))


def verify(module, mode):
    cfg = bytearray(Path("hybrid/tests/fixtures/web-normal.cfg").read_bytes())
    cfg[9] = 1 if mode == PHOTO else 2
    cfg[4:8] = fingerprint(cfg[8:]).to_bytes(4, "little")
    guest, _ = check(module, {"HACKMERA.DAT": bytes(cfg)}, target=mode)
    assert guest.get(HUD_CALL) != 0xebfff851, "Hybrid overlay was not installed"

    # R0 holds the source on entry but need not survive a function call.
    source = label = None
    before = after = destination = None
    matched = []
    buffers = set()

    def draw(cpu, pc, size, data):
        nonlocal source, label, before, after, destination
        if pc == PREVIEW_CALL:
            assert source is None
            source = cpu.reg_read(UC_ARM_REG_R0)
            surface(source)
            label, _ = guest.preview.patterns[source]
            assert gutters(cpu.mem_read(source, SIZE)) == (False, False)
        elif pc == HUD_CALL:
            assert source == cpu.reg_read(UC_ARM_REG_R0)
            before = sha256(cpu.mem_read(source, SIZE)).digest()
        elif pc == HUD_RETURN:
            assert before is not None
            pixels = cpu.mem_read(source, SIZE)
            assert gutters(pixels) == (True, True)
            after = sha256(pixels).digest()
            # Photo adds a flash indicator. Video already has its icons.
            assert (after != before) == (mode == PHOTO)
        else:
            assert pc == SUBMIT and source == cpu.reg_read(UC_ARM_REG_R0)
            assert after == sha256(cpu.mem_read(source, SIZE)).digest()
            destination = cpu.reg_read(UC_ARM_REG_R1)

    def rotate(cpu, kind, addr, size, value, data):
        nonlocal source, label, before, after, destination
        if not value:
            return
        assert source == guest.reg[ROTATE] and destination == guest.reg[ROTATE+4]
        assert after == sha256(cpu.mem_read(source, SIZE)).digest()
        # Preview.rotate checks geometry and the numbered central row separately.
        matched.append(label)
        buffers.add(source)
        source = label = before = after = destination = None

    for pc in (PREVIEW_CALL, HUD_CALL, HUD_RETURN, SUBMIT):
        guest.cpu.hook_add(UC_HOOK_CODE, draw, None, pc, pc)
    guest.cpu.hook_add(UC_HOOK_MEM_WRITE, rotate, None, ROTATE+20, ROTATE+20)
    guest.stream = True
    guest.advance(136, 66000)
    shown = guest.preview.displayed
    assert guest.mode == mode and not guest.stopped
    assert len(shown) >= 6 and shown == sorted(set(shown))
    assert shown == matched[:len(shown)] and len(matched) <= len(shown)+1
    assert len(buffers) > 1
    print(f"PASS  v008 hybrid {'Photo' if mode == PHOTO else 'Video'}, "
          f"{len(shown)} complete 160x80 overlays matched at rotation, "
          f"{len(buffers)} source buffers tracked to panel transfers")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    program = Path("build/hybrid/legacy-033/v008.arm").read_bytes()
    for target in (PHOTO, VIDEO):
        verify(program, target)
