#!/usr/bin/env python3
"""The player takes over a new version by itself (os/src/updateapp.c, os/src/nandplace.h): the finished system finds the file in its file system and writes it beside
the disk, on a model of flash chips like those of a real player, and the power goes away at each step of that. After every cut the player's own boot record and the
boot loader start a version, and nothing on the disk may have changed.

  test_writer.py ORIGINAL.lfi BOOTRECORD.bin [--seed N] [--cuts N] [--all] [--only WORD]

--cuts N: so many cuts in each case (40). --all: at every step in every way, which takes an hour or more. BOOTRECORD.bin is the unpacked second boot record. Both files
come from the player's own firmware and are not part of this repository. JOBS=N: so many processes (4). Needs the unicorn package, mkfs.fat and mcopy."""
import argparse
import multiprocessing
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from functools import partial
from pathlib import Path

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

sys.path.insert(0, str(Path(__file__).resolve().parent))
import storage_sim
import test_update as updates
from emulator import watch
from image import ROOT, SEC
from storage_sim import MOVED, Off
from test_update import NEXT, NOTES, REAL, STEP, SYSTEM, TOLD, UNSETTLED_NOW, past

OURS = 6, 7  # the places that the system writes to: os/src/update.h
PAGE = REAL.sectors * SEC
WALL, NET = 0x10F600, b"Nocturne net\1\0\0\0"  # where a program lies; what the safety net begins with
OPEN, SCENE, KEY, TICK, CLOSE = range(1, 6)  # struct app
DOWN, PLAY = 4, 6  # keys.h
PAGES = "about sure asks no-power works restarts says searches".split()  # of updateapp.c
APP_UPDATE, LOOK, MISREAD = int(re.search(r"(\d+):updateapp", (ROOT / "sim/Makefile").read_text())[1]), 128, 131  # PAGE_ in app.h
UPDATED, REPAIRED, NEW_VERSION = 6, 9, 11  # crash.h: why the system has ended
CHANGED = 40  # nand.h: from here on it wants another start
FILE = "Nocturne-99.0.1.nocturne"
WAYS = [("after", 0), *(("half", looks) for looks in range(4)), *(("cells", apart) for apart in (3, 4, 7, 8))]  # what a cut leaves of a step; the last ones: shared()
BUF, ROOM = storage_sim.BUF, 32  # for what is read and written, a page at a time
failed = 0
seed = given = fresh = None  # the versions; and a player that was switched on once, with songs on it. The processes inherit them


def check(what, ok, *more):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, *(() if ok else more), flush=True)


def locals_of(elf, source):
    """the variables and functions that one source file has for itself"""
    out, found, here = subprocess.check_output(["arm-none-eabi-readelf", "-sW", str(elf)], text=True), {}, False
    for f in map(str.split, out.splitlines()):
        if len(f) > 7 and f[3] == "FILE":
            here = f[7] == source
        elif len(f) > 7 and here and f[3] in ("OBJECT", "FUNC"):
            found[f[7]] = int(f[1], 16) & ~1
    return found


def folder(files, sectors=120000):
    """a small file system with these files, {name: contents}, as pages: {page: data}"""
    tmp = tempfile.mkdtemp()
    disk = os.path.join(tmp, "disk")
    with open(disk, "wb") as f:
        f.truncate(sectors * SEC)
    subprocess.run(["mkfs.fat", "-S", "1024", "-s", "4", disk], check=True, stdout=subprocess.DEVNULL)
    for name, data in files.items():
        Path(tmp, "file").write_bytes(data)
        subprocess.run(["mcopy", "-i", disk, os.path.join(tmp, "file"), "::" + name], check=True)
    data = Path(disk).read_bytes()
    shutil.rmtree(tmp)
    return {i // PAGE: data[i:i + PAGE] for i in range(0, len(data), PAGE) if data[i:i + PAGE].strip(b"\0") or i < 8 * PAGE}


class Owner(updates.Player):
    """A player that is switched on, up to the running system, and somebody who uses it. What that does besides the storage and its files is left out"""
    KEPT = storage_sim.Board.KEPT
    NOTHING = "app_draw app_awake app_say app_ask bt_power audio_halt guard_off settings_last delay lasting rtc_keep".split()

    def __init__(self, flash):
        super().__init__(flash, given)
        self.left = None  # how the program has ended the system
        self.stops.update({self.syms[n]: 0 for n in self.NOTHING} | {self.syms["app_alone"]: 1, self.syms["disk_card"]: 0})
        for at in self.stops:
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=at & ~1, end=at & ~1)
        at = self.syms["power_restart"] & ~1
        self.u.hook_add(UC_HOOK_CODE, self.restarts, begin=at, end=at)

    def restarts(self, u, *_):
        self.left = "restart"
        u.reg_write(UC_ARM_REG_PC, updates.BACK | 1)

    def up(self, last=bytes(128), **how):
        """the boot loader, and then the system as start() in shell/startup.c begins it: how the loader has ended"""
        r = self.start(**how)
        if r.what != "system":
            return r
        if (at := self.run(SYSTEM, {self.syms["main"] & ~1: "main"})) != "main":
            raise SystemExit(f"FAIL the system does not start: {at}, {self.why}")
        self.moved = True
        self.code(self.syms["wdt_feed"] & ~1, b"\x70\x47")  # once for each block: that would take longer than all the rest
        self.u.hook_add(UC_HOOK_CODE, partial(storage_sim.Board.words, self), begin=0x114CAA + MOVED, end=0x114CAA + MOVED)
        self.u.hook_add(UC_HOOK_CODE, self.summed, begin=0x1160C8 + MOVED, end=0x1160C8 + MOVED)
        for at, end in self.ours():
            for how in (UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE):
                watch(self.u, how, self.behind, at, end - 1)
        self.w(0x110700, NET)
        self.w(storage_sim.LAST, last)
        self("nand_try", storage_sim.WRITES)
        self.state = self("nand_init")
        self("load_begins")
        self.size = self.r32(self.syms["nand_sectors"])
        return r

    def record(self, how):
        """what this run leaves for the next one: crash.h"""
        return struct.pack("<2I", 0x4E4F4352, how) + self.r(storage_sim.REC + 8, 120)

    # the storage, page by page
    def write(self, page, data):
        self.w(BUF, data)
        if self("nand_write", page * ROOM, len(data) // SEC, BUF):
            raise SystemExit("FAIL the disk takes nothing")

    def read(self, page):
        self.w(BUF, b"\x5a" * PAGE)
        return self.r(BUF, PAGE) if self("nand_read", page * ROOM, ROOM, BUF) == 0 else None

    def lay(self, place, data):
        """an update, or whatever else is to lie in one of the places: the program is loaded"""
        for i in range(0, len(data), PAGE):
            part = data[i:i + PAGE]
            self.w(BUF, part)
            if self("nand_place", (place - OURS[0]) * STEP + i // SEC, len(part) // SEC, BUF):
                raise SystemExit("FAIL the place takes nothing")
        if data[:8] == b"NOCTURNE":  # as the program does it: the head comes last, and there are pages around it that nobody needs
            behind = [(-(-len(data) // PAGE) * ROOM, bytes(PAGE))] * 4
            for sector, page in (*behind, (0, data[:PAGE]), *behind):
                self.w(BUF, page)
                if self("nand_place", (place - OURS[0]) * STEP + sector, len(page) // SEC, BUF):
                    raise SystemExit("FAIL the place takes no head")

    def place(self, place, sectors):
        """what is at the beginning of one of the places"""
        out, at = b"", fresh.first + place * STEP
        for i in range(0, sectors, ROOM):
            self.w(BUF, b"\x5a" * PAGE)
            n = min(ROOM, sectors - i)
            out += self.r(BUF, n * SEC) if self("nand_mapped", at + i, n, BUF, 0) == 0 else b"\xa5" * n * SEC
        return out

    # the program
    def opened(self, looks=0, settings=False):
        """app_begin() in shell/programs.c: what open() says"""
        if not self("app_load", APP_UPDATE):
            raise SystemExit("FAIL the program cannot be loaded")
        self.u.ctl_remove_cache(WALL, WALL + 0x2A00)
        self.program = self.words(WALL, 8)
        self.w(self.syms["app_page"], bytes([looks]))
        self.w(self.syms["app_row"], struct.pack("<I", settings))
        return self.call(self.program[OPEN] & ~1)

    def key(self, k):
        self.w(given.own["shown_t"], struct.pack("<i", -1000))  # somebody has read the page
        return self.call(self.program[KEY] & ~1, k)

    def var(self, name, n=4):
        return int.from_bytes(self.r(given.own[name], n), "little")

    @property
    def shows(self):
        page = PAGES[self.var("page", 1)]
        headline = self.var("headline")
        return page if page != "says" else self.r(headline, 32).split(b"\0")[0].decode()

    def ready(self):
        """does it ask, once it has started? The battery is full"""
        self.w(self.syms["battery_now"], struct.pack("<I", 9))
        if self("store_mount", 1):
            raise SystemExit("FAIL the built-in storage has no file system")
        return self.opened(LOOK) == APP_UPDATE + 1

    def misread(self):
        """start() in shell/startup.c, when the loader has given up a version: does the player start anew for that one, as it is whole?"""
        if self.r32(TOLD + 12):
            self.opened(MISREAD)
        return self.left == "restart"

    def works(self):
        """until it has ended"""
        while self.left is None and self.shows in ("works", "restarts"):
            self.call(self.program[TICK] & ~1)
        return self.left or self.shows

    def take(self):
        """Down, and Play: how it ends"""
        self.opened()
        if self.shows != "asks":
            return self.shows
        self.key(DOWN)
        self.key(PLAY)
        return self.works()

    def go_back(self):
        """in Settings: the version that was installed"""
        self.opened(settings=True)
        if self.shows == "asks":  # about the file that is there: not now
            self.key(PLAY)
        if self.shows != "about":
            return self.shows
        for k in (DOWN, PLAY) * 2:  # back to that one; and, yes, that is sure
            self.key(k)
        return self.works()

    def take_and_start(self):
        """the update, and the start of the new version: that has a file to look at, too. Where the chip has refused something the storage closed before that file could
        be marked. So the new version finds its own one (and would ask here: the files of the build have the number of the build in them). Or the head itself is
        missing: then the version from before starts, and asks about the file once more"""
        end = self.take()
        if end != "restart":
            return end
        self.next, r = p, _ = on(self.f, notes=self.r(NOTES, 16), last=self.record(NEW_VERSION))
        self.f = p.f
        asks, about = p.ready(), p.r(given.own["head"] + 32, 16).split(b"\0")[0].decode()
        if r.told[0] and p.state == 0 and (not asks or self.f.dying and about == r.version):
            return "it runs"
        return "it asks again" if self.f.dying and p.state == 0 and asks and about != r.version else (r, p.state, asks, p.shows)

    def closed(self):
        """Where the chip refuses something the storage closes, and the shell starts the player anew for its sake (store_tick()): the player after that"""
        self("store_rests")
        p, _ = on(self.f, notes=updates.planned(self.r(NOTES, 16)), last=self.record(REPAIRED))
        self.f = p.f
        return p

    def take_again(self):
        """the same, and if the chip refuses something it asks once more"""
        end = self.take()
        if end != "Not saved" or not self("nand_closed"):
            return end
        p = self.closed()
        if not p.ready():
            return "it does not ask again"
        end = p.take()
        self.w(NOTES, p.r(NOTES, 16))
        return end

    def looks_on(self, sectors):
        """somebody looks at the page of the version that runs, until all of it is read: how many sectors that were, and whether it says that a part is damaged"""
        self.opened(settings=True)
        here = next(at for name, at in given.own.items() if name.split(".")[0] == "to_here")
        for _ in range(sectors // 8 + 9):
            self.call(self.program[TICK] & ~1)
            if (read := self.r32(here)) >= sectors or self.var("damaged", 1):
                break
        return self.shows, read, self.var("damaged", 1)

    def hear(self):
        """what became of a version that did not start"""
        self.opened()
        shows = self.shows
        self.call(self.program[TICK] & ~1)
        return shows


def on(flash, notes=bytes(16), last=bytes(128), **how):
    """Switched on, until a version runs: for the sake of its storage the player starts anew by itself, and once if a version was only misread, as in
    shell/startup.c. The player, and how the loader has ended"""
    anew = 0
    for _ in range(9):
        p = Owner(flash).switch_on()
        r = p.up(last=last, notes=notes, **how)
        if p.bad:
            raise SystemExit(f"FAIL the loader: {p.bad[:3]}")
        again = r.what == "system" and not p.state and p.misread()
        if r.what != "system" or (p.state < CHANGED and not again):
            p.anew = anew
            return p, r
        anew += again
        if anew > 1:
            raise SystemExit(f"FAIL the player starts once more for a version that was misread: {r}")
        last = p.record(p.r32(storage_sim.REC + 4) if again else REPAIRED if p.state == 45 else UPDATED)
        notes = updates.planned(p.r(NOTES, 16))
    raise SystemExit(f"FAIL the player starts again and again, for {p.state}")


def small(version, sectors, **head):
    """An update with next to nothing in it. The loader's half says at once that it is not to be started: that is enough for all but the runs"""
    return given.update(version, [("NOCLOAD BIN", b"\x70\x47"), ("NOCNONE BIN", random.randbytes(SEC * sectors))], **head)


class Fresh:
    """Players as they were sold, with songs on them: more cannot be told apart from here on. And versions"""

    def __init__(self):
        flash = updates.factory(given.image)
        p, _ = on(flash)
        self.first = p.r32(updates.FIRST_OF_ALL)
        given.body("98.0.0", runs=True)
        self.runs, self.older, self.new = given.update("98.0.0"), small("97.0.0", 40), small("99.0.1", 330, installed=0)
        self.disk = folder({FILE: self.new, "Song.mp3": random.randbytes(300000)})
        for page, data in self.disk.items():
            p.write(page, data)
        self.flash = p.f
        flash.margin = lambda chip: (REAL.blocks - REAL.blocks // 256 - 29) % 16  # as in test_store.py


def heads(p):
    """{place: which version its head names, or None}"""
    found = {}
    for place in OURS:
        h = p.place(place, 1)
        right = h[:8] == b"NOCTURNE" and zlib.crc32(h[:508]) == struct.unpack_from("<I", h, 508)[0] and struct.unpack_from("<I", h, 28)[0] == given.mark
        found[place] = h[32:48].split(b"\0")[0].decode() if right else None
    return found


class Case:
    """A player before somebody does something to its versions, and what has to be there afterwards"""

    def __init__(self, runs=None, there=(), to=6, new=None, change=None, deed=Owner.take, ends="restart", want=None, notes=bytes(16), empties=0):
        """runs: the place of the update that runs, or None; there: {place: what lies there} before; change(player, disk): what else has happened to it.
        to, new: where the update goes, and which. deed(player): what is done, and how that ends. want({place: version}): which one has to start then,
        if it is not the way to a new version. empties: so many blocks at least, or it is not what this case is for"""
        self.runs, self.to, self.new, self.deed, self.ends, self.notes, self.updates = runs, to, new or fresh.new, deed, ends, notes, not want
        self.disk, self.empties = dict(fresh.disk), empties
        p, _ = on(fresh.flash.twin())
        if new:
            self.disk = folder({FILE: new})
            for page in fresh.disk.keys() | self.disk.keys():
                p.write(page, self.disk.setdefault(page, bytes(PAGE)))
        p.opened()
        for place, data in dict(there).items():
            p.lay(place, data)
        if change:
            change(p, self.disk)
        self.flash = p.f
        self.stays = {place: data for place, data in dict(there).items() if place == runs and not want}
        self.want = want or (lambda heads: to if heads[to] == "99.0.1" else runs)
        self.seen = {}  # pages of the disk that this itself changes: it marks its file
        self.later = self.first = False  # it was one start later that it had what it should; and meanwhile it had the installed version
        self.worn = False  # a block refuses pages
        self.lost, self.gone = None, False  # (block, page) and what was in it, if a cut has taken that, too: shared(); and that was something on the disk
        self.before = self.leads = runs  # what a player takes that is switched on before this, and after it


BROKEN = "one that the loader cannot read to its end"


def cold(flash):
    """What the loader takes when the player is switched on, from the first start on that finds its tables in order: a place, or None. Every byte of that has to
    be right in its eyes, too, or it is BROKEN: it reads with the driver of the boot record, which has its own idea of what is where, and most starts look at the
    beginning only"""
    for _ in range(4):
        p = Owner(flash).switch_on()
        r = p.start(second=True)
        if p.bad:
            raise AssertionError(f"the loader: {p.bad[:3]}")
        if r.what == "second" or r.told[5] != UNSETTLED_NOW:
            break
        on(flash)
    if r.told[0] and Owner(flash.twin()).switch_on().start(second=True, notes=past(whole=True)).told[0] != r.told[0]:
        return BROKEN
    return (r.told[0] - fresh.first) // STEP if r.told[0] else None


def shared(flash, apart):
    """The chip keeps two bits in a cell. So when a page is not finished, one that was written a little earlier may be gone, too: docs/dev/store.md. Returns
    which one, and what was in it"""
    what, block, page, *_ = flash.last
    at = block, page - apart
    if what != "program" or at not in flash.p:
        return None
    lost, extra = flash.p[at]
    flash.p[at] = random.randbytes(len(lost)), random.randbytes(len(extra))
    flash.fail.add(at)
    return at, lost


def after_cut(case, flash, again):
    """What is wrong with a player whose power has gone away, or None. again: the same goes well now"""
    left = flash.twin()
    place = cold(flash)
    p, now = on(flash, ladder=NEXT)  # the installed version, as a button is held: it can look at everything
    if p.state:
        return "the storage", p.state
    found = heads(p)
    want = case.want(found)
    if place != want and place in (None, BROKEN) and (case.worn or case.lost):
        # The power went away before a block that has refused a page was put aside. What the boot record then finds of its log is a matter of chance, at the first
        # start: the installed version, which is somewhere else, may start for once. The same if the table of a log is missing, and with it a page from before
        case.first = True
        place = cold(flash)
        q, _ = on(left)  # and it must not take the head of a version that is whole
        if q.ready():
            q.hear()
        if heads(q) != found:
            return "a version has lost its head", found, heads(q), q.shows
    elif place != want and place in ([case.before] if case.updates else [case.before, case.leads]):
        # The power went away between the last page of all, a head, and the table by which the boot record finds that: the version from before starts once more.
        # Or in the middle of the page that takes a head away, and the boot record cannot read that: the version starts that this leads to, and the driver has the
        # page from before again. Either is whole, and from the next start on it is as it should be
        case.later = True
        place = cold(flash)
    if place != want:
        return "it starts what is in place", place, "and not in", want, found
    if case.updates and found[case.to] == "99.0.1" and p.place(case.to, len(case.new) // SEC)[SEC:] != case.new[SEC:]:
        return "it starts an update that is not whole",
    for at, data in case.stays.items():
        if p.place(at, len(data) // SEC) != data:
            return "what was in place", at
    for page, data in case.disk.items():
        got = p.read(page)
        if got != data and got != case.seen.get(page):
            if case.lost is None or case.lost[1] not in (data, case.seen.get(page)):
                return "the disk, page", page
            case.gone = True
    if case.lost and not case.lost[0][1]:  # the first page says what belongs into a block: the model cannot tell that any more
        for told in flash.wrong, flash.astray:
            told[:] = [w for w in told if w[0] != "no page for this block" or w[1][0] != case.lost[0][0]]
    if flash.wrong:
        return "what no chip allows", flash.wrong[:2]
    if flash.astray:
        return "the boot program", flash.astray[:2]
    if again and case.updates and want != case.to:
        p, _ = on(flash)
        end = p.ready() and case.deed(p)
        if case.worn and end in ("Not saved", "it asks again"):  # what the first try has written is still in the block: so this time it comes to its end before the head, or with it
            p = p.closed() if end == "Not saved" else p.next
            end = p.ready() and case.deed(p)
        if end != case.ends:
            return "the next try", p.shows, end
        r = Owner(p.f).switch_on().start(second=True, notes=p.r(NOTES, 16))
        if r.what != "second" or r.told[0] != fresh.first + case.to * STEP:
            return "after the next try", r
    return None


def cuts(case, name, part, parts, most, all_of_them):
    """every step, in every way: each of so many processes has its own part of that"""
    p, r = on(case.flash, notes=case.notes)
    place, asks = (r.told[0] - fresh.first) // STEP if r.told[0] else None, p.ready()
    if place != case.runs or not (asks or case.deed == Owner.go_back):
        yield f"{name}: the player as it was before", False, r, place, p.shows
        return
    case.before, before = cold(p.f.twin()), p.moment()
    p.f.wrong, done, emptied = [], p.f.programs + p.f.erases, p.f.erases
    random.seed(name)  # what a chip that refuses something makes of it is the same each time
    end = case.deed(p)
    steps, emptied = p.f.programs + p.f.erases - done, p.f.erases - emptied
    q, _ = on(p.f.twin(), ladder=NEXT)
    r = Owner(p.f.twin()).switch_on().start(second=True, notes=p.r(NOTES, 16))
    now = case.leads = (r.told[0] - fresh.first) // STEP if r.told[0] else None
    if part == 0:
        found = heads(q)
        yield f"{name}: without a cut it takes {steps} steps, {emptied} blocks are emptied, and then it starts what it should", (
            end, now, p.f.wrong) == (case.ends, case.want(found), []) and (now == case.to or not case.updates) and emptied >= case.empties, end, now, found, r, p.f.wrong[:3]
    for page in case.disk:
        if (now := q.read(page)) != case.disk[page]:
            case.seen[page] = now
    random.seed(f"{name} {seed} steps")
    every = [(n, way) for n in range(steps) for way in WAYS]
    chosen = every if all_of_them else random.sample(every, min(most, len(every)))
    bad, runs, later, once, gone = [], 0, set(), [], []
    for n, way in sorted(chosen)[part::parts]:
        f = p.again(before)
        f.cut, f.way, f.wrong = n, way if way[0] != "cells" else ("half", random.randrange(4)), []
        p.left = None
        random.seed(name)
        try:
            case.deed(p)
            bad.append((n, way, "it went on"))
            continue
        except Off:
            pass
        f.cut, runs = None, runs + 1
        random.seed(f"{name} {n} {way}")
        case.later = case.first = case.gone = False
        case.lost = shared(f, way[1]) if way[0] == "cells" else None
        try:
            what = after_cut(case, f, runs % 8 == 1)
        except AssertionError as e:
            what = e.args
        if what:
            bad.append((n, way, f.last, *what))
        if case.later:
            later.add(n)
        if case.first:
            once.append(n)
        if case.gone:
            gone.append(n)
        if len(bad) > 3:
            break
    # three steps lead from a head's page to where the boot record looks for it; on the way back there are two heads
    yield f"{name}: the power goes away {runs} times, at one of the {steps} steps each time" + f"; after {sorted(later)} it is one start later that this shows" * bool(
        later) + f"; {len(once)} times, after steps {min(once, default=0)} to {max(once, default=0)}, the installed version starts once" * bool(
        once) + f"; after {sorted(set(gone))} a page of the disk is gone that was written shortly before" * bool(gone), not bad and len(
        later) <= (6 if case.deed == Owner.go_back else 3), *bad


# ---------- the players ----------

def first():
    return Case()


def void():
    """An earlier one was cut short"""
    data = bytearray(small("98.5.0", 200))
    data[:8] = bytes(8)
    return Case(there={6: bytes(data)})


def running():
    return Case(runs=6, there={6: fresh.runs}, to=7)


def older():
    return Case(runs=7, there={6: fresh.older, 7: fresh.runs})


def large():
    """It takes both places, and in each there is one that belonged to another installation"""
    there = {place: small("97.0.0", 40, installed=given.mark ^ 1) for place in OURS}
    return Case(there=there, new=small("99.0.1", 4300, installed=0))


def in_use(runs=None):
    """All logs of each chip are taken: the first page of the update has to wait until one of them was merged. The version that runs has none any more"""
    def change(p, disk):
        block = REAL.pages  # of the disk: pages
        for n in range(4 * 15):
            page = 8 * block + n * block + random.randrange(block)
            disk[page] = random.randbytes(PAGE)
            p.write(page, disk[page])
    return Case(runs=runs, there={runs: fresh.runs} if runs else {}, to=7 if runs else 6, change=change, empties=2)


DATA, LIST = 4, 12  # kinds of pages: of a log; and those that list all logs, two for each page of data


def nearly_full(kind=DATA):
    """There have been many: the log of the places, with the version that runs in it, has room for a part of the next one. Then it is merged. Or it is the block with the
    lists that has room for some more"""
    def change(p, disk):
        p.lay(6, fresh.runs)
        while True:
            p.lay(7, bytes(8) + random.randbytes(PAGE - 8))
            if next(page for what, _, page, extra in reversed(p.f.steps) if what == 1 and extra[1] >> 4 == kind) > REAL.pages - 24:
                break
    return Case(runs=6, there={6: fresh.runs}, to=7, change=change, empties=2 if kind == DATA else 1)


def written(flash):
    """All that is written for the update up to the head, and from there on: (block, page) each. For a page of ours that is the page, its table, and two of the lists"""
    p, _ = on(flash.twin())
    p.ready()
    p.f.steps = []
    p.take()
    pages = [step[1:3] for step in p.f.steps if step[0] == 1]
    head = max(i for i, at in enumerate(pages) if p.f.p.get(at, (b"",))[0][:8] == b"NOCTURNE")
    return pages[:head], pages[head:head + 4 * 5]


def refuse(flash, block, first):
    """This block takes no more pages from that one on"""
    flash.refuses = lambda what, b, page: what == "program" and b == block and page >= first
    flash.dying = {block: (first, True)}


def worn(runs=None, behind=False):
    """The block that the update goes to takes no more pages from some page on: what it has goes to another one, and it is put aside. behind: only from the head's
    table on. Nobody can read that back then, but the new version is complete, and starts"""
    case = Case(runs=runs, there={runs: fresh.runs} if runs else {}, to=7 if runs else 6, empties=2, **dict(
        new=given.update("99.0.1", installed=0), deed=Owner.take_and_start, ends="it runs") if behind else dict(deed=Owner.take_again))
    before, after = written(case.flash)
    block = after[0][0]
    refuse(case.flash, *random.choice([at for at in (after[1:] if behind else before) if at[0] == block]))
    case.worn = True
    return case


def late():
    """From the head on the chip may refuse what it likes, in the update's block or in the one with its lists: either the new version starts, or the head itself was
    refused, and the one from before asks once more. Cuts beside that are for test_store.py"""
    case = Case(runs=6, there={6: fresh.runs}, to=7, new=given.update("99.0.1", installed=0))
    _, after = written(case.flash)
    for n in 0, 1, *sorted(random.sample(range(2, len(after)), 4)):
        refuse(flash := case.flash.twin(), *after[n])
        p, _ = on(flash)
        ends = [p.ready() and p.take_and_start()]
        if n == 0:
            ends.append(p.next.take_and_start())
        yield f"late: page {n} from the head on is refused, in block {after[n][0]}: " + ("it asks once more, and then the new version runs" if n == 0 else "the new version runs"), (
            ends, p.f.wrong) == (["it asks again", "it runs"] if n == 0 else ["it runs"], []), ends, p.f.wrong[:3]


def whole():
    """A complete one, and its first start, with all that this writes, belongs to it"""
    return Case(new=given.update("99.0.1", installed=0), deed=Owner.take_and_start, ends="it runs")


def back():
    """In Settings, the way back to the installed version: both heads go, that of the running one last"""
    return Case(runs=6, there={6: fresh.runs, 7: fresh.older}, deed=Owner.go_back, want=lambda heads: 6 if heads[6] else 7 if heads[7] else None)


def songs():
    """Not an update: one runs while the listener's songs are stored. All logs are taken, so for each song another one is merged, and the second of these is the one with
    the version that runs"""
    pages = random.sample(range(9 * REAL.pages, 60 * REAL.pages), 90)
    data = {page: random.randbytes(PAGE) for page in pages}

    def change(p, disk):
        for page in pages:
            disk.setdefault(page, bytes(PAGE))
            p.write(page, disk[page])
        for place, what in ((7, fresh.older), (6, fresh.runs)):  # now its log is the newest one
            p.lay(place, what)

    def store(p, some):
        for page in some:
            p.write(page, data[page])
        return "stored"
    case = Case(runs=6, there={6: fresh.runs, 7: fresh.older}, change=change, ends="stored", want=lambda heads: 6, empties=4)
    p, _ = on(case.flash.twin())
    lies = lambda: {at for at, (page, _) in p.f.p.items() if page and page[:SEC] == fresh.runs[:SEC]}  # where its first page is in the chips
    there, left = lies(), []
    for n, page in enumerate(pages):
        emptied = p.f.erases
        flash = p.f.twin()
        store(p, [page])
        if p.f.erases > emptied:
            left.append((n, flash))
        if lies() != there:
            break
    first, case.flash = left[-2]
    case.disk.update({page: data[page] for page in pages[:first]})
    case.deed = partial(store, some=pages[first:left[-1][0] + 4])
    return case


def unwanted():
    """One was given up after three starts. Its head goes, and the older one stays"""
    return Case(runs=6, there={6: fresh.runs, 7: small("98.0.7", 40)}, deed=Owner.hear, ends="It went back", notes=past(below="98.0.7", whole=True),
                want=lambda heads: 7 if heads[7] else 6)


CASES = {"the first update": first, "after one that was cut short": void, "from one update to the next": running, "over an older one": older,
         "one that is large": large, "with a storage in use": in_use, "with a storage in use, and one runs": partial(in_use, 6),
         "after many others": nearly_full, "after many others, with the lists": partial(nearly_full, LIST),
         "with a worn block": worn, "with a worn block, and one runs": partial(worn, 6), "with a worn block, behind the head": partial(worn, 6, True),
         "with the first start": whole,
         "back to the installed version": back, "one that did not start": unwanted, "songs are stored": songs}


def years():
    """One after the other, each time a system that really runs, and the disk is formatted and filled anew in between"""
    p, r = on(fresh.flash.twin())
    place, disk = None, {}
    for turn, version in enumerate(("98.0.1", "98.0.2", "98.0.3", None, "98.0.4", "98.0.5")):
        if version:
            given.body(version, runs=True)
            data = given.update(version, installed=0)
            files = folder({f"Nocturne-{version}.nocturne": data, "Song.mp3": random.randbytes(200000)})
            for page in files.keys() | disk.keys():
                p.write(page, files.setdefault(page, bytes(PAGE)))
            disk = files
        next = None if not version else 7 if place == 6 else 6
        asked = p.ready()
        end = p.take() if version else p.go_back()
        changed = {page for page in disk if p.read(page) != disk[page]}  # its file is marked
        disk = {page: p.read(page) for page in disk}
        p, r = on(p.f, notes=p.r(NOTES, 16), last=p.record(NEW_VERSION))
        now = (r.told[0] - fresh.first) // STEP if r.told[0] else None
        same = [page for page in disk if p.read(page) != disk[page]]
        yield f"{turn + 1}: {f'{version} runs' if version else 'back to the installed version'}, and the disk is as it was", (
            asked, end, now, r.version, p.state, same, p.f.wrong) == (bool(version), "restart", next, version or given.version, 0, [], []) and len(changed) <= 2, (
            asked, end, now, r, p.state, same[:4], p.f.wrong[:2], changed)
        if version:
            looks = p.looks_on(len(data) // SEC)
            yield f"{turn + 1}: its page reads all of it, and finds nothing wrong", looks == ("about", len(data) // SEC, 0), looks, len(data) // SEC
        p.w(NOTES, bytes(16))  # a minute has passed
        place = now


def headless():
    """The version that runs has lost its head since the loader has read that. Nobody knows then how far it reaches: so there is no place for another one, and nothing in
    the places changes"""
    wrong = bytearray(fresh.runs[:PAGE])
    wrong[40] ^= 1
    for what, page in ("zeros in its place", bytes(SEC) + fresh.runs[SEC:PAGE]), ("one wrong bit in it", bytes(wrong)):
        p, _ = on(Case(runs=6, there={6: fresh.runs}, to=7).flash)
        p.opened()
        p.w(BUF, page)
        if p("nand_place", 0, ROOM, BUF):
            raise SystemExit("FAIL the place takes nothing")
        every = lambda: [p.place(place, len(fresh.runs) // SEC + 5 * ROOM) for place in OURS]
        before = every()
        tells, says = p.ready(), p.take()
        now = [place for place, was, is_ in zip(OURS, before, every()) if is_ != was], tells, says, p.f.wrong
        yield f"headless: {what}: there is no room for a new version, and both places stay as they are", now == ([], True, "No room", []), now
        if now[0]:
            continue  # the version that runs may not find its own programs any more
        p.opened(settings=True)
        p.key(PLAY)
        yield f"headless: {what}: the page offers the way back", (p.shows, p.var("damaged", 1), p.var("rows")) == ("about", 1, 2), p.shows


def copied():
    """The same version is in both places, and a part of the copy in the last one is damaged: the loader gives that up, and starts the
    other one. Its number is the same. So the version that runs must not take its own head for that of the one that was given up"""
    hurt = bytearray(fresh.runs)
    hurt[-700] ^= 1
    p, r = on(Case(runs=6, there={6: fresh.runs, 7: bytes(hurt)}).flash, notes=past(whole=True))
    its_place = fresh.first + 6 * STEP
    yield "copied: the loader gives up the damaged copy, and starts the other one", (
        r.told[0], r.told[3]) == (its_place, updates.number("98.0.0")), r
    asks, shows = p.ready(), p.hear()
    yield "copied: nobody hears that this version did not start, as it runs: not a second start, either", (
        asks, shows, p.anew) == (True, "asks", 0), asks, shows, p.anew  # it asks about the file that is there
    yield "copied: the damaged copy has lost its head, and the version that runs has not", heads(p) == {6: "98.0.0", 7: None}, heads(p)
    p, r = on(p.f)
    yield "copied: so it starts the next time, too", (r.told[0], r.told[3], p.state) == (its_place, 0, 0), r, p.state


def misread():
    """The first look after a cut: the loader may meet wrong pages, by tables that the system puts in order only after that. So it gives up the version
    that runs, which is whole. That one must not lose its head for it. And the player may start anew for that once, and not if there is nothing to be
    had by it: misread() in updateapp.c"""
    place, number, hurt = fresh.first + 6 * STEP, updates.number("98.0.0"), bytearray(fresh.runs)
    hurt[3 * SEC] ^= 1  # in the list of its files
    whole = Case(runs=6, there={6: fresh.runs}).flash
    wrong, pages = whole.twin(), {at: page for at, page in whole.p.items() if page[0] == fresh.runs[:PAGE]}
    wrong.p.update({at: (bytes(hurt[:PAGE]), extra) for at, (_, extra) in pages.items()})

    def start(notes=bytes(16), last=bytes(128)):
        """the loader meets what is wrong, and the system what is there"""
        p = Owner(wrong.twin()).switch_on()
        r = p.up(notes=notes, last=last)
        p.f.p.update(pages)
        return p, r, (r.what, r.told[0], r.told[3], p.state) == ("system", 0, number, 0)

    def went_back(p): return (p.ready(), p.hear(), heads(p)[6]) == (True, "It went back", None)
    for what, counted in ("the loader gives it up", bytes(16)), ("the loader has read all of it, and gives it up", past(whole=True)):
        p, r, given_up = start(counted)
        steps = list(p.f.steps)
        yield f"misread: {what}, and the system can read it: once more", given_up and p.misread(), len(pages), r
        yield "misread: nothing is written for that", p.f.steps == steps, p.f.steps[len(steps):]
        notes, last = p.r(NOTES, 16), p.record(UPDATED)
        q = Owner(whole.twin()).switch_on()
        r = q.up(notes=updates.planned(notes), last=last)
        yield "misread: the loader starts it then", (r.told[0], q.state, q.misread()) == (place, 0, False), r, q.state
        yield "misread: it has its head, and nobody hears of it", (q.ready(), q.hear(), heads(q)[6]) == (True, "asks", "98.0.0"), q.shows, heads(q)
        yield "misread: and the next time is a new one", q.r(NOTES + 8, 8) == bytes(8), q.r(NOTES + 8, 8).hex()
        for how, before in (", nor after a crash", (notes,)), (", nor after a minute", (bytes(8) + notes[8:],)), ("", (updates.planned(notes), last)):
            p, r, given_up = start(*before)
            yield f"misread: given up in spite of that: not again{how}, it went back", (
                given_up, p.misread()) == (True, False) and went_back(p), r, p.shows, heads(p)
    q = Owner(whole.twin()).switch_on()
    r = q.up(notes=notes, ladder=NEXT)
    yield "misread: a button was held, so nobody has looked: the sign stays", (
        r.told[0], q.misread(), q.ready(), q.r(NOTES + 8, 8)) == (0, False, True, notes[8:]), r, q.r(NOTES + 8, 8).hex()
    q = Owner(whole.twin()).switch_on()
    r = q.up()
    yield "misread: the power was gone in between: it starts by itself", (r.told[0], q.state, q.misread()) == (place, 0, False), r, q.state
    p, r, given_up = start(past(below="98.0.0", whole=True))
    yield "misread: three starts of it have failed: it went back at once", (given_up, p.misread()) == (True, False) and went_back(p), r, p.shows, heads(p)
    p, r, given_up = start()
    p("nand_try", storage_sim.READS)
    yield "misread: nothing may be written: then another start brings nothing", (given_up, p.misread()) == (True, False), r
    p = Owner(wrong.twin()).switch_on()
    r = p.up()
    yield "misread: it is damaged indeed: no other start, it went back", (
        r.told[0], r.told[3], p.misread()) == (0, number, False) and went_back(p), r, p.shows, heads(p)


def job(what):
    name, args = what
    results = []
    try:
        for text, ok, *more in globals()[name](*args):
            results.append((str(text), bool(ok), [str(m)[:600] for m in more]))
    except (SystemExit, Exception) as e:  # it would be waited for without an end
        import traceback
        results.append((f"{name} {args} came to an end after {len(results)} checks", False, [repr(e), traceback.format_exc()[-1500:]]))
    return results


def case(name, *args):
    random.seed(f"{name} {seed}")  # the same player in each process, and the same choice of steps
    yield from cuts(CASES[name](), name, *args)


def main():
    global given, fresh, seed
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original", type=Path)
    ap.add_argument("bootrecord", type=Path)
    ap.add_argument("--cuts", type=int, default=40)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    random.seed(a.seed)
    seed = a.seed
    given = updates.Given(a.original, a.bootrecord)
    given.own = locals_of(ROOT / "os/a02os.elf", "updateapp.c")
    fresh = Fresh()
    parts = int(os.environ.get("JOBS", 4))
    jobs = [("case", (name, i, parts, a.cuts, a.all)) for name in CASES if a.only in name for i in range(parts)]
    jobs += [(name, ()) for name in ("years", "late", "headless", "copied", "misread") if a.only in name]
    with multiprocessing.get_context("fork").Pool(parts) as pool:
        for results in pool.imap(job, jobs):
            for text, ok, more in results:
                check(text, ok, *more)
    print("all passed" if not failed else f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
