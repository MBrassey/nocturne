#!/usr/bin/env python3
"""Switching off (power_off() in os/src/power.c) in an emulator with a model of the power unit: at the moment the power goes,
nothing may be left that wakes the player again or leaves it half on, but for an alarm that was set, which must. The first
look at the clock after switching on (alarm_start() in alarm.c), which may lead there. And which ends of a start count as a failure.
Needs the unicorn package and arm-none-eabi-nm."""
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

from emulator import watch

ROOT = Path(__file__).resolve().parent.parent
SYSTEM, MORE, SIDE = ((ROOT / "os" / name).read_bytes() for name in ("a02os.bin", "more.bin", "side.bin"))
SYMBOLS = {n: int(a, 16) for a, _, n in (l.split() for l in subprocess.check_output(
    ["arm-none-eabi-nm", str(ROOT / "os/a02os.elf")], text=True).splitlines() if len(l.split()) == 3)}
PMU, RTC, WIO1, COUNT = 0xC0010000, 0xC0030000, 0xC01C0304, 0xC0030168
POWER, WAKE_ON, WOKEN, BUTTON, CABLE = PMU + 0x20, PMU + 0x24, PMU + 0x28, PMU + 0x2C, PMU + 0x40
ALARM, UPDATE, RINGS_AT, TIME, DATE, BITS, WATCHDOG = RTC, RTC + 4, RTC + 8, RTC + 0xC, RTC + 0x10, RTC + 0x14, RTC + 0x1C
LIGHT = 0xC0190418
PLL, STORAGE = 0xC0000110, 0xC0001010  # the processor's clock; the storage's, which comes from there while a page is read
KNOWN, WEEKDAYS = 2, 8 + 2  # BITS, as in os/src/alarm.h
RECORD, RUNG = 0x137E00, 10  # os/src/crash.h
BY = RECORD + 30 * 4  # what has switched the player on, as WOKEN: record.woken
STEPS = [BUTTON, WIO1, WAKE_ON, WOKEN, POWER, POWER]
CLOCK = [ALARM, UPDATE]  # an alarm that has come is cleared before WOKEN is, or it stays there..
CLEARED = WOKEN, 0x10  # ..and this goes with it
failed = False


class Player:
    """play, cable: from when to when, in ms. slide: the level of the slide switch's pin. goes: does the board go off? With the
    cable in it never does. deaf: until then the power unit does not accept what may wake the player. rings: an alarm is on and
    comes after so many seconds, bits: of which kind. It is Tuesday, a second after 7; or the clock was never set and stands still"""

    def __init__(self, play=(0, 0), cable=(), alarm=False, slide=1, goes=True, deaf=0, rings=None, bits=KNOWN, never_set=False):
        self.play, self.cable, self.goes, self.deaf, self.rings = play, cable, goes, deaf, rings
        self.lasting = -1.0  # when something that stays powered was written last
        self.ms, self.end, self.wrong, self.steps = 0.0, None, [], []
        self.fed = self.let_go = 0.0
        self.unplugged = -1e9
        self.ringing, self.quiet = alarm, 1e9  # quiet: from when on, as the clock takes a moment to accept anything
        self.taken = 0.0
        self.reg = {POWER: 0x1F7, WAKE_ON: 0, WOKEN: 0x01F00E1F, BUTTON: 0x34C, ALARM: 0x20014 | alarm, WATCHDOG: 0x5B, WIO1: 0x80 | slide << 16 | 0x200000,
                    DATE: 26 << 16 | 12 << 8 | 29, BITS: 0, RINGS_AT: 0, LIGHT: 0x10007, PLL: 0x98, STORAGE: 0x211}
        if rings is not None:
            at = 7 * 3600 + 1 + rings
            self.reg.update({ALARM: 0x20016, BITS: bits, RINGS_AT: at // 3600 << 16 | at // 60 % 60 << 8 | at % 60})
        if never_set:
            self.reg.update({ALARM: 0, DATE: 0})
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        for a, n in ((0x100000, 0x40000), (0x158000, 0x8000), (0x200000, 0x10000), (0x300000, 0x10000), (0xC0000000, 0x1D0000), (0xE0000000, 0x100000)):
            u.mem_map(a, n)
        u.mem_write(0x120000, SYSTEM)
        u.mem_write(0x300000, MORE)
        u.mem_write(0x200000, SIDE)
        u.mem_write(SYMBOLS["alarm_seen"], (7 * 60).to_bytes(4, "little"))
        watch(u, UC_HOOK_MEM_READ, self.read, 0xC0000000, 0xE00FFFFF)
        watch(u, UC_HOOK_MEM_WRITE, self.write, 0xC0000000, 0xE00FFFFF)
        u.hook_add(UC_HOOK_CODE, self.restart, begin=SYMBOLS["power_restart"], end=SYMBOLS["power_restart"])
        u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"] - 256)
        u.reg_write(UC_ARM_REG_LR, 0x137001)

    def during(self, times):
        return any(a <= self.ms < b for a, b in zip(times[::2], times[1::2]))

    def read(self, u, _k, a, _n, _v, _d):
        if a == COUNT:  # a quarter of a millisecond has passed at each look
            self.ms += 0.25
            if self.during(self.cable):
                self.unplugged = self.ms
            if self.during(self.play):
                self.let_go = self.ms
            if self.reg[WATCHDOG] & 0x10 and self.ms - self.fed > 200:
                self.stop("the watchdog bites")
            value = -int(self.ms * 24000) & 0xFFFFFFFF
        elif a == BUTTON:
            value = self.reg[a] & ~2 | 2 * self.during(self.play)
        elif a == WOKEN:
            value = self.reg[a] | self.during(self.cable) << 30
        elif a == CABLE:
            value = 0x347 if self.during(self.cable) else 0x60
        elif a == UPDATE:
            value = 0x5A69 if self.ms >= self.taken else 0xA596
        elif a == TIME:
            value = 7 << 16 | 1 + int(self.ms / 1000) if self.reg[DATE] else 0
        elif a == ALARM:
            if self.rings is not None and self.reg[a] & 2 and self.ms // 1000 >= self.rings:
                self.reg[a] |= 1
                self.rings = None  # once
            value = self.reg[a]
        elif a in self.reg:
            value = self.reg[a]
        else:
            return
        u.mem_write(a, value.to_bytes(4, "little"))

    def write(self, _u, _k, a, _n, v, _d):
        v &= 0xFFFFFFFF
        if 0xC0020000 <= a < 0xC0020040:
            self.wrong.append("writes to the fuses")
        if a == PLL and self.reg[STORAGE] & 0x300:
            self.wrong.append("another speed for the storage, in the middle of a page")
        if a == BUTTON:
            self.steps = []  # it begins, or begins anew
        if a in STEPS + CLOCK:
            self.steps.append((self.ms, a, v))
            if self.ms == self.lasting:  # no look at the time in between: the chip loses this one
                self.wrong.append(f"a write to {a:#x} right after another one")
                return
            self.lasting = self.ms
        if a == WOKEN:  # writing a bit clears it, unless its reason is still there
            self.reg[a] = self.reg[a] & ~v | (self.ringing and self.ms < self.quiet) << 4
        elif a == ALARM:
            self.reg[a] = v & ~1 | self.reg[a] & ~v & 1
        elif a == UPDATE and v == 0xA596:
            self.taken = self.ms + 1.5
            if not self.reg[ALARM] & 1:
                self.quiet = self.taken
        elif a == WAKE_ON and self.ms < self.deaf:
            pass
        elif a in self.reg:
            self.reg[a] = v & ~1 if a == WATCHDOG else v
            if a == WATCHDOG and v & 1:
                self.fed = self.ms
        if a == POWER and not v & 1 and self.goes and not self.during(self.cable):
            self.stop("off")

    def restart(self, *_):
        self.stop("restart")

    def stop(self, why):
        self.end = self.end or why
        self.u.emu_stop()

    def off(self):
        """what the board is like at the moment it goes off"""
        steps = [(a, v) for _, a, v in self.steps if a in STEPS and (a, v) != CLEARED]
        yield "the steps in the order of the boot program", [a for a, _ in steps] == STEPS
        value = dict(steps[:4])
        yield "their values", value.get(BUTTON) == 0x34C & ~0x1C0 | 0x82 and value.get(WAKE_ON) == 0x817 and value.get(WOKEN) == 0x01F00E1F
        yield "Play wakes it", self.reg[WAKE_ON] & 3 == 3
        yield "one supply after the other", [v for _, a, v in self.steps if a == POWER] == [0x1F5, 0x1F4]
        yield "the slide switch wakes it only if it is off", (self.reg[WIO1] >> 21 & 7) == (0 if self.reg[WIO1] >> 16 & 1 else 3)
        t = [ms for ms, _, _ in self.steps]
        yield "a millisecond for each step", all(b - a >= 1 for a, b in zip(t, t[1:]))
        yield "no reason left to wake up", not self.reg[WOKEN]
        yield "an alarm only if one was set here", self.reg[ALARM] & 3 == (2 if self.reg[BITS] & KNOWN else 0)
        yield "the clock goes on", self.reg[ALARM] & 0x20014 == 0x20014
        yield "the clock has taken that over", self.ms >= self.taken
        yield "the watchdog, in case it hangs", self.reg[WATCHDOG] & 0x10
        yield "the button let go", self.ms - self.let_go >= 100 or self.ms > 5000
        yield "the cable out", self.ms - self.unplugged >= 400


def check(name, player, end="off", after=0, before=1000, rung=False, start=None):
    """end: what it comes to, between `after` and `before` ms. rung: by an alarm. start: not switching off, but on, by this"""
    global failed
    player.u.mem_write(BY, (start or 0).to_bytes(4, "little"))
    player.u.emu_start(SYMBOLS["power_off" if start is None else "alarm_start"] | 1, 0x137000, count=20_000_000)
    if player.u.reg_read(UC_ARM_REG_PC) == 0x137000:
        player.end = "on"
    wrong = player.wrong + ([what for what, ok in player.off() if not ok] if end == "off" else [])
    if player.end != end:
        wrong = [f"it comes to: {player.end}"] + wrong
    if not after <= player.ms <= before:
        wrong.append(f"after {player.ms:.0f} ms")
    if rung != (int.from_bytes(player.u.mem_read(RECORD + 4, 4), "little") == RUNG):
        wrong.append("the next start will not know whether it was the alarm")
    if end != "on" and player.reg[LIGHT] & 0xFFFF:
        wrong.append("the screen is still lit")
    if end != "on" and player.reg[STORAGE] != 0x10:
        wrong.append("the storage does not have the crystal's clock, as the boot programs leave it")
    print(("FAIL  " if wrong else "ok    ") + name + "".join(f"\n        {w}" for w in wrong))
    failed |= bool(wrong)


plain = Player()
check("on the battery", plain)
check("the button is still down", Player(play=(0, 1500)), after=1600, before=2500)
check("it bounces when let go", Player(play=(0, 300, 330, 360, 420, 430)), after=530)
check("something lies on the button", Player(play=(0, 1e9)), before=6000)
check("started by an alarm of the original system", Player(alarm=True))
check("started by one that is not for today", Player(alarm=True, rings=-1, bits=KNOWN | 12))
check("the slide switch is off", Player(slide=0))
check("with the cable in, and later out", Player(cable=(0, 3000)), after=3650, before=4500)
check("a loose cable", Player(cable=(0, 2000, 2200, 3000)), after=3650, before=4500)
check("the cable in, and Play", Player(cable=(0, 1e9), play=(0, 300, 5000, 5200)), "restart", 5030, 5200)
check("the cable in, and Play never let go", Player(cable=(0, 20000), play=(0, 1e9)), before=26000, after=20400)
check("it goes in while the button is still down", Player(play=(0, 1500), cable=(1000, 4000)), after=4650, before=5500)
check("..and Play", Player(play=(0, 1500, 5000, 5200), cable=(1000, 1e9)), "restart", 5030, 5200)
for ms in range(1, 22, 3):
    check(f"it goes in {ms} ms before the end", Player(cable=(plain.ms - ms, 4000)), after=4650, before=5500)
check("..and out again at once", Player(cable=(plain.ms - 1, 900)), after=1000, before=13000)
stays = Player(goes=False, play=(4000, 4200))
check("the board does not go off, and Play", stays, "restart", 4030, 4200)
if stays.reg[POWER] != 0x1F7:
    failed = True
    print("FAIL  the board does not go off: its supplies are not back on")
check("an alarm is on", Player(rings=3600))
check("the alarm comes while the button is still down", Player(play=(0, 1500), rings=1), "restart", 1000, 2500, rung=True)
check("it comes on the very way out", Player(rings=0), "restart", 0, 1000, rung=True)
check("with the cable in it is waited for", Player(cable=(0, 1e9), rings=4), "restart", 4000, 4100, rung=True)
check("but not on a Tuesday if it is for the weekend", Player(cable=(0, 6000), rings=4, bits=KNOWN | 12), after=6400, before=7500)
check("and on a Tuesday from Monday to Friday", Player(cable=(0, 1e9), rings=4, bits=WEEKDAYS), "restart", 4000, 4100, rung=True)
check("the board does not go off, and the alarm", Player(goes=False, rings=4), "restart", 4000, 4100, rung=True)
check("nothing would wake it: it stays on, and Play", Player(deaf=1e9, play=(4000, 4200)), "restart", 4030, 4200)
check("..and goes off once that is accepted", Player(deaf=1000), after=1000, before=13000)
OTHER_DAY = dict(alarm=True, rings=-1, bits=KNOWN | 12)
check("switched on by an alarm that is not for today", Player(**OTHER_DAY), start=0x10)
check("..with the cable in", Player(**OTHER_DAY, cable=(0, 3000)), after=3650, before=4500, start=0x10)
check("..and by Play at the same moment", Player(**OTHER_DAY), "on", before=100, start=0x12)
check("the clock was never set, and stands still", Player(never_set=True), "on", before=100, start=2)


def counted(how, starts=2):
    """the boot loader's count of starts that failed (os/boot/stub.c), after what each way out begins with, how long that took, and is the storage's clock right?
    Its chip may be at work for 7 ms more, but where USB recovery ends another system may lie by now"""
    p = Player()
    p.u.mem_write(TRIES, (TAG | starts).to_bytes(4, "little") + (~(TAG | starts) & 0xFFFFFFFF).to_bytes(4, "little"))
    p.u.reg_write(UC_ARM_REG_R0, how)
    p.u.emu_start(SYMBOLS["quiesce"] | 1, 0x137000, count=20_000_000)
    return bytes(p.u.mem_read(TRIES, 8)) != bytes(8), p.ms, not p.wrong and p.reg[STORAGE] == 0x10 and p.reg[PLL] == 0x90


def last(starts, spoilt=0):
    p = Player()
    p.u.mem_write(TRIES, (TAG | starts).to_bytes(4, "little") + ((~(TAG | starts) ^ spoilt) & 0xFFFFFFFF).to_bytes(4, "little"))
    p.u.emu_start(SYMBOLS["last_start"] | 1, 0x137000, count=1000)
    return p.u.reg_read(UC_ARM_REG_R0)


TRIES, TAG = 0x137FF0, 0x57C07100
RAN, OFF, ORIGINAL, RECOVERY, HELD_BACK, FAULT, UPDATED, CABLE_OUT, NO_COMPUTER, REPAIRED = range(10)  # os/src/crash.h
ways = {how: counted(how) for how in range(11)}
for name, right in (("a start that ends by hand, or for the sake of the storage, was a good one", [h for h, (still, *_) in ways.items() if not still] == [OFF, ORIGINAL, RECOVERY, UPDATED, REPAIRED]),
                    ("the chip of the storage has 10 ms to come to rest", all((ms >= 10) == (h not in (CABLE_OUT, NO_COMPUTER)) for h, (_, ms, _) in ways.items())),
                    ("in the middle of a page the storage gets the crystal's clock back, and only then the processor its speed", all(right for *_, right in ways.values())),
                    ("the third start in a row knows that it is the last one", [last(1), last(2), last(3), last(3, 1)] == [0, 0, 1, 0])):
    print(("ok    " if right else "FAIL  ") + name + ("" if right else f"\n        {ways}"))
    failed |= not right
sys.exit(failed)
