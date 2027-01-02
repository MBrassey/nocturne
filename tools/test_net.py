#!/usr/bin/env python3
"""Runs the safety net (os/boot/net.c) in an emulator (needs the unicorn package).

  test_net.py                                its first instructions alone
  test_net.py ORIGINAL.lfi RECORD.bin        whole starts of a player as well, from its second boot record to Nocturne
      [--states N | --all] [--seed N]        so many of the states that a player can be in (40), or every one of them
      [--chance N]                           so many players with damage at random, and so many who fall into the hands of somebody (6)

RECORD.bin is the player's own second boot record with its picture, as the installer reads it (tools/bootlogo.py). Both files are the
maker's and not part of this project. The player itself is a model: tools/net_sim.py."""
import argparse
import contextlib
import io
import itertools
import multiprocessing
import os
import random
import re
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bootlogo
import clock
import flash
import image
import kept
import mknet
import net_sim
import screen
import storage_sim
import try_net
import usb
from net_sim import MARK, NOTES, Player, pair, u32

ROOT = Path(__file__).resolve().parent.parent
PLACE, FIRST = 0x110700, 0x11072C
POWER, CABLE = 0xC0010028, 1 << 30
PAGE, ALWAYS = 16384, ((0, 1e9),)
THEMES = "teal", "blue", "purple", "pink", "red", "orange", "yellow", "green", "grey"
SAVED, SHOWN = 100, 257  # milliseconds
failed = 0


def check(ok, what, *more):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, *(() if ok else more), flush=True)


# ---- the first instructions ----
def first(name, rng, rounds):
    """With any registers and any memory they do what is written there, and touch nothing else: whatever they are not to use does not exist.
    Without a number in memory the quiet net goes straight on to the boot program."""
    quiet, main = name == "net_quiet.bin", 0x1800
    net = bytearray((ROOT / "os/boot" / name).read_bytes())
    struct.pack_into("<I", net, 20, main | 1)  # as tools/bootlogo.py fills it in
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    u.mem_map(0x110000, 0x4000)
    u.mem_map(NOTES & ~0xFFF, 0x1000)
    u.mem_map(POWER & ~0xFFF, 0x1000)
    u.mem_map(0x1000, 0x1000)  # the boot ROM
    u.mem_write(PLACE, bytes(net))
    seen = {"steps": 0, "end": 0}
    touched = set()

    def step(uc, at, *_):
        if FIRST <= at < seen["behind"] or quiet and rest < at < rest + 32:
            seen["steps"] += 1
        else:
            seen["end"] = at
            uc.emu_stop()

    def touch(_, kind, at, n, v, __):
        if kind != UC_MEM_READ or not PLACE <= at < PLACE + len(net):
            touched.add((at, n))
    # they end with a jump to the rest of the net
    code = net[FIRST - PLACE:0x100]
    jump = next(i for i in range(0, len(code) - 3, 2) if code[i + 1] & 0xF8 == 0xF0 and code[i + 3] & 0xD0 == 0x90 and i > 60)
    a, b = struct.unpack_from("<2H", code, jump)
    seen["behind"] = FIRST + jump + 4
    rest = seen["behind"] + ((a & 0x3FF) << 12 | (b & 0x7FF) << 1)
    u.hook_add(UC_HOOK_CODE, step)
    u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, touch, begin=0, end=0xFFFFFFFF)
    regs = [UC_ARM_REG_R0 + i for i in range(13)] + [UC_ARM_REG_SP, UC_ARM_REG_LR]
    most = wrong = 0
    count = {"none so far": 0, "one more": 0, "stays": 0, "USB recovery": 0}

    def one(words, cable):
        nonlocal most, wrong
        was = [rng.getrandbits(32) for _ in regs]
        was[0] = 0x1000 + rng.randrange(0x800) * 2 + 1
        was[13] &= ~3
        for r, v in zip(regs, was):
            u.reg_write(r, v)
        u.reg_write(UC_ARM_REG_XPSR, rng.getrandbits(5) << 27 | 1 << 24)
        memory = bytearray(rng.randbytes(0x1000))
        memory[NOTES & 0xFFF:(NOTES & 0xFFF) + 8] = words
        u.mem_write(NOTES & ~0xFFF, bytes(memory))
        u.mem_write(POWER, u32(rng.getrandbits(32) & ~CABLE | cable * CABLE))
        seen["steps"] = 0
        try:
            u.emu_start(FIRST | 1, 0, count=200)
        except UcError as e:
            seen["end"] = str(e)
        p, q = struct.unpack("<2I", words)
        n = p - MARK if p ^ q == 0xFFFFFFFF and 0 <= p - MARK <= 6 else 0
        end, after = rest, words
        if quiet and not (p ^ q == 0xFFFFFFFF and 0 <= p - MARK <= 6):
            end = was[2] = main
            count["none so far"] += 1
        elif n == 6 and cable:
            end, after = was[0] - 1, bytes(8)
            count["USB recovery"] += 1
        elif n < 6:
            after = pair(n + 1)
            count["one more" if n else "none so far"] += 1
        else:
            count["stays"] += 1
        memory[NOTES & 0xFFF:(NOTES & 0xFFF) + 8] = after
        now = [u.reg_read(r) for r in regs]
        ok = seen["end"] == end and bytes(u.mem_read(NOTES & ~0xFFF, 0x1000)) == bytes(memory)
        ok = ok and all(a == b or i in (3, 12) or i == 2 and (end != main or a | 1 == b) for i, (a, b) in enumerate(zip(was, now)))
        wrong += not ok
        most = max(most, seen["steps"])

    for cable in (0, 1):
        for n in range(7 * 50):
            one(pair(n % 7), cable)
        for n in range(256):
            one(pair(n), cable)
            one(u32(MARK + n) + u32(~(MARK + n)), cable)
        for n in range(8):
            good = int.from_bytes(u32(MARK + n) + u32(~(MARK + n)), "little")
            for bit in range(64):  # one of the 64 bits is wrong
                one((good ^ 1 << bit).to_bytes(8, "little"), cable)
            one(u32(MARK + n + 1) + u32(~(MARK + n)), cable)  # the power went away between the two halves
        for special in (bytes(8), b"\xff" * 8, bytes(4) + b"\xff" * 4, b"\xff" * 4 + bytes(4)):
            one(special, cable)
        for _ in range(rounds):
            v = rng.getrandbits(32)
            one(rng.choice((rng.randbytes(8), u32(v) + u32(~v), u32(MARK + rng.randrange(-3, 12)) + rng.randbytes(4))), cable)
    allowed = {(NOTES, 4), (NOTES + 4, 4), (POWER, 4)}
    check(not wrong, f"{name}, the first instructions: {sum(count.values())} runs with random registers and memory "
          f"({', '.join(f'{k} {v}' for k, v in count.items())})", wrong)
    check(touched == allowed and most <= 30, f"  they touch two words of memory and one register, use no stack, and are {most} at most",
          touched - allowed, most)
    # six starts in a row that come to nothing, with the cable: the seventh goes to USB recovery; without: never, and never anything else
    for cable in (0, 1):
        words, ends = pair(1) if quiet else rng.randbytes(8), []
        for _ in range(9):
            one(words, cable)
            words = bytes(u.mem_read(NOTES, 8))
            ends.append("the net" if seen["end"] == rest else "the boot program" if seen["end"] == main else "USB recovery")
        want = ["the net"] * 9
        if cable:
            want = ["the net"] * 5 + ["USB recovery"] + ["the boot program"] * 3 if quiet else ["the net"] * 6 + ["USB recovery"] + ["the net"] * 2
        check(ends == want, f"  nine starts that come to nothing, {'with' if cable else 'without'} a cable", ends)


def noted(words, most):
    """What a note says, or None: anything can be in memory"""
    a, b = struct.unpack("<2I", words)
    return a - MARK if a ^ b == 0xFFFFFFFF and 0 <= a - MARK <= most else None


def meant(starts, wish, cable, word, quiet):
    """The rules in docs/dev/net.md once more, for a single start: where it goes from the first instructions; the two notes after that; and what
    it is for: nothing special, asked or failed. None: the net takes no part"""
    n = noted(starts, 6)
    if quiet and n is None:
        return "boot program", starts, wish, None
    if n == 6 and cable:
        return "USB recovery", bytes(8), wish, None
    n = min((n or 0) + 1, 6)
    if word and cable:
        return "boot program", pair(0), pair(0), None
    wish = noted(wish, 3) or 0
    return "boot program", pair(n), pair(0), 0 if n == 1 or wish == try_net.ONCE_MORE else wish or try_net.FAILED * (n > 3)


def beginnings(name, rng, rounds):
    """The first instructions with begin() and the first words, byte for byte as they are written, in a boot program that is made up here. Every
    number of starts with every note, and whatever else memory may hold."""
    main, shows, loader, end = 0x10F000, 0x10F200, 0x10F300, 0x10F400
    words = 0x10F100, shows | 1, 0x10F104, loader | 1, 0x10F108  # where it has the addresses of these two, and the instruction cpsid i
    net = bytearray((ROOT / "os/boot" / name).read_bytes())
    struct.pack_into("<6I", net, 20, main | 1, *words)  # as tools/bootlogo.py fills it in
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for at, size in (0, 0x8000), (0x100000, 0x38000), (0xC0000000, 0x200000), (0xE0000000, 0x100000):
        u.mem_map(at, size)
    came = []
    for at in main, shows, net_sim.RECOVERY, end:
        u.hook_add(UC_HOOK_CODE, lambda uc, at, *_: (came.append(at), uc.emu_stop()), begin=at, end=at)
    regs = [UC_ARM_REG_R0 + i for i in range(13)] + [UC_ARM_REG_LR, UC_ARM_REG_SP]
    drawn, wrong, count = {}, [], {}
    base = rng.randbytes(0x38000)

    def run(at, *r):
        for reg, v in zip(regs, r):
            u.reg_write(reg, v)
        came.clear()
        u.emu_start(at | 1, 0xFFFFFFFE, count=5000000)
        return came[0] if came else None

    def one(starts, wish, colour, cable, word, odd):
        """odd: which of the three things that the net wants to change in the boot program is not as it knows it"""
        u.mem_write(0x100000, base)
        u.mem_write(PLACE, bytes(net).ljust(0x3200, b"\0"))  # its variables are in the record as well, as zeros
        there = shows | 1, loader | 1, 0xB672
        there = tuple(v + 2 * (i == odd) for i, v in enumerate(there))
        u.mem_write(words[0], struct.pack("<2IH", *there))
        u.mem_write(NOTES, starts + wish + u32(colour) + rng.randbytes(12))
        u.mem_write(0x130000, u32(net_sim.WISH if word else rng.getrandbits(32)))
        u.mem_write(POWER, u32(rng.getrandbits(32) & ~CABLE | cable * CABLE))
        u.mem_write(0xE000E010, bytes(12))
        u.mem_write(0xE000ED08, bytes(4))
        was = [net_sim.RECOVERY | 1] + [rng.getrandbits(32) for _ in range(13)] + [net_sim.STACK]
        way, *notes, what = meant(starts, wish, cable, word, name == "net_quiet.bin")
        if odd is not None and way == "boot program" and what is not None:  # another boot program than the net was made for: it keeps away
            notes, what = [pair(0)] * 2, None
        came_to = run(FIRST, *was)
        now = [u.reg_read(r) for r in regs]
        alone = struct.unpack("<2IH", u.mem_read(words[0], 10)) == there
        ok = came_to == (main if way == "boot program" else net_sim.RECOVERY) and bytes(u.mem_read(NOTES, 16)) == b"".join(notes)
        ok = ok and all(a == b for i, (a, b) in enumerate(zip(was, now)) if i not in (0, 2, 3, 12)) and alone == (what is None)
        ok = ok and (now[2] == main | 1 or way != "boot program") and (now[0] == was[0]) == (what is None)
        ok = ok and u.mem_read(0xE000E010, 1)[0] == (0 if what is None else 7)
        count[what] = count.get(what, 0) + 1
        if what is None or not ok:
            return ok
        n = noted(notes[0], 6)
        came_to = run(struct.unpack("<I", u.mem_read(words[0], 4))[0], now[0], 0x1111, 0x2222)  # the picture, please
        to, by, message = (u.reg_read(r) for r in regs[:3])
        ok = came_to == shows and bytes(u.mem_read(NOTES, 8)) == pair(n if cable else n - 1)  # until the battery has been looked at
        if not what:
            return ok and (to, message) == (now[0], 0x2222)
        key = what | (mknet.PLUGGED if cable else mknet.UNPLUGGED), colour - MARK if 0 <= colour - MARK < len(THEMES) else 0
        if key not in drawn:
            drawn[key] = struct.pack(f">{net_sim.PIXELS}H", *mknet.drawn(*key))
        ok = ok and (to, message) == (net_sim.RECOVERY | 1, 0) and run(by, 0x118000, 0, 80, *[0] * 10, end | 1, net_sim.STACK) == end
        return ok and bytes(u.mem_read(0x118000, 2 * net_sim.PIXELS)) == drawn[key] and bytes(u.mem_read(NOTES, 8)) == pair(n)

    def anything(most):
        v = rng.getrandbits(32)
        return rng.choice((pair(rng.randrange(most + 3)),) * 9 + (rng.randbytes(8), u32(v) + u32(~v), bytes(8), pair(1)[:4] + pair(2)[4:]))
    for case in itertools.product([None, *range(8)], range(5), (0, 1), (0, 1)):
        n, wish, cable, word = case
        case = (rng.randbytes(8) if n is None else pair(n), pair(wish), MARK + rng.randrange(12), cable, word, None)
        if not one(*case):
            wrong.append(case)
    for _ in range(rounds):
        case = (anything(6), anything(3), rng.choice((MARK + rng.randrange(12), rng.getrandbits(32))), rng.randrange(2), rng.random() < .1,
                rng.choice((None,) * 20 + (0, 1, 2)))
        if not one(*case):
            wrong.append(case)
    what = {None: "the net keeps away", 0: "ordinary", try_net.ASKED: "asked", try_net.FAILED: "failed"}
    check(not wrong and len(count) == 4, f"{name}, what a start is for, with every number and every note: {sum(count.values())} runs "
          f"({', '.join(f'{what[k]} {v}' for k, v in count.items())})", wrong[:3])


def quiet_one():
    """The quiet net, which is tried first, is the same as the other one byte for byte, but for its version and where two branches lead."""
    a, b = ((ROOT / "os/boot" / bootlogo.NETS[name]).read_bytes() for name in ("final", "quiet"))
    odd = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]

    def branch(i):
        """a long one in both, with the same condition"""
        for at in (i & ~1, (i & ~1) - 2):
            (p, q), (r, s) = (struct.unpack_from("<2H", d, at) for d in (a, b))
            if p & 0xF800 == 0xF000 and q & 0xD000 == s & 0xD000 == 0x8000 and p & 0xFBC0 == r & 0xFBC0 and p >> 6 & 15 in (1, 8):  # ne, hi
                return True
        return False
    check(len(a) == len(b) and len(odd) == 3 and odd[0] == 15 and all(FIRST - PLACE <= i < 0x100 and branch(i) for i in odd[1:]),
          f"the quiet net differs in {len(odd)} bytes of {len(a)}: its version, and where two branches lead", [hex(PLACE + i) for i in odd[:20]])


def head(b):
    """What these 16 bytes say to the installer, at 0x1e00 in a boot record, and to the system, at 0x110700 in memory: which net that is, if any.
    Others go by this, so it has to be right for every version there will ever be."""
    return ("quiet" if b[15] & 0x80 else "net") if b[:12] == b"Nocturne net" else None


def put_in(rng):
    """tools/bootlogo.py puts the net into a boot program, here one that is made up, and takes it out again. It leaves alone what it does not
    know, and nobody gets a net who has not said which one."""
    P, ROOM = bootlogo.PROGRAM, range(bootlogo.NET, bootlogo.NET + bootlogo.ROOM)
    d = bytearray(rng.randbytes(P + bootlogo.PICTURE))
    for i in range(0, P, 2):
        d[i] |= 1  # so that nothing else in it looks like the instruction that is looked for
    d[ROOM.start:ROOM.stop] = bytes(len(ROOM))
    places = {0x208: u32(PLACE - 0x1000 | 1), 0x604: u32(bootlogo.BASE + 0x1001), 0x6008: u32(0x108001), 0x700A: b"\x72\xb6"}
    for i in (0x200, 0x600, 0x6000, 0x7000):
        d[i:i + 32] = bytes(32)
    for i, what in places.items():
        d[i:i + len(what)] = what
    d, nets = bootlogo.summed(d), bootlogo.NETS.values()

    def refused(d, *net):
        try:
            return not bootlogo.patched(d, *net)
        except bootlogo.Different:
            return True
    for name in nets:
        new = bootlogo.patched(d, name)
        odd = {i & ~3 for i, (a, b) in enumerate(zip(d, new)) if a != b and i not in ROOM}
        check(len(new) == len(d) and odd <= {0, 0x208} and new[0x208:0x20C] == u32(FIRST | 1) and new == bootlogo.summed(new),
              f"{name} goes into a boot program: besides its place only the sum and one word are others", odd)
        check(bootlogo.bare(new) == d == bootlogo.bare(d) and all(bootlogo.patched(new, n) == bootlogo.patched(d, n) for n in nets),
              "  it can be taken out again, and either one can take its place")
        check(head(new[0x1E00:0x1E10]) == ("quiet" if name == "net_quiet.bin" else "net") and (bootlogo.NET, bootlogo.KIND) == (0x1E00, 0x1E0C),
              "  its name is where it is in every version, and the word behind it says which one it is", new[0x1E00:0x1E10])
        check(bootlogo.fitting(new) == (bootlogo.picture() if name == "net_quiet.bin" else bootlogo.startup()) and bootlogo.fitting(d) == bootlogo.picture(),
              "  the installer takes the picture that it can show")
    others = [bytes(d[:i]) + (bytes(len(what)) if there else what) + bytes(d[i + len(what):]) for at, what in places.items()
              for i, there in ((at, True), (at + 12, False))] + [bytes(d[:i]) + b"x" + bytes(d[i + 1:]) for i in (ROOM.start, ROOM.stop - 1)]
    check(all(refused(other, name) for other in others for name in nets),
          f"  it does not go into {len(others)} others, where a place is missing or there twice, or something is where it belongs")
    check(refused(d), "  and nowhere if it is not said which one")


# ---- a player ----
def fnv(b):
    h = 2166136261
    for w in struct.unpack(f"<{len(b) // 4}I", b):
        h = (h ^ w) * 16777619 & 0xFFFFFFFF
    return h


def picture(rng):
    """One in nine colours (os/src/startup.h) with every number in it, and what the display shows of it in each"""
    palettes = [[rng.getrandbits(16) for _ in range(256)] for _ in THEMES]
    px = bytes(rng.choice((i % 256, rng.randrange(256))) for i in range(net_sim.PIXELS))
    rest = b"".join(struct.pack("<256H", *p) for p in palettes) + px
    return (b"ART2" + u32(fnv(rest))).ljust(512, b"\0") + rest + bytes(30 * 512), [tuple(p[b] for b in px) for p in palettes]


def small(orig):
    """the firmware with all that a start needs, and hardly more: the boot program looks through all of it"""
    whole = bytes(image.make(orig))
    files = image.parse(whole)
    return whole, image.build(whole[:512], [f for i, f in enumerate(files) if i < 16 and len(f[2]) < 200000 or f[0].startswith(("NOC", "A02OS"))])


def with_size(record, size):
    d = bytearray(record)
    struct.pack_into("<I", d, 8, size // 512)
    return bootlogo.summed(bytes(d))


def put(flash, record, second=None):
    """a storage with these contents and both copies of this boot record, or with another one as the second"""
    f = flash.copy(p=dict(flash.p), top=dict(flash.top), wrong=[], fail=set(flash.fail), nearly=set(flash.nearly))
    f.refuses = lambda *_: False
    for block, data in (3, record), (4, second or record):
        data = data.ljust(11 * 8192, b"\xff")
        for i, page in enumerate(record[0x100:0x10B]):
            f.p[block, page] = data[i * 8192:][:8192].ljust(PAGE, b"\0"), b"\xff" * 8
    return f


def factory(record, firmware):
    """A storage with the boot records and both copies of the firmware, and nothing else. The first start makes its tables."""
    f = storage_sim.Flash(PAGE // 512, 512)
    pages = -(-len(firmware) // PAGE)
    each = pages // 512 + 1  # blocks for one copy
    f.table = list(range(5, 5 + 2 * each))
    for block in range(5):
        for page in range(512):
            f.p[block, page] = b"\xff" * PAGE, b"\xff" * 8
        f.top[block] = 511
    f.fail |= {at for at in f.p if at[0] < 3 or at[1] not in set(record[0x100:0x10B])}  # those are written in another way
    for i, block in enumerate(f.table):
        copy, part = divmod(i, each)
        data = firmware.ljust(pages * PAGE, b"\xff") + (firmware[:PAGE] if copy else b"")  # its first page once more: complete
        for page in range(512):
            f.p[block, page] = data[(part * 512 + page) * PAGE:][:PAGE].ljust(PAGE, b"\xff"), b"\xff\x40" + struct.pack("<3H", i, page, 0)
        f.top[block] = 511
    return put(f, record)


def without_tables(flash):
    pages = {at: v for at, v in flash.p.items() if at[0] <= flash.table[-1]}
    return flash.copy(p=pages, top=dict(flash.top), wrong=[], fail=set(flash.fail), nearly=set())


def damaged(flash, record, change, at=None):
    """change(numbers) in one of the boot program's own pages, with a sum that fits: nobody sees that it is wrong. If none is named, in the
    first chip's list of blocks that are in use for changes"""
    f = put(flash, record)
    at = at or next(k for k, (_, extra) in f.p.items() if extra[1] >> 4 == 12 and f.table[-1] < k[0] < storage_sim.CHIP)
    data, extra = bytearray(f.p[at][0]), f.p[at][1]
    v = list(struct.unpack_from("<512H", data))
    change(v)
    struct.pack_into("<512H", data, 0, *v)
    b = storage_sim.Board(f, {}, record[:0xB800])
    b.w(storage_sim.BUF, data[:1024])
    f.p[at] = bytes(data), extra[:2] + struct.pack("<H", b.call(0x1160C8, storage_sim.BUF, 1024) & 0xFFFF) + extra[4:]  # check_sum() in os/src/nand.c
    return f


class World:
    """what the tests need, made once"""
    def __init__(self, original, record, seed):
        rng = random.Random(seed)
        self.whole, self.firmware = small(original)
        self.maker = with_size(record, len(self.firmware))
        self.picture, screens = picture(rng)
        P = bootlogo.PROGRAM
        self.record = bootlogo.patched(self.maker[:P] + self.picture + self.maker[P + bootlogo.PICTURE:], "net.bin")
        self.quiet = bootlogo.patched(self.maker, "net_quiet.bin")  # with the picture that is there
        self.names = {(0,) * net_sim.PIXELS: "black"}
        self.names[struct.unpack(f">{net_sim.PIXELS}H", record[P:P + bootlogo.PICTURE])] = "the picture in the record"
        for t, name in enumerate(THEMES):
            self.names[screens[t]] = f"picture, {name}"
            for w, what in ((1 | 4, "asked, cable"), (1 | 8, "asked, no cable"), (2 | 4, "failed, cable"), (2 | 8, "failed, no cable")):
                self.names[tuple(mknet.drawn(w, t))] = f"{what}, {name}"
        makers = with_size(record, len(self.whole))
        Player(factory(makers, self.whole), [makers] * 2, {}, cable=ALWAYS).go(60)  # finds what looks at the fuses: see net_sim.py
        empty = factory(self.maker, self.firmware)
        Player(empty, [self.maker] * 2, {}, cable=ALWAYS).go(60)  # makes the tables
        self.today_at = Player(empty, [self.maker] * 2, self.names, cable=ALWAYS)
        self.today = self.today_at.go(60)
        self.good = put(empty, self.record)
        self.flashes = {"good": self.good, "none": without_tables(self.good), "stands still": damaged(self.good, self.record, self.no_block)}
        ends = []  # milliseconds until such a start ends by itself, and until one ends because Play is held
        for tables, play in ("stands still", 0), ("good", 40000):
            p = self.player(tables, play=((0, play),))
            p.go(12, enough=("restart",))
            ends.append(p.starts[0].ended)
        self.stands, self.held = ends

    @staticmethod
    def no_block(v):
        """One of these is block 0, which nobody may use. The boot program waits for ever when it comes to that, and feeds the watchdog."""
        v[:4] = 3, 0, 5, 0

    def player(self, tables="good", **how):
        """tables: how the storage is, or what is wrong with the chip"""
        anew = (lambda: put(self.flashes[tables], self.record)) if tables == "stands still" else None
        return Player(put(self.flashes.get(tables, self.good), self.record), [self.record] * 2, self.names, anew=anew,
                      trouble=None if tables in self.flashes else tables, early=tables == "no answer", **how)


W = None
TABLES = "good", "none", "stands still", "never ready", "a transfer without an end", "no answer"
COUNTS = None, 0, 1, 2, 3, 5, 6  # starts that came to nothing before this one; None: just switched on
PLAY = 0, 2, 5, 7, 40  # seconds that it is held down
STATES = list(itertools.product(TABLES, COUNTS, PLAY, (0, 1), (683, 682), (0, 1)))  # the boot program calls a battery below 683 empty


def told(tables, count, play, cable, battery, wish, first):
    """What a person has to see, by the rules in docs/dev/net.md and nothing else; and how many starts are counted in the end. first: with numbers in
    the tables that make it stand still, a start ends by itself before Play has been down for long enough"""
    seen, n, asked, left = [], count or 0, False, play
    empty = battery < 683 and not cable
    # seconds until a start is ended because it stands still. With these numbers in the tables it works for some time before that
    stands = {"good": None, "none": None, "stands still": W.stands / 1000}.get(tables, 2.2)
    while True:
        if cable and (n >= 6 or wish):
            return seen + ["recovery"], 0
        if empty:  # this start does not count
            return seen + ["off"], min(n, 5)
        n, mode = min(n + 1, 6), "asked" if asked else "failed" if n >= 3 else ""
        if mode:
            return seen + [f"{mode}, {'cable' if cable else 'no cable'}"] + ["recovery"] * cable, n
        seen.append("black" if tables == "no answer" else "picture")
        if left > 5.5 and (not stands or tables == "stands still" and not first):
            asked = True
            seen.append("restart")
        elif stands:
            left -= stands
            seen.append("restart")
        else:
            return seen + ["loader", "system"], 0


def happened(log):
    """The same from a player's log: without the colours, and USB that starts afresh is nothing new"""
    out = []
    for _, what in log:
        what = re.sub(f", ({'|'.join(THEMES)})$", "", what)
        if not out or out[-1] != what:
            out.append(what)
    return out


def miscounted(p, n):
    """The memory has to say that so many starts came to nothing."""
    ok = p.note(0) == 0 if n == 0 else bytes(p.memory[NOTES - 0x100000:][:8]) == pair(n)
    return [] if ok else [f"the count is {bytes(p.memory[NOTES - 0x100000:][:8]).hex()} and not {n}"]


def untouched(p):
    """With an empty battery the player goes off before anything is done with the storage: the boot program could not end what it begins
    there. Only the four chips have been asked for their names then."""
    return [f"off after {p.last.pages} requests to the storage"] if p.log[-1][1] == "off" and p.last.pages > 4 else []


def late(p, held):
    """A start that comes to nothing has to end when nothing has been asked of the storage for two seconds, or Play held for long enough.
    Words are there at once."""
    out = [f"{s.ended - s.asked:.0f} ms of silence" for s in p.starts[:-1] if s.ended - s.asked > 2400 and not (held and s.ended < 6300)]
    first = next((ms for ms, w in p.log if ms > p.last.began and w.startswith(("asked", "failed"))), 0)
    return out + [f"words after {first - p.last.began:.0f} ms"] * (first - p.last.began > 700)


def state(s):
    tables, count, play, cable, battery, wish = s
    # what comes first counts. Both can come within a few hundredths of a second, and either will do then
    ways = [told(*s, first) for first in (False, True) if first == (W.stands < W.held) or abs(W.stands - W.held) < 50]
    long = 45 if play == 40 else 25 if "restart" in ways[0][0] else 12
    p = W.player(tables, cable=ALWAYS if cable else (), play=((0, play * 1000),), battery=battery, wish=net_sim.WISH if wish else None,
                 notes=None if count is None else pair(count) + pair(0), seed=hash(s) & 0xFFFF)
    p.go(60 if tables == "none" and "loader" in ways[0][0] else long)
    seen = happened(p.log)
    want, n = next((way for way in ways if way[0] == seen), ways[0])
    odd = late(p, play > 5) + untouched(p) + miscounted(p, n)
    return s, seen == want and not odd and not p.flash.wrong, want, seen, odd, [round(ms) for ms, _ in p.log], p.flash.wrong[:2]


def several(pool, do, which, what):
    """what: of how many it is told, or one line for each"""
    bad = done = 0
    for name, ok, *more in pool.imap(do, which):
        done += 1
        bad += not ok
        if what is None:
            check(ok, name, *more)
        elif not ok:
            print("FAIL", name, *more, flush=True)
    if what:
        check(not bad, f"{done} {what}", bad, "wrong")


# ---- whole histories ----
def spoiled(what):
    """The storage with these pages of the firmware damaged: (copy, page, whether its contents are still right, whether the chip says that it could
    read them)"""
    f = put(W.good, W.record)
    each = len(f.table) // 2
    for copy, page, right, reads in what:
        at = f.table[copy * each + page // 512], page % 512
        if not right:
            f.p[at] = random.Random(3).randbytes(len(f.p[at][0])), f.p[at][1]
        if not reads:
            f.fail.add(at)
    return f


def changed(at, data):
    """The boot record with something else in this place, and a sum that fits"""
    return bootlogo.summed(W.record[:at] + data + W.record[at + len(data):])


def hangs(s):
    """The chip stands still when the clock is asked for the colour."""
    net_sim.watch(s.u, UC_HOOK_MEM_READ, lambda *_: s.stop("watchdog"), 0xC0030030, 0xC003003F)


def breaks(s):
    """The boot program's part for the storage is lost while it is at work with that."""
    def do(*_):
        if s.pages == 300:
            s.w(0x113900, b"\0\xde" * 0x1600)
    net_sim.watch(s.u, UC_HOOK_MEM_WRITE, do, 0xC0150018, 0xC015001B)


def astray(s):
    """The boot loader crashes in every start when it looks for updates (os/boot/newest.c): nobody else reads the storage in this way then."""
    def do(*_):
        if s.loaders:
            s.lost = True
            s.u.emu_stop()
    s.u.hook_add(UC_HOOK_CODE, do, begin=0x113AC8, end=0x113AC8)


def another(s):
    """What the boot program has taken for the boot loader is something else, and crashes at once."""
    def do(*_):
        s.lost = True
        s.u.emu_stop()
    s.u.hook_add(UC_HOOK_CODE, do, begin=net_sim.LOADER, end=net_sim.LOADER)


def unreadable(s):
    """The boot loader crashes in every start, whatever it reads from the firmware."""
    def do(*_):
        if s.loaders:
            s.lost = True
            s.u.emu_stop()
    s.u.hook_add(UC_HOOK_CODE, do, begin=0x11485E, end=0x11485E)


def alone(p):
    """USB recovery is the boot ROM's own, as if there was no net"""
    _, table, timer, _ = p.last.recovery
    return ["the net is still there"] * bool(table or timer & 1)


def stories():
    """(what it is, how the player is, for how many seconds, what somebody sees, how many starts are counted then, what else to look at)"""
    none, three, once, asked = pair(0) * 2, pair(3) + pair(0), pair(3) + pair(3), pair(1) + pair(1)
    out, ready, normal = "failed, no cable", "failed, cable", ["picture", "loader", "system"]
    plain, later, empty = "the picture in the record", ((4000, 1e9),), {"battery": 682}
    both, quiet = [(copy, 5, False, False) for copy in (0, 1)], {"records": [W.quiet] * 2}
    main = bootlogo.NET + 20  # where the net keeps the place of the boot program's main part
    P = bootlogo.PROGRAM
    return [
        ("the cable comes later: the player restarts first", {"notes": three, "cable": later}, 12, [out, "restart", ready, "recovery"], 5),
        ("the same, but only the voltage tells", {"notes": three, "cable": later, "live": False}, 12, [out, "black", ready, "recovery"], 4),
        ("the same, and it goes in before the words: not switched off", {"notes": three, "cable": ((120, 1e9),), "live": None}, 330,
         [out, "restart", ready, "recovery"], 5),
        ("the cable goes out and in: the third time by the boot ROM alone",
         {"notes": three, "cable": ((0, 4000), (8000, 12000), (16000, 1e9))}, 22,
         [ready, "recovery", "restart", out, "restart", ready, "recovery", "restart", out, "restart", "recovery"], 0, alone),
        ("a second of Play at the words", {"notes": three, "play": ((3000, 4500),)}, 15, [out, "restart", *normal], 0),
        ("a second of Play in USB recovery", {"notes": three, "cable": ALWAYS, "play": ((3000, 4500),)}, 15,
         [ready, "recovery", "restart", *normal], 0),
        ("Play has not been let go in USB recovery", {"cable": ALWAYS, "play": ((0, 1e9),)}, 25,
         ["picture", "restart", "asked, cable", "recovery"], 2),
        ("no computer for five minutes", {"notes": three, "cable": ALWAYS}, 330, [ready, "recovery", "restart", *normal], 0),
        ("no cable for five minutes", {"notes": three}, 330, [out, "off"], 4),
        ("neither copy of the system is good", {"flash": spoiled(both), "cable": ALWAYS}, 12, ["picture", "restart", "asked, cable", "recovery"], 2),
        ("the same without a cable", {"flash": spoiled(both)}, 12, ["picture", "restart", "asked, no cable"], 2),
        ("one copy of the system is good", {"flash": spoiled([(0, p, False, p % 2) for p in range(12)]), "cable": ALWAYS}, 40, normal, 0),
        # the first page of each has the list of the files. It is right, but the chip says that it could not read it: so the boot program finds nothing
        # wrong with the first copy, and only then its function goes on to the second one
        ("the first copy can hardly be read", {"flash": spoiled([(0, 0, True, False)])}, 12, normal, 0),
        ("both can hardly be read", {"flash": spoiled([(0, 0, True, False), (1, 0, True, False)])}, 12, normal, 0),
        ("what it takes for the boot loader is something else", {"begins": another, "cable": ALWAYS}, 25,
         ["picture", "loader", "crash", "restart"] * 3 + [ready, "recovery"], 4),
        ("the boot loader crashes at updates: it counts that itself, and after three it does without them", {"begins": astray, "cable": ALWAYS}, 25,
         ["picture", "loader", "crash", "restart"] * 3 + normal, 0),
        ("the boot loader crashes at everything: after its own three it is the net that counts", {"begins": unreadable, "cable": ALWAYS}, 40,
         ["picture", "loader", "crash", "restart"] * 6 + [ready, "recovery"], 4),
        ("the boot program crashes", {"begins": breaks, "cable": ALWAYS}, 12, ["picture", "crash", "restart"] * 3 + [ready, "recovery"], 4),
        ("it crashes at once, before the memory is switched on that the words need",
         {"records": [changed(main, u32(0x60000001))] * 2, "cable": ALWAYS}, 12, ["crash", "restart"] * 6 + ["recovery"], 0, alone),
        ("the picture is damaged", {"flash": put(W.good, changed(P + 9000, b"\1\2\3"))}, 12, ["black", *normal[1:]], 0),
        ("only half of the picture is there", {"flash": put(W.good, changed(P + 12800, b"\xff" * 12800))}, 12, ["black", *normal[1:]], 0),
        ("there is no picture", {"flash": put(W.good, changed(P, bytes(40960)))}, 12, ["black", *normal[1:]], 0),
        ("the clock stands still when it is asked", {"begins": hangs, "clock": clock_with(5)}, 15, ["watchdog", *normal], 0),
        ("somebody asks by the word in memory", {"wish": net_sim.WISH, "notes": pair(2) * 2, "cable": ALWAYS}, 12, ["recovery"], 0, alone),
        # the battery: 683 is enough, 682 is not
        ("an empty battery", empty, 12, ["off"], 0),
        ("an empty battery, on the way to the words", {**empty, "notes": three}, 12, ["off"], 3),
        ("an empty battery, on the way to the words for Play", {**empty, "notes": asked}, 12, ["off"], 1),
        ("an empty battery, when a normal start was wanted", {**empty, "notes": once}, 12, ["off"], 3),
        ("an empty battery, but there is a cable", {**empty, "cable": ALWAYS}, 12, normal, 0),
        ("an empty battery and a cable, the words", {**empty, "cable": ALWAYS, "notes": three}, 12, [ready, "recovery"], 4),
        ("the battery is just good enough", {"battery": 683, "notes": once}, 12, normal, 0),
        ("the battery gets empty at the words", {"battery": lambda ms: 683 if ms < 3000 else 682, "notes": three, "play": ((3500, 5000),)}, 12,
         [out, "restart", "off"], 4),
        # the net that is written first
        ("the quiet net without a number", quiet, 12, [plain, *normal[1:]], None),
        ("the quiet net without a number, an empty battery", {**quiet, **empty}, 12, ["off"], None),
        ("the quiet net with a number", {**quiet, "notes": u32(MARK) + u32(~MARK) + none[:8]}, 12, ["black", *normal[1:]], 0),
        ("the quiet net after three starts that came to nothing", {**quiet, "notes": three, "cable": ALWAYS}, 12, [ready, "recovery"], 4),
        ("the quiet net after three, an empty battery", {**quiet, **empty, "notes": three}, 12, ["off"], 3),
    ]


def story(i):
    what, how, secs, want, n, *more = stories()[i]
    how = {"flash": put(W.good, how["records"][0]) if "records" in how else W.good, "records": [W.record] * 2, **how}
    if n is None:  # the net does not take part, and leaves the notes alone. The boot loader does not: the system comes to lie over them
        def look(s):
            if s.r(NOTES, 32) != how["notes"]:
                s.stop("it has written notes")
        how["notes"] = random.Random(i).randbytes(32)
    p = Player(how.pop("flash"), how.pop("records"), W.names, **{"notes": pair(0) * 2, **how})
    if n is None:
        p.at_loader = look
    p.go(secs)
    seen, odd = happened(p.log), untouched(p) + (miscounted(p, n) if n is not None else [])
    for look in more:
        odd += look(p)
    return what, seen == want and not odd and not p.flash.wrong, want, seen, odd, [round(ms) for ms, _ in p.log], p.flash.wrong[:2]


def coloured(i):
    """The startup picture point by point, whatever the clock's registers hold: nine colours, or anything at all"""
    rng = random.Random(i)
    clock = clock_with(i) if i < 9 else rng.choice((
        lambda: [rng.getrandbits(32) for _ in range(4)], lambda: [0] * 4, lambda: [0xFFFFFFFF] * 4,
        lambda: [v ^ (1 << rng.randrange(32) if n == i % 4 else 0) for n, v in enumerate(clock_with(rng.randrange(9)))]))()
    want = THEMES[kept.theme(clock)]
    p = Player(put(W.good, W.record), [W.record] * 2, W.names, clock=clock, notes=pair(0) * 2, seed=i)
    p.go(1)
    return f"clock {i}", [w for _, w in p.log] == [f"picture, {want}"], want, p.log


def at_loader(how):
    """All that the boot loader finds, and when it is its turn"""
    record, play, exact = how
    got = {"writes": (0, 0)}

    def writes(s):
        def one(_, __, *what):
            n, sum_ = got["writes"]
            got["writes"] = n + 1, zlib.crc32(struct.pack("<3I", what[0], what[1], what[2] & 0xFFFFFFFF), sum_)
        for first_, last in (0xC0000000, 0xC01FFFFF), (0xE0000000, 0xE00FFFFF):
            net_sim.watch(s.u, UC_HOOK_MEM_WRITE, one, first_, last)

    def look(s):
        got["registers"] = [s.u.reg_read(r) for r in [UC_ARM_REG_R0 + i for i in range(13)] + [UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PRIMASK]]
        got["timer"], got["table"] = s.r(0xE000E010, 8), s.r32(0xE000ED08)
        got["memory"] = s.r(0x100000, 0x38000), s.r(0x200000, 0x8000), s.r(0x300000, 0x8000)
        got["player"] = s.r(0xC0000000, 0x200000)
        got["pages"], got["ms"], got["points"] = s.pages, s.player.ms - s.began, s.changed
    # just switched on: the same random memory each time
    p = Player(put(W.good, record), [record] * 2, W.names, cable=ALWAYS, play=((0, play),), begins=writes if exact else None)
    p.at_loader = look
    p.go(30, exact=exact)
    got["system"], got["log"], got["head"] = p.when("system"), happened(p.log), head(p.memory[0x10700:0x10710])
    return got


def places(a, b, base):
    """Where two pieces of memory are not the same"""
    return {base + i for i in range(0, len(a), 4) if a[i:i + 4] != b[i:i + 4]}


def as_today(pool):
    """An ordinary start, with the net and without. The boot loader finds everything as it always has, but for the places that are the net's."""
    held = 2000, 3000, 4000, 5000
    todo = [(r, 0, True) for r in (W.maker, W.record, W.quiet)] + [(r, play, False) for play in held for r in (W.maker, W.record)]
    today, net, quiet, *more = pool.map(at_loader, todo)
    record = {bootlogo.BASE, bootlogo.BASE + 0x210} | set(range(PLACE, PLACE + 0x3200, 4))  # its sum, the word that is changed, and the net
    for name, now in ("with the net", net), ("with the quiet net", quiet):
        sp = today["registers"][13]

        def ours(at):  # the stack behind its end, the picture, the notes, the way to USB recovery that the boot program has been told
            return now is net and (0x101000 <= at < sp or 0x102000 <= at < 0x10D400 or NOTES <= at < NOTES + 32 or at == sp + 4)
        odd = [(i, hex(a), hex(b)) for i, (a, b) in enumerate(zip(today["registers"], now["registers"]))
               if a != b and (now is quiet or a != net_sim.LOADER + 1)]  # two of them still hold the place where it takes the boot loader to be
        odd += [hex(a) for i, base in enumerate((0x100000, 0x200000, 0x300000))
                for a in places(today["memory"][i], now["memory"][i], base) - record if not ours(a)]
        odd += [hex(a) for a in places(today["player"], now["player"], 0xC0000000) if now is quiet or a != 0xC01A0014]  # the display's last point
        odd += ["the timer"] * (today["timer"] != now["timer"]) + ["the interrupt table"] * (now["table"] != (0 if now is quiet else PLACE + 0x100))
        odd += [f"{now['pages']} pages, not {today['pages']}"] * (now is quiet and now["pages"] != today["pages"])
        same = ""
        if now is quiet:
            odd += [f"writes to the player's registers: {now['writes']}, not {today['writes']}"] * (now["writes"] != today["writes"])
            same = f", and {now['writes'][0]} writes to the player's registers are the same"
        check(not odd, f"an ordinary start {name}: the boot loader finds everything as it always has{same}", odd[:10])
        late = now["ms"] - today["ms"]
        check(abs(late) < (.1 if now is quiet else 20), f"  its turn comes {late:+.1f} ms later than without", today["ms"])
    heads = [x["head"] for x in (today, net, quiet)]
    check(heads == [None, "net", "quiet"], "when the system begins, the net's name is still in memory, and says which one it is", heads)
    late = [b["system"] - a["system"] for a, b in zip(more[::2], more[1::2])]
    same = all(a["log"][1:] == b["log"][1:] == ["loader", "system"] and a["points"] == b["points"] for a, b in zip(more[::2], more[1::2]))
    check(same and max(late) < 80, f"Play is down for 2 to 5 seconds: the system comes {max(late):.0f} ms later at most, and the display shows "
          "the same", late, [(a["points"], b["points"], b["log"]) for a, b in zip(more[::2], more[1::2])])


def chance(seed):
    """Damage at random in what the boot program knows about the storage, most of it such that no sum tells. Whatever comes of it: a system,
    or USB recovery"""
    rng, f = random.Random(seed), put(W.good, W.record)
    known = [at for at in f.p if at[0] > f.table[-1]]
    lists = [at for at in known if f.p[at][1][1] >> 4 == 12]  # of blocks that are in use for changes: with these it may wait for ever
    done = []

    def blocks(v):
        for _ in range(rng.choice((1, 1, 2, 5))):
            i = 4 * rng.choice((0, 1, rng.randrange(36)))
            v[i:i + 4] = [rng.choice((0, 1, 3, 5, rng.randrange(30), rng.randrange(0x800))) for _ in range(4)]
    if seed % 2:
        for at in rng.sample(lists, rng.choice((1, 1, 2, 4))):
            f = damaged(f, W.record, blocks, at)
            done.append((at, "blocks"))
    for _ in range(0 if done else rng.choice((1, 2, 3, 5, 10, 40))):
        at = rng.choice(known)
        data, extra = f.p[at]
        how = rng.choice(("numbers",) * 5 + ("anything", "empty", "one bit", "cannot be read", "its description"))
        if how == "numbers":
            def change(v):
                used = [i for i, n in enumerate(v) if n != 0xFFFF] or [0]
                for i in rng.sample(range(512), rng.choice((1, 4, 20))) + rng.choices(used, k=rng.choice((1, 4, 20))):
                    v[i] = rng.choice((0, 1, 5, rng.randrange(0x2000), rng.choice(v), 0xFFFF))
            f = damaged(f, W.record, change, at)
        elif how == "empty":
            f.p[at] = b"\xff" * len(data), b"\xff" * len(extra)
        elif how == "one bit":
            i = rng.randrange(len(data))
            f.p[at] = data[:i] + bytes([data[i] ^ 1 << rng.randrange(8)]) + data[i + 1:], extra
        elif how == "cannot be read":
            f.fail.add(at)
        elif how == "its description":
            f.p[at] = data, rng.randbytes(len(extra))
        else:
            f.p[at] = rng.randbytes(len(data)), extra
        done.append((at, how))
    p = Player(f, [W.record] * 2, W.names, cable=ALWAYS, notes=pair(0) * 2, seed=seed)
    p.go(900)
    seen = happened(p.log)
    return f"chance {seed}", seen[-1] in ("system", "original system", "recovery") and len(p.starts) <= 7, seen, [round(ms) for ms, _ in p.log], done


def walk(seed):
    """The storage never answers, so no start comes to its end, and the net's own way to USB recovery may be broken as well. For a minute somebody
    plugs, unplugs and presses Play as it comes. Whatever that was: once the player is left alone at the cable, it ends in the boot ROM's own
    USB recovery, and the count of starts has never gone down on the way."""
    rng, counts = random.Random(seed), []
    fault = "nothing", "its first instruction", "its timer"
    fault = fault[seed % 3]

    def some(most):
        at = sorted(rng.uniform(0, 60000) for _ in range(2 * rng.randrange(most)))
        return tuple(zip(at[::2], at[1::2]))

    def begins(s):
        counts.append(noted(s.r(NOTES, 8), 6) or 0)
        s.u.hook_add(UC_HOOK_CODE, lambda *_: s.r32(0xE000ED08) or s.stop("by the boot ROM alone"), begin=net_sim.RECOVERY, end=net_sim.RECOVERY)
        if fault == "its timer":
            interrupt = s.interrupt
            s.interrupt = lambda number, pc: pc if number == 15 and s.r32(0xE000ED08) >= 0x300000 else interrupt(number, pc)
    record = W.record
    if fault == "its first instruction":
        at = try_net.symbol("beside_from")[0] + try_net.symbol("beside")[0] % 0x1000 & ~1
        record = changed(at - bootlogo.BASE, b"\0\xde")
    p = Player(put(W.good, record), [record] * 2, W.names, cable=(*some(5), (60000, 1e9)), play=some(5), notes=pair(rng.randrange(6)) + pair(0),
               trouble="no answer", early=True, live=rng.choice((True, None)), begins=begins, seed=seed)
    p.go(1500)
    ok = p.log[-1][1] == "by the boot ROM alone" and counts == sorted(counts) and not p.flash.wrong
    return f"walk {seed}, broken: {fault}", ok, counts, [(round(ms), w) for ms, w in p.log], p.cable, p.play, p.live


# ---- the trial on a real player (tools/try_net.py), here on the model ----
class OnModel:
    """What try_net.py sees of a player: its memory over USB, and what becomes of it when a program is started there. first: its first boot
    record, if that has a net in it already"""
    held, timeout, restart = False, 8000, flash.Loader.restart  # the real one, with all that it leaves in memory before

    def __init__(self, theme, first=None, hands=None, **how):
        first, self.hands = first or W.maker, hands
        self.p = Player(put(W.good, first, W.maker), [first, W.maker], W.names, clock=clock_with(theme), **how)
        self.registers = {at: v or 0 for at, v in try_net.EXPECTED.items() if at != 0xC0150004}  # there the storage says that it is ready
        self.registers.update({0xC0010028: 1 << 30, 0xC0010040: 700, 0xC001003C: self.p.battery, 0xC001002C: 2 * self.p.down()})
        self.away = False

    def ask(self, order, _, at):
        """The small program there restarts the player: os/boot/panel.c. So there is no answer"""
        job, stay = self.words(screen.JOB, 1)[0], self.peek(try_net.WISH, 4) == flash.STAY
        assert (order, at, job) == (0x21, screen.CODE, screen.RESTART), "nothing else is asked of it here"
        self.reset(stay)
        raise usb.NoReply("The player does not answer.")

    def reset(self, stay=False):
        self.away = True
        self.p.memory[0x1000:0x1400] = self.p.rng.randbytes(0x400)
        if stay:
            self.write(try_net.WISH, bytes(4))  # the boot program takes that away again, and goes to USB recovery
        else:
            self.p.go(40)
        return True

    def close(self):
        pass

    def write(self, at, data):
        self.p.memory[at - 0x100000:at - 0x100000 + len(data)] = data

    def peek(self, at, size):
        if self.hands and self.hands.hangs:
            raise usb.NoReply("The player does not answer.")
        return bytes(self.p.memory[at - 0x100000:at - 0x100000 + size])

    def words(self, at, n):
        return struct.unpack(f"<{n}I", self.peek(at, 4 * n))

    def jump(self, at):
        if at == try_net.HANGS_AT | 1:
            return self.hands.begins(self)
        self.away = True
        self.p.go(40, enough=("system", "original system", "off", "crash"), entry=at, registers=self.registers)

    def back(self, _):
        """as player.back_to_recovery(): the installed system works through its list, and goes there without a restart"""
        what = [w for _, w in self.p.log]
        if what[-1] == "system":
            at = try_net.player.TRIAL
            self.write(at + 8, u32(1 << 24))
            return True
        if "recovery" not in what[-2:]:
            return False
        self.asks()
        return True

    def asks(self):
        if self.p.last.recovery[1]:  # the net is beside it, and leaves this when the first program comes from the computer: os/host/net_test.c
            self.write(NOTES + 8, pair(3))


def hanging(memory, seconds):
    """Runs the program of the stage hard for so many seconds of the player's clock. Returns the memory then, whether it has ended by itself,
    and what is not as it should be"""
    u, reads, fed, odd = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS), [0], [0], set()
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    u.mem_map(0x100000, 0x38000)
    u.mem_map(0xC0030000, 0x1000)
    u.mem_write(0x100000, bytes(memory))
    at, code = try_net.HANGS_AT, try_net.HANGS

    def asks(u, _, a, n, v, __):
        if a != clock.TIME:
            odd.add(f"reads {a:#x}")
        reads[0] += 1
        now = reads[0] // 40  # so often it looks in a second
        if now > seconds:
            u.emu_stop()
        u.mem_write(clock.TIME, u32(now // 3600 << 16 | now // 60 % 60 << 8 | now % 60))
        if reads[0] - fed[0] > 40:
            odd.add("does not feed the watchdog")
        if not u.reg_read(UC_ARM_REG_PRIMASK):
            odd.add("lets interrupts through")

    def tells(u, _, a, n, v, __):
        if (a, v) == (0xC003001C, 0x1D):
            fed[0] = reads[0]
        else:
            odd.add(f"writes {v:#x} to {a:#x}")
    u.hook_add(UC_HOOK_MEM_READ, asks, begin=0xC0030000, end=0xC0030FFF)
    u.hook_add(UC_HOOK_MEM_WRITE, tells, begin=0xC0030000, end=0xC0030FFF)
    ended = [False]

    def end(u, *_):
        ended[0] = True
        u.emu_stop()
    u.hook_add(UC_HOOK_CODE, end, begin=at + len(code) - 2, end=at + len(code) - 2)
    u.emu_start(at | 1, 0x100000, count=400 * (seconds + 2))
    after = u.mem_read(0x100000, 0x38000)
    changed = [i for i in range(0, 0x38000, 4) if after[i:i + 4] != memory[i:i + 4]]
    if changed != [try_net.player.RECORD + 4 * try_net.KNOWN - 0x100000] * ended[0]:
        odd.add(f"changes the memory at {[hex(0x100000 + i) for i in changed[:4]]}")
    return bytearray(after), ended[0], sorted(odd)


class Hands:
    """What somebody does with a player that hangs, and what becomes of it. hold: for how many seconds Play is down, None: they do not even pull
    the cable out. chip: what 30 seconds of that do: "off", "again" (it starts at once and keeps its memory) or None. press: seconds that Play is
    down when it is switched on after that. back: when the cable goes in again. It has a time of its own. wrong: something else is not right"""
    NOW, CHIP = 1000., 30

    def __init__(self, hold, chip, press=3, back=60, wrong=None):
        self.hold, self.chip, self.press, self.back, self.wrong = hold, chip, press, back, wrong
        self.now, self.hangs, self.pulled, self.m, self.odd, self.mode = self.NOW, False, None, None, [], None

    def monotonic(self):
        return self.now

    def sleep(self, secs):
        self.now += secs

    strftime = staticmethod(time.strftime)

    def begins(self, m):
        self.m, self.hangs, self.since = m, self.wrong != "it does not begin", self.now

    def gone(self, secs):
        if self.wrong == "it crashes":
            return True
        self.now += min(secs, 7)
        if secs < 100 or self.hold is None:
            return False
        self.pulled = self.now
        return True

    def plugged(self):
        """The mode in which the player is there again, or None"""
        if self.wrong == "it does not come back" or self.now < self.pulled + self.back:
            return None
        if self.hangs:
            self.goes_on()
        return self.mode if self.now >= self.there else None

    def goes_on(self):
        p, begun = self.m.p, self.pulled + 3  # they press Play then
        works = self.chip and self.hold >= self.CHIP
        ends = begun + self.CHIP - self.since if works else self.back if self.wrong == "it starts by itself" else 1000
        p.memory, by_itself, self.odd = hanging(p.memory, int(ends))
        assert by_itself == (ends == 1000), "it ends by itself after four minutes, and not before"
        start = self.since + (try_net.LONGEST + 11 if by_itself else ends)
        play = begun + self.hold - start
        if works and self.chip == "off":
            p.memory = bytearray(p.rng.randbytes(0x38000))
            start, play = begun + self.hold + 12, self.press
        p.play, p.cable = ((0, p.ms + 1000 * play),), ((p.ms + 1000 * max(0, self.pulled + self.back - start), 1e9),)
        p.log, self.hangs = [], False
        p.go(max(40, self.pulled + self.back - start + 20))
        self.there = max(start + 8, self.pulled + self.back)
        if p.log[-1][1] == "system":
            self.mode = try_net.flash.RUNNING
            self.nocturne(1 if works and self.chip == "off" else 4)
        else:
            self.mode = try_net.flash.RECOVERY
            self.m.asks()

    def nocturne(self, woken):
        """What the system leaves of its start: crash_init() in os/src/crash.c, and settings.c if the memory was without power"""
        m, last = self.m, list(self.m.words(try_net.player.RECORD, 32))
        if last[0] != try_net.RUN:
            last = [try_net.RUN, 1, *[0] * 15, 1, *[0] * 14]
        m.write(try_net.player.LAST, struct.pack("<32I", *last))
        m.write(try_net.player.RECORD, struct.pack("<32I", try_net.RUN, 3, *[0] * 28, woken, 0))


def clock_with(theme):
    return tuple(kept.pack({"look": theme * kept.LEVELS + 5, "vol": 12}))


def trial(stage, theme, how, broken=None, more=()):
    """What try_net.py says at the end of a stage, on this player"""
    m, hands = OnModel(theme, **how), how.get("hands")
    on = {"connect": lambda *a, **k: None, "gone": hands.gone if hands else lambda _: m.away, "opened": lambda _: None,
          "plugged": hands and hands.plugged}
    for name, do in on.items():
        setattr(try_net.flash, name, do)
    try_net.time = hands or time
    try_net.player.Memory, try_net.player.kit = lambda _: m, lambda: None
    try_net.player.back_to_recovery, try_net.player.report = m.back, lambda _: None
    try_net.shot.read = lambda _: list(m.p.last.screen)
    seconds = {} if not hands or hands.wrong == "its clock stands still" else {clock.TIME: lambda: int(hands.now)}
    registers = {**dict(zip(kept.REGISTERS, m.p.clock)), **seconds}
    try_net.screen.Registers = lambda _: argparse.Namespace(
        peek=lambda at: u32(registers[at]() if at in seconds else registers.get(at, m.registers.get(at, 0))))
    if broken:
        broken(m)
    with tempfile.TemporaryDirectory() as place, contextlib.redirect_stdout(io.StringIO()) as out:
        place = Path(place)
        (place / "record.bin").write_bytes(W.maker)
        (place / "startup.pic").write_bytes(W.picture)
        try_net.player.HOME = place / "parts"
        files = [] if "--stored" in more else [str(place / "record.bin"), "--picture", str(place / "startup.pic")]
        wrong = try_net.main([stage, *files, *more])
    said = out.getvalue().strip().split("\n")
    left = m.p.memory[NOTES - 0x100000:][:32] + m.p.memory[try_net.WISH - 0x100000:][:4]
    return not wrong and said[-1].startswith(f"RIGHT: stage {stage}") and not any(left), said[:-1], happened(m.p.log), out.getvalue()


OUT = {"cable": ((0, 3000), (15000, 1e9))}
TRIALS = (  # what happens, and what the player is like
    ("own", ["the picture in the record", "loader", "system"], {}),
    ("net", ["black", "loader", "system"], {}),
    ("picture", ["picture", "recovery"], {}),
    ("failed", ["failed, cable", "recovery"], {}),
    ("asked", ["asked, cable", "recovery"], {}),
    ("cable", ["failed, no cable", "restart", "recovery"], OUT),
    ("cable", ["failed, cable", "recovery"], {**OUT, "live": False}),  # its first sign still says that a cable is in
    ("last", ["recovery"], {}),
    ("stands", ["restart", "recovery"], {}),
    ("dead", ["watchdog", "recovery"], {}),
    ("play", ["picture", "restart", "the picture in the record", "loader", "restart", "recovery"], {"play": ((2000, 1e9),)}),
)
HANDS = ["failed, cable", "recovery", "restart", "failed, no cable"]
STORED = (  # the same from the storage
    ("own", ["the picture in the record", "loader", "system"], {}),
    ("net", ["picture", "loader", "system"], {}),
    ("failed", HANDS[:2], {}),
    ("asked", ["asked, cable", "recovery"], {}),
    ("last", ["recovery"], {}),
    ("cable", [*HANDS, "restart", *HANDS[:2]], {"cable": ((0, 3000), (15000, 1e9))}),
    ("play", ["picture", "restart", "asked, cable", "recovery"], {"play": ((0, 1e9),)}),
)
EMPTY, KEPT = "The player's memory was empty: it was really off.", "The player's memory was kept: its chip has restarted it."
PLAYED, STARTED = "Play was still down when it started. The net restarted it after 5.5", "Nocturne has started after that, switched on by "
HANDS_LATE = "asked, no cable", "restart", "asked, cable", "recovery"
HARD = (  # a player that hangs, and what somebody does with it; what the net does, with the final one and with the quiet one; what is said
    (dict(hold=33, chip="off"), ["picture", "loader", "system"], None, (EMPTY, STARTED + "a long press of Play.")),
    (dict(hold=36, chip="off", press=9), ["picture", "restart", *HANDS_LATE], ["picture", "loader", "system"], (EMPTY,)),
    (dict(hold=32, chip="again"), ["picture", "loader", "system"], None, (KEPT, STARTED + "a reset.")),
    (dict(hold=45, chip="again"), ["picture", "restart", *HANDS_LATE], None, (KEPT, PLAYED)),
    (dict(hold=45, chip="again", back=43), ["picture", "restart", *HANDS_LATE], None, (KEPT, PLAYED)),
    (dict(hold=45, chip="again", back=36), ["picture", "restart", "asked, cable", "recovery"], None, (KEPT, PLAYED)),
)
NOT_SO = (  # and when it is not right
    (dict(hold=40, chip=None), "The player has ended this by itself, after 4 minutes: Play was not held for long enough, or that does nothing."),
    (dict(hold=12, chip="off"), "The player has ended this by itself, after 4 minutes"),
    (dict(hold=None, chip="off"), "Nobody has pulled the cable out. The player starts again by itself after 4 minutes."),
    (dict(hold=5, chip="off", back=9, wrong="it starts by itself"), "It was away from the computer for 9 s, which is too short for that."),
    (dict(hold=33, chip="off", wrong="it does not come back"), "The player did not come back."),
    (dict(hold=33, chip="off", wrong="it crashes"), "The player has gone, and nobody was told to pull the cable out yet."),
    (dict(hold=33, chip="off", wrong="it does not begin"), "The player still answers, so it does not hang."),
    (dict(hold=33, chip="off", wrong="its clock stands still"), "The player's clock stands still"),
)


class Leaves:
    """Notes what a restart leaves in memory. The player that it asks is gone, as it should be"""
    held = False

    def __init__(self, stay=False, **how):
        self.wrote = {}
        flash.end_loader(self, stay, **how)

    def write(self, at, data):
        self.wrote[at] = bytes(data)

    def ask(self, *_, **__):
        raise usb.Problem("gone")


def trials(rng):
    # every trial of the system itself begins with that number as well, and nand_try() in os/src/nand.c looks for what a good start leaves instead
    own, other = Leaves(watched=True), Leaves()
    check(own.wrote[NOTES] == pair(1) == try_net.left_before(own, "net", 0, True)[:8] and other.wrote[NOTES] == bytes(8),
          "a net that is only being tried looks after every trial of the system, too, and after no other start", own.wrote, other.wrote)
    for more in (), ("--quiet",):
        for stage, want, how in TRIALS:
            if more and stage == "net":
                want = ["the picture in the record", "loader", "system"]
            theme = rng.randrange(9)
            ok, said, seen, _ = trial(stage, theme, {"cable": ALWAYS, **how}, more=more)
            check(ok and seen[:len(want)] == want, f"a trial, stage {' '.join((stage, *more))}, in {THEMES[theme]}: {said[-2]}", seen, ok, said)
        for stage, want, how in STORED[not more:]:
            if more:
                want = ["black" if w == "picture" else w for w in want]
            theme = rng.randrange(9)
            how = {"cable": ALWAYS, "first": W.quiet if more else W.record, **how}
            ok, said, seen, _ = trial(stage, theme, how, more=("--stored", *more))
            what = f"from the storage, stage {' '.join((stage, *more))}, in {THEMES[theme]}: {said[-2]}"
            check(ok and seen[:len(want)] == want, what, seen, ok, said)

    def crashes(m):
        begins = m.jump
        def jump(at):
            m.write(bootlogo.BASE + 0x210, u32(0x7FF0001))  # its main part is nowhere
            begins(at)
        m.jump = jump

    def blind(m):
        m.registers.update({0xC0010028: 0})

    def lazy(m):  # nobody pulls the cable out
        begins = m.jump
        def jump(at):
            m.write(try_net.JOB + 28, u32(50000))
            begins(at)
        m.jump = jump

    def alone(m):  # the watchdog does not come
        begins = m.jump
        def jump(at):
            m.write(try_net.JOB + 28, u32(50000))  # long enough for a model
            net_sim.WATCHDOG, usual = 1e9, net_sim.WATCHDOG
            begins(at)
            net_sim.WATCHDOG = usual
        m.jump = jump

    def early(m):  # it sets a register of a part that has no clock any more
        try_net.COLD_AGAIN = (*registers, (0xC0040010, 0, 0))

    def slow(m):  # it is not there in time
        there, waits = m.back, iter((1, 0))
        def back(secs):
            if next(waits):
                time.sleep(.02)
                raise try_net.Problem("The player did not come back.")
            return there(secs)
        try_net.player.back_to_recovery = back

    registers = try_net.COLD_AGAIN
    for stage, how, what, words, more in (
            ("stands", {}, early, "The player stood still when the register 0xc0040010 was set, before the start.", ("--quiet",)),
            ("own", {}, crashes, "The player started its original system.", ()),
            ("dead", {}, alone, "But the watchdog did not come: the trial has ended itself.", ("--quiet",)),
            ("net", {}, slow, "It should have been back after 0.01 seconds.", ()),
            ("failed", {}, blind, "The first sign does not show the cable, although it is in.", ()),
            ("cable", {}, lazy, "Nobody has pulled the cable out.", ()),
            ("cable", {"battery": 690}, None, "The battery is too low for a start without a cable.", ()),
            ("failed", {}, None, "is this net in the first copy of the boot record?", ("--stored",))):
        usual = try_net.STAGES[stage]
        if what == slow:
            try_net.STAGES[stage] = usual[0], usual[1], .01
        try:
            ok, _, seen, out = trial(stage, 0, {"cable": ALWAYS, **how}, what, more)
        except try_net.Problem as e:
            ok, seen, out = False, [], str(e)
        try_net.STAGES[stage], try_net.COLD_AGAIN = usual, registers
        check(not ok and words in out, f"a trial that does not go well says so: {words}", seen, out)


def hung(rng):
    """The stage hard: a player that hangs, and somebody who does what the program says, or something else"""
    for quiet in False, True:
        more, first = ("--stored", *["--quiet"] * quiet), W.quiet if quiet else W.record
        for hands, want, other, words in HARD:
            theme, hands = rng.randrange(9), Hands(**hands)
            want = other if quiet and other else ["black" if w == "picture" and hands.chip == "again" and quiet else w for w in want]
            if quiet and hands.chip == "off":
                want = ["the picture in the record" if w == "picture" else w for w in want]
            ok, said, seen, out = trial("hard", theme, {"first": first, "hands": hands}, more=more)
            words = [w for w in words if w != PLAYED or want[-1] == "recovery"]
            what = f"a player that hangs{', with the quiet net' * quiet}: {hands.hold} s of Play, the chip starts it {hands.chip}"
            check(ok and seen == want and all(w in out for w in words) and not hands.odd, f"{what}: {' '.join(words)}", seen, ok, said, hands.odd)
        for hands, words in NOT_SO:
            hands = Hands(**hands)
            try:
                ok, _, seen, out = trial("hard", 0, {"first": first, "hands": hands}, more=more)
            except try_net.Problem as e:
                ok, seen, out = False, [], str(e)
            check(not ok and words in out and not hands.odd, f"a player that hangs, and it is not right: {words}", seen, out, hands.odd)


def main():
    global W
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original", type=Path, nargs="?")
    ap.add_argument("record", type=Path, nargs="?")
    ap.add_argument("--states", type=int, default=40)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--chance", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rng, jobs = random.Random(a.seed), int(os.environ.get("JOBS", 6))
    for name in "net.bin", "net_quiet.bin":
        first(name, rng, 2000)
        beginnings(name, rng, 1000)
    quiet_one()
    put_in(rng)
    if a.original and a.record:
        W = World(a.original.read_bytes(), a.record.read_bytes(), a.seed)
        check(W.today[-2:] == ["loader", "system"], "the player's own boot record starts in this model", W.today)
        trials(rng)
        hung(rng)
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            as_today(pool)
            several(pool, coloured, range(40), "clocks: the startup picture is in the chosen colour, or in teal")
            several(pool, story, range(len(stories())), None)
            several(pool, state, STATES if a.all else rng.sample(STATES, a.states),
                    f"of {len(STATES)} states: what a person sees is what docs/dev/net.md says")
            several(pool, chance, range(a.seed * 1000, a.seed * 1000 + a.chance),
                    "players with damage at random come to the system or to USB recovery")
            several(pool, walk, range(a.seed * 1000, a.seed * 1000 + a.chance),
                    "players whose storage never answers come to USB recovery, whatever somebody does with them and whatever else is broken")
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
