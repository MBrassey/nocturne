#!/usr/bin/env python3
"""Writes to a simulated built-in storage with the finished system's code: random saving, the power going away at
any moment, blocks that are worn out or die: test_store.py os/a02os.elf brec.bin [SEED] [SECONDS] [SHAPE...]

SHAPE: chips x sectors in a page x pages in a block x blocks of a chip. The player is the first one; with smaller
blocks more happens in the same time, and with 398 of them every single one counts. Every start is that of the player's own boot program, which is
not part of this project (tools/parts.py unpacks it). Needs the unicorn module, mkfs.fat, fsck.fat and mcopy."""
import collections, itertools, concurrent.futures, os, random, re, struct, subprocess, sys, tempfile, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storage_notes, storage_plan
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
from storage_sim import BOOT, BUF, CHIP, IMG, LIES, LOGS, MOVED, NOTED, PLACES, READS, REC, STACK, TRIES, WRITES, Maker, Off, Player, Stuck, clock, factory, own_fs, symbols

SHAPES = '4x32x512x2048', '4x32x64x400', '4x8x16x398', '4x16x32x600', '2x32x32x400', '1x16x16x600'
EMPTY, STACK_BOTTOM = 0x203e80, 0x112000
LENT = 0x12b000 # where decoders are, and nothing while it records
ONCE = [('3x4x64x400', 505)] # recordings that went wrong once: shape and seed
WORN_MOST = 9   # as in nand.c: with more worn blocks in a chip the storage is only read
STARTS = 4      # NAND_STARTS in nand.h: so often in a row the player starts anew by itself
DOUBT = 1 << 27 # as in nand.c: a page was refused, and that says nothing about the block
elf, boot = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
seed, seconds = int(sys.argv[3]) if len(sys.argv) > 3 else 1, float(sys.argv[4]) if len(sys.argv) > 4 else 50
syms, folder = symbols(elf), os.path.dirname(elf)
WANTED = [w for w in os.environ.get('PARTS', '').split(',') if w]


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
    """The disk has lost some of its size, and nothing could protect it: see used_up() and half_a_page()."""


class Shape:
    def __init__(self, name):
        self.name = name
        self.chips, self.spp, self.ppb, self.blocks = map(int, name.split('x'))
        self.astray, self.blind = [], False
        self.lines, self.fine, self.dead, self.weak, self.as_new, self.note, self.more, self.most, self.earlier = [], True, {}, (), None, None, 0, 0, []
        self.closings = collections.Counter()

    def ok(self, what, good):
        self.lines.append('%s %s: %s' % ('ok  ' if good else 'FAIL', self.name, what))
        self.fine &= bool(good)

    def known(self, what, good, why):
        """ok(), but for something that depends on a trial that writes nothing. It has to read some of the lists again that it would have written, and as it does not keep them, it stops there: a damaged table. Known until it does"""
        if good or storage_notes.WHY[why] != 'a damaged table': self.ok(what, good)
        else: self.lines.append('known %s: %s: until such a trial keeps its lists' % (self.name, what))

    def planned(self, notes):
        """the plan of the first writes; without what such a trial would do, if it stops, see known()"""
        planned = storage_plan.plan(notes, sys.argv[2], folder)
        why = planned.get('dry', bytes(6))[5]
        if why: self.known('what a start that only tries will do can be said before', False, why)
        return storage_plan.plan(notes, sys.argv[2], folder, ['start']) if storage_notes.WHY[why] == 'a damaged table' else planned

    def start(self, mode=WRITES, twice=0):
        """as shell/startup.c: once more, if the storage asks for it. That is only right if something was refused, in the start before or already before that; or, with twice, once"""
        before = self.f.known + twice * -1
        for more in range(99):
            note, self.note, was = self.note, None, self.dead and self.f.twin()
            p = Player(self.f, syms, boot, folder, self.chips, self.blocks, mode, note)
            if p.state < 40: break
            self.more, self.most, self.note = self.more + 1, max(self.most, more + 1), p.record()
            before -= not more and self.outside(p)
            assert more < self.f.no - before, 'nand_init: %d, start %d' % (p.state, more + 1)
        assert p.state == 0, 'nand_init: %d' % p.state
        if mode != READS: self.f.known = self.f.no                  # one that only reads leaves what was refused for the next one
        reason = p('nand_closed') if mode != READS else 0
        p.shut = reason < -1                                        # it changes nothing any more
        self.blind = self.no_directory() and (mode == READS or p.shut)
        right = mode == READS or (reason in p.doubt if reason < -1 else not p.doubt or None in p.doubt)
        assert right, 'nand_closed: %d, and what is not in order: %s' % (reason, sorted(p.doubt, key=str))
        assert not p.shut or len(self.f.steps) == p.began, 'it is closed, and %d steps went into the flash' % (len(self.f.steps) - p.began)
        if self.blind: return p
        self.size = self.size or p.size
        if p.size != self.size: raise (Smaller if self.used_up() or any(not self.margin(block // CHIP) for block in self.f.nameless) or was and any(map(self.half_a_page, [was] + self.earlier)) else AssertionError)('the disk had %d sectors and now has %d' % (self.size, p.size))
        lost = self.account(p) if mode != READS and not p.shut or not twice else ''    # of what a system has found that only reads, nothing is in the tables of the flash
        assert not lost, lost
        return p

    def no_directory(self):
        """The original system has left a log with its last page, and the boot program has written a page of the map into the directory of a chip, for want of a better address. Then a
        start that only reads does not know where anything is. One that writes has all tables of the chip made anew, and all is there again"""
        return self.f.guest and any(self.damaged(chip, self.f, (9,)) for chip in range(self.chips))

    def damaged(self, chip, f, kinds=(9, 10, 11, 12)):
        """is there a page of something else behind one of the lists of this chip?"""
        kind = lambda block, page: f.p.get((block, page), (0, bytes(8)))[1][1] >> 4
        return any(kind(block, 0) in kinds and kind(block, 0) != kind(block, f.top.get(block, -1)) for block in range(chip * CHIP, chip * CHIP + 64 + self.blocks // 256))

    def outside(self, p):
        """1 = the boot program has one of its lists where it does not look for it: then it makes all tables anew with every start, and one more puts that right. Or it has written one into
        the only block there was for it, and the power had gone away while that was emptied: the pages behind it are neither empty nor can they be read"""
        front = 64 + self.blocks // 256
        for chip in range(self.chips):
            place = p.r16(PLACES + 20 * chip, 8)
            parts = [p.r16(0x203790 + 12 * p.call(0x115914 + MOVED, chip, part) + 4)[0] for part in range(place[7] & 255)]
            if max(place[0], place[2], *parts) >= front: return 1
            if {chip * CHIP + block for block in (place[0], place[2], *parts)} & {block for block, _ in self.f.nearly}: return 1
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
        died = {block // CHIP for block in self.dead if block % CHIP < 64 + self.blocks // 256}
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
                gone = at in self.dead or at in self.weak or at in self.f.spoilt | self.f.nameless or (self.spares[chip] and (at, 0) not in self.f.p)    # put aside; or more than the list can hold
                # What the power going away has left of a first page can say anything. If it says that it is the list of the image, this system never empties the block. And if the
                # block of a list died in the same chip, the tables are made anew before anybody could empty it, and it may look like one that was bad from the start
                gone = gone or (at, 0) in self.f.fail and self.f.p[at, 0][1][1] >> 4 == 10 or chip in died and any((at, q) in self.f.fail for q in (0, 1))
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
        self.f.guest, self.f.astray = False, self.astray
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
            if clock() > until or lost or bad: break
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
        # what the boot program itself does with a log that the original system has filled is not this system's: with zeros in the memory it writes over itself
        own = {at for _, at in self.f.theirs} if self.f.guest else set()
        gone = [k for k, v in self.locked.items() if self.f.p.get(k) is not v]
        if gone:                                                    # with no empty block in the front for a list, the boot program moves one of the image, and notes it
            m = Maker(self.f.twin(), syms, boot, self.chips, self.blocks)
            moved = dict(zip(self.f.table, m.r16(m.r32(0x2037bc), 2 * IMG)))
            gone = [(b, q) for b, q in gone if self.f.p.get((moved.get(b, b), q), (0,))[0] != self.locked[b, q][0]]
        self.ok(what + ': boot program, firmware and bad blocks untouched %s' % [k for k in gone if k not in own][:4], own.issuperset(gone))
        self.ok(what + ': nothing a real chip would not allow %s' % self.f.wrong[:4], not self.f.wrong)
        self.ok(what + ': the boot program ends no log, and writes nothing to a wrong place %s' % self.astray[:4], not self.astray)
        self.astray.clear()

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
            slow += not due and n == 1 and self.f.programs - before > self.ppb * 3 // 4    # a list that goes to another block takes 15 pages there: that is no copy of a block
            now.update({at + k: turn for k in range(n)})
            if due:                                 # as between two songs
                while p('nand_tidy', 0): pass
                still += p('nand_due')
        deep = STACK - STACK_BOTTOM - len(p.r(STACK_BOTTOM, STACK - STACK_BOTTOM)) + len(p.r(STACK_BOTTOM, STACK - STACK_BOTTOM).lstrip(b'\xa5'))
        right = lambda: all(self.p.read(at, 1) == stamp(at, t) for at, t in now.items())
        self.ok('%d sectors read back' % len(now), right())
        # it comes a tenth of the pages before that, and a save takes two: with small blocks it cannot come in time
        self.ok('no slow save without notice; notice in %d of 70, never after tidying up' % told, not still and (self.ppb < 64 or not slow and told < 10))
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
        while clock() < until or not ends:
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
            except Smaller: odd['smaller, as the block of a list died and the chip had none to spare'] += 1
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

    def half_a_page(self, f):
        """The block of a list took nothing any more, and the power went away with one of the first two pages of the block that was to take its place, or of the old one that was to say that
        it is worn. Or that block does not take such a page either, and the power goes away before it is emptied. It may look like a bad one, and if the chip has none to spare, the disk gets
        smaller: the boot program makes the tables anew, as it would have done without that page. f: the chips as they were before that start"""
        what, block, page, _, who = f.last or (None,) * 5
        half = [(block, page)] * (what == 'program' and who == 'system') + [(b, q) for b, (since, _) in self.dead.items() for q in (0, 1) if q >= since]
        half = [b for b, q in half if q < 2 and f.p.get((b, q), (0, b'\xff'))[1][0] != 0xff]
        chip = half and half[0] // CHIP
        if not half or not any(b // CHIP == chip for b in self.dead): return False
        looks_bad = [b for b in range(chip * CHIP, chip * CHIP + self.blocks) if b not in self.bad and any(f.p.get((b, q), (0, b'\xff'))[1][0] != 0xff for q in (0, 1))]
        if len(looks_bad) <= self.margin(chip): return False
        for block in half: f.empty(block)
        f.cut, anew = None, f.anew
        Maker(f, syms, boot, self.chips, self.blocks)
        return f.anew > anew

    def worn_out(self, dead):
        """may it be read only by now?"""
        return any(sum(b // CHIP == c for b in dead) > WORN_MOST for c in range(self.chips)) or not all(
            emptied and (page or self.margin(b // CHIP)) for b, (page, emptied) in dead.items())      # one that takes nothing at all cannot say that it was put aside

    def cuts(self, until, dead=None, cut=True):
        """the power goes away"""
        if dead is None: self.new(cut)
        sure, starts, reads, during, refused, again, lost, where, turn, blind = {}, 0, 0, 0, 0, 0, [], collections.Counter(), 0, set()
        known = 0
        name = 'cuts' if dead is None else 'dying'
        while clock() < until:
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
                    # the boot program has just written a list into a block that takes nothing: this start cannot repair it, and says so. See unseen()
                    if got is None and self.f.unseen and self.place(p, at)[0] == self.f.unseen[0] // CHIP: blind.add(starts); continue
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
        self.ok('%s: %d starts, %d more cut off, %d before them only read%s: %d saved sectors, lost %d %s' % (name, starts, during, reads,
                ', %d of those without a chip whose list was refused' % len(blind) if blind else '', len(sure), len(lost), lost[:2]), not lost)
        if dead is None:
            self.ok('%d refused, %d second starts, and works again afterwards' % (refused, getattr(self, 'more', 0)), again <= 2 and refused <= starts / 8 + 1)
        elif clock() < until:
            self.ok('dying: read only with %d dead blocks %s' % (len(dead), dead), over and self.worn_out(dead))
        self.rules(name)
        return where

    def cells(self, until):
        """As cuts(), but in the middle of a page a cut also damages an earlier one of the same block, which shares its cells: Flash.damage(). If what was in that page is nowhere else, it is
        lost, and nobody can help that: then it is as it was before it was saved for the last time. But it is never more than this page, and the start has noted which one"""
        seen, lost, turn = collections.Counter(), [], 0
        while (clock() < until or not seen['cuts']) and not lost:
            self.new()
            self.f.cells, sure, before, song, seen['storages'] = random.choice((1, 2)), {}, collections.defaultdict(list), 0, seen['storages'] + 1
            for _ in range(20):
                maybe, self.f.hurt = {}, []
                self.f.cut = random.choice((random.randrange(12), random.randrange(80), random.randrange(400)))
                self.f.way = ('half', random.randrange(4)) if random.random() < .9 else None
                try:
                    while 1:
                        if random.random() < .05: self.p('nand_tidy', 0)
                        at, n = self.some()
                        if random.random() < .5:                     # a song: page after page, from the beginning of a block, or from anywhere in it
                            if not song or random.random() < .1 or song + self.spp > self.p.size:
                                song = self.p('nand_block', random.choice(self.places)) + (random.random() < .4) * random.randrange(self.ppb) * self.spp
                            at, n = song, self.spp
                            song += n
                        turn += 1
                        for a in range(at, at + n): maybe[a] = maybe.get(a, []) + [turn]
                        if self.p.write(at, b''.join(stamp(a, turn) for a in range(at, at + n))): seen['refused'] += 1; break
                        for a in range(at, at + n):
                            before[a] += sure.get(a, [])
                            sure[a] = [maybe.pop(a)[-1]]
                except Off: seen['cuts'] += 1
                try: more = self.start_again(.2, 40)
                except Smaller: seen['the disk got smaller, as a chip had no block to spare'] += 1; break
                seen['more cuts'] += more
                damaged = set()                                      # sector and turn
                for _, data, extra in self.f.hurt:
                    seen['pages damaged'] += 1
                    stamps = [struct.unpack('<2I', data[512 * k:][:8]) for k in range(self.spp)] if extra[1] >> 4 == 4 else []
                    damaged |= {at for k, at in enumerate(stamps) if data[512 * k:][:512] == stamp(*at)}
                first, older = self.p.r32(syms['base']) % self.spp, set()
                for at in sorted(set(sure) | set(maybe)):
                    may, got = maybe.get(at, []) + sure.get(at, []), self.p.read(at, 1)
                    t = next((t for t in may if got == stamp(at, t)), None)
                    if t is None and at in sure:
                        t = next((t for t in before[at] if got == stamp(at, t)), None)
                        if got and (at, sure[at][0]) in damaged and (t is not None or not before[at]): older.add((at + first) // self.spp * self.spp - first)
                        else: lost.append((at, may, before[at][-3:], got and struct.unpack('<2I', got[:8]), self.f.last, 'damaged' if (at, sure[at][0]) in damaged else 'NOT DAMAGED', [h[0] for h in self.f.hurt]))
                    sure.pop(at, None)
                    if t is not None: sure[at] = [t]
                seen['pages as before'] += len(older)
                last, count = self.p.r32(REC + 88), self.p.r32(REC + 92)
                if older and not more and (last not in older or count < len(older)): lost.append(('not noted', older, last, count))
                if count and not more and not older: seen['noted for nothing'] += 1
                if lost: break
        self.ok('cells: %s; lost for no reason, or not noted: %d %s' % (', '.join('%s %d' % k for k in sorted(seen.items())), len(lost), lost[:2]), not lost)
        self.rules('cells')

    def full_front(self, chip):
        """No block of the front is empty any more, and there is none that nothing was ever written to: every piece of the disk that lies there is full. What they hold"""
        f, spp, ppb = self.f, self.spp, self.ppb
        m, front = Maker(f, syms, boot, self.chips, self.blocks), 64 + self.blocks // 256
        first = sum(m.r32(PLACES + 20 * z + 8) for z in range(chip)) + m.r32(0x203780) - m.user
        part = lambda k: 0x203790 + 12 * m.call(0x115914, chip, k)
        blocks, now = [], {}
        for k in range(m.r16(PLACES + 20 * chip, 8)[7] & 255): blocks += m.r16(m.r32(part(k) + 8), 256)
        m.call(0x115ae6, chip); lists = m.r16(LOGS, 144)
        new = [n for n, block in enumerate(blocks) if front <= block < self.blocks and (chip * CHIP + block, 0) not in f.p]
        lists = list(lists)
        for i in range(64, 104):
            if lists[i] < front: n = new.pop(random.randrange(len(new))); lists[i], blocks[n] = blocks[n], lists[i]      # changes places with a block behind
        for n, block in enumerate(blocks):
            if block >= front or (chip * CHIP + block, 0) in f.p: continue
            for page in range(ppb):
                a = first + (n * ppb + page) * spp
                data = b''.join(stamp(a + k, 1) for k in range(spp)) if a >= 0 else random.randbytes(512 * spp)
                f.p[chip * CHIP + block, page] = data, struct.pack('<4H', 0x48ff | chip << 8, n, page, 0)
                if a >= 0: now[a] = data
            f.top[chip * CHIP + block] = ppb - 1
        for k in range(len(blocks) // 256):
            at = part(k); m.w(m.r32(at + 8), struct.pack('<256H', *blocks[256 * k:][:256])); m.call(0x11579e, at, 1); m.call(0x11579e, at, 0)
        m.call(0x115914, chip, 0); m.call(0x115ae6, chip)
        m.w(LOGS, struct.pack('<144H', *lists)); m.call(0x1159d4, chip, 0, 1); m.call(0x1159d4, chip, 0, 0); m.call(0x1156c4, 0x203790)
        f.wrong.clear(); f.astray.clear()
        return now

    def everyday(self, until):
        """The original system saves small things all over the disk, also where nothing was ever written, and more of them than there are logs: so it ends some. In some chips no block of the front is empty any more.
        Then this system comes, and makes room there for its lists. It opens every storage that is in order: start() looks at that from outside. And what the original driver has read, this one
        reads as well, before and after it has saved something"""
        wrong, seen, spp, ppb = [], collections.Counter(), self.spp, self.ppb
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        while (clock() < until or seen['storages'] < 4) and not wrong:
            self.fresh()
            case, now, turn, chip = seen['storages'], {}, 1, random.randrange(self.chips)
            seen['storages'] += 1
            if case < 2 or case > 2 and random.random() < .5: now = self.full_front(chip); seen['with a full front'] += 1
            m = Maker(self.f, syms, boot, self.chips, self.blocks)
            first = sum(m.r32(PLACES + 20 * z + 8) for z in range(chip)) + m.r32(0x203780) - m.user
            pieces = max(now) // (ppb * spp) - first // (ppb * spp) if now else 0        # so many of them lie in the front
            def save(who, piece, page):
                nonlocal turn
                a, turn = first + (piece * ppb + page) * spp, turn + 1
                if who == 'the original system': m.save(a, whole(a, turn))
                elif self.p.write(a, whole(a, turn)): wrong.append((who, 'does not save', piece, page))
                now[a] = whole(a, turn)
            if not case:                                              # the last one in the front has a log
                for page in range(random.choice((1, 2, ppb // 2))): save('the original system', pieces, page)
            elif case == 1:                                           # all logs are in use
                for piece in range(pieces + 1, pieces + 17):
                    for page in 0, 1: save('the original system', piece, page)
            elif case == 2:                                           # only the first page of each, and the first ones are ended for the others
                for piece in range(4, 24): save('the original system', piece, 0)
            else:
                some = random.sample(range(2, m.r32(PLACES + 20 * chip + 8) // (spp * ppb) - 20), 30)
                for _ in range(random.choice((20, 60, 150))):
                    piece, page = random.choice(some), random.choice((0, 0, 0, 1, random.randrange(ppb)))
                    for page in range(page, min(page + random.choice((1, 1, 2, 5)), ppb)): save('the original system', piece, page)
                    if random.random() < .1: m.leave()
            m.leave()
            for more in range(random.choice((1, 2, 3))):
                m = Maker(self.f, syms, boot, self.chips, self.blocks)
                there, self.note = {a: m.load(a, spp) for a in now}, None
                # A table that its boot program has written passes for a page of the log. This system knows better, or it reads the same
                seen['pages that the original system has lost'] += sum(there[a] != now[a] for a in now)
                self.p = p = self.start(WRITES, 1)
                seen['pages'] += len(now)
                def compare(when):
                    bad = []
                    for a in now:
                        got = p.read(a, spp)
                        if got not in (now[a], there.get(a)): bad.append(self.place(p, a))
                        now[a] = got
                    there.clear()
                    if bad: wrong.append((when, case, len(bad), bad[:3]))
                compare('after the first start' if not more else 'after a start')
                if p.shut: seen['not in order: nothing is written'] += 1; break
                if wrong: break
                mine = random.sample(sorted({(a - first) // (ppb * spp) for a in now if a >= first}), 3)
                for _ in range(random.choice((3, 12, 30))):
                    save('this system', random.choice(mine), random.choice((0, 1, random.randrange(ppb))))
                    if random.random() < .1: p('nand_tidy', 0)
                compare('after it has saved')
                if wrong: break
                m = Maker(self.f, syms, boot, self.chips, self.blocks)
                for _ in range(random.choice((0, 3, 20))): save('the original system', random.choice(mine), random.randrange(ppb))
                m.leave()
        self.ok('everyday use by the original system: %s %s' % (', '.join('%d %s' % (n, what) for what, n in sorted(seen.items()) if n), wrong[:3]), not wrong)
        self.rules('everyday')

    def tired(self):
        """Pages that can hardly be read any more: Flash.pale. The fast clock is given up only if it does much worse than the crystal's; and when the player is switched off what is about to be lost gets into fresh blocks. But the
        last page of a block may be weak only because it is the last one, and then all it needs is another one behind it: Flash.bits()"""
        spp, ppb = self.spp, self.ppb
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new(); p, f = self.p, self.f
        first = p.r32(0x203780) - p.user + 5 * ppb * spp
        pages = [first + page * spp for page in range(ppb)]
        for a in pages: assert not p.write(a, whole(a, 1))
        while p('nand_tidy', 0): pass
        again = lambda: p.r16(REC + 10)[0]
        def find(a):
            """block and page where that is now, and the block of the log, if there is one, with the page of its table"""
            chip, n, page, _ = self.place(p, a)
            here, data = [], p.read(a, spp)
            p.call(0x115ae6 + MOVED, chip)
            log = [(chip * CHIP + block, last) for number, block, last, _ in zip(*[iter(p.r16(LOGS, 56))] * 4) if number == n]
            p('nand_read', 0, 1, BUF)
            for at in f.p:
                if at[0] // CHIP == chip and at[0] % CHIP >= 64 + self.blocks // 256 and f.p[at][0] == data: here.insert(len(here) * bool(log and at[0] == log[0][0]), at)
            return here[-1], log[0] if log else None
        def reading(bits, some, times=1):
            f.pale = {find(a)[0]: bits for a in some}
            p.w(REC + 10, bytes(2)); right = all(p.read(a, spp) == whole(a, 1) for _ in range(times) for a in some)
            f.pale, now = {}, again()
            return right, now & 0x7fff & 255, now >> 15
        some = pages[2:18]
        self.ok('16 weak pages: with 26 bits by the fast clock and 25 by the other it is not the clock %s' % (found := reading((25, 26), some, 2),), found == (True, 0, 0))
        self.ok('one that is read ten times counts once %s' % (found := reading((10, 30), some[:1], 10),), found == (True, 1, 0))
        self.ok('eight in a row that are much better by the crystal\'s: from then on it goes by that %s' % (found := reading((10, 30), some, 1),), found == (True, 8, 1))
        self.ok('and the same if the fast one cannot read them at all %s' % (found := reading((10, 50), some, 1),), found == (True, 8, 1))
        self.ok('but not if they are nearly lost by both %s' % (found := reading((36, 50), some, 1),), found == (True, 0, 0))
        p.w(REC + 10, bytes(2))
        steps = lambda: len(f.steps)
        self.new(); p, f = self.p, self.f
        for a in pages: assert not p.write(a, whole(a, 1))
        while p('nand_tidy', 0): pass
        a = pages[3]; before, log = find(a); f.pale = {before: (31, 31)}
        n = steps(); right = p.read(a, spp) == whole(a, 1); p('nand_tidy', 0)
        self.ok('a page with 31 bits stays where it is', right and not log and steps() == n)
        f.pale = {before: (33, 33)}
        right = p.read(a, spp) == whole(a, 1); p('nand_tidy', 1); p('nand_tidy', 0); same = steps() == n; p.aside(); after, log = find(a)
        self.ok('with 33 it is saved once more when the player is switched off, and not before: was %s, is %s, %d steps' % (before, after, steps() - n), right and same and log and after != before and
                p.read(a, spp) == whole(a, 1))
        n, f.pale = steps(), {find(pages[5])[0]: (33, 33)}
        right = p.read(pages[5], spp) == whole(pages[5], 1); p.aside()
        self.ok('only one after each start', right and steps() == n)
        its = lambda bits: {at: (bits, bits) for at in f.p if at[0] in f.table}      # all pages of the firmware image
        for name, hard, weak in (('by the second try only', {0: 1}, 0), ('by the fifth try only', {0: 4}, 0), ('by the second try only, in its sixth KB', {5: 1}, 0),
                                 ('with 33 bits, and some of the firmware image before it that are no better', {}, 33)):
            self.new(); p, f = self.p, self.f
            for b in pages: assert not p.write(b, whole(b, 1))
            while p('nand_tidy', 0): pass
            (before, _), n = find(a), steps()
            f.hard, f.pale = {before: hard} if hard else {}, {**its(weak), before: (33, 33)} if weak else {}
            right = p('nand_system', 0, 2 * spp, BUF) == 0 and not p('nand_ails') and p.read(a, spp) == whole(a, 1)
            p('nand_tidy', 1); p('nand_tidy', 0); same = steps() == n
            p.aside(); f.hard, f.pale = {}, {}
            after, _ = find(a)
            self.ok('a page that can be read %s is saved once more, too: was %s, is %s' % (name, before, after),
                    right and same and after != before and p.read(a, spp) == whole(a, 1))
        kept = lambda: p.read(a, spp) == whole(a, 1) and all(p.read(b, spp) == whole(b, 1) for b in pages)
        for bits in ((31, 31), (33, 33), (50, 50)) if ppb > 16 else ():      # a log of 16 pages does not get old
            self.f.pale = {}; self.p = p = self.start(); f, log = self.f, find(a)[1]; f.pale, n = {log: bits}, steps()
            p('nand_tidy', 1); p('nand_tidy', 0); p.aside(); now = find(a)[1]
            self.ok('a log whose table has %d bits stays as it is, and what is in it is read right: was %s, is %s' % (bits[0], log, now), log and now == log and steps() == n and kept())
        some = ppb // 12 * 4 + 1                                             # the last one of so many pages has a number that can be divided by four
        for more in range(4 if ppb > 16 else 0):
            self.new(); p, f = self.p, self.f
            for b in pages: assert not p.write(b, whole(b, 1))
            while p('nand_tidy', 0): pass
            for b in pages[:some + more]: assert not p.write(b, whole(b, 2))
            b = pages[some + more - 1]; before, log = find(b); n = steps(); f.pale = {before: (33, 33)} if more else {}; p.read(b, spp)
            p('nand_tidy', 1); same = steps() == n; p('nand_tidy', 0); p.aside(); after, now = find(b); steps_now = steps(); more or p('nand_tidy', 0); p.aside()
            right = all(p.read(c, spp) == whole(c, 2 if k < some + more else 1) for k, c in enumerate(pages))
            if more: self.ok('the last page of a log in order, number %d, has 33 bits: saved once more when the player is switched off: was %s, is %s' % (before[1], before, after),
                             log == before and same and after != before and steps() == steps_now and right)
            else: self.ok('page %d as the last one of a log: its table goes behind it in the next quiet moment: %s' % (before[1], now), log == before and same and after == before and now == (before[0], before[1] + 1) and
                                   steps() == steps_now and right)
        self.start(); self.rules('tired')

    def asked_for(self):
        """The chip gives another page than the one that was asked for, and without a wrong bit; or nothing arrives in memory at all. If that was a fault of the moment, the next answer is right, and
        the copy goes on. If each answer is another one, no copy may take the place of what it was made from. But what the chip says each time is what it holds, and stays as it is"""
        spp, ppb = self.spp, self.ppb
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new(); p = self.p
        chip = random.randrange(self.chips)
        first = sum(p.r32(0x203728 + 20 * z) for z in range(chip)) + p.r32(0x203780) - p.user + 5 * ppb * spp
        pages, saved = [first + page * spp for page in range(ppb)], range(ppb - 4, ppb - 4 - ppb // 4, -1)
        for a in pages: assert not p.write(a, whole(a, 1))
        while p('nand_tidy', 0): pass
        moment, wrong, ends = p.moment(), [], collections.Counter()
        cases = [('a log', q, way, trial, 'once') for q in (0, 1, ppb // 2, ppb - 8, ppb - 5, ppb - 1) for way in ('the next page', 'the same page of another block', 'nothing') for trial in (0, 1)]
        cases += [('a log in order', q, way, trial, 'once') for q in (ppb // 2 + 1, ppb - 8, ppb - 2, ppb - 1) for way in ('the next page', 'the same page of another block', 'nothing') for trial in (0, 1)]
        cases += [(kind, q, 'the next page', trial, often) for kind, q in (('a log', 0), ('a log', ppb // 2), ('a log in order', ppb // 2 + 1)) for trial in (0, 1) for often in ('always', 'each time another')]
        for kind, q, way, trial, often in cases:
            f = self.f = p.again(moment)
            now = {a: 1 for a in pages}
            for page in range(ppb // 2) if kind == 'a log in order' else saved:
                assert not p.write(pages[page], whole(pages[page], 2)); now[pages[page]] = 2
            p('nand_read', pages[0], 1, BUF)
            place = [at for at, (data, extra) in f.p.items() if data == whole(pages[q], now[pages[q]])]
            assert len(place) == 1, (kind, q, place)
            block, page = place[0]
            other = {'the next page': f.p.get((block, page + 1)) or f.p[block, page - 1], 'the same page of another block': (whole(pages[q] + 7 * ppb * spp, 9), struct.pack('<4H', 0x48ff | chip << 8, 12, q, 0)),
                     'nothing': (bytes(spp * 512), None)}[way]
            if often != 'once': other = other[0] if often == 'always' else lambda: random.randbytes(spp * 512), other[1]
            gives = f.gives[block, page] = [99 if often != 'once' else 2 if kind == 'a log in order' and q >= ppb - 8 else 1, *other]     # what the end of a block lacks is read twice: the driver's own functions want it as well
            p.w(p.syms['trial_on'], struct.pack('<I', trial))
            steps = len(f.steps)
            for _ in range(20):
                if not p('nand_tidy', 1): break
            if kind == 'a log in order' and gives[0] in (1, 2, 99):            # it is ended when others need its place
                for n in range(6, 22): p.write(pages[0] + n * ppb * spp, whole(pages[0] + n * ppb * spp, 1))
            given, shut, why = gives[0] < (99 if often != 'once' else 1 + (q >= ppb - 8 and kind == 'a log in order' and way == 'nothing')), p('nand_closed'), p.r(p.syms['nand_notes'] + 5, 1)[0]
            f.gives.clear(); p.w(p.syms['trial_on'], bytes(4))
            emptied = [step[1] for step in f.steps[steps:] if step[0] == 2 and (step[1], 0) in moment[3].p and moment[3].p[step[1], 0][1][2:4] == struct.pack('<H', 5)]
            q2 = self.start(WRITES, 1)
            lost = [k for k, a in enumerate(pages) if q2.read(a, spp) != whole(a, now[a])]
            noticed = shut == 1 and why == 13
            ends['%s, %s%s, %s: %s' % (kind, way, ', in a trial' if trial else '', often, 'not read' if not given else 'given up' if noticed else 'the copy is made')] += 1
            right = noticed and not lost and not emptied if often == 'each time another' else not shut and lost == ([q] if often == 'always' else [])
            if given and (way != 'nothing' or trial) and not right: wrong.append((kind, q, way, trial, often, 'closed', shut, why, 'lost', lost[:3], emptied))
            self.p = p
        self.ok('a page for a copy that is another one: %s %s' % (', '.join('%s %d' % (n, k) for n, k in sorted(ends.items())), wrong[:3]), not wrong and all(sum(k for n, k in ends.items() if what in n) > least for what, least in (('given up', 2), ('once: the copy', 20), ('always: the copy', 2))))
        self.p = self.start(); self.rules('asked_for')

    def odd_pages(self):
        """What the boot program and the original system may leave in a block, and what is a page of the disk from then on: the table of a log somewhere in it, and empty pages that do not say which ones they
        are. A copy of such a block has to come to its end, and to hold the same"""
        spp, ppb, wrong, seen = self.spp, self.ppb, [], collections.Counter()
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new(); p = self.p
        chip = random.randrange(self.chips)
        first = sum(p.r32(0x203728 + 20 * z) for z in range(chip)) + p.r32(0x203780) - p.user + 5 * ppb * spp
        pages = [first + page * spp for page in range(ppb)]
        for a in pages: assert not p.write(a, whole(a, 1))
        while p('nand_tidy', 0): pass
        p('store_rests'); self.p = p = self.start(); self.p('store_rests')
        moment = p.moment()
        for q in sorted({1, 3, ppb // 2, ppb - 2, ppb - 1}):
            for way in 'in order', 'here and there':
                for trial in 0, 1:
                    f = self.f = p.again(moment)
                    block, = {b for (b, _), (data, _) in f.p.items() if data == whole(pages[0], 1)}
                    assert f.p[block, ppb - 1][0] == whole(pages[-1], 1)
                    odd = random.randbytes(1024) + b'\xff' * (spp * 512 - 1024)
                    f.p[block, q] = odd, struct.pack('<4H', 0xd8ff | chip << 8, sum(struct.unpack('<512H', odd[:1024])) & 0xffff, 0x3600, 32)
                    for k in range(q + 1, ppb): f.p[block, k] = b'\xff' * (spp * 512), struct.pack('<4H', 0x48ff | chip << 8, 0xffff, 0xf000 | k, 0xffff)
                    now = {a: whole(a, 1) if k < q else f.p[block, k][0] for k, a in enumerate(pages)}
                    for k in range(min(q, ppb // 2)) if way == 'in order' else {0, q // 2, min(q + 2, ppb - 1)} - {q}:
                        assert not p.write(pages[k], whole(pages[k], 2)); now[pages[k]] = whole(pages[k], 2)
                    p.w(p.syms['trial_on'], struct.pack('<I', trial))
                    for _ in range(20):
                        if not p('nand_tidy', 1): break
                    for n in range(6, 22) if (block, 0) in f.p else (): p.write(pages[0] + n * ppb * spp, whole(pages[0] + n * ppb * spp, 1))     # it is ended when others need its place
                    shut, why, copied = p('nand_closed'), p.r(p.syms['nand_notes'] + 5, 1)[0], (block, 0) not in f.p
                    p.w(p.syms['trial_on'], bytes(4))
                    lost = [k for k, a in enumerate(pages) if p.read(a, spp) != now[a]]
                    then = self.start(WRITES, 1)
                    lost += [k for k, a in enumerate(pages) if then.read(a, spp) != now[a]]
                    seen[way + ', copied' * copied] += 1
                    if lost or shut or then('nand_closed'): wrong.append((q, way, trial, 'closed', shut, why, 'lost', lost[:4]))
                    self.p = p
        self.ok('a block with a table in it, and empty pages behind that: %s %s' % (', '.join('%s %d' % k for k in sorted(seen.items())), wrong[:3]), not wrong and sum(k for n, k in seen.items() if 'copied' in n) > 9)
        self.p = self.start(); self.rules('odd_pages')

    def asked_again(self):
        """A page of one of the lists cannot be read once, or twice, and then it can. That is no reason to give up all lists of a chip: nothing is written. If it cannot be read at all they are made anew. And a
        page counts as written if it can be read then, however many of its bits are wrong"""
        spp, wrong, seen = self.spp, [], collections.Counter()
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new(); now = {}
        for a in random.sample(range(self.p.size // spp), 12): now[a * spp] = 1; assert not self.p.write(a * spp, whole(a * spp, 1))
        self.p('store_rests'); self.p = p = self.start(); self.p('store_rests')
        kept = self.f.twin()
        Maker(kept.twin(), syms, boot, self.chips, self.blocks)
        lists = [(chip * CHIP + block, kept.top[chip * CHIP + block]) for chip in range(self.chips) for block in range(5 * (not chip), 64) if (e := kept.p.get((chip * CHIP + block, kept.top.get(chip * CHIP + block, -1)), (0, bytes(8)))[1])[1] >> 4 in (9, 10, 11, 12)
                 and sum(struct.unpack('<512H', kept.p[chip * CHIP + block, kept.top[chip * CHIP + block]][0][:1024])) & 0xffff == e[2] | e[3] << 8]
        for at in lists:
            for often in 1, 8, 16, 10 ** 9:                                 # one asking is up to eight tries
                f = self.f = kept.twin(); f.gives[at] = [often, None, None]
                try: p = self.start(WRITES, 1 if often < 99 else 6)         # what the boot program writes then may be weak pages as well
                except AssertionError as e: wrong.append((at, often, str(e)[:200])); continue
                bad = [a for a in now if p.read(a, spp) != whole(a, 1)]
                steps = len(f.steps)
                seen['%s: %s' % ('%d tries' % often if often < 99 else 'never', 'nothing is written' if not steps else 'made anew')] += 1
                if bad or p.shut or (often < 99) == bool(steps): wrong.append((at, often, 'closed', p.shut, len(bad), 'steps', steps))
        self.ok('a list that cannot be read at once (%d of them): %s %s' % (len(lists), ', '.join('%s %d' % (n, k) for n, k in sorted(seen.items())), wrong[:3]), not wrong and len(lists) >= 2 * self.chips)
        for bits, taken in (31, True), (39, True), (50, False):
            f = self.f = kept.twin(); p = self.start(); a = max(now); done = []
            def refuses(what, block, page):
                if what == 'program' and f.board.moved and not done: done.append((block, page)); f.pale[block, page] = bits, bits
                return False
            f.refuses = refuses
            r = p.write(a, whole(a, 2)); f.refuses = lambda *a: False
            right, shut = p.read(a, spp) == whole(a, 2 if taken else 1), p('nand_closed')
            self.note, self.p = p.record(), p
            p = self.p = self.start(WRITES, 1)                               # it still has them
            then = [t for t in (1, 2) if p.read(a, spp) == whole(a, t)]
            good = (not r) == taken, right, bool(shut) != taken, then == [2] if taken else len(then) == 1, not p.write(a, whole(a, 3)), p.read(a, spp) == whole(a, 3)
            self.ok('a page with %d wrong bits right after it was written: %s, and after the next start its place has the %s contents %s' % (bits, 'taken' if not r else 'refused', {(1,): 'old', (2,): 'new'}.get(tuple(then), 'WRONG'),
                    '' if all(good) else (good, 'closed', shut, p.shut, done)), all(good))
        self.rules('asked_again')

    def changed_later(self):
        """A trial with notes. Each page of a copy was right when it was written, but then one of them is changed by what is written after it. The block that the copy was made from is not emptied"""
        spp, ppb, wrong, seen = self.spp, self.ppb, [], collections.Counter()
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new(); p = self.p
        first = p.r32(0x203780) - p.user + 5 * ppb * spp
        pages = [first + page * spp for page in range(ppb)]
        for a in pages: assert not p.write(a, whole(a, 1))
        while p('nand_tidy', 0): pass
        before = self.f
        merged = lambda s: s[0] == 2 and before.p.get((s[1], 0), (0, bytes(4)))[1][2:4] == struct.pack('<H', 5)      # the old block is emptied
        def run(saved, change):
            """a start with notes, then these pages are saved and the log is ended. change: the step after which a page is changed, which one, and how"""
            f = self.f = before.twin(); steps = 0
            def lies(what, block, page):
                nonlocal steps
                steps += 1
                if change and steps == change[0]:
                    data, extra = f.p[change[1]]
                    if change[2] == 'cannot be read': f.fail.add(change[1])
                    else: f.p[change[1]] = (bytes([data[0] ^ 1]) + data[1:] if change[2] == 'one bit' else data[512:] + data[:512], extra)
            f.lies = lies
            p = self.p = Player(f, syms, boot, folder, self.chips, self.blocks, NOTED)
            assert not p.state, p.state
            for a in saved: p.write(a, whole(a, 2))
            for _ in range(20):
                if not p('nand_tidy', 1): break
            for n in range(6, 22) if not any(merged(s) for s in f.steps) else (): p.write(pages[0] + n * ppb * spp, whole(pages[0] + n * ppb * spp, 1))     # it is ended when others need its place
            f.lies = lambda *_: None
            return p, f.steps
        for saved in [pages[q] for q in range(ppb - 4, ppb - 4 - ppb // 4, -1)], pages[:ppb // 2 + 1]:
            _, steps = run(saved, None)
            last = next(i for i, s in enumerate(steps) if merged(s))
            made = [(i, s) for i, s in enumerate(steps[:last]) if s[0] == 1 and s[3][1] >> 4 == 4 and s[3][2:4] == struct.pack('<H', 5)]
            for how in ('one bit', 'other sectors', 'cannot be read') * 2:
                i, s = random.choice(made[:-1])
                p, went = run(saved, (random.randrange(i + 2, last + 1), (s[1], s[2]), how))
                why = p.r(p.syms['nand_notes'] + 5, 1)[0]
                emptied = [w[1] for w in went if w[0] == 2 and before.p.get((w[1], 0), (0, bytes(4)))[1][1] >> 4 == 4]
                seen['%s, %s: %s' % ('in order' if saved[0] == pages[0] else 'not in order', how, 'the old one stays' if why == 14 and not emptied else 'went on')] += 1
                if why != 14 or emptied: wrong.append((how, s, 'why', why, emptied))
        self.ok('a page of a copy changes while the rest is written: %s %s' % (', '.join('%s %d' % k for k in sorted(seen.items())), wrong[:3]), not wrong)
        self.f = before; self.p = self.start(); self.rules('changed_later')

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

        while clock() < until and count < most and not lost and not bad:
            what, was, before = next_one(), {**now}, p.moment()
            self.f = p.f
            p.f.steps = []
            do(p, what, now, {})
            steps, kind = list(p.f.steps), self.kind(p.f.steps)
            if os.environ.get('KINDS'): print('%.0f s' % (clock() - until), what, kind, seen[kind], runs, flush=True)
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
                    if clock() > until: break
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

    def still(self, there):
        """what a closed storage reads: the right thing; or if one of the lists is at fault, that or nothing, but nothing old or empty either. It may be the reading that finds out
        about the list, if a block was not emptied while one was marked: then the player restarts at once, too"""
        assert self.p('nand_closed') and not self.p('nand_writable'), 'refused, but it goes on'
        got = {at: self.p.read(at, 1) for at in there}
        how = self.p.closing()
        return [('closed %d' % how, at, may, got[at] and struct.unpack('<2I', got[at][:8])) for at, may in there.items()
                if not any(got[at] == stamp(at, t) for t in may) and (got[at] or how == 1)]

    def closed(self, there):
        """Something was refused: nothing is written any more, but all there was before can still be read; or if one of the lists is at fault, at least
        nothing wrong. there: for some sectors, what each may be. What is not right. Then what the system does before it restarts, but not always: it can
        be switched off, too."""
        p, steps = self.p, len(self.f.steps)
        wrong, how = self.still(there), p.closing()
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

    def next_one(self):
        """A recording ends a few pages before the end of a block, and the next one begins with the last pages of that. What there is time for before it has to be enough: no block is copied in the middle"""
        most, spp, ppb = {}, self.spp, self.ppb
        self.new(); p = self.p
        while p('nand_tidy', 1): pass
        begin, moment = p('nand_block', 5 * self.f.per), p.moment()
        for last in range(ppb - 30, ppb - 5):
            for ahead in 2, 4:
                self.f = p.again(moment)
                p('nand_lend', LENT)
                for at in range(begin, begin + last * spp, 6): assert not p.write(at, stamp(at, 1) * min(6, begin + last * spp - at))
                assert not p('nand_lend', 0)
                while (ppb < 512 or p('nand_due')) and p('nand_tidy', 1): pass       # the recorder asks first, the list of the recordings does not
                p('nand_lend', LENT)
                for at in range(begin + (ppb - ahead) * spp, begin + (ppb + 9) * spp, 6):
                    before = self.f.programs
                    assert not p.write(at, stamp(at, 2) * 6)
                    most[last, ahead] = max(most.get((last, ahead), 0), self.f.programs - before)
                assert not p('nand_lend', 0)
                assert all(p.read(at, 1) == stamp(at, 2) for at in range(begin + (ppb - ahead) * spp, begin + (ppb + 9) * spp, 6))
                assert all(p.read(at, 1) == stamp(at, 1) for at in range(begin, begin + min(last, ppb - ahead) * spp, 6))
        far = {k: n for k, n in most.items() if n > (22 if ppb > 16 else 11)}    # with two bits in a cell no list ends on a page that may be weak, Flash.bits(), and one that moves takes 15 pages there
        self.ok('a recording behind another one that ended up to 30 pages before the end of a block: %d pages of the flash for a piece of it at most %s' % (max(most.values()), sorted(far.items())[:4]), not far)
        self.rules('next_one')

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
        while (clock() < until or takes < 2) and takes < most_takes:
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
        ends = {('power_sleep', 1): 'power_off', ('power_leave', 0): 'power_into', ('power_leave', 1): 'power_recovery', ('power_repair', 0): 'power_restart'}
        while (clock() < until or len(seen) < 6) and sum(seen.values()) < most and not wrong:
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
                before = self.f.twin()
                self.f.cut = random.randrange(random.choice((5, 25, 80)))
                try: self.start(); self.f.cut = None; break
                except Off: again += 1
                if self.f.last[4] == 'boot program' and not self.margin(self.f.last[1] // CHIP): self.f = before; again -= 1; break     # see start_again()
            self.f.cut = self.note = None
            seen['cut again'] += again
            def right(p, got, at):
                return self.blind or at in missing or -1 in now[at] or any(got == stamp(at, t) for t in now[at]) or again and self.somewhere(p, at, now[at])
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

    def leaves(self):
        """The last log in the list is in order and has no table. The boot program would write one at the next start, and its driver would take that for the next page of the disk. So after
        every orderly way out it has nothing to write, and the original system finds all in its first start"""
        wrong, ppb, spp = [], self.ppb, self.spp
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        self.new()
        p, chip = self.p, random.randrange(self.chips)
        at = sum(p.r32(0x203728 + 20 * z) for z in range(chip)) + random.randrange(5) * spp * ppb
        for q in range(ppb): assert not p.write(at + q * spp, whole(at + q * spp, 1))
        while p('nand_tidy', 0): pass
        moment, cases = p.moment(), [(k, way) for k in (1, ppb // 2, ppb - 9) for way in (('power_sleep', 1), ('power_leave', 0), ('power_leave', 1), ('power_repair', 0))]
        for pages, way in cases:
            self.f = p.again(moment)
            for q in range(pages): assert not p.write(at + q * spp, whole(at + q * spp, 2))
            p.way_out(*way)
            self.f.boots = []
            m = Maker(self.f, syms, boot, self.chips, self.blocks)
            bad = [q for q in range(ppb) if m.load(at + q * spp, spp) != whole(at + q * spp, 2 if q < pages else 1)]
            if bad or self.f.boots: wrong.append((pages, way, 'wrong pages', bad, 'written by the boot program', self.f.boots))
        self.ok('%d times a log in order is the last one, and another system comes next: it writes nothing, and reads all of it right %s' % (len(cases), wrong[:2]), not wrong)
        self.rules('leaves')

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

    def in_a_row(self, until):
        """A block is written anew, up to the point where the new one takes the place of the old. The power goes away at a step near the end of that, and then again and again while
        the boot program starts, so that this system has no say in between. Up to seven times it must not come to end a log, and it must never make its tables anew beside
        a block with its last pages and the old one: then it writes to an address that it has not set. rules() looks at that"""
        wrong, seen, spp, ppb, per = [], collections.Counter(), self.spp, self.ppb, self.spp * self.ppb
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        while (clock() < until or len(seen) < 4) and not wrong:
            self.new()
            p, now, chip = self.p, {}, random.randrange(self.chips)
            at = sum(p.r32(0x203728 + 20 * z) for z in range(chip)) + random.randrange(5) * per            # where a block of the disk begins
            other, mixed, beside = at + random.randrange(1, 5) * per, random.random() < .3, random.choice(('before', 'after', ''))
            def save(at, turn):
                assert not p.write(at, whole(at, turn)), 'not saved'
                now[at] = [turn]
            def rest():
                for q in order[ready:ready + (4 if mixed else ppb)]:
                    now[at + q * spp] = [1, 2]
                    save(at + q * spp, 2)
                while p('nand_tidy', 0): pass
            for q in range(ppb): save(at + q * spp, 1)
            while p('nand_tidy', 0): pass
            few = lambda: [save(other + q * spp, 1) for q in range(random.randrange(1, 4))]                 # another log in order, which the list names before this one or after it
            if beside == 'before': few()
            order, ready = list(range(ppb)), ppb - 11
            if mixed: random.shuffle(order); ready = max((ppb - 10) // 2 - 2, 0)                             # each page with its table
            for q in order[:ready]: save(at + q * spp, 2)
            if beside == 'after': few()
            moment, before, known = p.moment(), dict(now), len(self.f.steps)
            rest()
            steps = len(self.f.steps) - known
            for cut in random.sample(range(steps), min(steps, 8)):
                if clock() > until and len(seen) > 3: break
                self.f, now = p.again(moment), dict(before)
                self.f.cut, self.f.way = cut, None
                try: rest()
                except Off: pass
                self.f, often = self.f.twin(), 0
                for _ in range(random.randrange(8)):
                    if self.margin(chip) < 2: break                 # half a page of a list can look like a bad block, and nobody can protect this chip then
                    self.f.cut = random.choice((0, 0, 0, 0, 1, 2, 5))
                    try: Maker(self.f, syms, boot, self.chips, self.blocks)
                    except Off: often += 1
                self.f.cut, self.note = None, None
                seen['in any order' if mixed else 'in order'] += 1; seen['starts cut off'] += often; seen['in a row'] = max(seen['in a row'], often)
                try:
                    for mode in random.choice(((READS, WRITES), (WRITES,))):
                        q = self.start(mode, 1)
                        bad = [a for a in now if q.read(a, spp) not in [whole(a, t) for t in now[a]]]
                        if bad: wrong.append(('mode %d' % mode, 'mixed' if mixed else 'in order', beside, 'step %d of %d' % (cut, steps), '%d times' % often, len(bad), bad[:2])); break
                except AssertionError as e: wrong.append((str(e), 'step %d of %d' % (cut, steps), '%d times' % often))
                if wrong or self.astray: break
            if self.astray: break
        self.ok('the power goes away near the end of a block, and again while it starts (%s): all is there %s' % (', '.join('%s %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.rules('in a row')

    def second(self):
        """The second page of a log is one the power went away with, and the block looks like a bad one: written by this system, or by the boot program, which gives a log its table at the start.
        Then the power goes away between two lists that belong together. So the start after that makes all tables anew, and leaves the log out, as if the chip's maker had marked its block. What
        was saved in there comes back, for a system that only reads as well, and wherever the power goes away while it does"""
        wrong, seen, spp, ppb = [], collections.Counter(), self.spp, self.ppb
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        for full, whose in itertools.product((False, True), ('this system', 'the boot program')):
            self.new()
            spare = [chip for chip in range(self.chips) if self.margin(chip) > 1]                          # without a reserve the disk becomes smaller with a block that looks bad
            if not spare: seen['no chip has a block to spare'] += 1; continue
            p, now, chip = self.p, {}, random.choice(spare)
            at = sum(p.r32(PLACES + 20 * z + 8) for z in range(chip)) + random.randrange(5) * spp * ppb
            def save(page, turn):
                assert not p.write(at + page * spp, whole(at + page * spp, turn)), 'not saved'
                now[at + page * spp] = [turn]
            if full:                                                # the log's block has all of its pages already, or none at all
                for page in range(ppb): save(page, 1)
            while p('nand_tidy', 0): pass
            save(0, 2)
            if whose == 'this system':
                self.f.cut, self.f.way = 0, ('half', 0)
                try: p.write(at + spp, whole(at + spp, 2))
                except Off: now.get(at + spp, []).append(2)         # was not saved: the old one or the new one
            else:
                self.f = self.f.twin(); self.f.cut, self.f.way = 0, ('half', 0)
                try: Maker(self.f, syms, boot, self.chips, self.blocks)
                except Off: pass
            kind, last, page, *_ = self.f.last
            self.f = self.f.twin(); self.f.cut = None
            if kind != 'program' or page != 1: seen['another step'] += 1; continue
            old, extra = self.f.p[last, 1]
            self.f.p[last, 1] = old, bytes([0x2f]) + extra[1:]      # what it says now is chance
            for cut in 0, 1, 2:                                     # with the first list, or the second, or already with the table
                f = self.f.twin(); f.cut, f.way = cut, ('after', 0)
                try: Maker(f, syms, boot, self.chips, self.blocks)
                except Off: pass
                f = f.twin(); f.cut = f.way = None
                g = f.twin(); Maker(g, syms, boot, self.chips, self.blocks)
                lost = g.p.get((last, 0)) and not any(b == last for b in self.named(g))
                seen['%s, %s: %s' % (whose, 'a whole block' if full else 'nothing in the block', 'the boot program leaves it out' if lost else 'it is still there')] += 1
                for mode in READS, WRITES:
                    keep, self.f, self.note = self.f, f.twin(), None
                    q = self.start(mode, 1)
                    bad = [a for a in now if q.read(a, spp) not in [whole(a, t) for t in now[a]]]
                    if bad: wrong.append((whose, 'full' if full else 'empty', 'cut %d' % cut, 'mode %d' % mode, len(bad), bad[:2]))
                    own, self.f = len(self.f.steps), keep
                for again in random.sample(range(own), min(own, 6)) if lost else ():
                    keep, self.f = self.f, f.twin(); self.f.cut, self.f.way = again, None
                    try: self.start(WRITES, 1)
                    except Off: pass
                    self.f = self.f.twin(); self.f.cut, self.note = None, None
                    q = self.start(WRITES, 1)
                    bad = [a for a in now if q.read(a, spp) not in [whole(a, t) for t in now[a]]]
                    if bad: wrong.append((whose, 'full' if full else 'empty', 'cut %d' % cut, 'and step %d of %d' % (again, own), len(bad), bad[:2]))
                    self.f = keep
                for how, again in [(how, again) for how in ('refused', 'refused with a weak battery') for again in random.sample(range(own), min(own, 3))] + [('a weak battery', 0)] if lost else ():
                    keep, self.f, self.dead = self.f, f.twin(), {}          # that start is not finished, and the next one may not be either: what is read has to be right all the same
                    dead, done = self.dead, len(self.f.steps)
                    def refuses(what, block, page):
                        if what == 'program' and self.f.board.moved and not dead and len(self.f.steps) - done >= again and (block, 0) not in self.locked:
                            dead[block] = page, True
                            if 'weak' in how: self.f.battery = 700
                        return block in dead and what == 'program' and page >= dead[block][0]
                    if how == 'a weak battery': self.f.battery = 700
                    else: self.f.refuses, self.f.dying = refuses, dead
                    for more in range(9):
                        q = Player(self.f, syms, boot, folder, self.chips, self.blocks, WRITES, q.record() if more else None)
                        if q.state < 40: break
                    bad = [a for a in now if q.read(a, spp) not in [whole(a, t) for t in now[a]]]
                    if bad: wrong.append((whose, 'full' if full else 'empty', 'cut %d' % cut, '%s, step %d of %d' % (how, again, own), len(bad), bad[:2]))
                    self.f, self.dead = keep, {}
        self.ok('a log that looks like a bad block (%s): what is in it comes back %s' % (', '.join('%s: %d' % k for k in sorted(seen.items())), wrong[:3]), not wrong)
        self.ok('and the boot program has left some of them out', sum(n for k, n in seen.items() if 'leaves it out' in k) >= 3 or seen['no chip has a block to spare'])
        self.rules('a second page')
        self.more_than_fit()

    def more_than_fit(self, many=5):
        """Five of them in one chip, which takes ten cuts in a row, each at the right moment. There is room for four in memory, before the start writes a list: what is left over must not be emptied"""
        self.new()
        chips = [chip for chip in range(self.chips) if self.margin(chip) >= many]
        if not chips: return
        p, spp, ppb, now, chip = self.p, self.spp, self.ppb, {}, random.choice(chips)
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        first = sum(p.r32(PLACES + 20 * z + 8) for z in range(chip)) + spp * ppb
        for turn in 1, 2:
            for piece in range(many):
                at = first + piece * spp * ppb
                for page in range(ppb) if turn == 1 else (3,):
                    assert not p.write(at + page * spp, whole(at + page * spp, turn)), 'not saved'
                    now[at + page * spp] = turn
            while p('nand_tidy', 0): pass
        logs, marked = [], None
        p.call(0x115ae6 + MOVED, chip)
        logs = [chip * CHIP + b for n, b, last, _ in zip(*[iter(p.r16(LOGS, 56))] * 4) if n != 0xffff]
        for cut in range(12):                                       # the first page of the next log, then the mark in the list
            f = self.f.twin(); f.cut, f.way = cut, ('after', 0)
            q = Player(f, syms, boot, folder, self.chips, self.blocks, WRITES, None)
            f.cut = cut
            try: q.write(first + many * spp * ppb, whole(first + many * spp * ppb, 1))
            except Off:
                what, block, page, *_ = f.last
                if what == 'program' and page & 1 and f.p[block, page][1][1] >> 4 == 12: marked = f.twin(); break
        if not marked or len(logs) != many: return self.ok('a list that is marked, and %d logs (%d)' % (many, len(logs)), False)
        for block in logs: marked.p[block, 1] = random.randbytes(spp * 512), b'\xff\x2f' + random.randbytes(6); marked.top[block] = 1; marked.fail.add((block, 1))
        for block in logs: marked.p[block, 1] = marked.p[block, 1][0], b'\x2f' + marked.p[block, 1][1][1:]
        marked.cut = marked.way = None
        Maker(marked, syms, boot, self.chips, self.blocks)
        out, note = [], None
        for turn in range(6):
            q = Player(marked, syms, boot, folder, self.chips, self.blocks, WRITES, note)
            reads = sum(q.read(a, spp) == whole(a, t) for a, t in now.items())
            out.append((q.state, q('nand_closed'), len(now) - reads))
            note = q.record() if q.state >= 40 else None
        kept = sum((block, 0) in marked.p for block in logs)
        self.ok('five of them in one chip (state, closed, pages that cannot be read, for each start: %s): of the one that found no room nothing is emptied' % out[:3], out[-1][2] <= 1 and (not out[-1][2] or kept))

    def named(self, f):
        """all blocks that a table names, in a storage that the boot program has just been through"""
        out = set()
        m = Maker(f, syms, boot, self.chips, self.blocks)
        for chip in range(self.chips):
            m.call(0x115ae6, chip)
            logs = m.r16(LOGS, 144)
            out |= {chip * CHIP + logs[4 * i + 1] for i in range(14) if logs[4 * i] != 0xffff}
            for part in range(m.r16(PLACES + 20 * chip, 8)[7] & 255):
                at = 0x203790 + 12 * m.call(0x115914, chip, part)
                out |= {chip * CHIP + block for block in m.r16(m.r32(at + 8), 256) if block != 0xffff}
        return out

    def nearly(self, until, cuts=4):
        """The original system leaves a log nearly full. With its last page, or with all but that, the boot program ends it at the start: it empties the old block, but the map in the flash goes on
        naming that one, and nothing names the new one. Then this system has to change nothing at all, on no chip, and to say why; and what is still anywhere in the chips can be read. The same with the
        pages of that log in any order, and if the original system has written to the same piece of the disk again. Any other goes on as it is, after a cut at any step of the first start, too,
        or if a block refuses something meanwhile"""
        wrong, ended, seen, ppb, spp = [], collections.Counter(), set(), self.ppb, self.spp
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        def check(left, name, there, unknown=()):
            """starts from here on that only read, and those that write, whole or cut off. unknown: what only a computer finds. 1 = the boot program has lost something"""
            def look(p, what):
                bad = [a for a in there if a not in unknown and p.read(a, spp) != whole(a, there[a])] if not self.blind else []
                if bad or self.f.wrong: wrong.append((name, what, '%d of %d pages' % (len(bad), len(there)), bad[:1], self.f.wrong[:2]))
            left.wrong = []
            for mode, memory in (READS, None), (WRITES, bytes(0x8000)), (WRITES, None):
                self.f = left.twin()
                self.f.memory = memory                              # with zeros there the boot program puts a part of the map behind the directory, and takes it for that at the next start
                p = self.start(mode, 1)
                look(p, 'mode %d' % mode)
                self.f.memory = None
                if p.shut: self.left_alone(p, wrong); look(self.start(WRITES, 1), 'one more start')
            if p.shut: return 1
            if not self.settled(): wrong.append((name, 'the next start does not find its lists'))
            steps = self.f.steps
            for cut in random.sample(range(len(steps)), min(cuts, len(steps))) + list(range(len(steps)))[:cuts // 2]:
                self.f = left.twin()
                self.f.cut, self.f.later, self.f.memory = cut, True, random.choice((None, bytes(0x8000)))
                try: self.start(WRITES, 1)
                except Off: pass
                self.f.cut = self.f.memory = None
                if random.random() < .5: self.start(READS, 1)
                look(self.start(WRITES, 1), 'cut off at step %d of %d' % (cut, len(steps)))
                ended['cut off'] += 1
            for what, block, page, _ in random.sample(steps, min(cuts, len(steps))):
                self.f = left.twin()
                self.f.refuses, self.weak = (lambda w, b, q: w == ('program', 'erase')[what - 1] and b == block and q >= page and self.f.board.moved), {block}   # what the boot program loses that way
                for more in range(2): p = self.start(WRITES, 1)                                                                                         # by itself, nobody can bring back
                look(p, 'block %d refuses step %d from page %d on' % (block, what, page))
                self.weak = ()
                ended['a dead block'] += 1
            return 0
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
        kinds = list(itertools.product((True, False), (ppb - 7, ppb - 3, ppb - 2, ppb - 1, ppb), (True, False), (True, False)))
        random.shuffle(kinds)
        kinds.insert(0, kinds.pop(next(i for i, k in enumerate(kinds) if k[0] and k[1] == ppb - 1 and k[3])))     # this one it loses
        for nth, kind in enumerate(kinds):
            ordered, pages, old, last = kind
            if clock() > until and len(seen) > 1: break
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
            after, lost = self.f, check(left, name, there)
            seen.add(lost)
            ended['page %d%s: %s' % (pages - 1, '' if ordered else ', not in order', 'lost' if lost else 'goes on')] += 1
            if not lost or not ordered: continue
            if self.damaged(chip, after): ended['a list damaged as well'] += 1; kinds.append(kind); continue    # it makes the tables anew then, and takes the pages of such a block as they lie
            log = next(b for (b, q), (data, extra) in after.p.items() if q == 1 and data[:8] == stamp(at + spp, 2)[:8])
            for how in 'its table', 'a page', 'no table':
                if not check(mixed(after, log, how), name + ', then in any order, at the end ' + how, there): wrong.append((name, how, 'not found'))
                ended['any order, at the end ' + how] += 1
            gone = after.twin()                                     # its first page says nothing any more, or even what a bad block says
            gone.p[log, 0] = random.randbytes(spp * 512), random.choice((bytes(1), bytes([random.randrange(255)]))) + random.randbytes(7); gone.fail.add((log, 0))
            if not check(gone, name + ', and its first page cannot be read', there, {at}): wrong.append((name, 'without its first page', 'not found'))
            ended['without its first page'] += 1
            self.f, before = after, turn                            # before anybody notices, that system writes there again: a new log, for a block with nothing but a mark
            if random.random() < .5: m = Maker(self.f, syms, boot, self.chips, self.blocks)
            for page in random.sample(range(ppb), random.choice((1, 2, ppb // 2))): turn += 1; save(page, turn)
            m.leave()
            there = {a: t for a, t in now.items() if self.somewhere(m, a, [t])}
            if not check(after, name + ', then written to again', there, {a for a in there if there[a] <= before and a // self.f.per == at // self.f.per}): wrong.append((name, 'written to again', 'not found'))
            ended['written to again'] += 1
        self.ok('logs that the original system leaves nearly full (%s): if the boot program loses one, nothing is changed any more, else it all goes on %s' %
                ('; '.join('%s: %d' % k for k in sorted(ended.items())), wrong[:3]), len(seen) > 1 and not wrong)
        self.rules('nearly')

    def before_us(self, until):
        """The original system alone, and the power goes away while it saves or in a start of the boot program, up to three times in a row. There are logs that are full or nearly, and others with one page or a few in
        any order, also in pieces of the disk that nothing was ever written to: if the block that says so is gone, the next start takes the log for the piece itself, and then each page of it reads as another one.
        Then this system comes. What the original driver can read, this one reads as well. As long as a page that is anywhere in the chips cannot be read, nothing is written; and what it does write to keeps every page"""
        wrong, seen, rounds, ppb, spp, per = [], collections.Counter(), 0, self.ppb, self.spp, self.ppb * self.spp
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        def steps():
            """how many has the next start of the boot program?"""
            f, state = self.f.twin(), random.getstate()
            f.cut = None; before = len(f.boots) + len(f.ends)
            try: Maker(f, syms, boot, self.chips, self.blocks)
            finally: random.setstate(state)
            return len(f.boots) + len(f.ends) - before
        while (clock() < until or rounds < 6) and not wrong:
            rounds += 1; self.fresh()
            now, turn, m = {}, 1, Maker(self.f, syms, boot, self.chips, self.blocks)
            chip = random.randrange(self.chips)
            size = [m.r32(PLACES + 20 * c + 8) for c in range(chip + 1)]
            first = sum(size[:chip]) + m.r32(0x203780) - m.user                       # where the pieces of this chip begin
            pieces = random.sample(range(2, size[chip] // per - 16), random.choice((2, 3, 5)))
            def save(piece, page):
                nonlocal turn
                a = first + (piece * ppb + page) * spp; turn += 1
                now[a] = now.get(a, [])[-1:] + [turn]
                m.save(a, whole(a, turn)); now[a] = [turn]
            for piece in random.sample(pieces, random.choice((0, 0, 1))):             # one that was there before
                for page in range(ppb): save(piece, page)
                m.leave(); m = Maker(self.f, syms, boot, self.chips, self.blocks)
            full, small = pieces[0], []
            for piece in pieces[1:]:
                pages = random.sample(range(ppb), random.choice((1, 1, 2, 3, 5)))
                small.append([(piece, page) for page in (sorted(pages) if random.random() < .5 else range(len(pages)) if random.random() < .3 else pages)])
            much, order = random.choice((ppb // 2, ppb - 4, ppb - 2, *[ppb - 1] * 5, ppb)), list(range(ppb))
            if random.random() < .15: random.shuffle(order)
            at = random.choice((0, 9, 9, 9))                                          # the boot program ends the last one in the list, if it is full or nearly
            todo = small[:at] + [[(full, page) for page in order[:much]]] + small[at:]
            story = ['%d logs, one with %d pages' % (len(todo), much)]
            try:
                for i, some in enumerate(todo):
                    if i == len(todo) - 1 and random.random() < .2: self.f.cut = random.randrange(3 * len(some))
                    for piece, page in some: save(piece, page)
                    if random.random() < .7: m.leave()
                m.leave(); self.f.cut = None
            except Off: story.append('the power goes away while it saves')
            except SystemExit: seen['the maker\'s driver crashes'] += 1; continue
            for more in range(random.choice((1, 2, 2, 3))):
                self.f = self.f.twin(); self.f.cut = self.f.way = None
                try:
                    count = steps()
                    cut = self.f.cut = random.randrange(count) if count and random.random() < (.4 if more else .9) else None
                    Maker(self.f, syms, boot, self.chips, self.blocks); story.append('a whole start')
                except Off: story.append('step %d of %d' % (cut, count))
                except (SystemExit, AssertionError, Stuck): story = None; break
            self.f = self.f.twin(); self.f.cut = self.f.way = None
            if not story: seen['the maker\'s start crashes'] += 1; continue
            left = self.f
            try:
                self.f = left.twin(); m = Maker(self.f, syms, boot, self.chips, self.blocks)
                if [m.r32(PLACES + 20 * c + 8) for c in range(chip + 1)] != size: seen['the disk is smaller'] += 1; continue
                there = {a: t for a, t in now.items() if self.somewhere(m, a, t)}
                theirs = {a for a, t in now.items() if m.load(a, spp) in [whole(a, k) for k in t]}
            except (SystemExit, AssertionError, Stuck): seen['the maker\'s start crashes'] += 1; continue
            for mode in READS, WRITES:
                self.f, self.size = left.twin(), 0
                try: p = self.start(mode, 1)
                except (AssertionError, SystemExit) as e: wrong.append((str(e)[:300], story)); break
                reads = {a for a in there if p.read(a, spp) in [whole(a, k) for k in there[a]]}
                gone = [a for a in there if a not in reads and not self.broken(p, a)]
                if mode == WRITES: seen['closed' if p.shut else 'goes on'] += 1; seen['something is missing'] += bool(gone)
                if gone and mode == WRITES and not p.shut: wrong.append(('IT WRITES, and %d of %d pages are missing' % (len(gone), len(there)), gone[:2], story))
                if theirs - reads and not self.blind: wrong.append(('the original driver reads %d pages that this one does not' % len(theirs - reads), 'mode %d' % mode, story))
                if self.f.wrong: wrong.append((self.f.wrong[:2], story))
            if wrong or p.shut: continue
            own = len(self.f.steps); self.f, self.size = left.twin(), 0                # and the power goes away in its first start as well
            if not own or not self.margin(chip): continue
            self.f.cut, self.f.later = cut, _ = random.randrange(own), True
            try: self.start(WRITES, 1)
            except Off: story.append('and step %d of %d of the first start of this system' % (cut, own))
            except AssertionError as e: wrong.append((str(e)[:300], story)); continue
            self.f.cut = None; self.f = self.f.twin()
            try: p = self.start(WRITES, 1)
            except AssertionError as e: wrong.append((str(e)[:300], story)); continue
            gone = [a for a in there if p.read(a, spp) not in [whole(a, k) for k in there[a]] and not self.broken(p, a)]
            seen['once more in the first start'] += 1
            # Before this system has ended a log that is full, the boot program may do that, the way it does: all of it is still in the chips then, and nothing is written any more
            if p.shut and self.f.foreign: seen['the boot program ends a full log first'] += 1; gone = [a for a in gone if not self.in_chips(a, there[a])]
            elif p.shut: wrong.append(('closed for its own work: %d' % p('nand_closed'), story))
            if gone: wrong.append(('%d of %d pages are missing' % (len(gone), len(there)), gone[:2], story))
        self.ok('the power goes away with the original system alone, up to three times in a row (%s): what this system writes to is in order, and all of it can be read %s' %
                (', '.join('%s: %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.rules('before us')

    def left_alone(self, p, wrong):
        """a storage that is not in order: whatever is asked for, nothing goes into the flash"""
        at = random.randrange(p.size - 64)
        steps, asked = len(self.f.steps), []
        asked.append(('a save', p.write(at, bytes(512 * random.choice((1, self.spp, 64))))))
        if p('nand_writable') or asked[0][1] != -1: wrong.append(('it says that it saves', asked))
        for name, *args in random.sample((('nand_tidy', 1), ('nand_tidy', 0), ('nand_flush',), ('nand_leave',), ('nand_due',)), 3): p(name, *args)
        p.way_out(random.choice(('power_sleep', 'power_leave', 'power_into')))
        if len(self.f.steps) != steps: wrong.append(('it is closed, and %d steps went into the flash' % (len(self.f.steps) - steps), asked))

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
        while (clock() < until or len(hows) < 11) and not wrong:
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
                self.f = before.twin()
                last = self.f.top[at[0]] == at[1]                   # each table is read back: nothing comes behind one that is not there, and it does not go away later
                how = random.choice(('cannot be read', 'other numbers', 'other extra bytes') + ('nothing',) * (last and mode is not None))
                hows[how, mode] += 1
                (data, extra), table = self.f.p[at], bytearray(self.f.p[at][0])
                if how == 'nothing': del self.f.p[at]; self.f.top[at[0]] -= 1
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
        while (clock() < until or sum(kinds.values()) < 8) and not wrong:
            self.new()
            now, behind = {}, []
            for turn in range(random.choice((1, 5, 20))):
                pieces = [self.some()]
                if random.random() < .5:                            # a log in order: the next start writes a table for it, and the page of the disk that belongs there is in the old block
                    first, n = self.p('nand_block', pieces[0][0]), random.randrange(2, 9)
                    pieces = [(first + k * self.spp, self.spp) for k in [*range(self.ppb * (random.random() < .5)), *range(n)]]
                    behind.append(first + n * self.spp + random.randrange(self.spp))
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
            kind = random.choice(sorted({k for _, _, k in pages}))
            (first, block, kind), dead = random.choice([p for p in pages if p[2] == kind]), random.random() < .5
            kinds[kind] += 1
            name = 'page %d of kind %d into block %d%s: ' % (first, kind, block, ', which is dead' * dead)
            some = random.sample(sorted(now), len(now))
            some = [a for a in some if self.place(self.p, a)[0] == block // CHIP][:200] + [a for a in behind if a in now] + some[:50]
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

    def old_note(self):
        """This system has been here before, and the block of a list has died: the directory of each chip still says so, see at_once() in nand.c. Who has written since is another question"""
        f = self.f
        for chip in range(self.chips):
            at = next(b for b in range(chip * CHIP + 5 * (not chip), chip * CHIP + 64 + self.blocks // 256) if f.p.get((b, 0), (0, bytes(8)))[1][1] >> 4 == 9)
            top = f.top[at]
            assert top + 2 < self.ppb
            f.p[at, top + 1] = b'\xff' * (self.spp * 512), struct.pack('<4H', 0x48ff | chip << 8, 0x7007, 0, 0x7fff)
            f.p[at, top + 2] = f.p[at, top]
            f.top[at] = top + 2

    def taken(self, until):
        """The original system alone for some days. It can leave logs nearly full, its boot program loses some of them, and it goes on with tables that are wrong by then: one block for two pieces of the disk,
        or a page in any block, over what is there. Then comes this system. If the storage is not in order it changes nothing, and says why. Else the power may go away in its first start; everything is
        written to, and nothing of it may be lost after the next start, nor after one for which the boot program had to make all tables anew by what the blocks say. The original system reads the same"""
        wrong, seen, runs, ppb, spp = [], collections.Counter(), 0, self.ppb, self.spp
        whole = lambda at, turn: b''.join(stamp(at + k, turn) for k in range(spp))
        other_system = lambda: Maker(self.f, syms, boot, self.chips, self.blocks)
        while (clock() < until or runs < 5) and not wrong:
            self.fresh()
            if runs % 2: self.old_note()
            m, chip, now, turn = other_system(), random.randrange(self.chips), {}, 0
            first = sum(m.r32(PLACES + 20 * c + 8) for c in range(chip)) + m.r32(0x203780) - m.user
            pieces, others = ([first + k * self.f.per for k in random.sample(range(*where), n)] for where, n in (((9, 200), 5), ((200, 260), 16)))
            most = random.choice(((ppb, ppb - 1, ppb - 1, ppb - 1, ppb - 2, ppb // 2, 3), (ppb - 3, ppb - 5, ppb - 8, ppb // 2, 3), (ppb // 2, 9, 3)))      # with some of the first it loses one
            def save(at, turn): m.save(at, whole(at, turn)); now[at] = turn
            try:
                for _ in range(random.randrange(3, 9)):
                    for at in random.choices(pieces, k=random.randrange(1, 3)):
                        turn, end = turn + 1, random.choice(most)
                        for page in range(end) if random.random() < .7 else random.sample(range(ppb), end): save(at + page * spp, turn)
                    if random.random() < .3:
                        for at in random.sample(others, random.choice((3, 16))): save(at + 3 * spp, turn)
                    if random.random() < .2: self.f.cut, self.f.later = random.randrange(1, 40), False
                    try: m.leave()
                    except Off: pass
                    self.f.cut = None
                    m = other_system()
                there, left = [at for at in now if m.load(at, 1) == stamp(at, now[at])], self.f
                # In the next start its boot program writes over some pages by itself. With tables like these it can wait for ever, or not, as chance has it: what was in memory before
                left.memory = random.choice((bytes(0x8000), random.randbytes(0x8000)))
                self.f = left.twin(); m = other_system()
                there = {at: stamp(at, now[at]) for at in there if self.somewhere(m, at, [now[at]])}
            except (SystemExit, Stuck): seen['it could not start any more'] += 1; continue
            if any(left.p[b, 0][1] != bytes(8) for b in self.bad): continue     # it has written into a block that was bad from the start
            runs, left.before = runs + 1, {pair for c in range(self.chips) for pair in left.pairs(c * CHIP)}
            def look(read, pages, what):
                bad = [at for at in pages if pages[at] is not None and read(at, 1) != pages[at]]
                if bad: wrong.append(('%d of %d pages' % (len(bad), len(pages)), what, bad[0], self.place(self.p, bad[0])))
            def as_before(what):
                """it has room for four lost logs, and cannot know the directory if a part of the map has gone behind that"""
                if not self.blind and not all(self.p.r(syms['patch'], 40)[::10]): look(self.p.read, there, what)
            self.f = left.twin(); self.p = self.start(READS, 1)
            as_before('a start that only reads')
            self.f = done = left.twin()
            p = here = self.p = self.start(WRITES, 1)
            if p.shut:
                seen['closed for %d' % p('nand_closed')] += 1
                as_before('its first start, closed')
                self.left_alone(p, wrong)
                self.p = self.start(WRITES, 1)
                as_before('one more start, closed')
                continue
            seen['goes on'] += 1
            look(p.read, there, 'its first start')
            for cut in random.sample(range(len(done.steps)), min(3, len(done.steps))):
                self.f = left.twin(); self.f.cut, self.f.later = cut, True
                try: self.start(WRITES, 1)
                except Off: pass
                self.f.cut = None
                seen['cut off' + ', and all tables made anew' * (not self.settled())] += 1
                self.p = self.start(WRITES, 1)
                look(self.p.read, there, 'cut off at step %d of %d' % (cut, len(done.steps)))
            self.f, self.p = done, here
            now, self.f.memory = {at: p.read(at, 1) for at in now}, None
            for at in random.sample(pieces, 5) + others[:4]:
                turn += 1
                for page in random.choice((range(3), range(ppb), random.sample(range(ppb), 5))):
                    if p.write(at + page * spp, whole(at + page * spp, turn)): wrong.append(('not written', at, p('nand_closed')))
                    now[at + page * spp] = stamp(at + page * spp, turn)
            for what in 'its own saves', 'the next start', 'new tables':
                if what != 'its own saves':
                    p('store_rests')
                    if what == 'new tables': self.not_finished(chip)
                    p = self.p = self.start(WRITES, 1)
                look(p.read, now, what)
            p('store_rests'); self.f = self.f.twin()
            look(other_system().load, now, 'the original system again')
        self.ok('the original system alone, and then this one (%s): a storage that is not in order stays as it is, and in any other nothing is lost %s' % (', '.join('%s: %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.new()

    def not_finished(self, chip):
        """a mark in the list of this chip that the power went away with: the boot program makes all of its tables anew"""
        for block, page in [(b, q) for b, q in self.f.top.items() if b // CHIP == chip and (b, q) in self.f.p and self.f.p[b, q][1][1] >> 4 == 12]:
            at = block, min(page + 1, self.ppb - 1)
            self.f.p[at] = random.randbytes(self.spp * 512), self.f.p[block, page][1]
            self.f.fail.add(at); self.f.top[block] = at[1]

    def unread(self, until):
        """The last page of one of the lists was right when it was written, and cannot be read any more while songs are copied, or when the player is switched off, or the power goes away. What is
        in memory then is no list: nothing may be written or emptied by it. The next starts put it right, and all songs are there"""
        wrong, seen, spp, ppb = [], collections.Counter(), self.spp, self.ppb
        if self.chips == 1: return                                  # its list is in memory all the time
        while (clock() < until or sum(seen.values()) < 8) and not wrong:
            self.new()
            now, turn = {}, 0
            def song(at, pages):
                nonlocal turn
                turn += 1
                for a in range(at, at + pages * spp, spp):
                    done = self.p.write(a, b''.join(stamp(a + k, turn) for k in range(spp))) == 0
                    now[a] = {turn} if done else {turn} | now.get(a, {0})
                    if not done: return False
                return True
            places = [random.randrange(self.p.size // spp - 3 * ppb) * spp for _ in range(4)]
            for at in places: song(at, 2 * ppb)
            self.p('store_rests'); self.p = self.start()
            for at in places: song(at, random.randrange(ppb))
            kind, how = random.choice((11, 12, 12, 12)), random.choice(('copying', 'switched off', 'switched off', 'the power went away'))
            memory, chip = self.p.r(0x203000, 0x2000), random.choice([c for c in range(self.chips) if c != self.p.r(0x203690, 1)[0] & 7])    # not the one whose list is in memory
            place = self.p.r16(PLACES + 20 * chip, 8)
            block, page = place[2:4] if kind == 12 else self.p.r16(0x203790 + 12 * self.p.call(0x115914 + MOVED, chip, random.randrange(place[7] & 255)) + 4, 2)
            self.p.w(0x203000, memory)
            self.f.hard[chip * CHIP + block, page] = {0: None}
            if how == 'switched off': self.p('nand_leave')
            elif how == 'copying':
                for _ in range(12):
                    if not song(random.choice(places) + random.randrange(ppb) * spp, random.choice((1, 4, ppb))): break
                if self.p('nand_closed'): self.note = self.p.aside()
                else: self.p('store_rests')
            for more in range(6):                                   # as there
                note, self.note = self.note, None
                p = self.p = Player(self.f, syms, boot, folder, self.chips, self.blocks, WRITES, note)
                if p.state < 40: break
                self.note = p.record()
            self.note = None
            seen['%s, %s' % ('a part of the map' if kind == 11 else 'the list of logs', how)] += 1
            bad = [at for at in now if 0 not in now[at] and not any(p.read(at, 1) == stamp(at, t) for t in now[at])]
            if p.state or not p('nand_writable') or bad: wrong.append((kind, how, 'state %d' % p.state, '%d of %d pages' % (len(bad), len(now)), bad[:1], (chip, block, page)))
        self.ok('a list that cannot be read any more (%s): all songs are there after the next starts, and it writes again %s' % (', '.join('%s: %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.new()

    def in_flash(self, p, at):
        """chip, piece of the disk and page of a sector; where the driver reads it; the page with this part of the map, and the block that it names"""
        chip, piece, page, _ = self.place(p, at)
        p.read(at, 1)
        data, memory = divmod(p.page, self.ppb), p.r(0x203000, 0x2000)    # the chip was told this one last
        part = 0x203790 + 12 * p.call(0x115914 + MOVED, chip, piece >> 8)
        block, last = p.r16(part + 4, 2)
        named, = p.r16(p.r32(part + 8) + 2 * (piece & 255), 1)
        p.w(0x203000, memory)
        return (chip, piece, page), data, (chip * CHIP + block, last), chip * CHIP + named

    def look_again(self):
        """what the driver has of its tables in memory is gone, as when it has needed others meanwhile: it reads them from the flash again"""
        self.p.w(0x203690, bytes([self.p.r(0x203690, 1)[0] | 7]))
        for at in (0x203689, *range(0x203791, 0x2037b5, 12)): self.p.w(at, b'\xff')

    def errors(self, until):
        """What cannot be read is an error of that request, and no more: a map that names a block that does not exist, a part of it that cannot be read, a page of the disk that cannot be read; before the start,
        or only later. All the rest can be read, and saved, and the player never starts anew for it. If something cannot be saved because of it, one new start is right. But if the same happens again after that,
        it did not help: then it stays closed, and never asks again, also after it was switched off"""
        kinds = 'a block that does not exist', 'a part of the map', 'a page of the disk'
        wrong, seen, spp, ppb = [], collections.Counter(), self.spp, self.ppb
        def one(kind, early, mode):
            nonlocal wrong
            name = '%s, %s, %s' % (kind, 'before the start' if early else 'later', 'only read' if mode == READS else 'and written')
            self.new()
            now, turn, asked = {}, 0, 0
            def save(at, n):
                nonlocal turn
                turn += 1
                done = self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                if done: now.update({at + k: turn for k in range(n)})
                return done
            def right(at): return self.p.read(at, 1) == stamp(at, now[at])
            odd = (self.p.r32(0x203780) - self.p.user) % spp        # with this one a page begins
            for _ in range(5):
                begin = random.randrange(self.p.size // spp - 4 * ppb)
                for page in range(begin, begin + random.randrange(2 * ppb, 3 * ppb)): save(odd + page * spp, spp)
            self.p('store_rests'); self.p = self.start()
            for at in random.sample(sorted(now), len(now)):         # one that is read from the block the map names, and not from a log
                mine, data, page, named = self.in_flash(self.p, at)
                if data[0] == named: break
            at -= (at - odd) % spp
            gone = sorted(random.sample(range(max(spp // 2, 1)), random.choice((1, 1, 2, max(spp // 2, 1))) if spp > 3 else 1))   # these KB of the page
            lost = [at + k for k in range(spp) if k // 2 in gone]
            def spoil():
                if kind == kinds[1]: self.f.hard[page] = {0: None}; return
                if kind == kinds[2]: self.f.hard[data] = {k: None for k in gone}; return
                old, extra = self.f.p[page]
                to = bytearray(old); struct.pack_into('<H', to, 2 * (mine[1] & 255), random.choice((self.blocks, self.blocks + 77, 0x3fff, 0xfffe, 0xffff)))
                self.f.p[page] = bytes(to), extra[:2] + struct.pack('<H', sum(struct.unpack('<512H', to[:1024])) & 0xffff) + extra[4:]
            def far(a):                                             # it needs nothing of what is damaged
                chip, piece, its = self.place(self.p, a)[:3]
                return (chip, piece, its) != mine if kind == kinds[2] else (chip, piece >> 8 * (kind == kinds[1])) != (mine[0], mine[1] >> 8 * (kind == kinds[1]))
            others = [a for a in random.sample(sorted(now), min(len(now), 80)) if far(a)]
            def look(when, there=False):
                """that one is not there, or there again; all others are, and nothing goes into the flash; nor is a new start asked for. Of a page only what is lost is missing"""
                steps, was = len(self.f.steps), self.p('nand_closed')
                for _ in range(3):
                    if kind != kinds[2]:
                        if (self.p.read(at, 1) is not None and right(at)) != there: wrong.append((name, when, 'can it be read? %s' % (not there)))
                    else:
                        for a in range(at, at + spp):
                            got = self.p.read(a, 1)
                            if got != (None if a in lost and not there else stamp(a, now[a])): wrong.append((name, when, 'sector %d of the page, lost are %s' % (a - at, gone), 'an error' if got is None else 'something else')); break
                    bad = [a for a in others if not right(a)]
                    if bad: wrong.append((name, when, '%d of %d others cannot be read' % (len(bad), len(others)), bad[:1]))
                if self.p('nand_closed') != was: wrong.append((name, when, 'reading has closed it', self.p('nand_closed')))
                if len(self.f.steps) != steps: wrong.append((name, when, 'something was written'))
            def closes(want, when):
                if (how := self.p('nand_closed')) != want: wrong.append((name, when, 'nand_closed: %d and not %d' % (how, want)))
            if early:
                self.p('store_rests'); spoil()
            if early or mode == READS: self.p = self.start(mode, 1)
            if not early:
                if mode == READS: mine, data, page, named = self.in_flash(self.p, at)
                spoil(); self.look_again()
            put_right = early and kind != kinds[2] and self.p.read(at, 1) is not None       # by the boot program, or by the start of this system
            look('reading', put_right)
            closes(0 if put_right or mode == READS or not early or kind == kinds[2] else -2, 'reading')
            seen[name + ' (it is put right)' * put_right] += 1
            if wrong or mode == READS or self.p('nand_closed'): return
            if others and not save(random.choice(others), 1): wrong.append((name, 'nothing else can be saved'))
            if put_right: return
            if kind == kinds[2]:                                    # its block is copied, more than once: it stays an error, and never becomes something else
                first, moved = at - mine[2] * spp, 0
                for _ in range(3 * ppb):
                    page = random.choice([k for k in range(ppb) if k != mine[2]])
                    if not save(first + page * spp, spp): wrong.append((name, 'the page beside it was not saved', self.p('nand_closed'))); return
                    where = self.in_flash(self.p, at)[1]
                    moved += where != data; data = where
                others = [a for a in {*others, *(first + k * spp for k in range(ppb))} if a in now and far(a)]
                closes(0, 'its block was copied'); look('its block was copied')
                seen['and its block was copied'] += moved > 0
                # a part of the page: what is in the rest nobody knows. All of it, and it is there again
                if len(lost) < spp and save(random.choice([a for a in range(at, at + spp) if a not in lost]), 1): wrong.append((name, 'a part of the page was saved'))
                closes(0, 'a part of the page')
                if not save(at, spp): wrong.append((name, 'the page was not saved'))
                closes(0, 'the page'); look('saved', True)
                return
            for again in range(3):                                  # the damage is there each time something is to be saved, but the second time no start sees it: so that cannot help
                if save(at, 1): wrong.append((name, 'it was saved')); return
                closes(1 if not again else -6, 'time %d' % again); look('closed %d' % again)
                asked += self.p('nand_closed') > 0
                if wrong: return
                seen['the same once more: no other start'] += again > 0
                note = self.p.aside()
                if again: note = struct.pack('<2I', 0x4e4f4352, 1) + note[8:]                    # it was switched off
                self.f.hard.pop(page, None)                         # the boot program finds a block that does not exist, and makes its tables anew. But not if none is named at all
                self.note, self.p = note, None
                self.p = self.start(WRITES, 1)
                if kind == kinds[0] and self.p.shut: closes(-2, 'started anew, nothing has changed'); look('started anew, nothing has changed'); seen['only a computer helps'] += 1; break
                closes(0, 'started anew'); look('started anew', True)
                if wrong or kind != kinds[1] and self.in_flash(self.p, at)[2] != page: break    # it has moved: another place
                page = self.in_flash(self.p, at)[2]
                self.p.w(REC + 80, struct.pack('<I', page[0] // CHIP << 28 | page[1] << 16 | page[0] % CHIP))     # this part as well: then that is the place it was for
                self.f.hard[page] = {0: None}; self.look_again()
            seen['%d new start asked for' % asked] += 1
        for n in itertools.count():
            if wrong or n >= 12 and clock() >= until: break
            one(kinds[n % 3], n // 3 % 2, (READS, WRITES)[n // 6 % 2])
        self.ok('what cannot be read is an error of that request, and everything else goes on (%s) %s' % (', '.join('%s: %d' % k for k in sorted(seen.items())), wrong[:2]), not wrong)
        self.ok('and it was there: the same once more, and a block with such a page that was copied', seen['the same once more: no other start'] and seen['and its block was copied'])
        self.new()

    def aside(self, until):
        """Blocks with songs refuse to be emptied, or refuse pages, and are put aside. Later the power goes away with a list of the chip, or another system is installed, and the boot
        program makes all tables anew. For that it goes by what the first pages of each block say, also if nobody can read them: nothing old may come back, and the disk keeps its size.
        An old block that is one step older than the new one does no harm yet. So all of the same piece is written anew after that, by either system, and the tables are made once more"""
        wrong, put, helpless, runs = [], 0, 0, 0
        while (clock() < until or runs < 6) and not wrong:
            self.new()
            may, bad, met, turn = {}, {}, set(), 0
            def save():
                nonlocal turn, wrong
                at, n = self.some()
                turn += 1
                done = self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0
                may.update({at + k: [turn] + ([] if done else may.get(at + k, [0])) for k in range(n)})
                if not done and self.p('nand_closed'):              # else it is only read by now
                    wrong += self.closed({a: may[a] for a in random.sample(sorted(may), min(40, len(may))) if 0 not in may[a]})
                    self.p = self.start()
            def refuses(what, block, page):
                no = block in bad and (bad[block][0] if what == 'erase' else random.random() < bad[block][1])
                if no: met.add(block)
                return no
            for _ in range(80): save()
            songs = sorted({(b // CHIP, extra[2:4]): b for (b, q), (_, extra) in self.f.p.items()       # of each piece one at most, the block or its log
                            if not q and extra[1] >> 4 == 4 and extra[1] & 8 and (b, 0) not in self.locked}.values())
            for chip in range(self.chips):
                here = [b for b in songs if b // CHIP == chip]
                bad.update({b: (random.random() < .8, random.choice((0, 0, .3))) for b in random.sample(here, min(len(here), 12))})
            where = {b: sum(self.p.r32(PLACES + 20 * c + 8) for c in range(b // CHIP)) + struct.unpack('<H', self.f.p[b, 0][1][2:4])[0] * self.f.per - self.p.user + self.p.r32(0x203780) for b in bad}
            self.f.refuses = refuses
            for _ in range(200):
                if len(met) >= 4 * self.chips or wrong or not self.p('nand_writable') or any(sum(b // CHIP == chip for b in met) >= WORN_MOST - 2 for chip in range(self.chips)): break
                self.weak = {b for b in bad if b in met}
                save()
            for b in set(bad) - met: del bad[b]                     # nobody can know of the others yet
            self.weak = set(bad)
            self.p = self.start()
            says = {b: self.f.p.get((b, 0), (0, b'\xff' * 8))[1] for b in met}
            number = {b: struct.unpack('<H', extra[2:4])[0] if extra[0] == 255 and extra[1] >> 4 == 4 else -1 for b, extra in says.items()}
            old = [b for b in met if (b, 0) in self.f.fail and 0 <= number[b] < 0x800]
            for b in met - set(old):                                # switched off right after the chip has refused something: then nobody knows, and the original system never looks
                if says[b][0] == 255 and not 0x800 <= number[b] < 0x8000: bad.pop(b, None)
            put += len(met); helpless += len(old)
            wrong += [('it is still a block of the disk', b, self.f.p[b, 0][1].hex(), self.f.stuck.get(b)) for b in old if (n := self.f.stuck.get(b, ('new',)))[0] == 'new' or n[0] == 'mixed' and n[1][3] & 0x78]
            if old: continue                                        # it takes nothing at all, or nothing of the four bits that would help
            for older in range(3):
                if older:
                    ours = self.p('nand_writable') and random.random() < .5
                    m, logs = self.p if ours else Maker(self.f, syms, boot, self.chips, self.blocks), set()
                    for chip in range(self.chips) if not ours else ():
                        m.call(0x115ae6, chip)
                        logs |= {(chip, n) for n in m.r16(LOGS, 56)[::4]}
                    for at in sorted({where[b] for b in met if 0 <= where[b] <= self.size - self.f.per}):
                        if self.place(m, at)[:2] in logs: continue  # a log of all pages in any order is one too many for the original system: it writes behind it, into the next block
                        turn += 1
                        for a in range(at, at + self.f.per, self.spp):
                            data = b''.join(stamp(a + k, turn) for k in range(self.spp))
                            if not ours: m.save(a, data)
                            elif m.write(a, data): wrong.append(('not written', a, sorted(met))); break
                        may.update({at + k: [turn] for k in range(self.f.per)})
                    if not ours: m.leave()
                for chip in random.sample(range(self.chips), random.randrange(self.chips) + 1):
                    for block, page in [(b, q) for b, q in self.f.top.items() if b // CHIP == chip and (b, q) in self.f.p and self.f.p[b, q][1][1] >> 4 == 12]:
                        at = block, min(page + 1, self.ppb - 1)     # a mark that was not finished
                        self.f.p[at] = random.randbytes(self.spp * 512), self.f.p[block, page][1]
                        self.f.fail.add(at); self.f.top[block] = at[1]
                runs, left = runs + 1, self.f
                for mode in READS, WRITES:
                    self.f = left.twin()
                    try: self.p = p = self.start(mode, mode == READS)
                    except AssertionError as e: wrong.append(('mode %d' % mode, older, sorted(met), str(e))); break
                    for a in may:
                        got = p.read(a, 1)
                        if 0 not in may[a] and not any(got == stamp(a, t) for t in may[a]) and (got or mode == WRITES):
                            wrong.append(('mode %d' % mode, older, a, self.place(p, a), may[a], got and struct.unpack('<2I', got[:8]), sorted(met))); break
                if wrong: break
        self.weak = ()
        self.ok('%d blocks put aside, and all tables made anew %d times: nothing old has come back, and the disk kept its size%s %s' %
                (put, runs, ', but %d blocks took nothing at all' % helpless if helpless else '', wrong[:2]), not wrong)
        self.new()
        self.rules('aside')

    def at_once(self, until):
        """The block of a list takes nothing any more, in the middle of a save or already in its first two pages, and in some cases it cannot be emptied either, or the one that comes next is no better. Nobody
        notices: each save goes through in the same run. The power goes away somewhere in that, or a little later. Nothing is lost, and after the next start everything can be written again"""
        wrong, kinds, seconds, cuts, closed, front = [], collections.Counter(), 0, 0, 0, 64 + self.blocks // 256
        while (clock() < until or sum(kinds.values()) < 12) and not wrong:
            self.new()
            now, turn, dead, self.f.nothing = {}, 0, {}, random.choice((0, 1))
            chip = random.choice((0, 0, random.randrange(self.chips)))
            self.p.call(0x115ae6 + MOVED, chip)
            new, full, worse, page = random.random() < .5, random.random() < .7, random.random() < .4 and sum(b < front for b in self.p.r16(LOGS, 144)[64:104]) > 1, random.choice((0, 0, 1, 2, 4))
            def lists(): return [b for b in range(chip * CHIP, chip * CHIP + front) if self.f.p.get((b, 0), (0, bytes(2)))[1][1] >> 4 in (9, 11, 12) and self.f.top.get(b, -1) >= 0]
            def refuses(what, b, q):
                if what == 'program' and self.f.board.moved and b not in dead and self.f.steps[-1][3][1] >> 4 in (9, 11, 12):   # only pages of a list
                    if not dead and (q == page if new else b == block and q >= since): dead[b] = q
                    elif len(dead) == 1 and worse and not q: dead[b] = random.choice((0, 1, 2))
                return b in dead and (q >= dead[b] if what == 'program' else not full)
            def save():
                nonlocal turn
                turn, (at, n) = turn + 1, self.some()
                before = {at + k: now.get(at + k, [-1]) for k in range(n)}
                now.update({at + k: [turn] + before[at + k] for k in range(n)})
                if self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): return True
                now.update({at + k: [turn] for k in range(n)})
            for _ in range(random.choice((0, 5, 30))): assert not save()
            block = random.choice(lists()); since = self.f.top[block] + random.randint(1, 4)
            kind = {9: 'the directory', 11: 'a part of the map', 12: 'the list of logs'}[self.f.p[block, 0][1][1] >> 4]
            self.f.refuses, self.f.dying = refuses, {}
            while turn < 1500 and not dead and not save(): pass
            if not dead: self.f.refuses = lambda *_: False; continue
            if new: kind = {9: 'the directory', 11: 'a part of the map', 12: 'the list of logs'}.get(self.f.p.get((min(dead), 0), (0, b'\0\0'))[1][1] >> 4, 'a list')
            name = '%s, %s page %s, %s' % (kind, 'a new block from' if new else 'from', dead, 'it gets empty' if full else 'and it does not get empty')
            kinds[kind] += 1; seconds += len(dead) > 1
            r = any([save() for _ in range(random.choice((0, 3, 12)))])
            if r or self.p('nand_closed'): wrong.append((name, 'a save was refused', self.p('nand_closed'), self.p.r(self.p.syms['nand_notes'], 32).hex())); break
            if random.random() < .6:
                cuts, self.f.cut = cuts + 1, random.randrange(30)
                try:
                    while self.f.cut is not None: save()
                except Off: pass
                self.f.cut = None; self.note = None
            self.dead = {b: (q, full) for b, q in dead.items()}
            try: p = self.p = self.start()
            except (Stuck, AssertionError) as e: wrong.append((name, type(e).__name__, str(e)[:200])); break
            shut = not full and p('nand_closed') in (-1, 0xffffffff)          # a block that keeps its old list whatever is done: from the next start on it is only read
            closed += shut
            if not p('nand_writable') and not shut: wrong.append((name, 'it does not write any more', p('nand_closed'))); break
            for at in random.sample(sorted(now), min(len(now), 200)):
                if -1 not in now[at] and not any(p.read(at, 1) == stamp(at, t) for t in now[at]): wrong.append((name, at, now[at])); break
            again = 0
            for _ in range(0 if shut else 20):                      # nobody has noted that this block takes nothing if the power went away: then a piece of the disk may get it
                if not save() or wrong: continue
                self.note, again = self.p.aside(), again + 1; self.p = self.start()
                if again > len(dead): wrong.append((name, 'after the start saves are refused again and again', self.p('nand_closed'), self.p.r(self.p.syms['nand_notes'], 32).hex()))
            self.dead, self.f.refuses = {}, lambda *_: False
        self.ok('the block of a list does not take a page (%s), %d times the next one not either, and %d times the power went away in the saves after that: each save goes through, nothing is lost, and it goes on, but for %d with a block that cannot be emptied %s' %
                ('; '.join('%s: %d' % k for k in sorted(kinds.items())), seconds, cuts, closed, wrong[:2]), not wrong)
        self.new()
        self.rules('at once')

    def by_the_blocks(self, now):
        """If all tables were lost now, and the boot program made them anew from what the blocks say of themselves: which of these sectors (turn of each) would be something else then, as the original system reads them?
        Of a page that cannot be read the first byte may still be right today, and not the next time"""
        f, base = self.f.twin(), self.p.r32(syms['base'])
        f.cut = None
        if f.real: f.real.age(f)
        for at in f.fail:
            if at[1] < 2 and at in f.p and (at[0] % CHIP >= BOOT or at[0] >= CHIP): f.p[at] = f.p[at][0], b'\xfe' + f.p[at][1][1:]
        for block in [chip * CHIP + b for chip in range(self.chips) for b in range(0 if chip else BOOT, 64 + self.blocks // 256)]:
            if f.p.get((block, 0), (0, bytes(8)))[1][1] >> 4 in (9, 11, 12): f.empty(block)
        m = Maker(f, syms, boot, self.chips, self.blocks)
        return [at for at, turn in now.items() if m.load(at + base - m.user, 1) != stamp(at, turn)]

    def marks(self, until):
        """A piece of the disk that was never written to is only in its log, and two marks in its own block say which piece that is. The power goes away with one of them, or one of them cannot be read later. From the
        next save there on, or from the next start if the log is in the list, both are right again: with all tables made anew everything is still in its place. Else the boot program takes the log for the block"""
        wrong, cuts, harmed, more = [], collections.Counter(), 0, 0
        while (clock() < until or sum(cuts.values()) + harmed < 12) and not wrong:
            self.new()
            now, turn = {}, 0
            def save(at, n):
                nonlocal turn
                turn += 1
                if self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): return True
                now.update({at + k: turn for k in range(n)})
            for _ in range(random.randrange(6)): assert not save(*self.some())
            (at, n), moment, before, began = self.some(), self.p.moment(), dict(now), len(self.f.steps)
            assert not save(at, n)
            marks = [(i, block, page) for i, (what, block, page, extra) in enumerate(self.f.steps[began:]) if what == 1 and extra[1] >> 4 == 4 and extra[5] >> 4 == 15 and page < 2]
            if len(marks) != 2: continue                            # the piece has more than marks
            order, block, page = random.choice((marks[0], marks[1], marks[1]))
            if random.random() < .3:
                name, harmed = 'page %d of block %d cannot be read' % (page, block), harmed + 1
                self.f.p[block, page] = random.randbytes(len(self.f.p[block, page][0])), random.choice((self.f.p[block, page][1], random.randbytes(8)))
                self.f.fail.add((block, page))
            else:
                self.f, now = self.p.again(moment), before
                self.f.cut, self.f.way = order, random.choice((random.randrange(50, 620), random.randrange(180, 440))) if self.f.real else ('half', random.randrange(4))
                try: save(at, n)
                except Off: pass
                name = str(self.f.last)
                cuts[self.f.last[:3] == ('program', block, page)] += 1
                self.f.cut = None
            self.note = None
            more += self.start_again(.3, 12)
            if not harmed or random.random() < .5: assert not save(at, n)
            try: gone = self.by_the_blocks(now)
            except Stuck: gone = ['the boot program waits for ever']
            if gone: wrong.append((name, '%d of %d sectors are something else when all tables are made anew' % (len(gone), len(now)), gone[:3]))
        self.ok('the power goes away with a mark (%d times, and %d times elsewhere, %d times in the next start as well), or it cannot be read later (%d times): with all tables made anew everything is in its place %s' %
                (cuts[True], cuts[False], more, harmed, wrong[:2]), not wrong)
        self.new()
        self.rules('marks')

    def worn_front(self):
        """The blocks at the front of each chip, where the lists are, are all so worn that a page has 20 wrong bits or more as soon as it is there; 40 can be put right. The best of them have to do: nothing is closed
        for that, all that was saved is there, and a start that has nothing to do does not go from one block to the next, with each of them emptied"""
        wrong, emptied = [], {}
        for bits in 0, 20, 24, 28:
            self.new()
            self.f.poor, now, turn = bits, {}, 0
            for run in range(4):
                p = self.p = self.start()
                bad = [at for at in now if p.read(at, 1) != stamp(at, now[at])]
                if bad: wrong.append((bits, run, '%d of %d are not there' % (len(bad), len(now)), bad[:3])); break
                for _ in range(30):
                    (at, n), turn = self.some(), turn + 1
                    if p.write(at, b''.join(stamp(at + k, turn) for k in range(n))): wrong.append((bits, run, 'refused', p('nand_closed'), p.r(syms['nand_notes'], 6)[5])); break
                    now.update({at + k: turn for k in range(n)})
                    if random.random() < .1: p('nand_tidy', 0)
                p.way_out('power_leave', 0)
                before = self.f.erases
                self.p = self.start()
                emptied[bits] = max(emptied.get(bits, 0), self.f.erases - before)
            if wrong: break
        self.ok('all blocks at the front are worn: everything is saved, and is there after each start; the next start empties so many blocks at most: %s %s' % (emptied, wrong[:2]),
                not wrong and max(emptied.values()) <= emptied[0] + 4)
        self.rules('worn front')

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
        # one that is only being tried is enough for a trial by a computer, if it has looked after this start: then no number is left (note() in os/boot/net.c)
        tried, none, one = net[:15] + b'\x80', struct.pack('<2I', 0, 0xffffffff), struct.pack('<2I', 0x57c0de01, ~0x57c0de01 & 0xffffffff)
        for Player.net, Player.trial, Player.count, may in ((tried, 1, none, 1), (tried, 0, none, 0), (tried, 1, bytes(8), 0), (tried, 1, one, 0), (tried, 1, b'\xff' * 8, 0),
                                                            (bytes(16), 1, none, 0)):
            self.f = before.twin()
            p = Player(self.f, syms, boot, folder, self.chips, self.blocks, WRITES)
            went = p.write(5, stamp(5, 1)), p('nand_writable'), bool(self.f.steps), p.r(syms['nand_notes'], 6)[5]
            if p.state or went != ((0, 1, True, 0) if may else (-1, 0, False, 12)): wrong.append((Player.net, Player.trial, Player.count, went))
        Player.net, Player.trial, Player.count, self.f = net, 0, bytes(8), before
        self.ok('without the safety net nothing is ever written, but for a trial that one looks after which is only being tried %s' % wrong[:2], not wrong)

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

    def broken(self, p, at):
        """is there a page that says it is this one, and that cannot be read? The boot program can write over one after two cuts. This system says so with every request for it"""
        chip, number, page, _ = self.place(p, at)
        says = lambda x: x[1] >> 4 == 4 and struct.unpack('<H', x[2:4])[0] == number and x[4] | (x[5] & 15) << 8 == page
        return p.read(at, 1) is None and any(b // CHIP == chip and (b, q) in self.f.p and says(self.f.p[b, q][1]) for b, q in self.f.fail)

    def in_chips(self, at, turns):
        """is this sector anywhere, whatever any table says?"""
        want = {stamp(at, t) for t in turns}
        return any(data[:512] in want and at_ not in self.f.fail for at_, (data, _) in self.f.p.items())

    def block_0(self, until):
        """After a cut in its own start the boot program can put a part of the map into block 0, and it does not take a directory that names it there: with each start it makes all tables of that chip anew, and the map
        stays where it is. So the first start of this system puts that part elsewhere before it writes the directory, wherever the power goes away; from then on the tables stay, and all that was saved is there"""
        wrong, seen = [], collections.Counter()
        if self.chips == 1: return                                  # its block 0 belongs to the boot program
        total = lambda data: sum(struct.unpack('<512H', data[:1024])) & 0xffff
        while (clock() < until or seen['moved'] < 4) and not wrong:
            self.new()
            now, chip = {}, random.randrange(1, self.chips)
            for turn in range(random.randrange(1, 6)):
                at, n = self.some()
                assert not self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n)))
                now.update({at + k: turn for k in range(n)})
            self.p('store_rests')
            p, f, first = self.p, self.f.twin(), chip * CHIP
            place, parts = p.r16(PLACES + 20 * chip, 8), p.r16(PLACES + 20 * chip + 14)[0] & 255
            block = p.r16(0x203790 + 12 * p.call(0x115914 + MOVED, chip, random.randrange(parts)) + 4)[0]
            if (first, 0) in f.p: seen['there is a list in block 0'] += 1; continue
            f.board = None                                          # what the boot program would have done
            for page in range(f.top[first + block] + 1): f.program(first, page, f.p[first + block, page])
            f.empty(first + block)
            for its, page, old, new in (*place[:2], block, 0), (*place[2:4], 0, block):        # the directory, and among the empty blocks of the list
                data, extra = f.p[first + its, page]
                words = list(struct.unpack('<512H', data[:1024])); words[words.index(old, 0 if old else 64)] = new
                data = struct.pack('<512H', *words) + data[1024:]
                for more, odd in (1, 0xffff), (2, 0): f.program(first + its, page + more, (data, extra[:2] + struct.pack('<H', total(data) ^ odd) + extra[4:]))
            self.f = f
            anew = not self.settled()
            self.start_again(.5, 40)
            names = [struct.unpack('<128H', self.f.p[b, q][0][:256]) for b, q in self.f.top.items() if b // CHIP == chip and (b, q) in self.f.p and self.f.p[b, q][1][1] >> 4 == 9]
            if not anew or not all(names) or 0 in names[0] or not self.settled(): wrong.append((anew, [n[:parts] for n in names], self.settled()))
            wrong += [(at, self.f.last) for at, turn in now.items() if self.p.read(at, 1) != stamp(at, turn)][:2]
            seen['moved'] += 1
        self.ok('the boot program has put a part of the map into block 0: it moves at once, and then the tables stay %s %s' % (dict(seen), wrong[:2]), not wrong)
        self.rules('block_0')

    def broken_off(self, until):
        """The power went away while the boot program, or the original system, emptied a block. None of its pages can be read any more, and no table names it. When this system comes that closes nothing, all that the
        original one has saved is there, and the block is one of the empty ones from then on"""
        wrong, seen = [], 0
        while (clock() < until or seen < 4) and not wrong:
            self.fresh()
            m, now, chip, f = Maker(self.f, syms, boot, self.chips, self.blocks), {}, random.randrange(self.chips), self.f
            sizes = [m.r32(PLACES + 20 * c + 8) for c in range(self.chips)]
            for turn in range(random.randrange(1, 9)):
                c = random.randrange(self.chips)
                piece = random.randrange(2, sizes[c] // f.per - 16)
                at = sum(sizes[:c]) + m.r32(0x203780) - m.user + piece * f.per + random.randrange(self.ppb) * self.spp
                m.save(at, b''.join(stamp(at + k, turn) for k in range(self.spp))); now[at] = turn
            m.leave()
            _, _, its, page = m.r16(PLACES + 20 * chip, 4)                 # the list of logs: one of the empty blocks is not in it any more
            data, extra = f.p[chip * CHIP + its, page]
            words = list(struct.unpack('<512H', data[:1024]))
            i = random.choice([i for i in range(64, 104) if words[i] != 0xffff]); block = chip * CHIP + words[i]; words[i] = words[i + 40] = 0xffff
            f.p[chip * CHIP + its, page] = struct.pack('<512H', *words) + data[1024:], extra[:2] + struct.pack('<H', sum(words) & 0xffff) + extra[4:]
            f.empty(block); f.top[block] = self.ppb - 1
            for q in range(self.ppb): f.p[block, q] = random.randbytes(self.spp * 512), b'\xff' + random.randbytes(7); f.fail.add((block, q))
            self.p = self.start(); seen += 1                                  # account() looks for a block that is in no table
            wrong += [(at, block) for at, turn in now.items() if self.p.read(at + m.user - self.p.r32(syms['base']), 1) != stamp(at, turn)]
        self.ok('a block whose emptying was broken off before this system came: %d times nothing is closed, and all is there %s' % (seen, wrong[:2]), not wrong)
        self.rules('broken_off')

    def battery(self, until):
        """The battery runs empty while something is saved, and the chip does not do what it is told: never, or one time in three. No block is put aside for that, the disk keeps its
        size, and with a charged battery everything works again. Which page was refused the player knows until it is switched off; after that a wrong bit in it is not found"""
        self.new()
        now, turn, wrong, seen = {}, 0, [], collections.Counter()
        while (clock() < until or len(seen) < 3) and not wrong:
            how, chance = random.choice(('nothing', 'a wrong bit', 'cannot be read')), random.choice((1, .3, .1))
            for weak in 0, 1:
                self.f.battery = 720 if weak else 800
                self.p.w(0xc001003c, struct.pack('<I', self.f.battery))
                self.f.lies = (lambda *_: how if random.random() < chance else None) if weak else lambda *_: None
                for _ in range(random.randrange(40) if not weak else 10 ** 9):
                    at, n = self.some()
                    turn += 1
                    done, last = self.p.write(at, b''.join(stamp(at + k, turn) for k in range(n))) == 0, at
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
                for at in {*random.sample(sorted(now), min(len(now), 60)), *({} if done else range(last, last + n))}:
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
        while clock() < until:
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
        p.bring_back(); p('nand_look', 10 ** 8)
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
        turns, count, wrong, odd, said = 0, 0, [], [], []
        while clock() < until or not turns:
            turns += 1
            for _ in range(random.choice((3, 30, 90))):
                at, n = self.some()
                assert self.p.write(at, stamp(at, turns) * n) == 0
            self.f.steps = []
            odd.append(self.looked(self.start(READS)))
            p = self.start(TRIES)
            noted = lambda: storage_notes.Look(storage_notes.fetch(p.r)[8 + storage_notes.STEP.size:])
            look = noted()
            odd.append(self.looked(p))
            full = noted()                                          # with the tables, as a trial on the player has them
            full.step, full.image_list = list(look.step), full.image_list or [4000]
            for step in None, (1, 3), (0, 3), (0, p.r16(0x2037b8)[0]), (0, full.image_list[-1]):           # one into another chip, the boot program, the list of the image's blocks, the image
                if step: full.step.append(storage_notes.STEP.pack(1, 255, *step, *[0] * 10))
                said.append(sum('MUST NEVER BE WRITTEN' in line for line in storage_notes.problems(full)))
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
        self.ok('a step into a block that must never be written is named %s' % said[:5], said == [0, 0, 1, 2, 3] * turns)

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
        while clock() < until or runs < 8:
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
        """the file system in the memory that the system has for it, and as one that is there (`stores` in library.h)"""
        p.w(0x10c000, b'1:\0')
        if p('f_mount', own_fs(elf), 0x10c000, 1): return False
        p.w(syms['stores'], struct.pack('<I', 2))
        return True

    def empty_in_front(self, notes, look):
        """Before the first writes storage_plan.before() asks for an empty block in the front of every chip with data. Does it miss one that is not there, or that is worn? What counts as the front is moved
        for that, to where all of the empty blocks are in it, or none"""
        data = ['chip %d' % c.z for c in look.chip if storage_plan.logs(c) or storage_plan.with_data(c)]
        at, front = 8 + storage_notes.STEP.size * (1 + storage_notes.STEPS) + 16 + 80 + 0x210, storage_plan.FRONT
        def missing(raw, front):
            storage_plan.FRONT = front
            return [line.split(':')[0] for line in storage_plan.before(raw) if 'no empty block' in line]
        def times(n):
            raw = bytearray(notes)
            for chip in range(self.chips): raw[at + 288 * chip + 208:at + 288 * chip + 288] = struct.pack('<H', n) * 40
            return bytes(raw)
        try: found = [missing(notes, self.blocks), missing(notes, 0), missing(times(0x7ffd), self.blocks), missing(times(0x7ffe), self.blocks)]
        finally: storage_plan.FRONT = front
        self.ok('an empty block in the front is asked for before the first write, and one that is worn does not count: %s' % found, data and found == [[], data, [], data])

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
        storage_plan.calm(self.f)                                        # a trial keeps nothing of what it would write, and the notes do not say how weak a page is: neither can follow a list that moves for that
        p.bring_back(); p('nand_look', 10 ** 8)
        notes = storage_notes.fetch(p.r)
        look = storage_notes.Look(notes[8 + storage_notes.STEP.size:])
        wrong = storage_notes.problems(look)
        self.ok('its tables fit the rules %s, and no list is signed' % wrong[:3], not wrong and not any(c.signed for c in look.chip))
        planned = self.planned(notes)
        self.ok('and what the start will do can be said before %s' % planned['wrong'], not planned['wrong'])
        self.empty_in_front(notes, look)
        self.p = p = self.start(TRIES)
        self.ok('the same after a start that only tries', same(p, some))
        self.ok('and nothing was written', not self.f.programs and not self.f.erases)
        p.w(0x137f00, struct.pack('<II4B', 0x4c414952, ~0x4c414952 & 0xffffffff, 1, 0, 4, 1)); p.w(syms['trial_on'], struct.pack('<I', 1))
        assert self.mount(p)
        full = False
        for what in 'nothing', 'a song':                             # what the memory of the notes was used for in between
            p.bring_back(); p('trial_storage')
            raw = storage_notes.fetch(p.r)
            look = storage_notes.Look(raw[8 + storage_notes.STEP.size:])
            full = full or look.steps > storage_notes.STEPS              # from there on it no longer knows what it has emptied, and stops
            self.known('a new file tried after %s: %d steps%s, and nothing was written' % (what, look.steps - look.start, ', more than it can note' * full), look.magic == storage_notes.LOOK and
                       (full or raw[5] == 0 and look.steps - look.start > 10) and not self.f.programs and not self.f.erases and not storage_notes.problems(look), raw[5])
            if os.environ.get('NOTES'): open(os.environ['NOTES'], 'wb').write(raw)
            if not full and what == 'nothing' and 'dry' in planned:
                self.as_planned('dry', (storage_plan.dry if self.ppb == 512 else storage_plan.dry_start), planned, raw)
            p.w(syms['codec_mem'], b'\x77' * 19200)
        self.ok('and all of it can still be read', same(p, some))
        FIL, NAME, GOT, DATA = 0x10b000, 0x10c000, 0x10c200, 0x10c401
        def put(name): p.w(NAME, name + b'\0'); return NAME
        writes, tested, keep = [], random.randbytes(1234), self.f
        def alone(planned):
            """the first thing to be written on a real player: the start, and nothing else"""
            self.f, self.f.steps = self.f.twin(), []
            self.p = p = self.start(NOTED); p.allow(READS)
            p.w(0x137f00, struct.pack('<II4B', 0x4c414952, ~0x4c414952 & 0xffffffff, 1, 0, 64, 1)); p.w(syms['trial_on'], struct.pack('<I', 1))
            done = [s[:3] for s in self.f.steps]
            p.bring_back(); p('trial_storage')
            raw = storage_notes.fetch(p.r)
            look = storage_notes.Look(raw[8 + storage_notes.STEP.size:])
            noted = [(s[0], s[2] * CHIP + s[3], s[4] + k) for s in map(storage_notes.STEP.unpack, look.step) for k in range(s[5] + 1)]
            self.ok('the start alone is written: %d steps, all of them noted, and nothing after it' % len(done), done and noted == done and len(self.f.steps) == len(done) and raw[5] == 0 and
                    look.magic == storage_notes.LOOK and not storage_notes.problems(look) and all(c.signed == 1 for c in look.chip) and same(p, some))
            self.as_planned('start', storage_plan.start, planned, raw)
            self.p = p = self.start(READS); p.bring_back(); p('nand_look', 10 ** 8)
            found = storage_plan.same(raw, storage_notes.fetch(p.r))
            self.ok('and the next start leaves it like that %s' % found, not found)
        alone(planned)
        # Another version is installed that does not write: the boot program makes its tables anew, and may forget empty blocks that it has kept for its lists
        self.installed()
        self.p = p = self.start(READS, True); p.bring_back(); p('nand_look', 10 ** 8)
        notes = storage_notes.fetch(p.r)
        look = storage_notes.Look(notes[8 + storage_notes.STEP.size:])
        wrong, forgotten = storage_notes.rules(look)
        self.ok('after an installation its tables fit the rules %s, and what the boot program has forgotten is told: %s' % (wrong[:3], forgotten), not wrong and not look.chip[0].signed and max(look.image_list) > 90)
        self.forgets(look)
        planned = self.planned(notes)
        self.ok('what the next start that writes will do can be said there, too %s' % planned['wrong'], not planned['wrong'])
        alone(planned)
        self.f = keep
        storage_plan.calm(self.f, False)                                 # the first start that really writes has them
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


    def too_long(self):
        """Chips that say nothing: on a player a look at such a storage went on for three quarters of an hour, and nobody could get at it. So it gives up between two blocks, and says where.
        And a storage of the original system where too many blocks say nothing is not written, and does not hold up the start: a few of them do no harm"""
        self.fresh()
        ppb, spp, some = self.ppb, self.spp, {}
        m = Maker(self.f, syms, boot, self.chips, self.blocks)
        first = m.r32(0x203780) - m.user
        for piece in range(2, 22):
            for page in range(ppb if ppb < 512 else 2):
                a = first + (piece * ppb + page) * spp
                some[a] = b''.join(stamp(a + k, 1) for k in range(spp)); m.save(a, some[a])
        m.leave()
        left, silent, said = self.f, set(range(1, self.chips)) or {0}, []
        self.f = left.twin(); self.p = p = self.start(READS); steps = len(self.f.steps)
        for mute in (), silent:
            self.f.mute = mute; self.look_again(); p.bring_back(); before = p.ms
            p('nand_look', 60000)
            raw = storage_notes.fetch(p.r)
            said.append((p.ms - before, storage_notes.Look(raw[8 + storage_notes.STEP.size:]).magic, storage_notes.given_up(raw), storage_notes.text(raw)))
        (_, magic, none, _), (ms, late, where, text) = said
        self.ok('a look at chips that say nothing ends after %d s: %s' % (ms // 1000, where), magic == storage_notes.LOOK and not none and late == storage_notes.LATE and 60000 < ms < 64000 and
                len(where) == 1 and any('given up at chip %d' % chip in where[0] for chip in silent) and where[0] in text and re.search(r'could not be read: .*\d\d of chip %d' % min(silent), text))
        self.f.mute = ()
        self.ok('and nothing was written, and all is there', len(self.f.steps) == steps and all(p.read(a, spp) == some[a] for a in some))
        if ppb == 512: return
        table = lambda p: [struct.unpack('<H', p.r(p.r32(0x203790 + 12 * p.call(0x115914 + MOVED, 0, 0) + 8) + 2 * piece, 2))[0] for piece in range(2, 22)]
        blocks, how = table(p), []
        for dead in 5, 20:
            self.f = left.twin()
            for block in blocks[:dead]: self.f.hard[block, 0] = {k: None for k in range(max(spp // 2, 1))}
            steps = len(self.f.steps); self.p = p = self.start(WRITES, 1)
            how.append((dead, p('nand_closed'), all(p.read(a, spp) == some[a] for a in some if (a - first) // spp % ppb)))
        self.ok('with 5 blocks that say nothing the storage is used, with 20 it is only read %s' % how, how == [(5, 0, True), (20, -2, True)] and len(self.f.steps) == p.began)

    def installed(self):
        """What an installer leaves behind: a block of the firmware image is in the last one of the empty blocks, and a page behind the directory is none. So the boot program makes its tables anew"""
        f = self.f = self.f.twin()
        m = Maker(f, syms, boot, self.chips, self.blocks)
        m.call(0x115ae6, 0)
        was, now, first = list(f.table), max(b for b in m.r16(EMPTY, 40) if b < self.blocks and (b, 0) not in f.p), m.r16(PLACES)[0]
        for page in range(self.ppb): f.p[now, page] = f.p.pop((f.table[0], page))
        f.top[now], f.table[0] = f.top.pop(f.table[0]), now
        kept = m.r16(0x203790 + 40)[0]; page = f.top[kept]           # the list of the image's blocks
        data, extra = f.p[kept, page]
        old, new = (struct.pack('<%dH' % len(was), *t) for t in (was, f.table))
        assert old in data[:1024], 'where is the list of the image?'
        data = data[:1024].replace(old, new) + data[1024:]
        m.w(BUF, data[:1024])
        f.p[kept, page + 1] = data, extra[:2] + struct.pack('<H', m.call(0x1160c8, BUF, 1024) & 0xffff) + extra[4:]; f.top[kept] = page + 1
        f.p[first, f.top[first] + 1] = bytes(self.spp * 512), struct.pack('<4H', 0x98ff, 0x1234, 0, 0); f.top[first] += 1
        Maker(f, syms, boot, self.chips, self.blocks)

    def forgets(self, look):
        """A block that the boot program has forgotten is no fault, but only if it is empty, and if that program has written last"""
        for c in look.chip:
            front = [b for b, _ in c.empty if b < 64 + self.blocks // 256]
            if not front or c.signed: continue
            c.empty = [(b if b != front[0] else 0xffff, n) for b, n in c.empty]
            c.pages[front[0]] = 255, (0xffff,) * 4
            wrong, forgotten = storage_notes.rules(look)
            c.pages[front[0]] = 1, (0x48ff | c.z << 8, 3, 0, 0); full = storage_notes.problems(look)
            c.pages[front[0]], c.signed = (255, (0xffff,) * 4), 1; ours = storage_notes.problems(look)
            self.ok('a block forgotten in chip %d is told, and one with something in it or after this system is a fault' % c.z, not wrong and (c.z, front[0]) in forgotten and full and ours)
            return

    def as_planned(self, word, check, planned, raw):
        """What storage_plan.py says of the notes of a trial. And does it notice it if one number of them is another one? Each of these would be something that is not to be written"""
        found, missed, head = check(planned, raw), [], 8 + storage_notes.STEP.size
        first, lists = head + 16 + 80, head + 16 + 80 + storage_notes.STEPS * storage_notes.STEP.size + 0x210
        look = storage_notes.Look(raw[head:])
        def changed(at, form, value):
            new = bytearray(raw); old = struct.unpack_from(form, new, at)[0]
            struct.pack_into(form, new, at, value(old)); return bytes(new)
        cases = {'why': (5, 'B', lambda _: 4), 'nand_init': (6, 'B', lambda _: 45), 'closed': (head + 15, 'b', lambda _: -4)}
        turn = [i for i, s in enumerate(look.step) if self.ppb == 512 or not storage_notes.STEP.unpack(s)[-2]]
        for i in random.sample(turn, min(len(turn), 9)):
            at, what = first + i * storage_notes.STEP.size, storage_notes.STEP.unpack(look.step[i])[0]
            cases.update({'step %d, block' % i: (at + 4, '<H', lambda x: x + 1), 'step %d, chip' % i: (at + 2, '<H', lambda x: x ^ 1), 'step %d, there' % i: (at + 1, 'B', lambda x: 1 if x == 255 else 255)})
            part = lambda i: (s := storage_notes.STEP.unpack(look.step[i]))[0] == 1 and s[6] >> 12 == 11 and s[2:4]
            if what == 1 and not (part(i) and all(part(k) != part(i) for k in range(i))): cases['step %d, page' % i] = at + 6, '<H', lambda x: x + 1     # where a part of the map begins in its block the look does not say: step_by_step()
        for chip in range(self.chips):
            here = lists + 288 * chip
            cases['chip %d, an empty block' % chip] = here + 2 * 64, '<H', lambda x: x ^ 1
            cases['chip %d, the last page of a log' % chip] = here + 4, '<H', lambda x: x ^ 1
        for name, change in cases.items():
            if 'log' in name and look.chip[int(name[5])].logs[0][0] == 0xffff: continue
            if not check(planned, changed(*change)): missed.append(name)
        gone = bytearray(raw); size = storage_notes.STEP.size           # a step less
        gone[first:first + size * (look.steps - 1)] = gone[first + size:first + size * look.steps]; struct.pack_into('<H', gone, head + 4, look.steps - 1)
        if not check(planned, bytes(gone)): missed.append('a step less')
        self.ok('%s: as planned %s; and of %d changes each is noticed %s' % (word, found, len(cases) + 1, missed[:4]), not found and not missed)

    def words(self, names):
        """the other trials a computer can ask for: a small file is really written, all files are read, and many are written, read again after
        another start, and deleted. names: those on the disk, but for that of the settings"""
        wrote = []
        def trial(what, late=None, used=None):
            """late: a function, and how often it is called until an hour has gone by; used: somebody else has used this byte of the memory with the notes of the start"""
            self.p = p = self.start({WRITE: NOTED, FILES: WRITES}.get(what, READS))
            p.allow(READS)
            if late:
                calls = itertools.count(1)
                def slow(*_): p.ms += (next(calls) == late[1]) * 3600000
                p.u.hook_add(UC_HOOK_CODE, slow, begin=syms[late[0]] & ~1, end=syms[late[0]] & ~1)
            p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, _: wrote.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))), begin=syms['nand_write'] & ~1, end=syms['nand_write'] & ~1)
            p.u.ctl_flush_tb()
            assert p('store_mount', 1) == 0
            if what == WRITE: p.knows_settings()
            p.w(0x137f00, struct.pack('<II4B', 0x4c414952, ~0x4c414952 & 0xffffffff, 1, 0, what, 1)); p.w(syms['trial_on'], struct.pack('<I', 1))
            p.bring_back(); p('trial_begin')
            if used is not None: p.w(syms['codec_mem'] + used, bytes([p.r(syms['codec_mem'] + used, 1)[0] ^ 1]))
            self.steps_before = len(self.f.steps)
            p('trial_storage')
            return storage_notes.fetch(p.r)
        SUMS, WRITE, FILES, FAR = 8, 16, 32, 128
        summed, before = trial(SUMS), trial(2)
        first = storage_notes.sums(summed)
        right = lambda sums: len(sums[0]) == len(names) + 1 and not set(names) - set(sums[0]) and not sums[1]
        self.ok('the sums of %d files: as on the computer' % len(first[0]), right(first))
        pages, f = storage_notes.places(summed), self.f
        says = lambda at: f.p.get(at, (0, b'\xff' * 8))[1]
        while True:                                                          # a page in use, and the next one, that both say which they are
            _, at, _, named = self.in_flash(self.p, random.randrange(self.p.size)); pair = at, (at[0], at[1] + 1)
            if at[0] == named and says(at)[1] >> 4 == 4 and says(at)[2:4] != b'\xff\xff' and says(pair[1])[:4] == says(at)[:4]: break     # in a log they may lie in any order
        def swap(): f.p[pair[0]], f.p[pair[1]] = f.p[pair[1]], f.p[pair[0]]
        swap(); wrong = list(f.wrong); raw = trial(SUMS); f.wrong[:] = wrong; swap()
        gone = random.choice([page for page in f.p if page[0] == pair[0][0] and page not in f.fail]); f.fail.add(gone); torn = storage_notes.places(trial(SUMS)); f.fail.discard(gone)
        self.ok('one that cannot be read is named: %s' % (torn[3:],), torn[3:] == (1, 'chip %d block %d page %d' % (gone[0] // CHIP, gone[0] % CHIP, gone[1])) and not pages[3])
        self.ok('%s pages say that they are the one they are read as; and two that have changed their places are noticed: %s, %s' % (pages, storage_notes.places(raw), [l for l in storage_notes.text(raw).split('\n') if 'ANOTHER' in l]),
                pages[0] > self.ppb and not pages[1] and storage_notes.places(raw)[:2] == (pages[0], 2) and 'ANOTHER ONE' in storage_notes.text(raw) and 'ANOTHER ONE' not in storage_notes.text(summed)
                and '2 pages are read as another one than they say' in storage_plan.sums(summed, raw))
        self.f.steps = []
        raw = trial(WRITE)
        look, done = storage_notes.Look(raw[8 + storage_notes.STEP.size:]), self.f.steps
        noted = [(s[0], s[2] * CHIP + s[3], s[4] + k) for s in map(storage_notes.STEP.unpack, look.step) for k in range(s[5] + 1)]
        went = storage_notes.TRIAL_WROTE.unpack_from(raw, 8 + storage_notes.STEP.size + storage_notes.look_size())
        self.ok('a small file written, read back, deleted, and the settings: %s' % (went[1:9],), went[0] == storage_notes.WROTE and not any(went[1:9]) and raw[5] == 0)
        self.ok('%d steps, and all of them noted' % len(done), noted == [s[:3] for s in done] and look.magic == storage_notes.LOOK and not storage_notes.problems(look))
        if self.ppb == 512: self.as_planned('write', storage_plan.write, before, raw)
        for used in 0, storage_notes.look_size() - 1:
            raw = trial(WRITE, used=used); given = storage_notes.given_up(raw)
            self.ok('no file is written if the notes of the start are gone: %s' % given, len(given) == 1 and 'gone' in given[0] and len(self.f.steps) == self.steps_before)
        def files(more=0):
            """(which run it was, for each stage: files, wrong ones, the first of them and why), bytes of the large one"""
            self.f.programs = self.f.erases = 0
            self.raw = raw = trial(FILES | more)
            magic, large, again, stages, _, *all = storage_notes.TRIAL_FILES.unpack_from(raw, 8 + storage_notes.STEP.size + storage_notes.look_size())
            fits = magic == storage_notes.FILED and stages == 4 and raw[5] == 0 and not storage_notes.problems(storage_notes.Look(raw[8 + storage_notes.STEP.size:]))
            return (again if fits else 'does not fit the rules', [tuple(all[i:i + 4]) for i in range(0, 24, 6)]), large
        if self.ppb < 512 or os.environ.get('LONG'):                      # as large as the player it takes some minutes
            one, large = files()
            self.ok('and the plan has nothing against it %s' % storage_plan.files(self.raw, 0), not storage_plan.files(self.raw, 0) and storage_plan.files(self.raw, 1))
            self.ok('a hundred files and one of %d KB written: %d pages, %d blocks emptied %s' % (large // 1024, self.f.programs, self.f.erases, one),
                    one == (0, [(n, 0, 0, 0) for n in (1, 100, 1, 102)]))
            self.p.allow(WRITES)
            self.p.write([b for (a, n), (b, _) in zip(wrote, wrote[1:]) if b == a + n][-1], random.randbytes(512))             # near the end of the large one
            two, _ = files()
            self.ok('but against the damaged one %s' % storage_plan.files(self.raw, 1), len(storage_plan.files(self.raw, 1)) == 2)
            self.ok('after another start all are there but the one with other contents, half of them are written anew, all deleted: %d pages, %d blocks emptied %s' %
                    (self.f.programs, self.f.erases, two), two == (1, [(102, 1, 101, 101), (50, 0, 0, 0), (102, 1, 101, 101), (102, 0, 0, 0)]))
            if self.chips > 1:
                self.f.steps = []
                far, large = files(FAR); pages = collections.Counter(step[1] // CHIP for step in self.f.steps if step[0] == 1)
                back, _ = files(FAR)
                self.ok('the same on the other chips, and gone again: %d KB, pages on each chip %s, %s %s' % (large // 1024, sorted(pages.items()), far, back), far == one and back == (1, [(n, 0, 0, 0) for n in (102, 50, 102, 102)])
                        and all(pages[chip] > least for chip, least in ({1: 1, 2: 100, 3: large // self.spp // 512} if self.chips == 4 else {1: 101 + large // self.spp // 512}).items()))
        raw = trial(SUMS); last = storage_notes.sums(raw)
        self.ok('then the same sums, but for that of the settings', right(last) and len(set(first[0]) ^ set(last[0])) == 2)
        other = bytearray(raw); other[8 + storage_notes.STEP.size + 12 + 12 * [f[0] == storage_notes.name_sum('A02OS.CFG') for f in last[0]].index(False) + 8] ^= 1
        found = storage_plan.sums(summed, raw, len(first[0]), sum(f[1] for f in first[0]))
        self.ok('so says the plan %s, and it notices one other bit in a file' % found, not found and len(storage_plan.sums(summed, bytes(other))) == 2 and storage_plan.sums(summed, raw, 1, 1))
        raw = trial(SUMS, ('f_open', 3)); some = storage_notes.sums(raw)
        self.ok('sums that take too long are given up: %s' % storage_notes.given_up(raw), len(some[0]) == 3 and set(some[0][:2]) <= set(last[0]) and not some[1] and
                storage_notes.given_up(raw) == ['The files took too long to read: given up in file 3'])
        raw = trial(WRITE, ('f_close', 1)); given = storage_notes.given_up(raw)
        self.ok('and so is a small file: %s' % given, given == ['The small file took too long: given up before it was opened again'] and
                storage_notes.Look(raw[8 + storage_notes.STEP.size:]).magic == storage_notes.LOOK)
        if self.ppb < 512 or os.environ.get('LONG'):
            raw = trial(FILES, ('f_open', 12)); given = storage_notes.given_up(raw)
            self.ok('and the many ones: %s' % given, given == ['The many files took too long: given up in stage 2 before file 12'])
            self.f.programs = 0; trial(FILES)                             # the next run finds the folder, and clears it away
            self.ok('the storage is in order after all that', not storage_notes.problems(storage_notes.Look(raw[8 + storage_notes.STEP.size:])))


def parts(s, part):
    """Calls `part` for each one that this shape has: its name and the function of the same name, which share of the seconds it gets, and what else that function wants. large: also with a storage as large as
    the player's, where only what happens every day is looked at"""
    small = s.ppb < 512
    part('clean', large=True)
    part('original', None, 20, 300, large=True)
    part('files')
    part('ends')
    part('first', 1 / 12)
    part('steps', 1 / 4)
    part('notes', 1 / 12, large=True)
    part('recording', 1 / 6)
    if s.ppb > 32: part('next_one', large=True)                 # with fewer a block is copied sooner in any case
    part('leaves', large=True)
    part('behind', large=True)
    part('too_long', large=True)
    part('nearly', 1 / 12)
    part('before_us', 1 / 12)
    part('second')
    part('in_a_row', 1 / 8)
    part('without_net', large=True)
    part('worn_front')
    part('block_0', 1 / 12)
    part('broken_off', 1 / 12)
    part('tables', 1 / 12)
    part('unseen', 1 / 12)
    part('taken', 1 / 6)
    part('unread', 1 / 12)
    part('errors', 1 / 12)
    part('aside', 1 / 12)
    part('at_once', 1 / 12)
    part('marks', 1 / 12)
    part('others', 1 / 8 * small, 10 ** 9 if small else 3, large=True)
    part('battery', 1 / 12)
    part('cuts', .15 if small else .4, large=True)
    if s.ppb > 16: part('cells', 1 / 6)                         # a list needs seven pages before the old one can go
    part('everyday', 1 / 6)
    part('tired')
    part('odd_pages')
    part('asked_again')
    part('changed_later')
    if s.ppb > 16: part('asked_for')                            # with 16 a log is ended before there are enough pages for that
    part('worn', .05)
    part('dying', .15)
    part('dying cut', .15, True)


def parts_of(name):
    """the names of those that are going to run with this shape: all of them, or only some (PARTS)"""
    s, some = Shape(name), []
    parts(s, lambda what, *_, large=False: some.append(what) if (large or s.ppb < 512) and (not WANTED or what in WANTED) else None)
    return some


def run(job):
    """All parts with one shape. Each has a storage of its own and begins with the same random numbers whatever was before it, and how far it gets does not depend on how
    busy the computer is (clock() in storage_sim.py). So what has failed can be repeated alone: PARTS=dying, or several with commas between them"""
    name, only = job
    mine = parts_of(name)
    random.seed('%s %s' % (name, only or seed))
    s, where = Shape(name), collections.Counter()
    if only:
        s.recording(clock() + 600, 9)
        return s.lines, where
    s.fresh()

    def part(what, share=None, *more, **_):
        if what not in mine: return
        random.seed('%s %s %s' % (name, seed, what))
        s.note, s.weak, s.dead, s.fine = None, (), {}, True
        try: where.update(getattr(s, what.split()[0])(*[] if share is None else [clock() + seconds * share], *more) or ())
        except Exception as e:                                      # the others have to say something, too
            lines = ' '.join('%s:%d' % (f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[1:])
            s.ok('%s: broken off by %s %s (%s)' % (what, type(e).__name__, str(e)[:700], lines), False)

    parts(s, part)
    return s.lines, where


if __name__ == '__main__':
    jobs = [(name, None) for name in sys.argv[5:] or SHAPES] + ([] if sys.argv[5:] else ONCE)
    total, bad, tried = collections.Counter(), 0, {name: parts_of(name) for name, only in jobs if not only}
    for name, some in tried.items(): print('%s: %d of its parts%s' % (name, len(some), ': ' * bool(some) + ', '.join(some) if WANTED else ''), flush=True)
    if unknown := [w for w in WANTED if not any(w in some for some in tried.values())]: sys.exit('FAILED: with no shape here is there a part called %s (PARTS: names with commas between them)' % ' or '.join(map(repr, unknown)))
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get('JOBS', 3))) as pool:
        for lines, where in pool.map(run, jobs):
            print('\n'.join(lines), flush=True)
            total.update(where)
            bad += sum(l.startswith('FAIL') for l in lines)
    print('the power went away: ' + ', '.join('%s %s %d' % (*k, n) for k, n in sorted(total.items()) if n))
    print('FAILED: %d' % bad if bad else 'passed, seed %d' % seed)
    sys.exit(bool(bad))
