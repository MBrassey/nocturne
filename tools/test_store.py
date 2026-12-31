#!/usr/bin/env python3
"""Writes to a simulated built-in storage with the finished system's code: random saving, the power going away at
any moment, blocks that are worn out or die: test_store.py os/a02os.elf brec.bin [SEED] [SECONDS] [SHAPE...]

SHAPE: chips x sectors in a page x pages in a block x blocks of a chip. The player is the first one; with smaller
blocks more happens in the same time, and with 398 of them every single one counts. Every start is that of the player's own boot program, which is
not part of this project (tools/parts.py unpacks it). Needs the unicorn module, mkfs.fat, fsck.fat and mcopy."""
import collections, itertools, concurrent.futures, os, random, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storage_notes
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
from storage_sim import BOOT, BUF, CHIP, IMG, LIES, MOVED, NOTED, PLACES, READS, STACK, TRIES, WRITES, Maker, Off, Player, Stuck, factory, own_fs, symbols

SHAPES = '4x32x512x2048', '4x32x64x400', '4x8x16x398', '4x16x32x600', '2x32x32x400', '1x16x16x600'
LOGS, EMPTY, STACK_BOTTOM = 0x203e00, 0x203e80, 0x112000
LENT = 0x12b000 # where decoders are, and nothing while it records
ONCE = [('3x4x64x400', 505)] # recordings that went wrong once: shape and seed
WORN_MOST = 9   # as in nand.c: with more worn blocks in a chip the storage is only read
STARTS = 4      # NAND_STARTS in nand.h: so often in a row the player starts anew by itself
DOUBT = 1 << 27 # as in nand.c: a page was refused, and that says nothing about the block
elf, boot = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
seed, seconds = int(sys.argv[3]) if len(sys.argv) > 3 else 1, float(sys.argv[4]) if len(sys.argv) > 4 else 50
syms, folder = symbols(elf), os.path.dirname(elf)


def stamp(sector, turn): return struct.pack('<II', sector, turn) * 64


def fat(f):
    """What a file system of a computer says: its first bytes, up to the end of the first cluster of its folder; where the table's entry
    for a place is, in one of the two copies; and for each file in its first folder: from, to, and its own entry"""
    f.seek(0); b = f.read(1024)
    size, cluster, before, copies = struct.unpack_from('<HBHB', b, 11)
    if size != 1024: raise ValueError('sectors of %d bytes' % size)
    per = struct.unpack_from('<H', b, 22)[0] or struct.unpack_from('<I', b, 36)[0]
    data, step = (before + copies * per + struct.unpack_from('<H', b, 17)[0] * 32 // size) * size, cluster * size
    wide = 4 if not struct.unpack_from('<H', b, 22)[0] else 2
    where = lambda n: data + (n - 2) * step
    place = lambda at, copy: ((before + copy * per) * size + ((at - data) // step + 2) * wide) // size * size
    def table(n): f.seek(before * size + n * wide); return int.from_bytes(f.read(wide), 'little') & 0xfffffff
    def entries(n):
        while 2 <= n < 0xffffff0:
            for at in range(where(n), where(n) + step, 32):
                f.seek(at); e = f.read(32)
                if e[0] == 0: return
                if e[0] not in b'\xe5.' and e[11] & 0xf != 0xf: yield at, struct.unpack_from('<H', e, 26)[0] | struct.unpack_from('<H', e, 20)[0] << 16, struct.unpack_from('<I', e, 28)[0]
            n = table(n)
    chains = []
    if wide == 4:
        for at, first, _ in list(entries(2)):                        # a folder, and what is in it
            chains.append((where(first), where(first) + step, at // size * size))
            for at, n, length in list(entries(first)): chains.append((where(n), where(n) + -(-length // step) * step, at // size * size))
    return data + step, place, chains


class Refused(Exception):
    """The storage says it could not save something."""


class Smaller(AssertionError):
    """The disk has lost some of its size, and nothing could protect it: see used_up()."""


class Shape:
    def __init__(self, name):
        self.name = name
        self.chips, self.spp, self.ppb, self.blocks = map(int, name.split('x'))
        self.lines, self.fine, self.dead, self.weak, self.as_new, self.note, self.more, self.most = [], True, {}, (), None, None, 0, 0
        self.closings = collections.Counter()

    def ok(self, what, good):
        self.lines.append('%s %s: %s' % ('ok  ' if good else 'FAIL', self.name, what))
        self.fine &= bool(good)

    def start(self, mode=WRITES, twice=0):
        """as main.c: once more, if the storage asks for it. That is only right if something was refused, in the start before or already before that; or, with twice, once"""
        before = self.f.known + twice * -1
        for more in range(99):
            note, self.note = self.note, None
            p = Player(self.f, syms, boot, folder, self.chips, self.blocks, mode, note)
            if p.state < 40: break
            self.more, self.most, self.note = self.more + 1, max(self.most, more + 1), p.record()
            before -= not more and self.outside(p)
            assert more < self.f.no - before, 'nand_init: %d, start %d' % (p.state, more + 1)
        assert p.state == 0, 'nand_init: %d' % p.state
        self.f.known = self.f.no
        self.size = self.size or p.size
        if p.size != self.size: raise (Smaller if self.used_up() else AssertionError)('the disk had %d sectors and now has %d' % (self.size, p.size))
        lost = self.account(p) if mode != READS or not twice else ''     # what a system that only reads has found, the next one that writes puts right
        assert not lost, lost
        return p

    def outside(self, p):
        """1 = the boot program has one of its lists where it does not look for it: then it makes all tables anew with every start, and one more puts that right"""
        front = 64 + self.blocks // 256
        for chip in range(self.chips):
            place = p.r16(PLACES + 20 * chip, 8)
            parts = [p.r16(0x203790 + 12 * p.call(0x115914 + MOVED, chip, part) + 4)[0] for part in range(place[7] & 255)]
            if max(place[0], place[2], *parts) >= front: return 1
        return 0

    def settled(self):
        """The next start of the boot program finds its tables, and does not make them anew"""
        f = self.f.twin(); f.cut, anew = None, f.anew
        Maker(f, syms, boot, self.chips, self.blocks)
        return f.anew == anew

    def start_again(self, chance, steps):
        """A start in which the power may go away as well, and in the next one again: how often it did. If the boot program itself was writing, nothing
        can protect the disk of a chip that has no block to spare: that does not count."""
        often = 0
        while 1:
            before, note = self.f.twin(), self.note
            self.f.cut, self.f.way = random.randrange(steps) if random.random() < chance else None, None
            try: self.p = self.start(); break
            except Off:
                self.note = None
                if self.f.last[4] == 'boot program' and not self.margin(self.f.last[1] // CHIP): self.f, self.note, chance = before, note, 0; continue
                often += 1
        self.f.cut = None
        return often

    def account(self, p):
        """what every block of the chips is there for: which has two purposes, and which none?"""
        memory, out = p.r(0x203000, 0x2000), []
        # The boot program may have moved one of the image: when it needs a block in the front for a list, and there is none
        fixed = {*range(BOOT), *p.r16(p.r32(0x2037bc), 2 * IMG), p.r16(0x203790 + 36 + 4)[0], *self.bad}
        for chip in range(self.chips):
            use = collections.defaultdict(list)
            p.call(0x115ae6 + MOVED, chip)
            place, lists = p.r16(PLACES + 20 * chip, 8), p.r16(LOGS, 144)
            use[place[0]].append('directory')
            use[place[2]].append('list of logs')
            for i in range(14):
                if lists[4 * i] != 0xffff: use[lists[4 * i + 1]].append('log of %d' % lists[4 * i])
            for i in range(64, 104): use[lists[i]].append('empty')
            known = sum(lists[4 * i] != 0xffff for i in range(14)) + sum(lists[i] != 0xffff for i in range(64, 104))
            if known > 40: out.append('chip %d: %d logs and empty blocks, and room for 40 when the logs end' % (chip, known))
            for part in range(place[7] & 255):
                at = 0x203790 + 12 * p.call(0x115914 + MOVED, chip, part)
                use[p.r16(at + 4)[0]].append('part %d of the map' % part)
                for n, block in enumerate(p.r16(p.r32(at + 8), 256)): use[block].append('number %d' % (256 * part + n))
            for block in range(self.blocks):
                at = chip * CHIP + block
                gone = at in self.dead or at in self.weak or at in self.f.spoilt or (self.spares[chip] and (at, 0) not in self.f.p)    # put aside; or more than the list can hold
                if len(use[block]) > (at not in fixed) or not use[block] and at not in fixed and not gone:
                    out.append('chip %d block %d: %s' % (chip, block, use[block] or 'in no table'))
        p.w(0x203000, memory)
        return out

    def fresh(self):
        """as it leaves the factory: in a player the blocks of the image are anywhere in the front, and some blocks were bad from the start"""
        if not self.as_new:
            image = random.sample(range(BOOT, 90), 2 * IMG) if random.random() < .7 else None
            self.bad = [chip * CHIP + block for chip in range(self.chips) for block in random.sample(range(90, self.blocks), random.choice((0, 0, 1, 2, 3)))]
            if self.blocks == 398: self.bad = []
            self.as_new = factory(self.spp, self.ppb, self.chips, self.blocks, syms, boot, image, self.bad)
            self.spares = [self.margin(chip) > 9 for chip in range(self.chips)]
            self.as_new.margin = self.margin
        self.f, self.size = self.as_new.twin(), 0
        self.locked = {k: v for k, v in self.f.p.items() if k[0] < BOOT or k[0] in self.f.table or k[0] in self.bad}

    def new(self, cut=False):
        self.fresh()
        self.p = self.start()
        if cut and all(self.margin(chip) for chip in range(self.chips)): # see first()
            size = self.size
            self.fresh()
            self.size = size
            while random.random() < .8:
                self.f.cut = random.randrange(15 * self.chips)
                try: self.p = self.start()
                except Off: pass
            self.f.cut = None
            self.p = self.start()
        self.places = [random.randrange(self.p.size - 4000) for _ in range(6)]

    def first(self, until):
        """The first start that writes, of a new player, and one for which the boot program had to make the tables of every chip anew: the power goes away
        at each step of the system, in each way. First with the second page of a list that leaves its block looking like a bad one"""
        self.new()
        new, now, lost, bad, runs, steps = self.as_new, {}, [], [], 0, []
        for turn in range(30):
            at, n = self.some()
            if self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): return self.ok('saving', False)
            now.update({at + k: turn for k in range(n)})
        used = self.f
        for block, page in [(block, page) for block, page in used.top.items() if (block, page) in used.p and used.p[block, page][1][1] >> 4 == 12]:
            at = block, min(page + 1, self.ppb - 1)              # in each chip a mark that was not finished
            used.p[at] = random.randbytes(self.spp * 512), used.p[block, page][1]
            used.fail.add(at); used.top[block] = at[1]
        cases = [(new, {}), (used, now)]
        for case, (flash, data) in enumerate(cases):
            self.f = flash.twin(); self.start()
            steps += [(case, n, step, way) for n, step in enumerate(self.f.steps) for way in [('after', 0)] + [('half', looks) for looks in range(4)]]
        like_bad = lambda step: step[2][0] == 1 and step[2][2] == 1 and step[2][3][1] >> 4 in (9, 11, 12) and step[3] == ('half', 2)
        for case, n, (what, block, page, extra), way in sorted(random.sample(steps, len(steps)), key=like_bad, reverse=True):
            if time.time() > until or lost or bad: break
            # The second page of the driver's lists: once in the life of a chip nothing protects them, when there is nothing in it yet and no block to
            # spare in the front. The same is true of its directory, later. Then the disk stays as large as it is only if the chip has more good blocks than it needs.
            once = what == 1 and page == 1 and extra[1] >> 4 in ((9, 11, 12) if case == 0 else (9,))
            if once and not self.margin(block // CHIP): continue
            flash, data = cases[case]
            self.f, name = flash.twin(), '%s, step %d, %s %d' % (('new', 'anew')[case], n, *way)
            self.f.cut, self.f.way, self.f.later, self.f.wrong = n, way, True, []
            try: self.start(); bad.append((name, 'it went on'))
            except Off: pass
            self.f.cut, runs = None, runs + 1
            if once: self.f.torn.clear()
            try: p = self.start()
            except AssertionError as e: bad.append((name, self.f.last, str(e))); break
            lost += [(name, at, turn) for at, turn in random.sample(sorted(data.items()), min(len(data), 40)) if p.read(at, 1) != stamp(at, turn)]
            bad += [(name, wrong) for wrong in self.f.wrong[:2]]
            if not self.settled(): bad.append((name, self.f.last, 'the boot program makes its tables anew once more'))
        self.ok('the first start, and one with all tables made anew: cut off %d times at %d places, nothing lost, and the disk kept its size %s' % (runs, len(steps), (lost + bad)[:2]), not lost and not bad)

    def some(self):
        n = random.choice((1, 1, 1, 2, 4, 8, 17))
        return (random.choice(self.places) + random.randrange(600) if random.random() < .9 else random.randrange(self.p.size - n)), n

    def rules(self, what):
        self.ok(what + ': boot program, firmware and bad blocks untouched', all(self.f.p.get(k) is v for k, v in self.locked.items()))
        self.ok(what + ': nothing a real chip would not allow %s' % self.f.wrong[:4], not self.f.wrong)

    def clean(self):
        """without any trouble"""
        self.new()
        p, now = self.p, {}
        p.w(STACK_BOTTOM, b'\xa5' * (STACK - STACK_BOTTOM))
        slow, told, still = 0, 0, 0
        for turn in range(70):
            at, n = self.some()
            due, before = p('nand_due'), self.f.programs
            if p.write(at, b''.join(stamp(at + k, turn) for k in range(n))):
                return self.ok('saving', False)
            told += due
            slow += not due and n == 1 and self.f.programs - before > 16
            now.update({at + k: turn for k in range(n)})
            if due:                                 # as between two songs
                while p('nand_tidy', 0): pass
                still += p('nand_due')
        deep = STACK - STACK_BOTTOM - len(p.r(STACK_BOTTOM, STACK - STACK_BOTTOM)) + len(p.r(STACK_BOTTOM, STACK - STACK_BOTTOM).lstrip(b'\xa5'))
        right = lambda: all(self.p.read(at, 1) == stamp(at, t) for at, t in now.items())
        self.ok('%d sectors read back' % len(now), right())
        self.ok('no slow save without notice; notice in %d of 70, never after tidying up' % told, not slow and not still and (told < 10 or self.ppb < 64))
        self.ok('the stack: %d bytes' % deep, deep < 17600)
        self.ok('across the end refused', p.write(p.size - 1, bytes(1024)) == -1 and p.write(p.size, bytes(512)) == -1)
        self.p = p = self.start()
        self.ok('the same after a start', right())
        while p('nand_tidy', 0): pass
        used = lambda chip: sum(p.r16(LOGS + 8 * i)[0] != 0xffff for i in range(14)) if p.call(p.syms['nand_read'], 0, 1, BUF) == 0 else 99
        self.ok('tidied: %d of 14 logs in use' % used(0), used(0) <= 8 and not p('nand_tidy', 0) and not p('nand_due'))
        self.p = self.start()
        self.ok('and after that', right())
        self.rules('saving')

    def dying(self, until, cut=False):
        """blocks that from some page on take nothing any more, and some of them cannot even be emptied; with `cut` the power goes away, too"""
        most, ends, before, odd = 0, 0, self.fine, collections.Counter()
        while time.time() < until or not ends:
            self.dead = {}
            self.new()
            dead, next = self.dead, [random.randrange(100, 400)]   # block: the first page it refuses, can it be emptied; when the next one dies
            hard, pace = random.random() < .3, random.choice((60, 150, 400))
            def refuses(what, block, page):
                here = [d for b, d in dead.items() if b // CHIP == block // CHIP]
                if (what == 'program' and self.f.programs > next[0] and block not in dead and (block, 0) not in self.locked and self.f.board.moved and len(here) < 14):
                    next[0] = self.f.programs + random.randrange(pace)
                    dead[block] = page, not hard or random.random() < .8 or sum(not emptied for _, emptied in here) >= self.margin(block // CHIP)
                return block in dead and (page >= dead[block][0] if what == 'program' else not dead[block][1])
            self.f.refuses, self.f.dying = refuses, dead
            try: self.cuts(until, dead, cut)
            except Smaller: odd['smaller, with a block of the lists that cannot be emptied, and none to spare'] += 1
            except Stuck:                                          # the power went away before such a block was put aside, and then the boot program itself writes there
                if not cut or not self.f.unseen: raise
                odd['with a boot program that waits for ever after its own page was refused'] += 1
            ends += 1
            most = max(most, len(dead))
        self.lines = [l for l in self.lines if not (l.startswith('ok ') and ' dying: ' in l)]
        self.ok('%d storages worn out%s, with up to %d dead blocks: nothing lost, and the disk kept its size%s' %
                (ends, ' and cut off' * cut, most, ''.join('; but %d %s' % (n, what) for what, n in odd.items())), self.fine or not before)
        self.dead = {}

    def margin(self, chip):
        """so many blocks of a chip can become bad before the boot program makes the disk smaller"""
        good = self.blocks - sum(block // CHIP == chip for block in self.bad)
        return (good - good // 256 - 29) % 16

    def used_up(self):
        """A block with one of the lists cannot be emptied, or takes nothing at all, and the chip has none to spare any more. See docs/dev/store.md: what can still
        go wrong"""
        for chip in range(self.chips):
            marked = [b for b in range(chip * CHIP, chip * CHIP + self.blocks) if b not in self.bad and any((b, q) in self.f.p and self.f.p[b, q][1][0] != 0xff for q in (0, 1))]
            if len(marked) > self.margin(chip) and any(b in self.dead and not self.dead[b][1] for b in marked): return True
        return False

    def worn_out(self, dead):
        """may it be read only by now?"""
        return any(sum(b // CHIP == c for b in dead) > WORN_MOST for c in range(self.chips)) or not all(
            emptied and (page or self.margin(b // CHIP)) for b, (page, emptied) in dead.items())      # one that takes nothing at all cannot say that it was put aside

    def cuts(self, until, dead=None, cut=True):
        """the power goes away"""
        if dead is None: self.new(cut)
        sure, starts, reads, during, refused, again, lost, where, turn = {}, 0, 0, 0, 0, 0, [], collections.Counter(), 0
        known = 0
        name = 'cuts' if dead is None else 'dying'
        while time.time() < until:
            maybe = {}                                      # not known to be saved: the old one, or any of these
            self.f.cut = random.choice((random.randrange(12), random.randrange(80), random.randrange(400))) if cut else None
            try:
                for _ in range(10 ** 9 if dead is None else random.randrange(1, 60)):
                    if random.random() < .1:
                        if hurried := random.random() < .3: self.p.hurry(random.choice((0, 1, 3, 40)))
                        self.p('nand_tidy', random.random() < .1)
                        if hurried: self.p.hurry(10 ** 9)
                    at, n = self.some()
                    turn += 1
                    for k in range(n): maybe[at + k] = maybe.get(at + k, []) + [turn]
                    if self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))):
                        refused += 1                        # allowed, if it works again after the next start, or another block died
                        again, known = again * (len(self.dead) == known) + 1, len(self.dead)
                        lost += self.closed({at: sure[at] + maybe.get(at, []) for at in random.sample(sorted(sure), min(60, len(sure)))})
                        break
                    again = 0
                    sure.update({at + k: [turn] for k in range(n)})
                    for k in range(n): del maybe[at + k]
            except Off: again = 0                               # and nothing is put aside
            starts += 1
            if self.f.cut is not None and self.f.cut < 0: where[self.f.last[0], self.f.last[3]] += 1
            if random.random() < .3:                    # one that only reads comes first: all is there for it, too
                self.f.cut = None
                p, reads = self.start(READS, 1), reads + 1
                for at in random.sample(sorted(sure), min(len(sure), 60)) + random.sample(sorted(set(maybe) & set(sure)), min(len(set(maybe) & set(sure)), 60)):
                    may, got = maybe.get(at, []) + sure[at], p.read(at, 1)
                    if not any(got == stamp(at, t) for t in may): lost.append(('to a start that only reads', at, may, got and struct.unpack('<2I', got[:8]), self.f.last))
            more = self.start_again(.1 * cut, 40)
            if more: during, again = during + more, 0
            if dead is None and random.random() < .15 and not self.settled(): lost.append(('the boot program makes its tables anew once more', self.f.last))
            over = dead is not None and not self.p('nand_writable')
            look = set(sure) | set(maybe) if over else set(maybe) | (set(sure) if starts % 4 == 0 else set(random.sample(sorted(sure), min(150, len(sure)))))
            for at in sorted(look):
                may, got = maybe.get(at, []) + sure.get(at, []), self.p.read(at, 1)
                t = next((t for t in may if got == stamp(at, t)), None)
                if t is not None: sure[at] = [t]
                elif at in sure: lost.append((at, may, self.f.last)); del sure[at]
            if again > STARTS or over: break
        self.ok('%s: %d starts, %d more cut off, %d before them only read: %d saved sectors, lost %d %s' % (name, starts, during, reads, len(sure), len(lost), lost[:2]), not lost)
        if dead is None:
            self.ok('%d refused, %d second starts, and works again afterwards' % (refused, getattr(self, 'more', 0)), again <= 2 and refused <= starts / 8 + 1)
        elif time.time() < until:
            self.ok('dying: read only with %d dead blocks %s' % (len(dead), dead), over and self.worn_out(dead))
        self.rules(name)
        return where

    def kind(self, steps):
        """What an operation does, in short: its steps in the flash, but for how many pages of data follow each other. E: a block emptied, D: data,
        b, e: one of the first two pages of a block, or of the last two; T: a log's table; M, L, R: a part of the map, the list of logs, the
        directory, small as a mark that it is being changed, and with 0 when it begins in another block"""
        out = ''
        for what, block, page, extra in steps:
            kind = extra[1] >> 4 if what == 1 else 0
            s = 'E' if what == 2 else 'T' if kind == 13 else {11: 'mM', 12: 'lL', 9: 'RR'}[kind][page % 2 == 0] + '0' * (not page) if kind in (9, 11, 12) else 'b' if page < 2 else 'e' if page > self.ppb - 3 else 'D'
            if s != 'D' or out[-1:] != 'D': out += s
        return out

    def steps(self, until, most=10 ** 9):
        """Every kind of save, and of putting in order, that comes up: with the power going away at each of its steps, in each way; and
        then now and then in the start after it, too"""
        self.new()
        p, ways = self.p, [('after', 0)] + [('half', looks) for looks in range(4)]
        now, turn, lost, seen, count, runs, again, bad = {}, 0, [], collections.Counter(), 0, 0, 0, []
        user, first = p.user, lambda chip: p.r32(0x203780) + sum(p.r32(PLACES + 20 * c + 8) for c in range(chip))
        chip = random.randrange(self.chips)
        begin, end = max(first(chip) - user, 0), min(first(chip + 1) - user, p.size)
        numbers = random.sample(range(0, (end - begin) // self.f.per - 5, 5), 4)         # the blocks in which most of it happens
        others = random.sample([n for n in range((end - begin) // self.f.per - 5) if n // 5 * 5 not in numbers], 34)
        where = lambda number, page=0: p('nand_block', begin) + (number * self.ppb + page) * self.spp
        run, left = 0, 0
        def file(number, pages): return [[(where(number, page), min(4, pages - page) * self.spp)] for page in range(0, pages, 4)]
        def few(number, count): return [(where(number, 1 + (7 * k) % (self.ppb - 4)), 1) for k in range(count)]
        a, b, c, d = numbers
        script = [[few(a, 1), few(a, 1), few(a, self.ppb // 8), 1, 1],                       # a block that nothing was ever written to: its mark, and a copy of it
                  file(b, self.ppb + 3), file(b, self.ppb), [few(b, self.ppb // 8), 1, 1],    # in order, over the end and up to it, first new and then once more; a copy
                  [[(where(c, self.ppb - 3), 3 * self.spp)]], file(c, self.ppb // 2), file(d, 6),    # in order, but only the beginning
                  [few(n, 1) for n in others[:17]], [few(n, 2) for n in others[17:]]]      # for each another one has to end
        random.shuffle(script)
        script = [what for part in script for what in part]

        def next_one():
            """a few saves, as places and lengths, or 0, 1: nand_tidy() with that"""
            nonlocal run, left
            if script: return script.pop(0)
            what = random.random()
            if left <= 0 and what < .25:                             # a file: a block from its beginning, and on into the next one
                run, left = where(random.choice(numbers)), random.choice((3, self.ppb // 2, self.ppb + 5)) * self.spp
            if left > 0 and what < .7:
                n = min(left, random.choice((1, 1, 2, 5, 15)) * self.spp + random.choice((0, 0, 0, 1)))
                run, left = run + n, left - n
                return [(run - n, n)]
            if what > .96: return random.randrange(2)
            page = random.choice((0, 1, self.ppb - 3, self.ppb - 2, self.ppb - 1, *[random.randrange(self.ppb) for _ in range(4)]))
            return [(where(random.choice(numbers) + random.choice((0, 0, 1)), page) + random.randrange(self.spp), random.choice((1, 2, self.spp))) for _ in range(random.choice((1, 1, 2)))]

        def do(p, what, sure, maybe):
            """does it, and notes what is known to be saved"""
            nonlocal turn
            if what in (0, 1): p('nand_tidy', what); return
            for at, n in [(at + k, min(n - k, 64)) for at, n in what for k in range(0, n, 64)]:     # what there is room for in its memory
                turn += 1
                for k in range(n): maybe[at + k] = maybe.get(at + k, []) + [turn]
                assert p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0, 'refused'
                for k in range(n): sure[at + k] = [turn]; del maybe[at + k]

        def look(p, sure, maybe, name):
            """is all of it there?"""
            pages = {(at + user) // self.spp for at in set(sure) | set(maybe)}
            near = {(at + user) // self.spp for at in maybe}
            touched = {page // self.ppb for page in near}
            near |= set(random.sample(*(lambda x: (x, min(len(x), 24)))(sorted(page for page in pages if page // self.ppb in touched))))
            for page in sorted(near | set(random.sample(sorted(pages), min(len(pages), 12)))):
                start, size = max(page * self.spp - user, 0), self.spp
                got = p.read(start, size)
                for k in range(size):
                    may = maybe.get(start + k, []) + sure.get(start + k, [])
                    if may and start + k in sure and not any((got or b'')[k * 512:k * 512 + 512] == stamp(start + k, t) for t in may):
                        lost.append((name, start + k, may, got and struct.unpack('<2I', got[k * 512:k * 512 + 8]))); return

        while time.time() < until and count < most and not lost and not bad:
            what, was, before = next_one(), {**now}, p.moment()
            self.f = p.f
            p.f.steps = []
            do(p, what, now, {})
            steps, kind = list(p.f.steps), self.kind(p.f.steps)
            if os.environ.get('KINDS'): print('%.0f s' % (time.time() - until), what, kind, seen[kind], runs, flush=True)
            if self.f.wrong: bad.append(('without a cut', what, self.f.wrong[:2])); break
            if not steps or seen[kind] >= 2 or seen[kind] and random.random() < .7: continue
            seen[kind] += 1
            count += 1
            after, turn_after = p.moment(), turn
            inside = [n for n in range(len(steps)) if steps[n][0] == 1 and steps[n][3][1] >> 4 == 4 and 1 < steps[n][2] < self.ppb - 2]
            leave_out = set(inside[3:-3]) - set(random.sample(inside, min(len(inside), 3)))      # pages of a copy are all alike
            for n in [n for n in range(len(steps)) if n not in leave_out]:
                # The directory's first change in the life of a chip: nothing protects its block then, and the disk stays as large as it is only if the chip can spare one.
                if steps[n][0] == 1 and steps[n][2] == 1 and steps[n][3][1] >> 4 == 9 and not self.margin(chip): continue
                for way in ways if seen[kind] == 1 else random.sample(ways, 2):
                    if time.time() > until: break
                    f = p.again(before)
                    f.cut, f.way, f.wrong = n, way, []
                    sure, maybe, turn = dict(was), {}, turn_after
                    sure = {k: [v] if isinstance(v, int) else v for k, v in sure.items()}
                    try: do(p, what, sure, maybe); bad.append(('it went on', kind, n)); break
                    except Off: pass
                    name = '%s, step %d of %d (%s) %s %s' % (kind, n, len(steps), self.kind(steps[n:n + 1]), *way)
                    runs += 1
                    self.f = f
                    f.anew, moves = 0, steps[n][0] == 1 and steps[n][3][1] >> 4 == 12 and steps[n][2] < 3 and f.counts(chip, steps[n][1])
                    try:
                        if more := self.start_again(.9 if steps[n][0] == 1 and steps[n][2] < 2 else .35, 30): again += more; name += ', in the start: %s' % (self.f.last,)
                        elif moves and self.f.anew: bad.append((name, 'the old list was still valid, and the boot program has made all tables anew'))
                        look(self.p, sure, maybe, name)
                    except AssertionError as e: bad.append((name + ', last: %s' % (self.f.last,), str(e)))
                    if self.f.wrong: bad.append((name, self.f.wrong[:2]))
                    if bad or lost: break
                if bad or lost: break
            self.p, self.f, turn = p, p.again(after), turn_after + 1000
        self.ok('%d kinds of saving and putting in order, cut off %d times at each of their steps, and %d times in the start after it: nothing lost %s' % (len(seen), runs, again, lost[:2]), not lost)
        self.ok('and nothing a real chip or the boot program would not allow %s' % bad[:2], not bad)
        self.kinds = seen

    def closed(self, there):
        """Something was refused: nothing is written any more, but all there was before can still be read; or if one of the lists is at fault, at least
        nothing wrong. there: for some sectors, what each may be. What is not right. Then what the system does before it restarts, but not always: it can
        be switched off, too."""
        p, how, steps = self.p, self.p('nand_closed'), len(self.f.steps)
        assert how and not p('nand_writable'), 'refused, but it goes on'
        got = {at: p.read(at, 1) for at in there}
        wrong = [('closed %d' % how, at, may, got[at] and struct.unpack('<2I', got[at][:8])) for at, may in there.items()
                 if not any(got[at] == stamp(at, t) for t in may) and (got[at] or how == 1)]
        assert p.write(0, bytes(512)) == -1 and p('nand_tidy', 0) == 0 and len(self.f.steps) == steps, 'something is written all the same'
        self.closings[how] += 1
        if how > 1 or random.random() < .7:
            self.note = p.aside()
            if how == 1 and not p('nand_closed'): wrong += self.account(p)                                     # everything is in order again
        return wrong

    def ends(self):
        """two blocks that nothing was ever written to, one after the other, and the chip refuses one of their last pages, or both. In each chip:
        what the driver makes of such a page does not say which block it is"""
        for i, pages in enumerate(((), (2,), (1,), (2, 1), (2,), (1,), (2, 1))):
            self.new()
            p, weak, chip = self.p, [], (i + seed) % self.chips
            begins = p.r32(0x203780) + sum(p.r32(PLACES + 20 * c + 8) for c in range(chip)) - p.user
            at = p('nand_block', max(begins, 0) + 9 * self.f.per)                       # three such blocks one after the other
            def refuses(what, block, page):
                if what != 'program' or self.ppb - page not in pages or (block, 0) not in self.f.p or self.f.p[block, 0][1][1] >> 4 != 4: return False
                if block not in weak: weak.append(block)
                return block in weak[:3]
            self.f.refuses = refuses
            p('nand_lend', LENT)
            right = lambda: all(self.p.read(k, 16) == b''.join(stamp(k + i, 1) for i in range(16)) for k in range(at, at + 2 * self.f.per, 16))
            k, fine, times = at, True, 0
            while k < at + 2 * self.f.per and times < 9:
                if self.p.write(k, b''.join(stamp(k + i, 1) for i in range(16))) == 0: k += 16; continue
                times += 1                                                              # refused: all of it once more after another start
                fine = fine and not self.closed({at + i: [1] for i in range(0, max(k - at - 2 * self.spp, 0), 7)})
                self.p, k = self.start(), at
                self.p('nand_lend', LENT)
            fine = fine and self.p('nand_lend', 0) == 0 and right()
            self.f.refuses, self.p = lambda *_: False, self.start()
            self.ok('chip %d, two new blocks, the pages %s before their end refused in %d of them, with %d more starts: all of it there' % (chip, pages, len(weak), times),
                    fine and right() and not self.f.wrong and bool(weak) == bool(pages) and all(b // CHIP == chip for b in weak))

    def recording(self, until, most_takes=10 ** 9):
        """pieces that follow each other, the file system's own sectors in between, and the power going away"""
        self.new()
        sure, lost, turn, takes, cuts, most, inside = {}, [], 0, 0, 0, 0, 0
        tired, refused, pages, self.weak = 0, 0, 0, set()                   # pages the chip does not take: another block takes them
        def refuses(what, block, page):
            nonlocal pages
            if what != 'program' or page <= self.ppb - 4 or not tired: return False
            if block in self.weak: no = random.random() < .5
            else: no = random.random() < tired and sum(b // CHIP == block // CHIP for b in self.weak) < (3 if self.blocks != 398 else 1)
            if no: self.weak.add(block)
            pages += no
            return no
        self.f.refuses = refuses
        others = [self.p.size - 1 - random.randrange(40 * 64) for _ in range(3)]      # two tables and a folder
        behind = random.randrange(self.p.size // 2) * 2                     # the last one: the next follows, as the file system does it
        while (time.time() < until or takes < 2) and takes < most_takes:
            p, takes, tired = self.p, takes + 1, random.choice((0, 0, .03, .3))
            waits = {}                                                      # written, but not known to be in the flash
            def write(at, n):
                nonlocal turn
                turn += 1
                waits.update({at + k: turn for k in range(n)})
                if p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): raise Refused
            def keep():
                sure.update({at: [t] for at, t in waits.items()})
                waits.clear()
            def alone(at):                                                  # one of the others: in the flash at once
                nonlocal turn
                turn += 1
                old = sure.get(at, [-1])
                sure[at] = old + [turn]
                if p.write(at, stamp(at, turn)): raise Refused
                sure[at] = [turn]
            try:
                while p('nand_tidy', 1): pass
                marks = random.random() < .3                                # then a page may have to be written twice
                even = random.random() < .7                                 # it begins with a block, or up to four pages before it
                if behind > p.size - 90 * 64 - 4 * self.f.per: behind, even = random.randrange(64) * 2, False
                at = p('nand_block', behind + 4 * self.spp) - random.choice((0, 0, 2, 4 * self.spp - 2)) if even else behind
                behind = end = at + random.randrange(4, 40) * 64 + random.randrange(32) * 2
                p('nand_lend', LENT)
                write(at, 8)                                                # the head of the file
                at += 8
                if p('nand_room') == 0: keep()
                self.f.cut = random.randrange(1500) if random.random() < .5 else None
                pieces = syncs = 0
                while at < end:
                    pieces += 1
                    due, room = pieces > 30 and syncs < 5, p('nand_room') // 512    # not often: the others' blocks have only so many pages
                    n = min(random.choice((6, 6, 12, 18)), room if due and room else 99)
                    before = self.f.programs
                    write(at, n)
                    at += n
                    if even and not marks and not tired: most = max(most, self.f.programs - before)
                    if random.random() < .05:                               # what waits is read as well
                        look = random.choice(range(at - n, at))
                        inside += p.read(look, 1) != stamp(look, turn)
                    if p('nand_room') == 0:
                        keep()
                        if due:
                            for o in others: alone(o)
                            if p('nand_flush'): raise Refused
                            pieces, syncs = 0, syncs + 1
                    elif marks and random.random() < .03:
                        alone(others[2])
                        if p('nand_flush'): raise Refused
                        keep()
                if p('nand_lend', 0): raise Refused
                keep()
            except (Off, Refused) as e:
                cuts += type(e) is Off
                refused += type(e) is Refused
                assert tired or type(e) is Off, 'refused'
                for a, t in waits.items(): sure[a] = sure.get(a, [-1]) + [t]
                if type(e) is Refused:
                    self.f.cut = None
                    lost += self.closed({a: sure[a] for a in random.sample(sorted(sure), min(60, len(sure))) if -1 not in sure[a]})
            self.f.cut, tired = None, 0
            self.p = self.start()
            for a in random.sample(sorted(sure), min(300, len(sure))):
                got = self.p.read(a, 1)
                t = next((t for t in sure[a] if t >= 0 and got == stamp(a, t)), None)
                if t is not None: sure[a] = [t]
                elif -1 in sure[a]: del sure[a]
                else: lost.append((a, sure[a])); del sure[a]
        self.ok('%d recordings, %d cut off, %d pages refused by the chip, %d saves by the system: %d saved sectors, lost %d %s' % (takes, cuts, pages, refused, len(sure), len(lost), lost[:2]), not lost and not inside)
        self.ok('a piece of a recording: %d pages of the flash at most' % most, most < 16 + 72 // self.spp or self.ppb < 64)
        self.f.refuses, self.weak = lambda *_: False, ()
        self.rules('recording')

    def others(self, until, most=10 ** 9):
        """The original system between two starts of this one, or the installer's part in the boot program: they have the same driver, repair nothing, and know nothing of what is
        still to be done. After each orderly way out, by the system's own code for that, they find all that was saved. After a cut they do not find the page that was
        being written, and the last two pages of one block (`tail` in nand.c). The next start of this system does: it has to come before they write"""
        self.new()
        self.weak = set()
        now, turn, wrong, seen, ways = {}, 0, [], collections.Counter(), (('power_sleep', 1), ('power_leave', 0), ('power_leave', 1), ('power_repair', 0))
        ends = {('power_sleep', 1): 'power_off', ('power_leave', 0): 'power_reboot_stock', ('power_leave', 1): 'power_recovery', ('power_repair', 0): 'power_restart'}
        while (time.time() < until or len(seen) < 6) and sum(seen.values()) < most and not wrong:
            p, waits, self.note, refused = self.p, {}, None, self.f.no
            self.f.steps.clear()
            how, way = random.choice(('saves', 'a file', 'a recording', 'refused')), random.choice(ways + ('cut', 'cut'))
            if not p('nand_writable'): return self.ok('it can be written %s' % how, False)
            at = p('nand_block', random.randrange(p.size - 6 * self.f.per)) + random.choice((0, 0, 0, 5)) * self.spp
            end = at + random.choice((1, 1, 2)) * self.f.per - random.choice((0, 1, 1, 2, 2, 3, self.ppb // 2)) * self.spp + random.choice((0, 0, 0, 2))
            if way == 'cut': self.f.cut = random.randrange(100)
            if how == 'refused':
                n = random.randrange(100)
                def refuses(what, block, page):
                    nonlocal n
                    n -= self.f.board.moved
                    if n == -1: self.weak.add(block)
                    return n == -1
                self.f.refuses = refuses
            p('nand_lend', LENT if how == 'a recording' else 0)
            def write(at, n):
                nonlocal turn
                turn += 1
                waits.update({at + k: turn for k in range(n)})
                good = p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                if good and (how != 'a recording' or not p('nand_room')): now.update({at: [t] for at, t in waits.items()}); waits.clear()
                return good
            try:
                for _ in range(random.randrange(1, 60) if how in ('saves', 'refused') else 10 ** 9 if way == 'cut' else 1):
                    if how in ('saves', 'refused'):
                        if not write(*self.some()): break
                        continue
                    while at < end:
                        n = min(random.choice((6, 12, 18)) if how == 'a recording' else self.spp * random.choice((1, 1, 2)), end - at)
                        assert write(at, n), 'refused'
                        at += n
                    at, end = p('nand_block', at), p('nand_block', at) + random.randrange(self.f.per)
                if way != 'cut':
                    if (left := p.way_out(*way)) != ends[way]: wrong.append((way, 'it ends in', left))
                    if self.f.no == refused: now.update({at: [t] for at, t in waits.items()}); waits.clear()      # what still waited in memory, too
                    if p.busy or p('nand_room'): wrong.append((way, 'something is still open'))
            except Off: pass
            self.f.cut, self.f.refuses = None, lambda *_: False
            for at, t in waits.items(): now[at] = now.get(at, [-1]) + [t]
            missing = set()                                         # what the other one does not find, until the next start of this system
            if way == 'cut':
                lba, _, _, _, _, page = struct.unpack('<I5H', p.r(syms['tail'], 14))
                if page: missing = set(range(lba - p.user, lba - p.user + (self.ppb - page) * self.spp))
                odd = (p.user - p.r32(0x203780)) % self.spp         # and the page that was being written
                for start in {(at + odd) // self.spp * self.spp - odd for at in waits}: missing |= set(range(start, start + self.spp))
            seen[how, 'cut' if way == 'cut' else way[0]] += 1
            name, again = '%s, %s: ' % (how, way), 0
            while way == 'cut' and random.random() < .6:            # the power goes away in the start after it, too: a block may be missing as a whole, but it is there
                self.f.cut = random.randrange(random.choice((5, 25, 80)))
                try: self.start(); self.f.cut = None; break
                except Off: again += 1
            self.f.cut = self.note = None
            seen['cut again'] += again
            def right(p, got, at):
                return at in missing or -1 in now[at] or any(got == stamp(at, t) for t in now[at]) or again and self.somewhere(p, at, now[at])
            if way == 'cut' and random.random() < .5:               # the last start before the original one is started: it only reads
                before, p = len(self.f.steps), self.start(READS, 1)
                bad = [at for at in sorted(set(random.sample(sorted(now), min(len(now), 200))) | set(waits)) if not right(p, p.read(at, 1), at)]
                if bad or len(self.f.steps) > before: wrong.append((name, 'a start that only reads', bad, self.f.steps[before:]))
                seen['only read'] += 1
            for more in range(random.choice((1, 1, 2, 3))):         # so many starts of the other one
                writes = random.random() < .5
                m = Maker(self.f, syms, boot, self.chips, self.blocks)
                if m.disk() != self.size: wrong.append((name, 'the disk has %d sectors and not %d' % (m.disk(), self.size))); break
                for at in sorted(set(random.sample(sorted(now), min(len(now), 200))) | set(waits)):
                    if not right(m, got := m.load(at, 1), at): wrong.append((name, 'start %d of the other one' % more, at, now[at], struct.unpack('<2I', got[:8]))); break
                if wrong or not writes or way == 'cut': continue    # it would write into blocks that its tables call empty, and does not look whether they are
                places = [self.some() for _ in range(random.randrange(1, 12))]
                if random.random() < .5: places = [(-self.f.per + self.spp * k, 8 * self.spp) for k in range(0, self.ppb // 2, 8)] # an installation: into the block before the disk
                elif random.random() < .5: places = [(places[0][0] // self.spp * self.spp + 64 * k, 64) for k in range(random.randrange(1, 2 * self.f.per // 64))]     # a song
                for at, n in places:
                    if at + n > self.size or not all(self.room(m, k, n) for k in (at, at + n - 1)): continue
                    turn += 1
                    m.save(at, b''.join(stamp(at + k & 0xffffffff, turn) for k in range(n)))
                    if at >= 0: now.update({at + k: [turn] for k in range(n)})
                m.leave()
                if random.random() < .4:
                    p = self.start(READS, 1)
                    bad = [at for at in random.sample(sorted(now), min(len(now), 200)) if not right(p, p.read(at, 1), at)]
                    if bad: wrong.append((name, 'a start that only reads, after the other one has written', bad[:3])); break
                    seen['only read'] += 1
            if wrong: break
            try: self.p = p = self.start()
            except AssertionError as e: wrong.append((name, str(e))); break
            for at in sorted(set(waits) | set(random.sample(sorted(now), min(len(now), 300)))):
                if at not in now: continue
                got = p.read(at, 1)
                t = next((t for t in now[at] if t < 0 or got == stamp(at, t)), None)
                if t is None: wrong.append((name, 'this one', at, now[at], got and struct.unpack('<2I', got[:8]))); break
                if t < 0: del now[at]
                else: now[at] = [t]
        self.ok('%d times another system in between, after %s: it finds everything, and so does this one %s' % (sum(n for k, n in seen.items() if type(k) is tuple),
                ', '.join(['%s %d' % (way, sum(n for k, n in seen.items() if k[1] == way)) for way in ('power_sleep', 'power_leave', 'power_repair', 'cut')] + ['%s %d' % (k, seen[k]) for k in ('cut again', 'only read')]), wrong[:2]), not wrong)
        self.rules('others')
        twice = [at for what, at in self.f.theirs if what == 'written twice']
        self.ok('others: every block was empty that the other one has written to %s' % twice[:3], not twice)
        self.weak = ()

    def behind(self):
        """The original system has written the first pages of a block, in order. The boot program writes a table behind them at the next start, but goes on calling them in
        order: in that start its driver takes the table for the next page of the disk. This system has to know better, also if it only reads, and also if the
        chip has refused the table, and nothing is there or something else. Then what cannot be read may be missing until a system writes, but nothing is wrong"""
        wrong, alone, cases = [], 0, [(k, old) for k in (1, self.ppb // 2, self.ppb - 4) for old in (1, 0)]
        for pages, old in cases:                                        # old: what was there before is still valid behind them
            self.fresh()
            m = Maker(self.f, syms, boot, self.chips, self.blocks)
            chip, per = random.randrange(self.chips), self.f.per
            at = sum(m.r32(PLACES + 20 * c + 8) for c in range(chip)) + m.r32(0x203780) - m.user + 9 * per
            some = [at + k * self.spp + random.randrange(self.spp if k != pages else 1) for k in (0, pages - 1, pages, pages + 1, self.ppb - 1)] # a table begins with its numbers
            for turn, n in (1, self.ppb * old), (2, pages):
                for k in range(0, n, 4): m.save(at + k * self.spp, b''.join(stamp(at + s, turn) for s in range(k * self.spp, min(k + 4, n) * self.spp)))
                m.leave()
                if n and turn == 1: m = Maker(self.f, syms, boot, self.chips, self.blocks)
            def right(read, blind=False): return [(got := read(s, 1)) == (stamp(s, 2) if s < at + pages * self.spp else stamp(s, 1) if old else read(at + 2 * per, 1)) or blind and got is None for s in some]
            before = self.f
            self.f = before.twin(); m = Maker(self.f, syms, boot, self.chips, self.blocks)
            alone += right(m.load) == [True, True, False, True, True]
            table = next((block, page) for block, page, kind in self.f.boots if kind == 13)
            for left in None, 1, 0:                                     # the chip has taken the table; or not, and nothing is left of it, or something else
                for mode in READS, TRIES, WRITES:
                    self.f, refused = before.twin(), []
                    def refuses(what, *at):
                        if what != 'program' or at != table or refused: return False
                        refused.append(at); return True
                    if left is not None: self.f.refuses, self.f.nothing, self.weak = refuses, left, {table[0]}
                    for start in 1, 2:
                        p = self.start(mode, 1)
                        if not all(good := right(p.read, left is not None and mode != WRITES)): wrong.append((pages, old, left, mode, start, good))
            self.weak = ()
        self.ok('the first pages of a block, %d times, and its table behind them: read wrong by the driver alone in the start after that, but not here %s' % (len(cases), wrong[:2]),
                alone == len(cases) and not wrong)
        self.rules('behind')

    def nearly(self, until, cuts=4):
        """The original system leaves a log with its last page, or with all but that. When the boot program ends such a log at the start, it empties the old block, but the map
        in the flash goes on naming that one, and nothing names the new one. This system has to find it: what is still anywhere in the chips is on the disk, after a cut at any
        step of that start, too, if blocks refuse something meanwhile, and also if it only reads. The same with the pages of that log in any order"""
        wrong, ended, cut_off, refused, ppb, spp = [], collections.Counter(), 0, 0, self.ppb, self.spp
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        def check(left, name, there, some, blind=False):
            """a start from here on that only reads, and one that writes, whole or cut off. Did it have to bring something back?"""
            nonlocal cut_off, refused
            def look(p, what, blind=False):
                got = {a: p.read(a, spp) for a in there}
                bad = [a for a in there if got[a] != whole(a, there[a]) and not (blind and got[a] is None)]
                if bad or self.f.wrong: wrong.append((name, what, '%d of %d pages' % (len(bad), len(there)), bad[:1], self.f.wrong[:2]))
            left.wrong = []
            for mode in READS, WRITES:
                self.f = left.twin()
                look(self.start(mode, 1), 'mode %d' % mode, blind and mode == READS)
            steps, back = self.f.steps, struct.pack('<H', 0x5354)                    # so say the pages it has brought back: BACK
            brought = [k for k, s in enumerate(steps) if s[0] == 1 and s[3][6:] == back]
            if not brought: return False                            # some logs only the maker's driver cannot read
            into, chip = steps[brought[0]][1], steps[brought[0]][1] // CHIP
            marks = [k for k, s in enumerate(steps) if s[0] == 1 and s[3][1] >> 4 in (9, 11, 12) and s[1] // CHIP == chip]
            if marks and marks[0] < brought[-1]: wrong.append((name, 'a list was written at step %d of %d, before all of it was there' % (marks[0], brought[-1])))
            for cut in random.sample(range(len(steps)), min(some, len(steps))):
                self.f, cut_off = left.twin(), cut_off + 1
                self.f.cut, self.f.later = cut, True
                try: self.start()
                except Off: pass
                self.f.cut = None
                if random.random() < .5: self.start(READS, 1)
                look(self.start(WRITES, 1), 'cut off at step %d of %d' % (cut, len(steps)))
            out = next((s[1] for s in steps[brought[-1]:] if s[0] == 2 and s[1] // CHIP == chip), into)       # from this block the pages go into that one
            for what, block, page in ('program', into, random.randrange(ppb)), ('program', into, 0), ('erase', into, 0), ('erase', out, 0):
                if not some: break
                self.f, refused = left.twin(), refused + 1
                self.f.refuses, self.weak = (lambda w, b, q: w == what and b == block and q >= page), {block}
                for more in range(2): p = self.start(WRITES, 1)
                look(p, 'block %d refuses %s from page %d on' % (block, what, page))
                self.weak = ()
            return True
        def mixed(f, block, last):
            """the pages of this log in any order, and as the last one: its table, a page of the disk, or no table at all"""
            f, pages = f.twin(), [f.p[block, q] for q in range(ppb) if (block, q) in f.p and f.p[block, q][1][1] >> 4 == 4]
            table, count, new = f.p[block, f.top[block]], pages[0][1][5] & 0xf0, [0xffff] * 512
            random.shuffle(pages)
            if last == 'a page':                                    # some have an older copy before them
                older = [(random.randbytes(spp * 512), random.choice(pages)[1]) for _ in range(ppb - len(pages))]
                pages = older + pages
            for q in range(ppb): f.p.pop((block, q), None)
            for q, (data, extra) in enumerate(pages):
                number = extra[4] | (extra[5] & 15) << 8
                new[number] = q
                f.p[block, q] = data, extra[:4] + struct.pack('<H', number | count << 8) + extra[6:]
            f.top[block] = len(pages) - 1
            if last == 'its table':
                f.top[block] += 1
                f.p[block, f.top[block]] = struct.pack('<512H', *new) + bytes(spp * 512 - 1024), table[1][:2] + struct.pack('<H', sum(new) & 0xffff) + table[1][4:]
            return f
        kinds = list(itertools.product((True, False), (ppb - 3, ppb - 1, ppb), (True, False), (True, False)))
        random.shuffle(kinds)
        kinds.sort(key=lambda k: (k[0] and k[1] == ppb - 1 and k[3], not k[0] and k[1] == ppb), reverse=True)     # these it loses
        for nth, (ordered, pages, old, last) in enumerate(kinds):
            if nth > 1 and time.time() > until: break
            self.fresh()
            if not all(self.margin(chip) for chip in range(self.chips)): cuts = 0      # see first()
            now, turn = {}, 2
            m = Maker(self.f, syms, boot, self.chips, self.blocks)
            chip = random.randrange(self.chips)
            size = [m.r32(PLACES + 20 * c + 8) for c in range(chip + 1)]
            at = sum(size[:chip]) + m.r32(0x203780) - m.user + random.randrange(9, 200) * self.f.per
            other = at + random.randrange(9, 40) * self.f.per
            def save(page, turn, at=at):
                m.save(at + page * spp, whole(at + page * spp, turn))
                now[at + page * spp] = turn
            if old:
                for page in range(ppb): save(page, 1)
                m.leave(); m = Maker(self.f, syms, boot, self.chips, self.blocks)
            if last: save(3, 1, other)                              # a log that comes before it in the list
            if ordered:
                for page in range(pages): save(page, 2)
            else:
                save(3, 2); m.leave()
                block = next(b for (b, q), (data, extra) in self.f.p.items() if q == 0 and data[:8] == stamp(at + 3 * spp, 2)[:8])
                while self.f.top[block] < pages - 1 and turn < 4 * ppb:
                    turn += 1
                    save(random.randrange(ppb), turn)
                    if random.random() < .3 or self.f.top[block] >= pages - 2: m.leave()
            if not last: save(3, 1, other)
            m.leave()
            name, left = 'last page %d%s%s%s' % (pages - 1, '' if ordered else ', not in order', ', with an old block' * old, ', the last in the list' * last), self.f
            self.f = left.twin()
            try: m = Maker(self.f, syms, boot, self.chips, self.blocks)
            except SystemExit: ended['crash'] += 1; continue        # the maker's flaw: it goes through a pointer that was never set
            if any(self.f.p[b, 0][1] != bytes(8) for b in self.bad): continue          # another one: it writes into any block
            there = {a: t for a, t in now.items() if self.somewhere(m, a, [t])}
            seen = self.f
            if not check(left, name, there, cuts): continue
            ended['to page %d%s' % (pages - 1, '' if ordered else ', not in order')] += 1
            if not ordered: continue
            log = next(b for (b, q), (data, extra) in seen.p.items() if q == 1 and data[:8] == stamp(at + spp, 2)[:8])
            for how in 'its table', 'a page', 'no table':
                if not check(mixed(seen, log, how), name + ', then in any order, at the end ' + how, there, cuts, how != 'its table'): wrong.append((name, how, 'not found'))
                ended['any order, at the end ' + how] += 1
        self.ok('logs that the original system leaves nearly full, and the boot program loses when it ends them (%s): this system finds them, %d times after a cut, %d times with a dead block %s' %
                ('; '.join('%s: %d' % k for k in sorted(ended.items())), cut_off, refused, wrong[:3]), len(ended) > 3 and not wrong)
        self.rules('nearly')

    def place(self, p, at):
        """chip, piece of the disk, page in it and sector in that"""
        at, chip = p.user + at - p.r32(0x203780), 0
        while at >= (size := p.r32(PLACES + 20 * chip + 8)): at -= size; chip += 1
        return chip, at // self.f.per, at % self.f.per // self.spp, at % self.spp

    def tables_in(self, p):
        """Of each log that needs a table: (chip, piece of the disk), and the page where the table should be"""
        memory, out = p.r(0x203000, 0x2000), []
        for chip in range(self.chips):
            p.call(0x115ae6 + MOVED, chip); logs = p.r16(LOGS, 56)
            out += [((chip, logs[4 * i]), (chip * CHIP + logs[4 * i + 1], logs[4 * i + 2])) for i in range(14)
                    if logs[4 * i] != 0xffff and not p.call(0x116016 + MOVED, PLACES + 20 * chip + 15, 2, i)]
        p.w(0x203000, memory)
        return out

    def tables(self, until):
        """The table of a log is not there, or holds something else. All of its contents can be read all the same, also by a system that only reads, and
        without another start; and the next save, or the next start that writes, puts it right in the flash as well"""
        self.new()
        now, turn, wrong, hows = {}, 0, [], collections.Counter()
        while (time.time() < until or len(hows) < 12) and not wrong:
            for _ in range(random.choice((3, 20, 60))):
                at, n = self.some()
                turn += 1
                assert self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                now.update({at + k: turn for k in range(n)})
            tables = [(where, at) for where, at in self.tables_in(self.p) if at in self.f.p]
            if not tables: continue
            before, (where, at) = self.f, random.choice(tables)
            mine = [a for a in now if self.place(self.p, a)[:2] == where]
            some = random.sample(mine, min(len(mine), 60)) + random.sample(sorted(now), min(len(now), 60))
            for mode in READS, WRITES, None:                        # another start, or the same one goes on
                how = random.choice(('nothing', 'cannot be read', 'other numbers', 'other extra bytes'))
                hows[how, mode] += 1
                self.f = before.twin()
                (data, extra), table = self.f.p[at], bytearray(self.f.p[at][0])
                if how == 'nothing': del self.f.p[at]
                elif how == 'cannot be read': self.f.fail.add(at)
                elif how == 'other numbers': table[:1024] = random.choice((bytes(1024), random.randbytes(1024), data[:1022] + bytes((data[1022] ^ 1, data[1023])))); self.f.p[at] = bytes(table), extra
                else: self.f.p[at] = data, extra[:2] + random.randbytes(2) + extra[4:]
                if mode is None:
                    self.p.f, self.f.board = self.f, self.p
                    p = self.p
                    for _, other in tables:                         # then the driver has another table in memory
                        if other != at: p.read(next(a for a in now if self.place(p, a)[:2] == next(w for w, t in tables if t == other)), 1)
                else: p = self.start(mode, mode == READS)
                def right():
                    for a in some:
                        if (got := p.read(a, 1)) != stamp(a, now[a]): wrong.append(('%s, mode %s' % (how, mode), at, a, now[a], got and struct.unpack('<2I', got[:8]))); return
                right()
                if mode is None:
                    a = random.choice(mine or sorted(now))
                    if p.write(a, stamp(a, now[a])):
                        if p('nand_closed') != 1: wrong.append((how, 'refused, and nothing is done about it', p('nand_closed')))
                        self.p.aside()
                        if p.write(a, stamp(a, now[a])): wrong.append((how, 'still refused'))
                    right()
                    self.p = self.start(); p = self.p; right()
            self.f = before
            self.p = self.start()
        self.ok('the table of a log, %d times: not there, or not to be read, or with something else in it: all contents could be read, and were right %s' %
                (sum(hows.values()), wrong[:2]), not wrong)
        self.rules('tables')

    def unseen(self, until):
        """The chip refuses a page that the boot program writes: one of its lists, or the table of a log. It never looks, and often there is nothing at all then,
        and nothing more goes into that block. Where it does not wait for ever, this system has to find that. One that only reads says nothing wrong, and
        does without the table; only without one of the lists it knows nothing of that chip"""
        wrong, kinds, waits, blind, smaller = [], collections.Counter(), 0, 0, 0
        while (time.time() < until or sum(kinds.values()) < 8) and not wrong:
            self.new()
            now = {}
            for turn in range(random.choice((1, 5, 20))):
                pieces = [self.some()]
                if random.random() < .5:                            # a log in order: the next start writes a table for it
                    pieces = [(self.p('nand_block', pieces[0][0]) + k * self.spp, self.spp) for k in range(random.randrange(2, 9))]
                for at, n in pieces:
                    if at + n > self.p.size: break
                    assert self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                    now.update({at + k: turn for k in range(n)})
            before = self.f
            if random.random() < .5:                                # the power has gone away with a list: it makes all tables of that chip anew
                block, page = random.choice([(b, q) for b, q in before.top.items() if (b, q) in before.p and before.p[b, q][1][1] >> 4 == 12 and q < self.ppb - 1])
                before.p[block, page + 1] = random.randbytes(self.spp * 512), before.p[block, page][1]
                before.fail.add((block, page + 1)); before.top[block] = page + 1
            self.f = before.twin(); Maker(self.f, syms, boot, self.chips, self.blocks)
            pages = [(n, block, kind) for n, (block, _, kind) in enumerate(self.f.boots) if kind != 4]
            if not pages: continue
            (first, block, kind), dead = random.choice(pages), random.random() < .5
            kinds[kind] += 1
            name = 'page %d of kind %d into block %d%s: ' % (first, kind, block, ', which is dead' * dead)
            some = random.sample(sorted(now), len(now))
            some = [a for a in some if self.place(self.p, a)[0] == block // CHIP][:200] + some[:50]
            for mode in READS, WRITES:
                self.f, self.dead, self.weak, went = before.twin(), {block: (0, True)} if dead else {}, {block}, 0
                def refuses(what, b, page):
                    nonlocal went
                    if what != 'program': return False
                    went += not self.f.board.moved
                    return went == first + 1 and not self.f.board.moved or dead and went > first and b == block
                self.f.refuses, self.f.dying, self.f.nothing = refuses, self.dead, .5
                try: p = self.start(mode, mode == READS)
                except Stuck: waits += 1; continue
                except Smaller: smaller += 1; continue
                except AssertionError as e: wrong.append((name, mode, str(e))); break
                for a in some:
                    got = p.read(a, 1)
                    blind += got is None
                    if got != stamp(a, now[a]) and (got or mode == WRITES or kind == 13): wrong.append((name, mode, a, now[a], got and struct.unpack('<2I', got[:8]))); break
            self.dead, self.weak = {}, ()
        self.ok('the chip has refused %d pages of the boot program: %d times it waits for ever, and else nothing was lost%s; to one that only reads %d sectors were not readable, all for a list %s' %
                (sum(kinds.values()), waits, ', but %d times the disk got smaller' % smaller if smaller else '', blind, wrong[:2]), not wrong)
        self.new()
        self.rules('unseen')

    def at_once(self, until):
        """The block of a list takes nothing any more, and the power goes away right after the save that finds it out, or while that puts the block aside. In the
        first case the boot program never waits for ever then; in the second it may, for the first part of the first chip's map"""
        wrong, kinds, waits, left = [], collections.Counter(), 0, collections.Counter()
        while (time.time() < until or sum(kinds.values()) < 10) and not wrong:
            self.new()
            now, chip, what = {}, random.choice((0, 0, random.randrange(self.chips))), random.choice(('list', 'part of the map'))
            first = sum(self.p.r32(PLACES + 20 * z + 8) for z in range(chip)) - (chip and 2 * self.f.per)     # sector of the disk with which the chip begins
            def save(turn, some=lambda n: first + random.randrange(min(250 * self.f.per, self.p.size - first) - n)):
                n = random.choice((1, 1, 4, 17))
                at = some(n)
                if self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): return {at + k for k in range(n)}
                now.update({at + k: turn for k in range(n)})
            for turn in range(random.choice((0, 5, 30))): assert not save(turn)
            block = chip * CHIP + (self.p.r16(PLACES + 20 * chip + 4) if what == 'list' else self.p.r16(0x203790 + 12 * self.p.call(0x115914 + MOVED, chip, 0) + 4))[0]
            page, leaves = self.f.top[block] + random.choice((1, 2)), random.choice((0, 1))
            dead = {block: (page, True)}
            self.f.refuses, self.f.dying, self.f.nothing = lambda what, b, q: what == 'program' and b == block and q >= page, dead, leaves
            gone, before, turn = None, self.f.no, 100
            while self.f.no == before and turn < 400:
                moment = self.p.moment(), random.getstate(), dict(now)
                gone, turn = save(turn), turn + 1
            if not gone: continue                                   # it was only to move there, or that list is somewhere else by now
            ends = [None]
            (memory, state, was), steps = moment, len(self.f.steps)
            ends += random.sample(range(steps), min(steps, 2))
            kinds[what] += 1
            for cut in ends:
                if cut is not None:                                 # the same again, but not to its end
                    self.p.again(memory); self.f = self.p.f; random.setstate(state); now = dict(was)
                    self.f.refuses, self.f.dying, self.f.nothing, self.f.cut, self.f.later = lambda what, b, q: what == 'program' and b == block and q >= page, dead, leaves, cut, True
                    try: gone = save(turn - 1)
                    except Off: pass
                    self.f.cut = None
                self.dead, name = dead, '%s of chip %d, block %d from page %d on, %s' % (what, chip, block, page, 'and then the power goes away' if cut is None else 'cut off at step %d of %d' % (cut, steps))
                try: p = self.start()
                except Stuck:
                    if cut is None: wrong.append((name, 'it waits for ever'))
                    waits += 1; continue
                except Smaller: left['smaller'] += 1; continue
                except AssertionError as e: wrong.append((name, str(e))); break
                for a in random.sample(sorted(now), min(len(now), 60)):
                    if a not in (gone or ()) and p.read(a, 1) != stamp(a, now[a]): wrong.append((name, a, now[a])); break
            self.dead = {}
        self.ok('%d times the block of a list died, and the power went away right after that: nothing lost, and the boot program never waits; %d times it did after a cut while the block was put aside%s %s' %
                (sum(kinds.values()), waits, ', and %d times the disk got smaller' % left['smaller'] if left else '', wrong[:2]), not wrong)
        self.new()
        self.rules('at once')

    def without_net(self, _=0):
        """The boot program has no safety net, or one that is only being tried: then nothing is written, whatever is asked for, and the notes say why"""
        self.new()
        before, wrong, net = self.f, [], Player.net
        for Player.net in bytes(16), net[:15] + b'\x80', b'Nocturne pet' + net[12:]:
            for mode in WRITES, NOTED, TRIES, READS:
                self.f = before.twin()
                p = Player(self.f, syms, boot, folder, self.chips, self.blocks, mode)
                p.allow(mode)                                       # as at the end of a trial
                went = p.write(5, stamp(5, 1)), p('nand_writable'), p('nand_tidy', 1), p.aside() and 0
                why = p.r(syms['nand_notes'], 6)[5]
                if p.state or self.f.steps or (mode != TRIES and went != (-1, 0, 0, 0)) or why != (12 if mode in (WRITES, NOTED) else 0): wrong.append((Player.net, mode, p.state, went, why, self.f.steps[:2]))
        Player.net, self.f = net, before
        self.ok('without the safety net nothing is ever written %s' % wrong[:2], not wrong)

    def room(self, m, at, n):
        """The original system's own flaw: if it fills the log of this piece to its last page, 8 MB may be gone at the next start"""
        chip, number, _, _ = self.place(m, at)
        m.call(0x115ae6, chip); logs = m.r16(LOGS, 56)
        last = next((logs[4 * i + 2] + 1 & 0xffff for i in range(14) if logs[4 * i] == number), 0)
        return last + n // self.spp + 2 < self.ppb - 3

    def somewhere(self, p, at, turns):
        """is this sector in a page that says of itself that it is that one? Then the next start finds it"""
        chip, number, page, sector = self.place(p, at)
        want, sector = {stamp(at, t) for t in turns}, sector * 512
        for (block, _), (data, extra) in self.f.p.items():
            if block // CHIP == chip and extra[1] >> 4 == 4 and struct.unpack('<2H', extra[2:6])[0] == number and extra[4] | (extra[5] & 15) << 8 == page and data[sector:sector + 512] in want: return True
        return False

    def battery(self, until):
        """The battery runs empty while something is saved, and the chip does not do what it is told: never, or one time in three. No block is put aside for that, the disk keeps its
        size, and with a charged battery everything works again. Which page was refused the player knows until it is switched off; after that a wrong bit in it is not found"""
        self.new()
        now, turn, wrong, seen = {}, 0, [], collections.Counter()
        while (time.time() < until or len(seen) < 3) and not wrong:
            how, chance = random.choice(('nothing', 'a wrong bit', 'cannot be read')), random.choice((1, .3, .1))
            for weak in 0, 1:
                self.f.battery = 720 if weak else 800
                self.p.w(0xc001003c, struct.pack('<I', self.f.battery))
                self.f.lies = (lambda *_: how if random.random() < chance else None) if weak else lambda *_: None
                for _ in range(random.randrange(40) if not weak else 10 ** 9):
                    at, n = self.some()
                    turn += 1
                    done = self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                    for k in range(n): now[at + k] = ([] if done else now.get(at + k, [-1])) + [turn]
                    if not done: break
            self.note = None
            wrong += self.closed({at: now[at] for at in random.sample(sorted(now), min(len(now), 60)) if -1 not in now[at]})
            known, = struct.unpack('<I', self.note[72:76]) if self.note else (0,)
            if known and not known & DOUBT: wrong.append('a block is to be put aside: %x' % known)
            if not known and how == LIES[1]:
                odd = (self.p.user - self.p.r32(0x203780)) % self.spp
                for page in {(at + k + odd) // self.spp for k in range(n)}:
                    now.update({k: [-1] for k in range(page * self.spp - odd, (page + 1) * self.spp - odd) if k in now})
            for _ in range(random.choice((0, 0, 1, 2))):                                   # switched on again before it is charged
                before = len(self.f.steps)
                p = Player(self.f, syms, boot, folder, self.chips, self.blocks, WRITES, self.note)
                self.note = p.record() if known else None
                if len(self.f.steps) > before or p.state or p('nand_closed') != 1: wrong.append('a start with an empty battery writes %s' % self.f.steps[before:])
                for at in random.sample(sorted(now), min(len(now), 60)):
                    if now[at][0] >= 0 and not any((got := p.read(at, 1)) == stamp(at, t) for t in now[at]): wrong.append(('not there with an empty battery', how, at, now[at], got and struct.unpack('<2I', got[:8]))); break
                seen['starts with an empty battery'] += 1
            self.f.battery, self.f.lies = 800, lambda *_: None
            try: self.p = p = self.start(WRITES, 1)                                        # one of the lists may be lost: then once more
            except AssertionError as e: wrong.append(str(e)); break
            seen[how] += 1
            if not p('nand_writable'): wrong.append('read only'); break
            for chip in range(self.chips):
                p.call(0x115ae6 + MOVED, chip)
                lists = p.r16(EMPTY, 80)
                aside = [b for b, n in zip(lists[:40], lists[40:]) if b != 0xffff and n in (0x7fff, 0x7ffe)]
                marked = [b for b in range(self.blocks) if self.f.p.get((chip * CHIP + b, 0), (0, b'\xff'))[1][0] != 255 and chip * CHIP + b not in self.bad]
                if aside or marked: wrong.append('chip %d: put aside %s, marked as bad %s' % (chip, aside, marked))
            for at in sorted(random.sample(sorted(now), min(len(now), 300))):
                got = p.read(at, 1)
                t = next((t for t in now[at] if t < 0 or got == stamp(at, t)), None)
                if t is None: wrong.append(('lost', how, chance, at, now[at])); break
                if t < 0: del now[at]
                else: now[at] = [t]
        self.ok('the battery was empty %d times (%s): nothing lost, no block put aside, and it goes on afterwards %s' %
                (sum(seen[k] for k in LIES), ', '.join('%s %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.rules('battery')

    def worn(self, until):
        """one block in twelve refuses pages, or being emptied, now and then"""
        self.new()
        self.weak = bad = {b + CHIP * c for c in range(self.chips) for b in random.sample(range(40, self.blocks), WORN_MOST)} - {k[0] for k in self.locked}
        self.f.refuses = lambda what, block, page: block in bad and random.random() < (.03 if what == 'program' else .1)
        sure, told, lost, turn = {}, 0, [], 0
        while time.time() < until:
            at, n = self.some()
            turn += 1
            done = self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
            for k in range(n): sure[at + k] = [turn] + ([] if done else sure.get(at + k, [-1]))
            if not done:
                told += 1
                lost += self.closed({a: sure[a] for a in random.sample(sorted(sure), min(60, len(sure))) if -1 not in sure[a]})
                self.p = self.start()
            for s in set(range(at, at + n)) | set(random.sample(sorted(sure), min(len(sure), 20))):
                got = self.p.read(s, 1)
                t = next((t for t in sure[s] if t < 0 or got == stamp(s, t)), None)
                if t is None: lost.append((s, sure[s])); del sure[s]
                elif t < 0: del sure[s]
                else: sure[s] = [t]
        self.ok('worn blocks: %d saved sectors, %d times "not saved", lost without a word %d %s' % (len(sure), told, len(lost), lost[:2]), not lost)
        self.ok('worn blocks: nothing before its time %s' % [w for w in self.f.wrong if w[0] == 'out of order'][:3], not any(w[0] == 'out of order' for w in self.f.wrong))

    def files(self):
        """a file system on it, as the player's own system formats it"""
        self.new()
        p, tmp = self.p, tempfile.mkdtemp()
        disk = os.path.join(tmp, 'disk')
        with open(disk, 'wb') as f: f.truncate(p.size // 2 * 1024)
        subprocess.run(['mkfs.fat', '-S', '1024', disk], check=True, stdout=subprocess.DEVNULL)
        sectors, nothing = set(), bytes(8192)
        with open(disk, 'rb') as f:
            about, _, _ = fat(f)
            f.seek(0)
            for at, part in enumerate(iter(lambda: f.read(8192), b'')):
                if part != nothing or at * 8192 < about:
                    assert p.write(at * 16, part) == 0
                    sectors |= set(range(at * 16, at * 16 + 16))
        writes = []
        p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, _: writes.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))), begin=syms['nand_write'] & ~1, end=syms['nand_write'] & ~1)
        p.u.ctl_flush_tb()                                           # it ran before: only now the emulator looks for hooks there
        FIL, NAME, GOT, DATA = 0x10b000, 0x10c000, 0x10c200, 0x10c401
        def put(at, name): p.w(at, name + b'\0'); return at
        def save(name, data):
            p.w(DATA, data)
            return p('f_open', FIL, put(NAME, name), 0x0a) == 0 and p('f_write', FIL, DATA, len(data), GOT) == 0 and p.r32(GOT) == len(data) and p('f_close', FIL) == 0
        def load(name, n):
            p.w(DATA, bytes(n))
            return p.r(DATA, n) if p('f_open', FIL, put(NAME, name), 1) == 0 and p('f_read', FIL, DATA, n, GOT) == 0 else None
        self.ok('file system found', self.mount(p))
        a, b, c = (random.randbytes(n) for n in (700, 5000, 9001))
        fine = save(b'1:/A.CFG', a) and save(b'1:/Lists of mine.txt', b) and save(b'1:/A.OLD', a) and p('f_mkdir', put(NAME, b'1:/Recordings')) == 0
        fine &= p('f_unlink', put(NAME, b'1:/A.OLD')) == 0 and save(b'1:/A.CFG', c)
        self.ok('files created, replaced, deleted', fine)
        self.p = p = self.start()
        self.ok('and there after a start', self.mount(p) and load(b'1:/A.CFG', 9001) == c and load(b'1:/Lists of mine.txt', 5000) == b)
        self.ok('%d saves by the file system' % len(writes), len(writes) > 10)
        for at, n in writes: sectors |= set(range(at, at + n))
        with open(disk, 'r+b') as f:
            for at in sorted(sectors):
                f.seek(at * 512); f.write(p.read(at, 1))
        self.ok('the file system is in order', subprocess.run(['fsck.fat', '-n', disk], stdout=subprocess.DEVNULL).returncode == 0)
        self.ok('and other computers read it', subprocess.run(['mcopy', '-n', '-i', disk, '::A.CFG', tmp + '/a'], stdout=subprocess.DEVNULL).returncode == 0 and open(tmp + '/a', 'rb').read() == c)
        subprocess.run(['rm', '-r', tmp])

    def looked(self, p):
        """does the copy of all tables say what is there?"""
        p('nand_look')
        look, f = storage_notes.Look(storage_notes.fetch(p.r)[8 + storage_notes.STEP.size:]), self.f
        for c in look.chip:
            numbers = {block: n for n, block in c.map.items()}
            for block in range(self.blocks):
                at = c.z * CHIP + block, 0
                _, extra = f.p.get(at, (0, b'\xff' * 8))
                reads, said = 255 if at not in f.p else 0 if at in f.fail else 1, struct.unpack('<4H', extra)
                want = (reads, said) if block in c.pages else (255, said) if block in c.blank else (1, (0x48ff | c.z << 8, numbers.get(block), *said[2:]))
                if (reads, said) != want or block in c.pages and c.pages[block] != (reads, said):
                    return '%s says %s, noted %s %s' % (at, (reads, said), c.pages.get(block), block in c.blank)
        return ''

    def notes(self, until):
        """what a trial notes is what the start and the next save in each chip then really do; and a look finds what is there"""
        self.new()
        turns, count, wrong, odd = 0, 0, [], []
        while time.time() < until or not turns:
            turns += 1
            for _ in range(random.choice((3, 30, 90))):
                at, n = self.some()
                assert self.p.write(at, stamp(at, turns) * n) == 0
            self.f.steps = []
            odd.append(self.looked(self.start(READS)))
            p = self.start(TRIES)
            look = storage_notes.Look(storage_notes.fetch(p.r)[8 + storage_notes.STEP.size:])
            odd.append(self.looked(p))
            odd.append('a trial has written' if self.f.steps else '')
            self.p = p = self.start()
            for chip in range(self.chips):
                at = p.r32(0x203780) - p.user + sum(p.r32(PLACES + 20 * c + 8) for c in range(chip)) if chip else 0
                assert p.write(at, p.read(at, 1)) == 0
            for chip in range(self.chips):
                # of the lists only what they are: the rest is a sum, also over memory that means nothing
                about = lambda extra: extra[:6] if extra[1:2] == b'H' else extra[:2]
                tried = [(s[0], s[3], s[4] + k, about(struct.pack('<4H', *s[6:10])) if s[0] == 1 and not k else b'')
                         for s in map(storage_notes.STEP.unpack, look.step) if s[2] == chip for k in range(s[5] + 1)]
                done = [(what, block % CHIP, page, about(extra)) for what, block, page, extra in self.f.steps if block // CHIP == chip]
                count += len(done)
                for i in range(max(len(tried), len(done))):
                    a, b = (list(x[i:i + 1]) for x in (tried, done))
                    if not a or not b or a[0][:3] != b[0][:3] or a[0][3] and a[0][3] != b[0][3]:
                        wrong.append('chip %d, step %d of %d, tried %s, done %s' % (chip, i, len(done), a, b))
                        break
        self.ok('%d trials: the same %d steps as in earnest %s' % (turns, count, wrong[:3]), not wrong and count)
        self.ok('%d looks: they say what is there %s' % (len(odd), [o for o in odd if o][:2]), not any(odd))

    def lying(self, until):
        """a chip that says "done" and has done something else: a run with notes ends with that step, and after the next start all is there. Also in one that
        only reads, and if the block takes nothing any more from then on, not even from the boot program"""
        self.new()
        now, turn, runs, wrong, at_start, hows, dead = {}, 0, 0, [], 0, collections.Counter(), 0
        def save(p, at, n, sure=True):
            nonlocal turn
            turn += 1
            for k in range(n): now[at + k] = (now.get(at + k, [-1]) if not sure else []) + [turn]        # -1: nothing yet
            return p.write(at, b''.join(stamp(at + k, turn) for k in range(n)))
        while time.time() < until or runs < 8:
            for _ in range(random.choice((1, 10, 40))): assert save(self.p, *self.some()) == 0
            if random.random() < .7:                                # so that the start has something to do
                self.f.cut = random.randrange(20)
                try:
                    while 1: save(self.p, *self.some(), False)
                except Off: pass
                self.f.cut = None
            before, places, was = self.f, [self.some() for _ in range(3)], dict(now)
            def run(lie):
                """a start and three saves, all with notes"""
                self.f, steps = before.twin(), 0
                def lies(what, block, page):
                    nonlocal steps
                    steps += 1
                    return lie[1] if lie and steps == lie[0] else None
                self.f.lies = lies
                p = Player(self.f, syms, boot, folder, self.chips, self.blocks, NOTED)
                started = steps
                results = [p.write(at, b''.join(stamp(at + k, turn + 1 + i) for k in range(n))) for i, (at, n) in enumerate(places)] if p.state == 0 else []
                self.f.lies = lambda *_: None
                return p, results, started, steps
            p, results, started, steps = run(None)
            known = list(self.f.steps)
            if p.state or any(results): wrong.append('without a lie: %s %s' % (p.state, results))
            for _ in range(4):
                n, how = random.randrange(steps) + 1, random.choice(LIES)
                if random.random() < .5 and started: n = random.randrange(started) + 1
                if known[n - 1][3][1:2] > b'\x50' and how == LIES[2]: how = LIES[1]      # of a table only the first KB counts
                p, results, _, went = run((n, how))
                runs, at_start = runs + 1, at_start + (n <= started)
                hows[how] += 1
                raw, step, name = storage_notes.fetch(p.r), self.f.steps[-1], '%s in step %d of %d %s: ' % (how, n, steps, self.f.steps[-1])
                seen = storage_notes.NAND_WRONG.unpack_from(raw, len(raw) - storage_notes.NAND_WRONG.size)
                if went != n or len(self.f.steps) != n: wrong.append(name + 'it went on, %d steps' % went)
                if p.state == 0 and not any(results) or p('nand_writable'): wrong.append(name + 'not told')
                if raw[5] != 11 or seen[0] != storage_notes.WRONG or (seen[7] * CHIP + seen[8], seen[9]) != self.f.lied or seen[1] != 1:
                    wrong.append(name + 'noted: %d %s' % (raw[5], storage_notes.wrong(raw)))
                sector, block = None, self.f.lied[0]
                if step[0] == 1 and step[3][1] >> 4 == 4 and how in LIES[1:4]:       # wrong, and nobody can see it: this page is lost
                    said = [struct.unpack('<4H', e) for e in (step[3], self.f.p[self.f.lied][1])]
                    first = lambda chip: sum(p.r32(PLACES + 20 * c + 8) for c in range(chip))
                    sector = {(e[1] * self.ppb + (e[2] & 0xfff)) * self.spp + p.r32(0x203780) + first(step[1] // CHIP) - p.user for e in said}
                self.weak = {block}                                              # put aside, if it is one of the driver's lists
                if step[0] == 1 and random.random() < .4:
                    name, dead = name + 'and the block is dead, ', dead + 1
                    self.f.refuses = lambda what, b, page: what == 'program' and b == block
                p.tried()
                some = random.sample(sorted(was), min(len(was), 150)) + [a + k for a, m in places for k in range(m)]
                for mode in (*[READS] * random.choice((0, 1, 2)), WRITES):
                    try: p = self.start(mode, mode == READS)
                    except (AssertionError, SystemExit) as e: wrong.append(name + 'then in mode %d %s' % (mode, e)); break
                    for at in some:
                        if sector and at - at % self.spp in {s - s % self.spp for s in sector}: continue
                        may = was.get(at, []) + [turn + 1 + i for i, (a, m) in enumerate(places) if a <= at < a + m]
                        got = p.read(at, 1)
                        if at in was and -1 not in may and not any(got == stamp(at, t) for t in may):
                            wrong.append(name + 'in mode %d sector %d is not %s any more, but %s' % (mode, at, may, got and struct.unpack('<2I', got[:8]))); break
                if self.f.wrong: wrong.append(name + str(self.f.wrong[:2])); self.f.wrong.clear()
                self.weak = ()
            self.f, self.weak = before, ()
            now = was
            self.p = self.start()
            for at in list(now):
                now[at] = [t for t in now[at] if len(now[at]) == 1 or t >= 0 and self.p.read(at, 1) == stamp(at, t)][:1]
                if not now[at]: del now[at]
        self.ok('%d runs with a chip that says "done" and has not done it, %d of them in the start (%s), %d with a block that is dead then: ended there, all of it noted, and nothing lost %s' %
                (runs, at_start, ', '.join('%s %d' % h for h in sorted(hows.items())), dead, wrong[:3]), not wrong)

    @staticmethod
    def mount(p):
        """the file system in the memory that the system has for it, and as one that is there (`stores` in main.c)"""
        p.w(0x10c000, b'1:\0')
        if p('f_mount', own_fs(elf), 0x10c000, 1): return False
        p.w(syms['stores'], struct.pack('<I', 2))
        return True

    def original(self, songs, size):
        """formatted and filled by the original system, with a computer on the cable; then this system, and its first new file"""
        tmp = tempfile.mkdtemp()
        disk = os.path.join(tmp, 'disk')
        os.mkdir(tmp + '/Music')
        for tried in range(20):
            self.fresh()
            maker = Maker(self.f, syms, boot, self.chips, self.blocks)
            room = (maker.r32(0x203628) - maker.user) // 2               # KB. With 65525 clusters or less it would not be FAT32
            with open(disk, 'wb') as f: f.truncate(room * 1024)
            subprocess.run(['mkfs.fat', '-F', '32', '-S', '1024', '-s', str(next(n for n in (32, 8, 4, 2, 1) if room // n > 66000)), disk], check=True, stdout=subprocess.DEVNULL)
            for i in range(songs):
                with open('%s/Music/%03d A song with a long name.mp3' % (tmp, i + 1), 'wb') as f:
                    f.write(b''.join(struct.pack('<II', i, k) * 128 for k in range(random.randrange(size // 2, size * 3 // 2))))
            subprocess.run(['mcopy', '-s', '-i', disk, tmp + '/Music', '::'], check=True, stdout=subprocess.DEVNULL)
            f, given = open(disk, 'r+b'), set()
            about, place, chains = fat(f)
            def give(at, end):
                f.seek(at); maker.save(at // 512, f.read(end - at))
                given.update((k, min(k + 4096, end)) for k in range(at, end, 4096))
            def kept(m):                                                 # read by the driver that has written it
                for at, end in given:
                    f.seek(at)
                    if m.load(at // 512, (end - at) // 512) != f.read(end - at): return False
                return True
            try:
                give(0, about)
                for first, end, entry in chains:                         # as computers do it: the song, the tables, the folder
                    for at in range(first, end, 65536): give(at, min(at + 65536, end))
                    for at in sorted({place(at, copy) for at in range(first, end, 8192) for copy in (0, 1)}): give(at, at + 1024)
                    give(entry, entry + 1024)
                maker.leave()
                for more in range(2): Maker(self.f, syms, boot, self.chips, self.blocks).leave()      # it was switched on now and then
                before = self.f.programs
                if fine := kept(Maker(self.f, syms, boot, self.chips, self.blocks)) and self.f.programs == before: break
            except SystemExit: fine = False
            f.close()                                                    # in blocks as small as some of these it loses a page now and then by itself, or crashes
        self.ok('the original system has kept all of it, at the %d. try' % (tried + 1), fine)
        def same(p, some):
            for at in some:
                f.seek(at * 512)
                if p.read(at, 8) != f.read(4096): return False
            return True
        some = [0, 64, about // 512 - 16] + [random.randrange(first // 512, max(end // 512 - 8, first // 512 + 1)) for first, end, _ in chains for _ in range(2)]
        self.f.programs = self.f.erases = 0
        self.p = p = self.start(READS)
        self.ok('%d songs, %d pages, read by a system that only reads' % (songs, before), same(p, some))
        p('nand_look')
        notes = storage_notes.fetch(p.r)
        wrong = storage_notes.problems(storage_notes.Look(notes[8 + storage_notes.STEP.size:]))
        self.ok('its tables fit the rules %s' % wrong[:3], not wrong)
        self.p = p = self.start(TRIES)
        self.ok('the same after a start that only tries', same(p, some))
        self.ok('and nothing was written', not self.f.programs and not self.f.erases)
        p.w(0x137f00, struct.pack('<II4B', 0x4c414952, ~0x4c414952 & 0xffffffff, 1, 0, 4, 1)); p.w(syms['trial_on'], struct.pack('<I', 1))
        assert self.mount(p)
        for what in 'nothing', 'a song':                             # what the memory of the notes was used for in between
            p('trial_storage')
            raw = storage_notes.fetch(p.r)
            look = storage_notes.Look(raw[8 + storage_notes.STEP.size:])
            self.ok('a new file tried after %s: %d steps, and nothing was written' % (what, look.steps - look.start), look.magic == storage_notes.LOOK and raw[5] == 0 and
                    look.steps - look.start > 10 and not self.f.programs and not self.f.erases and not storage_notes.problems(look))
            if os.environ.get('NOTES'): open(os.environ['NOTES'], 'wb').write(raw)
            p.w(syms['codec_mem'], b'\x77' * 19200)
        self.ok('and all of it can still be read', same(p, some))
        FIL, NAME, GOT, DATA = 0x10b000, 0x10c000, 0x10c200, 0x10c401
        def put(name): p.w(NAME, name + b'\0'); return NAME
        writes, tested = [], random.randbytes(1234)
        self.p = p = self.start()
        p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, _: writes.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))), begin=syms['nand_write'] & ~1, end=syms['nand_write'] & ~1)
        self.ok('the same after a start that writes: %d pages, %d blocks emptied' % (self.f.programs, self.f.erases), same(p, some))
        p.w(DATA, tested)
        self.ok('a new file', self.mount(p) and p('f_open', FIL, put(b'1:/A02OS.CFG'), 0x12) == 0 and
                p('f_write', FIL, DATA, len(tested), GOT) == 0 and p('f_close', FIL) == 0)
        self.p = p = self.start()
        self.ok('the same after another start', same(p, some[3:]))
        for at, n in set(writes):
            f.seek(at * 512); f.write(p.read(at, n))
        f.close()
        self.ok('the file system is in order', subprocess.run(['fsck.fat', '-n', disk], stdout=subprocess.DEVNULL).returncode == 0)
        self.ok('and a computer finds the new file', subprocess.run(['mcopy', '-n', '-i', disk, '::A02OS.CFG', tmp + '/a'], stdout=subprocess.DEVNULL).returncode == 0 and open(tmp + '/a', 'rb').read() == tested)
        self.words(storage_notes.folder(tmp + '/Music'))
        self.rules('after the original system')
        subprocess.run(['rm', '-r', tmp])


    def words(self, names):
        """the other two trials a computer can ask for: a small file is really written, and all files are read. names: those on the disk, but
        for that of the settings"""
        def trial(what):
            self.p = p = self.start(NOTED if what == WRITE else READS)
            p.allow(READS)
            assert p('store_mount', 1) == 0
            p.w(0x137f00, struct.pack('<II4B', 0x4c414952, ~0x4c414952 & 0xffffffff, 1, 0, what, 1)); p.w(syms['trial_on'], struct.pack('<I', 1))
            p('trial_storage')
            return storage_notes.fetch(p.r)
        SUMS, WRITE = 8, 16
        first = storage_notes.sums(trial(SUMS))
        right = lambda sums: len(sums[0]) == len(names) + 1 and not set(names) - set(sums[0]) and not sums[1]
        self.ok('the sums of %d files: as on the computer' % len(first[0]), right(first))
        self.f.steps = []
        raw = trial(WRITE)
        look, done = storage_notes.Look(raw[8 + storage_notes.STEP.size:]), self.f.steps
        noted = [(s[0], s[2] * CHIP + s[3], s[4] + k) for s in map(storage_notes.STEP.unpack, look.step) for k in range(s[5] + 1)]
        went = storage_notes.TRIAL_WROTE.unpack_from(raw, 8 + storage_notes.STEP.size + storage_notes.look_size())
        self.ok('a small file written, read back, deleted, and the settings: %s' % (went[1:9],), went[0] == storage_notes.WROTE and not any(went[1:9]) and raw[5] == 0)
        self.ok('%d steps, and all of them noted' % len(done), noted == [s[:3] for s in done] and look.magic == storage_notes.LOOK and not storage_notes.problems(look))
        last = storage_notes.sums(trial(SUMS))
        self.ok('then the same sums, but for that of the settings', right(last) and len(set(first[0]) ^ set(last[0])) == 2)


def run(job):
    name, only = job
    random.seed('%s %s' % (name, only or seed))
    began, s = time.time(), Shape(name)
    if only:
        s.recording(time.time() + 600, 9)
        return s.lines, {}
    where, small = collections.Counter(), s.ppb < 512               # as large as the player: only what happens there every day
    s.clean()
    if s.fine: s.original(20, 300)
    if s.fine and small: s.files()
    if s.fine and small: s.ends()
    if s.fine and small: s.first(time.time() + seconds / 12)
    if s.fine and small: s.steps(time.time() + seconds / 4)
    if s.fine: s.notes(time.time() + seconds / 12)
    if s.fine and small: s.recording(time.time() + seconds / 6)
    if s.fine: s.behind()
    if s.fine and small: s.nearly(time.time() + seconds / 12)
    if s.fine: s.without_net()
    if s.fine and small: s.tables(time.time() + seconds / 12)
    if s.fine and small: s.unseen(time.time() + seconds / 12)
    if s.fine and small: s.at_once(time.time() + seconds / 12)
    if s.fine: s.others(time.time() + seconds / 8 * small, 10 ** 9 if small else 3)
    if s.fine and small: s.battery(time.time() + seconds / 12)
    left = max(began + seconds - time.time(), 10)
    if s.fine: where += s.cuts(time.time() + left * (.3 if small else 1))
    if s.fine and small: s.worn(time.time() + left * .1)
    if s.fine and small: s.dying(time.time() + left * .3)
    if s.fine and small: s.dying(time.time() + left * .3, True)
    return s.lines, where


if __name__ == '__main__':
    jobs = [(name, None) for name in sys.argv[5:] or SHAPES] + ([] if sys.argv[5:] else ONCE)
    total, bad = collections.Counter(), 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get('JOBS', 3))) as pool:
        for lines, where in pool.map(run, jobs):
            print('\n'.join(lines), flush=True)
            total.update(where)
            bad += sum(l.startswith('FAIL') for l in lines)
    print('the power went away: ' + ', '.join('%s %s %d' % (*k, n) for k, n in sorted(total.items()) if n))
    print('FAILED: %d' % bad if bad else 'passed, seed %d' % seed)
    sys.exit(bool(bad))
