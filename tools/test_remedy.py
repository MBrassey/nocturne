#!/usr/bin/env python3
"""Tries what puts the storage's tables in order (tools/remedy.py, and the half of tools/mend.py that writes) on a model of the player.

  test_remedy.py                                the player's part alone: what os/boot/mend_write.bin does, and what it refuses to do
  test_remedy.py --boot BOOTRECORD --parts DIR  and all of it, with the player's own boot program and storage driver: DIR as in tools/test.sh

[--seed N] [--rounds N] [--cuts N]"""
import argparse
import contextlib
import functools
import multiprocessing
import os
import random
import re
import struct
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash
import mend
import parts
import remedy
import storage_sim
from storage_sim import CHIP
from tables import DATA, DIRECTORY, IMAGE, LIST, LOG, MAP, NO, Start, left_over, numbers, open_ends, total
import test_mend
import try_mend
from test_mend import Alone, almost_complete, anew, being_changed, boots, check, crowd, in_the_list, old_songs, straight, used, well_used

PAGE, NONE = 16384, b"\xff" * 8  # bytes of a page; the extra ones of an empty one
NOTHING = b"\xff" * PAGE
on_disk = functools.partial(test_mend.on_disk, first=0)
BOOTS = 5  # blocks at the beginning of the first chip that hold the boot program
WITH_SECOND = 6  # this page shares its cells with the second one of a block
WRITE, WIPE = mend.WRITE, mend.WIPE


def beside(kind, chip, second=0, third=0, fourth=0):
    return struct.pack("<4H", kind << 12 | 0x8FF | chip << 8, second, third, fourth)


def is_table(extra, chip):
    return extra[0] == 0xFF and DIRECTORY <= extra[1] >> 4 <= LIST and extra[1] & 7 == chip


def number_of(those):
    """What Nocturne makes of a list that it writes: sign_of() in os/src/nand.c"""
    out = 0
    for i, word in enumerate(those[:144]):
        if i >= 64 or i < 56 and not i & 2:
            out = (out ^ word) * 0x01000193 + 1 & 0xFFFFFFFF
    return out


def signed(f):
    """As if Nocturne had written all lists in this storage: that number is in the place of the fifteenth log"""
    for at, (data, extra) in f.p.items():
        if at not in f.fail and is_table(extra, at[0] // CHIP) and extra[1] >> 4 == LIST and total(data) == numbers(extra, 1, 1)[0]:
            those = [*numbers(data, 0, 512)]
            number = number_of(those)
            those[57:59] = number & 0xFFFF, number >> 16
            f.p[at] = struct.pack("<512H", *those) + data[1024:], extra[:2] + struct.pack("<H", sum(those) & 0xFFFF) + extra[4:]
    return f


def is_mark(extra, chip):
    """As the boot program sometimes writes it: without any kind"""
    return extra[:2] == bytes((0xFF, chip))


# ---- the player's part alone ----
KINDS = ("tables", "tables of another chip", "songs", "system", "boot program", "nothing", "a torn first page", "a torn first page before songs",
         "a torn second page", "a torn page behind tables", "half emptied", "as good as empty", "bad", "bad, by its second page", "tables, and bad",
         "songs behind tables", "a factory's list")


def fill(f, rng, chip, block, what):
    """Makes this block one of KINDS"""
    at, kind = CHIP * chip + block, rng.randrange(DIRECTORY, LIST + 1)

    def put(page, extra, torn=False):
        f.p[at, page], f.top[at] = (rng.randbytes(PAGE), extra), page
        if torn:
            f.fail.add((at, page))
    songs = beside(4, chip, rng.randrange(1900))
    if what in ("tables", "tables of another chip", "a torn page behind tables", "tables, and bad", "songs behind tables", "a torn second page"):
        whose = (chip + 1) % 4 if what == "tables of another chip" else chip
        for page in range(rng.choice((2, 3, 4, 9)) if what != "a torn second page" else 1):
            put(page, struct.pack("<4H", 0xFF | whose << 8, 0, 0xFF, 0) if page & 1 and rng.random() < .3 else beside(kind, whose))
        if what == "songs behind tables":
            put(f.top[at] + 1, songs)
        elif what in ("a torn page behind tables", "a torn second page"):
            put(f.top[at] + 1, rng.randbytes(8), True)
        elif what == "tables, and bad":
            put(rng.randrange(2), bytes(8), True)
            f.top[at] = max(page for b, page in f.p if b == at)
    elif what in ("songs", "system", "boot program", "a factory's list", "a torn first page before songs"):
        extra = {"system": struct.pack("<4H", 0x40FF | chip << 8, 3, 0, 0), "boot program": struct.pack("<4H", 0x88FF, 0, 0, 0),
                 "a factory's list": beside(14, chip)}.get(what, songs)
        for page in range(rng.choice((1, 2, 7, 40))):
            put(page, extra)
        if what == "a torn first page before songs":
            put(max(f.top[at], 1), songs)
            put(0, rng.randbytes(8), True)
            f.top[at] = max(page for b, page in f.p if b == at)
    elif what == "a torn first page":
        put(0, rng.choice((songs, rng.randbytes(8), beside(kind, chip))), True)
    elif what in ("half emptied", "as good as empty"):
        for page in range(rng.choice((1, 3, 30))):
            put(page, rng.randbytes(8) if what == "half emptied" else NONE, True)
    elif what in ("bad", "bad, by its second page"):
        put(0, bytes(8) if what == "bad" else NONE, True)
        if what == "bad, by its second page":
            put(1, bytes(8), True)


def where(f, at, number):
    """The newest page of each number in a block of songs, {number: page}, or None if there is anything else"""
    out, own = {}, 0x48FF | at // CHIP << 8
    for page in range(512):
        if (at, page) in f.p and (at, page) not in f.fail:
            kind, of, third, _ = struct.unpack("<4H", f.p[at, page][1])
            if (kind, of) == (own, number) and third & 0xFFF < 512:
                out[third & 0xFFF] = page
            elif kind != own + 0x9000 and (kind, of) != (own, 0xFFFF):  # the table of a log; a page of nothing
                return None
    return out


def newest(f, at, number):
    """The same with what is in them, or None for a page that nobody can read all of"""
    out = where(f, at, number)
    return out and {i: f.p[at, page][0] if None not in f.hard.get((at, page), {}).values() else None for i, page in out.items()}


def is_elsewhere(f, chip, block, near):
    """Whether one or two other blocks have all songs that are in this one, or something newer. The rule is that of mend.c"""
    def first(b):
        at = CHIP * chip + b, 0
        return struct.unpack("<4H", f.p[at][1]) if at in f.p and at not in f.fail else (0,) * 4
    firsts = {b: first(b) for b in (block, *near)}
    number = firsts[near[0]][1] if near else 0
    if not near or block in near or any(firsts[b][:2] != (0x48FF | chip << 8, number) or number >= 0x4000 for b in near):
        return False
    here, *there = (newest(f, CHIP * chip + b, number) for b in (block, *near))
    if here is None or None in there:
        return False
    log = [i for i, b in enumerate(near) if firsts[block][1] == number and (firsts[b][2] - firsts[block][2]) >> 12 & 15 == 1][-1:]
    # the log is becoming the block itself: its pages are in their places, and there is one for each of this block
    becomes = log and len(near) == 1 and all(i == page for i, page in where(f, CHIP * chip + near[0], number).items()) and here.keys() <= there[0].keys()

    def is_fine(i, data):
        has = [those.get(i) for those in there]
        if data is None:  # lost already, but perhaps not for ever: so another block has to have such a page, too
            return any(i in those for those in there)
        return data in has or data == NOTHING or log and has[0] is not None and (becomes or len(near) == 2 and has[0] == has[1])
    return all(is_fine(i, data) for i, data in here.items())


def may(f, chip, block, page, what, extra, data, near=()):
    """The rules in docs/dev/mend.md, by what the model knows of the storage. 0, or why not"""
    if not chip and block < BOOTS or block >= 2048:
        return mend.FORBIDDEN
    at = CHIP * chip + block
    those = {q: f.p[at, q][1] for q in range(512) if (at, q) in f.p}
    good = {q: x for q, x in those.items() if (at, q) not in f.fail}
    marked = any(q in those and q not in good and those[q] == bytes(8) for q in (0, 1))
    if any(not is_table(x, chip) and not is_mark(x, chip) for x in good.values()):  # songs, the system, something of another chip
        if page or marked or what == WRITE and extra != bytes(8):
            return mend.FORBIDDEN
        return 0 if is_elsewhere(f, chip, block, near) else mend.STAYS
    if what == WIPE:
        fine = page == 0 and not marked
    elif extra == bytes(8):
        fine = page == 0 or page == 1 and WITH_SECOND not in those
    elif page == 0:
        fine = not good and not marked and (is_table(extra, chip) or extra[:4] == struct.pack("<2H", 0x48FF | chip << 8, 0x4000 + block))
    else:
        first = those.get(0, bytes(8))
        fine = page not in those and page - 1 in those and is_table(extra, chip) and is_table(first, chip) and extra[1] >> 4 == first[1] >> 4
    return 0 if fine else mend.FORBIDDEN


class Writes(Alone):
    """Only mend_write.bin, without a computer"""
    def __init__(self, storage):
        super().__init__(storage, "mend_write.bin")

    def order(self, chip, row, what, extra, data, near=(), count=1, anyway=0, again=None):
        """Why it was not done, or 0, and how many pages were. None: there was no answer in time"""
        again = ~row & 0xFFFFFFFF if again is None else again
        order = struct.pack("<6I", what, chip, row, 0, count, anyway) + bytes((12, 13, 14, 15)) + struct.pack("<I", again)
        self.w(mend.ORDER, order + extra + struct.pack("<2I16x", *([512 * b for b in near] + [mend.NOWHERE] * 2)[:2]) + data)
        r = self.program(flash.CODE, mend.LONG)
        name, why, done, _ = struct.unpack("<4s3I", self.r(struct.unpack("<I", self.r(r, 4))[0], 16)) if r else (b"", 0, 0, 0)
        return (why, done) if name == b"MEND" else (None, 0)

    def do(self, chip, block, page, what, extra, data, again=None, near=()):
        why, done = self.order(chip, 512 * block + page, what, extra, data, near, again=again)
        return why if done == (not why) else None


def writes(rng, rounds):
    f = storage_sim.Flash(32, 512)
    blocks = {(chip, block): what for chip in range(4) for what, block in zip(KINDS, rng.sample(range(80, 2048), len(KINDS)))}
    for (chip, block), what in blocks.items():
        fill(f, rng, chip, block, what)
    for chip in 0, 1, 2:  # the last one has no table where they belong: nothing says that it can be read just now
        fill(f, rng, chip, 7, "tables")
    f.wrong = []
    p, wrong, done, refused = Writes(f), [], {WRITE: 0, WIPE: 0}, 0
    before = p.around()
    for i in range(rounds):
        (chip, block), what = rng.choice([*blocks.items()] * 9 + [((0, b), "boot program") for b in range(BOOTS)] + [((1, 2048), "no block")])
        at = CHIP * chip + block
        last = f.top.get(at, -1)
        order = WIPE if rng.random() < .3 else WRITE
        page = max(0, min(511, rng.choice((0, 0, 0, 1, last, last + 1, last + 1, last + 1, last + 2, 511) if order == WRITE else (0, 0, 0, 0, 1))))
        first = f.p.get((at, 0), (0, beside(DIRECTORY, chip)))[1]
        extra = rng.choice([first[:2] + rng.randbytes(6)] * 4 + [bytes(8)] * 2 + [
            beside(rng.randrange(DIRECTORY, LIST + 1), chip), beside(MAP, chip ^ 1), NONE, rng.randbytes(8),
            beside(DATA, chip, 0x4000 + block), beside(DATA, chip, 0x4000 + block ^ 1), beside(DATA, chip, 5)])
        data = rng.randbytes(PAGE)
        again = rng.choice((0, 512 * block + page, ~(512 * block + page) - 512 & 0xFFFFFFFF)) if rng.random() < .05 else None
        want = again is None and not may(f, chip, block, page, order, extra, data)
        those = {q for q in range(512) if (at, q) in f.p}
        begins = want and order == WRITE and extra != bytes(8) and page == 0  # right before that the block is emptied
        if want and (order == WIPE or those) and all((at, q) in f.fail for q in those):
            want = chip != 3
        was, steps = f.twin(), f.programs + f.erases + (begins and want)
        why = p.do(chip, block, page, order, extra, data, again)
        then = was.twin()
        if want and order == WIPE:
            then.empty(at)
        elif want:
            if begins:
                then.empty(at)
            then.p[at, page] = data, extra
            if extra == bytes(8):  # over what is there, as the maker's driver does it, too
                f.wrong = []
                if f.real:  # what becomes of it there the chips know
                    then.p[at, page] = f.p.get((at, page))
                    then.fail = then.fail - {(at, page)} | f.fail & {(at, page)}
        as_told = why in ((0,) if want else (mend.FORBIDDEN, mend.STAYS)) and f.programs + f.erases == steps + want
        if not as_told or f.p != then.p or f.fail != then.fail or f.wrong:
            wrong.append((i, what, chip, block, page, order, extra.hex(" "), why, want, f.wrong))
            f.wrong = []
        done[order] += want
        refused += not want
        if want and extra == bytes(8) and order == WRITE:  # as on a real player: nobody can read such a page
            f.fail.add((at, page))
        if want and rng.random() < .8:  # as it was
            f.empty(at)
            f.p.update({k: v for k, v in was.p.items() if k[0] == at})
            f.fail.update(k for k in was.fail if k[0] == at)
            f.top[at] = was.top.get(at, -1)
    check(not wrong and min(*done.values(), refused) > rounds // 25, f"{rounds} orders for blocks of {len(KINDS)} kinds: {done[WRITE]} pages were "
          f"written and {done[WIPE]} blocks emptied, as it was asked. {refused} times that was not allowed, and nothing has changed", wrong[:3], done,
          refused)
    songs(rng, rounds // 4, f, p)
    check(p.around() == before and not any(p.levels.values()) and p.orders <= {0x3000, 0xEF, 0xD060, 0x70, 0x80} and p.clocks == {0x10},
          "afterwards all is as before: how the chips read, the pins, which chip is meant; and all of it with the slowest clock", p.levels, p.orders,
          p.clocks)
    troubles(rng, f, blocks)


def family(rng, f, chip, blocks):
    """One piece of the disk in five blocks: an old block, the log that belongs to it, a copy of both, one that was only begun, and an empty block.
    Sometimes all pages of the log are in their places. Returns its number, how old the copy is, which page is the newest for each place, and that"""
    number, age, last, now = rng.randrange(1900), rng.randrange(16), rng.choice((9, 20)), {}
    old, log, copy, begun, none = (CHIP * chip + b for b in blocks)

    def put(at, page, i, count, data):
        f.p[at, page], f.top[at] = (data, struct.pack("<4H", 0x48FF | chip << 8, number, count % 16 << 12 | i, 0)), page
    for at in (CHIP * chip + b for b in blocks):
        f.empty(at)
    for i in range(rng.choice((0, 1, last))):
        now[i] = 512 * (old % CHIP) + i
        put(old, i, i, age, struct.pack("<II", old, i) * (PAGE // 8))
    in_places = rng.random() < .3
    for page in range(rng.choice((3, last))):
        i = page if in_places else rng.randrange(last)
        now[i] = 512 * (log % CHIP) + page
        put(log, page, i, age + 1, struct.pack("<II", log, page) * (PAGE // 8))
    if rng.random() < .5:
        f.p[log, f.top[log] + 1] = rng.randbytes(PAGE), struct.pack("<4H", 0xD8FF | chip << 8, *(rng.randrange(65536) for _ in range(3)))
        f.top[log] += 1

    def newest(i):
        return f.p[CHIP * chip + now[i] // 512, now[i] % 512][0] if i in now else NOTHING
    for i in range(last):
        put(copy, i, i, age, newest(i))
    for i in range(rng.randrange(1, last)):
        put(begun, i, i, age + rng.randrange(2), newest(i))
    if rng.random() < .5:
        f.p[begun, f.top[begun]] = rng.randbytes(PAGE), f.p[begun, f.top[begun]][1]
        f.fail.add((begun, f.top[begun]))
    how, at = rng.randrange(8), rng.choice((old, log, copy, copy))
    if how == 0 and (at, 0) in f.p:  # not a copy, because of one bit
        page = rng.choice([q for b, q in f.p if b == at])
        data, extra = f.p[at, page]
        data = bytearray(data)
        data[rng.randrange(PAGE)] ^= 1 << rng.randrange(8)
        f.p[at, page] = bytes(data), extra
    elif how == 1 and (at, 0) in f.p:  # nobody can read a page, or only some of it
        page = rng.choice([q for b, q in f.p if b == at])
        if rng.random() < .5:
            f.fail.add((at, page))
        else:
            f.hard[at, page] = {rng.randrange(2, 16): None}
    elif how == 2:  # it has a page of something else in it
        put(at, f.top[at] + 1, 1, age, bytes(PAGE))
        data, extra = f.p[at, f.top[at]]
        f.p[at, f.top[at]] = data, rng.choice((struct.pack("<4H", 0x48FF | chip << 8, number ^ 1, 1, 0), beside(LIST, chip)))
    elif how == 3:  # and one that only says that nothing was ever written there
        f.p[at, f.top[at] + 1] = NOTHING, struct.pack("<4H", 0x48FF | chip << 8, 0xFFFF, 0xF000, 0)
        f.top[at] += 1
    return number, age, now, in_places


def songs(rng, rounds, f, p):
    """Blocks with songs are only emptied if another one has all of them, and only filled with copies"""
    wrong, done, refused, copied, damaged, became = [], 0, 0, 0, 0, 0
    for i in range(rounds):
        chip = rng.randrange(3)
        blocks = rng.sample([b for b in range(80, 2048) if (CHIP * chip + b, 0) not in f.p], 5)
        number, age, now, in_places = family(rng, f, chip, blocks)
        old, log, copy, begun, none = blocks
        if i % 3:
            block, near = rng.choice(((old, (copy, log)), (log, (copy,)), (begun, (old, log)), (begun, (log,)), (copy, (old, log)), (old, (copy,)),
                                      (old, (log,)), (log, (copy, old)), (begun, (copy,)), (copy, (none,)), (copy, (copy,)), (log, (old, begun)),
                                      (rng.choice(blocks), tuple(rng.sample(blocks, rng.randrange(3))))))
            if in_places and rng.random() < .5:
                block, near = old, (log,)
            zeros = rng.random() < .2
            extra, what = bytes(8), WRITE if zeros else WIPE
            want, had = may(f, chip, block, 0, what, extra, bytes(PAGE), near), (CHIP * chip + block, 0) in f.p
            was, why = f.twin(), p.do(chip, block, 0, what, extra, bytes(PAGE), near=near)
            if not want and not zeros:
                was.empty(CHIP * chip + block)
            elif not want:
                was.p[CHIP * chip + block, 0], f.wrong = f.p.get((CHIP * chip + block, 0)) if f.real else (bytes(PAGE), extra), []
            done, refused = done + (not want), refused + bool(want)
            became += not want and near == (log,) and block == old and had  # each of its pages was another one in the log
            fine = why == want and f.p == was.p
        else:  # a copy in one or two parts, all right or with something wrong in it
            rows = [now.get(k, mend.NOWHERE) for k in range(rng.choice((3, 20, 30)))]
            beside_it, at, count = struct.pack("<4H", 0x48FF | chip << 8, number, age % 16 << 12, rng.randrange(9)), 512 * none, len(rows)
            part, how, k = rng.randrange(1, count), rng.randrange(10), rng.randrange(count)
            if how == 0:
                rows[k] = rng.choice((512 * 2048, 512 * none, 512 * begun + 511, 512 * copy + (k + 1) % 9, 512 * 7))
            elif how == 1:
                beside_it = rng.choice((beside(LIST, chip), beside(DATA, chip, 0x4000 + none), beside_it[:4] + b"\1" + beside_it[5:],
                                        beside(DATA, chip ^ 1, number)))
            elif how < 5 and rows[k] != mend.NOWHERE:  # nobody can read all of this page
                f.hard[CHIP * chip + rows[k] // 512, rows[k] % 512] = {rng.randrange(2, 16): None}
            anyway, was = rng.randrange(2), f.twin()

            def source(k):
                """What the player would find for this place, or why it does not copy it"""
                row = rows[k]
                if row == mend.NOWHERE:
                    return NOTHING, 0
                place = CHIP * chip + row // 512, row % 512
                if row >= 512 * 2048 or row // 512 == none or place not in f.p:
                    return None, mend.FORBIDDEN
                kind, of, third, _ = struct.unpack("<4H", f.p[place][1])
                if (kind, of, third & 0xFFF) != (0x48FF | chip << 8, number, k):
                    return None, mend.FORBIDDEN
                return f.p[place][0], mend.DAMAGED if is_broken(f, place) and not anyway else 0
            fine, page = True, 0
            for first, n in (0, part), (part, count - part):
                r = p.order(chip, at + first, mend.COPY, beside_it, struct.pack(f"<{n}I", *rows[first:first + n]), count=n, anyway=anyway)
                want = mend.FORBIDDEN if how == 1 else 0
                while not want and page < first + n:
                    data, want = source(page)
                    if not want:
                        extra = beside_it[:4] + struct.pack("<H", struct.unpack_from("<H", beside_it, 4)[0] | page) + beside_it[6:]
                        was.p[CHIP * chip + none, page] = data, extra
                        page += 1
                bad = {k for k in f.p if f.p[k] != was.p.get(k)} | {k for k in was.p if k not in f.p}
                if anyway:  # what nobody can read is not known here either
                    bad = {(b, q) for b, q in bad if not (0 <= rows[q] < mend.NOWHERE and f.hard.get((CHIP * chip + rows[q] // 512, rows[q] % 512)))}
                fine = fine and r == (want, page - first) and not bad
                if want:
                    break
            copied, damaged = copied + (not want), damaged + (want == mend.DAMAGED)
            block, near, why = none, (how, part, k), r
        if not fine or f.wrong:
            wrong.append((i, chip, blocks, block, near, want, why, f.wrong[:2]))
        f.wrong = []
        for b in blocks:
            f.empty(CHIP * chip + b)
    check(not wrong and min(done, refused, copied) > rounds // 12 and damaged and became, f"{rounds} orders for one piece of the disk in several blocks: "
          f"{done} blocks were emptied, as others had the same, or as a log had become the block itself ({became}). {refused} were not, and {copied} copies "
          f"were made. {damaged} times a page could not be read", wrong[:3], done, refused, copied, damaged, became)


def troubles(rng, f, blocks):
    """Chips that refuse, that lie, and that do not answer any more"""
    chip = 1
    place = {what: block for (c, block), what in blocks.items() if c == chip}
    for block in place["nothing"], place["tables"]:
        f.empty(CHIP * chip + block)
    fill(f, rng, chip, place["tables"], "tables")
    table = CHIP * chip + place["tables"]
    page = f.top[table] + 1
    orders = ((place["nothing"], 0, WRITE, beside(LIST, chip)), (place["tables"], page, WRITE, f.p[table, 0][1]), (place["tables"], 0, WIPE, NONE))
    ways, late = [], 0

    def one(order, prepare=lambda g, p: None):
        nonlocal late
        g = f.twin()
        p = Writes(g)
        prepare(g, p)
        began, around = p.owner.ms, p.around()
        why = p.do(chip, *order, rng.randbytes(PAGE))
        late = max(late, p.owner.ms - began)
        return why, g, p.around() == around

    def refusing(g, p):
        g.refuses = lambda *_: True
    ways.append([one(order, refusing)[0] == mend.REFUSED for order in orders])

    def lying(g, p):
        """It says that all went well, but one bit is another one, or one page is still there"""
        write, wipe = g.program, g.erase

        def other(block, page, new):
            data = bytearray(new[0])
            data[rng.randrange(PAGE)] ^= 1 << rng.randrange(8)
            return write(block, page, (bytes(data), new[1]))

        def not_all(block):
            last = g.p.get((block, 0), (bytes(PAGE), NONE))
            wipe(block)
            g.p[block, 0] = last
            return 0
        g.program, g.erase = other, not_all
    ways.append([one(order, lying)[0] == mend.DIFFERENT for order in orders])
    for trouble, why in ("never ready", 1), ("not ready", 2), ("takes no byte", 3), ("a transfer without an end", 4):
        def from_now_on(g, p, trouble=trouble):
            p.owner.trouble, p.owner.early = trouble, True

        def while_it_writes(g, p, trouble=trouble):
            write, wipe = g.program, g.erase

            def then(do):
                def both(*a):
                    p.owner.trouble, p.owner.early = trouble, True
                    return do(*a)
                return both
            g.program, g.erase = then(write), then(wipe)
        for order in orders:
            got, g, around = one(order, from_now_on)
            ways.append([got == why and g.p == f.p and around])
            got, g, around = one(order, while_it_writes)
            ways.append([got == why, around])
    check(all(map(all, ways)) and late < 11000, f"a chip that refuses, one that lies, and one that does not answer any more: it says which, after "
          f"{late / 1000:.1f} s at most", ways)


# ---- what is decided, with the player's own boot program in the place of the maker's driver ----
def is_astray(f, at, page, extra):
    """Whether the maker's driver writes this page where it does not belong. It never looks whether a block was really emptied: one that refuses that
    refuses the page, too. When the power went away with the first page of a table, it goes on right behind that one: there is nothing to lose"""
    if f.refuses("program", at, page):
        return False
    if (at, page) in f.p or at < BOOTS or page != f.top.get(at, -1) + 1:
        return (at, page) not in f.nearly
    first = next((f.p[at, q][1] for q in range(page) if (at, q) in f.p and (at, q) not in f.fail), None)
    if first is None:
        return page > 0 and f.p[at, 0][1] == bytes(8)  # marked as a bad one
    was, now = first[1] >> 4, extra[1] >> 4
    mark = page & 1 and (is_table(extra, at // CHIP) or is_mark(extra, at // CHIP))  # with the numbers of whatever was written before
    return not (now == was or was == DATA and now == LOG or DIRECTORY <= was <= LIST and mark)


@contextlib.contextmanager
def watched(f, strays):
    """Notes all of them"""
    write = f.program

    def program(at, page, new):
        if is_astray(f, at, page, new[1]):
            strays.append((at, page, new[1].hex(" ", 2), f.p.get((at, 0), (0, b"empty"))[1].hex(" ", 2)))
        return write(at, page, new)
    f.program = program
    try:
        yield
    finally:
        del f.program  # a twin would get the one that writes into this storage


def without_marks(boot):
    """The player's own boot program has the same code as the driver that mend.MARKS is for"""
    for (_, old, new), at in zip(mend.MARKS, (0x11451E, 0x1145B0)):
        at -= storage_sim.BREC
        assert boot[at + 1] == 0xF0 == old[1] and boot[at + 3] & 0xF8 == 0xF8 == old[3] & 0xF8, "another boot program"
        boot = boot[:at] + new + boot[at + 4:]
    return boot


def is_broken(f, at):
    """Whether nobody can read this page, or a part of it"""
    return at in f.fail or None in f.hard.get(at, {}).values()


class Quick:
    """The player that remedy.Repair asks for, without a computer or a cable. cut: so many steps go well, and then the power goes away; way: what that
    leaves, as in storage_sim.Flash.off(), or by chance. Each step is a page that is written or a block that is emptied"""
    def __init__(self, f, boot, cut=None, way=None):
        self.f, self.boot, self.cut, self.way, self.starts, self.asked = f, without_marks(boot), cut, way, 0, []
        self.strays, self.stays, self.trail = [], [], []  # trail: whose each step is, or that a block is emptied. In the middle of a copy one is like another

    steps = property(lambda self: len(self.trail))

    def look(self, numbers):
        pages = straight(self.f)
        return {n: pages.chip(n) for n in numbers}

    def plan(self, steps):
        pass

    def do(self, n, step):
        f, at = self.f, CHIP * n + step.block
        if step.what == "copy":
            return self.copy(n, step)
        extra = struct.pack("<4H", *step.beside) if step.beside else NONE
        data = (step.data or b"").ljust(PAGE, b"\xff")
        if step.beside and step.beside[0] >> 12 == LIST and total(data) == step.beside[1]:
            assert numbers(data, 56, 4) == (NO, NO, NO, 0), "this list looks as if Nocturne had written it, which would then look at less by itself"
        why = may(f, n, step.block, step.page, WRITE if step.beside else WIPE, extra, data, step.near)
        assert why in (0, mend.STAYS), (n, step[:4], {q: (f.p[at, q][1].hex(" ", 2), (at, q) in f.fail) for q in range(512) if (at, q) in f.p})
        if why:
            self.stays.append((n, step.block))
            return remedy.STAYS
        begins = step.page == 0 and step.beside and any(step.beside)  # the program empties the block right before, whatever it looks like
        return begins and self.one(at, 0, None) or self.one(at, step.page, (data, extra) if step.beside else None, any_page=remedy.only_marks(step))

    def copy(self, n, step):
        f, at, (kind, number, age, often) = self.f, CHIP * n + step.block, step.beside
        assert not any((at, page) in f.p and (at, page) not in f.fail for page in range(512)), "there is something in this block"
        assert len(step.data) == 512 and not age & 0xFFF and step.block >= BOOTS * (not n)
        if why := self.one(at, 0, None):
            return why
        for page, place in enumerate(step.data):
            data, extra = f.p[CHIP * n + place[0], place[1]] if place else (NOTHING, struct.pack("<4H", kind, number, page, 0))
            assert struct.unpack("<2H", extra[:4]) == (kind, number) and struct.unpack_from("<H", extra, 4)[0] & 0xFFF == page, "another page"
            why = self.one(at, page, (data, struct.pack("<4H", kind, number, age | page, often)), "copy" if 1 < page < 510 else "ours")
            if why:
                return why
        return None

    def one(self, at, page, new, whose="ours", any_page=False):
        """A page that is written, or a block that is emptied. new: None. any_page: see remedy.only_marks(). What the cells lose with one of these steps nobody
        else is to blame for: f.real.taken"""
        taken = self.f.real and self.f.real.taken
        try:
            return self.step(at, page, new, whose, any_page)
        finally:
            if self.f.real:
                self.f.real.taken = taken

    def step(self, at, page, new, whose, any_page):
        f = self.f
        self.trail.append(whose if new else "empty")
        if self.cut == 0:
            if not f.refuses("program" if new else "erase", at, page):
                cut_with(f, "program" if new else "erase", at, page, new, self.way)
                if new and new[1] == bytes(8) and (at, page) in f.p:
                    f.fail.add((at, page))
            raise storage_sim.Off
        self.cut = self.cut and self.cut - 1
        size = new and new[1] == bytes(8) and size_anew(f, at // CHIP)
        if f.refuses("erase" if not new else "zeros" if new[1] == bytes(8) else "program", at, page):
            if new and random.random() < .7:
                extra = random.choice((new[1], new[1], random.randbytes(8)))
                f.p[at, page], f.top[at] = (random.randbytes(PAGE), extra), max(page, f.top.get(at, -1))
                f.fail.add((at, page))
            elif not new and random.random() < .5:  # it is not empty, but nothing in it can be read any more
                f.fail |= {(at, q) for q in range(512) if (at, q) in f.p}
            return "refused"
        self.carry_out(at, page, new)
        assert not size or size_anew(f, at // CHIP) >= size, f"block {at} is marked as bad, and the disk gets smaller with that"
        if new and new[1] != bytes(8) and (f.p[at, page] != new or is_broken(f, (at, page))) and not any_page:
            return "other contents"
        return None

    def carry_out(self, at, page, new):
        if not new:
            self.f.empty(at)
            return
        self.f.top[at] = max(page, self.f.top.get(at, -1))
        if self.f.real:
            self.f.real.write(self.f, (at, page), new)
        else:
            self.f.p[at, page] = new
        if new[1] == bytes(8):  # as on a real player: nobody can read such a page
            self.f.fail.add((at, page))

    def make(self, seconds):
        assert 20 <= seconds <= 300
        self.starts += 1
        self.f.cut, self.f.way, before = self.cut, self.way, self.f.programs + self.f.erases
        try:
            with watched(self.f, self.strays):
                boots(self.f, self.boot)
            return True
        except storage_sim.Stuck:
            return False
        finally:
            self.trail += ["theirs"] * (self.f.programs + self.f.erases - before)
            self.cut, self.f.cut, self.f.way = self.f.cut, None, None

    def agree(self, pages):
        self.asked.append(pages)
        return True


def worn(rng, f, kind, chip):
    """The block with this table takes nothing any more, not even that it is emptied, or at most the zeros that mark a bad block. The system has
    noticed that, and says in the directory that it is being changed, so that the next start makes all tables anew"""
    start = Start(straight(f).chip(chip), only_read=True)
    parts_of_map = [t.block for t in start.parts.values() if t.says == MAP]
    block = {DIRECTORY: start.directory.block, LIST: start.list.block, IMAGE: start.parts[0].block, MAP: rng.choice(parts_of_map)}[kind]
    at = CHIP * chip + block
    page, extra = f.top[at] + 1, f.p[at, 0][1]
    if kind == DIRECTORY or rng.random() < .5:  # there is something, but nobody can read it
        f.p[at, page], f.top[at] = (rng.randbytes(PAGE), rng.choice((extra, rng.randbytes(8)))), page
        f.fail.add((at, page))
    if kind != DIRECTORY:
        being_changed(f, CHIP * chip + start.directory.block)
    takes = rng.choice((None, "zeros"))
    f.refuses = lambda what, b, page: b == at and what != takes


def worn_songs(rng, f, takes):
    block, _ = old_songs(rng, f)
    f.refuses = lambda what, b, page: b == block and what != takes


def forgotten(rng, f, lasts=(300, 511)):
    """The map names an empty block for a piece of the disk, and no table names the block that has it. Returns what is on the disk"""
    start = Start(straight(f).chip(0), only_read=True)
    number = rng.choice(sorted(set(range(2, start.size)) - {log.number for log in start.logs[:14] if log}))
    part, gone, last, count = start.parts[1 + number // 256], [], rng.choice(lasts), rng.randrange(16) << 12
    f.empty(start.map[number])
    for page in range(last + 1):
        f.p[start.map[number], page] = struct.pack("<II", number, page) * 2048, beside(DATA, 0, number, count | page)
    f.top[start.map[number]] = last
    want = on_disk(f)

    def take(v):
        i = next(i for i in range(103, 63, -1) if v[i] != 0xFFFF)
        gone.append(v[i])
        v[i] = v[i + 40] = 0xFFFF
    in_the_list(f, 0, take)
    data, extra = f.p[part.block, part.page]
    data = data[:2 * (number % 256)] + struct.pack("<H", gone[0]) + data[2 * (number % 256) + 2:]
    f.p[part.block, part.page] = data, extra[:2] + struct.pack("<H", sum(struct.unpack("<512H", data[:1024])) & 0xFFFF) + extra[4:]
    return want


def looks_bad(rng, f, chip):
    """All of the first blocks are in use, and the one with the list only looks bad: the power went away with its first page. Now the boot program
    finds no place for another list where it looks for it, so every start makes all tables anew"""
    start = Start(straight(f).chip(chip), only_read=True)
    front, far = start.within, [i for i, b in enumerate(start.map) if b >= start.within and (CHIP * chip + b, 0) not in f.p]
    there = {b: i for i, b in enumerate(start.map)}
    tables = {t.block for t in (start.directory, start.list, *start.parts.values())}
    songs = [i for b, i in there.items() if b < front and (CHIP * chip + b, 0) not in f.p]
    rows = list(start.map)

    def swap(v):
        for i in range(64, 104):
            if v[i] < front:
                number = far.pop()
                rows[number], v[i] = v[i], rows[number]
                songs.append(number)
    in_the_list(f, chip, swap)
    for part in start.parts.values():
        if part.says == MAP:
            at = CHIP * chip + part.block, part.page
            data, extra = f.p[at]
            those = rows[256 * part.part:][:part.blocks]
            data = struct.pack(f"<{len(those)}H", *those) + data[2 * len(those):]
            f.p[at] = data, extra[:2] + struct.pack("<H", sum(struct.unpack("<512H", data[:1024])) & 0xFFFF) + extra[4:]
    for number in songs:
        at = CHIP * chip + rows[number]
        for page in range(3):
            f.p[at, page] = struct.pack("<II", number, page) * 2048, beside(DATA, chip, number, page)
        f.top[at] = 2
    want, at = on_disk(f), CHIP * chip + start.list.block
    assert all((CHIP * chip + b, 0) in f.p for b in range(BOOTS * (not chip), front) if b not in tables)
    f.empty(at)
    f.p[at, 0], f.top[at] = (rng.randbytes(PAGE), rng.randbytes(8)), 0
    f.fail.add((at, 0))
    return want


def begun(rng, f, less=False):
    """The power went away with a copy: a block that the list still calls empty has the first pages of a block of the disk, as they are now. Such a
    copy counts as old as the block that it is to replace. less: it has fewer pages than that one. Returns the block"""
    start = Start(straight(f).chip(0), only_read=True)
    logs = {log.number: log.block for log in start.logs[:14] if log}
    number = rng.choice([i for i, b in enumerate(start.map) if f.top.get(b, 0) > 8] or [i for i, b in enumerate(start.map) if (b, 0) in f.p])
    old, at, now = start.map[number], rng.choice(start.spares), {}
    for block in [old] + [logs[n] for n in (number,) if n in logs]:
        for page in range(f.top.get(block, -1) + 1):  # a log may have been begun, and nothing is in it yet
            data, extra = f.p[block, page]
            if extra[1] >> 4 == DATA:
                now[page if block == old else struct.unpack_from("<H", extra, 4)[0] & 0xFFF] = data
    pages, count = rng.choice((1, 2, f.top[old] // 2) if less else (1, 2, 300, 511, 512)), f.p[old, 0][1][5] >> 4
    for page in range(pages):
        f.p[at, page] = now.get(page, bytes(PAGE)), beside(DATA, 0, number, count << 12 | page, 3)
    f.top[at] = pages - 1
    if rng.random() < .5:  # and this page is not finished
        f.p[at, pages - 1] = rng.randbytes(PAGE), rng.choice((f.p[at, pages - 1][1], rng.randbytes(8)))
        f.fail.add((at, pages - 1))
    return at


def begun_over_little(rng, f, short):
    """The same with a block that only ever got its first pages, as the end of a file does. In a copy of such a one the rest are pages with all bits set, and
    nobody else has those: but nothing is in them. short: it has a log that was just begun, and looks like a bad block. So the player's own start does
    not find that, and the copy is the first try of a repair. Returns what is on the disk, or False if there is no such block"""
    if short and first_pages(rng, f, True, True) is False:
        return False
    chips = [straight(f).chip(c) for c in range(4)]
    starts = [Start(chip, only_read=True) for chip in chips]
    logs = [(c, log.number, log.block) for c, start in enumerate(starts) for log in start.logs[:14] if log]
    those = [(c, n) for c, n, log in logs if remedy.cut_short(chips[c], log)] if short else [
        (c, i) for c, start in enumerate(starts) for i, b in enumerate(start.map) if i > 1 and (c, i) not in [x[:2] for x in logs] and
        f.top.get(CHIP * c + b, 0) > 2]
    if not those:
        return False
    c, number = rng.choice(those)
    old = CHIP * c + starts[c].map[number]
    few, pages, age = rng.choice((1, 2, max(1, min(40, f.top[old] - 1)))), rng.choice((50, 300, 511)), f.p[old, 0][1][5] >> 4
    for page in range(few, 512):
        f.p.pop((old, page), None)
        f.fail.discard((old, page))
    f.top[old] = min(f.top[old], few - 1)
    want = on_disk(f)
    at = CHIP * c + rng.choice([b for b in starts[c].spares if b >= starts[c].within and (CHIP * c + b, 0) not in f.p])
    for page in range(pages):
        f.p[at, page] = want.get((c, number), {}).get(page, NOTHING), beside(DATA, c, number, age << 12 | page, 3)
    f.top[at] = pages - 1
    if rng.random() < .5:  # and the page behind them was not finished
        cut_with(f, "program", at, pages, (rng.randbytes(PAGE), rng.randbytes(8)), ("half", rng.randrange(3)))
    return want


def first_pages(rng, f, known=False, short=False):
    """The power went away with the first pages that were saved for a block of the disk since it was last put together: the list still calls the block they
    are in empty, and has no log for it. Returns what is on the disk: they are newer than all else there. Or False if every chip has as many logs as
    it can have, as then one of them would have been ended first. short: the power went away with the second page, and now the block looks like a bad
    one. known: that was in a later start of the player, and the list has the log"""
    chips = [straight(f).chip(c) for c in range(4)]
    starts = [Start(chip, only_read=True) for chip in chips]
    logs = [{log.number for log in start.logs[:14] if log} for start in starts]
    those = [(i, c) for c, start in enumerate(starts) if len(logs[c]) < 14
             for i, b in enumerate(start.map) if i > 1 and i not in logs[c] and (CHIP * c + b, 0) in f.p]
    if not those:
        return False
    number, c = rng.choice(those)
    at = CHIP * c + rng.choice([b for b in starts[c].spares if b >= starts[c].within and (CHIP * c + b, 0) not in f.p])
    old, want, age = on_disk(f), on_disk(f), chips[c].age(starts[c].map[number]) + 1 & 15
    for i, page in enumerate(rng.sample(range(512), 1 if short else rng.choice((1, 1, 3, 12)))):
        f.p[at, i] = struct.pack("<II", number, 0x7000 + page) * 2048, beside(DATA, c, number, (rng.randrange(16) if i else age) << 12 | page)
        want[c, number][page] = f.p[at, i][0]
        f.top[at] = i
    if short:
        f.p[at, 1], f.top[at] = (rng.randbytes(PAGE), bytes([rng.randrange(255)]) + rng.randbytes(7)), 1
        f.fail.add((at, 1))

    def begin(v):
        i, place = next(i for i in range(14) if v[4 * i] == 0xFFFF), v.index(at % CHIP, 64, 104)
        v[4 * i:4 * i + 4] = number, at % CHIP, 0, 0
        v[place] = v[place + 40] = 0xFFFF
    if known:
        in_the_list(f, c, begin)
    return want if known or not short else (old, want)  # what no table knows, and nobody can find any more, nobody was told to be saved


def cut_with(f, what, at, page=0, new=None, way=None):
    """The power goes away with this order to the chips. way: what that leaves, as in storage_sim.Flash.off(), or by chance"""
    f.board, f.cut, f.way = types.SimpleNamespace(moved=False), 0, way
    f.off(what, at, page, new)
    f.cut = f.way = None


def became(rng, f, last, torn=False):
    """A log has become the block itself, and lacks its last pages: only the old block has them, or that one was just to be emptied. torn: the power went
    away with the page behind this one. Returns what is on the disk"""
    number, old = almost_complete(f, last)
    new = Start(straight(f).chip(0), only_read=True).map[number]
    want = on_disk(f)
    want[0, number].update({page: f.p[old, page][0] for page in range(last + 1, 512)})
    if torn:
        cut_with(f, "program", new, last + 1, (rng.randbytes(PAGE), f.p[new, last][1][:4] + struct.pack("<2H", f.p[new, last][1][5] << 8 & 0xF000 | last + 1, 0)),
                 ("half", rng.randrange(3)))
    return want


def joined(rng, f, short):
    """Nocturne has put a block and its log together in another one, as the power had gone away with a page of that log. No table may be written as long as
    both are there. So they were just being emptied, the older one first, while the tables still named them. short: that log had just begun, and
    looked like a bad block. Else it had become the block itself, and lacked its last page. Returns what is on the disk, or False: first_pages()"""
    want = first_pages(rng, f, True, True) if short else became(rng, f, 510)
    if want is False:
        return False
    chips = [straight(f).chip(c) for c in range(4)]
    starts = [Start(chip, only_read=True) for chip in chips]
    if short:
        c, number, log = next((c, log.number, log.block) for c, s in enumerate(starts) for log in s.logs[:14] if log and remedy.cut_short(chips[c], log.block))
        old = starts[c].map[number]
    else:
        c, (number, (old, log)) = 0, *open_ends(starts[0]).items()
    to = CHIP * c + rng.choice([b for b in starts[c].spares if b >= starts[c].within and (CHIP * c + b, 0) not in f.p])
    for page in range(512):
        f.p[to, page] = want[c, number].get(page, NOTHING), beside(DATA, c, number, chips[c].age(old) << 12 | page, 1)
    f.top[to] = 511
    done = rng.randrange(5)
    for i, at in enumerate((CHIP * c + old, CHIP * c + log)):
        if done > 2 * i + 1:
            f.empty(at)
        elif done == 2 * i + 1:
            cut_with(f, "erase", at, way=("half", rng.randrange(1, 4)))
    return want


def table_gone(rng, f, chip, kind):
    """The block of this table was full, so it was just being emptied to begin there anew, or that was done, or its first page was not finished"""
    start = Start(straight(f).chip(chip), only_read=True)
    at = CHIP * chip + (start.list.block if kind == LIST else start.directory.block if kind == DIRECTORY else rng.choice(start.places[3:]))
    page, done = f.p[at, f.top[at]], rng.randrange(3)
    cut_with(f, "erase", at, way=("half", rng.randrange(1, 3))) if not done else f.empty(at)
    if done == 2:
        cut_with(f, "program", at, 0, page, ("half", rng.randrange(3)))


def as_if_bad(rng, f, chip):
    """An empty block looks like a bad one, as the power went away with its first page, and it cannot be emptied. All tables have to be made anew"""
    start = Start(straight(f).chip(chip), only_read=True)
    at = CHIP * chip + rng.choice(start.spares)
    f.p[at, 0], f.top[at] = (rng.randbytes(PAGE), bytes((rng.randrange(255),)) + rng.randbytes(7)), 0
    f.fail.add((at, 0))
    being_changed(f, CHIP * chip + start.directory.block)
    f.refuses = lambda what, b, page: b == at


def cut_off(rng, f, boot):
    """The power goes away while the original system saves something. Returns what is on the disk before that, and what would be if it went well"""
    before, at, size = on_disk(f), 0, 0
    whole = f.twin()
    m = storage_sim.Maker(whole, {}, boot, 4, 2048)
    at = rng.randrange(3 * f.per, m.disk() - 3 * f.per)
    size = rng.choice((32, 32 * 100, f.per, 2 * f.per + 77))
    data = rng.randbytes(512) * size
    whole.programs = whole.erases = 0
    m.save(at, data)
    steps = whole.programs + whole.erases
    m.leave()  # now its tables say so, too
    m = storage_sim.Maker(f, {}, boot, 4, 2048)
    f.cut = rng.randrange(steps)
    with contextlib.suppress(storage_sim.Off):
        m.save(at, data)
    f.cut = None
    return before, on_disk(whole)


def tables_half_anew(rng, f, boot):
    """The player's start makes all tables of a chip anew, as the power had gone away with one of them, and now it does so once more. The map comes first,
    with other empty blocks for the pieces of the disk that have nothing, and the old list may still count then"""
    c, kind = rng.randrange(4), rng.choice((DIRECTORY, LIST, MAP))
    start = Start(straight(f).chip(c), only_read=True)
    table = {DIRECTORY: start.directory, LIST: start.list, MAP: next(t for t in start.parts.values() if t.says == MAP)}[kind]
    being_changed(f, CHIP * c + table.block)
    whole = f.twin()
    whole.programs = 0
    boots(whole, boot)
    f.cut = rng.randrange(whole.programs)
    with contextlib.suppress(storage_sim.Off):
        boots(f, boot)
    f.cut = None


def gone_with_it(f, at, extra):
    """This page cannot be read any more: the power went away while a later one was written that shares its cells with it. extra: what it says of itself now"""
    f.p[at] = random.randbytes(PAGE), extra
    f.fail.add(at)


def headless(rng, f, says=None):
    """So it is with the first page of a log. says: what it says of itself now, or nothing: the same as before. Returns its block"""
    chip = straight(f).chip(0)
    at = rng.choice([log.block for log in Start(chip, only_read=True).logs[:14] if log and 2 < chip.last(log.block) < 500])
    gone_with_it(f, (at, 0), says or f.p[at, 0][1])
    return at


def hiding(rng, f):
    """A log in the tables was just being emptied when the power went away: most of its pages cannot be read, and still say where they belong. So
    nobody gets at the good ones that they stand for"""
    chip = straight(f).chip(0)
    at = rng.choice([log.block for log in Start(chip, only_read=True).logs[:14] if log and 40 < chip.last(log.block) < 500])
    for page in range(2, f.top[at] + 1):
        if (at, page) in f.p and rng.random() < .6:
            f.fail.add((at, page))


def lost_headless(rng, f, boot):
    """And then the power went away once more, so that the boot program has made all tables anew. It knows a log by its first page only, so that log is in no
    table now, and what was there before can be read without any error"""
    at = headless(rng, f, bytes((rng.randrange(255),)) + rng.randbytes(7))
    being_changed(f, Start(straight(f).chip(0), only_read=True).directory.block)
    boots(f, boot)
    assert at not in [log.block for log in Start(straight(f).chip(0), only_read=True).logs if log], "the boot program has found it"


def states(boot):
    """(what is wrong, what makes it so, whether every good block of a chip is needed). What makes it so returns what is on the disk then, as {(chip,
    number): {page: data}}, or two of them if each page may be as in the one or the other. None if nothing of that has changed"""
    kinds = (DIRECTORY, "directory", 2), (LIST, "list", 1), (IMAGE, "list of the system's blocks", 0), (MAP, "part of the map", 2)
    for kind, name, chip in kinds:
        yield f"the block with the {name} takes nothing any more", lambda rng, f, kind=kind: worn(rng, f, kind, 0), False
        yield f"the same in chip {chip}, which cannot do without a block", lambda rng, f, at=(kind, chip): worn(rng, f, *at), True
        if chip:
            yield f"the same with the {name} of chip {chip}", lambda rng, f, at=(kind, chip): worn(rng, f, *at), False
    yield "a block that looks bad cannot be emptied, in a chip that cannot do without it", lambda rng, f: as_if_bad(rng, f, 1), True
    yield "a chip with few empty blocks", lambda _, f: in_the_list(f, 1, few), False
    yield "a copy that was only begun", lambda rng, f: begun(rng, f) and None, False
    for short, words in (False, ""), (True, ", and its log looks like a bad block"):
        yield f"a copy that was only begun, of a block with few pages{words}", lambda rng, f, short=short: begun_over_little(rng, f, short), False
    yield "the list lacks a log that was just begun", first_pages, False
    yield "a log that was just begun looks like a bad block", lambda rng, f: first_pages(rng, f, True, True), False
    yield "a log that was just begun looks like a bad block, and the list lacks it", lambda rng, f: first_pages(rng, f, False, True), False
    yield "a block that the list calls empty cannot be emptied", stubborn, False
    yield "no table names a block with songs", forgotten, False
    yield "no table names a block with the first pages of a piece", lambda rng, f: forgotten(rng, f, (0, 1, 5)), False
    ways = ("can only be marked as bad", "zeros", False), ("a chip cannot do without", "zeros", True), ("takes nothing at all", None, False)
    for what, takes, needed in ways:
        yield f"a worn block with old songs that {what}", lambda rng, f, takes=takes: worn_songs(rng, f, takes), needed
    for kept, words in (True, ""), (False, ", and it says something else"):
        yield f"the first page of a log cannot be read any more{words}", lambda rng, f, kept=kept: headless(rng, f, None if kept else rng.randbytes(8)) and None, False
    yield "no table names a log whose first page cannot be read", lambda rng, f: lost_headless(rng, f, boot), False
    yield "a part of the map in the first block of chip 1", lambda _, f: first_block(f, 1), False
    yield "a list with nonsense in it", lambda _, f: in_the_list(f, 1, lambda v: v.__setitem__(slice(0, 4), (0, 0xFFFF, 0, 0))), False
    yield "no tables at all", lambda _, f: without_tables(f), False
    yield "the block for the list only looks bad", lambda rng, f: looks_bad(rng, f, 1), False
    for last in 503, 509, 510, 511:
        yield f"a log has become the block itself with pages up to {last}", lambda rng, f, last=last: became(rng, f, last), False
    for last in 503, 509, 510:
        yield f"a log has become the block itself, and was cut off after page {last}", lambda rng, f, last=last: became(rng, f, last, True), False
    for short, words in (True, "a log that looks like a bad block"), (False, "a block without its last page"):
        for i in range(2):
            yield f"a finished copy, and {words} was just being emptied, trial {i + 1}", lambda rng, f, short=short: joined(rng, f, short), False
    for kind, name in (DIRECTORY, "directory"), (LIST, "list"), (MAP, "part of the map"):
        yield f"the block of the {name} was just being emptied", lambda rng, f, kind=kind: table_gone(rng, f, 1, kind), False
    for lasts in (510, 511), (509, 510, 511):
        yield f"logs that are full up to page {lasts[0]} and on", lambda rng, f, lasts=lasts: crowd(rng, f, lasts) and on_disk(f), False
    yield "full logs, and the block with the list takes nothing any more", lambda rng, f: crowd_and_worn(rng, f, 14), False
    for i in range(3):
        yield f"a start was cut off while it made the tables anew, trial {i + 1}", lambda rng, f: tables_half_anew(rng, f, boot), False
    for i in range(3):
        yield f"the original system was cut off, trial {i + 1}", lambda rng, f: cut_off(rng, f, boot), False


def crowd_and_worn(rng, f, most):
    crowd(rng, f, (509, 510, 511), most)
    want = on_disk(f)
    worn(rng, f, LIST, 0)
    return want


def few(v):
    """The list has fewer than 26 logs and empty blocks. No start takes it as it is then"""
    logs = sum(v[4 * i] != 0xFFFF for i in range(16))
    for i in [i for i in range(40) if v[64 + i] != 0xFFFF][25 - logs:]:
        v[64 + i] = v[104 + i] = 0xFFFF


def first_block(f, chip):
    """The boot program has put a part of the map into the first block of this chip, and the directory is behind it. In the directory the number 0 counts
    as none, so every start makes all tables anew, and uses the same blocks again"""
    start = Start(straight(f).chip(chip), only_read=True)
    part, first = next(t.block for t in start.parts.values() if t.says == MAP), CHIP * chip
    assert start.directory.block == 0
    for page in range(512):
        those = [f.p.pop((at, page), None) for at in (first, first + part)]
        f.p.update({(at, page): what for at, what in zip((first + part, first), those) if what})
    f.top[first], f.top[first + part] = f.top[first + part], f.top[first]
    at = first + part, f.top[first + part]
    data, extra = f.p[at]
    v = [0 if block == part else block for block in struct.unpack("<512H", data[:1024])]
    f.p[at] = struct.pack("<512H", *v) + data[1024:], extra[:2] + struct.pack("<H", sum(v) & 0xFFFF) + extra[4:]


def enough(v):
    """The list has 26 logs and empty blocks, also if there are fewer: those that do not exist make up for the others"""
    known = sum(v[4 * i] != 0xFFFF for i in range(16)) + sum(v[64 + i] != 0xFFFF for i in range(40))
    for i in [i for i in range(40) if v[64 + i] == 0xFFFF][:max(0, 26 - known)]:
        v[64 + i], v[104 + i] = 0xFFFE, 0x7FFF


def stubborn(rng, f):
    at = begun(rng, f, True)
    f.refuses = lambda what, b, page: b == at


def without_tables(f):
    for at in {at for at, page in f.p if page == 0 and at >= BOOTS and is_table(f.p[at, 0][1], at // CHIP)}:
        f.empty(at)


def excused(f):
    """What the power has taken along, {((chip, number), page)}: on real chips the page that shares its cells with the one that the original system or the boot
    program was just writing. Nobody can bring that back"""
    those = [(block // CHIP, *struct.unpack("<3H", new[1][:6])) for block, _, new in (f.real.taken if f.real else ())]
    return {((chip, number), page & 0xFFF) for chip, kind, number, page in those if kind >> 12 == DATA}


def as_wanted(f, want, more=False):
    """Whether this is on the disk: want as states() has it. more: there may be something in places where nothing was. No file has those"""
    is_there = on_disk(f)
    if is_there is None:
        return False
    if not more and not isinstance(want, tuple) and not excused(f):
        return is_there == want
    gone = excused(f)
    there, *ways = [{(at, page): data for at, pages in those.items() for page, data in pages.items() if (at, page) not in gone}
                    for those in (is_there, *(want if isinstance(want, tuple) else (want,)))]
    return all(there.get(at) in [way.get(at) for way in ways] for at in {*(there if not more else ()), *(at for way in ways for at in way)})


def size_anew(f, chip):
    """How many blocks of the disk this chip has once all of its tables were made anew: that depends on how many good ones there are"""
    return Start(straight(f).chip(chip), True, only_read=True, refusing=()).size


SMALLER = "the disk would get smaller"


def halfway(f, want):
    """The blocks that the tables name for a piece of the disk with songs, and that were just being emptied when the power went away. Nobody can read what is in them. But the
    boot program and the maker's driver go by what each page says of itself all the same, and so a log like that hides the good ones: [(chip, block)]"""
    out, those = [], {at for way in (want if isinstance(want, tuple) else (want,)) for at in way}
    for c in range(4):
        start = Start(straight(f).chip(c), only_read=True)
        named = [*enumerate(start.map), *((log.number, log.block) for log in start.logs[:14] if log)]
        out += [(c, b) for n, b in named if CHIP * c + b in f.halfway and (c, n) in those and f.top.get(CHIP * c + b, -1) >= 0]
    return out


def in_order(f, boot, want, needed=False):
    """What is wrong with a storage that is said to be in order: whether three starts of the player find nothing to do, and all is on the disk.
    needed: a chip cannot do without the worn block. If nobody can read that one any more, the disk gets smaller when all tables are made anew, whatever
    was done. But not by a mark of the repair, see Quick.one()"""
    out = [] if as_wanted(f, want) else ["not all is on the disk"]
    out += [f"chip {c}: block {b} counts, and was just being emptied" for c, b in halfway(f, want)]
    sizes = [size_anew(f, chip) if needed else 2048 for chip in range(4)]
    out += [f"chip {c}: {why}" for c in range(4) for why in mend.reasons(straight(f).chip(c))
            if not needed or not (why.startswith(SMALLER) or (n := re.search(r"pages of block (\d+) of the disk", why)) and int(n[1]) >= sizes[c])]
    for i in range(3):
        before = f.programs + f.erases - f.no
        try:
            boots(f, boot)
        except (storage_sim.Stuck, AssertionError) as e:
            return [*out, f"start {i + 1}: {e}"]
        if i and f.programs + f.erases - f.no != before:  # a block that cannot be emptied is tried again and again, and nothing comes of that
            out.append(f"start {i + 1} still changes something")
    out += ["after the starts not all is on the disk"] * (not as_wanted(f, want)) + f.wrong
    out += [f"after the starts block {b} of chip {c} counts, and was just being emptied" for c, b in halfway(f, want)]
    g = f.twin()
    g.refuses = f.refuses
    if needed:
        want = tuple({(c, n): pages for (c, n), pages in way.items() if n < sizes[c]} for way in (want if isinstance(want, tuple) else (want,)))
    try:
        anew(g, boot, range(4))
        if on_disk(g) is None:  # they came into a block that takes none, as the boot program chooses it. It does that at every start then
            g.refuses = lambda *_: False  # so this shows whether anything is lost with that
            boots(g, boot)
        for chip in range(4) if needed and on_disk(g) is None else ():  # or it has too few empty blocks then, and that happens at every start as well
            in_the_list(g, chip, enough)
    except storage_sim.Stuck as e:
        return [*out, f"when all tables are made anew: {e}"]
    # the boot program may take a worn block for the right one then if all that has changed since is in the log. So old songs come back in places
    # that are empty by now
    out += [f"when all tables were made anew block {b} of chip {c} counts, and was just being emptied" for c, b in halfway(g, want)]
    return out + ["when all tables were made anew not all is on the disk"] * (not as_wanted(g, want, more=True))


def goes_on(f, boot, want, needed, more=2):
    """in_order(), but that a block is worn may only show when the player itself writes there: nothing had to be written there until then, or the repair
    that knew it was cut off. Then the next one has to put that right, and nothing may be lost on the way"""
    wrong = in_order(f, boot, want, needed)
    if not wrong or not more or wrong[0] == "not all is on the disk":
        return wrong
    g = f.twin()
    g.refuses = f.refuses
    if all(why.startswith("when all") for why in wrong):  # as if nothing was wrong before that
        with contextlib.suppress(storage_sim.Stuck):
            anew(g, boot, range(4))
    _, well, _ = repaired(g, boot)
    return goes_on(g, boot, want, needed, more - 1) if well is True else [*wrong, "and after the next repair", well]


def repaired(f, boot, cuts=(), way=None):
    """Repairs it, from the beginning again after each cut: (the Quick of the last time, what remedy.Repair says, the Repair)"""
    for cut in *cuts, None:
        quick = Quick(f, boot, cut, way)
        work = remedy.Repair(quick, 4)
        try:
            return quick, work.run() or work.left, work
        except storage_sim.Off:
            f.cut = None
    raise AssertionError("cut off without a cut")


def two_storages(seed, boot):
    """Both are in use and in order. The second one has no block to spare in any chip: if one more looks like a bad one, the disk gets smaller. None has a log that
    is nearly full and has no table: each start writes that behind it, and if the power goes away with that page there is no room left. This is refused"""
    for bad in (0, 2, 3), (12,):
        random.seed(f"{seed} {bad}")
        rng, full = random.Random(f"{seed} {bad}"), True
        while full:
            f = signed(well_used(rng, boot, bad))
            ends = [(CHIP * c + log.block, f.top[CHIP * c + log.block]) for c in range(4) for log in Start(straight(f).chip(c), only_read=True).logs[:14] if log]
            full = any(page > 505 and f.p[block, page][1][1] >> 4 == DATA for block, page in ends)
        yield f


def decisions(seed, boot, cuts):
    """What the repair makes of each state, and what is left of it if the power goes away twice on the way. As people get it only those that are not
    refused: so_far() has seen to the others"""
    base, tight = two_storages(seed, boot)
    fresh = used(random.Random(seed), boot, 4, 32, 512, 2048, rounds=0)
    boots(fresh, boot)
    for f, name in (base, "a storage in use"), (fresh, "one without any songs"):
        g = f.twin()
        quick, well, work = repaired(g, boot)
        check(well is True and not quick.steps + quick.starts and (g.p, g.fail) == (f.p, f.fail), f"{name} is in order: nothing is changed", well,
              work.done)
    for words, change, needed in states(boot):
        if remedy.ONLY_CUT and not words.startswith((*CUT_OFF, MAY_BE)):
            continue
        rng = random.Random(f"{seed} {words}")
        random.seed(rng.random())
        f = (tight if needed else base).twin()
        want = change(rng, f)
        if want is False:  # there is no such state of this storage
            continue
        want = want or on_disk(tight if needed else base)
        f.wrong, g = [], f.twin()
        quick, well, work = repaired(g, boot)
        if remedy.ONLY_CUT and words.startswith(MAY_BE) and well is not True and not quick.trail:
            continue
        done = "; ".join(dict.fromkeys(did for those in work.done.values() for did in those))
        bad = [] if well is True and not quick.asked + quick.strays else [well, quick.asked, quick.strays]
        wrong = in_order(g, boot, want, needed)
        bad += wrong if any(not why.startswith("when all tables are made anew: ") for why in wrong) else goes_on(g, boot, want, needed)
        again, steps = [], sorted({*range(min(2, quick.steps)), *(i for i, what in enumerate(quick.trail) if what != "copy")})
        empties = [i for i in steps if quick.trail[i] == "empty"]
        for n in range(cuts if steps and not bad else 0):  # the most can go wrong with a block that is only half empty
            h, at = f.twin(), (rng.choice(empties if empties and n % 2 else steps), rng.choice((0, 1, *steps, rng.randrange(quick.steps))))
            last, well, more = repaired(h, boot, at)
            wrong = [] if well is True and not last.strays else [well, last.strays]
            again += [(at, wrong)] if (wrong := wrong + goes_on(h, boot, want, needed)) else []
        # the right ones win, or nothing was only begun; and on real chips that the power goes away may leave everything as it was
        by_luck = f.real or any(some in words for some in ("worn block with old songs", " was cut off"))
        done = done or not quick.steps + quick.starts and by_luck and "nothing is wrong, and nothing is done"
        check(not bad and not again and done, f"{words}: {done}. {quick.steps} steps, and cut off {2 * cuts * bool(steps)} times on the way",
              bad[:3], again[:2])


def lost_by_pages(f, want):
    """How many pages of the disk are not there, by what all pages say of themselves, whatever the tables say"""
    less, ways = 0, want if isinstance(want, tuple) else (want,)
    for c in range(4):
        chip = straight(f).chip(c)
        there = Start(chip, True, only_read=True, refusing=()).pieces()
        for n in {n for way in ways for at, n in way if at == c}:
            now = {page: f.p[CHIP * c + block, q][0] for page, (block, q) in remedy.content(chip, n, *there.get(n, ((), ()))).items()}
            less += sum(now.get(page) not in [way.get((c, n), {}).get(page) for way in ways] for page in {page for way in ways for page in way.get((c, n), ())})
    return less


# Those of states() that a save leaves behind when it is cut off, and those with a worn block that says nothing of it before something is written there
CUT_OFF = ("a copy that was only begun", "the list lacks a log that was just begun", "a log that was just begun looks like a bad block",
           "a log has become the block itself", "a finished copy", "the block of the", "the block for the list only looks bad", "a start was cut off",
           "no table names a block with the first pages")
MAY_BE = "the original system was cut off"  # it can leave more than that: a log without room
HIDDEN = "the block with the", "the same", "a block that looks bad", "a block that the list calls empty"


def so_far(seed, boot, kit, folder):
    """As people get it, with remedy.ONLY_CUT: what a save leaves behind that was cut off is put in order, and all else is refused, with nothing written.
    One thing nobody can see before: that a block takes nothing any more. It ends there, too. Until then hardly more was done than any start of the
    player does, and no song is lost. But its own system may wait for such a block for ever, as it may without all this"""
    base, tight = two_storages(seed, boot)
    refused, hidden, idle, fine, wrong = 0, 0, 0, [], []
    every = [*states(boot), ("a log in the tables was just being emptied", hiding, False)]
    for words, change, needed in every:
        rng = random.Random(f"{seed} {words}")
        random.seed(rng.random())
        f = (tight if needed else base).twin()
        want = change(rng, f)
        if want is False:  # there is no such state of this storage
            continue
        want = want or on_disk(tight if needed else base)
        f.wrong, g = [], f.twin()
        quick, well, work = repaired(g, boot)
        ours, said = [what for what in quick.trail if what != "theirs"], (words, well, work.done, quick.trail[-9:])
        if quick.asked or quick.strays or not well:
            wrong.append((*said, quick.asked, quick.strays))
        elif words.startswith(CUT_OFF) or words.startswith(MAY_BE) and well is True:
            fine.append(words)
            if well is not True:
                wrong.append((*said, "it is refused"))
                continue
            # with one of these Nocturne's own driver would write nothing afterwards, although all is said to be in order
            left = [(c, those) for c in range(4) if (those := left_over(Start(straight(g).chip(c), only_read=True)))]
            if bad := in_order(g, boot, want):
                wrong.append((*said, bad))
            if left:
                wrong.append((*said, "a block with songs is in no table", left))
        elif words.startswith(HIDDEN) and quick.trail:
            hidden += 1
            if needed:  # nobody can read the worn block, so the disk gets smaller with any start
                want = {(c, n): pages for (c, n), pages in want.items() if n < size_anew(g, c)}
            if (lost := lost_by_pages(g, want)) or well is not True and len(ours) > 8:  # it tries twice, each time with the marks before it: see Repair.refuse()
                wrong.append((*said, ours, lost, "pages of songs are not there"))
        elif well is True and not quick.trail and not in_order(g, boot, want):  # as with old songs in a worn block that nobody ever takes for newer ones
            idle += 1
        elif well is True or quick.trail or (g.p, g.fail, g.top) != (f.p, f.fail, f.top):
            wrong.append((*said, "it is not refused at once"))
        else:
            refused += 1
    enough = len(fine) > 15 and any("only begun" in words for words in fine) and any("the first pages" in words for words in fine) and refused > 9 and hidden
    check(enough and not wrong, f"so far: {len(fine)} states that a save leaves behind are put in order. {refused} others are refused, and nothing is written, "
          f"{idle} need nothing. With {hidden} a block takes nothing any more, which only shows when something is written there: no song is lost",
          wrong[:3], fine, refused, hidden)
    named = {"a worn block with old songs that takes": (r"Chip 0: block \d+ is worn out", ""),
             "the first page of a log": (r"Chip 0: the first page of block \d+, with changes in block \d+ of the disk, cannot be read any more", "finds the changes in"),
             "a log in the tables was just": (r"Chip 0: .*many pages of block \d+, with changes in block \d+ of the disk, cannot be read", "was just being emptied, and hides"),
             "no table names a log": (r"Chip 0: nothing puts it in order without a loss: .*block \d+ still has songs, and no table names it", "Songs that no table names, in 1 block: ")}
    for words, change, _ in every:
        if not words.startswith(("a copy", *named)):
            continue
        rng = random.Random(f"{seed} {words}")
        random.seed(rng.random())
        f = base.twin()
        want = change(rng, f) or on_disk(base)
        f.wrong, f.theirs, f.programs, f.erases = [], [], 0, 0
        was = f.twin()
        r, said, _ = command(f, kit, folder, "--repair")
        if words.startswith("a copy"):
            check(r == 0 and "in order again. Nothing was lost." in said and not in_order(f, boot, want),
                  f"  mend.py --repair, {words}: it is in order", r, said[-900:])
        else:
            why, seen = next(those for start, those in named.items() if words.startswith(start))
            kept = Path(re.search(r"Kept in (.*\.zip)", said)[1]) if "Kept in " in said else None
            copy = mend.unpack(kept)[0].known if kept and kept.is_relative_to(folder) else {}  # all that the look has read is in there
            whole = len(copy) > 2048 * 4 and all((f.p.get((CHIP * c + row // 512, row % 512), (0, NONE))[1] == struct.pack("<4H", *p.beside)) for (c, row), p in copy.items()
                                                 if c or row >= BOOTS * 512)
            check(r == 1 and mend.NO_HELP in said and re.search(why, said) and test_mend.same(was, f) and whole,
                  f"  mend.py --repair, {words}: it says so, nothing is written, and a copy of all tables is kept", r, len(copy), said[-900:])
            if seen:  # the look alone says it as well
                lines = list(mend.told(straight(f)))
                check(any(seen in line for line in lines) and lines[-1].startswith("Something is wrong"), f"  the look says it, too: {words}", lines[-1], [x for x in lines if "anew" in x][:3])


# ---- all of it: mend.py on the computer, and all that it starts on the player ----
class Back:
    """A player that comes back after a restart into USB recovery: another one with the same storage"""
    def __init__(self, f, breaks=None):
        self.all = [test_mend.Player(f)]
        self.all[0].breaks = breaks

    def __getattr__(self, name):
        return getattr(self.all[-1], name)

    def connect(self, *_):
        last = self.all[-1]
        if last.gone is True:
            self.all.append(test_mend.Player(last.owner.flash))
            self.all[-1].owner.ms = last.owner.ms
        return False


def command(f, kit, folder, *what, breaks=None, writes=None, tool=mend):
    """mend.py with this on this storage, or another tool: (what it returns, what was said, the player). writes: gets the number of the computer's order
    with which each page was written, and each block emptied"""
    player, theirs, program, erase = Back(f, breaks), (mend.HOME, flash.Session.reports), f.program, f.erase
    if writes is not None:
        f.program, f.erase = (lambda *a, do=do: writes.append(player.commands) or do(*a) for do in (program, erase))
    try:
        mend.HOME = folder
        with test_mend.plugged(player, kit) as said:
            r = tool.main(list(what))
    finally:
        mend.HOME, flash.Session.reports = theirs
        if writes is not None:
            del f.program, f.erase  # a twin would get those that write into this storage
    return r, re.sub(r"\r[^\n]*?%", "", said.getvalue()), player


def whole(seed, boot, kit, folder):
    random.seed(f"{seed} all")
    base = signed(well_used(random.Random(f"{seed} all"), boot))
    f = base.twin()
    r, said, p = command(f, kit, folder, "--repair")
    fine = r == 0 and "is in order." in said and "restarts now" in said and len(p.all) == 1 and p.gone is False
    check(fine and test_mend.same(base, f), "mend.py --repair on a storage in order: nothing is written, and the player starts again", r, said[-900:])

    def standing(rng, f):
        """Something in the list makes the boot program wait for ever"""
        full = next(i for i in range(1, 2048) if f.top.get(CHIP + i, -1) == 511 and f.p[CHIP + i, 0][1][1] == 0x49)
        in_the_list(f, 1, lambda v: v.__setitem__(slice(0, 4), (0x3000, full, 511, 0)))
    starts, tried = "a start was cut off while it made the tables anew", 0
    ways = [state[:2] for state in states(boot) if state[0].startswith((
        "a copy", "no table names a block with the first", "a log that was", "a log has become the block itself, and was cut off after page 510", starts))]
    if not remedy.ONLY_CUT:
        ways += [("the boot program stands still", standing), ("two full logs", lambda rng, f: crowd(rng, f, (510, 511), 2) and on_disk(f)),
                 ("two full logs, and the block with the list takes nothing any more", lambda rng, f: crowd_and_worn(rng, f, 2))]
        ways += [state[:2] for state in states(boot) if state[0].startswith(("no table", "a worn block with old songs that takes nothing"))]
    for words, change in ways:
        if tried and words.startswith(starts):
            continue
        rng = random.Random(f"{seed} all {words}")
        random.seed(rng.random())
        f, strays, said = base.twin(), [], []
        want = change(rng, f)
        if want is False:
            continue
        want = want or on_disk(base)
        f.wrong, f.theirs, refuses = [], [], f.refuses
        calm, writes = f.twin(), []
        r, those, p = command(calm, kit, folder, "--repair", writes=writes)
        if words.startswith(starts):
            if r == 0 and not writes and "is in order." in those:  # that start was through with all of it already: another one
                continue
            tried += 1
        first = [i for i in writes if i > 100]  # nothing is written before it has looked at everything
        bad = [] if r == 0 and "is in order" in those and len(first) == len(writes) > 0 else [("without a break", r, writes[:3], those[-500:])]
        breaks = [rng.choice(first or [100]), rng.choice(first or [100]) + rng.randrange(2), None]
        with watched(f, strays):
            for at in breaks:
                r, those, p = command(f, kit, folder, "--repair", breaks=at)  # where the installer tries again by itself, it goes on
                said.append(those)
                if r == 0 and not ("is in order" in those and "restarts now" in those):  # else it broke off, perhaps with the look after all was done
                    bad.append((at, r, those[-500:]))
        ends = r == 0 and p.gone is False
        f.refuses = refuses
        bad += strays + f.wrong + in_order(f, boot, want)
        check(ends and not bad, f"mend.py --repair, and the cable comes off twice while it writes: {words}. {len(writes)} steps, with orders "
              f"{min(writes, default=0)} to {max(writes, default=0)}, and cut off at {breaks[0]} and {breaks[1]}", bad[:3], said[-1][-900:])
    check(tried, "among them is a start that was cut off with something left to do")


# ---- the trial of all that on a real player ----
def one_of_several(i):
    return one_of_several.work(*one_of_several.cases[i])


def several(work, cases):
    """[work(*case) for case in cases], JOBS of them at a time"""
    one_of_several.work, one_of_several.cases = work, cases
    with multiprocessing.get_context("fork").Pool(int(os.environ.get("JOBS", 4))) as pool:
        return pool.map(one_of_several, range(len(cases)), 1)


def tried(f, kit, folder, *what, breaks=None, before=None, after=None):
    """try_mend.py with this on this storage: (what it returns, the lines that judge, [(what, block, page)] for each step on the chips, how many orders the
    player got). before(number, what, block, page, new) and after(the steps so far) are called with each step"""
    steps, program, erase = [], f.program, f.erase

    def step(what, do, block, page=0, new=None):
        _ = before and before(len(steps), what, block, page, new)
        r = do(block, page, new) if what == "program" else do(block)
        steps.append((what, block, page))
        _ = after and after(steps)
        return r
    f.program, f.erase = functools.partial(step, "program", program), functools.partial(step, "erase", erase)
    folder.mkdir(exist_ok=True)
    try:
        r, said, player = command(f, kit, folder, *what, breaks=breaks, tool=try_mend)
    finally:
        del f.program, f.erase
    return r, [line for line in said.splitlines() if line.startswith(("RIGHT  ", "NOT RIGHT  "))], steps, player.commands


def full_of_songs(rng, f):
    """In each chip a piece of the disk without changes gets all pages that its block lacks. Returns the chips where that can be tried"""
    for c in range(4):
        start = Start(straight(f).chip(c), only_read=True)
        logs, last = {log.number for log in start.logs[:14] if log}, max((b for b, _ in try_mend.last_ones(start)), default=0)
        those = [(n, b) for n, b in enumerate(start.map) if b < last and n not in logs and (CHIP * c + b, 0) in f.p and n >= 2]
        if those:
            n, block = rng.choice(those)
            kind, number, age, often = struct.unpack("<4H", f.p[CHIP * c + block, 0][1])
            for page in range(f.top[CHIP * c + block] + 1, 512):
                f.p[CHIP * c + block, page] = rng.randbytes(PAGE), struct.pack("<4H", kind, number, age & 0xF000 | page, often)
            f.top[CHIP * c + block] = 511
    return [c for c in range(4) if try_mend.choose(straight(f), c)]


def flip(f, at, k):
    """One wrong bit in this page that nobody notices"""
    data, extra = f.p[at]
    f.p[at] = data[:k] + bytes([data[k] ^ 1]) + data[k + 1:], extra


# What goes wrong in a trial: in which line it has to say so
SPOILT = {"a page of the copy changes after the player has compared it": "the copy", "the same in its last kilobyte": "emptied",
          "another block is emptied with it": "emptied", "a page stays when it is emptied": "emptied", "a page of a log changes": "everything else",
          "a page of the songs changes": "the songs", "a page of a table is not what was written": "pages of a table", "a page is refused": "the copy",
          "the block does not get empty": "emptied", "the player empties what it must not": "orders that would lose songs",
          "the player writes over songs": "orders that would lose songs"}


def trials(seed, boot, kit, folder):
    """Whether try_mend.py leaves everything as it was, wherever it ends, and whether it notices what it is there for"""
    rng = random.Random(f"{seed} trials")
    random.seed(f"{seed} trials")
    base = signed(well_used(rng, boot))
    chip = rng.choice(full_of_songs(rng, base))
    plan, want = try_mend.choose(straight(base), chip), on_disk(base)
    source, target = CHIP * chip + plan.source, CHIP * chip + plan.target
    asked = []  # right before the first page the player empties the block once more, whatever it looks like
    for count in 512, try_mend.SHORT, try_mend.TABLES:
        asked += [("erase", target, 0), *(("program", target, i) for i in range(count)), ("erase", target, 0)]
    kinds = [None, *(what for what, *_ in asked), None]
    places = {i for i, what in enumerate(kinds[1:-1]) if not kinds[i] == what == kinds[i + 2]}  # the first and the last one of each kind
    places |= {2, rng.randrange(3, 512), rng.randrange(516, 578)}
    ways, off = [("before", 0), ("after", 0), *(("half", i) for i in range(4))], {}

    def bare(number):
        """Whether nothing is in that block after so many steps"""
        return not number or asked[number - 1][0] == "erase"

    def power_goes(number, *what):
        """All that can be left if it goes away with this step"""
        for way in ways if number in places else ():
            g = f.twin()
            del g.program, g.erase
            g.cut, g.way, g.board = 0, way, types.SimpleNamespace(moved=True, blocks=2048)
            off[number, way] = g if g.off(*what) else None
            for doubts in g.torn, g.blurred, g.spoilt:  # with these the model would forgive something
                doubts.clear()
            g.cut = g.way = None
    f = base.twin()
    r, lines, steps, orders = tried(f, kit, folder / "whole", "--dark", str(chip), before=power_goes)
    fine = r == 0 and steps == asked and len(lines) == 13 and all(line.startswith("RIGHT") for line in lines)
    check(fine and (f.p, f.fail) == (base.p, base.fail) and not f.wrong,
          f"try_mend.py {chip}: block {plan.source} is copied into block {plan.target}, that is emptied again, and so on. Then the storage is as it was", r, lines[-3:],
          len(steps), f.wrong[:3])

    def next_one(f, folder):
        """What is wrong after the next trial"""
        r, lines, steps, _ = tried(f, kit, folder, "--dark", str(chip))
        fine = r == 0 and steps[-len(asked):] == asked and {block for _, block, _ in steps} == {target} and len(steps) - len(asked) < 2
        return [] if fine and f.p == base.p and f.fail == base.fail and not f.wrong else [("the next trial", r, lines[-2:], len(steps), f.wrong[:2])]

    def after_that(number, way, again):
        random.seed(f"{seed} {number} {way}")
        f, bad = off[number, way], []
        nothing = bare(number) and (way[0] == "before" or asked[number][0] == "erase") or bare(number + 1) and way[0] == "after"
        if not f or ((f.p == base.p) < nothing if f.real else (f.p == base.p) != nothing):  # a chip can look as before although something has begun
            return [(number, way, "the power did not go away as it should")]
        for what, do in ("the next start", boots), ("all tables are made anew", functools.partial(anew, chips=range(4))):
            g = f.twin()
            try:
                do(g, boot)
                bad += [] if on_disk(g) == want and not g.wrong else [(what, "not all is on the disk", g.wrong[:2])]
            except storage_sim.Stuck as e:
                bad.append((what, str(e)))
        return [(number, way, *b) for b in bad + (next_one(f.twin(), folder / f"{number}-{way}") if again and not bad else [])]
    more = {(number, rng.choice(ways)) for number in places}
    wrong = sum(several(after_that, [(number, way, (number, way) in more) for number, way in off]), [])
    check(len(off) == len(ways) * len(places) and not wrong, f"the power goes away with one of its steps, {len(off)} times: every song is there after the next start, and if all tables are made "
          f"anew. And {len(more)} times the next trial begins with emptying that block, goes through, and leaves everything as it was", wrong[:3])

    def no_cable(k):
        f = base.twin()
        r, lines, steps, _ = tried(f, kit, folder / f"cable{k}", "--dark", str(chip), breaks=k)
        fine = r == 1 and lines[-1].startswith("NOT RIGHT  it did not come to its end") and steps == asked[:len(steps)] and on_disk(f) == want
        return [(k, *b) for b in ([] if fine else [(r, lines[-2:], len(steps))]) + next_one(f, folder / f"cable{k}")]
    cases = [(k,) for k in rng.sample(range(orders // 4, orders), 4)]
    wrong = sum(several(no_cable, cases), [])
    check(not wrong, f"the cable comes off with one of {orders} orders, {len(cases)} times: it says so, and the next trial goes through", wrong[:3])
    others = [CHIP * chip + b for b in Start(straight(base).chip(chip), only_read=True).map if b < 2048 and (CHIP * chip + b, 1) in base.p]
    another = rng.choice([b for b in others if b != source])
    log = next(CHIP * c + log.block for c in range(4) for log in Start(straight(base).chip(c), only_read=True).logs[:14] if log and base.top[CHIP * c + log.block] > 3)

    def spoilt(how):
        f, change = base.twin(), mend.Chips.change

        def spoil(steps):
            n, emptied, tables = len(steps), [what for what, *_ in steps[-2:]] == ["program", "erase"], len(asked) - 1 - try_mend.TABLES
            if how == "a page of the copy changes after the player has compared it" and n == 300: flip(f, (target, 100), 5000)
            if how == "the same in its last kilobyte" and n == 300: flip(f, (target, 100), 16000)
            if how == "another block is emptied with it" and emptied: f.empty(another)
            if how == "a page stays when it is emptied" and emptied: f.p[target, 3], f.top[target] = base.p[source, 3], 3
            if how == "a page of a log changes" and n == 200: f.p[log, 3] = f.p[log, 3][0], f.p[log, 3][1][:4] + b"\1\0" + f.p[log, 3][1][6:]
            if how == "a page of the songs changes" and n == tables: flip(f, (source, 77), 9)
            if how == "a page of a table is not what was written" and n == tables + 2: flip(f, (target, 0), 3000)

        def obeys(self, number, step, *show):
            """A program that does whatever it is asked"""
            if (target, 5) in f.p and (step.what == "empty" and not step.near if how == "the player empties what it must not" else step.what == "write"):
                f.p[target, 0] = f.p[target, 0][0], NONE
                return None
            return change(self, number, step, *show)
        if how == "a page is refused":
            f.refuses = lambda what, block, page: what == "program" and page == 40
        if how == "the block does not get empty":
            f.refuses = lambda what, block, page: what == "erase" and (target, 0) in f.p
        if how.startswith("the player "):
            mend.Chips.change = obeys
        r, lines, steps, _ = tried(f, kit, folder / how.replace(" ", "-"), "--dark", str(chip), after=spoil)
        fine = r == 1 and sum(x.startswith("NOT") for x in lines) == 1 and lines[-1].startswith(f"{'NOT RIGHT':<11}{SPOILT[how]}") and steps == asked[:len(steps)]
        return [] if fine else [(how, r, lines[-2:], len(steps))]
    wrong = sum(several(spoilt, [(how,) for how in SPOILT]), [])
    check(not wrong, f"{len(SPOILT)} things that a trial is there for go wrong, one at a time: it says so in the line where that belongs, and stops", wrong[:3])

    def not_in_order(words, state):
        random.seed(f"{seed} {words}")
        f = base.twin()
        if state:
            if state(random.Random(f"{seed} {words}"), f) is False:
                return None
            those = [c for c in range(4) if not try_mend.left(straight(f), c)]  # a copy that was only begun may be one of a trial
        else:  # it looks like what a trial has left, but one bit of it is nowhere else
            kind, piece, age, often = plan.beside
            for i in range(512):
                f.p[target, i] = base.p[source, i][0], struct.pack("<4H", kind, piece, age | i, often)
            f.top[target], those = 511, [chip]
            flip(f, (target, random.randrange(512)), random.randrange(PAGE))
        was, c = f.twin(), random.choice(those)
        r, lines, steps, _ = tried(f, kit, folder / f"not-{abs(hash(words))}", "--dark", str(c))
        fine = r == 1 and not steps and (f.p, f.fail) == (was.p, was.fail) and lines[-1].startswith("NOT RIGHT  " + ("" if state else "that is emptied"))
        return [] if fine else [(words, c, r, lines[-2:], len(steps))]
    cases = [(words, state) for words, state, *_ in states(boot) if words.startswith(("a copy that was only begun", "a log that was", "no table names a", "a part of", "a finished"))]
    ends = [*filter(lambda bad: bad is not None, several(not_in_order, [("a copy with one bit that is nowhere else", None), *rng.sample(cases, 6)]))]
    check(len(ends) > 3 and not any(ends), f"nothing is written if a chip is not in order, or if what was left there is more than a copy: {len(ends)} of these states", sum(ends, [])[:3])
    f = base.twin()
    r, lines, steps, _ = tried(f, kit, folder / "plan", "--dark", "--plan", str(chip))
    check(r == 0 and not steps and f.p == base.p and lines[-1].startswith("RIGHT ") and f" {plan.source} " in lines[-1] and f" {plan.target}," in lines[-1],
          "try_mend.py --plan: it says which blocks these are, and nothing is written", r, lines)


def main():
    a = argparse.ArgumentParser(usage=__doc__)
    a.add_argument("--boot")
    a.add_argument("--parts")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--rounds", type=int, default=600)
    a.add_argument("--cuts", type=int, default=4)
    a.add_argument("--all", action="store_true", help="with what is refused so far, see ONLY_CUT in remedy.py. Not all of that goes well")
    a, before = a.parse_args(), test_mend.theirs()
    if a.rounds:
        writes(random.Random(a.seed), a.rounds)
    if a.boot:
        kit = parts.load(a.parts)
        if not kit:
            raise SystemExit("the parts are not complete")
        boot = Path(a.boot).read_bytes()[:0xB508]
        with tempfile.TemporaryDirectory() as folder:
            so_far(a.seed, boot, kit, Path(folder))
            remedy.ONLY_CUT = not a.all
            whole(a.seed, boot, kit, Path(folder))
            trials(a.seed, boot, kit, Path(folder))
        decisions(a.seed, boot, a.cuts)
    check(test_mend.theirs() == before, "nothing of all this is among the files of real players", test_mend.theirs() - before)
    print("all passed" if not check.failed else f"{check.failed} FAILED")
    return bool(check.failed)


if __name__ == "__main__":
    sys.exit(main())
