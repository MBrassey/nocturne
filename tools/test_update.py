#!/usr/bin/env python3
"""Updates beside the installed version (os/src/update.h), from switching on to the running system: the player's own boot record finds
its tables on a model of flash chips like those of a real player, and starts the boot loader; that starts an update, the installed
version, the original system or USB recovery; and the system finds its programs.

  test_update.py ORIGINAL.lfi BOOTRECORD.bin [--rounds N] [--seed N]

BOOTRECORD.bin is the unpacked second boot record. Both files come from the player's own firmware and are not part of this repository.
JOBS=N: so many processes (4). Needs the unicorn package."""
import argparse
import multiprocessing
import os
import random
import re
import struct
import sys
from collections import Counter, namedtuple
from copy import deepcopy
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R5, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emulator
import image
import mkupdate
import nocturne
import player
import storage_sim
from emulator import watch
from image import ROOT, SEC

# The boot record: where it goes on when the first boot program has loaded it, what it calls when all is ready, and its own functions
MAIN, LOADER, WRITE, WRITE_TABLES = 0x10EE06, 0x108000, 0x114004, 0x114080
LATER = 0x11E000  # where the system of later() begins
SAYS, CLOCK, FUSES = 0x115216, 0x117D94, 0x1181EC
FIRST_OF_ALL, DISK, IMAGE_BLOCKS = 0x203780, 0x203638, 0x203800
UNSETTLED = 0x203688, 0x203690, 0x203790, 0x20379C, 0x2037A8  # bit 3: a table that is still to be written
TABLES = (0x203684, 288), (0x20368C, 1024), (0x203798, 512), (0x2037A4, 512), (0x2037B0, 512)  # where it says where they are; bytes
SECOND, SYSTEM, TOLD, NOTES, LADDER, PLAY, WATCHDOG, TIME = 0x102000, 0x120000, 0x137D80, 0x137FF0, 0xC0010064, 0xC001002C, 0xC003001C, 0xE000E018
VECTORS, SOMEBODYS = 0xE000ED08, 0x110800  # where the processor looks for the interrupt table; one that is there before the loader: of the safety net
STACK, BACK, PAGE, ART, NO_PICTURE = 0x101800 - 60, 0x7FF0000, 0x10A800, 0x10A000, " without its picture"
PARTS = {"A02OS   BIN": SYSTEM, "NOCMORE BIN": 0x300000, "NOCSIDE BIN": 0x200000}  # of the system, and where they are when it starts
FIFTH = "NOCFIFTHCOD"  # one more part, which the running system reads itself
PIECES = "NOCLETTRART", "NOCLANG BIN"  # the letters of other scripts and the texts in other languages: only a few bytes of them are read at a time
NOBODY, M, NEXT, BACK_KEY = 835, 300, 20, 560  # the wire that the buttons share
ORIGINAL_ONCE, INSTALLED_ONCE = 0x57C0B007, 0x57C0B008
# A storage: chips, blocks in each, pages in a block, sectors in a page, and the blocks of the image, which is there twice
Shape = namedtuple("Shape", "chips blocks pages sectors table")
REAL = Shape(4, 2048, 512, 32, [22, 27, 30, 59, 74, 77, 78, 82])  # of a real player
OTHERS = Shape(2, 4096, 256, 16, [*range(20, 46)]), Shape(4, 2048, 256, 32, [*range(20, 34)])
PLACES, STEP = 8, 4096  # of updates
UPDATE, INSTALLED, LOOK, WHOLE, LAST, PLANNED = 1, 4, 16, 64, 128, 1  # what the loader notes down: os/src/update.h
UNSETTLED_NOW, HANGS = 256, 258  # os/src/update.h
SELECTED, UNFINISHED = 0xC0150000, 0x2036A2  # which chip; and whether one is still writing or emptying something
MOVE = 0xC0070400  # what moves the data: how, begin, from, -, to, -, bytes
REPORTED = 0x20369A  # the block of the firmware that was last read from its second copy, and 0xffff before the first
OUTLIVES, THERE = 0x137DA0, bytes(i * 7 % 251 for i in range(NOTES - 0x137DA0))  # what has to be there after a restart: os/link.ld, os/src/crash.h
End = namedtuple("End", "what version told notes why last")  # why: it has crashed; last: the system thinks that the original one may be next
failed = 0


def check(what, ok, *more):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, *(() if ok else more), flush=True)


def factory(img, shape=REAL):
    """The storage of a new player: the image twice, and its first page once more behind the end of the second copy, as the boot record makes it"""
    f, n = storage_sim.Flash(shape.sectors, shape.pages), shape.sectors * SEC
    f.shape, f.table = shape, shape.table
    pages = [img[i:i + n].ljust(n, b"\xff") for i in range(0, len(img), n)]
    for copy, contents in ((0, pages), (len(f.table) // 2, [*pages, pages[0]])):
        for i, data in enumerate(contents):
            block, page = copy + i // shape.pages, i % shape.pages
            f.program(f.table[block], page, (data, b"\xff\x40" + struct.pack("<3H", block, page, 0)))
    for block in range(5):  # the boot program. The tables' maker must not take it for its own
        for page in range(shape.pages):
            f.program(block, page, (bytes(n), b"\xff" * 8))
            f.fail.add((block, page))
    return f


class Player(storage_sim.Board):
    """From the moment at which the first boot program hands over"""

    def __init__(self, flash, given):
        super().__init__(flash, given.symbols, given.boot)
        self.chips, self.blocks, pages, sectors, table = flash.shape
        self.given, self.t, self.reads, self.trouble, self.end, self.bad = given, 0xFFFFFF, 0, None, None, []
        self.quiet = True  # nobody looks at the rules of our own loader yet
        self.seen = set()  # pages that were read
        self.astray = None  # True: the table that says where the next page is has arrived as rubbish; then that page
        self.came = None  # the page that was read last
        self.wanted, self.passing = {}, False  # where to stop; passing: the first instruction is one of them
        w, shape = self.w, bytearray(32)
        self.u.mem_map(0, 0x1000)
        w(0, struct.pack("<I", 0x100100))
        # what the first boot program knows about the chips, and where it has put its functions
        struct.pack_into("<BBBBBBH", shape, 8, self.chips, 1, 40, sectors, sectors, 0, len(table))
        struct.pack_into("<I6H", shape, 16, len(table) * pages * sectors, pages, pages, pages, self.blocks, self.blocks, 0x23)
        about = bytearray(0x80)
        about[9], about[11], about[42] = sectors, 25, 1
        struct.pack_into("<2H", about, 12, pages, self.blocks)
        for at, data in ((0x203770, shape), (0x10E980, about), (0x203618, b"\5"), (0x2036A6, b"\0\x10"), (0x203708, b"\2"), (0x203698, b"\0"),
                         (0x20370C, bytes(4)), (0x20369C, b"\7\7\1\2"), (0x203680, b"\1")):
            w(at, data)
        for at, v in ((0x10E908, len(given.image) // SEC), (0x20360C, 0x10E980), (0x10F294, 0x10E900), (0x10F29C, 0x10EAF0), (0x203710, 0x11639D),
                      (0x203714, 0x116375), (0x203718, 0x116345), (0x2037BC, IMAGE_BLOCKS)):
            w(at, struct.pack("<I", v))
        self.call(0x119C3C, sp=STACK)
        for at in (SAYS, CLOCK, FUSES):
            self.u.hook_add(UC_HOOK_CODE, self.nothing, begin=at, end=at)
        watch(self.u, UC_HOOK_MEM_READ, self.tick, TIME, TIME + 3)
        watch(self.u, UC_HOOK_MEM_WRITE, self.reset, WATCHDOG, WATCHDOG + 3)
        # all of them now: a later one would not be seen in code that has already run
        for at in (LOADER, SECOND, SYSTEM, LATER, self.syms["main"] & ~1):
            self.u.hook_add(UC_HOOK_CODE, self.arrived, begin=at, end=at)
        self.stops = {self.syms["sd_init"]: 1, self.syms["clock_ms"]: "ms"}
        for at in self.stops:
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=at & ~1, end=at & ~1)

    def words(self, at, n):
        return struct.unpack(f"<{n}I", self.r(at, 4 * n))

    def code(self, at, data):
        self.w(at, data)
        self.u.ctl_remove_cache(at, at + len(data))  # the emulator would go on with what was there before

    @staticmethod
    def nothing(u, *_):
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def tick(self, u, _, a, *__):
        self.t = (self.t - 24000) & 0xFFFFFF
        u.mem_write(a, struct.pack("<I", self.t))

    def reset(self, _, kind, a, n, v, d):
        if v == 0x5F:
            self.stop("recovery" if self.r32(0x130000) == 0xADF0ADF0 else "restart")

    def wr(self, u, kind, a, n, v, d):
        reading = a == MOVE + 4 and v & 1 and self.r32(MOVE) == 0x98
        if reading:
            self.reads += 1
            block, page = divmod(self.has, self.f.ppb)  # the chip is part of the block's number
            self.seen.add((block, page))
            if not self.quiet and self.r32(WATCHDOG) & 0x3F != 0x1B:
                self.bad.append("the storage is read, and the watchdog does not run")
            if self.astray is True:
                self.astray = block, page
            # The boot record's driver believes a table also where the chip has refused its page, or the power went away with it: then it goes wherever the rubbish
            # says. That does no harm, as long as nobody believes what comes from there
            lost = self.astray == (block, page) or self.came in self.f.fail
            if self.r32(SELECTED) >> 3 & 15 not in (1, 2, 4, 8)[:self.f.shape.chips] or (block % storage_sim.CHIP >= self.blocks and not lost):
                self.bad.append(f"a page is read that does not exist: {block}, {page}")
            self.came = block, page
            if self.trouble and self.trouble(self) in ("hang", "crash"):
                return self.stop(self.trouble(self))
        super().wr(u, kind, a, n, v, d)
        if reading and self.trouble and self.trouble(self) == "rubbish":
            to = self.ram(self.r32(MOVE + 16))
            self.w(to, random.randbytes(self.r32(MOVE + 24)))
            if to >= 0x200000:
                self.astray = True

    def stop(self, what):
        self.end = what
        self.u.emu_stop()

    def arrived(self, _, at, *__):
        if at in self.wanted and not self.passing:
            self.stop(self.wanted[at])
        self.passing = False

    def run(self, at, wanted):
        """until one of these addresses: {address: name}. The limit is ten times what the longest way needs: a clock would run out on a busy computer"""
        self.end, self.wanted, self.passing = None, wanted, at in wanted
        try:
            self.u.emu_start(at | 1, BACK, count=400_000_000)
        except UcError as e:
            self.end, self.why = "crash", f"{e} at {self.u.reg_read(UC_ARM_REG_PC):#x}"
        self.wanted = {}
        return self.end

    def tables(self):
        """what the boot record has in the memory of its tables: the logs of one chip, which pages are in one of them, three parts of the map"""
        return self.r(0x203684, 20), self.r(0x203720, 0x94), [self.r(self.r32(at), n) for at, n in TABLES]

    def switch_on(self):
        """the boot record, up to the first instruction of the boot loader"""
        u = self.u
        for r, v in ((UC_ARM_REG_R0, 0), (UC_ARM_REG_R1, 0), (UC_ARM_REG_SP, STACK), (UC_ARM_REG_LR, BACK | 1), (UC_ARM_REG_R5, BACK | 1)):
            u.reg_write(r, v)
        self.w(OUTLIVES, THERE)
        if self.run(MAIN, {LOADER: "loader"}) != "loader" or self.bad:
            raise SystemExit(f"FAIL the boot record ends at {u.reg_read(UC_ARM_REG_PC):#x} {self.bad}")
        if self.r(UNFINISHED, 1) != b"\0":  # the next access would wait for it, and feed the watchdog all the while: a start could stand still for ever
            raise SystemExit("FAIL the chips are still at work when the boot loader begins")
        for a, v in ((0xC0000110, 16), (WATCHDOG, 0x2E), (VECTORS, SOMEBODYS)):
            self.w(a, struct.pack("<I", v))
        return self

    KEPT = "reg", "page", "has", "status", "nth", "before", "refused", "levels"  # of a board: what it has of these
    MEMORY = (0x100000, 0x50000), (0x158000, 0x8000), (0x200000, 0x8000), (0x300000, 0x8000), (0xC0000000, 0x200000), (0xE000E000, 0x1000)

    def save(self):
        return self.u.context_save(), [(a, self.r(a, n)) for a, n in self.MEMORY], {k: deepcopy(v) for k, v in vars(self).items() if k in self.KEPT}, self.f

    def back(self, state, flash=None):
        context, memory, kept, self.f = *state[:3], flash or state[3]
        vars(self).update(deepcopy(kept))
        self.u.context_restore(context)
        for a, data in memory:
            self.w(a, data)
        self.u.ctl_flush_tb()
        self.reads, self.trouble, self.bad, self.t, self.moved, self.astray, self.came = 0, None, [], 0xFFFFFF, False, None, None
        return self

    def start(self, ladder=NOBODY, play=0, notes=bytes(16), trouble=None, second=False):
        """The boot loader, from its first instruction. second: only until an update's own half of it. trouble(player): "hang", "crash", "rubbish"
        or nothing, for each piece of data that is read"""
        given, before, wrote = self.given, [(a, self.r(a, n)) for a, n in self.MEMORY[:4]], (self.f.programs, self.f.erases)
        tables, reported = self.tables(), self.r(REPORTED, 2)
        self.w(NOTES, notes)
        self.w(LADDER, struct.pack("<I", ladder))
        self.w(PLAY, struct.pack("<I", 2 * play))
        self.trouble, self.quiet, registers = trouble, False, [self.u.reg_read(r) for r in range(UC_ARM_REG_R0, UC_ARM_REG_R0 + 13)]
        stack = self.u.reg_read(UC_ARM_REG_SP), self.u.reg_read(UC_ARM_REG_LR)
        ends = {SYSTEM: "system", LOADER: "original", SECOND: "second", LATER: "later"}
        self.why, what = None, self.run(LOADER, ends)
        while what == "second" and not second:
            self.u.ctl_remove_cache(SECOND, SECOND + 0x2000)  # the emulator would go on with the one that was there before
            what = self.run(SECOND, ends)
        table, why = self.r32(VECTORS), self.why
        if what == "crash" and table != SOMEBODYS and not table & 127:  # the processor goes on where the interrupt table says
            what = self.run(self.r32(table + 12) & ~1, {})
        self.trouble, self.quiet, version, last = None, True, None, None
        told, notes = struct.unpack("<6I", self.r(TOLD, 24)), self.r(NOTES, 16)
        if (self.f.programs, self.f.erases) != wrote:
            self.bad.append("the loader has changed the storage")
        if what in ("system", "second", "original") and self.tables() != tables:
            self.bad.append("the boot record's tables in the memory are not as they were")
        if what in ("system", "second", "later") and self.r(OUTLIVES, len(THERE)) != THERE:
            self.bad.append("what outlives a restart is not there any more")
        if what == "later" and (self.r32(WATCHDOG) & 0x3F != 0x1B or self.r32(VECTORS)):
            self.bad.append("a later system starts without the watchdog, or with an interrupt table that is not there any more")
        if what == "system":
            version = given.which(self)
            if version is None:
                self.bad.append("the parts in the memory are not those of one version")
            if self.r32(WATCHDOG) & 0x3F != 0x1B or self.r32(VECTORS):
                self.bad.append("the system starts without the watchdog, or with an interrupt table that is not there any more")
            at, start = given.unpacked  # what the system asks as soon as it has unpacked what only its start needs. After that it is as it was
            packed = self.r(at, len(start))
            self.code(at, start)
            last = self.call(self.syms["last_start"], sp=STACK)
            self.code(at, packed)
        elif what == "second":
            at = self.u.reg_read(UC_ARM_REG_R0)
            told = struct.unpack("<6I", self.r(at + 12, 24))
            if self.r32(at) != 1 or self.r32(at + 4) != told[0]:
                self.bad.append("the second half is told something else")
        elif what == "original":
            for a, data in before:
                now = self.r(a, len(data))
                # its own code comes back, the notes go. Free are the places where the loader works, and the storage driver's variables are its own
                self.bad += [f"changed for the original system: {a + i:#x}" for i in range(0, len(data), 256) if now[i:i + 256] != data[i:i + 256] and not any(
                    x <= a + i < y for x, y in ((0x101000, 0x101800), (0x102000, 0x10E900), (0x11E000, 0x138000), (0x203000, 0x204800)))]
            if self.r(LOADER, 0xA00) != given.kernel or notes != bytes(16) or self.r32(WATCHDOG) & 0x3E != 0x2E or self.r32(VECTORS) != SOMEBODYS or (
                    self.r(REPORTED, 2) != reported):
                self.bad.append("the original system does not find what it needs")
            if [self.u.reg_read(r) for r in range(UC_ARM_REG_R0, UC_ARM_REG_R0 + 13)][:12] != registers[:12] or stack != (
                    self.u.reg_read(UC_ARM_REG_SP), self.u.reg_read(UC_ARM_REG_LR)):
                self.bad.append("registers")
        return End(what, version, told, notes, why, last)


class Given:
    """What the tests start from: the image, the boot record, and different versions of the system"""

    def __init__(self, original, bootrecord):
        self.original, self.boot = original.read_bytes(), bootrecord.read_bytes()
        self.image = image.make(self.original)
        self.symbols = storage_sim.symbols(str(ROOT / "os/a02os.elf"))
        self.mark = struct.unpack_from("<I", self.image, 0x10)[0]
        files = {n: b for n, _, b in image.parse(self.image)}
        files.update(image.split(files.pop(image.OURS)))
        self.kernel = files["KER_INITBIN"][image.KEPT]
        self.version = (ROOT / "VERSION").read_text().strip()
        self.files = {self.version: files}
        u, first = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS), self.symbols["__codec_start"]
        for at, size in (0x100000, 0x38000), (0x200000, 0x8000), (0x300000, 0x8000):
            u.mem_map(at, size)
        emulator.system(u, ROOT / "os", first)
        self.unpacked = first, bytes(u.mem_read(first, self.symbols["__start_end"] - first))

    def body(self, version, runs=False):
        """An update's files: those of the build, but the last bytes of each are the number of its version, so that it can be told whose it is. In a part
        that is full they take the place of something. So such a one stays as it is if it is needed: when the system runs, and the loader's half always"""
        if version not in self.files:
            mark, self.files[version] = struct.pack("<I", number(version))[:3], {}
            for name, b in image.built(mkupdate.FILES):
                data = image.pad(b)
                full, needed = len(data) - len(b) < len(mark), name == "NOCLOAD BIN" or runs and name in (*PARTS, FIFTH)
                self.files[version][name] = data if full and needed else data[:-len(mark)] + mark
        return image.joined(self.files[version].items())

    def update(self, name, files=None, damage=(), **head):
        """name: the version. damage: bytes behind the head that are different. head: fields of that which are"""
        body = bytearray(self.body(name) if files is None else image.joined(files))
        first = mkupdate.head(bytes(body), name, ["Something new"], **{"installed": self.mark, **head})
        for at in damage:
            body[at % len(body)] ^= 0x10
        return first + body

    def which(self, player):
        """The version whose parts are all where they belong. The startup picture may be missing, if the system is told so"""
        for version, files in self.files.items():
            if all(player.r(at, len(files[name])) == files[name] for name, at in PARTS.items()):
                art = files["NOCBOOT ART"]
                return version if player.r(ART, len(art)) == art else version + NO_PICTURE if player.r32(ART) == 0 else None
        return None


def number(version):
    return mkupdate.number(version)


def put(player, sector, data):
    """written by the boot record's own functions"""
    n = player.f.shape.sectors * SEC
    for i in range(0, len(data), n):
        player.w(PAGE, data[i:i + n])
        if player.call(WRITE, sector + i // SEC, PAGE, len(data[i:i + n]) // SEC, sp=STACK - 0x100) not in (0, 1):
            raise SystemExit("FAIL the boot record does not write")
    player.call(WRITE_TABLES, 0, sp=STACK - 0x100)


class Base:
    """A player on which every place of an update holds something, seen from the first instruction of the boot loader. What it holds is
    exchanged for each test where it lies in the flash; the tables stay as they are."""

    def __init__(self, given):
        flash, n = factory(given.image), REAL.sectors * SEC
        new = Player(flash, given).switch_on()  # it makes its tables
        self.first, self.disk = new.r32(FIRST_OF_ALL), new.r32(DISK) >> 9
        self.pages = (len(given.update("99.0.1")) + image.ADD[0][2]) // n + 1  # of each place hold something from the start: enough for any update here
        empty = flash.p.copy(), flash.fail.copy(), flash.top.copy()
        self.new = lambda: flash.copy(p=empty[0].copy(), fail=empty[1].copy(), top=empty[2].copy(), wrong=[])  # one with its tables and nothing else
        marks = {(place, page): struct.pack("<4sII", b"MARK", place, page).ljust(n, b"\x3c") for place in range(PLACES) for page in range(self.pages)}
        for place in range(PLACES):
            put(new, self.first + place * STEP, b"".join(marks[place, page] for page in range(self.pages)))
        self.player = Player(flash, given).switch_on()
        self.state, self.flash, self.given = self.player.save(), flash, given
        found = {data: at for at, (data, _) in flash.p.items() if data[:4] == b"MARK"}
        self.where = {k: found[data] for k, data in marks.items()}

    def holding(self, updates):
        """the flash with these in the places: {place: data}"""
        f, n = self.flash.copy(p=dict(self.flash.p), fail=set(self.flash.fail)), REAL.sectors * SEC
        for place, data in updates.items():
            if len(data) > self.pages * n:
                raise ValueError("too big for this")
            for page in range(-(-len(data) // n)):
                at = self.where[place, page]
                f.p[at] = data[page * n:(page + 1) * n].ljust(n, b"\xff"), f.p[at][1]
        return f

    def start(self, updates=None, flash=None, **how):
        return self.player.back(self.state, flash or self.holding(updates or {})).start(**how)


def past(update=0, installed=0, looks=0, below="0.0.0", note=0, last=None, whole=False):
    """the loader's notes, as they are left in the memory. last: the last start was that of an update. whole: somebody has written one, or a start of one
    has come back; then all of it is read"""
    v = number(below) << 8 | looks * LOOK | installed * INSTALLED | update * UPDATE | whole * WHOLE | (bool(update) if last is None else last) * LAST
    return struct.pack("<4I", v, v and ~v & 0xFFFFFFFF ^ 0x57C17200, note, note and ~note & 0xFFFFFFFF)


def planned(notes):
    """what the system makes of them before it restarts the player for the sake of the storage: quiesce() in os/src/power.c"""
    return notes[:4] + bytes([notes[4] ^ PLANNED]) + notes[5:]


base = None  # the processes that run the tests inherit it


def versions(ok=lambda *_: True):
    """Which version starts, and what it is told, for all that may lie in the places. An update that somebody has just written is read to its last byte, and so is
    any other after a start that went wrong; but every day that would take too long. Then it is enough that all is right that the start needs"""
    g, own = base.given, base.given.version
    old, new, newer, later, large = "0.0.1", "99.0.1", "99.0.2", "99.1.0", "99.0.9"
    code, first = dict(image.built(mkupdate.FILES)), base.first
    u = {v: g.update(v) for v in (old, new, newer, later)}
    length = len(u[newer]) // SEC
    g.body(large)  # now it has files, and its system gets as large as it may be
    system = g.files[large]["A02OS   BIN"] = g.files[large]["A02OS   BIN"].ljust(image.ADD[0][2], b"\x5a")
    nothing_known = [(n, b) for n, b in code.items() if n != "NOCLOAD BIN"]
    cases = [
        # what, {place: update}, the version that starts, its place, what is said to be given up
        ("nothing there", {}, own, None, None),
        ("an update", {6: u[new]}, new, 6, None),
        ("an update in the first place of all", {0: u[new]}, new, 0, None),
        ("two, the newer one first", {6: u[newer], 7: u[new]}, newer, 6, None),
        ("two, the newer one last", {6: u[new], 7: u[newer]}, newer, 7, None),
        ("one in every place", {i: u[(new, newer, later, old)[i % 4]] for i in range(8)}, later, 6, None),
        ("the same one twice", {5: u[new], 7: u[new]}, new, 7, None),
        ("the same one twice, the first damaged", {6: g.update(new, damage=[70000]), 7: u[new]}, new, 7, None),
        ("the same one twice, the second damaged", {6: u[new], 7: g.update(new, damage=[70000])}, new, 6, new),
        ("the newer one damaged", {6: u[new], 7: g.update(newer, damage=[70000])}, new, 6, newer),
        ("both damaged", {6: g.update(new, damage=[-1]), 7: g.update(newer, damage=[0])}, own, None, newer),
        ("damaged in its last byte", {6: g.update(new, damage=[-1])}, own, None, new),
        ("damaged in its list of files", {6: g.update(newer, damage=[random.randrange(15 * SEC)]), 7: u[new]}, new, 7, newer),
        ("another sum of the list in the head", {6: g.update(newer, list=0), 7: u[new]}, new, 7, newer),
        ("older than the installed version", {6: u[old]}, own, None, None),
        ("as old as the installed version", {6: g.update(own, code.items())}, own, None, None),
        ("made void by another installation", {6: g.update(new, installed=g.mark + 1), 7: g.update(newer, installed=0)}, own, None, None),
        ("of a later format", {6: g.update(newer, format=2), 7: u[new]}, new, 7, None),
        ("a head that is not ours", {6: g.update(newer, magic=b"NOCTURNA"), 7: g.update(newer, magic=b"nOCTURNE")}, own, None, None),
        ("pointing behind the end", {6: g.update(newer, sectors=8193), 7: g.update(newer, sectors=0xFFFFFFFF)}, own, None, None),
        ("longer than it is", {6: g.update(newer, sectors=length + 40), 7: u[new]}, new, 7, newer),
        ("shorter than it is", {6: g.update(newer, sectors=length - 40), 7: u[new]}, new, 7, newer),
        ("no longer than its head", {i: g.update(newer, sectors=i) for i in range(5)} | {5: g.update(newer, sectors=16)}, own, None, None),
        ("a version that cannot be", {6: g.update(newer, version=1 << 24), 7: g.update(newer, version=0xFFFFFFFF)}, own, None, None),
        ("another sum in the head", {6: g.update(newer, crc=0), 7: u[new]}, new, 7, newer),
        ("without a second half of the loader", {6: g.update(newer, nothing_known), 7: u[new]}, new, 7, newer),
        ("with a second half that returns at once", {6: g.update(newer, [("NOCLOAD BIN", b"\x70\x47"), *nothing_known]), 7: u[new]}, new, 7, newer),
        ("a system as large as it may be", {6: g.update(large), 7: u[new]}, large, 6, None),
        ("one sector larger", {6: g.update(newer, {**g.files[large], "A02OS   BIN": system + bytes(SEC)}.items()), 7: u[new]}, new, 7, newer),
    ]
    for name in PARTS:
        for how in ("missing", "wrong"):
            files = {n: b for n, b in code.items() if how != "missing" or n != name}
            data = bytearray(g.update(newer, files.items()))
            if how == "wrong":  # its sum in the list, while the sum of everything is right
                i = data.index(name.encode())
                data[i + 28] ^= 1
                data[:SEC] = mkupdate.head(bytes(data[SEC:]), newer, installed=g.mark)
            cases += [(f"{name.split()[0]} {how}", {6: bytes(data), 7: u[new]}, new, 7, newer),
                      (f"{name.split()[0]} {how}, and nothing else there", {6: bytes(data)}, own, None, newer)]
    # What a start of every day does not see: all these start
    unseen = {"damaged in its last byte": new, "longer than it is": newer, "shorter than it is": newer, "another sum in the head": newer}
    assert unseen.keys() <= {c[0] for c in cases}
    for what, there, version, place, given_up in cases:
        for whole in True, False:
            if not whole and what in unseen:
                version, place, given_up = unseen[what], 6, None
            r = base.start(there, notes=past(whole=whole))
            at = first + place * STEP if place is not None else 0
            want = (at, ~at & 0xFFFFFFFF, number(own), number(given_up) if given_up else 0, 0, PLACES)
            tried = bool(given_up) and version != given_up and gives_up(what)  # it was whole, so it was tried and then given up. Damaged ones are never tried
            notes = [past(update=1 if place is not None else 0, installed=place is None, below=given_up if tried else "0.0.0", whole=w) for w in (whole or tried, True)]
            yield f"{what}{'' if whole else ', on any day'}: {version}", (r.what, r.version, r.told) == ("system", version, want) and r.notes in notes and (
                not base.player.bad), r, want, [n.hex() for n in notes], base.player.bad[:4]


def gives_up(what):
    return any(w in what for w in ("second half", "missing", "wrong", "larger"))


def buttons():
    """Buttons and notes, with an update that would start by itself"""
    g, new = base.given, "99.0.1"
    there = {6: g.update(new)}
    at = base.first + 6 * STEP
    installed = lambda asked=0, looked=0: (0, 0xFFFFFFFF, number(g.version), 0, asked, looked)
    for what, how, end, version, told in (
            ("nobody touches it", {}, "system", new, (at, ~at & 0xFFFFFFFF, number(g.version), 0, 0, PLACES)),
            ("M is held", {"ladder": M}, "original", None, None),
            ("M is held just so", {"ladder": 256}, "original", None, None),
            ("another button is held", {"ladder": NEXT}, "system", g.version, installed()),
            ("Back is held", {"ladder": BACK_KEY}, "system", g.version, installed()),
            ("something short of a button", {"ladder": 336}, "system", g.version, installed()),
            ("headphones are in", {"ladder": 700}, "system", new, (at, ~at & 0xFFFFFFFF, number(g.version), 0, 0, PLACES)),
            ("Play is held for six seconds", {"play": 1}, "recovery", None, None),
            ("a note asks for the original system", {"notes": past(note=ORIGINAL_ONCE)}, "original", None, None),
            ("a note asks for the installed version", {"notes": past(note=INSTALLED_ONCE)}, "system", g.version, installed(asked=1)),
            ("the same, and M is held", {"notes": past(note=INSTALLED_ONCE), "ladder": M}, "original", None, None),
            ("a note that nobody knows", {"notes": past(note=0x12345678)}, "system", new, (at, ~at & 0xFFFFFFFF, number(g.version), 0, 0, PLACES)),
            ("the notes of an older loader", {"notes": struct.pack("<4I", 0x57C07103, ~0x57C07103 & 0xFFFFFFFF, 0, 0)}, "system", new, None),
            ("a button after three failed starts of the update", {"notes": past(update=3), "ladder": NEXT}, "system", g.version, installed())):
        r = base.start(there, **how)
        ok = (r.what, r.version) == (end, version) and (told is None or r.told == told) and not base.player.bad
        yield f"{what}: {version or end}", ok and (end != "system" or r.notes[8:] == bytes(8)), r, base.player.bad[:4]
    for i in range(20):
        r = base.start(there, notes=random.randbytes(16))
        yield "rubbish in the notes", (r.what, r.version) == ("system", new) and not base.player.bad, r, base.player.bad[:4]
    sign = struct.pack("<2I", 0x57C0B009, 0)  # LOOKS_AGAIN in os/src/update.h
    r = base.start(there, notes=bytes(8) + sign)
    yield "what is no note stays as it is", (r.what, r.version, r.notes[8:]) == ("system", new, sign) and not base.player.bad, r, base.player.bad[:4]


def series():
    """Starts that fail, one after the other: every version gets three, from the newest to the installed one, and then the original system"""
    g = base.given
    own, new, newer = g.version, "99.0.1", "99.0.2"
    both = base.holding({6: g.update(newer), 7: g.update(new)})

    def starts(n, flash, trouble=lambda i: None, notes=bytes(16), **how):
        seen, last[:] = [], []
        for i in range(n):
            r = base.start(flash=flash, notes=notes, trouble=trouble(i), **how)
            notes = r.notes
            seen.append(r.version or r.what)
            last.append(r.last)
            if base.player.bad:
                seen.append(str(base.player.bad[:3]))
        return seen

    round_, last = [newer] * 3 + [new] * 3 + [own] * 3 + ["original"], []
    got = starts(20, both)
    yield "starts that never last a minute: three of each version, then the original system, and again from the start", got == round_ * 2, got
    yield "only the start before that one knows that it is the last: then the storage is not put in order", last == ([0] * 8 + [1, None]) * 2, last
    got = starts(4, base.holding({}))
    yield "without an update: three starts of the installed version, then the original system", got == [own] * 3 + ["original"], got
    got = starts(5, base.holding({6: g.update(newer, damage=[-1]), 7: g.update(new)}))
    yield "damaged where no start looks: the first one that fails is its only one", got == [newer] + [new] * 2 + [own] * 2, got
    got = starts(4, base.holding({6: g.update(newer, damage=[-1]), 7: g.update(new)}), notes=past(whole=True))
    yield "and if it has just been written, it has none", got == [new] * 3 + [own], got

    # The storage stops answering while the loader looks for updates: at the first piece, or later
    for at in (1, 2, 9, 30):
        got = starts(5, both, lambda i: lambda p: "hang" if p.reads == at else None)
        # the installed version is read as well, and hangs there if `at` is among its own first pieces
        want = ["hang"] * 3
        yield f"the storage hangs at piece {at} of the look: after three of them there is no look", got[:3] == want, got
    looking = lambda i: lambda p: "hang" if i < 3 and p.reads == 5 else None
    got = starts(5, both, looking)
    yield "three looks that hang, then the installed version, which goes on failing", got == ["hang"] * 3 + [own] * 2, got
    r = base.start(flash=both, notes=past(looks=3))
    yield "and it is told why", r.version == own and r.told[5] == HANGS and r.notes == past(looks=3, installed=1), r

    # It crashes. That is a restart at once, and the same rule. Nobody else's interrupt table has a part in it
    for at in (1, 9):
        got = starts(5, both, lambda i: lambda p: "crash" if i < 3 and p.reads == at else None)
        yield f"the look crashes at piece {at}: three restarts, and then there is no look", got == ["restart"] * 3 + [own] * 2, got
    r = base.start(flash=both, ladder=NEXT, trouble=lambda p: "crash" if p.reads == 1 else None)
    yield "the start of the installed version crashes: that is for the table from before, which may be the safety net's", (
        r.what == "crash" and r.notes == past(installed=1)), r
    crashes = g.update(newer, [("NOCLOAD BIN", b"\x00\xde"), *((n, b) for n, b in image.built(mkupdate.FILES) if n != "NOCLOAD BIN")])
    got = starts(5, base.holding({6: crashes, 7: g.update(new)}))
    yield "an update whose own half of the loader crashes: three restarts, then the next one", got == ["restart"] * 3 + [new] * 2, got

    # Each crash leaves a table unwritten. Then the next start is one of the installed version, and it restarts the player for the sake of the storage. That
    # start does not count, but those before it do: so there is an end to it all the same
    def unwritten(n, flash):
        seen, notes, left = [], bytes(16), False
        for i in range(n):
            base.player.back(base.state, flash)
            if left:
                base.player.w(UNSETTLED[1], bytes([base.player.r(UNSETTLED[1], 1)[0] | 8]))
            r = base.player.start(notes=notes)
            notes = planned(r.notes) if left else r.notes
            left = not left
            seen.append(r.version or r.what)
        return seen, notes

    seen, notes = unwritten(12, both)
    want = [newer, own, newer, own, newer, own, new, own, new, own, new, own]
    yield "each crash leaves a table unwritten: the installed version puts it in order, and the update is given up all the same", seen == want, seen
    r = base.start(flash=both, notes=notes)
    yield "then the installed version stays", r.version == own and r.told[3] == number(new), r
    seen, _ = unwritten(6, base.holding({}))
    yield "the same without an update: the original system after three that have crashed", seen == [own] * 5 + ["original"], seen
    for what, before, after in (("an update", past(update=2, installed=1, last=1), past(update=2, installed=1, last=1)),
                                ("an update, after another one was given up", past(update=1, below=newer), past(update=1, below=newer)),
                                ("an update, after a good minute", bytes(16), past(update=1))):
        r = base.start(flash=both, notes=planned(before))
        yield f"a planned restart of {what}: only that start does not count", r.version == (new if before[1:4] != bytes(3) else newer) and r.notes == after, r, after.hex()
    r = base.start(notes=planned(past(update=1, installed=3, last=0)))
    yield "a planned restart of the installed version: the same", r.version == own and r.notes == past(update=1, installed=3, last=0) and r.last == 1, r

    # a minute has gone well: nothing is noted down any more
    r = base.start(flash=both, notes=bytes(16))
    yield "after a good minute the newest one starts again", r.version == newer and r.notes == past(update=1), r


def later():
    """What stays for ever (docs/dev/start.md) is enough for a version in which nothing else is as it is now: os/boot/later.c"""
    g, new, far = base.given, "99.0.1", "99.200.0"
    half = (ROOT / "os/boot/later.bin").read_bytes()
    packed = [(random.randrange(1, 300), random.randrange(1 << 16)) for _ in range(200)]
    # what is in the storage, where it waits and where it belongs in the end, and what is there then
    parts = [(b, waits, to, b) for size, waits, to in ((0x19C00, LATER, LATER), (0x2000, 0x104200, 0x202000), (0x1E00, 0x106200, 0x108000), (0x1000, 0x10D000, 0x10D000))
             for b in [random.randbytes(size)]]
    parts.insert(2, (b"".join(struct.pack("<2H", *p) for p in packed), 0x300000, 0x300000, b"".join(struct.pack("<H", w) * 2 * n for n, w in packed)[:0x8000].ljust(0x8000, b"\0")))
    apart, there = parts[-1][0], 3 * STEP  # this one lies in another place, three further

    def made(wrong=None, half=half):
        table, body, at = b"", b"", mkupdate.FIRST + len(image.pad(half)) // SEC + 1
        for i, (stored, waits, to, contents) in enumerate(parts):
            total = 2166136261
            for word, in struct.iter_unpack("<I", contents):
                total = (total ^ word) * 16777619 & 0xFFFFFFFF
            data = image.pad(stored)
            table += struct.pack("<6I", there if stored is apart else at, len(data) // SEC, waits, to, len(contents), total ^ (i == wrong))
            if stored is not apart:
                body, at = body + data, at + len(data) // SEC
        return g.update(far, [("NOCLOAD BIN", half), ("LATER   LST", table.ljust(SEC, b"\0")), ("LATER   ALL", body)])

    for what, room in ("as it is", half), ("as large as it may be", half.ljust(0x2000, b"\xa5")):
        r = base.start({2: made(half=room), 5: apart, 7: g.update(new)})
        lost = [hex(to) for _, _, to, contents in parts if base.player.r(to, len(contents)) != contents]
        yield f"a version of another kind starts, its half of the loader {what}", r.what == "later" and not lost and not base.player.bad and (
            base.player.u.reg_read(UC_ARM_REG_R0) == base.first + 2 * STEP and r.notes == past(update=1)), r, lost, base.player.bad[:4]
    r = base.start({2: made(half=half.ljust(0x2200, b"\xa5")), 5: apart, 7: g.update(new)})
    yield "one sector more is refused, and the next one starts", r.version == new and r.told[3] == number(far) and not base.player.bad, r, base.player.bad[:4]
    page = struct.unpack_from("<I", g.image, g.image.index(b"A02OS   BIN") + 16)[0] // REAL.sectors  # one that the installed version needs, in both copies
    needed = [(REAL.table[copy + page // REAL.pages], page % REAL.pages) for copy in (0, len(REAL.table) // 2)]
    for wrong in range(len(parts)):
        r = base.start({2: made(wrong), 5: apart, 7: g.update(new)})
        yield f"its part {wrong + 1} is wrong, and it comes back: the next one starts", r.version == new and r.told[3] == number(far) and not base.player.bad, r, base.player.bad[:4]
        flash = base.holding({2: made(wrong), 5: apart})
        for at in needed:
            flash.fail.add(at)
            flash.p[at] = random.randbytes(REAL.sectors * SEC), flash.p[at][1]
        r = base.start(flash=flash)
        yield "  or if the installed one is lost, too, the original system, which finds everything as it was", r.what == "original" and not base.player.bad, r, base.player.bad[:4]


def unsettled():
    """Tables that the boot record still has to write: nobody looks for updates, and nothing is written by a look"""
    g = base.given
    there = base.holding({6: g.update("99.0.1")})
    for a in (*UNSETTLED, 0x203693):
        base.player.back(base.state, there)
        base.player.w(a, bytes([base.player.r(a, 1)[0] | 8]))
        r = base.player.start()
        yield f"a table waits to be written ({a:#x})", r.version == g.version and r.told[5] == UNSETTLED_NOW and not base.player.bad, r, base.player.bad[:4]
    base.player.back(base.state, there)
    base.player.w(0x114000, bytes([base.player.r(0x114000, 1)[0] ^ 1]))  # it would not be the function that we know
    r = base.player.start()
    yield "another boot record", r.version == g.version and r.told[5] == 257, r


def tables():
    """A table of the storage that cannot be read: the boot record may hang then, or go astray. The third time nobody looks for updates any more"""
    g, p = base.given, base.player
    both = base.holding({6: g.update("99.0.1"), 7: g.update("99.0.2")})
    p.back(base.state, both).seen.clear()
    p.start()
    known = {base.where[k] for k in base.where} | {(block, page) for block in REAL.table for page in range(REAL.pages)}
    pages, seen = sorted(p.seen - known), []
    for at in pages:
        flash, notes, ends = both.copy(p=dict(both.p), fail=both.fail | {at}), bytes(16), []
        flash.p[at] = random.randbytes(REAL.sectors * SEC), flash.p.get(at, (0, b"\xff" * 8))[1]
        for _ in range(5):
            r = base.start(flash=flash, notes=notes)
            notes = r.notes if r.what != "system" else bytes(16)  # that goes well
            ends.append(r.version or r.what or "hangs")
        seen.append((at, ends))
    yield f"{len(pages)} pages of tables, each of them unreadable: " + ", ".join(e[0] for _, e in seen), pages and all(
        e[3] == e[4] and e[4] in (g.version, "99.0.2") for _, e in seen), seen


def copies():
    """A page of the firmware that can no longer be read when the boot loader needs it. The boot record has just seen that all of them are good, or it
    would have made the first copy anew. So the second one has it"""
    g, p = base.given, base.player
    for what, there, version in (("the installed version", base.holding({}), g.version), ("an update", base.holding({6: g.update("99.0.1")}), "99.0.1")):
        p.back(base.state, there).seen.clear()
        p.start()
        first, second = there.table[:len(there.table) // 2], there.table[len(there.table) // 2:]
        pages, seen, neither = sorted(at for at in p.seen if at[0] in first), [], []
        for block, page in pages:
            spoilt = [(block, page), (second[first.index(block)], page)]
            for n, ends in (1, seen), (2, neither):
                flash = there.copy(p=dict(there.p), fail=there.fail | set(spoilt[:n]))
                for at in spoilt[:n]:
                    flash.p[at] = random.randbytes(REAL.sectors * SEC), flash.p[at][1]
                r = base.start(flash=flash)
                ends.append((r.version or r.what, *p.bad[:3]))
        yield f"{what}: each of the {len(pages)} pages of the firmware that its start reads is lost in the first copy: it starts all the same", (
            pages and set(seen) == {(version,)}), pages, seen
        yield f"{what}: they are lost in both: " + ", ".join(e[0] for e in neither), {e[1:] for e in neither} == {()} and {e[0] for e in neither} <= {
            version, version + NO_PICTURE, g.version, g.version + NO_PICTURE, "original"}, neither


def pieces(part, parts):
    """Every single piece that a start reads arrives as rubbish once, also a table that says where the next one is: it is read again, and nobody
    notices"""
    g = base.given
    both = base.holding({6: g.update("99.0.1"), 7: g.update("99.0.2")})
    for whole in False, True:
        notes, wrong = past(whole=whole), []
        base.start(flash=both, notes=notes)
        n = base.player.reads
        for i in range(1 + part, n + 1, parts):
            r = base.start(flash=both, notes=notes, trouble=lambda p: "rubbish" if p.reads == i else None)
            if (r.what, r.version, r.told[3]) != ("system", "99.0.2", 0) or base.player.bad:
                wrong.append((i, r, base.player.bad[:3]))
        yield f"each {parts}th of the {n} pieces of a start{' that reads all of the update' if whole else ''} arrives as rubbish once, from piece {1 + part} on: 99.0.2, with its picture", (
            n > (150 if whole else 60) and not wrong), n, wrong[:3]


def hangs():
    """The storage stops answering at the same piece of every start. The watchdog ends each, and there is an end to that wherever it is"""
    g = base.given
    both, most = base.holding({6: g.update("99.0.1"), 7: g.update("99.0.2")}), 0
    base.start(flash=both)
    for at in range(1, base.player.reads + 1, 11):
        seen, notes = [], bytes(16)
        while seen[-1:] in ([], ["hang"]) and len(seen) < 20:
            r = base.start(flash=both, notes=notes, trouble=lambda p: "hang" if p.reads == at else None)
            notes = r.notes
            seen.append(r.version or r.what)
        most = max(most, len(seen) - 1)
        if seen[-1] == "hang" or base.player.bad:
            yield f"it always stops at piece {at}", False, seen, base.player.bad[:3]
    yield f"it stops at the same piece of every start, each 11th of them: something runs after {most} restarts at most", 3 <= most <= 12, most


def needed(data):
    """The pages of an update that a start of every day reads, and those of the startup picture alone, without which it starts as well"""
    pages, picture = {0}, set()
    for i in range(SEC, 16 * SEC, 32):
        name, at, size = struct.unpack_from("<16sII", data, i)
        name = name.rstrip(b"\0").decode()
        if name in (*PARTS, "NOCLOAD BIN", "NOCBOOT ART"):
            (picture if name == "NOCBOOT ART" else pages).update(range(at // REAL.sectors, (at + size // SEC - 1) // REAL.sectors + 1))
    return pages, picture - pages


def trouble(rounds):
    """Pieces that arrive as rubbish, and pages that cannot be read"""
    g, own = base.given, base.given.version
    new, newer = "99.0.1", "99.0.2"
    there = {6: g.update(new), 7: g.update(newer)}
    both = base.holding(there)
    count = {}
    for i in range(rounds):
        kind, whole = ("some pieces", "a page", "pages")[i % 3], random.random() < .5
        flash, rubbish, allowed = both, None, {newer}
        if kind == "some pieces":
            chance, allowed = random.random() ** 4 * .4, {newer, new, own, "original"}
            rubbish = lambda p: "rubbish" if random.random() < chance else None
        else:  # they never can
            flash = base.holding(there)
            for _ in range(1 if kind == "a page" else random.randrange(2, 5)):
                place = random.choice((6, 7))
                page = random.randrange(len(there[place]) // (REAL.sectors * SEC))
                flash.fail.add(base.where[place, page])
                data, extra = flash.p[base.where[place, page]]
                flash.p[base.where[place, page]] = random.randbytes(len(data)), extra
                musts, picture = needed(there[place])
                if not whole and page not in musts:
                    allowed = {newer + NO_PICTURE} if place == 7 and page in picture else {newer}
                elif place == 7:
                    allowed = {new} if new in allowed or newer in allowed else {own}
                elif newer not in allowed:
                    allowed = {own}
                if kind == "pages":
                    allowed = {v + p for v in (newer, new, own) for p in ("", *([] if whole else [NO_PICTURE]))}
        r = base.start(flash=flash, trouble=rubbish, notes=past(whole=whole))
        name = r.version or r.what
        count[kind, name] = count.get((kind, name), 0) + 1
        if name.replace(NO_PICTURE, "" if kind == "some pieces" else NO_PICTURE) not in allowed or base.player.bad:
            yield f"{kind}", False, r, allowed, base.player.bad[:4]
    yield f"{rounds} starts with pieces that arrive as rubbish or cannot be read: " + ", ".join(f"{k} -> {n} {c}" for (k, n), c in sorted(count.items())), True


def heads(rounds):
    """Random contents of the places, against the rule in a few lines of Python"""
    g, limit, wrong = base.given, base.disk, 0
    half = image.pad(b"\x70\x47")
    for _ in range(rounds):
        there, found, whole = {}, [], random.random() < .5
        for place in random.sample(range(PLACES), random.randrange(PLACES + 1)):
            v = random.choice(("99.0.1", "99.0.2", "99.0.3", "99.1.0", "0.0.1", g.version, "255.255.255"))
            files = [("NOCLOAD BIN", half), ("NOCNONE BIN", random.randbytes(SEC * random.randrange(1, 100)))]
            fields, damage = {}, []
            kind = random.randrange(12)
            if kind == 0:
                fields["installed"] = random.choice((0, g.mark ^ 1 << random.randrange(32)))
            elif kind == 1:
                fields["sectors"] = random.choice((0, 1, 16, random.randrange(1 << 32), limit - base.first - place * STEP + 1))
            elif kind == 2:
                fields["version"] = random.randrange(1 << 32)
            elif kind == 3:
                fields["format"] = random.randrange(1 << 16)
            elif kind == 4:
                fields["crc"] = random.randrange(1 << 32)
            elif kind == 5:
                damage = [random.randrange(1 << 20)]
            data = bytearray(g.update(v, files, damage=damage, **fields))
            if kind == 6:
                data[random.randrange(SEC)] ^= 1 << random.randrange(8)
            elif kind == 7:
                data = bytearray(random.randbytes(len(data)))
            there[place] = bytes(data)
            length, body, number_ = len(data) // SEC, len(data) - SEC, fields.get("version", number(v))
            if kind not in (6, 7) and fields.get("installed", g.mark) == g.mark and fields.get("format", 1) == 1 and number(g.version) < number_ < 1 << 24 and (
                    16 < fields.get("sectors", length) <= limit - base.first - place * STEP):
                # its list has to be right, and the loader's half: that is the first file. And is every byte?
                found.append((number_, place, all(at % body >= 16 * SEC for at in damage), kind not in (4, 5) and fields.get("sectors", length) == length))
        r, best = base.start(there, second=True, notes=past(whole=whole)), None
        for number_, place, enough, every in sorted(found, reverse=True):
            if enough and (every or not whole):
                best = number_, place
                break
            whole = True  # where one is damaged the others are looked at more closely
        ok = not base.player.bad and (r.what == "second" and r.told[0] == base.first + best[1] * STEP if best else (r.what, r.version) == ("system", g.version))
        wrong += not ok
        if not ok and wrong < 4:
            yield "random contents", False, r, best, sorted(found), base.player.bad[:4]
    yield f"{rounds} random contents of the places: always the one that the rule names", not wrong


def programs():
    """The running system, from its first instruction on: its programs, decoders, wallpaper, languages and letters are those of the version it belongs
    to, the maker's letters those of the image"""
    g, new, p = base.given, "98.0.0", base.player
    g.body(new, runs=True)
    there = {6: g.update(new)}
    p.open, p.close, nocturne.Running, nocturne.version = lambda _: True, lambda: None, lambda: p, lambda: version  # as if it were plugged in
    for version, how in ((new, {}), (g.version, {"ladder": NEXT})):
        r = base.start(there, **how)
        ended = p.run(SYSTEM, {p.syms["main"] & ~1: "main"})
        p.moved = True
        state = p("nand_init")
        p("load_begins")
        yield f"{version} starts, and finds the storage", (r.version, ended, state) == (version, "main", 0) and p.r(TOLD, 24) == struct.pack("<6I", *r.told), r, ended, state
        at, end = p.syms["__fifth_start"], p.syms["__fifth_end"]
        yield "it has read the fifth part of the system, its own one", p.r(at, end - at) == g.files[version][FIFTH][:end - at] and p.r(NOTES, 16) == r.notes
        name, to = p.syms["codec_mem"], 0x10F600  # nothing of a song is in the first one now, and the wallpaper is in the other
        wrong, n = [], 0
        for part, body in g.files[version].items():
            if part[:3] != "NOC" or part in (*PARTS, *PIECES, "NOCBOOT ART", "NOCLOAD BIN"):
                continue
            n += 1
            p.w(name, part.encode() + b"\0")
            if p("load", name, to, 0x5000) != len(body) or p.r(to, len(body)) != body:
                wrong.append(part)
        yield f"and {n} programs, decoders and pictures of its own", n > 20 and not wrong, wrong
        wrong = []
        for part, body in [(part, g.files[version][part]) for part in PIECES] + [("UNICODE FON", 0)]:
            p.w(name, part.encode() + b"\0")
            begins = p("image_file", name, 0 if body else 0x10000 * 33)
            if not body:  # the maker's: of these there is one with all letters, and it is in the image
                body = next(b for n, _, b in image.parse(g.image) if n == part and len(b) == 0x10000 * 33)
            for at in (0, 509, len(body) // 2, len(body) - 100):
                p.w(to, bytes(100))
                if p("image_read", begins + at, to, 100) != 1 or p.r(to, 100) != body[at:at + 100]:
                    wrong.append((part, at))
        for part in b"NOCNOTHING", b"MAKERSOWN  ":  # neither in the one nor in the other
            p.w(name, part + b"\0")
            wrong += [part] if p("image_file", name, 0) else []
        yield "its own texts in other languages, its own letters, and the maker's from the image", not wrong, wrong
        said, line, wrong = g.files[version]["NOCSAID TXT"], p.syms["title_line"] & ~1, []
        if line not in p.stops:  # what draws the message
            p.stops[line] = 0
            p.u.ctl_remove_cache(line, line + 16)
            p.u.hook_add(UC_HOOK_CODE, p.stub, begin=line, end=line)
        texts = [m for m in re.finditer(rb"[^\0]+", (ROOT / "os/parts/said.bin").read_bytes())]
        for m in texts:
            p("show_toast", m.start())
            if p.r(p.syms["toast"], len(m[0]) + 1) != m[0] + b"\0":
                wrong.append((m, p.r(p.syms["toast"], 40)))
        yield f"and its {len(texts)} short messages", len(texts) > 9 and said and not wrong, wrong
        wall, first = g.files[version]["NOCWALL ART"], p.r32(p.syms["load_wall"])
        p.w(to, bytes(len(wall)))
        ok = all(p("load_sectors", first + n, 1, to + n * SEC) == 0 for n in range(len(wall) // SEC)) and p.r(to, len(wall)) == wall
        yield "and its wallpaper row by row, as while covers are made", ok
        turns, pages, fill = [], [], p.syms["player_fill"] & ~1
        p.u.ctl_remove_cache(fill, fill + 16)
        hook = p.u.hook_add(UC_HOOK_CODE, lambda *_: turns.append(p.reads), begin=fill, end=fill)
        for first in range(30, 30 + REAL.sectors):  # four sectors more than a page has: where three of these begin that is parts of three pages, else of two
            turns[:], before = [], p.reads
            right = p("load_sectors", first, REAL.sectors + 4, to) == 0 and turns[0] == before and turns == sorted(set(turns))
            pages.append(len(turns) * right)
        p.u.hook_del(hook)
        yield "a song may read on before each page of them", sorted(pages) == [2] * (REAL.sectors - 3) + [3] * 3, pages
        p.w(to, bytes(1024))
        ok = p("nand_system", 1, 2, to) == 0 and p.r(to, 1024) == g.image[SEC:3 * SEC]
        yield "and the letters' list in the image", ok
        ok = all(p("nand_mapped", sector, 1, to, 1) == -1 for sector in (0, base.first - 1, 0x7FFFFFFF, 0xFFFFFFFF))
        yield "and what is not in the map is refused", ok
        said, asked = player.started(p), nocturne.status(nocturne.RUNNING)
        yield f"which player.py tells ({said}), and nocturne status ({asked})", asked == "plugged in, running Nocturne " + version + (
            f", an update that was copied onto it. Installed is {g.version}" if version == new else "") and said == (
            f"an update, from sector {base.first + 6 * STEP} on; installed is {g.version}; 8 places looked at for updates" if version == new else
            f"the installed version {g.version}; nobody looked for updates, as a button was held or the installed version asked for"), said, asked


def fifth():
    """The fifth part of the system is read by the running system, before all that it loads later and that cannot do without (load_begins() in os/src/load.c). The
    loader does not look at it on any day. So if it is damaged the start has to fail in a way that the loader understands"""
    g, new, p = base.given, "98.0.0", base.player
    g.body(new, runs=True)
    own, body, at, restart, left = g.version, g.body(new), p.syms["__fifth_start"], p.syms["power_restart"] & ~1, []
    size = p.syms["__fifth_end"] - at

    def restarts(u, *_):
        left.append("restarts")
        u.reg_write(UC_ARM_REG_PC, BACK | 1)

    p.u.ctl_remove_cache(restart, restart + 16)
    hook = p.u.hook_add(UC_HOOK_CODE, restarts, begin=restart, end=restart)

    def starts(n, flash, trouble=None, usb=False):
        """one after the other, each up to the end of load_begins(). trouble: while that reads in the first one. usb: nand.c has found nothing, as when a computer
        has sent the system, which then lies there alone"""
        seen, notes = [], bytes(16)
        for i in range(n):
            r = base.start(flash=flash, notes=notes)
            if r.what != "system":
                seen.append(r.what)
                break
            left.clear()
            p.run(SYSTEM, {p.syms["main"] & ~1: "main"})
            p.moved = True
            if not usb and p("nand_init"):
                seen.append("no storage")
            p.w(at, bytes(size))
            p.trouble = None if i else trouble
            p("load_begins")
            p.trouble, notes = None, p.r(NOTES, 16)
            there = p.r(at, size) == g.files[r.version][FIFTH][:size]
            seen.append(f"{r.version} {left[0] if left else 'goes on' if there else 'does without it'}")
        return seen

    def damaged(flash):
        """that of the installed version, in both copies of the image"""
        found = [at for at, (data, _) in flash.p.items() if at[0] in flash.table and g.files[own][FIFTH][:SEC] in data]
        assert len(found) == 2, found
        for at in found:
            data, more = flash.p[at]
            i = data.index(g.files[own][FIFTH][:SEC]) + random.randrange(size)
            flash.p[at] = data[:i] + bytes([data[i] ^ 1 << random.randrange(8)]) + data[i + 1:], more
        return flash

    there = body.index(g.files[new][FIFTH][:SEC])
    good, bad = g.update(new), g.update(new, damage=[there + random.randrange(size)])
    got = starts(3, base.holding({6: good}))
    yield "an update with its fifth part", got == [f"{new} goes on"] * 3, got
    got = starts(4, base.holding({6: bad}))
    yield "it is damaged: one start that fails, then the loader reads all of it, and the installed version starts", got == [f"{new} restarts", *[f"{own} goes on"] * 3], got
    got = starts(3, base.holding({6: bad, 7: g.update("97.0.0")}))
    yield "or an older update, if there is one", got[0] == f"{new} restarts" and got[1].startswith("97.0.0"), got
    got = starts(5, damaged(base.holding({})))
    yield "that of the installed version is damaged: three starts that fail, then the original system", got == [f"{own} restarts"] * 3 + ["original"], got
    got = starts(3, damaged(base.holding({6: good})))
    yield "and an update does not need it", got == [f"{new} goes on"] * 3, got
    got = starts(2, base.holding({}), usb=True)
    yield "started over USB there is none, as there is nothing else to be loaded: the system goes on", got == [f"{own} does without it"] * 2, got
    p.w(p.syms["codec_mem"], b"NOCPHOTOAPP\0")
    yield "..and loads nothing", p("load", p.syms["codec_mem"], 0x10F600, 0x2A00) == 0

    # Each page that load_begins() needs cannot be read so many times in a row, and then it can. Of the image there is a second copy
    for name, flash, wanted in ("an update", base.holding({6: good}), {"goes on", "restarts"}), ("the installed version", base.holding({}), {"goes on"}):
        pages, seen = set(), Counter()
        starts(1, flash, lambda q: pages.add(divmod(q.has, q.f.ppb)))
        for page in pages:
            for n in 1, 2, 4, 8, 16, 32, 64, 999:
                got = starts(2, flash.copy(gives={page: [n, None, None]}))
                seen[got[0].split(" ", 1)[1]] += 1
                wanted = wanted if n < 999 or len(wanted) == 1 else {*wanted, "the next one restarts"}
                if not got[1].endswith("goes on"):
                    seen["the next one " + got[1].split(" ", 1)[1]] += 1
        yield f"{name}: one of {len(pages)} pages cannot be read for a while: {dict(seen)}", len(pages) > 0 and set(seen) == wanted, seen
    p.u.hook_del(hook)


def on(flash):
    """switched on: the player at the first instruction of the boot loader, and how that ends"""
    p = Player(flash, base.given).switch_on()
    state = p.save()
    r = p.start()
    return p.back(state), r


def whole_life():
    """With a real start of the boot record each time, and written by its own functions: updates one after the other, on a disk that is formatted
    and filled with songs in between"""
    g, n, flash = base.given, REAL.sectors * SEC, base.new()

    def disk():
        """much at its beginning, as formatting does, and songs here and there: blocks have to be emptied for that"""
        for _ in range(60):
            put(p, base.disk + random.randrange(4000), random.randbytes(n * random.randrange(1, 4)))
        emptied = flash.erases
        while flash.erases < emptied + 2:
            put(p, base.disk + random.randrange(1 << 20), random.randbytes(n))

    p, r = on(flash)
    yield "a player that has never seen an update", r.version == g.version and r.told[5] == PLACES and not p.bad, r
    a, b = base.first + 6 * STEP, base.first + 7 * STEP
    put(p, a, g.update("99.0.1"))
    p, r = on(flash)
    yield "its first one", r.version == "99.0.1" and r.told[0] == a, r
    disk()
    p, r = on(flash)
    yield "it is still whole when the disk has been formatted and filled", r.version == "99.0.1", r
    put(p, b, g.update("99.0.2"))
    p, r = on(flash)
    yield "an update from the update, in the other place", r.version == "99.0.2" and r.told[0] == b, r
    put(p, a, bytes(SEC))
    put(p, a, g.update("99.0.3"))
    disk()
    p, r = on(flash)
    yield "the next one, over the oldest", r.version == "99.0.3" and r.told[0] == a, r
    put(p, a, bytes(SEC))
    p, r = on(flash)
    yield "going back is a head less", r.version == "99.0.2" and not flash.wrong, r, flash.wrong[:3]


def installation():
    """An installation over USB on top of an update: another image, and the boot record renews the second copy of it at the next start"""
    g, n, flash, b = base.given, REAL.sectors * SEC, base.new(), base.first + 7 * STEP
    p, r = on(flash)
    put(p, b, g.update("99.0.1"))
    files = image.parse(g.image)
    other = image.build(g.image[:SEC], [[name, e, body if name != image.OURS else body[:-1] + b"\1"] for name, e, body in files])
    blocks = p.r16(IMAGE_BLOCKS, 8)
    for i in range(0, len(other), n):
        at = blocks[i // n // REAL.pages], i // n % REAL.pages
        flash.p[at] = other[i:i + n].ljust(n, b"\xff"), flash.p[at][1]
    for block in blocks[4:]:
        flash.empty(block)
    p, r = on(flash)
    yield "after an installation the boot record has a table to write", r.version == g.version and r.told[5] == UNSETTLED_NOW, r
    p, r = on(flash)
    yield "with the next start it is in order, and the update is void", r.version == g.version and r.told[5] == PLACES and r.told[0] == 0, r
    put(p, b, g.update("99.0.1", installed=struct.unpack_from("<I", other, 0x10)[0]))
    p, r = on(flash)
    yield "until it is there for the new installation", r.version == "99.0.1" and r.told[0] == b, r


def other_chips(which):
    """The same player with other flash chips, whose pages and blocks have other sizes: the loader takes all of that from the boot record"""
    g, shape = base.given, OTHERS[which]
    flash = factory(g.image, shape)
    p, r = on(flash)
    first, disk = p.r32(FIRST_OF_ALL), p.r32(DISK) >> 9
    places = min(PLACES, -(-(disk - first) // STEP))
    name = f"{shape.chips} chips with pages of {shape.sectors // 2} KB and blocks of {shape.pages * shape.sectors // 2048} MB"
    yield f"{name}: the installed version starts, and {places} places are looked at", first == len(shape.table) * shape.pages * shape.sectors and (
        r.version, r.told[5]) == (g.version, places) and places > 1 and not p.bad, r, first, disk, p.bad[:3]
    at = first + (places - 1) * STEP
    put(p, at, g.update("99.0.1"))
    p, r = on(flash)
    yield "  an update in the last of them", (r.version, r.told[0]) == ("99.0.1", at) and not p.bad, r, p.bad[:3]
    put(p, first, g.update("99.0.2"))
    p, r = on(flash)
    yield "  a newer one in the first", (r.version, r.told[0]) == ("99.0.2", first) and not p.bad and not flash.wrong, r, p.bad[:3], flash.wrong[:3]


def job(what):
    name, args, seed = what
    random.seed(seed)
    results = []
    try:
        for text, ok, *more in globals()[name](*args):
            results.append((str(text), bool(ok), [str(m)[:600] for m in more]))
    except (SystemExit, Exception) as e:  # it would be waited for without an end
        results.append((f"{name} came to an end after {len(results)} checks", False, [repr(e)]))
    return results


def main():
    global base
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original", type=Path)
    ap.add_argument("bootrecord", type=Path)
    ap.add_argument("--rounds", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    given = Given(a.original, a.bootrecord)
    data = mkupdate.make(given.version, ["One", "Two"])
    check("the tool's file can be read again", mkupdate.parse(data)[:2] == (given.version, ["One", "Two"]) and len(mkupdate.parse(data)[2]) == len(mkupdate.FILES))
    base = Base(given)
    check("the boot record finds the image and its tables", (base.first, base.disk) == (131072, 163840) and not base.player.bad, base.first, base.disk)
    jobs = [("whole_life", ()), ("installation", ()), ("other_chips", (0,)), ("other_chips", (1,)), ("series", ()), ("versions", ()), ("later", ()), ("buttons", ()), ("programs", ()), ("fifth", ()), ("unsettled", ()), ("copies", ()), ("tables", ()), ("hangs", ())]
    jobs += [("pieces", (i, 4)) for i in range(4)] + [("trouble", (a.rounds // 8,))] * 4 + [("heads", (a.rounds // 2,))] * 4
    with multiprocessing.get_context("fork").Pool(int(os.environ.get("JOBS", 4))) as pool:
        for results in pool.imap(job, [(*j, a.seed * 1000 + i) for i, j in enumerate(jobs)]):
            for text, ok, more in results:
                check(text, ok, *more)
    print("all passed" if not failed else f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
