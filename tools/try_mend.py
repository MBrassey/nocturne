#!/usr/bin/env python3
"""Tries on a real player what every repair of its storage relies on: mend_write.bin, the program there that writes to the storage chips. For
developers; docs/dev/mend.md.

  try_mend.py [CHIP]          a block full of songs is copied into one that is not in use, compared, and that one is emptied again. The same
                              with a copy that has gaps, and with the pages of a table. Orders that would lose songs have to be refused
  try_mend.py --plan [CHIP]   only says which two blocks that would be. Nothing is written

CHIP: 0 to 3, if not the first one. --dark: the player's screen stays as it is.

Before anything is written, all tables are read twice and kept in a file, and all four chips have to be in order. Only one block is ever
written to or emptied. The player's tables call it empty all the time, and it is the one that the player would use last. So wherever this ends, every
song is where it was, and the player starts as always. Each line says RIGHT or NOT RIGHT. The first one that is not right ends it: nothing more
is written then, and the player waits in USB recovery. The same command begins with emptying that block if there is something left in it. It
takes two or three minutes."""
import argparse
import contextlib
import hashlib
import random
import sys
import time
from collections import namedtuple

import flash
import mend
import parts
import remedy
import screen
import tables
from remedy import KB, NEARLY_ALL, Step
from tables import BROKEN, DATA, EMPTY, GOOD, LIST
from usb import NoReply, Problem, reason

WRITER = "mend_write.bin"
SHORT, GAPS = 64, (1, 30, 63)  # so many pages has the second copy, and to these nothing was ever written
TABLES = 3  # pages of a table: one, one that says that it is being changed, and the next one
BLANK = b"\xff" * (KB * NEARLY_ALL)

# chip, piece: which piece of the disk is copied; source: the block with it; target: the empty one; beside: what each page of the copy says of
# itself, but for its place; other: a block with other songs
Plan = namedtuple("Plan", "chip piece source target beside other")


class Surprise(Problem):
    """Something is not as it should be"""


# ---- what is there before
def last_ones(now):
    """The blocks that the list calls empty, and how often each has been emptied. First those that the player would use last. Without those among
    which the boot program looks for its tables, and without those that were put aside"""
    those = [(often, i, block) for i, (block, often) in enumerate(zip(now.free, now.often))
             if now.within <= block < now.chip.blocks and often < tables.WORN_OUT]
    return [(block, often) for often, _, block in sorted(those, reverse=True)]


def whole(pages, number, block):
    """What all pages of a block say of themselves"""
    return [p for got in pages.portions(number, block * pages.shape.pages, 1, pages.shape.pages) for p in got]


def left(pages, number):
    """What an earlier trial has left in this chip, as it was cut off: the step that empties that block. It is a copy of songs that are where the
    tables say, or a table that cannot count, or nothing that can be read. None: there is nothing, or it is something else"""
    chip = pages.chip(number)
    now = tables.Start(chip, only_read=True)
    if now.stuck or now.anew:
        return None
    for block, _ in last_ones(now):
        if chip.page(block, 0).state == chip.page(block, 1).state == EMPTY:
            continue
        inside = [(i, p.beside) for i, p in enumerate(whole(pages, number, block)) if p.state == GOOD]
        if all(kind == LIST << 12 | 0x8FF | number << 8 for _, (kind, *_) in inside):
            return Step("empty", block)
        said = {(kind, piece, third >> 12) for _, (kind, piece, third, _) in inside}
        kind, piece, age = said.pop()
        source = now.map[piece] if not said and kind == DATA << 12 | 0x8FF | number << 8 and piece < now.size else chip.blocks
        if source < chip.blocks and chip.age(source) == age and all(third & 0xFFF == i for i, (_, _, third, _) in inside) and not any(
                log and log.number == piece for log in now.logs[:tables.DISK_LOGS]):
            return Step("empty", block, near=(source,))
        return None
    return None


def odd(pages, others=(), gone=None):
    """What is not in order: [sentence]. others: pages that did not say the same twice. gone: (chip, step): as if this step had been done"""
    per = pages.shape.pages
    out = [f"chip {n} block {row // per} page {row % per} did not say the same twice" for n, row in others
           if not gone or (n, row // per) != (gone[0], gone[1].block)]
    for n in range(pages.shape.chips):
        chip = pages.chip(n)
        if gone and gone[0] == n:
            chip = remedy.Making(chip, [gone[1]]).chip
        truth = remedy.Truth(chip)
        as_it_is = remedy.end(chip, [], truth, {})
        why = [*mend.reasons(chip), *as_it_is.no, *as_it_is.later, *(f"block {block} has songs that no table names" for block in truth.near)]
        why += [f"the tables have to be made anew: {why}" for why in as_it_is.start.anew[:1]] + ["songs would be lost"] * bool(as_it_is.lost)
        out += [f"chip {n}: {sentence}" for sentence in dict.fromkeys(why)]
    return out


def choose(pages, number):
    """The plan for this chip, or None. The copy says that it is as old as the block that it is made of, and comes behind it: whenever the boot program
    should make all tables anew, it takes the first one of two such blocks, unless the other one has more pages. How old a block is only its first
    page says for sure: the original system writes the others with whatever it had in mind"""
    chip = pages.chip(number)
    now, own = tables.Start(chip, only_read=True), DATA << 12 | 0x8FF | number << 8
    logs = {log.number for log in now.logs[:tables.DISK_LOGS] if log}
    for target, often in last_ones(now):
        if any(p.state != EMPTY for p in whole(pages, number, target)):
            continue
        for piece in reversed(range(now.size)):
            source = now.map[piece]
            if piece in logs or source >= target or any(chip.page(source, page).state != GOOD for page in (0, chip.pages - 1)):
                continue
            if any(p.state != GOOD or (*p.beside[:2], p.beside[2] & 0xFFF) != (own, piece, i) for i, p in enumerate(whole(pages, number, source))):
                continue
            other = next((b for n, b in enumerate(now.map) if n != piece and b < chip.blocks and chip.page(b, 0).beside[:2] == (own, n)), None)
            return Plan(number, piece, source, target, (own, piece, chip.age(source) << 12, often), other)
    return None


# ---- what is there afterwards
def compared(plan, places, old, new):
    """What is wrong with a copy: [sentence]. places: which page each one was made of, or None; old, new: the pages of both blocks"""
    out, (kind, piece, age, often) = [], plan.beside
    for i, p in enumerate(new):
        if i >= len(places):
            out += [f"page {i} is not empty"] * (p.state != EMPTY)
        elif p.state != GOOD:
            out.append(f"page {i} {'is empty' if p.state == EMPTY else 'cannot be read'}")
        elif p.beside != (kind, piece, age | i, often):
            out.append(f"page {i} says {' '.join(f'{n:04x}' for n in p.beside)} of itself")
        elif p.data != (BLANK if places[i] is None else old[places[i]].data):
            out.append(f"page {i} is not the same")
    return out


def worst(pages):
    return max((p.fixed for p in pages if p.state == GOOD), default=0)


def is_same(was, now):
    return was.state == now.state and (was.state == BROKEN or (was.beside, was.data) == (now.beside, now.data))


def table(plan):
    """The steps that write some pages of a list into the empty block. Its sums are wrong, so nobody would ever believe it"""
    kind, rng = LIST << 12 | 0x8FF | plan.chip << 8, random.Random(1)
    for page in range(TABLES):
        data = bytes(KB) if page & 1 else rng.randbytes(16 * KB)
        yield Step("write", plan.target, page, (kind, 0x2001 if page & 1 else tables.total(data) + 1 & 0xFFFF, 0, plan.beside[3]), data)


def forbidden(plan):
    """Orders that the player has to refuse, as songs are in that block: (what it was asked for, the step)"""
    yield "to empty it, and nobody says where else its songs are", Step("empty", plan.target)
    if plan.other is not None:
        yield "to empty it, with a block that has other songs", Step("empty", plan.target, near=(plan.other,))
    yield "to write a table over it", next(table(plan))
    yield "to copy a page to where one is", Step("copy", plan.target, 0, plan.beside, ((plan.source, 0),))


class Trial:
    """session: one in which the maker's driver has switched the chips on. pages: all that was read before. lines: what was said"""

    def __init__(self, kit, session, number, folder):
        self.kit, self.s, self.number, self.folder = kit, session, number, folder
        self.pages, self.plan, self.lines, self.path, self.about, self.chips = None, None, [], None, {}, None

    def say(self, line):
        self.lines.append(line)
        print(line, flush=True)

    def judge(self, what, wrong, fine):
        """wrong: [sentence], nothing in it if all is as it should be"""
        more = f"; and {len(wrong) - 4} more" if len(wrong) > 4 else ""
        self.say(f"{'NOT RIGHT' if wrong else 'RIGHT':<11}{what}: {'; '.join(wrong[:4]) + more if wrong else fine}")
        if wrong:
            raise Surprise(what)

    def look(self):
        """Reads all tables twice, and keeps them in a file"""
        self.chips = mend.Chips(self.s, self.kit)
        self.pages = mend.Pages(self.chips.shape, self.chips.pages)
        self.path, self.about, others = mend.keep(self.pages, self.s, self.folder)
        return others

    def keep(self):
        """What was said belongs to the look"""
        if self.path:
            parts.save(self.path, mend.pack(self.pages, {**self.about, "trial": self.lines}))

    def do(self, step):
        """Why the player has not carried out this step, or None"""
        try:
            return self.chips.change(self.number, step)
        except NoReply:
            raise
        except Problem as e:
            return str(e)

    def inside(self, block, full):
        """All pages of a block, the first ones with 15 of the 16 KB that are in them"""
        per, pages = self.chips.shape.pages, mend.Pages(self.chips.shape, self.chips.pages)
        those = [(0, full, NEARLY_ALL), (full, per - full, 0)]
        return [p for first, n, size in those for got in pages.portions(self.number, block * per + first, 1, n, size) for p in got]

    def beside_it(self):
        """The first two pages of every other block of this chip: those that are not as they were"""
        per, blocks, _, out = self.chips.shape.pages, self.chips.shape.blocks, 0, []
        for row in 0, 1:
            for first in range(0, blocks, mend.AT_ONCE):
                for i, now in enumerate(self.chips.pages(self.number, first * per + row, per, min(mend.AT_ONCE, blocks - first), 0)):
                    was = self.pages.known.get((self.number, (first + i) * per + row))
                    if was and first + i != self.plan.target and was.state != BROKEN and (was.state, was.beside) != (now.state, now.beside):
                        out.append(f"block {first + i} page {row} is not as it was")
        return out

    def empty(self, step, what):
        why = self.do(step)
        wrong = [why] if why else [f"page {i} of block {step.block} is not empty" for i, p in enumerate(self.inside(step.block, 0)) if p.state != EMPTY]
        self.judge(what, wrong + self.beside_it(), f"block {step.block} is empty, all {self.chips.shape.pages} pages of it, and no other block has changed")

    def run(self, only_plan):
        self.say(f"{WRITER}: {hashlib.sha256((mend.ROOT / 'os/boot' / WRITER).read_bytes()).hexdigest()}")
        others, before = self.look(), left(self.pages, self.number)
        if before:
            self.judge("what is left of an earlier trial", odd(self.pages, others, (self.number, before)) or
                       [f"something in block {before.block}. The trial begins with emptying it"] * only_plan, f"something in block {before.block}. All else is in order")
            self.chips, self.plan = mend.Chips(self.s, self.kit, WRITER), Plan(self.number, None, None, before.block, None, None)
            self.empty(before, "that is emptied")
            others, self.plan = self.look(), None
        self.judge("before", odd(self.pages, others), f"all {self.chips.shape.chips} chips are in order, and say the same twice")
        self.plan = plan = choose(self.pages, self.number)
        self.judge("the plan", [] if plan else [f"chip {self.number} has no block full of songs with an empty one behind it"], plan and (
            f"chip {plan.chip}, block {plan.source} is full of songs, number {plan.piece} of the disk. They are copied into block {plan.target}, which is empty. "
            f"Only that one is written to, {self.chips.shape.pages + SHORT + TABLES} pages in all, and emptied six times"))
        if not only_plan:
            self.write()

    def write(self):
        plan, per = self.plan, self.chips.shape.pages
        self.chips = mend.Chips(self.s, self.kit, WRITER)
        self.pages.read = self.chips.pages
        songs, began = self.inside(plan.source, per), time.monotonic()
        self.judge("the songs", [f"page {i} cannot be read" for i, p in enumerate(songs) if p.state != GOOD] or
                   ["there is nothing in them"] * all(p.data == BLANK for p in songs),
                   f"{per} pages in {time.monotonic() - began:.1f} s, at most {worst(songs)} wrong bits in a KB")
        for places, what in ([*range(per)], "the copy"), ([None if i in GAPS else i for i in range(SHORT)], "a copy with gaps"):
            began = time.monotonic()
            why = self.do(Step("copy", plan.target, 0, plan.beside, tuple(None if i is None else (plan.source, i) for i in places)))
            took = time.monotonic() - began
            new = [] if why else self.inside(plan.target, len(places))
            self.judge(what, [why] if why else compared(plan, places, songs, new) + self.tired(len(places), songs, new),
                       f"{len(places)} pages in {took:.1f} s. The player has compared all of each page, and this computer 15 of its 16 KB. "
                       f"At most {worst(new)} wrong bits in a KB")
            done = next((asked for asked, step in forbidden(plan) if not self.do(step)), None)
            again = self.inside(plan.target, 0)
            self.judge("orders that would lose songs", [f"the player was asked {done}, and did it"] * bool(done) or [
                f"page {i} is not as it was" for i, (a, b) in enumerate(zip(new, again)) if (a.state, a.beside) != (b.state, b.beside)],
                f"{len([*forbidden(plan)])} of them, and all were refused")
            self.empty(Step("empty", plan.target, near=(plan.source,)), "emptied")
        steps = [*table(plan)]
        why = next((why for step in steps if (why := self.do(step))), None)
        new = [] if why else self.inside(plan.target, TABLES)
        self.judge("pages of a table", [why] if why else [f"page {i} is not as it was written" for i, (step, p) in enumerate(zip(steps, new)) if (
            p.state != GOOD or p.beside != step.beside or p.data != step.data.ljust(16 * KB, b"\xff")[:NEARLY_ALL * KB])] + [
                f"page {i} is not empty" for i, p in enumerate(new) if i >= TABLES and p.state != EMPTY], f"{TABLES} pages, each behind the one before")
        self.empty(Step("empty", plan.target), "emptied")
        after = self.inside(plan.source, per)
        self.judge("the songs", [f"page {i} is not as it was" for i, both in enumerate(zip(songs, after)) if not is_same(*both)], "as before")
        self.judge("everything else", self.changed(), "all that was read in the beginning is as it was, in all chips")

    @staticmethod
    def tired(n, old, new):
        """A block with all its pages has to be as good as others. In one that is not full the last pages get better with the next ones"""
        return [f"up to {worst(new)} wrong bits in a KB, and {worst(old)} in the songs themselves"] * (n == len(new) and worst(new) >= max(mend.NEAR, worst(old) + 1))

    def changed(self):
        """Reads all of the beginning once more. What can only be read now and then gets three more tries"""
        per, known = self.chips.shape.pages, self.pages.known
        others = mend.read_again(self.pages, lambda f: self.s.show(None, f))
        return [f"chip {n} block {row // per} page {row % per} is not as it was" for n, row in others
                if not any(is_same(known[n, row], *self.chips.pages(n, row, 1, 1, len(known[n, row].data or b"") // KB)) for _ in range(3))]


def main(a):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("chip", type=int, nargs="?", default=0, choices=range(4))
    p.add_argument("--plan", action="store_true")
    p.add_argument("--dark", action="store_true")
    a = p.parse_args(a)
    place, fine, began = mend.HOME, False, time.monotonic()
    kit = parts.prepare(place / "parts")
    flash.Session.reports = place / "player"
    session = flash.begin(kit, "read.bin", kind=mend.SwitchedOn)
    trial = Trial(kit, session, a.chip, place / "player")
    try:
        session.screen = None if a.dark else screen.Screen(session)
        trial.run(a.plan)
        fine = True
    except Surprise:
        pass
    except (Problem, KeyboardInterrupt, OSError) as e:
        trial.say(f"{'NOT RIGHT':<11}it did not come to its end: {reason(e)}")
    finally:
        with contextlib.suppress(Problem):
            if session.h and session.screen:
                session.screen.show("done" if fine else "stopped", 1)
        gone = session.h and session.restart(stay=not fine)
        trial.keep()
    took = time.monotonic() - began
    if fine:
        print(f"\nRIGHT: {'that can be tried' if a.plan else 'all of it'}. That took {took:.0f} seconds. " + ("The player restarts now." if gone else flash.HOLD))
    else:
        print("\nNOT RIGHT. It stopped there, and nothing more was written. " + ("The player waits in USB recovery." if gone else flash.HOLD) + (
            f"\nThere may be something left in block {trial.plan.target}, which the player calls empty. The same command begins with emptying it." if trial.plan else ""))
    print(*([f"Kept in {trial.path}"] if trial.path else []))
    return not fine


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        print(reason(e))
        sys.exit(1)
