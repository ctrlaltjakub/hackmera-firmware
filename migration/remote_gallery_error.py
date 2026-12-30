"""Inject a single short v008 thumbnail header read on an in-memory card.
Run with LEGACY8 and the current candidate kit. No physical device access.
Only the byte count at the read return changes. The guest owns error
handling, file closure, all UI actions and the subsequent photo capture.
"""
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from remote_gallery_controls import GALLERY, PLAY, SHUTTER, menu, settle
from shooting import MENU, PHOTO

OPEN, READ, CLOSE, UNLINK = 0xe2e48, 0xe2ea8, 0xe28e0, 0xe30a4
HEADER_RETURN, CLOSE_RETURN, DELETE_CURRENT, EXIT = 0xa448, 0xa458, 0x28a4, 0xa394


def run(count, returned):
    h = menu(trial="candidate")
    g, session = h.g, h.session

    def photo_mode():
        h.send(h.packet(PLAY))
        settle(h, PLAY)
        h.status(3)
        assert h.navigation and h.session == session and h.result == 2 and not h.locked

    def jpeg(index):
        dcim, _ = g.card.entry(g.card.root, b"DCIM       ")
        return g.card.read_file(dcim, f"PICT{index:04d}JPG".encode(), 200000)

    def capture(index):
        g.preview.sent, g.preview.strips = False, 0
        h.send(h.packet(SHUTTER))
        settle(h, SHUTTER)
        h.status(3)
        assert h.result == 2 and not h.locked and g.mode == PHOTO
        image = jpeg(index)
        assert image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9")
        return image

    photo_mode()
    originals = [capture(i) for i in range(count)]
    selected = f"C:\\DCIM\\PICT{count-1:04d}.jpg".encode()
    calls, handles = [], []
    commands, saved = len(g.card.commands), g.card.changes.copy()
    prior, command = len(g.states), h.command

    def observe(cpu, pc, size, data):
        value = cpu.reg_read(UC_ARM_REG_R0)
        caller = cpu.reg_read(UC_ARM_REG_LR)
        assert pc not in (DELETE_CURRENT, UNLINK), "Unexpected deletion attempt"
        if pc == OPEN:
            name = bytes(cpu.mem_read(value, 40)).split(b"\0")[0]
            assert name == selected and not calls, (name, calls)
            calls.append("open")
        elif pc == READ and caller == HEADER_RETURN:
            assert cpu.reg_read(UC_ARM_REG_R2) == 2
            handles.append(value)
            calls.append("read")
        elif pc == HEADER_RETURN:
            assert g.mode == GALLERY and value == 2 and calls == ["open", "read"]
            cpu.reg_write(UC_ARM_REG_R0, returned)
            calls.append("fault")
        elif pc == CLOSE and caller == CLOSE_RETURN:
            assert handles == [value]
            calls.append("close")
        elif pc == CLOSE_RETURN:
            assert value == 0
            calls.append("closed")
        elif pc == EXIT:
            assert cpu.reg_read(UC_ARM_REG_R1) == 0x7063
            calls.append("back")

    sites = (OPEN, READ, HEADER_RETURN, CLOSE, CLOSE_RETURN, EXIT, DELETE_CURRENT, UNLINK)
    hooks = [g.cpu.hook_add(UC_HOOK_CODE, observe, None, pc, pc) for pc in sites]
    try:
        g.stream = False
        h.send(h.packet(PLAY))
        g.advance(325)
        h.snapshot(2)
        assert h.session == session and h.command == command+1 and h.result == 2
        assert h.controls == 0x9e and not h.locked and h.selection == 1
        g.advance(150)
        assert g.mode == MENU and g.states[prior:] == [GALLERY, MENU]
        assert calls == ["open", "read", "fault", "close", "closed", "back"], calls
        assert not {24, 25}.intersection(g.card.commands[commands:]) and g.card.changes == saved
        assert g.card.operation is None and not g.card.data
    finally:
        for hook in hooks:
            g.cpu.hook_del(hook)
    print(f"PASS  {count} photo(s), {returned}/2 bytes read, file closed, Menu, no retry or SD writes", flush=True)

    # The only writes after the fault are from a fresh, intentional shutter.
    h.status(2)
    photo_mode()
    capture(count)
    assert h.session == session and not g.stopped and not h.transitions
    assert originals == [jpeg(i) for i in range(count)]
    print("PASS  new remote photo captured in the same session, earlier JPEGs unchanged", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    run(1, 0)
    run(2, 1)
