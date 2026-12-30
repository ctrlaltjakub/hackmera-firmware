"""Remote display wake on v008, simulated cable and synthetic card only.

Use LEGACY8 and the candidate. --baseline reproduces the 0.3.13-dev failure.
--resume opens the app, stops polling, then returns after native LCD sleep.
The scanner owns elapsed time, the sleep flag and the physical button.
"""
import argparse

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2

from remote_files import finish, packet
from remote_idle import COUNTER, SCREEN_FLAG
from remote_input import SEND
from remote_usb import Host, boot, cursor
from shooting import MENU


def run(baseline, resume):
    g = boot("candidate")
    h = Host(g, "candidate")
    h.connect()
    g.advance(145)
    if resume:
        h.status(2)
        assert h.files
    before, saved = len(g.card.commands), g.card.changes.copy()
    selected, display, keys = cursor(g), [], []

    def sent(cpu, pc, n, data):
        event = cpu.reg_read(UC_ARM_REG_R1)
        if event == 0x6008:
            display.append(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R2), 1)[0])
        if 0x7000 <= event <= 0x700a or 0x7060 <= event <= 0x7066 or event == 0x70e4:
            keys.append(event)

    g.cpu.hook_add(UC_HOOK_CODE, sent, None, SEND, SEND)
    # The Menu has no sensor stream. Use shorter CPU slices while idle.
    for _ in range(2200):
        g.advance(10, 16000)
        if g.get(SCREEN_FLAG) & 255:
            break
    g.advance(175)
    assert display == [0] and g.get(SCREEN_FLAG) & 255
    h.transfer(0x55c0, 0, 0, 64, True)  # malformed status request
    g.advance(32)
    assert display == [0] and g.get(SCREEN_FLAG) & 255 and g.get(COUNTER)
    h.status(2)
    assert not h.files and not g.get(COUNTER)
    # One accepted status is sufficient, without a second poll or gesture.
    g.advance(33)
    if baseline:
        assert display == [0] and g.get(SCREEN_FLAG) & 255
        h.status(2)
        assert not h.files
        g.button(4, 32, 90)  # v008 consumes the press to wake the display.
    assert display == [0, 1] and not g.get(SCREEN_FLAG) & 255 and not keys
    for _ in range(4):
        h.status(2)
        g.advance(9)
        assert h.files and not h.command and not h.locked and h.selection == selected
    assert cursor(g) == selected and g.mode == MENU and display == [0, 1] and not keys
    h.send(packet(h), files=True)
    finish(h)
    assert g.card.changes == saved and not {24, 25}.intersection(g.card.commands[before:])
    print("PASS  Native LCD sleep, one wake by", "physical key" if baseline else "status",
          "and Files without a cursor change")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--resume", action="store_true")
    run(**vars(parser.parse_args()))
