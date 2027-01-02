#!/usr/bin/env python3
"""The step counter's code as the player runs it, in an emulator with a model of the motion sensor that listens to its two wires: how it
wakes the sensor, what looking and counting cost, and how much stack they take; the two minutes of raw motion that tools/player.py
fetches; and how long its pages take to draw. Needs the unicorn package and arm-none-eabi-nm."""
import math
import random
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from emulator import system, watch
import player

SYMBOLS = {n: int(a, 16) & (~1 if t in "tT" else ~0) for a, t, n in (line.split() for line in subprocess.check_output(
    ["arm-none-eabi-nm", str(ROOT / "os/a02os.elf")], text=True).splitlines() if len(line.split()) == 3)}
OUT, IN, SCL, SDA = 0xC01C0200, 0xC01C0230, 24, 25
PADS = {0xC01C0004 + 4 * SCL: SCL, 0xC01C0004 + 4 * SDA: SDA}
TIMER, DATE = 0xC0030168, 0xC0030010
STACK, LOW, END = 0x117FF0, 0x116000, 0x13F000
AWAKE, KEY_NEXT, KEY_BACK, KEY_PLAY, KEY_FWD = 1, 1, 5, 6, 10
THERE, TURN, DUE = 8, 10, 12  # where these are in struct pace (steps.h)


class Sensor:
    """A DA213 on its wires: up unless somebody pulls them down."""

    def __init__(self):
        self.reg = bytearray(256)
        self.reg[1], self.reg[0x0F], self.reg[0x10], self.reg[0x11] = 0x13, 0x40, 0x0F, 0x9E
        self.told, self.out, self.pads = [], 0, {SCL: 0, SDA: 0}
        self.clock = self.data = 1
        self.pull, self.phase, self.bits, self.byte, self.at, self.n = 0, "", 0, 0, 0, 0

    def level(self, pin):
        driven = self.out >> pin & 1 if self.pads[pin] & 0x40 else 1
        return driven & ~(self.pull if pin == SDA else 0)

    def look(self):
        clock, data = self.level(SCL), self.level(SDA)
        if clock and self.clock and data != self.data:
            self.phase, self.bits, self.pull = "" if data else "called", 0, 0
        elif clock and not self.clock and self.phase:
            if self.bits < 8:
                self.byte = (self.byte << 1 | data) & 255
            elif self.phase == "gives" and data:
                self.phase = ""
            self.bits += 1
        elif self.clock and not clock and self.phase:
            self.falls()
        self.clock, self.data = clock, self.level(SDA)

    def falls(self):
        if self.bits == 8:
            self.pull = int(self.phase == "takes" or self.phase == "called" and self.byte & 0xFE == 0x4E)
            if self.phase == "takes":
                if self.n:
                    self.told.append((self.at, self.byte))
                    self.reg[self.at] = self.byte
                self.at = self.at + 1 if self.n else self.byte
                self.n += 1
        elif self.bits == 9:
            if self.phase == "called":
                self.phase, self.n = "" if self.byte & 0xFE != 0x4E else "gives" if self.byte & 1 else "takes", 0
            elif self.phase == "gives":
                self.at += 1
            self.bits = self.pull = 0
        if self.phase == "gives" and self.bits < 8:
            self.pull = ~self.reg[self.at] >> 7 - self.bits & 1


class System(player.Memory):
    """The system in memory, with the step counter's program or another one; and what tools/player.py needs of a player: memory, and calls."""

    def __init__(self, counts, part="stepsapp", head="app_steps"):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        for a, n in ((0x100000, 0x40000), (0x158000, 0x8000), (0x200000, 0x8000), (0x300000, 0x8000), (0xC0000000, 0x200000), (0xE0000000, 0x100000)):
            u.mem_map(a, n)
        system(u, ROOT / "os", SYMBOLS["__codec_start"])
        u.mem_write(SYMBOLS["art_wall"], (ROOT / f"os/parts/{part}.bin").read_bytes())
        u.mem_write(0xE000ED88, struct.pack("<I", 0xF << 20))  # its unit for numbers with a point
        u.mem_write(DATE, struct.pack("<I", 26 << 16 | 12 << 8 | 30))
        self.sensor, self.cycles, self.weight, self.instead = Sensor(), 96000000, {}, {}
        watch(u, UC_HOOK_MEM_READ, self.reads, 0xC0000000, 0xC01FFFFF)
        watch(u, UC_HOOK_MEM_WRITE, self.wrote, 0xC0000000, 0xC01FFFFF)
        if counts:
            u.hook_add(UC_HOOK_CODE, self.step)
        self.app = dict(zip(("open", "scene", "key", "tick", "close"), struct.unpack("<5I", u.mem_read(SYMBOLS[head] + 4, 20))))
        for name in ("own_file", "player_fill", "app_draw", "app_awake"):
            self.put_instead(name, lambda: 0)
        self.put_instead("load", self.load)

    def put_instead(self, name, does):
        """so that a part that is not of interest does this. Before anything runs: the emulator remembers what it has seen"""
        def hook(u, *_):
            u.reg_write(UC_ARM_REG_R0, does() & 0xFFFFFFFF)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        self.u.hook_add(UC_HOOK_CODE, hook, begin=SYMBOLS[name], end=SYMBOLS[name])

    def load(self):
        """a part of the program comes into its place, where another one was"""
        name, to = bytes(self.u.mem_read(self.u.reg_read(UC_ARM_REG_R0), 11)).decode(), self.u.reg_read(UC_ARM_REG_R1)
        assert name[:7] == "NOCSTEP", name
        b = (ROOT / f"os/parts/stepsapp{name[7]}.bin").read_bytes()
        self.u.mem_write(to, b)
        self.u.ctl_remove_cache(to, to + len(b))
        self.weight = {}
        return len(b)

    def reads(self, u, _kind, a, *_):
        if a == TIMER:
            self.cycles += 12
            u.mem_write(a, struct.pack("<I", -(self.cycles // 4) & 0xFFFFFFFF))
        elif a == IN:
            u.mem_write(a, struct.pack("<I", self.sensor.level(SDA) << SDA | self.sensor.level(SCL) << SCL))

    def wrote(self, _u, _kind, a, _n, v, _data):
        if a == OUT:
            self.sensor.out = v
        elif a in PADS:
            self.sensor.pads[PADS[a]] = v
        else:
            return
        self.sensor.look()

    def step(self, u, at, size, _data):
        """about what a Cortex-M4 takes for it, from memory that keeps up with it"""
        w = self.weight.get(at)
        if w is None:
            h, low = struct.unpack("<2H", u.mem_read(at, 4))
            if size == 4:
                w = 14 if h & 0xFFBF == 0xEEB1 and low & 0xFD0 == 0xAC0 else 7 if h & 0xFFD0 == 0xFB90 and low & 0xF0 == 0xF0 else 3 if h & 0xF800 == 0xF000 and low & 0x8000 \
                    else 2 if h >> 9 == 0x7C or h & 0xFE00 == 0xEC00 or h & 0xFE40 == 0xE840 else 1 + low.bit_count() if h & 0xFE40 == 0xE800 else 1
            else:
                w = 1 + (h & 0x1FF).bit_count() if h & 0xF600 == 0xB400 else 2 if h >> 12 in (5, 6, 7, 8, 9, 13) or h >> 11 in (9, 28) or h >> 8 == 0x47 or h & 0xF500 == 0xB100 else 1
            self.weight[at] = w
        self.cycles += w

    def run(self, at, *values):
        """returns what it returns, how long it took, and the stack that it needed"""
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), values):
            self.u.reg_write(r, v)
        self.u.mem_write(LOW, b"\xa5" * (STACK - LOW))
        self.u.reg_write(UC_ARM_REG_SP, STACK)
        self.u.reg_write(UC_ARM_REG_LR, END | 1)
        before = self.cycles
        self.u.emu_start((SYMBOLS[at] if isinstance(at, str) else at) | 1, END)
        rest = bytes(self.u.mem_read(LOW, STACK - LOW))
        return self.u.reg_read(UC_ARM_REG_R0), self.cycles - before, len(rest) - (len(rest) - len(rest.lstrip(b"\xa5")))

    def get(self, name, kind="I", off=0):
        return struct.unpack("<" + kind, self.u.mem_read(SYMBOLS[name] + off, struct.calcsize("<" + kind)))[0]

    def write(self, a, data):
        self.u.mem_write(a, bytes(data))

    def call(self, a):
        at, size = struct.unpack("<II", self.u.mem_read(self.run(a)[0], 8))
        return bytes(self.u.mem_read(at, size))


def own_names(part):
    """where this program has its variables: others have some of the same names"""
    return {n: SYMBOLS["__lists_start"] + int(a, 16) for a, t, n in (line.split() for line in subprocess.check_output(
        ["arm-none-eabi-nm", str(next((ROOT / "os/build").rglob(f"{part}.o")))], text=True).splitlines() if len(line.split()) == 3) if t in "bB"}


def pages():
    """How long the pages take: the ring is drawn 25 times a second beside the music, the rest when something changes"""
    bad, s, rnd = 0, System(True), random.Random(4)
    own = own_names("stepsapp")

    def wires():
        n = struct.unpack("<I", s.u.mem_read(s.u.reg_read(UC_ARM_REG_SP), 4))[0]
        s.write(s.u.reg_read(UC_ARM_REG_R3), struct.pack("<3h", 300, 4000, 900) if n == 6 else b"\x13" * n)
        return 1
    s.put_instead("wires", wires)
    for name in ("steps_late", "app_say", "wdt_feed", "lcd_blit"):
        s.put_instead(name, lambda: 0)
    s.write(SYMBOLS["T"], struct.pack("<I", SYMBOLS["themes"]))
    s.write(SYMBOLS["steps"], bytes(64))
    s.run(s.app["close"])
    s.run(s.app["open"])
    for i in range(32, 32 * 13):  # a year of days
        s.write(own["year"] + i * 8, struct.pack("<II", rnd.randrange(2000, 12000) | 16 << 18 | 26 << 25, 5000))
    today, goal = 26 << 16 | 12 << 8 | 30, 8000
    moment = struct.unpack("<I", s.u.mem_read(own["moment"], 4))[0] + 5000
    s.write(own["moment"], struct.pack("<I", moment))

    def show(what, most, whole, y, h, steps=None):
        nonlocal bad
        if steps:
            s.write(SYMBOLS["steps"], struct.pack("<5I", today, steps << 8, steps, 0, 0))
            s.write(own["now"], struct.pack("<4I", today, steps << 8, steps, goal << 8))
            s.write(own["shown"], struct.pack("<I", steps))
            s.write(own["full"], struct.pack("<I", min(1024, steps * 1024 // goal)))
        s.run("gfx_paint", s.app["scene"], y, h)  # the figures are made once
        (_, part, a), (_, all_, b) = (s.run("gfx_paint", s.app["scene"], *box) for box in ((y, h), (0, 160)))
        good = part < most * 96000 and all_ < whole * 96000 and max(a, b) < 1300
        bad += not good
        print("PASS" if good else "FAIL", f"{what}: {part / 96000:.1f} ms for what moves, {all_ / 96000:.1f} for all of it; stack: {max(a, b)} bytes")
    show("today", 13, 25, 14, 100, 6845)
    s.write(own["waves"], struct.pack("<4I", moment - 100, moment - 500, 0, 0))
    show("today, and somebody walks", 13, 25, 14, 100)
    show("today, and the goal is reached", 13, 25, 14, 100, 8845)
    s.run(s.app["key"], KEY_PLAY)
    show("the month", 22, 36, 60, 80)
    s.run(s.app["key"], KEY_BACK)
    s.run(s.app["key"], KEY_NEXT)
    show("a walk", 15, 26, 19, 86)
    s.run(s.app["key"], KEY_NEXT)
    show("the goal", 9, 12, 15, 50)
    s.write(own["edit"], b"\2")  # ASKED in stepsapp.c
    show("the height, after the very first walk", 12, 20, 29, 46)
    return bad


def main():
    bad, rnd = 0, random.Random(5)

    def check(what, ok):
        nonlocal bad
        bad += not ok
        print("PASS" if ok else "FAIL", what)

    # ---------- counting, as in a pocket, for some seconds
    s = System(True)
    s.write(SYMBOLS["steps"], rnd.randbytes(64))  # as after switching on
    s.run(s.app["close"])  # every start does this
    check(f"the sensor is woken, by its data sheet: {[tuple(map(hex, t)) for t in s.sensor.told]}", s.sensor.told == [(0x0F, 0x42), (0x10, 0x06), (0x11, 0x1C)] and s.get("pace", "B", THERE) == AWAKE)
    secs, looks, judged, idle, stack, from_ = 5, [], [], [], 0, s.cycles
    while s.cycles - from_ < secs * 96000000:
        t = (s.cycles - from_) / 96e6
        up = 1 + .27 * (math.cos(t * 11.5) + .35 * math.cos(t * 23 + 1))
        s.sensor.reg[2:8] = struct.pack("<3h", *(int(x * up * 4096) & ~3 for x in (.12, -.35, .93)))
        turn, due = s.get("pace", "B", TURN), s.get("pace", "I", DUE)
        _, took, used = s.run("steps_poll")
        (idle if s.get("pace", "I", DUE) == due else judged if turn % 16 == 15 else looks).append(took)
        stack = max(stack, used)
        s.cycles += 96000 - s.cycles % 96000  # once in a millisecond
    check(f"{len(looks) + len(judged)} looks in {secs} s, {s.get('steps', 'I', 4) >> 8} steps", abs(len(looks) + len(judged) - secs * 25) <= 1 and 4 <= s.get("steps", "I", 4) >> 8 <= 10)
    us = lambda v: sum(v) / len(v) / 96
    check(f"a look takes {us(looks):.0f} us, {max(looks) / 96:.0f} at most, and one with a comparison {us(judged):.0f}, {max(judged) / 96:.0f} at most", max(looks + judged) < 2 * 96000)
    part = (sum(looks) + sum(judged)) / secs / 960000
    check(f"that is {part:.1f} % of the time at 96 MHz; when there is nothing to do it takes {us(idle):.1f} us", part < 2)
    check(f"stack: {stack} bytes", stack < 400)
    s.sensor.reg[1] = 0
    s.run(s.app["close"])
    told, before = len(s.sensor.told), s.cycles
    s.run("steps_poll")
    check("another chip at its place: nothing is written to it, and it is not asked again", len(s.sensor.told) == told and not s.get("pace", "B", THERE) and s.cycles - before < 200)

    # ---------- two minutes of raw motion
    s, felt, left = System(False), [], []

    def wires():
        r = [s.u.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        n = struct.unpack("<I", s.u.mem_read(s.u.reg_read(UC_ARM_REG_SP), 4))[0]
        data = struct.pack("<3h", *(rnd.randrange(-32768, 32768) & ~3 for _ in range(3))) if n == 6 else b"\x13" * n
        s.write(r[3], data)
        if n == 6:
            felt.append(struct.unpack("<3h", data))
        return 1
    s.put_instead("wires", wires)
    s.put_instead("audio_pump", lambda: 0)
    s.put_instead("guard_look", lambda: 0)
    s.put_instead("wdt_poll", lambda: 0)
    s.put_instead("usb_powered", lambda: len(left) == 0)
    s.put_instead("power_leave", lambda: left.append(s.u.reg_read(UC_ARM_REG_R0)) or 0)
    s.write(SYMBOLS["steps"], bytes(64))
    s.write(SYMBOLS["T"], struct.pack("<I", SYMBOLS["themes"]))
    s.run(s.app["close"])
    s.run(s.app["open"])
    try:
        player.tape(s)
        check("before anything was recorded the tool says so", False)
    except player.Problem as e:
        check(f"before anything was recorded the tool says so: {e}", True)
    s.run(s.app["key"], KEY_FWD)
    felt.clear()
    times = []
    while len(felt) < 3300 and not left:
        n = len(felt)
        s.run("wdt_feed")
        if len(felt) > n:
            times.append(s.cycles / 96000)
            if n == 100:
                s.write(SYMBOLS["steps"] + 4, struct.pack("<I", 37 << 8))
            if n % 25 == 0:
                s.run(s.app["tick"])
        s.cycles += rnd.randrange(96000)
    got, steps = player.tape(s)
    check(f"{len(got)} looks in {got[-1][0] / 1000:.0f} s, just as the sensor gave them", len(got) == 3200 and [tuple(int(x * 4096) for x in v[1:]) for v in got] == felt[:3200])
    check("  and when", all(abs((t - times[0]) - v[0]) < 2 for t, v in zip(times, got)))
    check(f"  {steps} steps were counted in them", steps == 37)
    check("then it goes to USB recovery by itself", left == [1])
    bad += pages()
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
