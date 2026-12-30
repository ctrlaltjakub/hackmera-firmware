"""Exercise an isolated copy of the controls using the firmware's own scan code.

Without arguments this uses the local desktop build. With --device and --request
it also compares every returned state on the named experimental USB session.
No commands go to the real camera's buttons, menus, media or update service.
"""
import argparse
import ctypes
import json
from pathlib import Path
import struct
from client import Lab
from extract import checked

HERE = Path(__file__).resolve().parent
POWER, SHUTTER, UP, DOWN, PLAY = 1, 2, 4, 8, 16
SCENE, SAMPLE, RESULT = 0x79, 0x7a, 0x7b
NO_SENSOR, NO_CARD, EMPTY, FILES, WRAP, FILM, OFF = 1, 2, 4, 8, 16, 32, 64
FIELDS = ("mode menu row choice job notice film flash stamp start raw detail field "
          "suppressed pending dirty ms count current seconds").split()
MODES = ("off splash menu photo video recording playback playing paused options clock shortcut "
         "delete confirm card webcam saving finishing shutdown review installing restart").split()
JOBS = ("none photo record stop load play pause exit delete all format clock shutdown update").split()


class Controls:
    def __init__(self, link=None, frames=None):
        self.ref = ctypes.CDLL(str(HERE.parent / "build" / "lab-reference.so"))
        self.ref.reference_step.argtypes = [ctypes.c_uint, ctypes.c_uint16, ctypes.c_void_p]
        self.ref.reference_step.restype = ctypes.c_bool
        self.ref.reference_draw.argtypes = [ctypes.c_void_p]
        self.ref.reference_draw.restype = ctypes.c_bool
        self.frames = frames
        self.link = link
        self.steps = self.checks = self.mask = 0
        self.state = {}
        capabilities = link.ask(0x70)[20:28] if link else b""
        self.preview = capabilities[4:] == b"LCD1"
        self.compared = 0
        if link and capabilities[:4] != b"KEY1":
            raise ValueError("This lab session doesn't support isolated button replay")

    def send(self, op, arg):
        if not 0 <= arg <= 65535:
            raise ValueError("Invalid input")
        out = ctypes.create_string_buffer(32)
        if not self.ref.reference_step(op, arg, out):
            raise ValueError(f"Rejected input {op:02x}/{arg:04x} at sample {self.steps}")
        if self.link:
            reply = self.link.ask(op, arg)
            if out.raw != reply:
                raise ValueError(f"Camera and desktop differ at {self.steps}, "
                                 f"{op:02x}/{arg:04x}, {reply.hex()} vs {out.raw.hex()}")
        self.steps += 1
        self.state = dict(zip(FIELDS, struct.unpack("<16B4I", out.raw)))
        for key, names in (("job", JOBS), ("mode", MODES)):
            self.state[key] = names[self.state[key]]
        return self

    def reset(self, flags=0):
        self.mask = 0
        return self.send(SCENE, flags)

    def sample(self, ms, mask):
        if ms < 0 or not 0 <= mask < 32:
            raise ValueError("Bad sample")
        while ms > 2047:
            self.send(SAMPLE, (2047 << 5) | self.mask)
            ms -= 2047
        self.mask = mask
        return self.send(SAMPLE, (ms << 5) | mask)

    def wait(self, ms):
        return self.sample(ms, self.mask)

    def press(self, mask, duration=100):
        if duration < 24:
            raise ValueError("Use sample() to test switch bounce")
        return (self.sample(0, mask).wait(24).wait(duration-24)
                .sample(0, 0).wait(24))

    def done(self, job, error=0, clip=False):
        self.expect(job=job)
        return self.send(RESULT, JOBS.index(job) | (error << 8) | (int(clip) << 15))

    def expect(self, **expected):
        for key, value in expected.items():
            if self.state[key] != value:
                raise AssertionError(f"Step {self.steps}, expected {key}={value}, got {self.state}")
        self.checks += 1
        return self

    def screen(self, name):
        if self.frames is None and not self.preview:
            return self
        out = (ctypes.c_uint16 * (160*80))()
        if not self.ref.reference_draw(out):
            raise ValueError("No simulated session")
        if self.preview:
            info = self.link.ask(0x7c)
            if info[:12] != struct.pack("<4sHHI", b"LCD1", 160, 80, self.state["ms"]):
                raise ValueError("Unexpected screen or timestamp")
            wire = b"".join(self.link.ask(0x7d, i) for i in range(800))
            pixels = struct.unpack("<12800H", wire)
            if pixels != tuple(out):
                k = next(i for i, p in enumerate(pixels) if p != out[i])
                raise AssertionError(f"{name} differs at ({k%160}, {k//160})")
            out = pixels
            self.compared += 1
        if self.frames is not None:
            self.frames.mkdir(exist_ok=True, parents=True)
            rgb = bytearray(b"P6\n160 80\n255\n")
            for p in out:
                rgb.extend(((p >> 11)*255//31, ((p >> 5) & 63)*255//63, (p & 31)*255//31))
            (self.frames / f"{self.checks:03}-{name}.ppm").write_bytes(rgb)
        return self


def trace(c):
    # The fixture contains samples taken at switch-down observations and at
    # legacy release notifications. Insert explicit 24 ms stable samples.
    path = HERE / "observed" / "buttons-9109.json"
    data = json.loads(path.read_text())
    c.reset(FILES | WRAP).wait(620).press(SHUTTER).expect(mode="photo")
    cursor = 0
    released = 0
    for timestamp, _, _, _, keys in data["samples"]:
        previous = c.mask
        c.sample(timestamp-cursor, keys).wait(24)
        cursor = timestamp+24
        if previous and not keys:
            if previous == UP:
                c.expect(mode="photo", film=11)
            elif previous == DOWN:
                c.expect(mode="photo", film=0)
            elif previous == PLAY:
                c.expect(mode="playback", current=1).done("load", clip=True)
            elif previous == SHUTTER:
                c.expect(mode="playback").done("play").expect(mode="playing")
            released += 1
    if released != 4:
        raise ValueError("Expected the four observed button releases")


def scenarios(c):
    trace(c)
    c.press(SHUTTER).done("pause").expect(mode="paused").screen("paused")
    c.press(PLAY).done("exit").expect(mode="playback")
    c.press(PLAY, 2024).expect(mode="delete").screen("delete")
    c.press(SHUTTER).expect(mode="confirm", choice=0).screen("confirm")
    c.sample(0, DOWN | SHUTTER).wait(32).expect(suppressed=1)
    c.sample(0, 0).wait(32).expect(mode="confirm", choice=0, job="none", count=2)
    c.press(DOWN).press(SHUTTER).done("delete").done("load").expect(count=1, current=0)
    c.press(PLAY, 2024).press(DOWN).press(PLAY).press(DOWN).press(SHUTTER)
    c.done("all").expect(mode="playback", count=0)

    c.reset(FILM).expect(mode="splash").screen("logo")
    c.wait(619).expect(mode="splash").wait(1).expect(mode="menu").screen("menu")
    c.sample(0, SHUTTER).wait(23).sample(0, 0).wait(24).expect(mode="menu")
    c.press(PLAY).expect(mode="photo").press(UP).expect(film=12).screen("simulation")
    c.press(PLAY, 724).expect(flash=1, mode="photo").screen("flash")
    c.press(UP, 724).expect(mode="shortcut", row=4)
    c.press(PLAY).press(DOWN).expect(raw=1).screen("raw")
    c.press(SHUTTER).press(SHUTTER).expect(mode="saving")
    c.press(SHUTTER).done("photo", error=4).expect(mode="photo", notice=4, count=0)
    c.press(SHUTTER).done("photo").expect(count=1)
    c.press(POWER).press(DOWN).press(SHUTTER).expect(mode="video")
    c.press(SHUTTER).done("record").wait(3095).expect(mode="recording", seconds=3)
    c.press(POWER, 2024).expect(mode="finishing", pending=1)
    c.done("stop").expect(mode="shutdown", count=2).wait(450).done("shutdown").expect(mode="off")

    c.reset(OFF | WRAP).sample(0, POWER).wait(24).wait(2999).expect(mode="off")
    c.wait(1).expect(mode="splash").sample(0, 0).wait(24).wait(596).expect(mode="menu")
    c.press(UP).press(PLAY).expect(mode="options", row=0).screen("settings")
    c.press(PLAY).press(PLAY).expect(stamp=2)
    for row in range(1, 15):
        c.press(DOWN).expect(row=row)
        if row == 3:
            c.press(SHUTTER).expect(mode="clock").screen("clock")
            for field in range(5):
                c.expect(field=field).press(UP).press(SHUTTER)
            c.done("clock").expect(mode="options")
        elif row == 14:
            c.press(PLAY).expect(mode="confirm").press(PLAY).expect(job="none", mode="options")
        else:
            c.press(SHUTTER)
    c.expect(start=1, raw=1, detail=0, flash=1, dirty=1)
    c.press(DOWN).expect(row=0).press(POWER).expect(mode="menu")
    c.wait(180000).expect(mode="shutdown")

    c.reset(NO_SENSOR).wait(620).press(SHUTTER).expect(mode="menu", notice=1).screen("sensor")
    c.reset(NO_CARD).wait(620).press(DOWN).press(SHUTTER).press(SHUTTER)
    c.expect(mode="video", notice=2, job="none")
    c.reset(NO_CARD | FILES).wait(620).press(PLAY).press(SHUTTER)
    c.expect(mode="photo", notice=4, count=2, job="none")
    c.reset(EMPTY).wait(1999).expect(mode="splash").wait(1).expect(mode="shutdown")
    return c.steps, c.checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=Path)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--frames", type=Path)
    args = parser.parse_args()
    if bool(args.device) != bool(args.request):
        parser.error("--device and --request must be used together")
    if args.device:
        request = args.request.read_bytes()
        checked(request, b"HMUQ", 64)
        with Lab(args.device, request[24:32]) as link:
            controls = Controls(link, args.frames)
            result = scenarios(controls)
            if controls.preview:
                print(f"PASS  All pixels matched across {controls.compared} USB screens")
    else:
        result = scenarios(Controls(frames=args.frames))
    print("PASS  %d isolated steps and %d control checks" % result)
