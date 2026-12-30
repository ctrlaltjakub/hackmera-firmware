"""Observe standard LCD bus commands in a local startup replay only."""
from pathlib import Path
import os
from unicorn import UC_MEM_WRITE
from shooting import Camera, MENU, PROFILES, START

CONTROL, PINS, SERIAL = 0xc0000024, 0xc0000064, 0xc0090008
RESET, DATA, SELECT, CLOCK, WIRE = 8, 16, 1024, 2048, 4096
# Only commands whose public display protocol we test. Ignore manufacturer
# setup data, voltages, panel tables and drawing payloads.
FIELDS = {4:0, 0x11:0, 0x29:0, 0x3a:1, 0x36:1, 0x2a:4, 0x2b:4, 0x2c:0}


class Monitor(Camera):
    def __init__(self, number, path, reply):
        super().__init__(number, path)
        self.reply = reply
        self.resets = []
        self.bits = self.accumulator = self.length = 0
        self.manual, self.serialized = [], []

    def byte(self, value, target):
        if self.get(CONTROL) & DATA:
            if self.length:
                target[-1].append(value)
                self.length -= 1
        else:
            assert self.length == 0
            if value in FIELDS:
                self.length = FIELDS[value]
                target.append([value])

    def io(self, cpu, kind, addr, size, value, context):
        if kind == UC_MEM_WRITE:
            if addr == CONTROL and (self.get(addr)^value)&RESET:
                self.resets.append(bool(value&RESET))
            elif addr == PINS:
                if value & SELECT:
                    self.bits = 0
                elif value&CLOCK and not self.get(addr)&CLOCK and self.get(addr+4)&WIRE:
                    self.accumulator = (self.accumulator*2 + bool(value&WIRE)) & 255
                    self.bits += 1
                    if self.bits == 8:
                        self.byte(self.accumulator, self.manual)
                        self.bits = 0
            elif addr == SERIAL:
                self.byte(value, self.serialized)
        super().io(cpu, kind, addr, size, value, context)

    def verify(self, number):
        _, _, main, root, _, display = PROFILES[number]
        for target in (main,root,display):
            self.advance(1,6000000,target)
        self.advance(230,60000,self.ui)
        self.advance(365)
        assert self.states == [START,MENU] and self.serial == 24
        if number==8:
            assert self.get(0x107df8)>>16==self.reply
        assert self.resets == [True,False,True] and not self.length
        area = [[0x2a,0,24,0,103], [0x2b,0,0,0,159], [0x2c]]
        orientation = [[0x36,0xd8]] if self.reply == 0x9109 else []
        assert self.manual == [[4],[0x3a,5]]+orientation+[[0x11],[0x29]]+area
        if self.reply == 0x9109:
            assert len(self.serialized) >= 3
            assert self.serialized == area*(len(self.serialized)//3)
        else:
            assert not self.serialized
        print(f"PASS  v{number:03} panel {self.reply:04x} reset, identity, format, wake and 80x160 window")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    for number in PROFILES:
        variable = f"LEGACY{number}"
        if number == 6 and variable not in os.environ:
            continue
        for reply in (0x9109,0x9107):
            Monitor(number, Path(os.environ[variable]), reply).verify(number)
