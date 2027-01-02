"""The player's built-in storage as a model, for the tests: flash chips that obey the rules of real ones, their
controller, and a processor that runs the player's boot program and then the finished system.

The boot program is the player's own and not part of this project (tools/parts.py unpacks it).
Needs the unicorn module.

With CHIPS=real in the environment the chips do what was measured on those of a player when the power goes away: chips_sim.py. With CHIPS=real:38 a weak last page of a block has that many
wrong bits after a start, with CHIPS=real:level it takes another reading level, and with CHIPS=real:lost nothing can read it. With +rules at the end everything is wrong that the system does and such
chips do not forgive: Cells.broken_rules()."""
import collections, hashlib, os, random, struct, subprocess, zlib
import chips_sim
from emulator import watch
from storage_notes import signed
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

BREC, FROM, END, COPY = 0x10e900, 0x113900, 0x1163d0, 0x205000
MOVED = COPY - FROM             # the driver, while the system runs
BOOT = 5                        # blocks of the boot program
IMG, IMG_AT = 4, 5              # blocks of the firmware image, which is there twice, and the sector it starts with
PLACES = 0x203720               # for each chip 20 bytes: block and page of its directory, of its lists, ...
LOGS = 0x203e00                 # of the chip in memory: 14 times number, block, last page, age; 40 empty blocks; how often each was emptied
CHIP = 10000                    # block numbers from one chip to the next
WORK = [0]                      # so many times this process has read from a chip
ROOM = 8                        # so many pages a log of this system still lacks: each start that is cut off can leave one more there. See TAIL in nand.c
BUF = 0x10a000                  # memory for what is read and written
MEMORY = ((0x100000, 0x50000), (0x158000, 0x8000), (0x200000, 0x8000), (0x300000, 0x8000), (0xc0000000, 0x200000), (0xe0000000, 0x100000))
STACK = 0x117f00
PARTS = (0x107000, 0x112000), (0x12b000, 0x130000)  # the parts of the system that take turns lie somewhere in here, and so does much else
CHIPS = os.environ.get('CHIPS', '')
READS, WRITES, TRIES, NOTED = range(4)  # nand_writes in nand.h
ENDS = 30, 6, 1.5               # so many wrong bits has the last page of a block after the next start if its number can be divided by four, give or take so many, and so many more or less with each reading: Flash.bits()
REC, LAST = 0x137e00, 0x137e80          # crash.h
CLOCK, PLL = 0xc0001010, 0xc0000110     # of the controller, the crystal's or that of the PLL; and what the PLL gives
PINS, PADS = (13, 14, 15), 0xc01c0004   # by these the chips after the first are selected: the boot program has their numbers at 0x207fc0, and the driver reads them there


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


def cells(pages):
    """of the chips as they are on a player, if that was asked for"""
    if not CHIPS: return None
    (how, _, end), rules = CHIPS.removesuffix('+rules').partition(':'), CHIPS.endswith('+rules')
    assert how == 'real' and (not end or end in ('level', 'lost') or end.isdigit() and int(end) <= chips_sim.MOST), 'CHIPS=real, real:38, real:level or real:lost, each also with +rules'
    return chips_sim.Cells(pages, int(end) if end.isdigit() else end or None, rules)


LIES = 'nothing', 'a wrong bit', 'a wrong bit further on', 'other extra bytes', 'cannot be read'


def mixed(old, new, mask):
    """a page written once more over what is there: bits that are the same stay, the others are as in the mask"""
    return bytes(a & b | (a ^ b) & m for a, b, m in zip(old, new, mask))


def clock():
    """Seconds, but only of what the model has to do: a test that goes by them gets as far each time, however busy the computer is, and what fails can be repeated"""
    return WORK[0] / 4200


class Flash:
    """Pages of data with their eight extra bytes, by block and page."""
    def __init__(self, spp, ppb):
        self.spp, self.ppb, self.per = spp, ppb, spp * ppb   # sectors in a page, pages in a block, sectors in a block
        self.p, self.fail, self.nearly = {}, set(), set()    # fail: cannot be read; nearly: emptied, but for a few bits
        self.begun = set()                                   # the power went away with it, and it says of itself that it is empty: the boot program believes that
        self.torn = set()                                    # blocks that the power went away with, when the system wrote what tells a good one from a bad one
        self.stuck = {}                                      # blocks that did not get empty, and what comes of their first page if it is written once more
        self.spoilt = set()                                  # the same when the boot program was at it: nobody can protect those, see docs/dev/store.md
        self.blurred = set()                                 # it went away while they were emptied, and what they say of themselves is anything. As long as a list calls them empty, that is no matter
        self.nameless = set()                                # but these no list names any more, and they look like blocks that were bad from the start
        self.halfway = set()                                 # it went away while they were emptied, and nobody can read all that is left in them. No table may use one of these
        self.meant = {}                                      # it went away with the first page of these, or while they were emptied, and that page says nothing: what it would say
        self.alone = None                                    # this system had to empty the block of a list where it is, as there was none to move to: once in the life of a chip
        self.dying = {}                                      # those that are worn out
        self.margin = lambda chip: 1                         # so many blocks of a chip can become bad before the disk gets smaller
        self.anew = 0                                        # so many times the boot program has written a directory: then it makes all tables anew
        self.weak = 0                                        # so many reads need a second try
        self.tries = 0                                       # each page needs so many more, each with other levels
        self.top, self.wrong = {}, []                        # last page written; what no real chip would allow
        self.table = []                                      # the blocks of the firmware image
        self.filled = set()                                    # blocks this system has written one of the last pages of, see ROOM
        self.programs = self.erases = 0
        self.theirs = []                                     # the same of the boot program and the original system
        self.astray, self.guest = [], False                  # ..and of the boot program alone, until the original system has written something: also of all twins
        self.foreign = False                                 # it was the original system that has written last, and not this one
        self.ends = []                                       # what the boot program has emptied: block, kind of its first page
        self.boots = []                                      # what the boot program has written: block, page, kind
        self.unseen = None                                   # a page that it has written in this start, and the chip has refused: it does not look
        self.nothing = .15                                   # how often nothing at all is left of a page that was refused
        self.board = None
        self.before = set()                                  # pairs() that another system has left: until this one has put them right it is as it was
        self.cut, self.way, self.last = None, None, None     # steps until the power goes away; what that leaves, or None: by chance; where
        self.real = cells(ppb)                               # chips that do what was measured on a player, or None. Then way may also be microseconds, or ('row', n): chips_sim.ROWS
        self.later = False                                   # those of the boot program do not count
        self.cells, self.hurt = 0, []                        # which pages share theirs, or 0: a cut does nothing to an earlier page; and those that were damaged by one: damage()
        self.begins, self.alone_now = None, set()            # the block that this system moves a list to; and those where the old one is gone already
        self.refuses = lambda what, block, page: False       # blocks that are worn out
        self.no = self.known = 0                             # how often something was refused, or done in another way; and until the last start that went well
        self.mute = ()                                          # chips that say nothing any more: no page of them can be read
        self.faint, self.ending = ENDS, {}                      # how weak the last page of a block is: bits(); and what that is for each of them
        self.run = 0                                            # so many starts
        state = random.getstate()[1]
        self.grain = zlib.crc32(repr((state[:3], state[-1])).encode())      # these come from that, so that they change nothing in what else is by chance
        self.pale = {}                                          # pages with so many wrong bits in the first KB, by the crystal's clock and by the PLL's: 40 can be corrected
        self.gives = {}                                         # pages that this system gets others for, so many times: [how often, data or what makes them, extra bytes]. None as the data: it cannot be read
        self.poor = 0                                        # so many wrong bits, three more or less, has each page in the blocks at the front, where the lists are: they wear out first
        self.hard, self.hardens = {}, lambda block, page: None   # pages with {KB: with which try it can be read, or None: never}; those that become like that when written
        self.lies = lambda what, block, page: None           # a chip that is not like this one: LIES, and it says that all went well
        self.steps = []                                      # what the system wrote or emptied: 1 or 2, block, page, extra bytes
        self.battery = 800                                   # as the player measures it
        self.memory = None                                   # what is in the player's memory when it is switched on, or None: by chance

    def copy(self, **changes):
        f = Flash.__new__(Flash)
        f.__dict__ = {**self.__dict__, 'real': self.real and self.real.twin(), **changes}
        return f

    def twin(self):
        """another one with the same in it"""
        return self.copy(p=dict(self.p), top=dict(self.top), wrong=list(self.wrong), theirs=list(self.theirs), fail=set(self.fail), nearly=set(self.nearly), begun=set(self.begun), torn=set(self.torn), hurt=list(self.hurt), alone_now=set(self.alone_now), pale=dict(self.pale), ending=dict(self.ending), gives={at: list(v) for at, v in self.gives.items()}, stuck=dict(self.stuck), spoilt=set(self.spoilt), blurred=set(self.blurred), nameless=set(self.nameless), halfway=set(self.halfway), meant=dict(self.meant), filled=set(self.filled), hard=dict(self.hard), steps=[], boots=[])

    def bits(self, at):
        """So many bits are wrong in the first KB of the last page of a block, 40 can be corrected. Measured on the owner's player, whose chips are healthy: up to 19 right after writing if its number can be divided
        by four, and up to 40 after the next start; few again as soon as there is another page behind it. Any other one has 2 to 4, and never more than 13. A little different with each reading. A chip with 16
        pages in a block has one bit in a cell, and is not like that. With CHIPS=real chips_sim.py knows it"""
        block, page = at
        if self.real: return 0
        if not self.faint or self.ppb <= 16 or self.top.get(block, -1) != page or page + 1 >= self.ppb or at not in self.p: return 4
        def chance(*of): return sum(hashlib.blake2b(repr((self.grain, at, of)).encode(), digest_size=12).digest()) / 255 - 6    # as a normal distribution; the same again if the same is done again
        new, (mean, sigma, noise) = self.p[at], self.faint
        what, bits, asked, run = self.ending.get(at, (None, 0, 0, 0))
        if what is not new: bits, asked, run = min(19, 8 + 3 * chance(self.programs)) if page % 4 == 0 else min(12, 3 + abs(2 * chance(self.programs))), 0, self.run
        elif run != self.run and run >= 0 and page % 4 == 0: bits, run = mean + sigma * chance(self.programs), -1
        self.ending[at] = new, bits, asked + 1, run
        return max(0, round(bits + (noise if run < 0 else noise / 3) * chance(self.programs, asked)))

    def off(self, what, block, page, new=None):
        """Another step. True: the power went away with it, before it began, after it, or in the middle."""
        if self.cut is None or self.later and not self.board.moved:
            return False
        self.cut -= 1
        if self.cut >= 0:
            return False
        if self.real: return self.broken_off(what, block, page, new)
        how, looks = self.way or (random.choice(('before', 'after', 'half')), random.randrange(4))
        there = range(self.ppb) if self.cells else [q for q in range(self.ppb) if (block, q) in self.p]      # a chip may write to all pages before it empties them, also if they are empty
        doubt = how == 'half' and (page < 2 if what == 'program' else 0 < looks < 3 and len(there) > 0)      # a good block or a bad one?
        if doubt and self.board.moved and self.two_faults(block, page, new):
            doubt = False
            if not self.margin(block // CHIP): how = 'before'
        if not self.board.moved: self.spoilt |= self.torn; self.torn.clear()     # a second time in a row, before this system could empty it
        if doubt and not (what == 'program' and self.stand_in(page, new)): (self.torn if self.board.moved else self.spoilt).add(block)
        self.last = what, block, page, how, 'system' if self.board.moved else 'boot program'
        if what == 'program' and how != 'before':
            if how == 'half':                                # what it says of itself may look right all the same
                said, new = new[1], (random.randbytes(self.spp * 512), (new[1], new[1], random.randbytes(8), b'\xff' * 8)[looks])
                self.fail.add((block, page))
                if looks == 2 and not page and block == self.alone: self.blurred.add(block)
                if not page and not self.board.moved: self.meant[block] = said
                if looks == 3: self.begun.add((block, page))
                if self.cells and random.random() < .8: self.damage(block, self.partner(page))
            self.p[block, page] = new
            self.top[block] = max(page, self.top.get(block, -1))
        elif what == 'erase' and (how == 'after' or how == 'half' and looks == 3):
            said, pages = self.p.get((block, 0), (0, None))[1], self.empty(block)
            if how == 'half':
                if pages and said: self.meant[block], self.top[block] = said, pages[-1]
                for q in pages:
                    self.p[block, q] = b'\xff' * (self.spp * 512), b'\xff' * 8
                    self.fail.add((block, q))
                    self.nearly.add((block, q))
        elif what == 'erase' and how == 'half' and looks:
            self.halfway.add(block)
            if looks == 2:
                self.blurred.add(block)
                # A directory that the power went away with at its first change: the boot program has left the block out, see marked(). Now nothing tells it from one that was bad from the start
                if block in self.torn and self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4 == 9: self.nameless.add(block)
            for q in there:
                self.p[block, q] = random.randbytes(self.spp * 512), (self.p.get((block, q), (0, b'\xff' * 8))[1], random.randbytes(8))[looks - 1]
                self.fail.add((block, q))
            self.top[block] = max(self.top.get(block, -1), *there, -1)
        return True

    def partner(self, page):
        """The chip keeps two bits in a cell, and the two belong to different pages: the second one is written some pages after the first. Which one that is, no paper of these chips says.
        Two orders that are common"""
        if self.cells == 1: return 0 if page == 2 else page - 3 if page > 2 and page % 2 == 0 else None      # 0 2, 1 4, 3 6, 5 8, ..
        return page - 4 if page in (4, 5) else page - 6 if page > 7 and page % 4 < 2 else None               # 0 4, 1 5, 2 8, 3 9, 6 12, 7 13, ..

    def damage(self, block, page):
        """The power went away while the other page of the same cells was written: what is in this one goes with it, however long it was there"""
        at = block, page
        if at not in self.p or at in self.fail: return
        data, extra = self.p[at]
        if page < 2:
            # The first two pages tell a good block from a bad one. Of a log, or a copy that is only begun, this system can empty it before the boot program looks at that. When a list has
            # moved to another block, the old one stays until no page can damage these two any more
            if block in self.alone_now and self.board.moved: self.wrong.append(('the only list of its kind, and its first pages can still be damaged', at))
            (self.torn if self.board.moved else self.spoilt).add(block)
            self.blurred.add(block)
        self.hurt.append((at, data, extra))
        self.p[at] = random.randbytes(self.spp * 512), random.choice((extra, random.randbytes(8)))
        self.fail.add(at)

    def broken_off(self, what, block, page, new):
        """the same with chips like those of the player"""
        cut, ours = self.real.draw(what, page, self.way), self.board.moved
        doubt = cut.hurts() and (what == 'program' or any((block, q) in self.p for q in range(self.ppb)))     # a good block or a bad one?
        if doubt and ours and self.two_faults(block, page, new):
            doubt = False
            if not self.margin(block // CHIP): cut = self.real.draw(what, page, 0)
        if not ours: self.spoilt |= self.torn; self.torn.clear()                # a second time in a row, before this system could empty it
        if doubt and not (what == 'program' and self.stand_in(page, new)): (self.torn if ours else self.spoilt).add(block)
        self.last = what, block, page, '%s, %d us' % (cut.how(), cut.us), 'system' if ours else 'boot program'
        self.real.broken_off(self, block, page, new, cut)
        if what == 'erase' and cut.how() == 'half': self.halfway.add(block)
        return True

    def stand_in(self, page, new):
        """The first page of a block that takes the place of one with a list: it says that it holds this list, with a wrong sum. A list was lost before that, so this is the
        second fault. If the boot program then takes that block, its list stays there. A disk that gets smaller by that: see half_a_page() in test_store.py"""
        return not page and new[1][1] >> 4 in (9, 10, 11, 12) and sum(struct.unpack('<512H', new[0][:1024])) & 0xffff != new[1][2] | new[1][3] << 8

    def two_faults(self, block, page, new):
        """A block of the lists has died, so none is valid; and now the power goes away with the first page that says so, or with the second one of the list
        that took its place. Nothing protects the disk of a chip without a block to spare from that: see docs/dev/store.md. The same with the second page of
        the first list, or of a part of the map, if there is no block that it could move to before: that is once in the life of a chip."""
        if block in self.dying: return not self.counts(block // CHIP)
        kind = new[1][1] >> 4 if page == 1 and new else 0
        if kind in (11, 12) and not self.spare(block // CHIP): return True
        return kind in (9, 11, 12) and any(b // CHIP == block // CHIP and b % CHIP < 64 + self.board.blocks // 256 for b in self.dying)

    def spare(self, chip):
        """does the last list of logs that was right name an empty block that the lists can move to? (keep_spare() in nand.c) The original system calls some empty that have songs in them"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            for page in range(self.top.get(block, -1), -1, -1):
                data, extra = self.p.get((block, page), (b'', bytes(8)))
                if extra[1] >> 4 != 12: break
                if (block, page) not in self.fail and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8:
                    blocks, emptied = (struct.unpack('<40H', data[at:at + 80]) for at in (128, 208))
                    songs = lambda b: self.p.get((chip * CHIP + b, 0), (0, bytes(8)))[1][1] >> 4 == 4 or chip * CHIP + b in self.dying     # or it has died since then
                    if any(b < 64 + self.board.blocks // 256 and n <= 0x7ffd and n != 0x7ffc and not songs(b) for b, n in zip(blocks, emptied)): return True
                    break
        return False

    def empty(self, block):
        pages = [q for q in range(self.ppb) if self.p.pop((block, q), None)]
        self.fail -= {(block, q) for q in pages}
        self.nearly -= {(block, q) for q in pages}
        self.begun -= {(block, q) for q in pages}
        for q in pages: self.hard.pop((block, q), None); self.pale.pop((block, q), None); self.gives.pop((block, q), None)
        if self.real: self.real.clean(block)
        self.stuck.pop(block, None); self.torn.discard(block); self.spoilt.discard(block); self.blurred.discard(block); self.nameless.discard(block); self.filled.discard(block); self.halfway.discard(block); self.meant.pop(block, None)
        self.top[block] = -1; self.alone_now.discard(block)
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

    def counts(self, chip, but=None, kind=12):
        """is there a list of logs in this chip, or a directory (kind 9), that is valid, and not in this block?"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            at = block, self.top.get(block, -1)
            if block == but or at not in self.p or at in self.fail: continue
            data, extra = self.p[at]
            if extra[1] >> 4 == kind and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8: return True
        return False

    def only(self, chip, block, kind):
        """is the list of logs, or the directory, that counts in this block, and no newer one in another? A list of logs may have moved with its mark, that is meant to end the old one"""
        others = [b for b in range(chip * CHIP, chip * CHIP + self.board.blocks) if b != block and (b, 0) in self.p and self.p[b, 0][1][1] >> 4 == kind]
        return self.counts(chip, None, kind) and not self.counts(chip, block, kind) and (kind == 9 or not others)

    def at_home(self, block):
        """is the last page of this block a list of logs that is valid, or was it before the one that is being written?"""
        for page in range(self.top.get(block, -1), max(self.top.get(block, -1) - 3, -1), -1):
            data, extra = self.p.get((block, page), (b'', bytes(8)))
            if extra[1] >> 4 == 12 and (block, page) not in self.fail and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8: return True
        return False

    def logs(self, chip):
        """the blocks that the list of logs of this chip names, if it is valid"""
        for block in range(chip * CHIP, chip * CHIP + self.board.blocks):
            if block in self.stuck: continue                    # the list has moved, and its old block did not get empty: the directory names another one
            data, extra = self.p.get((block, self.top.get(block, -1)), (b'', bytes(8)))
            if extra[1] >> 4 == 12 and sum(struct.unpack('<512H', data[:1024])) & 0xffff == extra[2] | extra[3] << 8:
                return [chip * CHIP + entry[1] for entry in struct.iter_unpack('<4H', data[:112]) if entry[0] != 0xffff]
        return []

    def marked(self, at):
        """One of the lists is written. Around that time none of them counts, and if the power goes away the boot program makes them all anew. If it
        then finds a block that is one newer than another one with the same number and has its last page, it merges the two at once, and writes to
        an address that it has not set yet; if all but that one are there, in the start after it. And a block with a first page that was not finished may look like a bad one to it: the disk gets smaller.
        But when the list of logs moves to another block, the old one counts until the new one does. A log that the original system or the boot program has
        filled to its last page, with a table there, is their own flaw: it is like that until it is copied."""
        if at[1] < 7 and self.counts(at[0] // CHIP, at[0]): return
        chip = at[0] // CHIP * CHIP
        kind = lambda block, page=0: self.p.get((block, page), (0, bytes(8)))[1][1] >> 4
        if kind(at[0]) == 9 and kind(at[0], at[1] - 1) == 11: return    # a part of the map lies behind the directory, so none of them counts already: see lost() in nand.c
        torn = [block for block in self.torn if block // CHIP * CHIP == chip and block not in self.nameless and not self.refuses('erase', block, 0) and kind(block) != 9]     # that of the directory: once in the life of a chip
        if torn and not self.spare(chip // CHIP): torn = [block for block in torn if not self.at_home(block)]                                     # the list itself is there, and has to get away
        self.wrong += [('a list is written while block %d can look like a bad one' % block, at) for block in torn]
        for block, other in set(self.pairs(chip)) - self.before:
            if block in self.filled or self.p.get((block, self.ppb - 1), (0, b'\0\xd0'))[1][1] >> 4 != 13:
                self.wrong.append(('a list is written while block %d has its last pages and %d is still there' % (block, other), at))

    def pairs(self, chip):
        """blocks with all of their pages, or all but one, that are one newer than another one with the same number"""
        found = {}
        for block in range(chip, chip + self.board.blocks):
            extra = self.p.get((block, 0), (0, bytes(8)))[1]
            if extra[1] & 0xf8 == 0x48: found.setdefault(extra[2:4], []).append((block, extra[5] >> 4))
        return [(block, other) for same in found.values() for block, count in same for other, older in same
                if count == older + 1 & 15 and self.top.get(block, -1) >= self.ppb - 2]

    def other(self, what):
        """the boot program or the original system has done this"""
        self.theirs += what
        if not self.guest: self.astray += [w for w in what if not w[0].startswith(('read past', 'not one chip'))]      # to read something that is not there does no harm

    def stray(self, block, new):
        """Does this page belong behind the first one of its block? A mark, which is no valid page of any kind, only goes into a block of the lists. The boot program writes the table of
        the last log in the list, and does not look: also if the power went away while this system emptied the log's block, with the copy of all that was in it finished. And a block that was
        put aside is copied like any other if its place is needed: a first page that says so, and only empty ones behind it"""
        if block in self.blurred and not self.board.moved: return ''
        extra, first = new[1], self.meant.get(block) or self.p.get((block, 0), (0, b'\xff' * 8))[1]
        kind, of, lists = extra[1] >> 4, first[1] >> 4, (9, 10, 11, 12)
        valid = extra[0] == 0xff and kind in lists and sum(struct.unpack('<512H', new[0][:1024])) & 0xffff == extra[2] | extra[3] << 8
        if of in lists: return 'a list in the block of another one' if valid and kind != of else ''
        if of == 4 and first[3] >> 4 == 7 and extra == b'\xff' * 8: return ''
        return '' if of == 4 and (kind == 4 and extra[2:4] == first[2:4] or kind == 13) else 'no page for this block'

    def program(self, block, page, new):
        """0 = done, 1 = refused"""
        at = block, page
        self.foreign = self.foreign and not self.board.moved
        if self.board and self.board.moved and new[1][1] >> 4 in (9, 11, 12): self.marked(at)
        if self.board and self.board.moved and new[1][1] >> 4 == 9 and not page & 1 and new[0][72:1024].strip(b'\xff'): self.wrong.append(('a directory names more than there can be', at))
        if self.board and self.board.moved and page > self.ppb - ROOM:
            self.filled.add(block)
            if block in self.logs(block // CHIP): self.wrong.append(('a log is filled to this page', at))
        if self.board and self.board.moved and new[1][1] >> 4 == 9 and not page & 1 and 0 in struct.unpack('<512H', new[0][:1024])[:128]: self.wrong.append(('a directory that names block 0: the boot program does not take it', at))
        if self.board and self.board.moved and new[1][1] >> 4 == 12 and new[1][0] == 255 and not signed(struct.unpack('<144H', new[0][:288])): self.wrong.append(('a list that is not signed', at))
        # when the boot program ends a log like that at the next start, it loses its 8 MB: docs/dev/store.md. A stand-in with a wrong sum may hold anything
        if self.board and self.board.moved and new[1][1] >> 4 == 12 and sum(struct.unpack('<512H', new[0][:1024])) & 0xffff == new[1][2] | new[1][3] << 8:
            logs = struct.unpack('<56H', new[0][:112])
            self.wrong += [('a list names a log that this system has filled to page %d' % last, at) for number, log, last, _ in zip(*[iter(logs)] * 4)
                           if number != 0xffff and last != 0xffff and last > self.ppb - ROOM and block // CHIP * CHIP + log in self.filled]
        if self.board and not self.board.moved and self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4 in (9, 10, 11, 12):
            chip = block // CHIP * CHIP                                 # the next start might have to make all of them anew
            self.other([('a list is written while block %d has its last pages and %d is still there' % pair, at) for pair in self.pairs(chip) if pair[0] in self.filled])
        if self.board and not self.board.moved: self.boots.append((block, page, new[1][1] >> 4)); self.anew += new[1][1] >> 4 == 9
        if page and self.board and (what := self.stray(block, new)): self.wrong.append((what, at))
        if self.board and self.board.moved and not page and new[1][1] >> 4 in (11, 12): self.begins = block
        if self.real and self.real.rules and self.board and self.board.moved: self.wrong += self.real.broken_rules(self, 'program', block, page, new)
        lie = self.board and self.board.moved and self.lies('program', block, page)
        if lie: self.no += 1; self.steps.append((1, block, page, new[1])); self.lie(lie, at, new); return 0
        if self.board and self.board.moved: self.steps.append((1, block, page, new[1]))
        over, twice = None, False
        if at in self.nearly:
            self.nearly.discard(at); self.fail.discard(at); del self.p[at]
        elif not new[1][0] and (not page or self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4 in (9, 11, 12) and not any(new[0]) and not any((block, q) in self.p for q in range(page + 1, self.ppb))):
            pass                                             # the mark of a bad block wipes what is there, and so do zeros over the last page of a list
        elif at in self.p and block in self.stuck and not page:
            # A write only adds charge, and the contents of a page are mixed in the same way each time: a bit that was the same before stays, any other one comes out one way or the other, in
            # this place always the same way. Or the page had become empty after all, or it takes nothing. Nobody can read it, but the driver hands on what it says of itself
            over, said, (nature, mix) = self.p[at][1], new[1], self.stuck[block]
            new = new[0], said if nature == 'new' else over if nature == 'old' else mixed(over, said, mix)
            self.fail.add(at)
        elif at in self.begun and not self.board.moved:
            twice = True
        elif at in self.p:
            self.wrong.append(('written twice', at))
        elif page < self.top.get(block, -1) and (self.board.moved or any((block, q) in self.p for q in range(page + 1, self.top[block] + 1))):
            self.wrong.append(('out of order', at))              # the boot program takes a page again that was refused, if it is empty, and all behind it are
        elif page > self.top.get(block, -1) + 1:
            self.wrong.append(('a page left out before', at))    # this kind of flash does not keep what comes behind it
        self.top[block] = max(page, self.top.get(block, -1))
        if not page: self.meant.pop(block, None)
        self.programs += 1
        refused = self.refuses('program', block, page)
        if twice:                                            # over the little that was written before: it may come out right, or cannot be read
            self.begun.discard(at); self.fail.discard(at)
            refused = refused or random.random() < .5
        self.no += bool(refused)
        if refused and self.board and not self.board.moved: self.unseen = at
        if refused and over: self.p[at] = new[0], mixed(over, said, random.randbytes(8)); return 1
        if refused and not twice and random.random() < self.nothing: return 1
        if refused:                                          # some of its kilobytes are wrong
            data = bytearray(new[0])
            for k in range(0, len(data), 1024):
                if random.random() < .5:
                    data[k:k + 1024] = random.randbytes(1024)
            new = bytes(data), random.randbytes(8) if random.random() < .3 else new[1]
            self.fail.add(at)
        if self.real and not refused and not over: self.real.write(self, at, new)
        else: self.p[at] = new
        if hard := self.hardens(block, page): self.hard[at] = hard
        return int(refused)

    def erase(self, block):
        self.erases += 1
        self.foreign = self.foreign and not self.board.moved
        if self.board and self.board.moved: self.steps.append((2, block, 0, b''))
        if self.board and self.board.moved and self.begins not in (None, block) and self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4 in (11, 12): self.alone_now.add(self.begins); self.begins = None
        if self.real and self.real.rules and self.board and self.board.moved: self.wrong += self.real.broken_rules(self, 'erase', block)
        if self.board and not self.board.moved: self.ends.append((block, self.p.get((block, 0), (0, b'\xff' * 8))[1][1] >> 4))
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
            self.stuck.setdefault(block, (random.choice(('new',) * 3 + ('mixed',) * 8 + ('old',)), random.randbytes(8)))
            return 1
        if self.board and self.board.moved:
            kind, chip = self.p.get((block, 0), (0, bytes(8)))[1][1] >> 4, block // CHIP
            self.alone = block if kind in (11, 12) and not self.spare(chip) else None
            # up to the next one the boot program would make all tables of the chip anew. Only if there is no other block for it, it has to go on in its own
            if kind in (9, 12) and self.only(chip, block, kind) and self.spare(chip): self.wrong.append(('the only list of its kind is emptied', (block, kind)))
        self.empty(block)
        return 0


class Board:
    """The processor, its memory, and the storage controller as far as the driver uses it."""
    def __init__(self, flash, syms, boot):
        self.f, self.syms, flash.board, flash.unseen, self.stopped = flash, syms, self, None, 0
        self.page, self.has, self.status, self.ms, self.moved, self.before, self.refused, self.dead = 0, 0, 0x512, 0, False, None, 0, False
        self.busy = None                                            # what the chip was told to do, until somebody waits for it
        self.levels, self.deaf = {}, False                          # what the chip is told before it tries again; it hears nothing
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        for at, size in MEMORY + ((0x7ff0000, 0x1000),):
            u.mem_map(at, size)
        u.mem_write(BREC, boot)
        # Nobody knows what is there when the player is switched on, and the boot program uses some of it that it has never set
        u.mem_write(0x200000, flash.memory or random.choice((b'\x5a' * 0x8000, bytes(0x8000), random.randbytes(0x8000)))); u.mem_write(0x300000, b'\xaa' * 0x8000)
        u.mem_write(0x207fc0, bytes(PINS))
        for hook, do, those in (UC_HOOK_MEM_WRITE, self.wr, (0xc0150018, 0xc0150038, 0xc0070404)), (UC_HOOK_MEM_READ, self.rd, (0xc0150010, 0xc0070404)):
            for a in those: watch(u, hook, do, a, a + 3)                    # the other registers only keep what is written to them
        for do, a in (self.emptying, 0x11471e), (self.level, 0x1162e0):     # where the driver has a block emptied, and tells the chip how to try again
            for a in (a, a + MOVED): u.hook_add(UC_HOOK_CODE, do, begin=a, end=a)
        u.hook_add(UC_HOOK_CODE, self.fill, begin=0x11899a, end=0x11899a)
        u.hook_add(UC_HOOK_CODE, self.total, begin=0x118a48, end=0x118a48)
        for a in (0x115b7a, 0x115cd6): u.hook_add(UC_HOOK_CODE, self.stuck, begin=a, end=a)     # nand.c lets the system's copy of the driver go on there
        self.ran = set()                                            # the KB of memory in which one of those parts has run
        for a, b in PARTS: u.hook_add(UC_HOOK_BLOCK, self.runs, begin=a, end=b - 1)
        self.w(0xc0150004, struct.pack('<I', self.status))
        self.w(0xc0150039, b'\1'); self.w(0xc015003c, b'\x3f')      # the chip knows second tries
        self.w(CLOCK, struct.pack('<I', 0x10))                      # the crystal's, as the boot programs leave it
        self.w(0xc001003c, struct.pack('<I', flash.battery))
        self.w(0xc0150000, b'\5\1\0\0'); self.w(0x2036ac, b'\5\1\0\0')  # its control word as long as no chip is selected
        self.chips = 4

    def w(self, at, data): self.u.mem_write(at, bytes(data))
    def runs(self, u, at, size, _): self.ran |= {at >> 10, at + size - 1 >> 10}
    def brings(self, at, data):
        """as w(), and if a part of the system has run there, the emulator forgets what it has made of it: that must not run in the place of the next one"""
        self.w(at, data)
        over = self.ran.intersection(range(at >> 10, (at + len(data) - 1 >> 10) + 1))
        for kb in over: self.u.ctl_remove_cache(kb << 10, kb + 1 << 10)
        self.ran -= over
    def r(self, at, n): return bytes(self.u.mem_read(at, n))
    def r16(self, at, n=1): return struct.unpack('<%dH' % n, self.r(at, 2 * n))
    def r32(self, at): return struct.unpack('<I', self.r(at, 4))[0]

    KEPT = 'page', 'has', 'status', 'ms', 'before', 'refused'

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
        self.stops = {self.syms['main']: None, self.syms['sd_init']: 1, self.syms['clock_ms']: 'ms', self.syms['lasting']: 0, self.syms['rtc_keep']: 0}
        for a in self.stops:
            self.u.hook_add(UC_HOOK_CODE, self.stub, begin=a & ~1, end=a & ~1)
        self.w(PLL, struct.pack('<I', 96 // 6 | 128))
        self.call(0x120000, sp=0x11ff00)
        self.starts = open(os.path.join(folder, 'parts/start.bin'), 'rb').read() if 'nand_aside' in self.syms else b''
        self.trials = open(os.path.join(folder, 'parts/trial.bin'), 'rb').read() if 'nand_look' in self.syms else b''
        self.folder = folder
        if '__fifth_start' in self.syms:    # as load_begins() brings it. Most of these tests have no firmware image
            self.w(self.syms['__fifth_start'], open(os.path.join(folder, 'parts/fifth.bin'), 'rb').read())
        if 'rare_code' in self.syms:    # what FatFs reads from the firmware image when it needs it (diskio.c): most of these tests have none, and it is there for good
            self.w(self.syms['disk_ahead'] + 1024, open(os.path.join(folder, 'parts/rare.bin'), 'rb').read())
            self.w(self.syms['rare_users'], b'\1'); self.w(self.syms['rare_there'], b'\1')
        self.moved = True
        assert self.r(FROM, 16) == b'\xac\x57' * 8, 'the driver is still there'
        self.u.hook_add(UC_HOOK_CODE, self.words, begin=0x114caa + MOVED, end=0x114caa + MOVED)
        self.u.hook_add(UC_HOOK_CODE, self.summed, begin=0x1160c8 + MOVED, end=0x1160c8 + MOVED)
        for a, end in self.ours():
            for how in (UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE): watch(self.u, how, self.behind, a, end - 1)

    def ours(self):
        return [(self.syms[f'__{place}_start'], self.syms[f'__{place}_end']) for place in ('gap', 'tail', 'edge') if f'__{place}_start' in self.syms]

    def apart(self, what, a, n):
        """behind the driver's tables, behind its code and behind the first part of the system lie variables (.gap, .tail and .edge in link.ld), which may change
        at any time: nothing of a table may be there, nothing else may write there, and the driver may expect nothing there"""
        if self.moved and any(a < end and a + n > start for start, end in self.ours()):
            self.f.wrong.append((what + ' where variables of the system are', hex(a), n))

    def summed(self, u, a, n, _): self.apart('a check sum of a table', u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))

    def behind(self, u, how, a, n, v, _):
        if COPY <= u.reg_read(UC_ARM_REG_PC) < COPY + END - FROM: self.apart('the driver ' + ('reads' if how == UC_MEM_READ else 'writes'), a, n)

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

    def total(self, u, a, n, _):
        """and the rest of it with the sums of the firmware image, word by word"""
        at, n = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)
        u.reg_write(UC_ARM_REG_R0, sum(memoryview(self.r(at, 4 * n)).cast('I')) & 0xffffffff)
        u.reg_write(UC_ARM_REG_R1, n); u.reg_write(UC_ARM_REG_R2, at); u.reg_write(UC_ARM_REG_R3, n)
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

    @staticmethod
    def in_reach(a):
        """Of the DMA, which has to be given the main memory, or the block at 0x200000 under its other address: docs/HARDWARE.md. What it does where the variables of
        programs are (0x158000) nobody has measured, and the USB controller loses what it writes there: docs/dev/usb.md"""
        return 0x100000 <= a < 0x138000 or 0x10000000 <= a < 0x10008000

    def not_allowed(self, what, at):
        if self.moved: self.f.wrong.append((what, at))
        else: self.f.other([(what, at)])

    def taken(self, a, n):
        """what a controller reads from the memory; nothing of interest past the end of the part at 0x200000"""
        have = min(n, 0x208000 - a) if 0x200000 <= a < 0x208000 else n
        return self.r(a, have) + b'\xcc' * (n - have)

    def wr(self, u, _, a, n, v, __):
        f = self.f
        if a == 0xc0150018:                                         # the page; and which chip is meant
            on = self.r32(0xc0150000) >> 3 & 15
            if on not in (1, 2, 4, 8)[:self.chips]:
                self.not_allowed('not one chip that is there', on)
            chip = {2: 1, 4: 2, 8: 3}.get(on, 0)
            self.page, self.deaf = v + chip * CHIP * f.ppb, chip and self.r32(PADS + 4 * PINS[chip - 1]) & 31 != 1
            if self.deaf: self.not_allowed('a chip that is not selected: its pin', chip)
            return
        if a == 0xc0150038:                                         # it reads a page, and has that until the next one, whatever goes to it in between
            order = self.r32(0xc0150020)
            if v & 1 and order == 0x3000: self.has = self.page
            elif v & 1: self.by_crystal(hex(order))
            return
        if not v & 1:
            return
        how, _, src, _, dst, _, n = struct.unpack('<7I', self.r(0xc0070400, 28))
        past = 0x148000 <= dst < 0x148000 + f.spp * 512             # past the end of the memory: there the boot program puts what it does not need, and the lost parts of it once more
        gets, puts = self.in_reach(src), self.in_reach(dst) or past and not self.moved
        src, dst = self.ram(src), self.ram(dst)
        at = divmod(self.page, f.ppb)
        column = self.r16(0xc0150014)[0] >> 9
        if how == 0x20000:                                          # the driver copies memory with it too
            assert gets and puts, f'a copy from {src:#x} to {dst:#x}'
            self.apart('a copy', src, n); self.apart('a copy', dst, n)
            if src < dst < src + n:                                 # word after word: the first ones spread, which fills a table
                self.brings(dst, (self.r(src, dst - src) * (n // (dst - src) + 1))[:n])
            else:
                self.brings(dst, self.r(src, n))
        elif how == 0x9800:
            assert dst == 0xc0150010, 'where does it go?'
            self.by_crystal('writing')
            page = self.taken(src, n), self.r(0xc015004c, 8)
            if 0x203000 <= src < COPY: self.apart('a table that is written', src, 1024)     # so much of it counts
            if n != f.spp * 512 or column:
                f.wrong.append(('part of a page', at))
            if src & 3 or not gets:
                f.wrong.append(('out of reach of the controller', hex(src)))
            if at[0] % CHIP >= self.blocks:                         # nobody knows which page that would be
                self.not_allowed('past the end of the chip', at); self.refused = 0; return
            if f.off('program', *at, page):
                self.dead = True; u.emu_stop(); return
            known = len(f.wrong)
            self.refused, self.busy = f.program(*at, page), ('writing', *at)
            if not self.moved:                                      # the boot program is as it is
                f.other(f.wrong[known:])
                del f.wrong[known:]
        else:
            assert how == 0x98 and src == 0xc0150010, 'not a read'
            WORK[0] += 1
            assert puts, hex(dst)
            assert n <= 1024 or dst != self.syms.get('scratch', 0x207b00), 'more than fits'
            self.apart('a page that is read', dst, n)
            if at[0] % CHIP >= self.blocks: self.not_allowed('read past the end of the chip', at)
            at = divmod(self.has, f.ppb)
            data, extra = f.p.get(at, (b'\xff' * (f.spp * 512), b'\xff' * 8))
            instead = f.gives.get(at) if self.moved else None
            if instead and instead[0]: instead[0] -= 1; data, extra = instead[1]() if callable(instead[1]) else instead[1] or data, instead[2] or extra
            else: instead = None
            level = self.levels.get(0x89, 0) + 4 * self.levels.get(0x93, 0)
            if self.moved and self.r32(CLOCK) & 0x300:                  # what needs another level is not right by a higher clock either. But that is none of its tries
                again, self.before = at in f.p and max(f.weak, f.tries) > 0, None
            else:
                again, f.weak = f.weak > 0 and self.before != at, f.weak - (self.before != at and at in f.p)
                again, self.before = at in f.p and (again or level < f.tries), at
            again = again or self.deaf or at[0] // CHIP in f.mute
            if at[0] // CHIP in f.mute: self.ms += 25               # on a player such an order takes that long
            self.status = 0x3f0512 if at in f.fail or again else 0x512 if at in f.p else 0x012
            bits = bytearray((sum(at) + k) % 5 for k in range(16))  # how many were wrong in each KB, 63: too many
            weak = {}
            if f.real: bits, weak = bytearray((f.real.counts(f, at) + [0] * 16)[column // 2:][:16]), f.real.needs(f, at)
            if f.poor and at in f.p and at[0] % CHIP < 64 + self.blocks // 256: bits = bytearray(min(40, max(n, f.poor + random.randint(-3, 3))) for n in bits)
            for k, needs in {**f.hard.get(at, {}), **weak}.items():
                if column <= 2 * k < column + n // 512 and (needs is None or level < needs):
                    data = bytearray(data)
                    for i in random.sample(range(1024), 50): data[1024 * k + i] ^= 1 << random.randrange(8)
                    bits[k - column // 2], self.status = 63, self.status | 0x3f0000
            if not column:
                bits[0] = f.pale[at][bool(self.moved and self.r32(CLOCK) & 0x300)] if at in f.pale else max(bits[0], f.bits(at))
                if bits[0] > 40 and level and at not in f.pale: bits[0] = 12        # a real chip reads it with another level, as the one page of the owner's player that has more
                if bits[0] > 40: data, bits[0], self.status = random.randbytes(1024) + data[1024:], 63, self.status | 0x3f0000
            if at in f.fail or again or instead and not instead[1]: bits, self.status = b'\x3f' * 16, 0x3f0512
            self.w(0xc0150004, struct.pack('<I', self.status))
            self.brings(0x130000 if past else dst, data[column * 512:][:n])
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
        flash.run += 1
        if flash.real: flash.real.rest(flash)
        wrote, emptied = len(flash.boots), len(flash.ends)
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
        anew = {block // CHIP for block, _, kind in flash.boots[wrote:] if kind == 9}
        flash.nameless |= {block for block in flash.blurred if block // CHIP in anew}
        ended = [('the boot program ends a log', block) for block, kind in flash.ends[emptied:] if kind == 4 and block // CHIP not in anew]
        flash.other(ended)
        filled = any(kind == 4 and block // CHIP not in anew for block, _, kind in flash.boots[wrote:])
        flash.foreign = flash.foreign or bool(flash.guest and (ended or filled))   # one that the original system has filled, before this one could: what is there now is that system's again

    def save(self, sector, data):
        """as the original system, with a computer on the cable"""
        self.f.guest = self.f.foreign = True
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

    def doubts(self):
        """From outside, when the boot program has just ended: what is not in order, by the numbers of nand_closed()? The driver's own checks have no part in this. Whatever this system has written last
        comes from its own work, but one block for two things is never right. None: or it goes on all the same, as with a list that cannot be read in a storage that both have written to"""
        f, out, may, memory = self.f, set(), set(), self.r(0x203000, 0x2000)
        number = lambda extra, parts: struct.unpack('<H', extra[2:4])[0] if extra[0] == 255 and extra[1] >> 4 == 4 and extra[1] & 8 and extra[3] < parts else None
        for chip in range(self.chips):
            place = self.r16(PLACES + 20 * chip, 8)
            parts, first = place[7] & 255, chip * CHIP
            def there(kind, block, page):
                data, extra = f.p.get((first + block, page), (bytes(1024), bytes(8)))
                return (first + block, page) not in f.fail and extra[1] >> 4 == kind and sum(struct.unpack('<512H', data[:1024])) & 0xffff == struct.unpack('<H', extra[2:4])[0]
            lists = [(9, *place[:2]), (12, *place[2:4])] + [(10, *self.r16(0x203790 + 40, 2))] * (not chip)
            names, good = [], all(there(*x) for x in lists)
            if good:
                try:
                    self.call(0x115ae6, chip)
                    logs = self.r16(LOGS, 144)
                    names = [(logs[4 * i], logs[4 * i + 1]) for i in range(14) if logs[4 * i] != 0xffff]
                    hollow, own = any((first + block, 0) not in f.p for _, block in names), len(names)
                    for part in range(parts):
                        at = 0x203790 + 12 * self.call(0x115914, chip, part)
                        lists.append((11, *self.r16(at + 4, 2)))
                        names += [(256 * part + n, block) for n, block in enumerate(self.r16(self.r32(at + 8), 256)) if block != 0xffff]
                    good = all(there(*x) for x in lists)
                except Stuck: good, self.stopped = False, 0     # the maker's program waits for ever for a part of the map that it has just written itself, and the chip has refused
            if not good:
                if f.guest: (out if f.foreign else may).add(-2)
                continue
            if any(block >= self.blocks for _, block in names) or len({n for n, _ in names[own:] if n < place[6]}) != place[6]: out.add(-2)
            use = collections.Counter([x[1] for x in lists] + [block for _, block in names])
            if max(use.values()) > 1: out.add(-3)
            # A log that is no longer one: the block it belonged to is gone, and each of its pages reads as another one. It is only of no harm if a newer one than such a page is read
            astray, newer = [], {(n, struct.unpack('<H', f.p[first + block, page][1][4:6])[0] & 0xfff) for n, block in names[:own] for page in range(f.ppb)
                                 if (first + block, page) in f.p and f.p[first + block, page][1][1] >> 4 == 4}
            for n, block in names[own:]:
                for page in range(f.ppb):
                    data, extra = f.p.get((first + block, page), (0, bytes(8)))
                    of = struct.unpack('<H', extra[4:6])[0] & 0xfff
                    if (first + block, page) in f.fail or number(extra, parts) is None or of == page: continue
                    if f.foreign: may.add(-5)
                    if (n, of) not in newer and ((first + block, of) not in f.p or page > of and f.p[first + block, of][0] != data): astray.append((n, block))
            if not f.foreign:
                if astray: f.wrong.append('chip %d: the map names a block with pages that are not in their place: number %d, block %d' % (chip, *astray[0]))
                continue
            use.update(block for block in logs[64:104] if block < 0xfffe)
            use.update([*range(BOOT), *self.r16(self.r32(0x2037bc), 2 * IMG)] * (not chip))
            says, begins = collections.defaultdict(set), collections.defaultdict(set)   # all of its pages; the first two, by which the boot program goes
            for (block, page), (_, extra) in f.p.items():
                if block // CHIP != chip or (n := number(extra, parts)) is None or (block, page) in f.fail: continue
                says[block % CHIP].add(n)
                if page < 2: begins[block % CHIP].add(n)
            aside = lambda block: (e := f.p.get((first + block, 0), (0, bytes(8)))[1])[0] == 255 and e[1] >> 4 == 4 and 0x800 <= struct.unpack('<H', e[2:4])[0] < 0x7800
            if any(block not in use and not aside(block) for block in says): out.add(-4)
            if hollow or astray or any(begins[block] - {n} for n, block in names if block in begins): out.add(-5)
            if sum((first + block, page) in f.fail or f.hard.get((first + block, page), {}).get(0, 0) is None for _, block in names for page in (0, 1)) > 16: out.add(-2)
            bad = lambda block: any(f.p.get((first + block, page), (0, b'\xff'))[1][0] != 255 for page in (0, 1))
            if any((first + block, f.ppb - 2) in f.fail and block not in use and not aside(block) and not bad(block) for block in range(self.blocks)): may.add(-4)     # nobody can say what is in it
        self.w(0x203000, memory)
        return out | may | ({None} if may and not out else set())


class Player(Maker):
    """A start of the player: then the finished system takes over. note: what the run before has left for it, see aside()"""
    net = b'Nocturne net\1\0\0\0'                                # what the boot program holds there if it has been given the safety net
    trial, count = 0, bytes(8)                                  # is it a trial by a computer, and what does that net leave behind for the next start?

    def __init__(self, flash, syms, boot, folder, chips, blocks, mode=WRITES, note=None):
        super().__init__(flash, syms, boot, chips, blocks)
        self.doubt, self.began = self.doubts(), len(flash.steps)
        self.system(folder)
        self.w(LAST, note or bytes(128))
        self.w(0x110700, self.net)
        self.w(0x137da0, self.count)
        self.w(syms['trial_on'], struct.pack('<I', self.trial))
        self.allow(mode)
        self.state = self('nand_init')
        if mode == TRIES: self.allow(READS)                         # as in shell/storages.c
        self.size = self.r32(syms['nand_sectors'])

    def bring_back(self):
        """player_start_code(): the image of this model has no files in it. What is AT_AGAIN (hw.h) is only there now"""
        self.w(self.syms['__codec_start'], self.starts)
        self.u.ctl_remove_cache(self.syms['__codec_start'], self.syms['__codec_start'] + len(self.starts))
        self.w(self.syms['art_wall'], self.trials)                  # trial_code(): AT_TRIAL
        self.u.ctl_remove_cache(self.syms['art_wall'], self.syms['art_wall'] + len(self.trials))

    def aside(self):
        """what the system does before it restarts because of the storage: the record of this run, as crash.c finds it then"""
        self.bring_back()
        self('nand_aside')
        return self.record()

    def closing(self):
        """nand_closed(), but as the driver has it: 3 = one of the lists is at fault, and what needs that one cannot be read either"""
        return struct.unpack('b', self.r(self.syms['closed'], 1))[0]

    def tried(self):
        """the end of a trial that writes: trial_storage()"""
        self.bring_back()
        self.allow(READS)
        self('nand_tried')

    def record(self): return struct.pack('<2I', 0x4e4f4352, 9) + self.r(REC + 8, 120)     # REC_MAGIC, REPAIRED

    def way_out(self, name, *args):
        """power_sleep, power_leave or power_repair (powermenu.c), up to where the player stops: in which function that is. power_into: the original system"""
        if not hasattr(self, 'left'):
            still = ('recording', 'rec_stop', 'player_end', 'audio_halt', 'guard_off', 'settings_last', 'gfx_paint', 'delay', 'backlight_on', 'bt_power',
                     'chime_play', 'keys_poll')
            ends = 'power_off', 'power_recovery', 'power_into', 'power_restart'
            # One that is not always there, as radio_stop(), has its address in the middle of the start's code: that would return from anywhere, to whatever is in LR
            place = range(self.syms['__codec_start'], self.syms['__codec_start'] + self.syms['__codec_most'])
            assert not [n for n in still + ends + ('player_start_code',) if self.syms[n] & ~1 in place]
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
        self.bring_back()
        u.reg_write(UC_ARM_REG_R0, 1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def knows_settings(self):
        """as after every start: what nobody has read is not saved. The part that does both is loaded from the image (settings_code() in settings.c), and the one of this model has no files in it"""
        part, at = open(os.path.join(self.folder, 'parts/settings.bin'), 'rb').read(), self.syms['strip']
        def there(u, *_):
            self.w(at, part)
            u.ctl_remove_cache(at, at + len(part))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        self.u.hook_add(UC_HOOK_CODE, there, begin=self.syms['settings_code'] & ~1, end=self.syms['settings_code'] & ~1)
        self.u.ctl_flush_tb()
        self('settings_code')
        self('settings_load', 0x137e00)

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
        data = bytes([block & 255]) * (spp * 512)
        for page in range(ppb): f.program(block, page, (data, extra(page)))
    def firmware():
        for i, block in enumerate(f.table): fill(block, lambda page: b'\xff\x40' + struct.pack('<3H', i, page, 0))
    for block in range(BOOT): fill(block, lambda page: b'\xff' * 8)
    f.fail |= set(f.p)                                       # it is written in another way
    for at in [(block, page) for block in bad for page in range(ppb)]:
        f.p[at] = bytes(spp * 512), bytes(8)
        f.fail.add(at); f.top[at[0]] = ppb - 1
    if image: firmware()
    faint, f.faint = f.faint, None
    p = Maker(f, syms, boot, chips, blocks)
    if not image:
        f.table = list(p.r16(p.r32(0x2037bc), 2 * IMG))
        firmware()
    f.programs, f.faint = 0, faint
    for at in f.top.items():                                 # all lists end on their first page, and one that did not start would not have been sold
        f.bits(at)
        if at in f.ending: f.ending[at] = f.ending[at][0], min(f.ending[at][1], 36), 0, f.ending[at][3]
    return f
