#!/usr/bin/env python3
"""The tables of the player's built-in storage, without the maker's driver: for a player that does not start any more because of them.

  mend.py --look [--dark]   reads all of them, keeps them in a file, reads them once more, and says what they are like, what is wrong with
                            them, and what the player's boot program makes of that. Nothing is written to the player
  mend.py --show FILE       says the same of such a file
  mend.py --check           only looks for what an installation looks for before it writes, and says how long that took
  mend.py --repair [--dark] reads all of them, too, and puts them in order if they are not, as an installation does it then

--dark: the player's screen stays as it is. The player may be running, or wait in USB recovery. The files have no songs in them, but they are
about this one player, so they are not for others. How all of it works: docs/dev/mend.md"""
import contextlib
import io
import json
import struct
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import flash
import parts
import remedy
import screen
import tables
from tables import BROKEN, DATA, DIRECTORY, DISK_LOGS, EMPTY, IMAGE, LIST, LOG, MAP, WORN, Page, Shape
from usb import NoReply, Problem, reason

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home() / ".local/share/nocturne"
ORDER, HEAD, LOOK = 0x120000, 16, 1  # os/boot/mend.c: where it finds its order, how long the head of its answer is, and the order to read
SEEN = struct.Struct("<4B4H")  # struct seen
MOUNT = 0x2BE, b"\x00\xf0\x6f\xf8", b"\x39\xe0\x00\xbf"  # where the maker's driver begins with the tables. Straight to its end instead
# When the maker's driver starts and ends a full log, it says of a part of the map that it is being changed, before it knows where that part is: this
# page would go to the beginning of the chip, into the boot program or behind a directory. While all tables are made anew nobody needs it
MARKS = (0x13C2, b"\x02\xf0\xe2\xfc", b"\x00\xbf" * 2), (0x1454, b"\x02\xf0\x99\xfc", b"\x00\xbf" * 2)
SHAPE = 0x125620, 32  # where it notes down what the chips are like
WIRE, WIRES = 12, slice(0x80, 0x83)  # the pin that selects the first chip, and where the driver says which ones the others have
WRITE, WIPE, COPY = 2, 3, 4  # its other orders, which only mend_write.bin knows
NOWHERE = 0xFFFFFFFF  # in the place of a page
WHY = {1: "the storage did not finish what it was doing", 2: "a storage chip did not get ready", 3: "a storage chip did not take a byte",
       4: "the data of a page did not arrive", 5: "the program on the player did not understand what it was to do",
       6: "the program on the player does not do that to this block", 7: "the chip says that it did not work", 8: "it is not there afterwards",
       9: remedy.STAYS, 10: "a page to be copied cannot be read"}
FORBIDDEN, REFUSED, DIFFERENT, STAYS, DAMAGED = 6, 7, 8, 9, 10
KINDS = {DIRECTORY: "directory", IMAGE: "list of the system's blocks", MAP: "part of the map", LIST: "list", LOG: "table of changes",
         WORN: "factory's list of bad blocks"}
NEAR = 36  # so many wrong bits in a kilobyte are close to the 40 that can be corrected
DANGER = "The storage of this player needs a repair."
REPAIR = """The storage of this player has to be put in order first. That can be so when it was switched off in the middle of saving something, and
with the original system also without that. It takes about two minutes. If anything breaks off, just run the same command again."""
LOSS = """The storage of this player is damaged. It can be put in order, but about {} MB of the songs on it get lost with that.
All else stays as it is, and so does its system."""
NO_HELP = "The storage of this player is damaged in a way that Nocturne cannot put right, so it does not begin at all."
KB_PER_PAGE = 16
AT_ONCE, EACH, AHEAD = 512, 15, 64  # pages at a time: only what they say of themselves; with a kilobyte; when somebody asks for one after the other
COPIED, LONG = 64, 60  # pages at a time; seconds at most for that, or until all songs of a block have been found somewhere else
MB = 8  # in a block


class SwitchedOn(flash.Session):
    """The maker's driver only switches the storage chips on at the beginning of this session: what it does then can stand still."""

    def prepare(self, kit):
        super().prepare(dict(kit, **{self.driver: flash.patched(kit[self.driver], *MOUNT)}))


class Silent(NoReply):
    """The storage chips do not answer, but the player does."""


class Chips:
    """The player's storage chips, page by page. session: one in which a driver of the maker's has switched them on. Its place is taken then.
    program: mend.bin can only read, mend_write.bin can also carry out the steps of tools/remedy.py"""

    def __init__(self, session, kit, program="mend.bin"):
        self.s, session.MOST = session, 16384
        session.stage, session.timeout = "looking at the storage chips", flash.Loader.timeout
        registers = screen.Registers(session)
        b = b"".join(registers.peek(SHAPE[0] + i) for i in range(0, SHAPE[1], 4))
        session.arm()
        session.write(flash.CODE, (ROOT / "os/boot" / program).read_bytes())
        self.wires = bytes([WIRE]) + kit["read.bin"][WIRES]
        chips, sectors, image, pages, blocks = b[8], b[11], *struct.unpack_from("<H6xH2xH", b, 14)
        self.shape = Shape(chips, blocks, pages, image)
        if not 1 <= chips <= 4 or (sectors, pages, blocks) != (32, 512, 2048) or not 2 <= image <= 64:
            raise flash.Unfit("This player has different storage inside, so nothing can be done here.", storage=b)

    def pages(self, chip, row, step, count, size):
        """So many pages of a chip from this one on, each so much further: [Page]. size: how many kilobytes of each"""
        one = SEEN.size + 1024 * size
        r, why = self.order(struct.pack("<6I", LOOK, chip, row, step, count, size), HEAD + count * one, count)
        if why:
            raise self.trouble("read", why, chip, struct.unpack_from("<I", r, 12)[0])
        out = []
        for at in range(HEAD, len(r), one):
            state, tries, fixed, _, *beside = SEEN.unpack_from(r, at)
            out.append(Page(state, tries, fixed, tuple(beside), r[at + SEEN.size:at + one] if size else None))
        return out

    def order(self, order, size, count, limit=None):
        """The whole answer, and why it is not what was asked for"""
        self.s.write(ORDER, order[:24] + self.wires + order[24:])
        r = self.s.limited(flash.CODE, limit)
        name, why, done, _ = struct.unpack_from("<4s3I", r)
        return r, why or (name != b"MEND" or done != count or len(r) != size) and -1

    def trouble(self, what, why, chip, row):
        return Silent(f"The storage cannot be {what}: {WHY.get(why, 'the answer makes no sense')} (chip {chip}, block {row // self.shape.pages}, "
                      f"page {row % self.shape.pages}).")

    def change(self, chip, step, show=lambda pages: None):
        """Carries out this step of tools/remedy.py. Returns None, or why the chip did not take it. show(pages): so many more are copied"""
        def row(block, page=0):
            return block * self.shape.pages + page
        near = struct.pack("<2I16x", *([row(b) for b in step.near] + [NOWHERE] * 2)[:2])
        if step.what != "copy":
            at, writes = row(step.block, step.page), step.what == "write"
            order = struct.pack("<7I", WRITE if writes else WIPE, chip, at, 0, 1, 0, ~at & 0xFFFFFFFF)
            order += (struct.pack("<4H", *step.beside) if writes else bytes(8)) + near
            order += step.data.ljust(1024 * KB_PER_PAGE, b"\xff") if writes else b""
            r, why = self.order(order, HEAD + SEEN.size, 1, LONG if step.near else None)
            if why == DIFFERENT and remedy.only_marks(step) and SEEN.unpack_from(r, HEAD)[0] != EMPTY:
                why = None
            return self.verdict(chip, step, at, why)
        done, anyway = 0, 0
        while done < len(step.data):
            at, n = row(step.block, done), 1 if anyway else min(COPIED, len(step.data) - done)
            order = struct.pack("<7I4H", COPY, chip, at, 0, n, anyway, ~at & 0xFFFFFFFF, *step.beside) + near
            order += struct.pack(f"<{n}I", *(NOWHERE if place is None else row(*place) for place in step.data[done:done + n]))
            r, why = self.order(order, HEAD + SEEN.size, n, LONG)
            went = struct.unpack_from("<I", r, 8)[0] if why in (0, DAMAGED) else 0
            anyway = why == DAMAGED and not anyway  # nobody can read this page, so it is copied as it is
            if why and not anyway:
                return self.verdict(chip, step, at, why)
            done += went
            show(went)
        return None

    def verdict(self, chip, step, row, why):
        if why in (REFUSED, DIFFERENT, STAYS):
            return WHY[why]
        if why == FORBIDDEN:
            raise Problem(f"{WHY[why][0].upper()}{WHY[why][1:]}: chip {chip}, {step.what} {step.block}, {step.page}, {step.beside}, {step.near}.")
        if why:
            raise self.trouble("written", why, chip, row)
        return None


class Unknown(Problem, LookupError):
    """A page that is not in the file"""


class Pages:
    """All pages that somebody has asked for. read(chip, row, step, count, size): gets them from a player, or None"""

    def __init__(self, shape, read=None):
        self.shape, self.read, self.known, self.asked = shape, read, {}, []  # asked: every order, to give it once more

    def portions(self, chip, row, step, count, size=0):
        """Gets these pages, in as many portions as it takes, and gives each portion"""
        if not self.read:
            raise Unknown(f"The file does not have chip {chip}, block {row // self.shape.pages}, page {row % self.shape.pages}.")
        most = EACH // size if size else AT_ONCE
        while count:
            order = chip, row, step, min(count, most), size
            self.asked.append(order)
            got = self.read(*order)
            for i, page in enumerate(got):
                if page.data or (chip, row + i * step) not in self.known:
                    self.known[chip, row + i * step] = page
            yield got
            row, count = row + len(got) * step, count - len(got)

    def ask(self, chip):
        """For tables.Chip: a page as it was read, or straight from the player"""
        pages = self.shape.pages

        def one(block, page, size):
            row = block * pages + page
            p = self.known.get((chip, row))
            if p and (not size or p.data and len(p.data) >= 1024 * size):
                return p
            for step, left in (1, pages - page), (pages, self.shape.blocks - block if page < 2 else 0):
                # who has asked for three in a row, in a block or from one block to the next, will want those that come then as well
                if not size and left and all((chip, row - i * step) in self.known for i in (1, 2, 3)):
                    list(self.portions(chip, row, step, min(AHEAD, left)))
                    break
            else:
                if size or page < 2:
                    list(self.portions(chip, row, 1, 1, size))
                else:  # one in the middle: somebody looks for the last page by halving. Three times eight of them are enough for that
                    step = 64 if page % 64 == 63 else 8 if page % 8 == 7 else 1
                    list(self.portions(chip, row - row % (8 * step) + step - 1, step, 8))
            return self.known[chip, row]
        return one

    def chip(self, number):
        return tables.Chip(number, self.shape, self.ask(number))


def tables_in(chip):
    """{block: which kind of table it says it is}"""
    kinds = {b: chip.kind(b) for b in range(tables.ELSE if chip.number == 0 else 0, chip.blocks)}
    return {b: k >> 4 for b, k in kinds.items() if k is not None and k & 0x87 == 0x80 | chip.number and k >> 4 in (DIRECTORY, IMAGE, MAP, LIST, WORN)}


def read_all(pages, show):
    """Everything that the boot program could want to know, or whoever looks for what is wrong"""
    chips, blocks, per, _ = pages.shape
    for number in range(chips):
        def done(f, number=number):
            show((number + f) / chips)
        chip, first, n = pages.chip(number), tables.ELSE if number == 0 else 0, 0
        for page in 0, 1:  # what each block says of itself
            for got in pages.portions(number, first * per + page, per, blocks - first):
                n += len(got)
                done(.4 * n / (2 * blocks))
        found = tables_in(chip)
        for i, (block, kind) in enumerate(found.items()):
            for got in pages.portions(number, block * per, 1, per, 4 if kind == WORN else 1):
                if all(p.state == EMPTY for p in got):
                    break
            done(.4 + .2 * (i + 1) / len(found))
        now = tables.Start(chip)
        logs = {log.block for log in now.logs if log} | {block for _, _, block in (now.listed() if now.list and now.list.right else ())}
        logs = sorted(b for b in logs if now.boot <= b < blocks)
        for i, block in enumerate(logs):
            list(pages.portions(number, block * per, 1, per))
            done(.6 + .4 * (i + 1) / len(logs))
        list(chip_told(pages, number))  # whatever it asks for besides has to be in the file, too
        done(1)


def read_again(pages, show):
    """The same once more. Returns the pages that are not as they were: {(chip, row): how they are now}. What cannot be read is never the
    same twice."""
    others, orders = {}, list(pages.asked)
    for i, order in enumerate(orders):
        chip, row, step, _, size = order
        for k, now in enumerate(pages.read(*order)):
            was = pages.known[chip, row + k * step]
            if was.state != now.state or was.state != BROKEN and (was.beside != now.beside or size and was.data[:len(now.data)] != now.data):
                others[chip, row + k * step] = now
        show((i + 1) / len(orders))
    return others


# ---- the file ----
def pack(pages, about):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("about.json", json.dumps({"shape": pages.shape._asdict(), **about}, indent=1))
        z.writestr("pages", b"".join(struct.pack("<BIB", chip, row, len(p.data or b"") // 1024) + SEEN.pack(p.state, p.tries, p.fixed, 0, *p.beside) +
                                     (p.data or b"") for (chip, row), p in sorted(pages.known.items())))
    return out.getvalue()


def unpack(path):
    with zipfile.ZipFile(path) as z:
        about, raw = json.loads(z.read("about.json")), z.read("pages")
    pages, at = Pages(Shape(**about.pop("shape"))), 0
    while at < len(raw):
        chip, row, size = struct.unpack_from("<BIB", raw, at)
        state, tries, fixed, _, *beside = SEEN.unpack_from(raw, at + 6)
        at += 6 + SEEN.size
        pages.known[chip, row] = Page(state, tries, fixed, tuple(beside), raw[at:at + 1024 * size] or None)
        at += 1024 * size
    return pages, about


# ---- what it is like ----
def some(what, most=12):
    what = list(map(str, what))
    return ", ".join(what[:most]) + (f" and {len(what) - most} more" if len(what) > most else "")


def count(n, what):
    return f"{n or 'no'} {what}{'' if n == 1 else 's'}"


def contents(start):
    """{number of the disk's block: the blocks that hold what is in it}, without those that nothing was ever written to"""
    chip, out = start.chip, {}
    for i, block in enumerate(start.map):
        if chip.page(block, 0).state != EMPTY:
            out[i] = [block]
    for log in start.logs[:DISK_LOGS]:
        if log:
            out.setdefault(log.number, []).append(log.block)
    return out


def lost(start):
    """The numbers of the disk's blocks that the boot program empties although nothing newer is left of them, or that no table names any
    more: {number: block}"""
    before, now, kept, out = start.chip.twin(), start.chip.now, contents(start), {}
    for block in (step[1] for step in start.does if step[0] == "empty"):
        kind, number = before.kind(block), before.page(block, 0).beside[1]
        if kind != DATA << 4 | 8 | before.number or number >= 0x4000:
            continue
        there = [now.get(b, b) for b in kept.get(number, ())]  # where that was before
        if not any(b == block or (before.age(b) - before.age(block)) % 16 <= 8 for b in there):
            out[number] = block
    return {**out, **start.astray}


def dangers(chip):
    """Why the next starts of the player, or of the driver that writes, would lose something of this chip: [sentence]. It reads no more than it
    has to: the pages of the logs only if the tables are to be made anew"""
    start = tables.Start(chip, only_read=True)
    if start.stuck or start.anew:
        start = tables.Start(chip)
    if start.stuck:
        return [f"the boot program stands still: {start.stuck}"]
    out = [f"block {log.block}, with changes in block {log.number} of the disk, is written up to page {last}" for log, last in start.full()]
    out += remedy.hiding(start)
    if not start.anew:
        out += tables.nonsense(start)
        # the first start after an installation leaves the list of this chip as one that is being changed, so the second one makes its tables anew
        return out or (remedy.some_day(chip, remedy.Truth(chip)) if chip.number == 0 else [])
    out += [f"block {n} of the disk is lost, in block {block}" for n, block in lost(start).items()]
    return out if start.kept() else [*out, "the tables would not last"]


def reasons(chip):
    """Why the tables have to be put in order before the installation begins: [sentence]"""
    now = tables.Start(chip, only_read=True)
    return dangers(chip) or [f"the tables have to be made anew: {why}" for why in now.anew[:1]]


def compared(now, then):
    """What is somewhere else on the disk once the tables have been made anew: [sentence]"""
    a, b, out = contents(now), contents(then), []
    if now.size != then.size:
        out.append(f"the disk would have {then.size} blocks of {MB} MB in this chip, and has {now.size}")
    if now.image != then.image:
        out.append("the system would not be complete")
    for what, those in (("would be empty", [n for n in a if n not in b]), ("would come back that are empty now", [n for n in b if n not in a]),
                        ("would hold something else", [n for n in a if n in b and a[n] != b[n]])):
        if those:
            out.append(f"{count(len(those), 'block')} of the disk {what}: " + some(
                f"{n} (now {'+'.join(map(str, a.get(n, ['nothing'])))}, then {'+'.join(map(str, b.get(n, ['nothing'])))})" for n in sorted(those)))
    return out


def whose(pages, number, row):
    """In words what this page has, and why nobody has to worry about it. Of the block it only knows the pages that were read"""
    per = pages.shape.pages
    (block, page), said = divmod(row, per), pages.known[number, row].beside
    behind = [pages.known.get((number, i)) for i in range(row + 1, (block + 1) * per)]
    now, later, end = tables.Start(pages.chip(number), only_read=True), [p for p in behind if p and p.state != EMPTY], behind[0] if behind else None
    here, replaced = f"chip {number} block {block} page {page}", ". Something newer has taken its place"
    last = ". It is the last one so far in its block, and gets better when the next one is written" if end and end.state == EMPTY else ""
    for t in (now.directory, now.list, *now.parts.values()):
        if t and t.block == block:
            return f"{here}: the {KINDS.get(t.says if t.beside else t.kind, 'table')}" + (last if page == t.page else replaced)
    for i, log in enumerate(now.logs):
        if log and log.block == block:
            changes, is_table = f"changes in block {log.number} of the {'disk' if i < DISK_LOGS else 'system'}", said[0] >> 12 == LOG
            old = any(p.beside[0] >> 12 == LOG if is_table else p.beside[0] == said[0] and (p.beside[2] ^ said[2]) & 0xFFF == 0 for p in later)
            return f"{here}: {'the table of the ' * is_table}{changes}" + (replaced if old else last)
    for what, blocks in ("disk", now.map), ("system", now.image):
        if block in blocks:
            return f"{here}: block {blocks.index(block)} of the {what}" + last
    return f"{here}: in no block that is in use"


def told(pages, others=()):
    """All about it, as lines. The last one says whether anything is wrong."""
    shape, wrong = pages.shape, bool(others)
    good = [p for p in pages.known.values() if p.state == tables.GOOD]
    yield (f"{count(shape.chips, 'chip')} with {shape.blocks} blocks of {shape.pages} pages. {len(pages.known)} pages were read. The worst one had "
           f"{max((p.fixed for p in good), default=0)} wrong bits in a kilobyte, which were corrected (40 can be). "
           f"{sum(p.tries > 0 for p in good)} needed another try.")
    weak = [(-p.fixed, at) for at, p in pages.known.items() if p.state == tables.GOOD and (p.tries or p.fixed >= NEAR)]
    yield from (f"  Hard to read, with {-fixed} wrong bits: {whose(pages, *at)}." for fixed, at in sorted(weak)[:12])
    unread = []  # not counting the boot program's, which are written in another way, and blocks that are marked as bad
    for (number, row), page in sorted(pages.known.items()):
        block = row // shape.pages
        if page.state == BROKEN and (number or block >= tables.BOOT) and pages.chip(number).kind(block) is not None:
            unread.append((number, row))
    for those, what in (unread, "cannot be read"), (others, "did not say the same twice"):
        if those:
            where = (f"chip {chip} block {row // shape.pages} page {row % shape.pages}" for chip, row in those)
            yield f"{count(len(those), 'page')} {what}: {some(where)}."
    for number in range(shape.chips):
        *lines, bad = chip_told(pages, number)
        wrong = wrong or bad
        yield from ["", *lines]
    yield ""
    yield "Something is wrong: see above." if wrong else "Nothing is wrong: the boot program takes these tables as they are."


def chip_told(pages, number):
    """Of one chip. At the end whether anything is wrong with it"""
    chip = pages.chip(number)
    now, then = tables.Start(chip), tables.Start(chip, True)
    marked = [b for b in range(now.boot, chip.blocks) if chip.kind(b) is None]
    aside = {b for b in range(now.boot, chip.blocks) if (chip.kind(b) or 0) >> 4 == DATA and chip.page(b, 0).beside[1] >= 0x4000}
    aside |= {b for b in tables.put_aside(now) if not now.anew and b < chip.blocks and chip.page(b, 0).state != EMPTY}
    yield (f"Chip {number}: {count(len(marked), 'block')} marked as bad{': ' * bool(marked)}{some(marked)}" +
           (f"; put aside as worn: {some(sorted(aside))}" if aside else ""))
    named = {}
    for t in (now.directory, now.list, *now.parts.values()):
        if t and t.block not in named:
            named[t.block] = t
            name = KINDS.get(t.says if t.beside else t.kind, "table") + (f" {t.part + 1}" if t.beside and t.says == MAP else "")
            if t.right:
                has = "" if t.kind == LIST else ", " + count(t.count, "part") if t.kind == DIRECTORY else ", " + count(t.blocks, "block")
                yield f"  {name[0].upper() + name[1:]}, in block {t.block}, page {t.page}: right{has}"
            else:
                yield f"  {name[0].upper() + name[1:]}, in block {t.block}{'' if t.page is None else f', page {t.page}'}: WRONG, {t.why}"
    rest = {b: k for b, k in tables_in(chip).items() if b not in named}
    if rest:
        yield "  Other blocks that say they hold tables: " + ", ".join(f"{b} ({KINDS[k]})" for b, k in rest.items())
    if now.list and now.list.right:
        logs = now.listed()
        of_disk, spares = sum(i < DISK_LOGS for i, _, _ in logs), [b for b in now.listed_as_empty() if b < chip.blocks]
        none = now.known() - len(logs) - len(spares)
        yield (f"  In the list: {count(of_disk, 'block')} of the disk and {len(logs) - of_disk} of the system with changes "
               f"({some((f'{n} in {b}' for _, n, b in logs), 16)}), {count(len(spares), 'empty block')}" +
               (f", {count(none, 'place')} with one that does not exist" if none else ""))
    odd = [] if now.anew else tables.nonsense(tables.Start(chip, only_read=True))
    yield from (f"  Cannot be: {o}" for o in odd[:20])
    if now.stuck:
        yield f"  The boot program STANDS STILL with this: {now.stuck}."
    elif now.anew:
        yield f"  The boot program makes all tables of this chip anew: {'; '.join(now.anew)}."
    else:
        yield f"  The boot program takes them as they are: {now.size} blocks of {MB} MB for the disk, {len(contents(now))} of them in use."
    back = {} if now.stuck or now.anew else remedy.Truth(chip).unnamed
    if back:
        yield (f"  {MB * len(back)} MB of songs in this chip are not found by the player any more, but they are still there: putting its storage in "
               "order brings them back.")
    torn, astray, hiding = [], [], []
    if not now.stuck:
        with contextlib.suppress(LookupError):  # as below
            hiding = remedy.hiding(now)
    yield from (f"  {why[0].upper() + why[1:]}." for why in hiding)
    if not now.stuck and not now.anew:
        torn = [log for log in now.logs[:DISK_LOGS] if log and remedy.headless(chip, log.block)]
        with contextlib.suppress(LookupError):  # a file of an earlier look does not have all pages that this needs
            astray = tables.left_over(tables.Start(chip, only_read=True))
    yield from (f"  The first page of block {log.block} cannot be read, and the boot program finds the changes in block {log.number} of the disk only by that "
                "when it makes its tables anew." for log in torn)
    if astray:
        yield f"  Songs that no table names, in {count(len(astray), 'block')}: {some(astray)}."
    gone = {} if now.stuck else lost(now)
    if gone or now.anew and not now.stuck:
        yield f"  Then {'these are lost: ' + some(f'number {n}, in block {b}' for n, b in gone.items()) if gone else 'nothing of the disk is lost'}."
    if then.stuck:
        yield f"  If it made them anew, it would stand still: {then.stuck}."
    elif not now.stuck and not now.anew:
        yield "  If it made them anew, " + ("; ".join(compared(now, then)) or "everything would be where it is now") + "."
    if then.good:
        yield f"  {count((then.good - (then.good >> 8) - 29) % 16, 'more block')} may become bad before the disk gets smaller."
    yield bool(now.stuck or now.anew or odd or gone or back or torn or astray or hiding)


# ---- putting them in order ----
class Hands:
    """What tools/remedy.py needs of a player. pages: what has been read already, for the first look. light(session): switches its screen on"""

    def __init__(self, kit, session, pages, light):
        self.kit, self.s, self.first, self.light, self.writer = kit, session, pages, light, None
        self.changed, self.all, self.done = False, 0, 0  # and how much of what is to be done now is done, in pages

    def ready(self):
        """The session, with the storage chips switched on. Where the maker's driver stood still the player has restarted into USB recovery, and
        this is a new one. It has the place of the old one then, for whoever goes on with that"""
        if not self.s.h:
            self.s.__dict__ = flash.begin(self.kit, "read.bin", 15, kind=SwitchedOn).__dict__
            self.light(self.s)
        return self.s

    def look(self, numbers):
        pages = self.first
        if self.changed:
            chips = Chips(self.ready(), self.kit)
            pages, self.writer = Pages(chips.shape, chips.pages), None
        return {n: pages.chip(n) for n in numbers}

    def begin(self):
        """From now on what was read first is what the storage was like, and nobody can ask it for more"""
        self.first.read, self.changed = None, True

    def plan(self, steps):
        self.all, self.done = sum(map(self.weight, steps)), 0

    def weight(self, step):
        """About how many pages it takes as long as"""
        return len(step.data) if step.what == "copy" else 300 if step.near else 2

    def show(self, pages):
        self.done += pages
        flash.progress("Putting the storage in order", self.done / self.all)
        if self.s.screen:
            self.s.screen.show("read", self.done / self.all)

    def do(self, number, step):
        self.begin()
        self.writer = self.writer or Chips(self.ready(), self.kit, "mend_write.bin")
        why = self.writer.change(number, step, self.show)
        if step.what != "copy":
            self.show(self.weight(step))
        return why

    def make(self, seconds):
        self.begin()
        session, self.writer = self.ready(), None
        driver = self.kit["write.bin"]
        for place in MARKS:
            driver = flash.patched(driver, *place)
        try:
            session.load(dict(self.kit, **{"write.bin": driver}), "write.bin", seconds)
            return True
        except flash.Hung:  # first another look at what there is now
            session.close()
            return False

    def agree(self, pages):
        """Before anything gets lost. Only a yes counts"""
        print(LOSS.format(-(-pages // 64)))
        if not sys.stdin.isatty():
            raise Problem("Only somebody who types yes can decide that. Type the same command in a terminal: there it asks.")
        if input("Type yes to go on: ").strip().lower() != "yes":
            raise Problem("The storage of this player is left as it is.")
        return True


def keep(pages, session, folder):
    """Reads everything twice and keeps it in a file: (the file, what is to be written beside the pages, what read_again() returns)"""
    read_all(pages, lambda f: session.show(None, f / 2))
    about = {"when": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "others": None}
    path = folder / f"tables-{datetime.now():%Y%m%d-%H%M%S}.zip"
    parts.save(path, pack(pages, about))
    others = read_again(pages, lambda f: session.show(None, .5 + f / 2))
    about["others"] = list(others)
    parts.save(path, pack(pages, about))
    return path, about, others


def repair(kit, session, light):
    """Puts the tables in order, whatever is wrong with them, and with the smallest change that does it. session: one in which the chips are switched
    on, with whatever driver. If nothing helps, nothing was changed, or nothing that makes it worse. Whoever is cut off in the middle of it
    may begin again"""
    chips = Chips(session, kit)
    pages = Pages(chips.shape, chips.pages)
    path, about, others = keep(pages, session, session.reports or HOME / "player")
    for at, now in others.items():
        if now.state == BROKEN:  # it could be read only once: nobody can rely on it
            pages.known[at] = now
        elif pages.known[at].state != BROKEN:
            raise Problem(flash.UNSTEADY + "nothing is changed there.")
    hands = Hands(kit, session, pages, light)
    work = remedy.Repair(hands, chips.shape.chips)
    try:
        well = work.run()
    finally:
        about.update(done=work.done, left=work.left, lost={n: sum(those.values()) for n, those in work.lost.items()})
        parts.save(path, pack(pages, about))
    if not well:
        raise flash.Unfit(NO_HELP, tables=[*(f"Chip {n}: {why}" for n, those in work.left.items() for why in those), "", *told(pages)])
    lost = sum(sum(those.values()) for those in work.lost.values())
    print("The storage is in order" + ("" if not hands.changed else f" again. About {-(-lost // 64)} MB of the songs were lost" if lost else
                                       " again. Nothing was lost") + ".")


# ---- for the installer ----
def seen(kit, session):
    """All chips as they are now: {number: tables.Chip}. session: with whatever driver, it gives way"""
    chips = Chips(session, kit)
    pages = Pages(chips.shape, chips.pages)
    return {n: pages.chip(n) for n in range(chips.shape.chips)}


def only_begun(found):
    """Whether that is all: something was being saved when the power went away, and the next start of the player puts it in order. found: {number of a
    chip: what is wrong with it}"""
    return all(why.endswith(tables.NOT_EMPTY) for those in found.values() for why in those)


def again(found, tries):
    """Whether another repair can help after so many. What can only be read now and then may have looked right to the last one. But that has already seen
    what would only happen one day, and has found nothing against it. found: as above"""
    return tries < 3 and any(" would " not in why for those in found.values() for why in those)


def started(kit, driver, session, job, why):
    """The player starts in the usual way, and puts its storage in order by itself, also if it cannot start its system then. Returns the new session.
    If it does not come back, the next run does not count on that again: perhaps it does not start with what another computer has put on it"""
    print(why)
    if session.screen:  # it did not break off
        flash.broke_off(job.skip, flash.broken_off(job.skip) - 1)
    job.started = job.command != "check"  # that one never writes, so it can only try this again
    if job.started:
        job.away(True)
    ran, by_itself = flash.alone(session, 90)
    if job.started and (ran or by_itself):  # without a whole system it goes to USB recovery, and that says nothing against what starts it
        job.away(False)
    session = flash.Session(kit, driver, ran is None)
    session.ran = bool(ran)
    return session


def put_in_order(kit, session, job):
    """The same from here, step by step, and without a loss"""
    if job.command == "check":
        raise flash.Worn(DANGER)
    print(REPAIR)
    job.mending = True
    job.light(session)
    repair(kit, session, job.light)


def check(kit, session, job):
    """Before anything on a player is changed, and before the maker's driver that can write is started: that one puts the tables in order as the
    player itself does when it starts, and can lose a whole block of songs with that. So whatever is wrong with them is put right first. If that does
    not help, the installation ends here. job: a flash.Job. session: one with read.bin. Returns it as it was before, or a new one, and what the
    tables are like in words"""
    repairs = 0
    while True:
        found = {n: those for n, chip in seen(kit, session).items() if (those := reasons(chip))}
        begun = found and only_begun(found)
        if not found or begun and job.command == "check":
            return flash.begin(kit, "read.bin", 15, session), "in order" + " after the next start" * bool(found)
        if repairs and not again(found, repairs):
            raise flash.Unfit(NO_HELP, tables=[f"Chip {n}: {why}" for n, those in found.items() for why in those])
        if begun and not job.started and not job.in_doubt():
            session.__dict__ = started(kit, "read.bin", session, job, flash.IN_ORDER).__dict__  # for whoever has the old one
        else:
            put_in_order(kit, session, job)
            repairs += 1


def mended(kit, driver, job, waiting, hung):
    """For flash.begin(), instead of a flash.Session. The maker's driver that can only read waits for ever if the tables say that they are being changed.
    They do from the first request to write the system until the finishing command, so an installation that broke off leaves them like that.
    If nothing gets lost with it, the player's own start puts them in order, and nothing is written from here. Else that is done here.
    hung: the driver has not come to its end. Whatever else that was, such a start is what can help.
    If it did not help, or if the player may not start at all with what is on it, the driver that can write puts them in order: it does that
    when it starts. That is before the player was read, but its own start would write the same. If the player does not come back from its start, the next
    run does not count on that again: perhaps it does not start with what another computer has put on it.
    job: a flash.Job. waiting: the player was not running"""
    session, doubt, stuck = SwitchedOn(kit, "read.bin"), waiting and job.in_doubt(), False
    try:
        try:
            chips = seen(kit, session)
            found = {n: dangers(chip) for n, chip in chips.items()}
            anew = any(tables.Start(chip, only_read=True).anew for chip in chips.values())
            bad = not only_begun(found)
            stuck = bad and any(tables.Start(chip).stuck for chip in chips.values())
        except (Silent, flash.Hung) as e:  # then nobody knows more than before
            print(e)
            anew = bad = stuck = False
        job.changing |= anew
        if bad and (stuck or anew or hung or doubt):
            try:
                put_in_order(kit, session, job)
                anew = hung = doubt = False
            except flash.Unfit:
                if stuck or not doubt and not (anew and job.unfinished()):  # what is not finished is like that, or has started since
                    raise
                print(flash.FIRST)
        if (anew or hung) and not doubt and not job.started:
            return started(kit, driver, session, job, flash.IN_ORDER if anew else flash.NOT_READY)
        if anew or hung:
            print(flash.IN_ORDER_HERE)
        if anew or hung or doubt:
            session.load(kit, "write.bin")
        session.load(kit, driver)
        return session
    except BaseException as e:
        if session.h:
            flash.end_loader(session, stuck or isinstance(e, NoReply))  # its boot program would not get past them, and could lose something on the way
            session.close()
        raise


# ---- the commands ----
def look(place, dark):
    kit = parts.prepare(place / "parts")
    session = flash.begin(kit, "read.bin", kind=SwitchedOn)
    began, fine, whole = time.time(), False, False
    try:
        chips = Chips(session, kit)
        pages = Pages(chips.shape, chips.pages)
        session.screen = None if dark else screen.Screen(session)
        path, _, others = keep(pages, session, place / "player")
        lines = list(told(pages, others))
        fine = not any(start.stuck or start.anew for start in (tables.Start(pages.chip(c)) for c in range(pages.shape.chips)))
        if session.screen:
            session.screen.show("done" if fine else "stopped", 1)
        whole = True
    finally:
        gone = session.restart(stay=not fine)
        if not whole:
            print("\nThe player waits in USB recovery." if gone else "\nThe player does not restart by itself. " + flash.HOLD)
    print("\n".join(lines))
    print(f"\nKept in {path}\nThat took {time.time() - began:.0f} seconds. Nothing was written to the player.")
    print("The player does not restart by itself. " + flash.HOLD if not gone else "The player restarts now, and is as it was before." if fine else
          "The player waits in USB recovery.")


def only_check(place):
    kit = parts.prepare(place / "parts")
    session = flash.begin(kit, "read.bin")

    def beginning():
        return session.ask(0x10, flash.LIST, flash.READ << 24, size=flash.LIST * flash.SEC)
    try:
        was, began = beginning(), time.time()
        chips = seen(kit, session)
        found = {n: those for n, chip in chips.items() if (those := reasons(chip))}
        looked = time.time()
        session.load(kit, "read.bin")
        took = looked - began, time.time() - looked
        if beginning() != was:
            raise Problem("The maker's driver does not read the same as before.")
        print("\n".join([DANGER, *(f"Chip {n}: {why}" for n, those in found.items() for why in those)]) if found else "Nothing is in danger.")
        print(f"The look took {took[0]:.1f} seconds. After {took[1]:.1f} more the maker's driver reads as before.")
    finally:
        gone = session.restart()
    print("Nothing was written to the player. " + ("It restarts now." if gone else flash.HOLD))


def repair_only(place, dark):
    def light(session):
        session.screen = None if dark else screen.Screen(session)
    kit, fine = parts.prepare(place / "parts"), False
    flash.Session.reports = place / "player"
    session = flash.begin(kit, "read.bin", kind=SwitchedOn)
    try:
        light(session)
        left, repairs = {}, 0
        while not repairs or again(left, repairs):
            repair(kit, session, light)  # also what an installation does not look for, such as songs that the player does not find any more
            left = {n: those for n, chip in seen(kit, session).items() if (those := reasons(chip))}
            repairs += 1
        if left:
            raise flash.Unfit("\n".join([NO_HELP, *(f"Chip {n}: {why}" for n, those in left.items() for why in those)]))
        fine = True
        if session.screen:
            session.screen.show("done", 1)
    except flash.Unfit as e:  # whoever runs this wants to know why
        why, kept = e.facts.get("tables", [""]), sorted((place / "player").glob("tables-*.zip"))[-1:]
        raise Problem("\n".join([str(e), *why[:why.index("")], *(f"Kept in {path}" for path in kept)])) from e
    finally:
        gone = session.h and session.restart(stay=not fine)
        print(flash.HOLD if not gone else "The player restarts now." if fine else "The player waits in USB recovery.")


def show_file(path):
    pages, about = unpack(path)
    print(f"Read from the player at {about['when']}, {'only once' if about['others'] is None else 'twice'}.")
    print("\n".join(told(pages, [tuple(at) for at in about["others"] or ()])))


def main(a):
    try:
        if a[:1] == ["--look"] and a[1:] in ([], ["--dark"]):
            look(HOME, len(a) > 1)
        elif a[:1] == ["--show"] and len(a) == 2:
            show_file(a[1])
        elif a == ["--check"]:
            only_check(HOME)
        elif a[:1] == ["--repair"] and a[1:] in ([], ["--dark"]):
            repair_only(HOME, len(a) > 1)
        else:
            print(__doc__)
            return 2
    except (Problem, KeyboardInterrupt, OSError) as e:
        print(reason(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
