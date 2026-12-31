"""The player's built-in storage as a model, for the tests: flash chips that obey the rules of real ones, their
controller, and a processor that runs the player's boot program and then the finished system.

The boot program is the player's own and not part of this project (tools/parts.py unpacks it).
Needs the unicorn module."""
import os, random, struct, subprocess
from emulator import watch
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

BREC, FROM, END, COPY = 0x10e900, 0x113900, 0x1163d0, 0x205000
MOVED = COPY - FROM             # the driver, while the system runs
BOOT = 5                        # blocks of the boot program
IMG, IMG_AT = 4, 5              # blocks of the firmware image, which is there twice, and the sector it starts with
PLACES = 0x203720               # for each chip 20 bytes: block and page of its directory, of its lists, ...
CHIP = 10000                    # block numbers from one chip to the next
BUF = 0x10a000                  # memory for what is read and written
MEMORY = ((0x100000, 0x50000), (0x158000, 0x8000), (0x200000, 0x8000), (0x300000, 0x8000), (0xc0000000, 0x200000), (0xe0000000, 0x100000))
STACK = 0x117f00
READS, WRITES, TRIES, NOTED = range(4)  # nand_writes in nand.h
REC, LAST = 0x137e00, 0x137e80          # crash.h
CLOCK, PLL = 0xc0001010, 0xc0000110     # of the controller, the crystal's or that of the PLL; and what the PLL gives


class Off(Exception):
    """The power went away."""


class Stuck(AssertionError):
    """The boot program waits for ever."""


def symbols(elf):
    out = subprocess.check_output(['arm-none-eabi-nm', elf], text=True)
    return {l.split()[-1]: int(l.split()[0], 16) for l in out.splitlines() if len(l.split()) == 3}


def own_fs(elf):
    """where the system has the file system of the built-in storage: the second of two. It asks that one whether something is to be undone there"""
    at, size = next(l.split()[:2] for l in subprocess.check_output(['arm-none-eabi-nm', '-S', elf], text=True).splitlines() if l.endswith(' store_fs'))
    return int(at, 16) + int(size, 16) // 2


LIES = 'nothing', 'a wrong bit', 'a wrong bit further on', 'other extra bytes', 'cannot be read'


class Flash:
    """Pages of data with their eight extra bytes, by block and page."""
    def __init__(self, spp, ppb):
        self.spp, self.ppb, self.per = spp, ppb, spp * ppb   # sectors in a page, pages in a block, sectors in a block
        self.p, self.fail, self.nearly = {}, set(), set()    # fail: cannot be read; nearly: emptied, but for a few bits
        self.torn = set()                                    # blocks that the power went away with, when the system wrote what tells a good one from a bad one
        self.spoilt = set()                                  # the same when the boot program was at it: nobody can protect those, see docs/dev/store.md
        self.dying = {}                                      # those that are worn out
        self.margin = lambda chip: 1                         # so many blocks of a chip can become bad before the disk gets smaller
        self.anew = 0                                        # so many times the boot program has written a directory: then it makes all tables anew
        self.weak = 0                                        # so many reads need a second try
        self.tries = 0                                       # each page needs so many more
        self.top, self.wrong = {}, []                        # last page written; what no real chip would allow
        self.table = []                                      # the blocks of the firmware image
        self.filled = set()                                    # blocks whose last page but one this system has written
        self.programs = self.erases = 0
        self.theirs = []                                     # the same of the boot program and the original system
        self.boots = []                                      # what the boot program has written: block, page, kind
        self.unseen = None                                   # a page that it has written in this start, and the chip has refused: it does not look
        self.nothing = .15                                   # how often nothing at all is left of a page that was refused
        self.board = None
        self.cut, self.way, self.last = None, None, None     # steps until the power goes away; what that leaves, or None: by chance; where
        self.later = False                                   # those of the boot program do not count
        self.refuses = lambda what, block, page: False       # blocks that are worn out
        self.no = self.known = 0                             # how often something was refused, or done in another way; and until the last start that went well
        self.hard, self.hardens = {}, lambda block, page: None   # pages with {KB: with which try it can be read, or None: never}; those that become like that when written
        self.lies = lambda what, block, page: None           # a chip that is not like this one: LIES, and it says that all went well
        self.steps = []                                      # what the system wrote or emptied: 1 or 2, block, page, extra bytes
        self.battery = 800                                   # as the player measures it

    def copy(self, **changes):
        f = Flash.__new__(Flash)
        f.__dict__ = {**self.__dict__, **changes}
        return f

    def twin(self):
        """another one with the same in it"""
        return self.copy(p=dict(self.p), top=dict(self.top), wrong=list(self.wrong), theirs=list(self.theirs), fail=set(self.fail), nearly=set(self.nearly), torn=set(self.torn), spoilt=set(self.spoilt), filled=set(self.filled), hard=dict(self.hard), steps=[], boots=[])

    def off(self, what, block, page, new=None):
        """Another step. True: the power went away with it, before it began, after it, or in the middle."""
        if self.cut is None or self.later and not self.board.moved:
            return False
        self.cut -= 1
        if self.cut >= 0:
            return False
        how, looks = self.way or (random.choice(('before', 'after', 'half')), random.randrange(4))
        doubt = how == 'half' and (page < 2 if what == 'program' else 0 < looks < 3)     # a good block or a bad one?
        if doubt and self.board.moved and self.two_faults(block, page, new):
            doubt = False
            if not self.margin(block // CHIP): how = 'before'
        if not self.board.moved: self.torn.clear()
        if doubt: (self.torn if self.board.moved else self.spoilt).add(block)
        self.last = what, block, page, how, 'system' if self.board.moved else 'boot program'
        if what == 'program' and how != 'before':
            if how == 'half':                                # what it says of itself may look right all the same
                new = random.randbytes(self.spp * 512), (new[1], new[1], random.randbytes(8), b'\xff' * 8)[looks]
                self.fail.add((block, page))
            self.p[block, page] = new
            self.top[block] = max(page, self.top.get(block, -1))
        elif what == 'erase' and (how == 'after' or how == 'half' and looks == 3):
            pages = self.empty(block)
            if how == 'half':
                for q in pages:
                    self.p[block, q] = b'\xff' * (self.spp * 512), b'\xff' * 8
                    self.fail.add((block, q))
                    self.nearly.add((block, q))
        elif what == 'erase' and how == 'half' and looks:
            for q in [q for q in range(self.ppb) if (block, q) in self.p]:
                self.p[block, q] = random.randbytes(self.spp * 512), (self.p[block, q][1], random.randbytes(8))[looks - 1]
                self.fail.add((block, q))
        return True

    def two_faults(self, block, page, new):
        """A block of the lists has died, so none is valid; and now the power goes away with the first page that says so, or with the second one of the list
        that took its place. Nothing protects the disk of a chip without a block to spare from that: see docs/dev/store.md. The same with the second page of
        the first list, or of a part of the map, if there is no block that it could move to before: that is once in the life of a chip."""
        if block in self.dying: return not self.counts(block // CHIP)
        kind = new[1][1] >> 4 if page == 1 and new else 0
        if kind in (11, 12) and not self.spare(block // CHIP): return True
        return kind in (9, 11, 12) and any(b // CHIP == block // CHIP and b % CHIP < 64 + self.board.blocks // 256 for b in self.dying)

    def spare(self, chip):
        """does the last list of logs that was right name an empty block that the lists can move to? (keep_spare() in nand.c)"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            for page in range(self.top.get(block, -1), -1, -1):
                data, extra = self.p.get((block, page), (b'', bytes(8)))
                if extra[1] >> 4 != 12: break
                if (block, page) not in self.fail and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8:
                    blocks, emptied = (struct.unpack('<40H', data[at:at + 80]) for at in (128, 208))
                    if any(b < 64 + self.board.blocks // 256 and n <= 0x7ffd for b, n in zip(blocks, emptied)): return True
                    break
        return False

    def empty(self, block):
        pages = [q for q in range(self.ppb) if self.p.pop((block, q), None)]
        self.fail -= {(block, q) for q in pages}
        self.nearly -= {(block, q) for q in pages}
        for q in pages: self.hard.pop((block, q), None)
        self.torn.discard(block); self.spoilt.discard(block); self.filled.discard(block)
        self.top[block] = -1
        return pages

    def lie(self, how, at, new):
        """what is there after such a step"""
        data, extra = bytearray(new[0]), bytearray(new[1])
        if how == 'a wrong bit': data[random.randrange(1024)] ^= 1 << random.randrange(8)
        if how == 'a wrong bit further on': data[random.randrange(1024, len(data))] ^= 1 << random.randrange(8)
        if how == 'other extra bytes': extra[random.randrange(8)] ^= 1 << random.randrange(8)
        if how == 'cannot be read':
            self.fail.add(at)
            if random.random() < .7: data[:1024] = random.randbytes(1024)
        if how != 'nothing': self.p[at] = bytes(data), bytes(extra); self.top[at[0]] = max(at[1], self.top.get(at[0], -1))
        self.lied = at

    def counts(self, chip, but=None):
        """is there a list of logs in this chip that is valid, and not in this block?"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            at = block, self.top.get(block, -1)
            if block == but or at not in self.p or at in self.fail: continue
            data, extra = self.p[at]
            if extra[1] >> 4 == 12 and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8: return True
        return False

    def logs(self, chip):
        """the blocks that the list of logs of this chip names, if it is valid"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            data, extra = self.p.get((block, self.top.get(block, -1)), (b'', bytes(8)))
            if extra[1] >> 4 == 12 and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8:
                return [chip * CHIP + entry[1] for entry in struct.iter_unpack('<4H', data[:112]) if entry[0] != 0xffff]
        return []

    def marked(self, at):
        """One of the lists is written. Around that time none of them counts, and if the power goes away the boot program makes them all anew. If it
        then finds a block that is one newer than another one with the same number and has its last page, it merges the two at once, and writes to
        an address that it has not set yet. And a block with a first page that was not finished may look like a bad one to it: the disk gets smaller.
        But when the list of logs moves to another block, the old one counts until the new one does. A log that the original system or the boot program has
        filled to its last page, with a table there, is their own flaw: it is like that until it is copied."""
        if at[1] < 3 and self.counts(at[0] // CHIP, at[0]): return
        chip, found = at[0] // CHIP * CHIP, {}
        kind = lambda block: self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4
        self.wrong += [('a list is written while block %d can look like a bad one' % block, at) for block in self.torn
                       if block // CHIP * CHIP == chip and not self.refuses('erase', block, 0) and kind(block) != 9]     # that of the directory: once in the life of a chip
        for block in range(chip, chip + self.board.blocks):
            extra = self.p.get((block, 0), (0, bytes(8)))[1]
            if extra[1] & 0xf8 == 0x48: found.setdefault(extra[2:4], []).append((block, extra[5] >> 4))
        for same in found.values():
            for block, count in same:
                for other, older in same:
                    if count == older + 1 & 15 and self.p.get((block, self.ppb - 1), (0, b'\0\xd0'))[1][1] >> 4 != 13:
                        self.wrong.append(('a list is written while block %d is complete and %d still there' % (block, other), at))

    def program(self, block, page, new):
        """0 = done, 1 = refused"""
        at = block, page
        if self.board and self.board.moved and new[1][1] >> 4 in (9, 11, 12): self.marked(at)
        if self.board and self.board.moved and new[1][1] >> 4 == 13 and page == self.ppb - 1: self.wrong.append(('a table as the last page', at))
        if self.board and self.board.moved and page == self.ppb - 2:
            self.filled.add(block)
            if block in self.logs(block // CHIP): self.wrong.append(('the last page but one goes into a log', at))
        if self.board and self.board.moved and new[1][1] >> 4 == 12:    # when the boot program ends a log like that at the next start, it loses its 8 MB: docs/dev/store.md
            logs = struct.unpack('<56H', new[0][:112])
            self.wrong += [('a list names a log that this system has filled to page %d' % last, at) for number, log, last, _ in zip(*[iter(logs)] * 4)
                           if number != 0xffff and last != 0xffff and last >= self.ppb - 2 and block // CHIP * CHIP + log in self.filled]
        if self.board and not self.board.moved: self.boots.append((block, page, new[1][1] >> 4)); self.anew += new[1][1] >> 4 == 9
        lie = self.board and self.board.moved and self.lies('program', block, page)
        if lie: self.no += 1; self.steps.append((1, block, page, new[1])); self.lie(lie, at, new); return 0
        if self.board and self.board.moved: self.steps.append((1, block, page, new[1]))
        if at in self.nearly:
            self.nearly.discard(at); self.fail.discard(at); del self.p[at]
        elif not page and not new[1][0]:
            pass                                             # the mark of a bad block wipes what is there
        elif at in self.p:
            self.wrong.append(('written twice', at))
        elif page < self.top.get(block, -1):
            self.wrong.append(('out of order', at))
        elif page > self.top.get(block, -1) + 1:
            self.wrong.append(('a page left out before', at))    # this kind of flash does not keep what comes behind it
        self.top[block] = max(page, self.top.get(block, -1))
        self.programs += 1
        refused = self.refuses('program', block, page)
        self.no += bool(refused)
        if refused and self.board and not self.board.moved: self.unseen = at
        if refused and random.random() < self.nothing: return 1
        if refused:                                          # some of its kilobytes are wrong
            data = bytearray(new[0])
            for k in range(0, len(data), 1024):
                if random.random() < .5:
                    data[k:k + 1024] = random.randbytes(1024)
            new = bytes(data), random.randbytes(8) if random.random() < .3 else new[1]
            self.fail.add(at)
        self.p[at] = new
        if hard := self.hardens(block, page): self.hard[at] = hard
        return int(refused)

    def erase(self, block):
        self.erases += 1
        if self.board and self.board.moved: self.steps.append((2, block, 0, b''))
        lie = self.board and self.board.moved and self.lies('erase', block, 0)
        if lie:
            self.no += 1
            there = [q for q in (0, self.ppb - 1) if (block, q) in self.p]
            self.lied = block, min(there, default=0)
            if lie == 'nothing' and there: return 0
            self.empty(block)                                # but for one page
            self.lied = block, (q := random.choice((0, self.ppb - 1)))
            self.p[block, q], self.top[block] = (b'\xff' * (self.spp * 512 - 1) + b'\xfe', b'\xff' * 8), q
            if lie == 'cannot be read': self.fail.add((block, q))
            return 0
        if self.refuses('erase', block, 0):
            self.no += 1
            self.fail |= {(block, q) for q in range(self.ppb) if (block, q) in self.p}
            return 1
        self.empty(block)
        return 0


class Board:
    """The processor, its memory, and the storage controller as far as the driver uses it."""
    def __init__(self, flash, syms, boot):
        self.f, self.syms, flash.board, flash.unseen, self.stopped = flash, syms, self, None, 0
        self.page, self.has, self.status, self.ms, self.moved, self.before, self.nth, self.refused, self.dead = 0, 0, 0x512, 0, False, None, 0, 0, False
        self.busy = None                                            # what the chip was told to do, until somebody waits for it
        self.levels = {}                                            # what the chip is told before it tries again
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        for at, size in MEMORY + ((0x7ff0000, 0x1000),):
            u.mem_map(at, size)
        u.mem_write(BREC, boot)
        u.mem_write(0x200000, b'\x5a' * 0x8000); u.mem_write(0x300000, b'\xaa' * 0x8000)   # as the boot program leaves them
        for hook, do, those in (UC_HOOK_MEM_WRITE, self.wr, (0xc0150018, 0xc0150038, 0xc0070404)), (UC_HOOK_MEM_READ, self.rd, (0xc0150010, 0xc0070404)):
            for a in those: watch(u, hook, do, a, a + 3)                    # the other registers only keep what is written to them
        for do, a in (self.emptying, 0x11471e), (self.level, 0x1162e0):     # where the driver has a block emptied, and tells the chip how to try again
            for a in (a, a + MOVED): u.hook_add(UC_HOOK_CODE, do, begin=a, end=a)
        u.hook_add(UC_HOOK_CODE, self.fill, begin=0x11899a, end=0x11899a)
        for a in (0x115b7a, 0x115cd6): u.hook_add(UC_HOOK_CODE, self.stuck, begin=a, end=a)     # nand.c lets the system's copy of the driver go on there
        self.w(0xc0150004, struct.pack('<I', self.status))
        self.w(0xc0150039, b'\1'); self.w(0xc015003c, b'\x3f')      # the chip knows second tries
        self.w(CLOCK, struct.pack('<I', 0x10))                      # the crystal's, as the boot programs leave it
        self.w(0xc001003c, struct.pack('<I', flash.battery))
        self.w(0xc0150000, b'\5\1\0\0'); self.w(0x2036ac, b'\5\1\0\0')  # its control word as long as no chip is selected
        self.chips = 4

    def w(self, at, data): self.u.mem_write(at, bytes(data))
    def r(self, at, n): return bytes(self.u.mem_read(at, n))
    def r16(self, at, n=1): return struct.unpack('<%dH' % n, self.r(at, 2 * n))
    def r32(self, at): return struct.unpack('<I', self.r(at, 4))[0]

    KEPT = 'page', 'has', 'status', 'ms', 'before', 'nth', 'refused'

    def moment(self):
        """everything as it is now between two calls, to come back to it"""
        return [(at, self.r(at, n)) for at, n in MEMORY], [getattr(self, k) for k in self.KEPT], dict(self.levels), self.f.twin()

    def again(self, moment):
        memory, kept, levels, flash = moment
        for at, data in memory: self.w(at, data)
        for k, v in zip(self.KEPT, kept): setattr(self, k, v)
        self.levels, self.f = dict(levels), flash.twin()
        return self.f

    def shape(self, chips, blocks, first=None):
        """what the boot program found out about the chips; first: the sector the map begins with"""
        f, cfg, self.chips, self.blocks = self.f, bytearray(32), chips, blocks
        struct.pack_into('<BBBBB', cfg, 8, chips, 1, 40, f.spp, f.spp)
        image = len(f.table)
        struct.pack_into('<H', cfg, 14, image)
        struct.pack_into('<IHHHHHH', cfg, 16, first or image * f.per, f.ppb, f.ppb, f.ppb, blocks, blocks, 0x23)
        self.w(0x203770, cfg)
        self.w(0x203800, struct.pack('<%dH' % image, *f.table)); self.w(0x2037bc, struct.pack('<I', 0x203800))
        self.w(0x203698, b'\1\0\xff\xff'); self.w(0x203708, b'\3'); self.w(0x20361c, struct.pack('<I', IMG_AT * 512))
        self.w(0x203710, struct.pack('<3I', 0x11639d, 0x116375, 0x116345))
        self.w(0x20370c, struct.pack('<I', 0x10e901)); self.w(0x20369c, b'\7\7')

    def system(self, folder):
        """from the boot program to the system: start.s moves the driver and wipes the rest"""
        for at, part in ((0x120000, 'a02os.bin'), (0x300000, 'more.bin'), (0x200000, 'side.bin')):
            if os.path.exists(os.path.join(folder, part)):          # older versions have fewer parts
                self.w(at, open(os.path.join(folder, part), 'rb').read())
        if 'nand_aside' in self.syms: self.starts = self.r(self.syms['__codec_start'], self.syms['__codec_most'])
        self.stops = {self.syms['main']: None, self.syms['sd_init']: 1, self.syms['clock_ms']: 'ms', self.syms['lasting']: 0, self.syms['rtc_keep']: 0}
        for a in self.stops:
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=a & ~1, end=a & ~1)
        self.w(PLL, struct.pack('<I', 96 // 6 | 128))
        self.call(0x120000, sp=0x11ff00)
        self.moved = True
        assert self.r(FROM, 16) == b'\xac\x57' * 8, 'the driver is still there'
        self.u.hook_add(UC_HOOK_CODE, self.words, begin=0x114caa + MOVED, end=0x114caa + MOVED)

    def by_crystal(self, what):
        """nothing but reading a page may go by a higher clock"""
        if self.moved and self.r32(CLOCK) & 0x300: self.f.wrong.append(('by the clock of the PLL', what))

    def words(self, u, a, n, _):
        """here the driver loads the extra bytes of a page as two words: a real processor stops if they are not at the address of one"""
        if u.reg_read(UC_ARM_REG_R3) & 3: self.f.wrong.append(('extra bytes at an odd place', hex(u.reg_read(UC_ARM_REG_R3))))

    def stub(self, u, a, n, _):
        r = self.stops[a]
        self.ms += 1
        if r is not None:
            u.reg_write(UC_ARM_REG_R0, self.ms if r == 'ms' else r)
        u.reg_write(UC_ARM_REG_PC, 0x7ff0001 if a == self.syms['main'] else u.reg_read(UC_ARM_REG_LR))    # start.s never comes back from main

    def rd(self, u, _, a, n, v, __):
        a &= ~3
        if a == 0xc0150010: self.by_crystal('how did it go?'); self.w(a, struct.pack('<I', 0x40 | self.refused)); self.busy = None
        if a == 0xc0070404: self.w(a, bytes(4))

    def fill(self, u, a, n, _):
        """the boot program fills memory byte by byte, and spends most of a start with that"""
        to, n, value = (u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        self.w(to, bytes([value & 255]) * n)
        u.reg_write(UC_ARM_REG_R0, 1); u.reg_write(UC_ARM_REG_R1, 0); u.reg_write(UC_ARM_REG_R3, to + n)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def stuck(self, u, a, n, _): self.stopped = a; u.emu_stop()

    def level(self, u, a, n, _): self.levels[u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1)

    def emptying(self, u, a, n, _):
        block = self.page // self.f.ppb
        if self.f.off('erase', block, 0): self.dead = True; u.emu_stop()
        else: self.refused, self.busy = self.f.erase(block), ('emptying', block)

    @staticmethod
    def ram(a):
        """the controllers know the same memory under other addresses"""
        return a - 0xfe00000 if 0x10000000 <= a < 0x10008000 else a - 0x17d00000 if 0x18000000 <= a < 0x18008000 else a

    def taken(self, a, n):
        """what a controller reads from the memory; nothing of interest past the end of the part at 0x200000"""
        have = min(n, 0x208000 - a) if 0x200000 <= a < 0x208000 else n
        return self.r(a, have) + b'\xcc' * (n - have)

    def wr(self, u, _, a, n, v, __):
        f = self.f
        if a == 0xc0150018:                                         # the page; and which chip is meant
            on = self.r32(0xc0150000) >> 3 & 15
            if on not in (1, 2, 4, 8)[:self.chips]:
                (f.wrong if self.moved else f.theirs).append(('not one chip that is there', on))
            self.page = v + {2: 1, 4: 2, 8: 3}.get(on, 0) * CHIP * f.ppb
            return
        if a == 0xc0150038:                                         # it reads a page, and has that until the next one, whatever goes to it in between
            order = self.r32(0xc0150020)
            if v & 1 and order == 0x3000: self.has = self.page
            elif v & 1: self.by_crystal(hex(order))
            return
        if not v & 1:
            return
        how, _, src, _, dst, _, n = struct.unpack('<7I', self.r(0xc0070400, 28))
        src, dst = self.ram(src), self.ram(dst)
        at = divmod(self.page, f.ppb)
        column = self.r16(0xc0150014)[0] >> 9
        if how == 0x20000:                                          # the driver copies memory with it too
            if src < dst < src + n:                                 # word after word: the first ones spread, which fills a table
                self.w(dst, (self.r(src, dst - src) * (n // (dst - src) + 1))[:n])
            else:
                self.w(dst, self.r(src, n))
        elif how == 0x9800:
            assert dst == 0xc0150010, 'where does it go?'
            self.by_crystal('writing')
            page = self.taken(src, n), self.r(0xc015004c, 8)
            if n != f.spp * 512 or column:
                f.wrong.append(('part of a page', at))
            if src & 3 or not (0x100000 <= src < 0x138000 or 0x200000 <= src < 0x208000):
                f.wrong.append(('out of reach of the controller', hex(src)))
            if at[0] % CHIP >= self.blocks:                         # nobody knows which page that would be
                (f.wrong if self.moved else f.theirs).append(('past the end of the chip', at)); self.refused = 0; return
            if f.off('program', *at, page):
                self.dead = True; u.emu_stop(); return
            known = len(f.wrong)
            self.refused, self.busy = f.program(*at, page), ('writing', *at)
            if not self.moved:                                      # the boot program is as it is
                f.theirs += f.wrong[known:]
                del f.wrong[known:]
        else:
            assert how == 0x98 and src == 0xc0150010, 'not a read'
            assert 0x100000 <= dst < 0x138000 or 0x200000 <= dst < 0x208000 or dst == 0x148000 and not self.moved, hex(dst)
            assert n <= 1024 or dst != self.syms.get('scratch', 0x207b00), 'more than fits'
            if at[0] % CHIP >= self.blocks: (f.wrong if self.moved else f.theirs).append(('read past the end of the chip', at))
            at = divmod(self.has, f.ppb)
            data, extra = f.p.get(at, (b'\xff' * (f.spp * 512), b'\xff' * 8))
            if self.moved and self.r32(CLOCK) & 0x300:                  # what needs another level is not right by a higher clock either. But that is none of its tries
                again, self.before, self.nth = at in f.p and max(f.weak, f.tries) > 0, None, 0
            else:
                again, f.weak = f.weak > 0 and self.before != at, f.weak - (self.before != at and at in f.p)
                self.nth, self.before = self.nth + 1 if self.before == at else 0, at
                again = at in f.p and (again or self.nth < f.tries)
            self.status = 0x3f0512 if at in f.fail or again else 0x512 if at in f.p else 0x012
            bits = bytearray((sum(at) + k) % 5 for k in range(16))  # how many were wrong in each KB, 63: too many
            level = self.levels.get(0x89, 0) + 4 * self.levels.get(0x93, 0)
            for k, needs in f.hard.get(at, {}).items():
                if column <= 2 * k < column + n // 512 and (needs is None or level < needs):
                    data = bytearray(data)
                    for i in random.sample(range(1024), 50): data[1024 * k + i] ^= 1 << random.randrange(8)
                    bits[k - column // 2], self.status = 63, self.status | 0x3f0000
            if at in f.fail or again: bits = b'\x3f' + bytes(15)
            self.w(0xc0150004, struct.pack('<I', self.status))
            self.w(0x130000 if dst == 0x148000 else dst, data[column * 512:][:n])
            self.w(0xc0150039, [(n // 1024 or 1) - 1])
            self.w(0xc015003c, bits)
            self.w(0xc015004c, (extra + b'\xff' * 56)[column // 2 * 4:][:max(4, n // 256)])   # every KB of a page has four of these bytes

    def allow(self, mode):
        """what the system may do to the flash: READS, WRITES or TRIES, see nand.h"""
        if 'nand_try' in self.syms: self('nand_try', mode)
        elif 'nand_writes' in self.syms: self.w(self.syms['nand_writes'], [mode])   # older versions

    def call(self, function, *args, sp=STACK):
        u, self.dead = self.u, False
        for i, v in enumerate(args):
            u.reg_write(UC_ARM_REG_R0 + i, v & 0xffffffff)
        u.reg_write(UC_ARM_REG_SP, sp); u.reg_write(UC_ARM_REG_LR, 0x7ff0001)
        try:
            u.emu_start(function | 1, 0x7ff0000, timeout=900_000_000)  # only for one that never ends: the computer may be busy
        except UcError as e:
            if not self.dead:
                raise SystemExit('FAIL: %s at %#x' % (e, u.reg_read(UC_ARM_REG_PC)))
        if self.dead:
            raise Off
        if self.stopped:
            raise Stuck('the boot program waits for ever')
        assert u.reg_read(UC_ARM_REG_PC) == 0x7ff0000, 'hangs at %#x' % u.reg_read(UC_ARM_REG_PC)
        if self.busy and self.moved: self.f.wrong.append(('the chip is still', *self.busy)); self.busy = None    # the player may restart right after it
        self.by_crystal('between two calls')
        if self.moved and self.r(0x20369c, 1) != b'\7': self.f.wrong.append(('no second tries any more',))
        r = u.reg_read(UC_ARM_REG_R0)
        return r - (1 << 32) if r >> 31 else r

    def __call__(self, name, *args): return self.call(self.syms[name], *args)


class Maker(Board):
    """A start of the player until the boot program has found its tables, or made them anew. What it can do then is what the
    original system does, too: it has the same driver."""
    def __init__(self, flash, syms, boot, chips, blocks):
        super().__init__(flash, syms, boot)
        self.shape(chips, blocks)
        self.w(0x203800, b'\x5a' * 512)                              # where the image is it has to find out itself
        self.w(0x203680, [self.call(0x116116, 2 * IMG) & 0xff])
        self.w(0x203618, [BOOT]); self.w(0x2036a6, struct.pack('<H', 0x1000))
        self.w(0x10e600, b'\x70\x47'); self.w(0x20370c, struct.pack('<I', 0x10e601))
        self.w(0x115216, b'\x70\x47')                               # its messages
        about = bytearray(128)
        about[9], about[42] = flash.spp, 1
        struct.pack_into('<2H', about, 12, flash.ppb, blocks)
        self.w(0x10e700, about); self.w(0x20360c, struct.pack('<I', 0x10e700))
        self.call(0x119c3c)
        assert all(self.call(0x1179a4, z) == 1 for z in range(chips)), 'the boot program gives up'
        self.call(0x1189bc)
        self.call(0x119910)
        self.w(0x115216, boot[0x115216 - BREC:][:2])
        first = 2 * IMG * flash.per
        total = sum(self.r32(0x203728 + 20 * z) for z in range(chips))
        self.user = first + 2 * flash.per                           # the sector the disk begins with, as the driver counts
        self.w(0x203628, struct.pack('<I', first + total)); self.w(0x203638, struct.pack('<I', self.user * 512))

    def save(self, sector, data):
        """as the original system, with a computer on the cable"""
        for at in range(0, len(data), 65536):
            part, where = data[at:at + 65536], 0x120000             # behind the boot program
            self.w(where, part)
            self.call(0x114004, self.user + sector + at // 512, where, len(part) // 512)

    def load(self, sector, count):
        """as it reads: what cannot be read it does not say"""
        where = 0x120000
        self.w(where, b'\x5a' * (count * 512))
        self.call(0x113ac8, self.user + sector, where, count)
        return self.r(where, count * 512)

    def disk(self): return self.r32(0x203628) - self.user           # sectors

    def leave(self):
        """the cable is pulled, or it is switched off"""
        self.call(0x114080, 0)


class Player(Maker):
    """A start of the player: then the finished system takes over. note: what the run before has left for it, see aside()"""
    net = b'Nocturne net\1\0\0\0'                                # what the boot program holds there if it has been given the safety net

    def __init__(self, flash, syms, boot, folder, chips, blocks, mode=WRITES, note=None):
        super().__init__(flash, syms, boot, chips, blocks)
        self.system(folder)
        self.w(LAST, note or bytes(128))
        self.w(0x110700, self.net)
        self.allow(mode)
        self.state = self('nand_init')
        if mode == TRIES: self.allow(READS)                         # as main.c
        self.size = self.r32(syms['nand_sectors'])

    def aside(self):
        """what the system does before it restarts because of the storage: the record of this run, as crash.c finds it then"""
        self.w(self.syms['__codec_start'], self.starts)             # player_start_code()
        self('nand_aside')
        return self.record()

    def tried(self):
        """the end of a trial that writes: trial_storage()"""
        self.w(self.syms['__codec_start'], self.starts)
        self.allow(READS)
        self('nand_tried')

    def record(self): return struct.pack('<2I', 0x4e4f4352, 9) + self.r(REC + 8, 120)     # REC_MAGIC, REPAIRED

    def way_out(self, name, *args):
        """power_sleep, power_leave or power_repair (powermenu.c), up to where the player stops: in which function that is"""
        if not hasattr(self, 'left'):
            still = ('recording', 'rec_stop', 'player_end', 'radio_stop', 'audio_halt', 'guard_off', 'settings_last', 'gfx_paint', 'delay', 'backlight_on', 'bt_power',
                     'chime_play', 'keys_poll')
            ends = 'power_off', 'power_recovery', 'power_reboot_stock', 'power_restart'
            self.stops.update({self.syms[n] & ~1: 0 for n in still})
            for n in still: self.u.hook_add(UC_HOOK_CODE, self.stub, begin=self.syms[n] & ~1, end=self.syms[n] & ~1)
            for n in ends: self.u.hook_add(UC_HOOK_CODE, self.end, n, begin=self.syms[n] & ~1, end=self.syms[n] & ~1)
            self.u.hook_add(UC_HOOK_CODE, self.start_code, begin=self.syms['player_start_code'] & ~1, end=self.syms['player_start_code'] & ~1)
            self.u.ctl_flush_tb()                                   # what has run before would not look for them
        self.left = None
        self.w(0xc0010028, struct.pack('<I', 1 << 30 if self.f.battery > 748 or name == 'power_leave' else 0))   # the cable is in
        self(name, *args)
        return self.left

    def end(self, u, a, n, name):
        self.left = name
        u.reg_write(UC_ARM_REG_PC, 0x7ff0001)

    def start_code(self, u, a, n, _):
        """player_start_code(): the image of this model has no files in it"""
        self.w(self.syms['__codec_start'], self.starts)
        u.ctl_remove_cache(self.syms['__codec_start'], self.syms['__codec_start'] + len(self.starts))
        u.reg_write(UC_ARM_REG_R0, 1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def hurry(self, after):
        """a key is pressed: nand_tidy() gets to know that when it asks so many times"""
        ASK = 0x7ff0100
        if not hasattr(self, 'patient'):
            self.w(ASK, b'\x70\x47')
            self.u.hook_add(UC_HOOK_CODE, self.asked, begin=ASK, end=ASK)
            self.w(self.syms['nand_hurry'], struct.pack('<I', ASK | 1))
        self.patient = after

    def asked(self, u, a, n, _):
        self.patient -= 1
        u.reg_write(UC_ARM_REG_R0, int(self.patient < 0))

    def write(self, sector, data):
        self.w(BUF, data)
        return self('nand_write', sector, len(data) // 512, BUF)

    def read(self, sector, count):
        self.w(BUF, b'\x5a' * (count * 512))
        return self.r(BUF, count * 512) if self('nand_read', sector, count, BUF) == 0 else None


def factory(spp, ppb, chips, blocks, syms, boot, image=None, bad=()):
    """as it leaves the factory: the boot program puts its lists right behind itself. image: the blocks of the firmware image, or None:
    then they come next; bad: blocks that the maker of the chips has marked"""
    f = Flash(spp, ppb)
    f.table = image or [0xffff] * 2 * IMG
    def fill(block, extra):
        data = bytes([block]) * (spp * 512)
        for page in range(ppb): f.program(block, page, (data, extra(page)))
    def firmware():
        for i, block in enumerate(f.table): fill(block, lambda page: b'\xff\x40' + struct.pack('<3H', i, page, 0))
    for block in range(BOOT): fill(block, lambda page: b'\xff' * 8)
    f.fail |= set(f.p)                                       # it is written in another way
    for at in [(block, page) for block in bad for page in range(ppb)]:
        f.p[at] = bytes(spp * 512), bytes(8)
        f.fail.add(at); f.top[at[0]] = ppb - 1
    if image: firmware()
    p = Maker(f, syms, boot, chips, blocks)
    if not image:
        f.table = list(p.r16(p.r32(0x2037bc), 2 * IMG))
        firmware()
    f.programs = 0
    return f
