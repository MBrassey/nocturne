#!/usr/bin/env python3
"""Tries the repair of the storage's tables (tools/mend.py) on a model of the player.

  test_mend.py                                the player's part alone: os/boot/mend.bin reads pages of a made-up storage
  test_mend.py --boot BOOTRECORD --parts DIR  and all of it, with the player's own boot program and storage driver: DIR as in tools/test.sh
               --record RECORD                and whole starts after an installation: the record as it lies in the player, with its picture

[--seed N] [--rounds N] [--installs N]"""
import argparse
import collections
import contextlib
import io
import itertools
import random
import re
import struct
import sys
import tempfile
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bootlogo
import flash
import image
import mend
import net_sim
import parts
import remedy
import screen
import storage_sim
import tables
import try_net
import usb
from emulator import watch
from net_sim import u32
from storage_sim import CHIP, IMG
from tables import BROKEN, EMPTY, GOOD, Page, Shape, Start

REGISTERS = {at: v for at, v in try_net.EXPECTED.items() if v is not None}
SIGNS = {"not ready": 0x10, "takes no byte": 2}  # of the storage's controller, for ever
CLOCK = 0xC0001010
DRIVER, JUMP, BUFFER = 0x11E401, 0x119400, 0x11A000  # where the maker's drivers read and write sectors; free places in the loader's memory
net_sim.CHIP = struct.unpack("<2I", parts.CHIP)  # all that it says of itself: the maker's check of the chip wants to see that
GIVEN, flash.Loader.LIMIT = flash.Loader.LIMIT, 60  # this storage is slower than that of a player, and has more logs that the drivers read page by page
THEIRS, mend.HOME = mend.HOME, None  # where the looks at real players are kept. A test has to name another place before anything can be kept


def kept_elsewhere(path, data, save=parts.save):
    """parts.save(), but nothing of a made-up player gets between those files"""
    assert THEIRS not in path.parents, f"{path} is among the files of real players"
    save(path, data)


parts.save = kept_elsewhere


def theirs():
    """What there is of real players"""
    return {(f.name, f.stat().st_mtime_ns) for f in (THEIRS / "player").glob("*")}


class Player(net_sim.Start):
    """A player in USB recovery, as the computer sees it: with the maker's USB loader, which calls one program after the other. They all run on
    the same processor, with the same memory and storage. panel.bin has its own tests, so what it does is done here without it."""
    def __init__(self, storage, seed=1):
        self.owner = net_sim.Player(storage, [], {}, cable=((0, 1e9),), seed=seed)
        super().__init__(self.owner, None, registers=REGISTERS)
        self.loader, self.answer, self.guard, self.calls, self.pictures, self.gone, self.reports = False, b"", False, [], 0, None, 0
        self.orders, self.which, self.clocks = set(), 0, set()  # what the chips were told, and by which clocks of their controller
        self.commands, self.breaks = 0, None  # so many from the computer; with which one the cable comes off
        watch(self.u, UC_HOOK_MEM_WRITE, self.a_byte, 0xC0150010, 0xC0150013)

    def at_loader(self, *_):  # the storage driver has other things in these places
        pass

    at_system = at_loader

    def asks_storage(self, u, kind, a, n, v, data):
        super().asks_storage(u, kind, a, n, v, data)
        if a & ~3 == 0xC0150004 and self.owner.trouble in SIGNS:
            self.w(0xC0150004, u32(SIGNS[self.owner.trouble]))

    def advance(self, ms):
        self.fed = self.owner.ms  # the timer of panel.bin does that
        super().advance(ms)

    def wr(self, u, kind, a, n, v, data):
        """The model knows by the driver's addresses when a block is emptied and when the chip is told how to try again. Here others do that, so
        it goes by what the chip is told."""
        super().wr(u, kind, a, n, v, data)
        if a == 0xC0150038 and v & 1 and not self.repeated():
            what = self.r32(0xC0150020)
            self.orders.add(what)
            self.clocks.add(self.r32(CLOCK))
            if what == 0xEF:
                self.which = self.r32(0xC0150018)
            elif what == 0xD060:
                self.emptying(u, a, n, None)

    def a_byte(self, u, kind, a, n, v, data):
        if self.r32(0xC0150020) == 0xEF:
            self.levels[self.which] = v

    def program(self, at, seconds):
        """What it returns, or None if it did not come to its end in time"""
        self.owner.until, self.end, self.entry = self.owner.ms + 1000 * seconds, None, at | 1
        self.calls.append((at, self.run(), self.owner.ms))
        return self.u.reg_read(UC_ARM_REG_R0) if self.calls[-1][1] == "the boot program comes to its end" else None

    def job(self):
        what, a, b = struct.unpack("<3I", self.r(screen.JOB, 12))
        if what == screen.CALL:
            assert self.guard and self.r(flash.MARK, 4) == flash.STAY and 100 <= b <= 30000, "a call without the watchdog"
            r = self.program(a, b / 100)
            if r is None:
                self.w(flash.MARK, flash.STAY)
                self.reports += 1
                return b"HUNG".ljust(1004, b"\0")
            at, size = struct.unpack("<2I", self.r(r, 8))
            return self.r(at, size)
        if what in (screen.GUARD_ON, screen.GUARD_OFF):
            was, self.guard = self.guard, what == screen.GUARD_ON
            return b"panel" + bytes([was == self.guard]) + bytes(10)
        if what == screen.PEEK:
            return bytes(8) + self.r(a, 4) + bytes(4)
        if what == screen.RESTART:
            self.gone = self.r(flash.MARK, 4) == flash.STAY
            raise usb.NoReply("the connection broke off")
        assert what in (screen.DRAW, screen.SCREEN_ON), what
        self.pictures += 1
        return bytes(16)

    def sectors(self, what, first, count, data):
        """The loader has the storage driver read or write: not more than 32 sectors at a time"""
        back = b""
        for i in range(0, 1 if what == flash.FINISH else count, 32):
            n = min(32, count - i)
            if what == flash.WRITE:
                self.w(BUFFER, data[512 * i:512 * (i + n)])
            order = (what, 0, 0, 0) if what == flash.FINISH else (what, first + i, n, BUFFER)
            # ldr r4, .. | ldr ip, .. | ldmia r4!, {r0-r3} | bx ip | nop
            self.w(JUMP, struct.pack("<6H6I", 0x4C02, 0xF8DF, 0xC00C, 0xCC0F, 0x4760, 0xBF00, JUMP + 20, DRIVER, *order))
            self.u.ctl_remove_cache(JUMP, JUMP + 64)
            assert self.program(JUMP, 60) is not None, "the storage driver does not come to its end"
            if what == flash.READ:
                back += self.r(BUFFER, 512 * n)
        return back

    def command(self, cdb, out=None, size=0, status=True):
        self.commands += 1
        if self.commands == self.breaks:  # the cable comes off. The watchdog then sees to it that the player goes back to USB recovery
            self.gone = self.r(flash.MARK, 4) == flash.STAY
        if self.gone is not None:
            raise usb.NoReply("the connection broke off")
        if cdb[0] == 0xCC:
            if self.loader:
                raise usb.NoReply("no answer")
            return b"\0CADFUD" + struct.pack(">H", 0x3051) + bytes(9)
        assert cdb[0] == 0xCD, cdb
        cmd, n, addr = struct.unpack("<BIII3x", cdb)[1:]
        if cmd == 0x13:
            self.w(addr, out)
            self.u.ctl_remove_cache(addr & ~3, addr + len(out) + 4 & ~3)
        elif cmd == 0x20:
            assert addr == flash.LOADER and not self.loader
            self.loader = True
        elif cmd == 0x21:
            assert self.loader and addr == screen.CODE, "a program without a time limit"
            self.answer = self.job()
        elif cmd == 0x22:
            return u32(len(self.answer))
        elif cmd == 0x23:
            assert n == len(self.answer) == size <= 16384, "more than the loader sends at once"
            return self.answer
        elif cmd == 0x10:
            return self.sectors(addr >> 24, addr & 0xFFFFFF, n, out)
        else:
            raise AssertionError(f"command {cmd:#x}")
        return b""


def check(ok, what, *more):
    print("PASS" if ok else "FAIL", what, *(() if ok else more), flush=True)
    check.failed += not ok


check.failed = 0


# ---- the player's part alone ----
def made_up(rng):
    """Pages of all kinds in four chips, and which blocks they are in"""
    f, blocks = storage_sim.Flash(32, 512), []
    f.faint = None  # the last page of a block has as many wrong bits as the others. It would have a few more or less each time it is read
    for chip in range(4):
        for block in rng.sample(range(2048), 5):
            blocks.append((chip, block))
            at = CHIP * chip + block
            for page in range(rng.choice((1, 2, 20, 40))):
                f.p[at, page], f.top[at] = (rng.randbytes(16384), rng.randbytes(8)), page
                if rng.random() < .1:
                    f.fail.add((at, page))
                elif rng.random() < .3:  # other pages can be read with another try
                    f.hard[at, page] = {k: rng.choice((None, 1, 2, 3, 4, 5, 6, 7)) for k in rng.sample(range(16), rng.choice((1, 2, 5)))}
                elif rng.random() < .5:  # or have some more wrong bits than others
                    f.pale[at, page] = (rng.randrange(41),) * 2
    return f, blocks


def expected(f, chip, row, size):
    """What the player has to say of this page"""
    at = CHIP * chip + row // 512, row % 512
    if at not in f.p:
        return EMPTY, 0, None, b"\xff" * 8, b"\xff" * 1024 * size
    needs = {k: n for k, n in f.hard.get(at, {}).items() if k < max(size, 2)}
    if at in f.fail or None in needs.values():
        return BROKEN, 7, None, None, None

    def wrong(k):
        """So many bits of this kilobyte are corrected, as the model has it. One that comes by itself is the first one there"""
        bits = (sum(at) + k * (k not in needs)) % 5
        return bits if k else f.pale[at][0] if at in f.pale else max(bits, f.bits(at))
    return GOOD, max(needs.values(), default=0), max(map(wrong, range(max(size, 2)))), f.p[at][1], f.p[at][0][:1024 * size]


class Alone(Player):
    """Only mend.bin, without a computer"""
    def __init__(self, storage, program="mend.bin"):
        super().__init__(storage)
        self.w(flash.CODE, (mend.ROOT / "os/boot" / program).read_bytes())
        self.w(CLOCK, u32(0x211))  # as the maker's driver leaves it at the end of a whole start

    def ask(self, *order, wires=bytes((12, 13, 14, 15))):
        self.w(mend.ORDER, struct.pack("<6I", *order) + wires)
        r = self.program(flash.CODE, GIVEN)
        if r is None:
            return None
        at, size = struct.unpack("<2I", self.r(r, 8))
        return self.r(at, size)

    def around(self):
        """What has to be as it was: the pins, and which chip is meant"""
        return self.r(0xC01C0000, 0x100), self.r(0xC0150000, 4)


def reads(rng, rounds):
    f, blocks = made_up(rng)
    p, bad, pages = Alone(f), [], 0
    before, held = p.around(), (dict(f.p), set(f.fail))
    for i in range(rounds):
        chip, block = rng.choice(blocks)
        size, step = rng.choice((0, 0, 0, 1, 2, 3, 15, 16)), rng.choice((1, 1, 1, 2, 512, -1))
        count = rng.randrange(1, (32752 // (12 + 1024 * size) if size else 60) + 1)
        row = 512 * block + rng.randrange(45)
        count = min(count, (2048 * 512 - 1 - row) // step + 1 if step > 0 else row + 1)
        r = p.ask(mend.LOOK, chip, row, step & 0xFFFFFFFF, count, size)
        name, why, done, last = struct.unpack_from("<4s3I", r)
        if (name, why, done, last, len(r)) != (b"MEND", 0, count, row + (count - 1) * step, 16 + count * (12 + 1024 * size)):
            bad.append((i, name, why, done, last))
            continue
        for k in range(count):
            at = 16 + k * (12 + 1024 * size)
            state, tries, fixed, _ = r[at:at + 4]
            want = expected(f, chip, row + k * step, size)
            got = state, tries, fixed, r[at + 4:at + 12], r[at + 12:at + 12 + 1024 * size]
            pages += 1
            if any(w is not None and w != g for w, g in zip(want, got)):
                bad.append((i, chip, row + k * step, size, want[:4], got[:4]))
    check(not bad, f"{rounds} orders for {pages} pages of a made-up storage: all are as they are in there", bad[:3])
    check((f.p, f.fail) == held and not f.wrong and not f.programs and not f.erases and p.orders == {0x3000, 0xEF} and p.clocks == {0x10},
          "the chips were only told to read, and how to do it once more, all with the slowest clock", f.wrong[:3], p.orders, p.clocks)
    check(not any(p.levels.values()) and p.around() == before, "afterwards all is as before: how the chips read, the pins, which chip is meant",
          p.levels)
    late, wrong = 0, []
    for trouble, why in ("never ready", 1), ("not ready", 2), ("takes no byte", 3), ("a transfer without an end", 4):
        p.owner.trouble, p.owner.early, began = trouble, True, p.owner.ms
        r = p.ask(mend.LOOK, 0, 512 * 7, 1, 500, 0)
        if not r or r[:4] != b"MEND" or struct.unpack_from("<2I", r, 4) != (why, 0) or p.around() != before:
            wrong.append((trouble, r and r[:16].hex(" ", 4)))
        late = max(late, p.owner.ms - began)
        p.owner.trouble = None
        p.w(0xC0150004, u32(0x512))
    check(not wrong and late < 1000 * GIVEN * 2 / 3, f"storage that does not answer: it says which way, after {late / 1000:.1f} of {GIVEN} s at most", wrong)
    good = mend.LOOK, 0, 0, 1, 1, 0
    odd = [good[:i] + (v,) + good[i + 1:] for i, v in ((0, 0), (0, 2), (0, 3), (1, 4), (1, 0xFFFFFFFF), (5, 17), (5, 0xFFFFFFFF))]
    p.orders.clear()
    check(all(struct.unpack_from("<2I", p.ask(*o), 4) == (5, 0) for o in odd) and not p.orders, "other orders are not carried out")


# ---- all of it ----
@contextlib.contextmanager
def plugged(player, kit):
    """The tools talk to this model, and to nothing else. Gives what they say. player.connect: if it can come back after a restart"""
    def opened(u, mode):
        u.h = 1 if mode == usb.RECOVERY and player.gone is None else None
        return bool(u.h)
    ours = {(usb.Usb, "__init__"): lambda u: setattr(u, "h", None), (usb.Usb, "open"): opened, (usb.Usb, "close"): lambda u: setattr(u, "h", None),
            (usb.Usb, "command"): lambda _, *a, **k: player.command(*a, **k), (usb.Usb, "each"): None, (usb.Usb, "reset"): None,
            (flash, "connect"): getattr(player, "connect", lambda *_: False), (flash, "plugged"): lambda: 0,
            (flash, "gone"): lambda _: player.gone is not None,
            (parts, "prepare"): lambda *_: kit}
    theirs, said = {k: getattr(*k) for k in ours}, io.StringIO()
    for (where, name), new in ours.items():
        setattr(where, name, new)
    try:
        with contextlib.redirect_stdout(said):
            yield said
    finally:
        for (where, name), old in theirs.items():
            setattr(where, name, old)


def used(rng, boot, chips, sectors, pages, blocks, rounds=3, bad=(0, 2, 3)):
    """A storage that the original system has used for a while. Some of what it was given begins or ends just where a block does. bad: how many blocks
    of a chip can be bad ones"""
    random.seed(rng.random())
    bad = [CHIP * c + b for c in range(chips) for b in rng.sample(range(60, blocks), rng.choice(bad))]
    f = storage_sim.factory(sectors, pages, chips, blocks, {}, boot, rng.sample(range(5, 64), 2 * IMG) if rng.random() < .5 else None, bad)
    # the maker's driver waits for ever for a last page that is as weak as the model makes some. That would be no player that is in use
    f.refuses, f.faint = lambda *_: False, None
    for i in range(rounds):
        m = storage_sim.Maker(f, {}, boot, chips, blocks)
        n = m.disk()
        for k in range(rng.randrange(1, 25)):
            at = rng.randrange(n - 1 if rng.random() < .6 else min(n - 1, 8 * f.per))
            size = rng.choice((1, sectors, 3 * sectors, f.per // 2, f.per, 2 * f.per + 3))
            if rng.random() < .3:
                at = -m.user % f.per + f.per * rng.randrange(1, n // f.per - 2)
                size = sectors * rng.choice((1, 2, 3, pages // 2, pages - 2, pages - 1, pages, pages + 1, 2 * pages + 1))
            size = min(size, n - at)
            m.save(at, struct.pack("<II", at, 100 * i + k) * (64 * size))
        if rng.random() < .7:
            m.leave()
    f.programs, f.erases, f.wrong, f.theirs = 0, 0, [], []
    return f


def look(storage, kit, folder, dark=False, breaks=None):
    """mend.py --look on this storage: (the player afterwards, what was said)"""
    p = Player(storage)
    p.breaks = breaks
    with plugged(p, kit) as said:
        mend.HOME = folder
        r = mend.main(["--look"] + ["--dark"] * dark)
    return p, r, re.sub(r"\r[^\n]*?%", "", said.getvalue())


def last_file(folder):
    return max((folder / "player").glob("tables-*.zip"), key=lambda f: f.stat().st_mtime)


def same(a, b):
    return a.p == b.p and a.fail == b.fail and not b.programs and not b.erases and not b.wrong


def hard_to_read(rng, path):
    """Pages near the limit in such a file: whose they are, whether they still count, and whether they are the last ones in their blocks"""
    pages, _ = mend.unpack(path)
    pages.known.update({at: p._replace(fixed=0, tries=0) for at, p in pages.known.items()})
    cases, wrong = [], []
    newer, last, neither = ". Something newer has taken its place.", ". It is the last one so far in its block, and gets better when the next one is written.", "."

    def case(chip, block, page, name, rest):
        cases.append((chip, 512 * block + page, f"chip {chip} block {block} page {page}: {name}{rest}", rest))
    for c in range(4):
        start = Start(pages.chip(c), only_read=True)
        for t, name in (start.directory, "directory"), (start.list, "list"), (start.parts[len(start.parts) - 1], "part of the map"):
            case(c, t.block, t.page, "the " + name, last if t.page < 511 else neither)
            if t.page > 1:
                case(c, t.block, 2 * rng.randrange(t.page // 2), "the " + name, newer)
        for log in start.logs[:14]:
            said = {q: p.beside for q in range(512) if log and (p := pages.known[c, 512 * log.block + q]).state == GOOD}
            for is_table in False, True:
                those = [q for q, beside in said.items() if (beside[0] >> 12 == tables.LOG) is is_table]
                for q in {*rng.sample(those, min(2, len(those))), *those[-1:]}:
                    old = any(r > q and (is_table or said[r][2] & 0xFFF == said[q][2] & 0xFFF) for r in those)
                    case(c, log.block, q, "the table of the " * is_table + f"changes in block {log.number} of the disk",
                         newer if old else last if q == max(said) < 511 else neither)
        songs = [i for i, b in enumerate(start.map) if pages.known[c, 512 * b].state == GOOD]
        for i in rng.sample(songs, min(2, len(songs))):
            case(c, start.map[i], 0, f"block {i} of the disk", last if pages.known[c, 512 * start.map[i] + 1].state == EMPTY else neither)
        if c == 0:
            case(c, start.image[0], 0, "block 0 of the system", neither)
    for c, row, words, _ in cases:  # one at a time
        was = pages.known[c, row]
        for fixed in 39, 30:
            pages.known[c, row] = was._replace(fixed=fixed)
            first, *more = itertools.islice(mend.told(pages), 3)
            if f"had {fixed} wrong bits" not in first or [x for x in more if "Hard" in x] != [f"  Hard to read, with 39 wrong bits: {words}"] * (fixed == 39):
                wrong.append((fixed, words, first, more))
        pages.known[c, row] = was
    kinds = collections.Counter(rest for *_, rest in cases)
    check(not wrong and min(kinds[rest] for rest in (newer, last, neither)) > 1, f"{len(cases)} pages, each as if it was hard to read: it says whose it is, "
          "whether it still counts, and whether it is the last one in its block", wrong[:3], kinds)


def looks(rng, boot, kit, folder):
    full = None
    while full is None:  # one of the disk's blocks in the second chip has to be written to its end: beyond()
        f = well_used(rng, boot)
        full = next((b for b, top in f.top.items() if b // CHIP == 1 and top == 511 and f.p[b, 0][1][1] == 0x49), None)
    before = f.twin()
    p, r, said = look(f, kit, folder)
    well = r == 0 and "Nothing is wrong" in said and "WRONG" not in said and "Nothing was written" in said and p.gone is False
    check(well and same(before, f) and p.pictures > 50 and not p.reports, "a storage in use: nothing is wrong, nothing is written, and the player "
          f"starts again; {p.owner.ms / 1000:.0f} s on the player, {p.commands} commands", r, said[-600:], p.gone)
    check(p.orders <= {0x90, 0xFF, 0x3000, 0xEF}, "the chips are only asked who they are, told to begin afresh, and to read", p.orders)
    with contextlib.redirect_stdout(io.StringIO()) as again:
        mend.main(["--show", str(last_file(folder))])
    check(all(line in said for line in again.getvalue().splitlines()[1:]), "the file says the same", again.getvalue()[:300])
    pages, about = mend.unpack(last_file(folder))
    for c, row in [at for at in pages.known if at[1] % 512 >= 504 and pages.chip(at[0]).kind(at[1] // 512) is None]:
        del pages.known[c, row]  # an earlier look did not read these: whether a block that looks like a bad one holds songs all the same
    (folder / "older.zip").write_bytes(mend.pack(pages, about))
    with contextlib.redirect_stdout(io.StringIO()) as older:
        r = mend.main(["--show", str(folder / "older.zip")])
    check(not r and older.getvalue().splitlines()[2:] == again.getvalue().splitlines()[2:], "so does a file of an earlier look, which lacks some pages", r,
          older.getvalue()[:300])
    hard_to_read(rng, last_file(folder))
    p, r, more = look(f, kit, folder, dark=True)
    alike = more.split("\n\nKept")[0].strip() == said.split("\n\nKept")[0].strip()
    check(r == 0 and alike and not p.pictures and p.gone is False, "with --dark it says the same, and the display is left alone", r, p.pictures)

    def first(kind, chip=0):
        """The first block of a chip that says it holds such a table"""
        return min(b for b in range(chip * CHIP + 5 * (not chip), chip * CHIP + 64) if f.p.get((b, 0), (0, bytes(8)))[1][1] >> 4 == kind)

    def changed(kind, how, chip=0):
        """The last page of the first table of this kind is another one: how(page, extra bytes)"""
        g = f.twin()
        block = first(kind, chip)
        at = block, g.top[block]
        g.p[at] = how(*g.p[at])
        return g

    def summed(data, extra):
        return data, extra[:2] + struct.pack("<H", sum(struct.unpack("<512H", data[:1024])) & 0xFFFF) + extra[4:]

    def broken(data, extra):
        return bytes(1024) + data[1024:], extra

    def nonsense(data, extra):  # changes in number 0 of the disk, and they are in no block
        return summed(struct.pack("<4H", 0, 0xFFFF, 0, 0) + data[8:], extra)

    def beyond(data, extra):  # changes that have to be put into the disk at once, but far behind its end
        return summed(struct.pack("<4H", 0x3000, full - CHIP, 511, 0) + data[8:], extra)

    def emptied(*kinds):
        g = f.twin()
        for block in {b for b, q in f.p if q == 0 and f.p[b, 0][1][1] >> 4 in kinds and (b >= CHIP or b >= 5)}:
            g.empty(block)
        return g

    def weak():
        g = f.twin()
        g.hard = {(b, g.top[b]): {0: 3} for b in (first(9), first(12))}
        return g
    for g, stays, words, name in (
            (changed(12, broken), True, ("List, in block", "WRONG, the sum of its last page is wrong", "makes all tables of this chip anew"),
             "the list is damaged"),
            (changed(9, broken, 2), True, ("Directory, in block", "WRONG", "makes all tables of this chip anew"),
             "the directory of the third chip is damaged"),
            (changed(12, nonsense, 1), False, ("Cannot be: ", "which does not exist", "takes them as they are"),
             "the list of the second chip has nonsense in it that the boot program does not notice"),
            (changed(12, beyond, 1), True, ("STANDS STILL", "the disk ends before that"), "the same with nonsense that it cannot get past"),
            (emptied(9, 10, 11, 12), True, ("no directory was found", "no list was found"), "no tables at all"),
            (weak(), False, ("2 needed another try",), "two tables can only be read at the third try")):
        was = g.twin()
        p, r, said = look(g, kit, folder)
        verdict = "Nothing is wrong" if name.startswith("two tables") else "Something is wrong"
        check(r == 0 and p.gone is stays and same(was, g) and all(w in said for w in (*words, verdict)), f"{name}: it says so, and " +
              ("the player stays in USB recovery" if stays else "the player starts again"), r, p.gone, said[-1500:])
    ends, wrong = p.commands, []
    for at in sorted(rng.sample(range(3, ends), 6)):
        g = f.twin()
        p, r, said = look(g, kit, folder, breaks=at)
        if r != 1 or not same(f, g) or not ("USB recovery" in said or said.strip().endswith("not connected any more.")):  # that while connecting
            wrong.append((at, r, said[-300:]))
    check(not wrong, f"the cable comes off at 6 of the {ends} commands: it says so, and nothing is written", wrong[:2])


# ---- the look before an installation
def straight(f):
    """The storage's pages without a player in between"""
    def read(chip, row, step, count, size):
        out = []
        for at in ((CHIP * chip + r // f.ppb, r % f.ppb) for r in range(row, row + step * count, step)):
            data, extra = f.p.get(at, (b"\xff" * 16384, b"\xff" * 8))
            out.append(Page(EMPTY if at not in f.p else BROKEN if at in f.fail else GOOD, 0, 0, struct.unpack("<4H", extra), data[:1024 * size]))
        return out
    return mend.Pages(Shape(4, 2048, f.ppb, 2 * IMG), read)


def on_disk(f, first=2):
    """{(chip, number of the disk's block): {page: what is in it}}, as the tables say; None if they do not count. Without the first two blocks:
    those are not for songs, and an installation writes there, too. And without pages where all bits are set: a copy also has those that nothing
    was ever written to. Of a page that cannot be read nobody knows what it says of itself"""
    out = {}
    for c in range(4):
        start = Start(straight(f).chip(c), only_read=True)
        if start.anew or start.stuck:
            return None
        for i, block, is_log in [(i, b, False) for i, b in enumerate(start.map)] + [(x.number, x.block, True) for x in start.logs[:14] if x]:
            for page in range(f.top.get(CHIP * c + block, -1) + 1):
                data, extra = f.p.get((CHIP * c + block, page), (b"", bytes(8)))  # in between there may be some that only look empty
                kind, _, third, _ = struct.unpack("<4H", extra)
                if kind >> 12 == 4 and (c or i >= first) and (CHIP * c + block, page) not in f.fail:
                    out.setdefault((c, i), {})[third & 0xFFF if is_log else page] = data
    out = {at: {page: data for page, data in pages.items() if data.strip(b"\xff")} for at, pages in out.items()}
    return {at: pages for at, pages in out.items() if pages}


def log_so_full(f, block, number, how, last, disk=True):
    """Another log in the place of this one. how: "in order", "mixed", "table" (mixed, and its table in the last page), "few" different pages"""
    first, kind = f.p[block, 0][1], 0x48 if disk else 0x40
    f.empty(block)
    where, pages = [0xFFFF] * 512, last + (how != "table")
    for page in range(pages):
        at = {"in order": page, "few": page % 3}.get(how, page ^ 1 if page ^ 1 < pages else page)
        where[at] = page
        third = at | struct.unpack_from("<H", first, 4)[0] & 0xF000
        f.p[block, page] = struct.pack("<II", block, page) * 2048, struct.pack("<4H", kind << 8 | 0xFF, number, third, 0)
    if how == "table":
        f.p[block, last] = struct.pack("<512H", *where).ljust(16384, b"\0"), struct.pack("<4H", (kind + 0x90) << 8 | 0xFF, sum(where) & 0xFFFF, 0, 0)
    f.top[block] = last


def in_the_list(f, chip, change):
    """change(numbers) in the list of logs and empty blocks"""
    start = Start(straight(f).chip(chip), only_read=True)
    at = CHIP * chip + start.list.block, start.list.page
    data, extra = f.p[at]
    v = list(struct.unpack("<512H", data[:1024]))
    change(v)
    f.p[at] = struct.pack("<512H", *v) + data[1024:], extra[:2] + struct.pack("<H", sum(v) & 0xFFFF) + extra[4:]


def being_changed(f, at):
    f.p[at, f.top[at] + 1] = bytes(16384), f.p[at, 0][1]
    f.top[at] += 1


def all_logs(rng, f):
    """The list gets as many logs of the disk as it has room for. If the tables are made anew, and something else looks like a log, one of them can go"""
    start = Start(straight(f).chip(0), only_read=True)
    numbers = {log.number for log in start.logs[:14] if log}
    others = [n for n, b in enumerate(start.map) if n > 1 and n not in numbers]
    others = sorted(rng.sample(others, len(others)), key=lambda n: (start.map[n], 0) in f.p)  # those with something in them are taken first

    def change(v):
        for i in [i for i in range(14) if v[4 * i] == 0xFFFF]:
            number, at, last = others.pop(), min((k for k in range(64, 104) if v[k] != 0xFFFF), key=lambda k: v[k]), rng.randrange(2, 400)
            block, age = v[at], struct.unpack("<4H", f.p.get((start.map[number], 0), (0, b"\xff" * 8))[1])[2]
            f.p[block, 0] = b"", struct.pack("<4H", 0x48FF, number, age + 0x1000 & 0xF000, 0)
            log_so_full(f, block, number, "in order", last)
            v[4 * i:4 * i + 4], v[at], v[at + 40] = [number, block, last, 0], 0xFFFF, 0xFFFF
    in_the_list(f, 0, change)


def old_songs(rng, f, bare=False):
    """A worn block that cannot be emptied has an old version of a block of the disk. The player's system has put it aside: the list says that it was
    emptied so often that nobody takes it. bare: nothing is in that block of the disk any more. Returns the block, and what it has"""
    start, said = Start(straight(f).chip(0), only_read=True), []
    number = rng.choice([n for n, b in enumerate(start.map) if (b, 0) not in f.p] if bare else
                        [log.number for log in start.logs[:14] if log] * 2 + [n for n, b in enumerate(start.map) if (b, 0) in f.p])
    age = struct.unpack("<4H", f.p.get((start.map[number], 0), (0, b"\xff" * 8))[1])[2] >> 12  # as an empty one: one before the first log
    older, pages = rng.choice((-1, -1, 0, 1) if bare else (0, 1, 1, 2, 3)), rng.choice((1, 300, 512))  # -1: as the first log of an empty one

    def change(v):
        free = [i for i in range(40) if v[64 + i] != 0xFFFF]  # the boot program goes by the order of the blocks, and only takes so many logs
        i = max(free, key=lambda i: v[64 + i]) if bare and rng.random() < .5 else rng.choice(free)
        v[104 + i] = rng.choice((0x7FFD, 0x7FFE))
        said.append(v[64 + i])
    in_the_list(f, 0, change)
    for page in range(pages):
        f.p[said[0], page] = rng.randbytes(16) * 1024, struct.pack("<4H", 0x48FF, number, (age - older & 15) << 12 | page, 3)
    f.top[said[0]] = pages - 1
    return said[0], f"{pages} pages of block {number} of the disk{', which is empty' * bare}, {older} versions older"


def anew(f, boot, chips=(0,)):
    """The start in which all tables of these chips are made anew: for the first chip the second one after each installation, as the first one copies
    the system, and leaves the list as one that is being changed"""
    for chip in chips:
        being_changed(f, CHIP * chip + Start(straight(f).chip(chip), only_read=True).list.block)
    boots(f, boot)


def does_harm(f, boot, disk):
    """Whether that start takes something away from this disk, or puts something there, or writes a page where it does not belong. The boot program never
    sets that address, so it is chance where such a page goes, and with most contents of the memory nobody would see it"""
    f.memory, before = b"\x5a" * 0x8000, len(f.theirs)
    anew(f, boot)
    return on_disk(f) != disk or len(f.theirs) > before


def few_empty(v):
    """The list has 26 logs and empty blocks, and six of those do not exist: that is how the player's system leaves a chip with many bad ones"""
    logs, blocks = sum(v[4 * i] != 0xFFFF for i in range(16)), [i for i in range(40) if v[64 + i] != 0xFFFF]
    for n, i in enumerate(blocks):
        v[64 + i], v[104 + i] = (v[64 + i], v[104 + i]) if n < 20 - logs else (0xFFFE, 0x7FFF) if n < 26 - logs else (0xFFFF, 0xFFFF)


def not_empty(rng, f, often):
    """One of the blocks in the list of empty ones has pages of the disk's first block in it. often: how many times it was emptied, says the list"""
    def change(v):
        i = rng.choice([i for i in range(40) if v[64 + i] != 0xFFFF])
        v[104 + i], pages = often, rng.choice((1, 2, 300, 512))
        for page in range(pages):
            f.p[v[64 + i], page] = rng.randbytes(16384), struct.pack("<4H", 0x48FF, 0, page, 3)
        f.top[v[64 + i]] = pages - 1
        if rng.random() < .5:
            f.fail.add((v[64 + i], pages - 1))  # there the power went away
    in_the_list(f, 0, change)


def almost_complete(f, last):
    """The block of a log in order has taken the place of the old one, with pages up to this one. The old one has all of them. Returns the number of
    this piece of the disk, and the old block"""
    def change(v):
        i = next(i for i in range(14) if v[4 * i] != 0xFFFF)
        number, block = v[4 * i:4 * i + 2]
        old, at = start.map[number], v.index(0xFFFF, 64)
        v[4 * i:4 * i + 4], v[at], v[at + 40] = [0xFFFF] * 3 + [0], old, 0x8001
        log_so_full(f, block, number, "in order", last)
        count = struct.unpack_from("<H", f.p[block, 0][1], 4)[0] - 0x1000 & 0xF000  # the new one is one ahead
        for page in range(512):
            f.p[old, page] = struct.pack("<II", old, page) * 2048, struct.pack("<4H", 0x48FF, number, count | page, 0)
        f.top[old] = 511
        part = start.parts[1 + number // 256]
        data, extra = f.p[part.block, part.page]
        data = data[:2 * (number % 256)] + struct.pack("<H", block) + data[2 * (number % 256) + 2:]
        f.p[part.block, part.page] = data, extra[:2] + struct.pack("<H", sum(struct.unpack("<512H", data[:1024])) & 0xFFFF) + extra[4:]
        said.extend((number, old))
    start, said = Start(straight(f).chip(0), only_read=True), []
    in_the_list(f, 0, change)
    return said


def crowd(rng, f, lasts, most=14):
    """Logs in all states, on the first chip, up to one of these pages: [(place in the list, number, how, last page)]. most: of the disk"""
    start, said = Start(straight(f).chip(0), only_read=True), []
    block, page = start.list.block, start.list.page
    data, extra = f.p[block, page]
    v = list(struct.unpack("<512H", data[:1024]))
    for i, log in enumerate(start.logs[:14]):
        if log and rng.random() < .25 and len(said) < i:  # it goes, and its block is empty
            v[4 * i:4 * i + 4], at = [0xFFFF] * 3 + [0], v.index(0xFFFF, 64)
            v[at], v[at + 40] = log.block, 0
            f.empty(log.block)
        elif log and len(said) < most:
            said.append((i, log.number, rng.choice(("in order", "in order", "mixed", "table", "few")), rng.choice(lasts)))
            log_so_full(f, log.block, *said[-1][1:])
    for i in 14, 15:  # an installation before this one leaves such ones. Without a table, the last page is always free
        if not start.logs[i] and rng.random() < .5:
            at, number = max(k for k in range(64, 104) if v[k] != 0xFFFF), i - 14 + rng.randrange(4) * 2
            how = rng.choice(("in order", "mixed", "table"))
            said.append((i, number, how, min(rng.choice(lasts), 511 if how == "table" else 510)))
            old = f.p[start.image[number], 0][1]
            f.p[v[at], 0] = b"", old[:4] + struct.pack("<H", struct.unpack_from("<H", old, 4)[0] + 0x1000 & 0xF000) + old[6:]
            log_so_full(f, v[at], *said[-1][1:], disk=False)
            v[4 * i:4 * i + 4], v[at], v[at + 40] = [number, v[at], said[-1][3], 0], 0xFFFF, 0xFFFF
    f.p[block, page] = struct.pack("<512H", *v) + data[1024:], extra[:2] + struct.pack("<H", sum(v) & 0xFFFF) + extra[4:]
    return said


def install(f, kit, system):
    """What an installation does with a storage in which the look before it finds nothing: (whether that is so, whether the system is as it was sent,
    or else what is wrong, the player)"""
    p = Player(f)
    with plugged(p, kit):
        s = flash.begin(kit, "read.bin")
        start = s.ask(0x10, 64, flash.READ << 24, size=64 * 512)
        was = f.twin()
        found = [why for chip in mend.seen(kit, s).values() for why in mend.reasons(chip)]
        assert same(was, f), "the look has changed something"
        if found:
            return False, "; ".join(found), p
        s.load(kit, "read.bin")
        assert same(was, f) and s.ask(0x10, 64, flash.READ << 24, size=64 * 512) == start, "the session does not go on as before"
        s = flash.begin(kit, "write.bin", 15, s)
        s.write_all(system, 1)
        good = s.read_all(len(system), 2) == system
        s.finish()
    return True, good and not f.wrong and not p.reports, p


def boots(f, boot):
    storage_sim.Maker(f, {}, boot, 4, 2048)


def well_used(rng, boot, bad=(0, 2, 3)):
    """With some logs, and in order: now and then the original system itself leaves one that is not, as after a power cut, or one in danger"""
    while True:
        f = used(rng, boot, 4, 32, 512, 2048, bad=bad)
        starts = [Start(straight(f).chip(c), only_read=True) for c in range(4)]
        if sum(log is not None for log in starts[0].logs[:14]) > 3 and not any(s.anew or s.stuck or mend.dangers(s.chip) for s in starts):
            return f


def before_installing(rng, boot, kit, rounds):
    base, system = well_used(rng, boot), rng.randbytes(512) + kit["original.lfi"][512:]
    full_logs(rng, boot, kit, base, system, rounds)
    other_states(rng, boot, kit, base, system, rounds)
    broken_off_while_writing(rng, boot, kit, base, system)


def full_logs(rng, boot, kit, base, system, rounds):
    wrong, stopped, stands = [], 0, 0
    for i in range(rounds):
        f = base.twin()
        said = crowd(rng, f, (500, 508, 509, 510 if i % 2 else 505, 511 if i % 2 else 300))
        disk, wanted = on_disk(f), any(how == "table" and last == 511 or how != "table" and last > 509 for i, _, how, last in said if i < 14)
        if Start(straight(f).chip(0)).stuck:  # not even the driver that only reads starts with that
            was = f.twin()
            with plugged(Player(f), kit), contextlib.suppress(usb.Problem):
                flash.begin(kit, "read.bin")
                wrong.append((said, "the driver starts"))
            if not same(was, f):
                wrong.append((said, "something is written"))
            stands += 1
            continue
        went, good, p = install(f, kit, system)
        stopped += not went
        if went is wanted or not good or not went and "is written up to page" not in good:
            wrong.append((said, went, good))
        if went:
            for _ in range(2):
                boots(f, boot)
            if on_disk(f) != disk:
                wrong.append((said, "something of the disk is lost"))
    check(not wrong and 0 < stopped < rounds, f"{rounds} installations with logs of all kinds: {stopped} would have lost something, and the look "
          f"finds them, {stands} do not even begin. After the others the player starts twice, and all is on its disk", wrong[:2])


def other_states(rng, boot, kit, base, system, rounds):
    f = used(rng, boot, 4, 32, 512, 2048, rounds=0)
    bare = [mend.dangers(straight(f).chip(c)) for c in range(4)]
    boots(f, boot)
    went, good, p = install(f, kit, system)
    boots(f, boot)
    check(not any(bare) and went and good and on_disk(f) == {}, "neither a storage without any tables nor one without any songs is in danger",
          bare, went, good)

    disk, ways = on_disk(base), []

    def true(f, went):
        """The storage as it was before, and whether nothing was found there: is that so? The second start after an installation makes all tables anew"""
        return went != does_harm(f, boot, disk)
    for often in 0x7FFD, 0x7FFE, 0x7FFF:
        f = base.twin()
        not_empty(rng, f, often)
        was, told = f.twin(), "put aside as worn" in "".join(mend.told(straight(f)))
        went, good, p = install(f, kit, system)
        for _ in range(2 * went):
            boots(f, boot)
        ways.append((told, true(was, went), not went or good and on_disk(f) == disk, went or good[:200]))
    check(all(all(x[:3]) for x in ways), "a worn block that cannot be emptied, and that the system has put aside, is only a danger if its old songs would "
          "take the place of newer ones, or fill it to its end, and the look knows that. Else the player gets the new system", ways)
    wrong, risky = [], 0
    for i in range(2 * rounds):
        f = base.twin()
        if i % 2:
            all_logs(rng, f)
        before = on_disk(f)
        worn, what = old_songs(rng, f, i % 4 > 1)
        f.refuses = lambda _, block, __, worn=worn: block == worn
        found = mend.dangers(straight(f).chip(0))
        risky += bool(found)
        f.memory, was = b"\x5a" * 0x8000, len(f.theirs)  # see does_harm(). Old songs in the place of nothing are no harm
        anew(f, boot)
        now = on_disk(f) or {}
        kept = len(f.theirs) == was and all(now.get(at, {}).get(page) == data for at, those in before.items() for page, data in those.items())
        if bool(found) == kept:
            wrong.append((what, "14 logs" if i % 2 else "", found))
    check(not wrong and 0 < risky < 2 * rounds, f"{2 * rounds} worn blocks with old songs, also of a block of the disk that is empty, and with as many logs "
          f"as there can be: with {risky} of them something would get lost in the second start after an installation, and the look finds just those",
          wrong[:2], risky)
    f = base.twin()
    in_the_list(f, 1, few_empty)
    went, good, p = install(f, kit, system)
    for _ in range(2):
        boots(f, boot)
    check(went and good and on_disk(f) == disk, "neither is a chip with so few empty blocks that others, which do not exist, stand for them",
          went, good)
    ways = []
    for often in 0, 7, 0x7FFC:
        f = base.twin()
        not_empty(rng, f, often)
        ways.append(install(f, kit, system)[:2])
    for last in 503, 509, 510, 511:
        f = base.twin()
        almost_complete(f, last)
        was = f.twin()
        ways.append(install(f, kit, system)[:2])
    check(all(not went and tables.NOT_EMPTY in said for went, said in ways[:6]), "a copy that was only begun, or a block without its last pages: the look "
          "finds it", ways)
    check(true(was, ways[6][0]), "  and one with all of them, next to the old one: it knows whether a start would lose something of that", ways[6])

    f = base.twin()
    in_the_list(f, 1, lambda v: v.__setitem__(slice(0, 4), (0, 0xFFFF, 0, 0)))  # changes in a block of the disk, and their block does not exist
    went, good, p = install(f, kit, system)
    check(not went and "which does not exist" in good, "a list with nonsense in it: the look finds that, too", went, good[:300])

    ways = []
    for g, words in (base.twin(), "Nothing is in danger"), (f, "which does not exist"):
        was, p = g.twin(), Player(g)
        with plugged(p, kit) as out:
            r = mend.main(["--check"])
        ways.append(r == 0 and words in out.getvalue() and "Nothing was written" in out.getvalue() and p.gone is False and same(was, g))
    check(all(ways), "--check says the same of that and of one in order, writes nothing, and the player starts again", ways)

    def broken_off(at=None):
        """The cable comes off after so many commands: (the commands before the look and after it, why it ended)"""
        g, why, before = base.twin(), None, None
        p = Player(g)
        with plugged(p, kit):
            s = flash.begin(kit, "read.bin")
            before, p.breaks = p.commands, at
            try:
                mend.check(kit, s, Asked())
            except usb.Problem as e:
                why = e
        assert same(base, g), "something is written"
        return before, p.commands, why
    first, last, fine = broken_off()
    ends = [broken_off(at)[2] for at in rng.sample(range(first + 1, last), 5)]
    # at the last of them the maker's driver starts again. After that it looks for the player once more
    ends = [e for e in ends if not str(e).startswith(("the connection broke off", "The player is not connected any more."))]
    check(fine is None and not ends, f"the cable comes off at 5 of the {last - first} commands of the look: "
          "it says so, and nothing is written", fine, ends)


class Again:
    """A player that is there again after each restart. If it was to start its own system, its boot program has put the tables in order by then"""
    def __init__(self, f, boot):
        self.storage, self.boot, self.player, self.own, self.hung = f, boot, Player(f), 0, 0

    gone = property(lambda self: self.player.gone)

    def command(self, *a, **k):
        return self.player.command(*a, **k)

    def connect(self, *_):
        if self.gone is not None:
            self.hung += self.player.reports
            if not self.gone:
                boots(self.storage, self.boot)
                self.own += 1
            self.player = Player(self.storage)
        return False


class Asked:
    """What mend.mended() and mend.check() want to know of a flash.Job, and what they note there"""
    changing = started = mending = False

    def __init__(self, unfinished=False, doubt=False, command="install"):
        self.unfinished, self.in_doubt, self.command = lambda: unfinished, lambda: doubt, command

    def look(self, kit, driver, ran, hung):
        return mend.mended(kit, driver, self, not ran, hung)

    def light(self, session=None):
        pass

    away = light


def broken_off_while_writing(rng, boot, kit, base, system):
    """Then the tables of the first chip say that they are being changed, and the driver that only reads waits for ever. The next command has
    the player put them in order: at once if it knows of that (known), else after the first try. doubt: the player must not start, so the driver
    that writes does it. twice: the player's own start after that broke off as well, somewhere in the 20 pages that it writes then. If a start would lose
    something, they are put in order from here"""
    wrong, total, said = [], (len(system) + 16383) // 16384, []
    for requests, known, to_the_end, doubt, twice in (
            (1, True, False, False, True), (rng.randrange(513, total), False, True, False, False), (total, True, False, False, False),
            (rng.randrange(2, 512), False, False, False, True), (rng.randrange(2, total), True, True, True, False)):
        f, job = base.twin(), Asked(doubt=doubt)
        crowd(rng, f, (100, 500, 508, 509))
        p = Again(f, boot)
        with plugged(p, kit) as out:
            s = flash.begin(kit, "read.bin")
            old = s.read_all(len(system), None)
            s = flash.begin(kit, "write.bin", 0, s)
            disk = on_disk(f)
            for i in range(requests):
                part = system[i * 16384:(i + 1) * 16384]
                s.ask(0x10, len(part) // 512, flash.WRITE << 24 | i * 32, out=part)
            p.player.gone = True  # the program that waits there is ended
            if twice:
                random.seed(rng.random())  # what the power leaves behind
                f.cut = rng.randrange(20)
                with contextlib.suppress(storage_sim.Off):
                    boots(f, boot)
                f.cut = None
            anew = Start(straight(f).chip(0), only_read=True).anew
            was, began = f.twin(), p.own
            s = flash.begin(kit, "read.bin", always=known, look=job.look)
            after = Start(straight(f).chip(0), only_read=True).anew
            done = min(16384 * requests, len(system))  # behind that the block is empty, and the next ones are as they were
            rest = min(-(-done // (1 << 23) << 23), len(system))
            there = s.read_all(len(system), None) == system[:done] + b"\xff" * (rest - done) + old[rest:]
            if to_the_end:
                s = flash.begin(kit, "write.bin", 15, mend.check(kit, s, job)[0])
                s.write_all(system, 1)
                there = there and s.read_all(len(system), 2) == system
                s.finish()
        said.append((bool(anew), job.changing, job.started, p.own - began, p.hung, not after, there, flash.IN_ORDER in out.getvalue(),
                     flash.IN_ORDER_HERE in out.getvalue()))
        for _ in range(2):
            boots(f, boot)
        if job.mending:  # only if a start would have lost something
            boots(was, boot)
            fine = on_disk(was) != disk and said[-1] == (True, True, False, 0, int(not known), True, True, False, False)
        else:
            fine = said[-1] == (True, True, not doubt, int(not doubt), int(not known), True, True, not doubt, doubt)
        if not fine or on_disk(f) != disk or f.wrong:
            wrong.append((requests, known, said[-1], "the disk is " + ("as it was" if on_disk(f) == disk else "another one"), f.wrong[:2]))
    f = base.twin()
    while not Start(straight(f).chip(0)).stuck:
        f = base.twin()
        crowd(rng, f, (511,))
    was, disk, ways = f.twin(), on_disk(f), []
    for command, only_cut in ("check", True), ("install", True), ("install", False):
        f, job, how, before = was.twin(), Asked(command == "install", command=command), None, remedy.ONLY_CUT
        p, remedy.ONLY_CUT = Again(f, boot), only_cut
        with plugged(p, kit):
            try:
                s = flash.begin(kit, "read.bin", look=job.look)
                how = "goes on", "in order" if s.read_all(len(system), None) == old else "another system"
            except (flash.Worn, flash.Unfit) as e:
                how = type(e).__name__, "nothing written" if same(was, f) and p.gone else "something written, or it starts"
        remedy.ONLY_CUT = before
        ways.append((*how, job.mending, p.hung, p.own))
    for _ in range(2):
        boots(f, boot)
    check(ways == [("Worn", "nothing written", False, 1, 0), ("Unfit", "nothing written", True, 1, 0), ("goes on", "in order", True, 1, 0)] and
          disk and on_disk(f) == disk and not f.wrong, "the boot program would never get past the tables: they are put in order with all that the repair can "
          "do. A command that only looks refuses after the first try, and so does one with what people get so far. The player stays in USB recovery then",
          ways, f.wrong[:2])
    check(not wrong and said, f"{len(said)} installations that broke off while they wrote: the driver that only reads never gets to its end "
          "then, but the player's own start puts its tables in order, or the driver that writes if the player must not start. The system is there "
          "as far as it was written, and the rest of that block is empty. The next one goes on, and all is on the disk", wrong)


def list_begins_anew(rng, boot, kit, record):
    """The list of the image's blocks goes on by six pages with each installation: two by the installer, two in the first start after it, when the
    boot program copies the system to its second place, and two in the start after that. At the end of its block that is emptied, and the list
    begins anew in it: for a moment there is none. Whoever does that, and however the power goes away there, the player comes up by itself"""
    class PowerOff(Exception):
        pass
    system, record, wrong, cuts = image.make(kit["original.lfi"]), bootlogo.bare(record).ljust(11 * 8192, b"\xff"), [], 0
    base = well_used(rng, boot)
    for i, block in enumerate(base.table):
        for page in range(512):
            data = system[(i % 4 * 512 + page) * 16384:][:16384]
            base.p[block, page] = data.ljust(16384, b"\xff"), base.p[block, page][1]
    for block in 3, 4:
        for i, page in enumerate(record[0x100:0x10B]):
            base.p[block, page] = record[i * 8192:][:8192].ljust(16384, b"\0"), b"\xff" * 8
            base.fail.discard((block, page))
    at, = {b for b, page in base.p if not page and b < CHIP and base.p[b, 0][1][1] >> 4 == 10}
    disk = on_disk(base)

    def start(f):
        p = net_sim.Player(f, [record] * 2, {})
        p.go(200)
        return p.log[-1][1]

    def run(f, whose, cut=None):
        """An installation and two starts; in one of the three the power goes away: (what it does there, or how the starts after that end)"""
        steps, power, erase, program = [], f.off, f.erase, f.program

        def off(*what):
            if power(*what):
                f.cut = None
                raise PowerOff
            return False
        f.erase = lambda block: steps.append(("empty", block)) or erase(block)
        f.program = lambda block, page, new: steps.append((page, block)) or program(block, page, new)
        f.off = off
        with contextlib.suppress(PowerOff), plugged(Player(f), kit):
            for i, turn in enumerate((lambda: None, lambda: start(f), lambda: start(f))):
                if not i:
                    s = flash.begin(kit, "write.bin")
                    s.write_all(system, 1)
                    turn = s.finish
                if i == whose:
                    steps.clear()
                    f.cut, f.way = cut or (None, None)
                turn()
                if i == whose:
                    break
        del f.erase, f.program, f.off
        f.cut = f.way = None
        return steps

    start(base.twin())  # finds what looks at the fuses: see net_sim.py
    for whose, page in enumerate((510, 508, 506)):
        first = base.twin()
        first.p.update({(at, k): base.p[at, 0] for k in range(1, page + 1)})
        first.top[at] = page
        steps = run(first.twin(), whose)
        k = next((k for k, step in enumerate(steps) if step == ("empty", at)), None)
        if k is None or steps[k + 1] != (0, at):
            wrong.append((page, "the list does not begin anew here", [s for s in steps if s[1] == at]))
            continue
        for cut in [(k, ("before", 0)), *((k + n, how) for n in (0, 1) for how in [rng.choice([("after", 0), *(("half", i) for i in range(4))])])]:
            f = first.twin()
            run(f, whose, cut)
            ends = [start(f), start(f)]
            now, cuts = Start(straight(f).chip(0)), cuts + 1
            there = b"".join(f.p[now.image[k // 512], k % 512][0] for k in range(-(-len(system) // 16384)))[:len(system)] == system
            if ends != ["system"] * 2 or now.anew or now.stuck or not there or on_disk(f) != disk or f.wrong:
                wrong.append((page, cut, ends, now.anew, now.stuck, there, on_disk(f) == disk, f.wrong[:2]))
    check(not wrong and cuts == 9, "the list of the system's blocks begins anew in its block, by the installer or in one of the two starts after it, and the power "
          f"goes away in the middle of that, in {cuts} ways: the next start comes up by itself, with the whole system and all that is on the disk", wrong[:3])


def main():
    a = argparse.ArgumentParser(usage=__doc__)
    a.add_argument("--boot")
    a.add_argument("--parts")
    a.add_argument("--record")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--rounds", type=int, default=150)
    a.add_argument("--installs", type=int, default=20)
    a = a.parse_args()
    before = theirs()
    reads(random.Random(a.seed), a.rounds)
    if a.boot:
        kit = parts.load(a.parts)
        if not kit:
            raise SystemExit("the parts are not complete")
        with tempfile.TemporaryDirectory() as folder:
            boot, mend.HOME = Path(a.boot).read_bytes()[:0xB508], Path(folder)
            before_installing(random.Random(a.seed), boot, kit, a.installs)
            if a.record:
                list_begins_anew(random.Random(a.seed), boot, kit, Path(a.record).read_bytes())
            looks(random.Random(a.seed), boot, kit, Path(folder))
    check(theirs() == before, "nothing of all this is among the files of real players", theirs() - before)
    print("all passed" if not check.failed else f"{check.failed} FAILED")
    return bool(check.failed)


if __name__ == "__main__":
    sys.exit(main())
