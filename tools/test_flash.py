#!/usr/bin/env python3
"""Rehearses permanent installation against a simulated player: interruptions at every step, bad reads, bad writes.

  test_flash.py [--parts FOLDER] [--rounds N] [--seed N] [--own N] [--part 2/3]

Uses a small made-up firmware; with --parts (the folder made by 'nocturne install') also the real one. The
simulated storage behaves like the maker's driver: writing the first sector also spoils the second copy, the first request for a block
empties the rest of it, and finishing a damaged firmware erases the boot records. Its boot program starts only a system of the size that it
was made for. The player takes the first copy of that program if the sum of that is right, else the second. If something else than a boot
program is in there, it never starts again. --own 1: Nocturne has a program of its own in there (made up; more about that in
test_startup.py), 0: it has none.

What is tried at every step takes long: with --part several computers share it. Without --parts the longest checks only try every fourth or eighth
step, and with the next seed the next ones."""
import argparse
import errno
import functools
import hashlib
import itertools
import multiprocessing
import os
import random
import re
import shutil
import signal
import struct
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash
import bootlogo
import clock
import copies
import image
import kept
import mend
import nocturne
import parts
import screen
import usb

RAM, RAM_SIZE = 0x100000, 0x38000
BLOCK = 4 * 16384  # 8 MB on a player: with the first request for a block the driver takes an empty one, and what was there cannot be read any more
FREE = 0x134000, 0x137C00  # the only memory that is ours while the storage driver is loaded
ERASED = b"\xff"
LOGO, LOGO2 = (random.Random(i).randbytes(bootlogo.PICTURE) for i in (8, 9))
ALL_COLOURS = bootlogo.startup()
CALLS, ROOM = slice(0x100, 0x104), slice(0x9000, 0x9400)  # in the boot program: where it calls that one, and the place for it
QUIET, bootlogo.KIND = 9, ROOM.start + 4  # the version of the one that leaves the picture to the maker's, and where such a program says so


def summed(d):
    struct.pack_into("<H", d, 0, 0)
    struct.pack_into("<H", d, 0, (sum(struct.unpack("<%dH" % (bootlogo.PROGRAM // 2), d[:bootlogo.PROGRAM])) + 0x1234) & 0xFFFF)
    return bytes(d)


def boot_program(sectors, code=7, own=bytes(64)):
    """A made-up one that starts a system of that size. own: what is noted there for the single player"""
    d = bytearray(random.Random(code).randbytes(bootlogo.PROGRAM))
    d[:12], d[0xC0:0x100] = struct.pack("<4HI", 0, 0xACCD, 0xB800 // 512, 173, sectors), own
    d[CALLS], d[ROOM] = b"call", bytes(ROOM.stop - ROOM.start)
    return summed(d)


@functools.lru_cache(200)
def put_in(d, version):
    """This boot program or record with that version of Nocturne's own program in it. 0: without one"""
    d = bytearray(d)
    d[CALLS], d[ROOM] = (b"NOC%d" % version, random.Random(version).randbytes(0x400)) if version else (b"call", bytes(0x400))
    if version:
        struct.pack_into("<I", d, bootlogo.KIND, version | (version == QUIET) << 31)
    return summed(d)


@functools.lru_cache(400)
def fits(d):
    """All that the player asks for before it takes a copy of the boot program"""
    return summed(bytearray(d[:bootlogo.PROGRAM]))[:2] == d[:2]


def own_program(version, picture=ALL_COLOURS, released=True):
    """From now on Nocturne has that version of a program of its own, as tools/bootlogo.py describes it (0: none), and this picture for it.
    released: every player gets it"""
    global OWN
    OWN, bootlogo.startup, bootlogo.RELEASED = version, lambda: picture, version > 0 and released
    bootlogo.starts.cache_clear()
    bootlogo.patched = lambda d, file: put_in(bytes(d), QUIET if file == bootlogo.NETS["quiet"] else version)
    bootlogo.bare = lambda d: put_in(bytes(d), 0) if version and d[CALLS].startswith(b"NOC") else d


def version_of(d, programs):
    """The version of Nocturne's own program in this copy, on a player that came with these programs. 0: the maker's alone, None: it is not
    complete"""
    return next((v for v in (0, 1, 2, 3, QUIET) if any(put_in(x, v) == d[:bootlogo.PROGRAM] for x in programs.values())), None)


def cached(module, *names):
    """The same things are asked for all the time"""
    for name in names:
        setattr(module, name, functools.lru_cache(400)(getattr(module, name)))


cached(bootlogo, "picture", "ours", "starts")
cached(screen, "load")
cached(nocturne, "damaged")
own_program(int(bootlogo.RELEASED))
bootlogo.KNOWN, bootlogo.MAKERS = bootlogo.fingerprint(boot_program(1)), hashlib.sha256(LOGO).hexdigest()
OURS = bootlogo.picture()
VIOLET = bootlogo.picture(2)[2:] + bytes(2)  # stands for one of an earlier version: the colours of today, but not the same picture
PANEL, READER, LOOKER = ((screen.ROOT / "os/boot" / f).read_bytes() for f in ("panel.bin", "page.bin", "mend.bin"))
image.sum32 = functools.lru_cache(20000)(image.sum32)  # the same contents are summed over and over


class Cut(BaseException):
    """The computer stops in the middle."""


@functools.lru_cache(None)
def places(chip):
    """Where everything is in a chip of a made-up storage: the blocks of the system, those of the disk, [(number, block)] of the disk's logs, and
    the empty ones"""
    rng, first, system, size = random.Random(f"storage {chip}"), *((10, 0, 2000) if chip else (16, 8, 1984))  # the tables are before the first one
    blocks = rng.sample(range(first, 2048), 2048 - first)
    rest = blocks[system + size:]
    return blocks[:system], blocks[system:system + size], list(zip(rng.sample(range(size), 5), rest)), rest[5:]


class Storage:
    """The tables of a made-up storage, and what its blocks say of themselves: docs/dev/mend.md. When the player starts, or the maker's driver that
    can write, a log of the disk without room for one more page and its table is ended. Then 8 MB of songs are lost, and the map goes on
    naming a block that is empty. From the first request to write the system until the finishing command the list and the list of the system's
    blocks say that they are being changed. The next start makes all tables anew then, and loses nothing with that."""
    DATA, DIRECTORY, IMAGE, MAP, LIST, LOG = 4, 9, 10, 11, 12, 13
    NO, EMPTY = 0xFFFF, (1, (0xFFFF,) * 4, b"")

    def __init__(self, chips=1):
        self.chips, self.last, self.gone = chips, {}, set()  # last: {(chip, place in the list): (last page, whether that is its table)}
        self.lost = []  # for each such log: who ended it, "player" or "driver"
        self.changing, self.renewed = False, []  # who has made the tables anew
        self.begun = False  # there is something in a block that the list calls empty: the power went away before the list was changed
        self.stands = False  # the driver that can only read never comes to its end, whatever that is about, until something else has put it in order
        self.fails = 0  # why the chips do not answer: os/boot/mend.c
        self.repaired, self.hopeless = 0, False  # so many things that a repair from the computer has put in order; that nothing can
        self.misread = 0  # to so many repairs all looks fine: a page that can only be read now and then
        self.tables = {}

    def fill(self, chip, place, last, table=False):
        """The log at this place in the list is written up to this page"""
        self.last[chip, place] = last, table
        self.tables = {}

    def full(self):
        return {at for at, (last, table) in self.last.items() if last == 511 or last == 510 and not table}

    def put_in_order(self, who):
        """What the start of a program of the maker's does, if it can write"""
        if self.changing:  # a block that no table names any more is emptied then
            self.renewed.append(who)
            self.lost += [who] * len(self.gone)
            self.gone.clear()
        else:
            self.lost += [who] * len(self.full())
            self.gone |= self.full()
        for at in self.full():
            del self.last[at]
        self.begun, self.stands, self.tables = False, False, {}
        self.change(False)

    def repair(self, kit, session, _):
        """In the place of mend.repair(): that one is tried in tools/test_remedy.py. Here one thing after the other gets in order, and it can break off before
        and after each. What an earlier start has left out of all tables is there again"""
        chips = mend.Chips(session, kit)
        while True:
            chips.pages(0, 5 * 512, 1, 1, 0)
            if self.hopeless:
                raise flash.Unfit(mend.NO_HELP, tables=["nothing helps"])
            if self.misread:
                self.misread -= 1
                return
            if self.full():
                del self.last[min(self.full())]
            elif self.gone:
                self.gone.remove(min(self.gone))
            elif self.begun or self.stands or self.changing:
                self.begun = self.stands = self.changing = False
            else:
                return
            self.repaired, self.tables = self.repaired + 1, {}

    def change(self, now):
        if now != self.changing:
            self.changing, self.tables = now, {}

    def state(self):
        return dict(self.last), set(self.gone), len(self.lost), self.begun, self.changing

    def made(self, chip):
        """{(block, page): (what it says of itself, its first kilobyte)} of the tables"""
        system, disk, logs, empty = places(chip)
        first, out = 0 if chip else 5, {}
        numbers = [self.NO] * 64 + [self.NO] * 80 + [0] * 368
        there = [(i, log) for i, log in enumerate(logs) if (chip, i) not in self.gone]
        for i, (number, block) in there:
            numbers[4 * i:4 * i + 4] = number, block, self.NO, 0
        spare = empty + [disk[logs[i][0]] for c, i in sorted(self.gone) if c == chip]
        numbers[64:64 + len(spare)], numbers[104:104 + len(spare)] = spare, [1] * len(spare)

        def table(block, kind, numbers, count=0, part=0, pages=1):
            data = struct.pack("<512H", *numbers, *[self.NO] * (512 - len(numbers)))
            says = (kind << 4 | chip) << 8 | 255, sum(struct.unpack("<512H", data)) & 0xFFFF, (count & 255) << 8 | part, 0
            for page in range(pages):  # those before the last one are older, and every other one says that a new one comes
                out[block, page] = says, data if page == pages - 1 else bytes(1024)
        parts = [disk[i:i + 256] for i in range(0, len(disk), 256)]
        blocks = range(first + 2, first + 2 + bool(system) + len(parts))
        table(first, self.DIRECTORY, blocks, len(blocks), pages=3)
        changing = self.changing and not chip
        table(first + 1, self.LIST, numbers, pages=9 + changing)
        if system:
            table(blocks[0], self.IMAGE, system, len(system), pages=1 + changing)
        for i, (block, part) in enumerate(zip(blocks[bool(system):], parts)):
            table(block, self.MAP, part, len(part), i)
            if i == len(parts) - 1:
                (kind, *more), data = out[block, 0]
                out[block, 0] = (kind | 0x800, *more), data
        return out

    def says(self, chip, block, page):
        """(state, eight extra bytes, data)"""
        if chip not in self.tables:
            system, disk, logs, empty = places(chip)
            now = {b: (0x40 | chip, i, 0, 511) for i, b in enumerate(system)}
            now.update({b: (0x48 | chip, i, 0, 511) for i, b in enumerate(disk)})
            for i, (number, b) in enumerate(logs):
                if (chip, i) in self.gone:
                    del now[disk[number]]
                last, table = self.last.get((chip, i), (300, False))
                now[b] = 0x48 | chip, number, 0x1000, last - table
                if table:
                    now[b] += (last,)
            if self.begun and not chip:
                now[empty[0]] = 0x48, 0, 0, 3
            self.tables[chip] = self.made(chip), now
        assert chip or block > 2, "the boot program is written in another way"
        tables, now = self.tables[chip]
        if (block, page) in tables:
            return 0, *tables[block, page]
        kind, number, age, last, *table = now.get(block, (0x88 if block < 5 and not chip else 0, 0, 0, -1))
        if page > last:
            if table != [page]:
                return self.EMPTY
            data = struct.pack("<512H", *range(page), *[self.NO] * (512 - page))
            return 0, ((self.LOG << 4 | kind & 15) << 8 | 255, sum(struct.unpack("<512H", data)) & 0xFFFF, 0, 0), data
        return 0, (kind << 8 | 255, number, age | page, 7), b""

    def look(self, order):
        """What os/boot/mend.c answers"""
        what, chip, row, step, count, size = struct.unpack("<6I", order[:24])
        assert what == mend.LOOK and chip < self.chips and order[24 + chip] == (12, *KIT["read.bin"][mend.WIRES])[chip]
        out = [b"MEND", struct.pack("<3I", self.fails, 0 if self.fails else count, row + (count - 1) * step)]
        for at in range(row, row + count * step, step) if not self.fails else ():
            state, beside, data = self.says(chip, at // 512, at % 512)
            out += mend.SEEN.pack(state, 0, 0, 0, *beside), data[:1024 * size].ljust(1024 * size, b"\0" if data or not state else ERASED)
        return b"".join(out)

    def shape(self):
        """What the maker's driver notes down of the chips"""
        b = bytearray(mend.SHAPE[1])
        b[8], b[11] = self.chips, 32
        struct.pack_into("<H", b, 14, 8)
        struct.pack_into("<H", b, 22, 512)
        struct.pack_into("<H", b, 26, 2048)
        return bytes(b)


class Player:
    def __init__(self, firmware, rng, program=None):
        self.main, self.second, self.sectors = bytearray(firmware), bytearray(firmware), len(firmware) // 512
        self.rng, self.boot_records, self.state, self.back, self.number = rng, True, "normal", 0, 1
        self.driver, self.ops, self.cut, self.how = None, 0, None, None
        self.storage, self.looks, self.look_hangs = Storage(), 0, []  # so many orders of the look at its tables; those that never end
        self.bad_reads = self.bad_writes = 0
        self.reads, self.mixed = 0, ()  # requests to read the system; at these two sectors change places, which no sum of a file shows
        self.model, self.chip_id, self.mark = 0x3051, parts.CHIP, False
        self.now, self.answer, self.error, self.first_write = 0.0, b"", False, None
        self.finished, self.obeys = 0, True
        self.count, self.allowed, self.busy, self.cable = 1, True, False, True
        self.lost = False  # until it is opened again
        self.starts, self.stuck, self.clean = 0, 0, False
        self.guard = 1  # the watchdog: 0 = off, 1 = as the ROM leaves it, 2 = as the installer wants it
        self.hangs, self.ends_it = [], "timer"  # at which calls of the maker's programs (1, 2, ...); timer, watchdog or person
        self.asked_to_write = False  # a request to write the system has gone out, whether it arrived or not
        self.slow, self.alarms = 0, []  # seconds that a driver needs to start, until one that can write has put the storage in order; class Alarm
        self.patience = 0  # for so long the computer waits for an answer to this command
        self.deaf = False  # until USB is reset
        self.shows = True  # Nocturne while it runs: not before version 0.9
        self.minds, self.loses = False, 0  # somebody there says no; how often the cable comes off just after the request
        self.beat, self.wish, self.told, self.asked, self.late = 1, 0, 0, 0.0, 0.0  # os/src/usbdev.h; how late its state is renewed
        self.order, self.areas = bytes(rng.sample(range(40), 11)), {}
        for b in sorted(rng.sample(range(1, 30), 2)):
            self.areas[b] = None
        self.programs = dict.fromkeys(self.areas, program or boot_program(self.sectors, own=rng.randbytes(64)))
        self.ran, self.dislikes, self.noise = {0}, (0, ""), False  # versions of Nocturne's own program that have started a system here;
        # the one that does not work here, and how that ends (dark, recovery); the maker's program has got a picture that it cannot show
        self.hang_logo(LOGO)
        self.never_starts, self.area_writes, self.logo_fails, self.ram = False, 0, 0, bytearray(RAM_SIZE)
        self.unreadable = []  # copies that are different at every reading, until they are written
        self.misread = set()  # those of which a reading went wrong since the player started
        self.changes_places = 0  # these two bytes of a boot program and the four behind them do so whenever it is written: the sum stays right
        self.keeps = None  # only so many copies of it can still be written, after that they stay as they are
        self.pictures, self.screen_breaks = 0, 0  # it breaks at that picture after each start
        self.seen = set()  # what the display begins with
        self.registers, self.went = {}, 0  # of its clock, and since when that goes
        self.at_write = 0  # the trouble (how) comes at that request to write the system: 1 is the first
        self.drives = ""  # those that it shows: "mounted" by the computer, or also "in use" there

    def hang_logo(self, *pictures):
        """One for both copies of the boot program, or one for each"""
        for (b, program), logo in zip(self.programs.items(), pictures * 2):
            d = (program + logo + bootlogo.BEHIND + bytes(1000)).ljust(11 * 8192, b"\0")
            self.areas[b] = [d[i:i + 8192] for i in range(0, 11 * 8192, 8192)]

    # ---- power
    def valid(self, copy):
        try:
            image.parse(bytes(copy))
            return len(copy) == self.sectors * 512
        except (image.Bad, struct.error):
            return False

    def start(self, mark=False):
        notes = self.ram[flash.HELD[0] - RAM:]  # they are still there after a restart
        count = self.ram[flash.COUNT - RAM:flash.COUNT - RAM + 8]
        self.ram, self.last = bytearray(b"\xee") * (flash.HELD[0] - RAM) + notes, (0, 0)  # what was last written: address and size
        self.ram[flash.COUNT - RAM:flash.COUNT - RAM + 8] = count
        self.driver, self.error, self.back, self.clean = None, False, self.now + self.rng.choice((0, .03, .8, 2)), False
        self.misread = set()
        self.number += 1
        self.shows, self.wish, self.told = self.shows or self.finished > 0, 0, 0
        self.lit, self.hung, self.guard, self.no_drawing, self.switched_on = 0, False, 1, False, False
        took = next((b for b in self.areas if fits(self.area(b))), None)
        version = took and self.version_in(took)
        if version is None:
            self.never_starts = True
        elif version not in (0, QUIET):  # only Nocturne's final one notes there how many starts came to nothing: none, twice (os/boot/net.c)
            self.ram[flash.COUNT - RAM:flash.COUNT - RAM + 8] = struct.pack("<2I", 0, 0xFFFFFFFF)
        if not self.boot_records or self.never_starts:
            self.state = "dark" if took else "recovery"
            return
        # the picture is always that of the first copy. For the program in the second one store_area() sees to it
        self.noise |= took == min(self.areas) and self.whole(took) and not self.can_show(version, self.area(took))
        if version and version == self.dislikes[0]:
            self.state = self.dislikes[1]
            return
        if mark:
            self.state = "recovery"
            return
        self.storage.put_in_order("player")  # also if it has no system to start
        self.state = self.system()
        if self.state != "recovery":
            good = self.main if self.valid(self.main) else self.second
            self.main, self.second = bytearray(good), bytearray(good)
            self.ran.add(version)

    def system(self):
        """What it starts of all that is there"""
        good = next((copy for copy in (self.main, self.second) if self.valid(copy)), None)
        return "recovery" if good is None else "nocturne" if b"A02OS   BIN" in good[0x200:0x2000] else "normal"

    def play_held(self):
        """Somebody has held Play until the player restarted, and then on: that leads to USB recovery whatever else is wrong."""
        self.dislikes, was = (0, ""), self.dislikes
        self.start(mark=True)
        self.dislikes = was

    def area(self, b):
        return b"".join(self.areas[b])[:bootlogo.SECS * 512]

    def version_in(self, b):
        return version_of(self.area(b), self.programs)

    @staticmethod
    def can_show(version, d):
        """The program of this version shows the picture in `d`."""
        return (version not in (0, QUIET)) == bootlogo.shown(d).startswith(bootlogo.PACKED)

    def starts_from(self, b):
        return self.version_in(b) is not None

    def whole(self, b):
        return self.area(b)[bootlogo.PROGRAM + bootlogo.PICTURE:].startswith(bootlogo.BEHIND)

    def logos(self):
        return [bootlogo.shown(self.area(b)) for b in self.areas]

    def theme(self):
        """The colours that are chosen on it"""
        return kept.theme([self.registers.get(a, 0) for a in kept.REGISTERS])

    def plain(self):
        """Nocturne's startup picture for the maker's program, in these colours"""
        return bootlogo.picture(self.theme())

    def nocturnes(self, version=None):
        """Both copies of its boot program are as Nocturne wants them: with this version of its own program (None: the present one)
        and the picture for that"""
        version = OWN if version is None else version
        return [self.version_in(b) for b in self.areas] == [version] * 2 and self.logos() == [bootlogo.startup() if version else self.plain()] * 2

    def makers(self, logo=None):
        """They are as they were when the player came, with this startup picture"""
        return all(self.area(b).startswith(d) for b, d in self.programs.items()) and self.logos() == [logo or LOGO] * 2

    def store_area(self, block, sec, data, power_lost=False):
        others = [b for b in self.areas if b != block]
        assert len(others) == 1 and self.starts_from(others[0]), "the other copy would not start"
        assert sec or self.version_in(others[0]) in self.ran or not self.starts_from(block), "the program in the other copy has never run"
        self.area_writes += 1
        self.sent = self.sent + data if sec else data
        if len(self.sent) == 176 * 512:  # all of it was sent, however much is kept. The start takes the picture from the first copy in any case
            h, k = struct.unpack_from("<HH", self.sent)
            d = struct.pack("<H", (h + 2 * k) & 0xFFFF) + self.sent[2:]
            if block != min(self.areas) or fits(d):
                version = version_of(d, self.programs)
            else:  # the start takes the other program then, and nobody can know which picture is for that if it cannot be read
                version = None if others[0] in self.misread else self.version_in(others[0])
            assert version is None or self.can_show(version, d), "the program that starts then cannot show this picture"
        if self.keeps is not None:
            self.keeps -= not sec
            if self.keeps < 0:
                return
        self.unreadable = [b for b in self.unreadable if b != block]
        x, at = bytearray(data), self.changes_places - sec * 512
        if self.changes_places and 0 <= at < len(x):
            x[at:at + 2], x[at + 4:at + 6] = x[at + 4:at + 6], x[at:at + 2]
        if not sec:
            h, k = struct.unpack_from("<HH", x)
            struct.pack_into("<H", x, 0, (h + 2 * k) & 0xFFFF)
            self.areas[block] = [ERASED * 8192] * 11
        if power_lost:
            x = x[:self.rng.randrange(len(x) + 1)]
        if self.logo_fails and self.rng.random() < self.logo_fails and x:
            i = self.rng.randrange(len(x))
            x[i] = x[i] & x[i] - 1 if x[i] else 1  # one bit goes, so that two of these do not leave a sum as it was
        for i in range(0, len(x), 8192):
            if sec // 16 + i // 8192 < 11:
                self.areas[block][sec // 16 + i // 8192] = bytes(x[i:i + 8192]).ljust(8192, ERASED)

    # ---- what the computer sees
    def plugged(self):
        self.now += 0.01
        if self.wish > 1 and self.now > self.asked + 2 and self.minds:
            self.wish = 1
        if self.wish == 3 or self.wish == 2 and self.now > self.asked + 4:
            self.leaves("recovery", 1)
        if self.state == "nocturne" and not self.shows or self.state == "dark" or not self.cable:
            return None
        return None if self.now < self.back else {"normal": "normal", "nocturne": "running"}.get(self.state, "recovery")

    def eject(self):
        """What usb.eject() does"""
        if self.drives == "in use":
            raise usb.Problem("The player's drive is in use.")
        self.drives = ""

    def leaves(self, state, secs):
        """It goes off the bus, and is there again later, with another number."""
        assert not self.drives, "the computer still has something that belongs on its drives"
        self.state, self.back, self.number, self.wish, self.told, self.lost = state, self.now + secs, self.number + 1, 0, 0, True

    def control(self, kind, request, value=0, index=0, size=0):
        """The running Nocturne"""
        if self.plugged() != "running" or self.lost:
            raise usb.NoReply("no answer")
        if self.now > self.asked + self.late:
            self.beat, self.told = self.beat + 1, self.wish
        if (kind, request) == (0xC0, 0x52):
            if value + (index << 16) == flash.COUNT:
                return bytes(self.ram[flash.COUNT - RAM:flash.COUNT - RAM + size])
            at = value + (index << 16) - usb.Running.STATE
            assert at >= 0 and at + size <= 80
            return struct.pack("<20I", 0x4E4F4354, self.beat, *[0] * 17, 1 | self.told << 8)[at:at + size]
        assert (kind, request, value, index & ~1, size) == (0x40, 0x47, 0x4F4E, 0x5452, 0), "it does not know this"
        self.wish, self.asked = 2 + (index & 1), self.now
        if self.loses:
            self.loses -= 1
            self.leaves("nocturne", 3)
        return b""

    def connected(self):
        mode = self.plugged()
        return {(1, self.number + i): mode for i in range(self.count)} if mode else {}

    def found(self):
        return list(self.connected().values())

    def step(self):
        self.ops += 1
        if self.cut is not None and self.ops >= self.cut:
            self.cut = None
            raise Cut if self.how == "computer" else usb.NoReply("the cable came off")

    def command(self, cdb, out=None, size=0):
        interrupted = None
        if self.lost or self.hung or self.deaf:
            raise usb.NoReply("no answer")
        if out and self.driver == "write.bin" and struct.unpack("<BIII3x", cdb)[1] == 0x10:
            self.asked_to_write = True
            if self.at_write:
                self.at_write -= 1
                self.cut = None if self.at_write else 0
        try:
            self.step()
        except (Cut, usb.Problem) as e:
            interrupted = e
        if interrupted:
            cmd, _, addr = struct.unpack("<BIII3x", cdb)[1:] if cdb[0] == 0xCD else (0, 0, 0)
            if cmd == 0x10 and out and self.rng.random() < .8:  # it was being written, or had not arrived yet
                if isinstance(self.driver, int):
                    self.store_area(self.driver, addr & 0xFFFFFF, out, power_lost=True)
                elif self.driver == "write.bin":
                    self.store(addr, out[:self.rng.randrange(len(out) + 1)], power_lost=True)
            if self.how == "waits":  # what runs there goes on, and is there again as soon as the cable is
                self.number, self.back, self.lost = self.number + 1, self.now + self.rng.choice((0, .5, 3)), True
            elif self.how == "cable":  # and the power as well
                self.start()
                self.lost = True
            raise interrupted
        if self.state == "normal":
            if cdb[0] == 0xCC:
                return b"ACTIONSUSBD"
            assert not self.drives, "the computer still has something that belongs on its drives"
            self.state, self.back, self.number = "recovery", self.now + 2, self.number + 1
            return bytes(2)
        if cdb[0] == 0xCC:
            if self.state == "loader":  # it ignores this one: no answer at all
                raise usb.NoReply("no answer")
            return b"\0CADFUD" + struct.pack(">H", self.model) + bytes(9)
        assert cdb[0] == 0xCD, cdb
        cmd, n, addr = struct.unpack("<BIII3x", cdb)[1:]
        if cmd == 0x13:
            end = addr + len(out)
            assert RAM <= addr and end <= RAM + RAM_SIZE
            assert self.state != "recovery" or addr >= 0x107F00 or end <= 0x107000, "the stack of the program that receives this (recovery.c)"
            assert self.state != "loader" or not flash.LOADER <= addr < flash.CODE and end <= FREE[1] or (addr, len(out)) == (flash.COUNT, 8), \
                "the loader's memory"
            assert not self.driver or addr >= FREE[0] or out == flash.BLOCKS[1] or addr == flash.MARK and len(out) == 4 or \
                self.guard == 2, "the driver's memory"
            self.ram[addr - RAM:end - RAM] = out
            if addr == screen.JOB:
                self.pixels = self.last
            self.last = (self.last[0], self.last[1] + len(out)) if sum(self.last) == addr else (addr, len(out))
        elif cmd == 0x20:
            assert self.state == "recovery"
            if addr == nocturne.ENTRY:
                assert all(self.holds(a, (nocturne.ROOT / f).read_bytes()) for a, f in nocturne.IMAGE)
                self.state = "nocturne"
                return b""
            assert self.holds(flash.LOADER, KIT["loader.bin"])
            self.state = "loader"
        elif cmd == 0x21:
            assert self.state == "loader"
            if addr == screen.CODE:
                assert self.holds(addr, PANEL), "the player hangs here"
                what, program, limit = struct.unpack("<III", self.peek(screen.JOB, 12))
                if what == screen.RESTART:
                    assert self.holds(flash.COUNT, bytes(8)), "it goes on counting the starts that came to nothing"
                    if self.obeys:
                        self.start(self.holds(flash.MARK, flash.STAY))
                    self.lost = True
                    raise usb.NoReply("the connection broke off")
                if what == screen.CALL:
                    assert self.guard == 2 and self.holds(flash.MARK, flash.STAY), "a call without the watchdog"
                    assert 100 <= limit <= (2000 if program == flash.CODE else 6000), "the chip check is quick, a driver may have work to do"
                    self.maker(program, limit / 100)
                elif what in (screen.GUARD_ON, screen.GUARD_OFF):
                    was, self.guard = self.guard, 2 * (what == screen.GUARD_ON)
                    self.answer = b"panel" + bytes([was == self.guard]) + bytes(10)
                    if self.rng.random() < .2:  # the loader was just feeding the watchdog, and writes the old setting back
                        self.guard = was
                elif what in (screen.PEEK, screen.POKE):
                    self.answer = bytes(8) + struct.pack("<I", self.register(what, program, limit)) + bytes(4)
                else:
                    self.draw()
                return b""
            if addr == bootlogo.CODE:
                assert self.driver is not None and self.holds(addr, READER)
                what, block, page, at = struct.unpack("<4H", self.peek(bootlogo.JOB, 8))
                if what == 0:
                    self.answer = struct.pack("<3H", 2, 32, 128).ljust(16, b"\0") + struct.pack("<2H", *self.areas).ljust(16, b"\0") + self.order.ljust(16, b"\77")
                elif what == 1:
                    self.page, luck = self.areas[block][self.order.index(page)], self.rng.random()
                    if luck < self.bad_reads or block in self.unreadable:
                        self.misread.add(block)
                        at = self.rng.randrange(8192)
                        self.page = self.page[:at] + bytes([self.page[at] ^ 1]) + self.page[at + 1:]
                    self.ram[screen.PIXELS - RAM:screen.PIXELS - RAM + 8192] = self.page  # os/boot/page.ld
                    self.answer = struct.pack("<II", 255 if luck < self.bad_reads / 2 else 1, 16).ljust(48, b"\0")
                else:
                    self.answer = self.page[at:at + 2048]
                return b""
            raise AssertionError("one of the maker's programs without a time limit")
        elif cmd == 0x22:
            return struct.pack("<I", len(self.answer))
        elif cmd == 0x23:
            return self.answer
        elif cmd == 0x10:
            what, sec = addr >> 24, addr & 0xFFFFFF
            assert not self.guard, "the watchdog could end this"
            assert self.state == "loader" and self.driver is not None and n <= 32
            assert self.holds(*flash.BLOCKS[:2]), "not the maker's code"
            if isinstance(self.driver, int) and what == bootlogo.WRITE:
                assert len(out) in (16 * 512, 32 * 512)
                self.no_drawing = True
                self.store_area(self.driver, sec, out)
                return b""
            assert self.driver != "off", "the driver has only switched the storage on"
            if what == flash.READ:
                got = bytearray(self.main[sec * 512:(sec + n) * 512].ljust(n * 512, ERASED))
                if self.rng.random() < self.bad_reads:
                    got[self.rng.randrange(len(got))] ^= 1 << self.rng.randrange(8)
                self.reads += 1
                if self.reads in self.mixed:
                    got[:1024] = got[512:1024] + got[:512]
                return bytes(got)
            assert self.driver == "write.bin", "write with the reading driver"
            assert self.made_for == self.sectors, "a driver for another size: it looks for the second copy elsewhere"
            if what == flash.WRITE:
                assert sec % 32 == 0 and len(out) == n * 512
                self.store(addr, out)
            else:
                assert what == flash.FINISH and n == 1 and out[510:] == b"\xaa\xbb"
                self.finished += 1
                self.storage.change(False)
                self.no_drawing = True
                self.buffers()
                self.boot_records &= self.valid(self.main)
        else:
            raise AssertionError(cmd)
        return b""

    def peek(self, addr, size):
        return self.ram[addr - RAM:addr - RAM + size]

    def holds(self, addr, data):
        return self.peek(addr, len(data)) == data

    def buffers(self):
        """The driver uses all of its memory."""
        for a, b in ((0x108000, 0x118000), (0x128000, 0x12A000), (0x130000, 0x134000)):
            self.ram[a - RAM:b - RAM] = b"\xdd" * (b - a)

    def maker(self, program, limit):
        """Its chip check or a storage driver, called with a time limit (seconds). Or os/boot/mend.c, once a driver has switched on the storage chips"""
        if program == flash.CODE and self.holds(flash.CODE, LOOKER):
            assert self.switched_on, "the storage chips are off"
            self.driver, self.clean = None, False  # it is in the driver's place, and uses its memory
            self.ram[0x108000 - RAM:0x114000 - RAM] = b"\xcc" * 0xC000
            self.passes(.01)
            self.looks += 1
            if self.looks in self.look_hangs:
                return self.hang(limit, self.ends_it)
            self.answer = self.storage.look(self.peek(mend.ORDER, 28))
            assert len(self.answer) <= 16384, "more than the loader sends at once"
            return
        self.starts += 1
        starting = program != flash.CODE
        if starting:
            for d in ((d, n) for d in ("read.bin", "write.bin", "off", *self.areas, *range(64)) for n in {len(KIT["original.lfi"]) // 512, self.sectors}):
                kit = flash.fitted(KIT, d[1])  # a number: the driver that can only write that block. off: it goes straight to its end
                c = bytearray(flash.timed(kit[d[0]] if d[0] in kit else flash.patched(kit["read.bin"], *mend.MOUNT) if d[0] == "off" else
                                          bootlogo.locked(kit["write.bin"], d[0])))
                at = flash.CHIP_AT - flash.CODE
                c[at:at + len(KIT["chip.bin"])] = KIT["chip.bin"]
                if self.holds(flash.CODE, c):
                    break
            else:
                raise AssertionError("not one of the storage drivers")
            self.clean |= not any(self.peek(0x108000, 0x10000)) and not any(self.peek(flash.CODE + len(c), 0x130000 - flash.CODE - len(c)))
            assert self.clean, "it finds what another system left behind"
            self.driver = None
            self.buffers()
        if self.starts in self.hangs or starting and d[0] != "off" and self.slow > limit:
            return self.hang(limit, self.ends_it)
        if starting and d[0] == "read.bin" and (self.storage.changing or self.storage.stands):
            return self.hang(limit, "timer")
        if not starting:
            assert self.holds(flash.CODE, flash.guarded(KIT["scan.bin"]))
            self.answer = b"HW" + bytes(14) + self.chip_id + struct.pack("<I", flash.CHIP_AT) + bytes(8)
            return
        self.passes(self.slow if self.slow and d[0] != "off" else 1)
        self.driver, self.made_for, self.switched_on = *d, True
        self.ram[mend.SHAPE[0] - RAM:mend.SHAPE[0] - RAM + mend.SHAPE[1]] = self.storage.shape()
        if self.driver not in ("read.bin", "off"):
            self.slow = 0
            self.storage.put_in_order("driver")
        self.answer = bytes(6) + b"NAFWSC\1" + bytes(20)

    def hang(self, limit, ends_it):
        self.passes({"timer": limit, "watchdog": 3, "person": self.patience}[ends_it])
        self.stuck += 1
        if ends_it == "timer":
            self.answer = b"HUNG".ljust(1004, b"\0")
            self.ram[flash.MARK - RAM:flash.MARK - RAM + 4] = flash.STAY
            return
        if ends_it == "person":  # it feeds the watchdog by itself, and the timer had no chance
            self.obeys, self.hung = False, True
        else:
            self.start(True)
            self.lost = True
        raise usb.NoReply("no answer")

    def register(self, what, at, value):
        """The clock's, with the settings. It goes on from what was written while it stood"""
        if what == screen.PEEK and RAM <= at < RAM + RAM_SIZE:  # that is the player's memory
            return struct.unpack("<I", self.peek(at, 4))[0]
        assert at in (clock.CONTROL, clock.TAKE_OVER, clock.TIME, clock.DATE, *kept.REGISTERS)
        r = self.registers
        if what == screen.POKE:
            assert at == clock.TAKE_OVER or self.valid(self.main), "first the system"
            assert at not in (clock.TIME, clock.DATE) or not r.get(clock.CONTROL, 0) & clock.RUNS
            r[at] = clock.DONE if at == clock.TAKE_OVER else value
            self.went = self.now if at == clock.CONTROL else self.went
        if at != clock.TIME or not r.get(clock.CONTROL, 0) & clock.RUNS:
            return r.get(at, 0)
        s = sum((r[at] >> 8 * i & 255) * 60 ** i for i in range(3)) + int(self.now - self.went)
        return s // 3600 << 16 | s // 60 % 60 << 8 | s % 60

    def on_time(self):
        """Its clock was set, and shows this computer's time"""
        t = Wall(self).localtime(Wall(self).time())
        return self.registers.get(clock.DATE) == t.tm_year % 100 << 16 | t.tm_mon << 8 | t.tm_mday and \
            self.register(screen.PEEK, clock.TIME, 0) == t.tm_hour << 16 | t.tm_min << 8 | t.tm_sec

    def draw(self):
        assert self.switched_on and not self.no_drawing, "the player hangs here"
        what, x, y, w, h = struct.unpack("<I4H", self.peek(screen.JOB, 12))
        assert (what == screen.SCREEN_ON) == (self.lit == 0) and x + w <= 128 and y + h <= 160
        assert not w or self.pixels == (screen.PIXELS, 2 * w * h) and 2 * w * h <= screen.ROOM and screen.PIXELS + screen.ROOM <= FREE[1]
        self.lit += 1
        self.pictures += 1
        if what == screen.SCREEN_ON:
            self.seen.add(bytes(self.peek(screen.PIXELS, 2 * w * h)))
        if self.lit == self.screen_breaks:
            self.obeys, self.hung = False, True
            raise usb.NoReply("no answer")

    def store(self, addr, data, power_lost=False):
        at = (addr & 0xFFFFFF) * 512
        if addr >> 24 != flash.WRITE:
            return
        assert at + len(data) <= len(self.main), "behind the place of the system"
        if self.first_write:
            self.first_write()
        self.storage.change(True)
        if at == 0:
            self.second[:512] = ERASED * 512
        if at % BLOCK == 0:
            self.main[at:at + BLOCK] = ERASED * min(BLOCK, len(self.main) - at)
        size = min(16384, len(self.main) - at)
        if power_lost:
            self.main[at:at + size] = ERASED * size
        self.main[at:at + len(data)] = data
        if data and self.rng.random() < self.bad_writes:
            self.main[at + self.rng.randrange(len(data))] ^= 0x10

    def passes(self, secs):
        """The computer waits for an answer meanwhile"""
        assert secs <= self.patience, "the answer comes when nobody waits for it any more"
        self.now += secs
        for alarm in [a for a in self.alarms if a.at <= self.now]:
            alarm.cancel()
            alarm.do()


class Alarm:
    """A threading.Timer by the player's clock"""

    def __init__(self, player, secs, do):
        self.p, self.at, self.do = player, player.now + secs, do

    def start(self):
        self.p.alarms.append(self)

    def cancel(self):
        self.p.alarms = [a for a in self.p.alarms if a is not self]


class Clock:
    def __init__(self, player):
        self.p = player

    def time(self):
        return self.p.now

    def sleep(self, s):
        self.p.now += s


class Wall(Clock):
    localtime = staticmethod(time.localtime)

    def time(self):
        return 1.8e9 + self.p.now


def rehearse(player, home, restore=False, person=True, only_try=False, check=False, net=None, once_more=False):
    """One run of the command. Returns None or the problem it ended with."""
    copies.documents = lambda: home / "documents"
    lines = []

    def true(text):
        """Whatever is said of the player has to be true, also after a run that broke off, and for a computer that knows nothing of that"""
        assert not (player.asked_to_write and re.search("Nothing was (written|changed)", text)), text
        assert player.valid(player.main) or not re.search("as (it was )?before|(is|are) complete", text), text
        assert not player.valid(player.main) or "not complete, so it cannot start" not in text, text
        return text

    def say(*a, sep=" ", **k):
        text = true(sep.join(map(str, a)))
        lines.append(text)
        if person and flash.HOLD in text:
            player.start()
        if person and text == flash.UNSEEN and not player.cable:
            player.cable, player.number = person != "gone", player.number + 1
        if person and "Waiting for the player" in text and player.state == "nocturne" and not player.shows:
            player.state, player.back, player.number = "recovery", player.now + 8, player.number + 1

    def wait_for(secs, *modes):
        end = player.now + secs
        while player.now < end:
            if player.plugged() in modes:
                return True
        return False

    def opened(self, mode):
        assert player.plugged() == mode
        if not player.allowed:
            return False
        if player.busy:
            raise usb.Problem("Another program is using the player.")
        self.h, player.lost, U.last = True, False, (1, player.number)
        return True

    def command(self, cdb, out=None, size=0, status=True):
        player.patience = self.timeout / 1000
        return player.command(cdb.ljust(16, b"\0"), out, size)

    U = usb.Usb
    U.__init__ = lambda self: setattr(self, "h", None)
    U.open, U.close, U.reset = opened, lambda self: setattr(self, "h", None), lambda self: setattr(player, "deaf", False)
    U.control = lambda self, *a, **k: player.control(*a, **k)
    U.command = command
    flash.connected, flash.plugged, flash.found, flash.eject, flash.time, flash.print = player.connected, player.plugged, player.found, player.eject, Clock(player), say
    nocturne.plugged, nocturne.time, nocturne.print, nocturne.allow, nocturne.HOME = player.plugged, Clock(player), say, lambda *need, more=(): "", home
    clock.time, mend.print, mend.repair = Wall(player), say, player.storage.repair
    flash.progress.shown, flash.slow.said = None, False
    flash.wait_for, flash.Timer = wait_for, lambda secs, do: Alarm(player, secs, do)
    try:
        nocturne.start() if only_try else nocturne.check(["check"]) if check else flash.run(home, restore, nocturne.VERSION, net=net, once_more=once_more)
        return None, lines
    except usb.Problem as e:
        return true(str(e)), lines
    except Cut:
        return "computer stopped", lines


def spread(items, work, most=99):
    """[work(x) for x in items], on several processors."""
    ctx, n, items = multiprocessing.get_context("fork"), min(most, int(os.environ.get("JOBS", 8))), list(items)
    q = ctx.Queue()

    def part(i):
        try:
            q.put((i, [work(x) for x in items[i::n]]))
        except BaseException as e:
            q.put((i, repr(e)))
            raise
    jobs = [ctx.Process(target=part, args=(i,)) for i in range(n)]
    for j in jobs:
        j.start()
    got = dict(q.get() for _ in jobs)
    for j in jobs:
        j.join()
    for v in got.values():
        assert isinstance(v, list), v
    return [got[i % n][i // n] for i in range(len(items))]


def made_up(rng, more=(), large=False):
    """A small firmware with the files the image builder looks for. more: those that older versions have made shorter. large: with room
    for the whole files of Nocturne"""
    names = ["KER_TEXTBIN", "KER_DATABIN", "KER_INITBIN", "MUSIC   AP ", *image.DONORS, *more, "LAST    BIN"]
    donor, rest = (1600, 300) if large else (200, 20)
    sizes = {"KER_INITBIN": 0xA00, **{n: donor * 512 for n in image.DONORS}, **{n: rest * 512 for n in more}}
    files = [[n, bytes(32), rng.randbytes(sizes.get(n, 5 * 512))] for n in names]
    head = bytearray(rng.randbytes(512))
    struct.pack_into("<I", head, 0, image.MAGIC)
    return image.build(bytes(head), files)


def with_files(orig, files, *more):
    """The image of a Nocturne that has these files. One that there is not today is in the image's own list, where the installer sees it."""
    mine, known = (image.ADD, image.SYSTEM), {name for name, *_ in WHOLE}
    image.ADD, image.SYSTEM = files, (*image.SYSTEM, *(name for name, *_ in files if name not in known))
    try:
        return image.make(orig, *more)
    finally:
        image.ADD, image.SYSTEM = mine


def from_before(img):
    """This Nocturne as they were up to 0.9: all its files are in the image's own list. That has no room for as many as there are today, so the last one that
    still goes in gets all the rest."""
    files = image.parse(img)
    at = next(i for i, f in enumerate(files) if f[0] == image.OURS)
    _, entry, body = files[at]
    old = [[name, entry, b] for name, b in image.split(body).items() if name != image.PICTURE][:90]
    old[-1][2] = body[sum(len(b) for *_, b in old[:-1]):]
    files[at:at + 1] = old
    return image.build(img[:512], files)


def files_of(orig):
    """An older Nocturne: its last file but two differs from what it is today."""
    files = image.parse(from_before(image.make(orig)))
    files[-3][2] = bytes(x ^ 0x55 for x in files[-3][2])
    return files


def made_up_kit(rng, orig):
    """The maker's programs, with nothing in them but the places that the installer changes"""
    kit = {n: rng.randbytes({"chip.bin": 128, "read.bin": 30044, "write.bin": 30044}.get(n, 700)) for n in parts.PARTS}

    def put(name, at, code):
        kit[name] = kit[name][:at] + code + kit[name][at + len(code):]
    put("scan.bin", 0x1E, bytes.fromhex("1a49c861"))
    for at, code in ((0x534, "3af81110"), (0x560, "0078"), (0x5A0, "2de9f74f")):
        put("write.bin", at, bytes.fromhex(code))
    for name in ("read.bin", "write.bin"):
        put(name, flash.BLOCKS[0] - flash.CODE, bytes.fromhex("72b6"))
        put(name, *mend.MOUNT[:2])
        put(name, 8, struct.pack("<I", len(orig) // 512))
    return dict(kit, **{"original.lfi": orig})


def another(orig, rng, more=0):
    """Another version of the maker's system: other contents, and so many sectors more or less"""
    files, head = image.parse(orig), bytearray(orig[:512])
    names = [f[0] for f in files]
    for name in ("KER_TEXTBIN", "MUSIC   AP ", "RADIO   AP "):
        if name in names:
            files[names.index(name)][2] = rng.randbytes(len(files[names.index(name)][2]))
    which = files[names.index(image.DONORS[0])] if more < 0 else files[-1]
    which[2] = rng.randbytes(len(which[2]) + more * 512)
    head[4:12] = b"1.102.38"
    return image.build(bytes(head), files)


def use(kit):
    """What the installer finds as the maker's files from now on"""
    global KIT
    KIT = kit
    image.KER_INIT = hashlib.sha256(next(f[2] for f in image.parse(kit["original.lfi"]) if f[0] == "KER_INITBIN")).hexdigest()
    parts.prepare, parts.needed = lambda *_, **__: dict(KIT), lambda _: []


WHOLE = image.ADD  # the files of Nocturne as they were built


class Stage:
    """Empty computers, and players to connect to them. Nocturne's files are cut from now on: what is in them makes no difference, and
    there are far fewer steps to go through."""

    def __init__(self, folder, rng):
        self.folder, self.rng, self.homes = Path(folder), rng, {}
        os.fsync = lambda *_: None  # the power only goes away in the model here, and thousands of installations would wait for the disk
        image.ADD = tuple((name, self.cut(path), limit) for name, path, limit in WHOLE)

    def cut(self, path):
        """The beginning of this file, and the place where the version stands"""
        b, short = (image.ROOT / path).read_bytes(), self.folder / Path(path).name
        at = re.search(rb"(?<![0-9.])\d{1,2}\.\d{1,2}\.\d{1,2}\0", b)
        short.write_bytes(b[:700] + (b[max(0, at.start() - 100):at.end()] if at else b""))
        return short

    def computer(self):
        """There are thousands in a run: each process keeps its last few."""
        mine = self.homes.setdefault(os.getpid(), [])
        mine.append(Path(tempfile.mkdtemp(dir=self.folder)))
        if len(mine) > 4:
            shutil.rmtree(mine.pop(0))
        return mine[-1]

    def clear(self):
        """None of this process's computers is needed any more: with the real firmware each of them has hundreds of megabytes."""
        for home in self.homes.pop(os.getpid(), []):
            shutil.rmtree(home)

    def scene(self, orig, start=None, came=None, program=None, home=None):
        """A player with header fields of its own, an empty computer, the player's own system and the one that it should get.
        start: what is on it now; came: the system that it came with, if that is not `orig`; home: a computer that is used already"""
        head = bytearray(orig[:512])
        for s, e in flash.OWN:
            head[s:e] = self.rng.randbytes(e - s)
        own = flash.personal(came or orig, head)
        home = home or self.computer()
        p = Player(flash.personal(start, head) if start else own, self.rng, program)

        def before_writing():
            saved = [f.read_bytes() for f in (home / "player").glob("original-*.lfi")]
            assert own in saved, "written without a copy of the original"
            p.first_write = None
        p.first_write = before_writing
        p.start()
        p.back = 0
        return p, home, own, flash.personal(image.make(orig, len(own) // 512, came and hashlib.sha256(own).hexdigest()), head)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parts", type=Path)
    ap.add_argument("--rounds", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--own", type=int, default=OWN)
    ap.add_argument("--part", default="1/1")
    a = ap.parse_args()
    part, of = map(int, a.part.split("/"))
    rng, failed = random.Random(a.seed), 0
    own_program(a.own)

    def share(items):
        return list(items)[part - 1::of]

    def steps(count, every=1):
        """Of so many steps every so-manieth, but each one if the player's own files are there: (the words for that, their numbers)"""
        every = 1 if a.parts else every
        return {1: "each", 4: "every fourth", 8: "every eighth"}[every] + f" of {count}", range(1 + a.seed % every, count + 1, every)

    def check(what, ok, more=""):
        nonlocal failed
        failed += not ok
        print("PASS" if ok else "FAIL", what, "" if ok else more)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))  # so that the folder is removed
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell turns it off for what it starts in the background
    with tempfile.TemporaryDirectory() as tmp:
        stage, orig = Stage(tmp, rng), made_up(rng)
        computer, scene = stage.computer, stage.scene
        use(made_up_kit(rng, orig))
        usual, flash.RUNS = flash.RUNS, 1  # most of this is about what one run does, and what the next makes of it

        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        ops = p.ops
        check("first installation", r is None and p.main == new and p.finished == 1 and p.boot_records and p.nocturnes(), r)
        p.start()
        check("it starts Nocturne, and its clock is right", p.state == "nocturne" and p.second == new and p.on_time(), p.registers)
        done = p.finished
        r, lines = rehearse(p, home)
        check("installing the same version again changes nothing", r is None and p.finished == done and any("already" in x for x in lines), r)
        r, _ = rehearse(p, home, restore=True)
        check("restore", r is None and p.main == own and p.boot_records and p.makers(), r)
        files = image.parse(image.make(orig))
        files[-3][2] = rng.randbytes(len(files[-3][2]))
        p, home, own, new = scene(orig, image.build(orig[:512], files))
        settings = kept.pack({"theme": 3, "vol": 17, "bt_mark": 0x3213, "secs": 300, "song": 0x2ABCDEF, "radio": 93}, 7)  # the last order with seven themes
        p.registers = dict(zip(kept.REGISTERS, settings))
        r, lines = rehearse(p, home)
        check("upgrade on another computer", r is None and p.main == new, r)
        now = [p.registers[a] for a in kept.REGISTERS]
        check("its settings are where this version looks for them", now == kept.renewed(settings) and kept.unpack(now)[1]["vol"] == 17 and kept.unpack(now)[1]["bt_mark"] == 0x213 and kept.theme(now) == kept.theme(settings) == 7 and any("settings" in x for x in lines), now)
        p, home, own, new = scene(orig)
        p.registers = junk = {a: rng.randrange(1 << 32) for a in kept.REGISTERS}
        before = [junk[a] for a in kept.REGISTERS]
        r, _ = rehearse(p, home)
        check("what is no settings stays as it is", r is None and p.main == new and [p.registers[a] for a in kept.REGISTERS] == (kept.renewed(before) or before), r)
        p, home, own, new = scene(orig, image.build(orig[:512], files))
        p.registers = dict(zip(kept.REGISTERS, kept.pack({"vol": 17, "language": 21}, kept.NEWEST)))
        r, _ = rehearse(p, home)
        now = kept.unpack([p.registers[a] for a in kept.REGISTERS])[1]
        check("an update keeps the language that was chosen", r is None and p.main == new and now["language"] == 21 and now["vol"] == 17, (r, now))
        for what, start in (("an older one with fewer files", from_before(with_files(orig, (image.ADD[0], *image.ADD[2:])))),
                            ("a newer one with more", with_files(orig, (*image.ADD, ("NOCEXTRABIN", *image.ADD[1][1:]))))):
            for restore in (False, True):
                p, home, own, new = scene(orig, start)
                r, _ = rehearse(p, home, restore=restore)
                check(f"{'back to the original system' if restore else 'upgrade'} from {what}", r is None and p.main == (own if restore else new), r)

        def refused(what, change):
            p, home, *_ = scene(orig)
            change(p, home)
            before = bytes(p.main)
            r, _ = rehearse(p, home)
            check(f"refused: {what}", r is not None and p.main == before and not p.finished and p.boot_records, r)

        refused("other chip", lambda p, h: setattr(p, "model", 0x3052))
        refused("other storage", lambda p, h: setattr(p, "chip_id", bytes.fromhex("8984643ca50c0001")))

        def ruin(p, home=None):
            p.main[:512] = p.second[:512] = bytes(512)
            p.start()
        refused("damaged system, nothing known about it", ruin)

        def lose_copy(p, home):
            real = parts.save

            def save(path, data):
                real(path, data[:-1] + b"\0" if path.name.startswith("original-") else data)
            parts.save = save
        real_save = parts.save
        refused("the saved copy is damaged", lose_copy)
        parts.save = real_save
        p, home, *_ = scene(orig)
        ruin(p)
        p.first_write = None  # its own first sector is lost
        r, _ = rehearse(p, home, restore=True)
        check("restore of a damaged player on another computer", r is None and p.valid(p.main), r)

        # the startup picture, and those of the installation: in the colours that the player has
        def pictures(colours):
            """In both copies. Nocturne's own program needs only one for all colours."""
            return [bootlogo.startup() if OWN else bootlogo.picture(colours)] * 2
        for what, words, colours in (("that were chosen", kept.pack({"vol": 9, "look": 3 * kept.LEVELS + 7}), 3), ("of an earlier version", kept.pack({"vol": 9, "theme": 2, "backlight": 5}, 7), 5),
                                     ("of the listener's own", kept.pack({"vol": 9, "look": 9 * kept.LEVELS + 7}), 0)):
            p, home, own, new = scene(orig)
            p.registers = dict(zip(kept.REGISTERS, words))
            r, _ = rehearse(p, home)
            check(f"startup picture in the colours {what}", r is None and p.main == new and p.nocturnes() and p.logos() == pictures(colours), r)
            check("  and those of the installation", p.seen == {screen.load(colours)[0][:screen.ROOM]}, len(p.seen))
            p.area_writes = 0
            r, _ = rehearse(p, home)
            check("  installing once more writes nothing there", r is None and p.logos() == pictures(colours) and not p.area_writes, (r, p.area_writes))
            p.registers = dict(zip(kept.REGISTERS, kept.pack({"vol": 9, "look": 7 * kept.LEVELS})))
            r, _ = rehearse(p, home)
            check("  after another choice only the maker's program needs another one", r is None and p.logos() == pictures(7) and bool(p.area_writes) != bool(OWN), r)
            r, _ = rehearse(p, home, restore=True)
            check("  and the maker's comes back", r is None and p.main == own and p.logos() == [LOGO] * 2, r)
        p, home, own, new = scene(orig)
        p.hang_logo(VIOLET)
        r, _ = rehearse(p, home)
        check("the startup picture of an earlier version is replaced", r is None and p.main == new and p.logos() == pictures(0) and
              not (home / "player/startup-original.pic").exists(), r)
        for which in (0, 1):
            p, home, own, new = scene(orig)
            b = list(p.areas)[which]
            p.areas[b] = [ERASED * 8192] * 11
            r, _ = rehearse(p, home)
            check(f"copy {which + 1} was bad before", r is None and p.nocturnes(), r)
        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        n = p.area_writes
        r, lines = rehearse(p, home)
        check("the picture is there already: nothing is written", r is None and n == p.area_writes == 12, (r, n, p.area_writes))
        other = computer()
        r, lines = rehearse(p, other, restore=True)
        check("restore on another computer: the picture stays", r is None and p.main == own and p.makers(OURS) and any("no copy" in x for x in lines), r)
        p, home, own, new = scene(orig)
        p.logo_fails = 1
        r, _ = rehearse(p, home)
        check("it is never kept correctly: the second copy is left alone, and the player starts with that", str(r).endswith(flash.PICTURE) and p.main == new and
              [p.version_in(b) for b in p.areas] == [None, 0] and p.logos()[1] == LOGO and p.state == "nocturne", r)
        p, home, own, new = scene(orig, image.make(orig))
        p.areas[list(p.areas)[1]], p.unreadable = [ERASED * 8192] * 11, list(p.areas)  # the second copy was left half written
        r, lines = rehearse(p, home)
        check("its place cannot be read: that is said, and not that this player is another one", "could not be read" in str(r) and str(r).endswith(flash.PICTURE) and
              p.main == new and not p.area_writes, r)
        p.start()
        p.unreadable = []
        r, _ = rehearse(p, home)
        check("  the next time it can", r is None and p.main == new and p.nocturnes(), r)

        def is_(kind, product, version, vendor=0x10D6):
            return usb.mode_of(struct.pack("<2BH4B3H4B", 18, 1, 0x200, kind, 0, 0, 64, vendor, product, version, 1, 2, 3, 1))

        check("what is at the cable", [is_(0, 0x1101, 0x100), is_(0xFF, 0x1101, 0x907), is_(0, 0x10D6, 0x100)] == ["normal", "running", "recovery"])
        check("  Nocturne is also known while it shows its drives", [is_(0, 0x1101, 0x907), is_(0, 0x1101, 0x1000)] == ["running"] * 2)
        check("  and what is no player", [is_(0, 0x1234, 0x907), is_(0, 0x1101, 0x907, 0x1234)] == [None] * 2)

        # what the person is told
        p, home, *_ = scene(orig)
        p.count = 2
        r, _ = rehearse(p, home)
        check("two players", "Two players" in str(r) and str(r).endswith(flash.AGAIN) and not p.ops, r)
        for state in ("normal", "recovery", "nocturne"):
            p, home, *_ = scene(orig)
            p.state, p.allowed = state, False
            r, _ = rehearse(p, home)
            check(f"no access to the player ({state})", " setup'" in str(r) and p.now < 30, (r, p.now))
            if state == "nocturne":  # nobody else can keep it busy
                break
            p, home, *_ = scene(orig)
            p.state, p.busy = state, True
            r, lines = rehearse(p, home)
            check(f"another program uses the player ({state})", "Another program" in str(r) and not any(flash.HOLD in x for x in lines), r)
        older = image.build(orig[:512], files_of(orig))
        p, home, own, new = scene(orig, older)
        p.shows = False
        r, lines = rehearse(p, home, person=False)
        check("an old Nocturne runs and nobody opens USB recovery", "No player found" in str(r) and flash.WAITING in lines, r)
        r, lines = rehearse(p, home)
        check("  somebody does", r is None and p.main == new and flash.WAITING in lines, r)
        nobody = lambda lines: not any(x == flash.WAITING or flash.HOLD in x for x in lines)
        p, home, own, new = scene(orig, older)
        r, lines = rehearse(p, home, person=False)
        check("Nocturne runs: nobody has to do anything", r is None and p.main == new and nobody(lines), r)
        p, home, own, new = scene(orig, older)
        before, p.minds = bytes(p.main), True
        r, _ = rehearse(p, home)
        check("somebody at the player says no", flash.SAID_NO in str(r) and r.endswith(flash.AGAIN) and p.main == before and p.plugged() == "running" and p.now < 10, (r, p.now))
        p.minds, p.late = False, 3
        r, lines = rehearse(p, home, person=False)
        check("  the next time it may, though the player is slow to tell", r is None and p.main == new and nobody(lines), r)
        p, home, own, new = scene(orig, older)
        p.loses = 2
        r, lines = rehearse(p, home, person=False)
        check("the cable comes off just after the request, twice: it asks again", r is None and p.main == new and nobody(lines), r)
        p, home, own, new = scene(orig, older)
        before, p.loses = bytes(p.main), 99
        r, _ = rehearse(p, home, person=False)
        check("  every time: it gives up", "does not change to USB recovery" in str(r) and p.main == before and p.loses == 96, r)
        for what, start in (("the original system", None), ("Nocturne", older)):
            p, home, own, new = scene(orig, start)
            p.drives, before = "in use", bytes(p.main)
            r, _ = rehearse(p, home)
            check(f"the computer copies something to its drives ({what}): it goes on doing that", "in use" in str(r) and r.endswith(flash.AGAIN) and
                  p.main == before and p.plugged() in ("normal", "running") and not p.ops, r)
            p.drives = "mounted"
            r, _ = rehearse(p, home)
            check("  they are only open: they are closed first", r is None and p.main == new and not p.drives, r)
        for finished in (False, True):
            p, home, own, new = scene(orig, image.make(orig) if finished else None)
            p.obeys = False
            r, lines = rehearse(p, home)
            check(f"a player that has to be restarted by hand ({'finished' if finished else 'original'})",
                  r is None and p.main == new and any(flash.HOLD in x for x in lines), r)

        first, second = (f"Step {i + 1} of 4: {flash.STEPS[i][0]}" for i in (0, 1))
        for stage in (first, second):
            for error, text in ((KeyboardInterrupt(), "Stopped."), (OSError(errno.ENOSPC, "x"), "disk is full")):
                p, home, *_ = scene(orig)
                shown = flash.progress

                def stop(what, f, stage=stage, error=error):
                    if what == stage and f > .3:
                        raise error
                flash.progress = stop
                stop.shown = None
                r, _ = rehearse(p, home)
                flash.progress = shown
                check(f"{text} ({stage})", r is not None and r.startswith((text, "This computer's " + text)) and
                      r.endswith(flash.UNFINISHED if stage == second else flash.AGAIN), r)
                r, _ = rehearse(p, home)
                check("  and again", r is None and p.valid(p.main), r)

        for state in ("normal", "recovery", "loader", "nocturne"):
            p, home, own, _ = scene(orig)
            p.state = state
            r, _ = rehearse(p, home, only_try=True)
            check(f"only trying it ({state})", r is None and p.state == "nocturne" and p.main == own, r)
        p, home, own, _ = scene(orig)
        p.model = 0x3052
        r, _ = rehearse(p, home, only_try=True)
        check("only trying it: other chip", "different chip" in str(r) and p.state != "nocturne", r)

        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        shown = p.pictures
        check("the player shows progress, and starts by itself afterwards", r is None and shown > 20 and p.state == "nocturne", (r, shown, p.state))

        for ends_it in ("timer", "watchdog", "person"):
            bad = []
            for hangs in ([1], [2], [3], [4], [2, 3], [3, 4], [1, 2, 3, 4], [1, 3, 5, 6], [2, 5, 6]):
                p, home, own, new = scene(orig)
                p.hangs, p.ends_it = hangs, ends_it
                r, lines = rehearse(p, home)
                notes = len(list((home / "player").glob("hung-*.bin")))
                if r is not None or p.main != new or not p.stuck or notes != (p.stuck if ends_it == "timer" else 0) or \
                        any(flash.HOLD in x for x in lines) != (ends_it == "person"):
                    bad.append((hangs, p.stuck, notes, r))
            check(f"the maker's programs hang, ended by the {ends_it}: it goes on by itself", not bad, bad)
            p, home, own, new = scene(orig)
            p.hangs, p.ends_it = list(range(1, 99)), ends_it
            r, _ = rehearse(p, home)
            check("  every time: it gives up, nothing changed", r is not None and "storage chip" in r and p.main == own and p.stuck == flash.START_TRIES, r)
            p, home, own, new = scene(orig)
            p.hangs, p.ends_it = list(range(5, 99)), ends_it  # 1 to 4: the chip, reading, reading after the look, writing. Then its picture
            r, _ = rehearse(p, home)
            check("  from then on every time: only the picture is missing, and it says so", str(r).endswith(flash.PICTURE) and p.main == new, r)
        for look in (False, True):
            got = []
            for secs in (5, 13, 59):
                p, home, own, new = scene(orig)
                p.slow = secs
                r, lines = rehearse(p, home, check=look, person=False)
                got.append((r, p.main == (own if look else new), p.stuck, lines.count(flash.SLOW), p.looks > 0))
            check("its storage has to be put in order first: the computer waits for a minute, and says so once"
                  f"{' (only looking)' * look}. Then it is looked at",
                  got == [(None, True, 0, n, True) for n in (0, 1, 1)], got)
        p, home, own, new = scene(orig)
        p.slow, began = 61, p.now
        r, lines = rehearse(p, home, person=False)
        check("  it takes longer than that: three tries in less than four minutes, and the person is told what to do", str(r).endswith(flash.AGAIN) and
              "did not answer in time" in r and p.main == own and p.stuck == 3 and p.now - began < 240 and lines.count(flash.SLOW) == 1 and
              [lines.count(x) for x in (flash.NOT_READY, flash.IN_ORDER_HERE)] == [1, 1], (r, p.stuck, p.now - began, lines))

        # the look at the storage's tables, before the maker's driver that can write starts for the first time
        def worn(start=None, last=510, table=False, chips=1):
            """A player with a log that is written up to this page"""
            p, home, own, new = scene(orig, start)
            p.storage = Storage(chips)
            p.storage.fill(chips - 1, rng.randrange(5), last, table)
            return p, home, own, new

        def all_there(p):
            return bytes(p.main), bytes(p.second), {b: list(d) for b, d in p.areas.items()}, dict(p.registers), p.finished, p.area_writes

        def says_why(home, r, whole=True):
            """The person is told what is wrong, where that is written down, and what to do"""
            found = [f for f in (home / "documents/Nocturne").glob("Damaged storage *.txt") if f"  {f}\n" in str(r)]
            return str(r).startswith(mend.NO_HELP) and str(r).endswith((flash.REPAIR if whole else flash.UNREADY).format(flash.UPDATES)) and len(found) == 1

        def only_said(home, r, whole=True):
            """Looking says that a repair is needed, and what does it. There is no file about that"""
            return r == f"{mend.DANGER}\n{(flash.REPAIR if whole else flash.UNREADY).format(flash.INSTALLS)}" and not list((home / "documents").rglob("*.txt"))
        older, today = image.build(orig[:512], files_of(orig)), image.make(orig)
        logs = (510, False, 1), (511, False, 1), (511, True, 1), (510, False, 4)
        for what, start, restore in ("a new player", None, False), ("one with an older Nocturne", older, False), ("one with this Nocturne", today, False), (
                "going back", today, True):
            bad = []
            for (last, table, chips), started in itertools.product(logs, (False, True)):
                p, home, own, new = worn(start, last, table, chips)
                if started:  # its own start has ended that log, with a loss: that is not in order either
                    p.start()
                    p.back = 0
                r, lines = rehearse(p, home, restore, person=False)
                if r is not None or p.main != (own if restore else new) or p.storage.lost != ["player"] * started or p.storage.repaired != 1 or \
                        lines.count(mend.REPAIR) != 1 or (home / "player/no-screen").exists() or list((home / "player").glob("job*")):
                    bad.append((last, table, chips, started, p.storage.lost, p.storage.repaired, r))
            check(f"a log of its storage is too full, {what}: that is repaired first, without a loss, and then all goes on", not bad, bad[:2])
            bad = []
            for last, table, chips in logs:
                p, home, own, new = worn(start, last, table, chips)
                p.storage.hopeless, before = True, all_there(p)
                for again in False, True:
                    p.back = 0
                    r, _ = rehearse(p, home, restore, person=False)
                    if not says_why(home, r) or before != all_there(p) or p.storage.lost != ["player"] or p.state != ("nocturne" if start else "normal"):
                        bad.append((last, table, chips, again, p.storage.lost, r))
                    shutil.rmtree(home / "documents/Nocturne", True)
            check("  if nothing helps: refused before anything is written, with a report", not bad, bad[:2])
        ways = []
        for misread in 1, 2, 3:
            p, home, own, new = worn()
            p.storage.misread, before = misread, all_there(p)
            r, lines = rehearse(p, home, person=False)
            fine = r is None and p.main == new and p.storage.repaired == 1 if misread < 3 else says_why(home, r) and before == all_there(p)
            ways.append(fine and p.storage.lost == ["player"] * (misread == 3) and lines.count(mend.REPAIR) == min(misread + 1, 3))
        check("  what looks fine to the repair, and not to the look after it, gets up to three of them", all(ways), ways)
        bad = []
        for last, table, chips in logs:
            p, home, own, new = worn(None, last, table, chips)
            before = all_there(p)
            r, lines = rehearse(p, home, check=True, person=False)
            if not only_said(home, r) or before != all_there(p) or p.storage.repaired or not any("Its storage:" in x and x.endswith(flash.DAMAGED_TABLES) for x in lines):
                bad.append((last, table, chips, r))
        check("  only looking: it says that a repair is needed, and nothing is written", not bad, bad[:2])
        p, home, own, new = worn()
        p.slow = 45
        r, lines = rehearse(p, home, person=False)
        check("  also if the driver has taken 45 seconds to start", r is None and p.main == new and lines.count(flash.SLOW) == 1 and p.storage.repaired == 1, (r, lines))
        bad = []
        for last, table, chips in ((509, False, 1), (510, True, 4)):
            p, home, own, new = worn(None, last, table, chips)
            r, lines = rehearse(p, home, check=True)
            ok = r is None and any("Its storage:" in x and x.endswith("in order") for x in lines)
            p.back = 0
            r, _ = rehearse(p, home)
            if not ok or r is not None or p.main != new or p.storage.lost or p.storage.repaired or not p.looks:
                bad.append((last, table, chips, p.storage.lost, r, lines[-8:]))
        check("  one that has room for one more page and its table is in order", not bad, bad)
        ways = []
        for look in False, True:
            p, home, own, new = scene(orig)
            p.storage.begun, before = True, all_there(p)
            r, lines = rehearse(p, home, check=look)
            ways.append(r is None and lines.count(flash.IN_ORDER) == (not look) and not p.storage.repaired and (
                before == all_there(p) and any("Its storage:" in x and x.endswith("in order after the next start") for x in lines) if look else p.main == new))
        check("it was switched off while it saved something: one start of the player puts that in order, and then all goes on", all(ways), ways)
        p, home, own, new = scene(orig)
        start, p.storage.begun = p.start, True

        def in_vain(mark=False):
            start(mark)
            p.storage.begun, p.storage.tables = not p.storage.repaired, {}
        p.start = in_vain
        r, lines = rehearse(p, home)
        check("  if that does not help, it is repaired", r is None and p.main == new and p.storage.repaired == 1 and lines.count(flash.IN_ORDER) == 1, (r, lines))

        bad = []
        for state, how in itertools.product(("in order", "something was only begun", "a log is full"), ({}, {"check": True}, {"restore": True})):
            full, look = state == "a log is full", "check" in how
            p, home, own, new = worn(today) if full else scene(orig, today)
            p.storage.begun, p.storage.stands, before = state == "something was only begun", True, all_there(p)
            r, lines = rehearse(p, home, person=False, **how)
            fine = only_said(home, r, False) and before == all_there(p) if full and look else r is None  # it was not read yet
            if not fine or p.stuck != 1 or lines.count(flash.NOT_READY) != (not full) or p.storage.lost != ["player"] * (full and look) or \
                    p.storage.repaired != (2 if full and not look else 0):
                bad.append((state, how, p.stuck, p.storage.lost, p.storage.repaired, r))
        check("the driver that can only read never comes to its end: after one start of the player it does. If that would lose something, it is repaired",
              not bad, bad)

        def unfinished(how="waits", request=2, start=None):
            """A player and the computer that has left it like that: trouble at that request to write the system"""
            p, home, own, new = scene(orig, start)
            p.at_write, p.how, p.first_write = request, how, None
            r, _ = rehearse(p, home)
            assert r == "computer stopped" if how == "computer" else flash.UNFINISHED in r, r
            return p, home, own, new
        p, _, own, new = worn(today)
        p.storage.stands, p.storage.hopeless, before, home = True, True, all_there(p), unfinished()[1]
        r, lines = rehearse(p, home, person=False)
        check("  one that is complete, at a computer that has left another player unfinished, and nothing helps: refused as well", says_why(home, r, False) and
              flash.FIRST not in lines and p.stuck == 1 and before == all_there(p), (r, p.stuck, lines[-5:]))
        for what, prepare, lost in (
                ("its storage needs a repair", lambda p: (p.start(True), p.storage.change(False), p.storage.fill(0, 3, 511)), "driver"),
                ("its own start has ended a log of its storage that was too full", lambda p: (p.start(), p.storage.fill(0, 3, 511), p.start()), ""),
                ("nobody can look at its storage", lambda p: (p.start(), setattr(p.storage, "fails", 1)), None),
                ("something was only begun in its storage", lambda p: (p.start(), setattr(p.storage, "begun", True)), None),
                ("something else was only begun there, and all tables are made anew", lambda p: setattr(p.storage, "begun", True), None),
                ("a log is too full, but all tables are made anew anyway", lambda p: p.storage.fill(0, 3, 511), None),
                ("something gets lost when all tables are made anew", lambda p: p.storage.gone.add((0, 3)), "player")):
            for hopeless in (False, True)[:1 + (lost is not None)]:  # lost: who ends something if nothing helps. None: there is nothing to repair
                p, home, own, new = unfinished()
                prepare(p)
                p.storage.hopeless, p.storage.tables, p.back, before = hopeless, {}, 0, list(p.storage.lost)
                r, lines = rehearse(p, home)
                check(f"a player that is not finished, and {what}{', and nothing helps' * hopeless}: it is finished", r is None and p.main == new and p.stuck == 0 and
                      lines.count(flash.FIRST) == hopeless and p.storage.lost == before + [lost] * bool(hopeless and lost) and
                      bool(p.storage.repaired) == (lost is not None and not hopeless), (r, p.stuck, p.storage.lost, p.storage.repaired, lines.count(flash.FIRST)))
        p, home, own, new = unfinished()
        p.storage.gone.add((0, 3))
        p.storage.tables, p.back, before = {}, 0, all_there(p)
        r, _ = rehearse(p, home, check=True)
        check("  only looking: it says that a repair is needed", only_said(home, r, False) and before == all_there(p) and not p.storage.repaired, r)
        for hopeless in False, True:  # who does not know what has happened there does not say yes for its owner
            p, home, own, new = unfinished()
            p.storage.gone.add((0, 3))
            p.storage.tables, p.storage.hopeless, p.back, before, there = {}, hopeless, 0, all_there(p), computer()
            r, _ = rehearse(p, there)
            fine = says_why(there, r, False) and before == all_there(p) if hopeless else r is None and p.main == new
            if hopeless:
                r, _ = rehearse(p, there)  # its own start has done meanwhile what cannot be prevented
            check(f"  at another computer{', and nothing helps: refused with a report. The next time' * hopeless}: it is finished",
                  fine and r is None and p.main == new and p.storage.lost == ["player"] * hopeless, (fine, r, p.storage.lost))
        flash.RUNS, bad = usual, []
        for why in mend.WHY:
            p, home, own, new = scene(orig)
            before, p.storage.fails = all_there(p), why
            r, _ = rehearse(p, home, person=False)
            if mend.WHY[why] not in str(r) or not r.endswith(flash.UNCHANGED) or before != all_there(p):
                bad.append((why, r))
        check("the storage does not answer the look: it is tried three times, and nothing is written", not bad, bad)
        # the driver that writes does not come to its end, so the player restarts. What it reads then is compared with what was read before
        for other, says in (True, flash.OTHER), (False, flash.UNSTEADY):
            p, home, own, new = scene(orig)
            q, start, p.hangs = scene(orig)[0], p.start, [4]
            before = all_there(q if other else p)

            def restarted(mark=False):
                start(mark)
                if other:
                    q.now = q.back = p.now
                    p.__dict__ = q.__dict__
                p.bad_reads = int(not other)
            p.start = restarted
            r, _ = rehearse(p, home, person=False)
            check(f"  {'another player' if other else 'one that gives other answers every time'} is there when the writing begins: "
                  "nothing is written, and it says that", str(r).startswith(says) and r.endswith(flash.UNCHANGED) and before == all_there(p), r)
        bad = []
        for ends_it in ("timer", "watchdog", "person"):
            for n in (1, 40, 90):
                p, home, own, new = scene(orig)
                p.look_hangs, p.ends_it = [n], ends_it
                r, _ = rehearse(p, home)
                if r is not None or p.main != new or p.stuck != 1:
                    bad.append((ends_it, n, p.stuck, r))
        check("the look hangs: it goes on by itself", not bad, bad)
        flash.RUNS = 1

        def cut_in_the_look(case):
            how, k = case
            rng.seed(f"look {a.seed} {case}")
            p, home, own, new = worn(older if k % 2 else None)
            p.storage.gone.add(next((0, i) for i in range(5) if (0, i) not in p.storage.last))
            before, p.cut, p.how, p.obeys = all_there(p), first + k, how, rng.random() < .8
            r, _ = rehearse(p, home)
            fine, p.cut = p.main == new if r is None else before == all_there(p), None  # it may have gone on by itself
            again, _ = rehearse(p, home)
            return None if fine and again is None and p.main == new and "driver" not in p.storage.lost and not p.never_starts else (case, r, again)
        real_look, where = mend.check, []

        def noted(*what):
            where.append(p.ops)
            try:
                return real_look(*what)
            finally:
                where.append(p.ops)
        mend.check = noted
        p, home, own, new = worn()
        p.storage.gone.add(next((0, i) for i in range(5) if (0, i) not in p.storage.last))
        rehearse(p, home)
        mend.check, (first, last) = real_look, where
        which, those = steps(last - first, 8)
        cases = share((how, k) for how in ("cable", "computer") for k in those)
        bad = list(filter(None, spread(cases, cut_in_the_look)))
        check(f"the look and the repair are cut at {which} steps, cable and computer: the next one goes on, and nothing gets lost "
              f"({len(cases)} runs)", not bad, bad[:3])
        p, home, own, new = scene(orig)
        p.state, p.deaf = "recovery", True
        r, lines = rehearse(p, home)
        check("USB is stuck: it is reset, and nobody has to do anything", r is None and p.main == new and not any(flash.HOLD in x for x in lines), r)

        def broken(k):
            rng.seed(f"screen {a.seed} {k}")
            p, home, own, new = scene(orig)
            p.screen_breaks = k
            runs = 0
            while runs < 4:
                runs += 1
                r, _ = rehearse(p, home)
                p.obeys = True
                if r is None:
                    break
            ok = r is None and runs <= 3 and p.main == new and not (home / "player/no-screen").exists()
            return None if ok else (k, runs, r)
        bad = list(filter(None, spread(share(range(1, shown + 1)), broken)))
        check("a screen that breaks the connection: after the second time it goes without", not bad, bad[:5])

        # Every way in which a command can end once a request to write the system has gone out, on this computer and on one that knows
        # nothing of that. Besides, rehearse() lets nobody say then that nothing was written, or that all is as before
        def odd_words(p, home, r, lines):
            """What is wrong with the last sentences, or None"""
            if r in (None, "computer stopped") or p.valid(p.main) or r.endswith(flash.NEVER):
                return None
            reads = sum(x.endswith(" 100%") and "eading the player" in x for x in lines)  # a system that is not complete is read once more
            known = reads > 1 and not p.bad_reads or flash.IN_ORDER in lines or list((home / "player").glob("job*"))
            if reads == 1 and not known:
                known = not r.endswith(flash.AGAIN)
            if flash.OTHER in r:
                return "there is only one player"
            if r.startswith((mend.DANGER, mend.NO_HELP)):
                needs = flash.INSTALLS if r.startswith(mend.DANGER) else flash.UPDATES
                return None if r.endswith(flash.UNREADY.format(needs)) else "it does not say what its storage means for the player, and what helps"
            if known and "cannot start" not in r and flash.DAMAGED not in r:
                return "it does not say that the player cannot start"
            if r.endswith(flash.AGAIN) != (not known):
                return "it knows more than it says, or less"
            if "old Play" in r and known and flash.BY_HAND not in r:
                return "a restart by hand, and there are better ways"
            return None if re.search(f"run the same command|{re.escape(flash.NOCTURNE)} (install|restore|update)'", r, re.I) else "it does not say what to do"

        def command(p, home, what, **more):
            return rehearse(p, home, restore=what == "restore", check=what == "check", **more)

        def finished_there(p, home, new, before):
            """The next runs at that computer put everything right. before: what was said by the command that broke off"""
            r, _ = rehearse(p, home)
            # If not even the first sector is whole, nobody here knows what only this player had in it: then that comes from the usual system
            lost = any("It gets the usual original system" in x for x in before)
            if flash.DAMAGED in str(r):
                lost, r = True, rehearse(p, home, restore=True)[0] or rehearse(p, home)[0]
            wanted = flash.personal(new, p.main[:512]) if lost and p.valid(p.main) else new
            return r is None and p.main == wanted and p.boot_records and not p.never_starts
        requests = (len(image.make(orig)) // 512 + 31) // 32
        lengths = {}
        for what in ("install", "restore", "check"):
            p, home, *_ = unfinished()
            before = p.ops
            command(p, home, what)
            lengths[what] = p.ops - before

        def ends(case):
            request, how, where, what, then, i = case
            rng.seed(f"ends {a.seed} {case}")
            p, home, own, new = unfinished(how, request)
            if where == "other":
                home = computer()
            go_on, at, p.obeys = p.step, p.ops + rng.randrange(lengths[what]) + 1, rng.random() < .8

            def step():
                go_on()
                if p.ops == at:
                    signal.raise_signal(signal.SIGINT)
            if then == "stop":
                p.step = step
            else:
                p.cut, p.how = at, then
            r, lines = command(p, home, what)
            p.cut, p.step = None, go_on
            odd = odd_words(p, home, r, lines)
            return None if not odd and finished_there(p, home, new, lines) else (case, odd, r, lines[-3:])
        ways = "waits", "cable", "computer", "stop"  # the last request is the finishing command
        cases = share((request, how, where, what, then, i) for request in (1, 2, requests // 2, requests, requests + 1)
                      for how in ways[:3] for where in ("this", "other") for what in lengths for then in ways for i in range(2))
        bad = list(filter(None, spread(cases, ends)))
        check("writing broke off, and the next command is cut anywhere, too: what it says is true, and the one after that finishes it "
              f"({len(cases)} runs)", not bad, bad[:3])

        def full_disk(p):
            real, parts.save = parts.save, no_room
            p.undo = lambda: setattr(parts, "save", real)

        def no_room(path, data):
            raise OSError(errno.ENOSPC, "x")
        troubles = {
            "two players": lambda p: setattr(p, "count", 2), "nobody may use it": lambda p: setattr(p, "allowed", False),
            "another program has it": lambda p: setattr(p, "busy", True), "no player": lambda p: setattr(p, "cable", False),
            "its storage takes too long": lambda p: setattr(p, "slow", 61), "its storage does not start": lambda p: setattr(p, "hangs", list(range(1, 999))),
            "nobody can look at its storage": lambda p: setattr(p.storage, "fails", 1), "nothing is read correctly": lambda p: setattr(p, "bad_reads", 1),
            "nothing is written correctly": lambda p: setattr(p, "bad_writes", 1), "its storage needs a repair": lambda p: p.storage.gone.add((0, 3)),
            "nothing helps its storage": lambda p: (p.storage.gone.add((0, 3)), setattr(p.storage, "hopeless", True)),
            "its storage chip is another one": lambda p: setattr(p, "chip_id", bytes(8)),
            "this computer's disk is full": full_disk}

        def trouble(case):
            why, how, where, what = case
            rng.seed(f"trouble {a.seed} {case}")
            p, home, own, new = unfinished(how, rng.randrange(1, requests + 1))
            if where == "other":
                home = computer()
            before = dict(p.__dict__)
            p.undo = lambda: None
            troubles[why](p)
            r, lines = command(p, home, what, person=why != "no player")
            p.undo()
            odd = odd_words(p, home, r, lines)
            for name in ("count", "allowed", "busy", "cable", "slow", "hangs", "bad_reads", "bad_writes", "chip_id"):
                setattr(p, name, before[name])
            p.storage.fails, p.storage.hopeless = 0, False
            p.storage.gone.clear()
            p.storage.tables = {}
            return None if not odd and finished_there(p, home, new, lines) else (case, odd, r, lines[-3:])
        cases = share((why, how, where, what) for why in troubles for how in ways[:3] for where in ("this", "other") for what in lengths)
        bad = list(filter(None, spread(cases, trouble)))
        check(f"  the next command ends for another reason, like {', '.join(list(troubles)[:3])} ({len(cases)} runs)", not bad, bad[:3])

        # interrupted here, continued on a computer that knows nothing
        def elsewhere(k):
            rng.seed(f"other {a.seed} {k}")
            p, home, own, new = scene(orig)
            p.cut, p.how, asked = k, "cable", 0
            if rehearse(p, home)[0] is None:
                return None, 0
            other = computer()
            p.first_write = None  # it looks into the first computer
            r, _ = rehearse(p, other)
            if f"{flash.NOCTURNE} restore" in str(r):
                asked = 1
                r = rehearse(p, other, restore=True)[0] or rehearse(p, other)[0]
                ok = r is None and p.valid(p.main) and p.state != "normal"
            else:
                ok = r is None and p.main == new
            return None if ok and p.boot_records else (k, r), asked
        which, those = steps(ops, 4)
        got = spread(share(those), elsewhere)
        bad, asked = [x for x, _ in got if x], sum(n for _, n in got)
        check(f"cut at {which} steps, and continued on another computer ({asked} times by way of restore)", not bad and asked <= 1, (bad[:5], asked))

        # one computer, two players: the first is left unfinished, the second installed, then the first continued
        p, home, own, new = scene(orig)
        p.first_write = lambda: setattr(p, "cut", p.ops)
        p.how = "cable"
        r = rehearse(p, home)[0]
        assert flash.UNFINISHED in r
        p.first_write, p.main[:512], p.second[:512] = None, ERASED * 512, ERASED * 512
        p.start()
        q, _, _, new_q = scene(orig)
        q.first_write = None
        r = rehearse(q, home)[0]
        check("a second player in between", r is None and q.main == new_q, r)
        r = rehearse(p, home)[0]
        check("the first one keeps its own header fields", r is None and p.main == new and not list((home / "player").glob("job*")), r)

        # every single step, cut both ways, then the same command again
        def cut_at(case):
            start, how, k = case
            rng.seed(f"cut {a.seed} {case}")
            p, home, own, new = scene(orig)
            if start == "nocturne":
                r, _ = rehearse(p, home)
                assert r is None, r
                p.start()
                p.ops = 0
            p.cut, p.how, p.obeys = k, how, rng.random() < .8
            r, _ = rehearse(p, home, restore=start == "nocturne")
            p.cut = None  # it ended before, for another reason
            if r is not None:
                r, _ = rehearse(p, home, restore=start == "nocturne")
            return None if r is None and not p.never_starts and p.main == (own if start == "nocturne" else new) and p.boot_records and (p.makers() if start == "nocturne" else p.nocturnes()) else (case, r)
        which, those = steps(ops, 8)
        cases = share((start, how, k) for start in ("original", "nocturne") for how in ("cable", "computer") for k in those)
        bad = list(filter(None, spread(cases, cut_at)))
        check(f"cut at {which} steps, installing and restoring, cable and computer ({len(cases)} runs)", not bad, bad[:5])

        # Ctrl-C: it says how things are, and the player is left waiting for the computer only if it could not start
        def interrupted(k):
            rng.seed(f"stop {a.seed} {k}")
            p, home, own, new = scene(orig)
            go_on = p.step

            def step():
                go_on()
                if p.ops == k:
                    signal.raise_signal(signal.SIGINT)
            p.step = step
            r, _ = rehearse(p, home)
            waits = p.state == "loader" and not p.guard
            ok = p.main == new if r is None else p.main == own and not waits if r.endswith((flash.UNCHANGED, flash.AGAIN)) else \
                p.main == new and not waits if flash.PICTURE in r or flash.DOUBT in r else flash.UNFINISHED in r
            again, _ = rehearse(p, home) if r else (None, None)
            return None if ok and again is None and p.main == new and p.boot_records and not p.never_starts else (k, r, again)
        cases = share(range(1 + a.seed % 3, ops + 1, 3))
        bad = list(filter(None, spread(cases, interrupted)))
        check(f"Ctrl-C at every third step ({len(cases)} runs)", not bad, bad[:3])

        # the cable comes off for a moment, at every single step
        def goes_on(case):
            start, k = case
            rng.seed(f"goes on {a.seed} {case}")
            flash.RUNS = usual
            p, home, own, new = scene(orig, image.make(orig) if start == "nocturne" else None)
            if start == "nocturne":
                p.state = "recovery"
            p.shows = rng.random() < .6
            p.cut, p.how, p.obeys = k, "cable", rng.random() < .8
            r, lines = rehearse(p, home, restore=start == "nocturne")
            return None if r is None and p.main == (own if start == "nocturne" else new) and p.boot_records and not p.never_starts else (case, r)
        which, those = steps(ops, 8)
        cases = share((start, k) for start in ("original", "nocturne") for k in those)
        bad = list(filter(None, spread(cases, goes_on)))
        check(f"the cable comes off for a moment at {which} steps: it goes on by itself ({len(cases)} runs)", not bad, bad[:5])

        def unlucky(i):
            rng.seed(f"random {a.seed} {i}")
            flash.RUNS = rng.choice((1, usual))
            p, home, own, new = scene(orig)
            p.shows = rng.random() < .6
            for attempt in range(12):
                faulty = attempt < 9
                p.loses = rng.randrange(2) if faulty else 0
                p.bad_reads = rng.choice((0, .01, .1)) if faulty else 0
                p.bad_writes = rng.choice((0, .05, .25)) if faulty else 0
                p.logo_fails = rng.choice((0, .05, .3)) if faulty else 0
                p.cut, p.how, p.obeys = p.ops + rng.randrange(2 * ops) if faulty and rng.random() < .7 else None, rng.choice(("cable", "computer")), rng.random() < .8
                r, lines = rehearse(p, home)
                if not p.boot_records or p.never_starts or r is None and lines[-1] != flash.LATER:
                    break
            alone = flash.ALONE in lines and not p.shows  # it was not seen running, so it has to do without Nocturne's own program
            return None if r is None and p.main == new and p.boot_records and p.nocturnes(0 if alone else None) else (i, attempt, r), attempt + 1
        got = spread(share(range(a.rounds)), unlucky)
        bad, attempts, twice = [x for x, _ in got if x], sum(n for _, n in got), sum(n > 1 for _, n in got)
        check(f"random interruptions, bad reads and bad writes ({a.rounds} players, {attempts} runs, {twice} needed more than one)", not bad, bad[:5])

        if a.parts:
            real = parts.load(a.parts)
            if not real:
                raise SystemExit("the parts are not complete")
            use(real)
            orig, image.ADD = real["original.lfi"], WHOLE
            n = [len(image.parse(img)) for img in (orig, image.make(orig))]
            check(f"real firmware: {n[0]} files are in its list, and {n[1]} with Nocturne: there is room for {image.LINES}", n[0] == image.THEIRS, n)
            p, home, own, new = scene(orig)
            r, _ = rehearse(p, home)
            check("real firmware: installation", r is None and p.main == new and p.boot_records, r)
            p.start()
            p.cut, p.how = p.ops + 2700, "computer"
            r, _ = rehearse(p, home, restore=True)
            check("real firmware: after an interrupted restore it can still be reached", r is not None and p.plugged() == "recovery" and p.boot_records, r)
            r, _ = rehearse(p, home, restore=True)
            check("real firmware: restored exactly", r is None and p.main == own, r)
            r, _ = rehearse(p, home)
            p.start()
            flash.RUNS = usual
            p.cut, p.how = p.ops + 2700, "cable"
            r, _ = rehearse(p, home, restore=True)
            check("real firmware: restored exactly after a loose cable, too", r is None and p.main == own, r)
    print(f"{failed} failed" + (f"; this was part {part} of {of} of all steps" if of > 1 else ""))
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
