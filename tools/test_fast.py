#!/usr/bin/env python3
"""The built-in storage is read by the highest clock that the driver allows for its chip (read_page() in os/src/nand.c): test_fast.py os/a02os.elf brec.bin [seed]

The model knows here by which clock each page comes, and the chips may take less than the driver believes: always, now and then, or from some moment on, as
old, cold or hot ones might. Everything has to arrive all the same, and right. After a few failures the player has to go on by the crystal's clock. That
nothing but reading ever goes by a higher one is looked after in storage_sim.py, by all tests of the storage. The start is that of the player's own boot
program, which is not part of this project (tools/parts.py unpacks it)."""
import os, random, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from storage_sim import CLOCK, IMG_AT, PLL, READS, REC, BUF, WRITES, Player, factory, symbols
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

elf, boot = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
syms, folder = symbols(elf), os.path.dirname(elf)
CHIPS, SPP, PPB, BLOCKS = 2, 32, 128, 400
GO, LIMIT, PROCESSOR, SCRATCH = 0xc0070404, 0x20378e, 0xc0001000, 0x207b00
BITS, MANY = 0xc015003c, 24                                         # so many were corrected in each KB of the last read; and a page with that many is weak
fails = 0


def ok(what, good):
    global fails
    print(('ok    ' if good else 'FAIL  ') + what)
    fails += not good


class Timed(Player):
    """mhz: the processor's speed; limit: what the driver's table says about the chip, in MHz; bad(): does it fail now, if the clock is higher than the crystal's?
    How it does that: with some of the bits wrong, or it does not answer at all, so that the page seems to be an empty one. many(): or is it right, but only
    just? old: pages that are weak by any clock, and how many bits are wrong in a KB of them."""
    def __init__(self, flash, mhz=96, limit=35, bad=lambda: False, mode=READS, mute=False, many=lambda: False):
        self.came, self.failed, self.hit, self.blamed, self.bad, self.mute, self.many, self.old = [], 0, 0, None, lambda: False, mute, lambda: False, {}
        super().__init__(flash, syms, boot, folder, CHIPS, BLOCKS, mode)
        for at, v in (PLL, mhz // 6 | 128), (PROCESSOR, 3): self.w(at, struct.pack('<I', v))
        self.w(LIMIT, bytes([limit]))
        self.u.hook_add(UC_HOOK_CODE, self.comes, begin=syms['read_it'] & ~1, end=syms['read_it'] & ~1)
        self.u.ctl_flush_tb()                                       # the start has run there already: only now the emulator looks for that
        self.came, self.failed, self.hit, self.bad, self.many = [], 0, 0, bad, many
        self.noted()

    def noted(self):
        """what the health record (os/src/crash.h) says since the last look: so many pages were only right by the crystal's clock; and does it go on without the other?"""
        was, self.said = getattr(self, 'said', 0), self.r16(REC + 10)[0]
        return self.said - was & 0xff, self.said > 0x7fff

    def comes(self, u, a, n, _): self.came.append((self.r32(u.reg_read(UC_ARM_REG_R0)) == SCRATCH, self.clock()))   # is it only a look at what a page says of itself?

    def clock(self):
        c = self.r32(CLOCK)
        return ((self.r32(PLL) & 127) * 6 if c & 0x300 == 0x200 else 24) / (1 << (c & 3))

    def wr(self, u, k, a, n, v, d):
        f, at, high = self.f, divmod(self.has, self.f.ppb), self.clock() > 24
        if a != GO or not v & 1 or not self.moved or self.r32(0xc0070400) != 0x98 or at not in f.p or at in f.fail: return super().wr(u, k, a, n, v, d)
        own = self.old.get(at, 0)
        bad, many = high and (own > 36 or self.bad()), high and self.many()
        if not own and (bad or many):
            self.failed += self.hit != len(self.came) and at != self.blamed     # a read has up to three parts; and the driver blames the clock for a page only once in a row
            self.hit, self.blamed = len(self.came), at
        if not bad:
            super().wr(u, k, a, n, v, d)
            if own or many: self.w(BITS + random.randint(0, self.r(BITS - 3, 1)[0]), [own or random.randint(MANY, 40)])
            return
        kept = f.p[at]
        if self.mute: del f.p[at]
        else: f.fail.add(at)
        super().wr(u, k, a, n, v, d)
        f.p[at] = kept
        f.fail.discard(at)
        if not self.mute: self.w(self.ram(self.r32(0xc0070410)) + random.randrange(self.r32(0xc0070418) // 4) * 4, random.randbytes(4))   # nobody may use that

    def seen(self):
        """the most bits that had to be corrected in a KB of what was read last: so the system sees it, too"""
        return max(self.r(BITS, self.r(BITS - 3, 1)[0] + 1))

    def reads(self, pages):
        """These pages of the disk; are they right, and all by the rules? How many reads by a higher clock than the crystal's; and which clocks there were, but for the
        looks at what a page says of itself: those go by the crystal's"""
        self.came, self.failed, self.hit, right = [], 0, 0, True
        for page in pages: right &= self.read(page * SPP, SPP) == held[page]
        return right and not self.f.wrong and all(c == 24 for look, c in self.came if look), sum(c > 24 for _, c in self.came), {c for look, c in self.came if not look}


def disk():
    """some blocks at the beginning with something in them"""
    f = factory(SPP, PPB, CHIPS, BLOCKS, syms, boot)
    p = Player(f, syms, boot, folder, CHIPS, BLOCKS)
    for page in range(3 * PPB):
        held.append(random.randbytes(SPP * 512))
        p.write(page * SPP, held[page])
    assert not f.wrong, f.wrong[:3]
    return f


seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(1000)
print('seed', seed)
random.seed(seed)
held = []
f = disk()
some = lambda n: random.sample(range(len(held)), n) if n < len(held) else random.choices(range(len(held)), k=n)   # a few of them: none twice

for limit in 50, 35, 24, 18, 12, 6:                                 # 35: the chips of the players known so far. The controller needs four ticks for a byte
    used, good = [], True
    for mhz in 96, 144, 192:
        p = Timed(f.twin(), mhz, limit)
        right, _, now = p.reads(some(10))
        p.came = []
        good &= right and p('nand_system', (IMG_AT // SPP + 1) * SPP, SPP, BUF) == 0 and {c for _, c in p.came} == now and len(now) == 1 and not p.f.wrong
        used += [c / 4 for c in now]
    ok('a chip for %d MHz gets %s, with the processor at 96, 144 and 192, for the disk and for the firmware image' % (limit, ', '.join('%g' % c for c in used)),
       good and len(used) == 3 and max(used) <= limit < 4 * min(used))

everything = b''.join(held)
for name, share in ('any piece of the disk', 0), ('  the same, if one read in fifty fails, whichever part of the piece it is for', .02):
    p = Timed(f.twin(), bad=lambda: random.random() < share)
    good = True
    for i in range(400):
        at, n = random.randrange(len(held) * SPP - 80), random.randint(1, 80)
        good &= p.read(at, n) == everything[at * 512:(at + n) * 512]
    clocks = {c for look, c in p.came if not look}
    ok(name, good and clocks == ({24, 96} if share else {96}) and not p.f.wrong and p.noted() == (p.failed, False) and (p.failed > 5) == bool(share))

for name, how in ('', {'bad': lambda: True}), (', and says nothing at all', {'bad': lambda: True, 'mute': True}), (', or only just', {'many': lambda: True}):
    p = Timed(f.twin(), **how)
    right, high, _ = p.reads(some(8))
    ok('a chip that never takes it%s: every page is right, after a second look' % name, right and high == p.failed == 8 and p.seen() < 5)
    ok('  and after eight pages it goes on without it, for good', p.noted() == (8, True) and p.reads(some(300)) == (True, 0, {24}) and p.noted() == (0, True))

p = Timed(f.twin(), bad=lambda: random.random() < .02)
right, high, _ = p.reads(some(1500))
ok('one that fails now and then: every page is right, all are read fast, and the health record tells how many were not', right and p.failed > 10 and high >= 1500 and p.noted() == (p.failed, False))

p = Timed(f.twin(), bad=lambda: random.random() < .15)
right, high, _ = p.reads(some(600))
ok('one that fails often: every page is right, and it goes on without it', right and p.failed >= 8 and high < 300 and p.noted() == (p.failed, True) and p.reads(some(50)) == (True, 0, {24}))

hot = []
p = Timed(f.twin(), bad=lambda: bool(hot))
cold = p.reads(some(200))
hot.append(1)
ok('one that gets too hot: every page is right', cold[0] and p.failed == 0 and cold[1] >= 200 and p.reads(some(100))[0] and p.failed == 8 and p.noted() == (8, True))

g = f.twin()
p = Timed(g)
where = lambda page: next(at for at, (data, _) in g.p.items() if data == held[page])
*weak, dead = random.sample(range(len(held)), 7)
for i, page in enumerate(weak): g.hard[where(page)] = {random.randrange(16): i + 1}
ok('pages that need another level are read as always', p.reads(weak * 5)[0] and p.noted() == (0, False))
ok('  that is not the fault of the clock, however often', p.reads([q for q in some(20) if q not in (dead, *weak)])[0:3:2] == (True, {96}))
g.hard[where(dead)] = {3: None}
ok('and one that nobody can read is refused, not made up', p.read(dead * SPP, SPP) is None)
ok('  that is not the fault of the clock, however often', {p.read(dead * SPP, SPP) for _ in range(20)} == {None} and p.noted() == (0, False) and p.reads([q for q in some(20) if q not in (dead, *weak)])[0:3:2] == (True, {96}))
empty = next(block for block in range(BLOCKS) if (block, 0) not in g.p)
p.w(BUF + 0x8000, struct.pack('<4I', BUF, BUF + 0x8020, empty, SPP << 16))
ok('an empty page is one, and that is not the fault of the clock either', {p('read_page', BUF + 0x8000) for _ in range(20)} == {255} and p.noted() == (0, False))

p = Timed(f.twin(), many=lambda: random.random() < .03)
right, most = True, 0
for page in some(700): right, most = right and p.read(page * SPP, SPP) == held[page], max(most, p.seen())
ok('one that needs many corrections now and then (%d times): nobody sees more of them than the crystal\'s clock finds' % p.failed, right and most < 5 and p.failed > 8 and p.noted() == (p.failed, False))

p = Timed(f.twin())
old = random.sample(range(len(held)), 41 - MANY)
p.old = {where(page): MANY + i for i, page in enumerate(old)}      # the last ones cannot be read by the higher clock any more
ok('pages that need them by any clock: right, and that is what the system sees', all(p.read(page * SPP, SPP) == held[page] and p.seen() == p.old[where(page)] for page in old * 3))
ok('  the clock is not blamed for them, however often', p.noted() == (0, False) and p.reads([q for q in some(50) if q not in old])[0:3:2] == (True, {96}))

for name, bad in ('no page', lambda: False), ('every page', lambda: True), ('now and then a page', lambda: random.random() < .1):
    p = Timed(f.twin(), bad=bad, mode=WRITES)
    good, now = True, bytearray(everything)
    for i in range(60):
        at, n = random.randrange(len(held) * SPP - 64), random.randint(1, 64)
        now[at * 512:(at + n) * 512] = new = random.randbytes(n * 512)
        good &= p.write(at, new) == 0 and p.read(at, n) == new
    for block in range(4, 34): good &= p.write(block * PPB * SPP, bytes(512)) == 0   # so many places that the first blocks are put in order, page by page
    emptied = p.f.erases
    while p('nand_tidy', 0): pass
    p.came = []
    good &= p('nand_flush') == 0 and all(p.read(page * SPP, SPP) == now[page * SPP * 512:(page + 1) * SPP * 512] for page in range(len(held)))
    ok('saving and putting in order (%d blocks emptied), while %s fails by the higher clock: all is right, and no block is taken for worn out' % (p.f.erases - emptied, name),
       good and p.f.erases - emptied > 5 and (p.failed > 7) == (name != 'no page') and not p.f.wrong and not p.r32(syms['worn']))

print('all passed' if not fails else 'FAILED')
sys.exit(fails > 0)
