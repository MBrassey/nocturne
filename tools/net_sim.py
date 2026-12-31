"""The player from the moment it is switched on, as a model, for the tests of the safety net (tools/test_net.py): its second boot record runs
in an emulator, on the storage of tools/storage_sim.py, with a timer that interrupts it, a watchdog, a display, the Play button, a cable and
a battery. A restart leaves the memory alone, as on a real player.

Time is counted: the processor's steps at the speed it is set to, and for the storage what was measured on a player.
Needs the unicorn module."""
import random
import struct

from unicorn import UC_ERR_READ_UNMAPPED, UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UcError
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import storage_sim
from emulator import CONDITION, watch

NOTES, MARK = 0x137DA0, 0x57C0DE00  # os/boot/net.h
RECORD, STACK, LOADER, SYSTEM = 0x10E900, 0x101800, 0x108000, 0x120000
ENTRY = RECORD + 0x201
RECOVERY, WISH = 0x114C, 0xADF0ADF0
BACK, NOWHERE = 0xFFFFFFF8, 0x7FF0000  # where an interrupt returns to, and what lies behind the end of the boot program
CYCLES = 1.5  # an instruction takes about so many
PIXELS = 128 * 160
CHIP = 0x3C648489, 0xA5  # what the storage says of itself
BYTES = 2.6  # of an instruction, on average
WATCHDOG = 11000  # milliseconds, as the boot ROM sets it
BEFORE = 100  # and what comes before the second boot record: estimated
# What the registers hold when the second boot record begins: seen with the boot ROM and the first record of a player in this model.
REGISTERS = {
    0xC0000000: 3, 0xC0000100: 1, 0xC0001000: 0x3000001, 0xC0001008: 3, 0xC0001010: 0x10, 0xC00010B0: 0xFFFFFFFF, 0xC00010B8: 0,
    0xC0010000: 0x32E75114, 0xC0010018: 0xD, 0xC003001C: 0x1D, 0xC0150000: 0x101, 0xC0150008: 0x122, 0xC015000C: 0x400, 0xC0150014: 0x22061C00,
    0xC0150018: 0x609, 0xC0150020: 0xE005E005, 0xC0150024: 0x71746164, 0xC0150038: 0x19D, 0xC015005C: 0,
    **{0xC01C0004 + 4 * i: 0x2001 for i in range(8)}, 0xC01C0024: 0x1001, 0xC01C0028: 0x1001, 0xC01C002C: 0x3001, 0xC01C0030: 0x3001,
    0xC01C0034: 0x1001, 0xC01C0044: 0x1101, 0xC01C0048: 0x3001}


def u32(v):
    return struct.pack("<I", v & 0xFFFFFFFF)


def right(record):
    """The first boot record takes only a second one whose sum fits."""
    return record[4:6] == b"\x5c\0" and sum(struct.unpack_from("<23551H", record, 2)) + 0x1234 & 0xFFFF == struct.unpack_from("<H", record)[0]


def pair(v):
    """a note as the net leaves it (os/boot/net.c)"""
    v = MARK + v if v else 0
    return u32(v) + u32(~v)


class Start(storage_sim.Board):
    """One start, from the first instruction of the second boot record. Without a record: of whatever program is in memory at `entry`"""
    yes = None  # see fuses()

    def __init__(self, player, record, exact=False, entry=ENTRY, registers=REGISTERS):
        super().__init__(player.flash, {}, bytes(16))
        self.entry = entry
        self.player, self.blocks, self.end, self.exact = player, 2048, None, exact
        u, rng = self.u, player.rng
        u.mem_map(0, 0x8000)
        u.mem_map(0xFFFFF000, 0x1000)
        # the boot ROM: its way to USB recovery begins with these two words, which are calls. Then it waits for a computer
        self.w(0x112C, b"\x70\x47")
        self.w(0x4B3C, b"\x70\x47")
        self.w(RECOVERY, u32(0xFFEEF7FF) + u32(0xFCF4F003) + b"\xfe\xe7")
        self.w(0x100000, player.memory)
        if record:
            self.w(RECORD, record[:0xB800])
        self.w(0x200000, rng.randbytes(0x8000))
        self.w(0x300000, rng.randbytes(0x8000))
        for a, v in (*registers.items(), (0xC0150004, self.status),  # whether it is ready is for the storage to say
                     (0xC01C0304, player.switch << 16), *zip(range(0xC0030030, 0xC0030040, 4), player.clock)):
            self.w(a, u32(v))
        # the timer: cycles until it runs out; whether it has; whether its interrupt waits
        self.left, self.flag, self.waits, self.inside, self.ticks = 1 << 24, False, False, False, 0
        self.fed = self.quiet = self.asked = player.ms
        self.page_was, self.longest, self.pages, self.deepest, self.emptied = None, 0, 0, STACK, player.flash.erases
        self.screen, self.at, self.mode, self.changed = [None] * PIXELS, 0, 0, 0
        for do, first, last in ((self.wrote, 0xC0010000, 0xC0010043), (self.wrote, 0xC0030000, 0xC003001F), (self.wrote, 0xC0070404, 0xC0070407),
                                (self.wrote, 0xC0150018, 0xC015001B), (self.wrote, 0xC0150038, 0xC015003B), (self.wrote, 0xC0190418, 0xC019041B),
                                (self.wrote, 0xC01A0000, 0xC01A0017), (self.wrote, 0xC01C0304, 0xC01C0307),
                                (self.wrote_core, 0xE000E010, 0xE000ED0B)):
            watch(u, UC_HOOK_MEM_WRITE, do, first, last)
        for do, first, last in ((self.asks_pmu, 0xC0010028, 0xC0010067), (self.asks_storage, 0xC0070404, 0xC0070407),
                                (self.asks_storage, 0xC0150004, 0xC0150007), (self.asks_storage, 0xC0150010, 0xC0150013),
                                (self.asks_timer, 0xE000E010, 0xE000E01B), (self.fuses, 0xC0020000, 0xC002FFFF)):
            watch(u, UC_HOOK_MEM_READ, do, first, last)
        for at, do in ((LOADER, self.at_loader), (SYSTEM, self.at_system), (RECOVERY, self.at_recovery)):
            u.hook_add(UC_HOOK_CODE, do, begin=at, end=at)
        if Start.yes:
            u.hook_add(UC_HOOK_CODE, self.say_yes, begin=Start.yes, end=Start.yes)
        if exact:
            u.hook_add(UC_HOOK_BLOCK, lambda _, a, n, __: self.advance(n / BYTES * CYCLES / self.mhz() / 1000))
        self.loaders, self.off, self.lost = 0, None, False
        watch(u, UC_HOOK_MEM_WRITE, self.wrote_memory, 0xC0040004, 0xC004030F)
        self.memory(self.r32(0xC004001C))

    def wrote_memory(self, u, _, a, n, v, __):
        """The registers that say where that memory is. A player stood still when they were set while the two parts with it had no clock."""
        if self.r32(0xC0000000) & self.r32(0xC0001008) & 0x600 != 0x600:
            self.player.ms = max(self.player.ms, self.fed + WATCHDOG)
            self.stop("watchdog")
        elif a == 0xC004001C:
            self.memory(v)

    def memory(self, end):
        """The memory at 0x200000 and 0x300000 is there once somebody has said where it ends. Whoever uses it before that crashes."""
        def use(u, *_):
            self.lost = True
            u.emu_stop()
        if self.off is None and end != 0x307FFF:
            self.off = self.u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, use, begin=0x200000, end=0x307FFF)
        elif self.off is not None and end == 0x307FFF:
            self.u.hook_del(self.off)
            self.off = None

    # ---- time ----
    def mhz(self):
        c = self.r32(0xC0001000)
        pll = (self.r32(0xC0000110 if c & 1 else 0xC0000114) & 0x7F) * 6 if c & 2 else 24
        return max(1, pll >> (c >> 4 & 3))

    def advance(self, ms):
        self.player.ms += ms
        csr, period = self.r32(0xE000E010), (self.r32(0xE000E014) & 0xFFFFFF) + 1
        if csr & 1:
            self.left -= ms * self.mhz() * 1000
            while self.left <= 0:
                self.left, self.flag, self.waits = self.left + period, True, self.waits or bool(csr & 2)
        if self.player.ms - self.fed > WATCHDOG and not self.waiting:
            self.stop("watchdog")

    def stop(self, why):
        self.end = self.end or why
        self.u.emu_stop()

    # ---- the core ----
    def asks_timer(self, u, _, a, n, v, __):
        if a & ~3 == 0xE000E010:
            self.advance(.1 if self.inside else 0)
            self.w(0xE000E010, u32(self.r32(0xE000E010) & 7 | self.flag << 16))
            self.flag = False
        elif a & ~3 == 0xE000E018:
            self.advance(.02)
            self.w(0xE000E018, u32(int(max(0, self.left))))

    def wrote_core(self, u, _, a, n, v, __):
        if a == 0xE000E018:
            self.left, self.flag = (self.r32(0xE000E014) & 0xFFFFFF) + 1, False
        if a == 0xE000ED04 and v >> 25 & 1:
            self.waits = False

    def interrupt(self, number, pc):
        """The processor's own way into an interrupt and out of it. Returns where it goes on."""
        u, regs = self.u, [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12, UC_ARM_REG_LR]
        sp, psr = u.reg_read(UC_ARM_REG_SP), u.reg_read(UC_ARM_REG_XPSR)
        frame = (sp - 32) & ~7
        self.w(frame, struct.pack("<8I", *(u.reg_read(r) for r in regs), pc & ~1, psr & 0xF80FFC00 | 1 << 24 | (sp & 4) << 7))
        u.reg_write(UC_ARM_REG_SP, frame)
        u.reg_write(UC_ARM_REG_LR, 0xFFFFFFF9)
        self.inside, self.ticks = True, self.ticks + 1
        pc = self.r32(self.r32(0xE000ED08) + 4 * number)
        for _ in range(100):
            self.deepest = min(self.deepest, u.reg_read(UC_ARM_REG_SP))
            try:
                u.emu_start(pc | 1, BACK, count=100000)
            except UcError as e:  # so the emulator calls the way back, too
                if u.reg_read(UC_ARM_REG_PC) & ~1 != BACK:
                    raise SystemExit(f"FAIL: in an interrupt: {e} at {u.reg_read(UC_ARM_REG_PC):#x}")
            pc = u.reg_read(UC_ARM_REG_PC)
            if self.end or pc & ~1 == BACK:
                break
        else:
            self.stop("an interrupt that does not end")
        self.inside = False
        if self.end:
            return pc
        frame = u.reg_read(UC_ARM_REG_SP)
        *old, pc, psr = struct.unpack("<8I", self.r(frame, 32))
        for r, v in zip(regs, old):
            u.reg_write(r, v)
        u.reg_write(UC_ARM_REG_XPSR, psr)
        u.reg_write(UC_ARM_REG_SP, frame + 32 + (psr >> 7 & 4))
        return pc

    # ---- the player's registers ----
    def repeated(self):
        """Stopped at an instruction that writes, the emulator begins with the same one again, although it is done."""
        return self.done_at is not None and not self.inside and self.done_at == self.u.reg_read(UC_ARM_REG_PC)

    def wr(self, *a):
        if not self.repeated():
            super().wr(*a)

    def wrote(self, u, _, a, n, v, __):
        p, again = self.player, self.repeated()
        if not self.inside:
            self.done_at = None
        if again:
            return
        if a == 0xC003001C:
            if v & 0x5F == 0x5F:
                self.stop("restart")
            if v & 1:
                self.fed = p.ms
            return
        if a == 0xC0190418:
            on, self.lit = self.lit, v & 0xFFFF
            if self.lit and not on:
                self.shows()
            p.light.append((p.ms, v & 0xFFFF))
            return
        self.polls = 0
        if a not in (0xC0070404, 0xC0150018, 0xC0150038):
            self.quiet = p.ms
        if a == 0xC01A0000:
            self.mode = v
        elif a == 0xC01A0014:
            self.pixel(v)
        elif a == 0xC0010020 and not v & 1:
            self.stop("half off: the cable is in" if p.plugged() else "off")
        elif a == 0xC0150018:
            self.pages += 1
            if v != self.page_was:
                self.quiet = p.ms
                self.longest, self.asked, self.page_was = max(self.longest, p.ms - self.asked), p.ms, v
        elif a == 0xC0150038 and self.f.erases > self.emptied:
            self.emptied = self.f.erases
            self.advance(6.5)
        elif a == 0xC0070404 and v & 1:
            how, size = self.r32(0xC0070400), self.r32(0xC0070418)
            self.advance({0x98: .1 + size / 2777, 0x9800: 5.5}.get(how, 0))
        if self.waits and not self.inside and a in (0xC0070404, 0xC0150038) and not u.reg_read(UC_ARM_REG_XPSR) & CONDITION:
            # the timer has run out meanwhile
            self.done_at = u.reg_read(UC_ARM_REG_PC)
            u.emu_stop()

    lit, done_at, waiting, told, polls = 0, None, False, 0, 0

    def asks_pmu(self, u, _, a, n, v, __):
        p, a = self.player, a & ~3
        if a == 0xC001002C:
            self.w(a, u32(self.r32(a) & ~2 | 2 * p.down()))
        elif a == 0xC0010028:
            self.w(a, u32(self.r32(a) & ~(1 << 30) | p.plugged(p.ms if p.live else self.began if p.live is None else 0) << 30))
        elif a in (0xC001003C, 0xC0010040, 0xC0010064):
            battery = p.battery(p.ms) if callable(p.battery) else p.battery
            self.w(a, u32({0xC001003C: battery, 0xC0010040: 700 * p.plugged(), 0xC0010064: 835}[a]))

    def asks_storage(self, u, _, a, n, v, __):
        trouble = self.player.trouble if self.player.early or self.lit else None
        self.polls += 1
        if a & ~3 == 0xC0070404:
            self.w(0xC0070404, u32(trouble == "a transfer without an end"))
        elif a & ~3 == 0xC0150004:
            if trouble == "never ready":
                self.w(0xC0150004, u32(1 << 31))
        elif self.r32(0xC0150020) & 0xFF == 0x90:  # who are you
            self.told += 1
            self.w(0xC0150010, u32(0xFFFFFFFF if trouble == "no answer" else CHIP[~self.told & 1]))
        elif trouble == "no answer":
            self.w(0xC0150010, bytes(4))

    def fuses(self, u, _, a, n, v, __):
        """The boot program compares something inside the chip with the firmware, which a model does not have. So whatever its main part has
        called for that says that all is well: the outermost call that has not come back yet."""
        for at in range(STACK - 4, u.reg_read(UC_ARM_REG_SP) - 1, -4):
            back = self.r32(at)
            if back & 1 and RECORD < back < RECORD + 0xB800:
                a, b = self.r16(back - 5, 2)
                if a & 0xF800 == 0xF000 and b & 0xD000 == 0xD000:
                    s, i, j = a >> 10 & 1, b >> 13 & 1, b >> 11 & 1
                    far = (s << 24 | (1 ^ i ^ s) << 23 | (1 ^ j ^ s) << 22 | (a & 0x3FF) << 12 | (b & 0x7FF) << 1) - (s << 25)
                    Start.yes = back - 1 + far
                    return self.stop("fuses")
        self.stop("fuses, and nobody knows why")

    def say_yes(self, u, *_):
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    # ---- the display ----
    def pixel(self, v):
        if not self.mode & 0x40:
            self.at = 0 if v == 0x2C else self.at
            return
        c = (v >> 19 & 31) << 11 | (v >> 10 & 63) << 5 | v >> 3 & 31
        i = self.at % PIXELS
        self.changed += bool(self.lit) and self.screen[i] != c
        self.screen[i] = c
        self.at += 1
        if self.lit and i == PIXELS - 1:
            self.shows()

    def shows(self):
        self.player.event(self.player.names.get(tuple(self.screen), "something else"))

    # ---- the places that matter ----
    def at_loader(self, *_):
        self.loaders += 1
        if self.loaders == 1:
            self.player.event("loader")
            self.player.at_loader(self)
            if "loader" in self.player.enough:
                self.stop("loader")
        else:
            self.stop("original system")

    def at_system(self, *_):
        self.stop("system")

    def at_recovery(self, u, *_):
        self.player.event("recovery")
        self.waiting = True  # and the ROM feeds the watchdog all the time
        self.recovery = self.player.ms, self.r32(0xE000ED08), self.r32(0xE000E010) & 7, u.reg_read(UC_ARM_REG_SP)
        self.w(0xC0000114, u32(0x88))
        self.w(0xC0001000, u32(0x3000002))

    def run(self):
        """until something ends it: what?"""
        u, p, pc = self.u, self.player, self.entry & ~1
        for r, v in ((UC_ARM_REG_SP, STACK - 32), (UC_ARM_REG_R0, ENTRY), (UC_ARM_REG_R1, RECOVERY | 1), (UC_ARM_REG_R2, 3),
                     (UC_ARM_REG_LR, NOWHERE | 1)):
            u.reg_write(r, v)
        while not self.end:
            # nothing has gone on for a while, or it asks the storage the same again and again: it waits, and need not do so at full speed
            idle, mhz = p.ms - self.quiet > 300 or self.polls > 10000, self.mhz()
            left = min(self.left / mhz / 1000, 10) if self.r32(0xE000E010) & 1 else 1
            steps = max(1, int(left * mhz * 1000 / CYCLES))
            before = p.ms
            try:
                u.emu_start(pc | 1, NOWHERE, count=min(steps, 3000 if idle else 20000 if self.exact else 1 << 30))
                if self.lost:
                    self.lost = False
                    raise UcError(UC_ERR_READ_UNMAPPED)
            except UcError as e:
                self.fault = f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}"
                p.event("crash")
                if not self.r32(0xE000ED08):  # the boot ROM only stands still then
                    self.stop("crash")
                    break
                pc = self.interrupt(3, u.reg_read(UC_ARM_REG_PC))
                continue
            pc = u.reg_read(UC_ARM_REG_PC)
            self.deepest = min(self.deepest, u.reg_read(UC_ARM_REG_SP) or STACK)
            if self.end:
                break
            if pc & ~1 == NOWHERE:
                self.stop("the boot program comes to its end")
            if not self.exact and not self.waits:
                self.advance(max(0, left - (p.ms - before)))
            if self.waits and not self.end and not u.reg_read(UC_ARM_REG_PRIMASK):
                self.waits = False
                pc = self.interrupt(15, pc)
            if p.ms > p.until:
                self.stop("time is up")
        return self.end


class Player:
    """play, cable: when Play is down and a cable is in, as (from, to) in milliseconds; battery: its voltage as the player measures it, or a
    function of the time; the rest: what it is like. log: what happens, and when. records: both copies of the second boot record; the first
    one with a right sum is taken. trouble: what is wrong with the storage chip once the picture is there, or with early from the beginning.
    anew(): the storage that every start finds. live: the first sign of a cable follows it; else it tells what was there when the player was
    switched on, or with None when the last start began. begins(start): is called when a start begins"""
    def __init__(self, flash, records, names, play=(), cable=(), battery=900, clock=(0, 0, 0, 0), notes=None, wish=None, trouble=None, early=False,
                 anew=None, live=True, begins=None, seed=1):
        self.flash, self.records, self.names, self.play, self.cable, self.battery = flash, records, names, play, cable, battery
        self.clock, self.trouble, self.early, self.anew, self.rng = clock, trouble, early, anew, random.Random(seed)
        self.live, self.begins = live, begins or (lambda _: None)
        self.switch = 1  # some players have a slide switch
        self.ms, self.log, self.light, self.until, self.enough = 0, [], [], 0, ()
        self.memory = bytearray(self.rng.randbytes(0x38000))  # just switched on
        if notes is not None:
            self.memory[NOTES - 0x100000:NOTES - 0x100000 + len(notes)] = notes
        if wish is not None:
            self.memory[0x30000:0x30004] = u32(wish)
        self.starts, self.at_loader = [], lambda _: None

    def down(self):
        return any(a <= self.ms < b for a, b in self.play)

    def plugged(self, ms=None):
        return any(a <= (self.ms if ms is None else ms) < b for a, b in self.cable)

    def event(self, what):
        self.log.append((self.ms, what))

    def go(self, seconds, enough=("system", "original system", "off"), exact=False, entry=None, registers=None):
        """Lets it run so long, or until one of these happens. Returns what a person sees of it, in order. With an entry it does not begin
        with a start, but with the program that is in memory there."""
        self.until, self.enough = self.ms + seconds * 1000, enough
        while self.ms <= self.until:
            record = next((r for r in self.records if right(r)), None)
            if not record:
                self.event("recovery, by the first boot record")
                break
            if entry:
                s, entry = Start(self, None, exact, entry, registers), None
            else:
                self.ms += BEFORE
                self.memory[0x1000:0x1400] = self.rng.randbytes(0x400)  # the first boot record
                self.flash = self.anew() if self.anew else self.flash
                s = Start(self, record, exact)
            self.starts.append(s)
            self.begins(s)
            s.began = self.ms
            end = s.run()
            s.ended = self.ms
            self.memory = bytearray(s.r(0x100000, 0x38000))
            self.last = s
            if end == "time is up":
                break
            self.event(end)
            if end not in ("restart", "watchdog", "crash"):
                break
        return [what for _, what in self.log]

    def note(self, i):
        return struct.unpack_from("<I", self.memory, NOTES - 0x100000 + 4 * i)[0]

    def when(self, what, n=0):
        return [ms for ms, w in self.log if w == what][n]
