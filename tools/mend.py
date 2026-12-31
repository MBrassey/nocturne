#!/usr/bin/env python3
"""The tables of the player's built-in storage, without the maker's driver: for a player that does not start any more because of them.

  mend.py --look [--dark]   reads all of them, keeps them in a file, reads them once more, and says what they are like, what is wrong with
                            them, and what the player's boot program makes of that. Nothing is written to the player
  mend.py --show FILE       says the same of such a file
  mend.py --check           only looks for what an installation looks for before it writes, and says how long that took

--dark: the player's screen stays as it is. The player may be running, or wait in USB recovery. The file has no songs in it, but it is
about this one player, so it is not for others. How all of it works: docs/dev/mend.md"""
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
import screen
import tables
from tables import BROKEN, DATA, DIRECTORY, DISK_LOGS, EMPTY, IMAGE, LIST, LOG, MAP, WORN, Page, Shape
from usb import NoReply, Problem, reason

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home() / ".local/share/nocturne"
ORDER, HEAD, LOOK = 0x120000, 16, 1  # os/boot/mend.c: where it finds its order, how long the head of its answer is, and the order to read
SEEN = struct.Struct("<4B4H")  # struct seen
MOUNT = 0x2BE, b"\x00\xf0\x6f\xf8", b"\x39\xe0\x00\xbf"  # where the maker's driver begins with the tables. Straight to its end instead
SHAPE = 0x125620, 32  # where it notes down what the chips are like
WIRE, WIRES = 12, slice(0x80, 0x83)  # the pin that selects the first chip, and where the driver says which ones the others have
WHY = {1: "the storage did not finish what it was doing", 2: "a storage chip did not get ready", 3: "a storage chip did not take a byte",
       4: "the data of a page did not arrive", 5: "the program on the player did not understand what it was to do"}
KINDS = {DIRECTORY: "directory", IMAGE: "list of the system's blocks", MAP: "part of the map", LIST: "list", LOG: "table of changes",
         WORN: "factory's list of bad blocks"}
SWITCH_ON = "The player was switched off in the middle of saving something. Switch the player on once, then try again."
DANGER = "This player's storage needs a repair before anything else, and this version of Nocturne cannot do that yet."
AT_ONCE, EACH, AHEAD = 512, 15, 64  # pages at a time: only what they say of themselves; with a kilobyte; when somebody asks for one after the other
MB = 8  # in a block


class SwitchedOn(flash.Session):
    """The maker's driver only switches the storage chips on at the beginning of this session: what it does then can stand still."""

    def prepare(self, kit):
        super().prepare(dict(kit, **{self.driver: flash.patched(kit[self.driver], *MOUNT)}))


class Silent(NoReply):
    """The storage chips do not answer, but the player does."""


class Chips:
    """The player's storage chips, page by page. session: one in which a driver of the maker's has switched them on. Its place is taken then."""

    def __init__(self, session, kit):
        self.s, session.MOST = session, 16384
        session.stage, session.timeout = "looking at the storage chips", flash.Loader.timeout
        registers = screen.Registers(session)
        b = b"".join(registers.peek(SHAPE[0] + i) for i in range(0, SHAPE[1], 4))
        session.arm()
        session.write(flash.CODE, (ROOT / "os/boot/mend.bin").read_bytes())
        self.wires = bytes([WIRE]) + kit["read.bin"][WIRES]
        chips, sectors, image, pages, blocks = b[8], b[11], *struct.unpack_from("<H6xH2xH", b, 14)
        self.shape = Shape(chips, blocks, pages, image)
        if not 1 <= chips <= 4 or (sectors, pages, blocks) != (32, 512, 2048) or not 2 <= image <= 64:
            raise flash.Unfit("This player has different storage inside, so nothing can be done here.", storage=b)

    def pages(self, chip, row, step, count, size):
        """So many pages of a chip from this one on, each so much further: [Page]. size: how many kilobytes of each"""
        self.s.write(ORDER, struct.pack("<6I", LOOK, chip, row, step, count, size) + self.wires)
        r = self.s.limited(flash.CODE)
        name, why, done, last = struct.unpack_from("<4s3I", r)
        one = SEEN.size + 1024 * size
        if name != b"MEND" or why or done != count or len(r) != HEAD + count * one:
            raise Silent(f"The storage cannot be read: {WHY.get(why, 'the answer makes no sense')} (chip {chip}, block {last // 512}, "
                         f"page {last % 512}).")
        out = []
        for at in range(HEAD, len(r), one):
            state, tries, fixed, _, *beside = SEEN.unpack_from(r, at)
            out.append(Page(state, tries, fixed, tuple(beside), r[at + SEEN.size:at + one] if size else None))
        return out


class Unknown(Problem):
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
    """The same once more. Returns the pages that are not as they were: [(chip, row)]. What cannot be read is never the same twice."""
    others, orders = [], list(pages.asked)
    for i, order in enumerate(orders):
        chip, row, step, _, size = order
        for k, now in enumerate(pages.read(*order)):
            was = pages.known[chip, row + k * step]
            if was.state != now.state or was.state != BROKEN and (was.beside != now.beside or size and was.data[:len(now.data)] != now.data):
                others.append((chip, row + k * step))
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
    if not start.anew:
        return out + tables.nonsense(start)
    out += [f"block {n} of the disk is lost, in block {block}" for n, block in lost(start).items()]
    return out if start.kept() else [*out, "the tables would not last"]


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


def told(pages, others=()):
    """All about it, as lines. The last one says whether anything is wrong."""
    shape, wrong = pages.shape, bool(others)
    good = [p for p in pages.known.values() if p.state == tables.GOOD]
    yield (f"{count(shape.chips, 'chip')} with {shape.blocks} blocks of {shape.pages} pages. {len(pages.known)} pages were read. The worst one had "
           f"{max((p.fixed for p in good), default=0)} wrong bits in a kilobyte, which were corrected (40 can be). "
           f"{sum(p.tries > 0 for p in good)} needed another try.")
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
    gone = {} if now.stuck else lost(now)
    if gone or now.anew and not now.stuck:
        yield f"  Then {'these are lost: ' + some(f'number {n}, in block {b}' for n, b in gone.items()) if gone else 'nothing of the disk is lost'}."
    if then.stuck:
        yield f"  If it made them anew, it would stand still: {then.stuck}."
    elif not now.stuck and not now.anew:
        yield "  If it made them anew, " + ("; ".join(compared(now, then)) or "everything would be where it is now") + "."
    if then.good:
        yield f"  {count((then.good - (then.good >> 8) - 29) % 16, 'more block')} may become bad before the disk gets smaller."
    yield bool(now.stuck or now.anew or odd or gone)


# ---- for the installer ----
def seen(kit, session):
    """All chips as they are now: {number: tables.Chip}, and the pages that were read. session: with whatever driver, it gives way"""
    chips = Chips(session, kit)
    pages = Pages(chips.shape, chips.pages)
    return {n: pages.chip(n) for n in range(chips.shape.chips)}, pages


def refuse(session, pages, found):
    """found: {number of a chip: what is wrong with it}"""
    read_all(pages, lambda f: session.show(None, f))
    raise flash.Unfit(DANGER, tables=[*(f"Chip {n}: {why}" for n, those in found.items() for why in those), *told(pages)])


def only_begun(found):
    """Whether that is all: something was being saved when the power went away, and the next start of the player puts it in order"""
    return all(why.endswith(tables.NOT_EMPTY) for those in found.values() for why in those)


def check(kit, session):
    """Before anything on a player is changed, and before the maker's driver that can write is started: that one puts the tables in order as the
    player itself does when it starts, and can lose a whole block of songs with that. If this would happen, the installation ends here.
    session: one with read.bin. Returns it as it was before, without restarting the player, or a new one if that driver does not start again."""
    chips, pages = seen(kit, session)
    found = {n: dangers(chip) for n, chip in chips.items()}
    if any(found.values()):
        if only_begun(found):
            raise flash.Advice(SWITCH_ON)
        refuse(session, pages, found)
    return flash.begin(kit, "read.bin", 15, session)


def mended(kit, driver, go_on, changing, hung=False):
    """For flash.begin(), instead of a flash.Session. The maker's driver that can only read waits for ever if the tables say that they are being changed.
    They do from the first request to write the system until the finishing command, so an installation that broke off leaves them like that.
    The player's own start puts them in order, also if it cannot start its system then. So it gets one, and nothing is written from here.
    go_on: what was begun on this player has to be finished, whatever that start loses. changing(): is called if they are like that.
    hung: the driver has not come to its end. Whatever else that was, the player's own start is what can help"""
    session = SwitchedOn(kit, "read.bin")
    try:
        try:
            chips, pages = seen(kit, session)
            found = {n: dangers(chip) for n, chip in chips.items()}
            anew = any(tables.Start(chip, only_read=True).anew for chip in chips.values())
            bad = not only_begun(found)
            stuck = bad and any(tables.Start(chip).stuck for chip in chips.values())
        except (Silent, flash.Hung) as e:  # then nobody knows more than before
            print(e)
            anew = bad = stuck = False
        if anew:
            changing()
        if stuck or bad and (anew or hung) and not go_on:
            refuse(session, pages, found)
        if not anew and not hung:
            session.load(kit, driver)
            return session
        if bad:
            print(flash.FIRST)
        print(flash.IN_ORDER if anew else flash.NOT_READY)
        ran = flash.again(session, stay=False, hint=60)
        session = flash.Session(kit, driver, ran is None)
        session.ran = bool(ran)
        return session
    except BaseException as e:
        if session.h:
            flash.end_loader(session, isinstance(e, NoReply))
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
        read_all(pages, lambda f: session.show(None, f / 2))
        about = {"when": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "others": None}
        path = place / "player" / f"tables-{datetime.now():%Y%m%d-%H%M%S}.zip"
        parts.save(path, pack(pages, about))
        about["others"] = read_again(pages, lambda f: session.show(None, .5 + f / 2))
        parts.save(path, pack(pages, about))
        lines = list(told(pages, about["others"]))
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
        session = check(kit, session)
        took = time.time() - began
        if beginning() != was:
            raise Problem("The maker's driver does not read the same as before.")
        print(f"Nothing is in danger. The look took {took:.1f} seconds, and the maker's driver reads as before.")
    except flash.Unfit as e:
        print("", e, "", *e.facts["tables"], sep="\n")
    finally:
        gone = session.restart()
    print("Nothing was written to the player. " + ("It restarts now." if gone else flash.HOLD))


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
        else:
            print(__doc__)
            return 2
    except (Problem, KeyboardInterrupt, OSError) as e:
        print(reason(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
