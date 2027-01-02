"""The tables of the player's built-in storage, and what the player's boot program makes of them when it starts. docs/dev/mend.md has the
rules in words.

Nothing here talks to a player. Every class asks for single pages, whoever has them: a player (tools/mend.py), a file, or a test."""
import struct
from collections import Counter, namedtuple

# What one page is. state: one of the three below; tries: how many more it took to read it; fixed: wrong bits that were corrected, in the
# worst kilobyte; beside: its eight extra bytes as four numbers; data: its first kilobytes, or None if nobody has asked for them
Page = namedtuple("Page", "state tries fixed beside data")
GOOD, EMPTY, BROKEN = range(3)
THEIRS = Page(BROKEN, 0, 0, (0x88FF, 0, 0, 0), bytes(4096))  # the first blocks of the first chip: written in another way, never read here
NOTHING = Page(EMPTY, 0, 0, (0xFFFF,) * 4, b"\xff" * 4096)

DATA, DIRECTORY, IMAGE, MAP, LIST, LOG, WORN, NONE = 4, 9, 10, 11, 12, 13, 14, 15  # kinds of pages
NO = 0xFFFF  # an empty place in a table
DISK_LOGS, LOGS, SPARES, FEWEST = 14, 16, 40, 26  # places in the list: logs of the disk, and with two for the system; empty blocks; both together
BOOT, ELSE = 5, 3  # blocks at the beginning of the first chip that belong to the boot programs; those of them that are written in another way
PART = 256  # blocks that one part of the map has room for
WORN_OUT, NEVER = 0x7FFD, 0x7FFF  # how often a block has been emptied, at least, if nothing is to take it any more: put_aside(). And at most
NOBODY = 0xFFFE  # a block that does not exist: it stands for one in that list
REPLACED = 0x8000  # added to that: it still has to be emptied. Another one has its place already
CANNOT_BE = "its last page names blocks that cannot be"  # of a table that is whole, but the boot program does not take it
NOT_EMPTY = "is said to be empty, and is not"  # what nonsense() says of a block that something was only begun in, a copy or a log
BY_CHANCE = "can only be read by chance"  # and of a table that the power went away with
OLDER = "as the list is older than the map"  # of a block that a start gave to a piece of the disk, and it was cut off before it wrote the list
FREE, USED, TABLE, BAD, REFUSES = range(5)  # what the boot program notes about a block. The last one it does not know

Shape = namedtuple("Shape", "chips blocks pages image")  # image: how many blocks the system takes, with its second copy
Log = namedtuple("Log", "number block")


def numbers(data, first=0, count=512):
    return struct.unpack_from(f"<{count}H", data, 2 * first)


def total(data, size=1024):
    """The sum that a table has to have"""
    return sum(numbers(data, 0, size // 2)) & 0xFFFF


class Stuck(Exception):
    """The boot program never gets any further here."""


class Chip:
    """One chip, page by page. ask(block, page, data): gives the Page; data: how many kilobytes from its beginning are needed"""

    def __init__(self, number, shape, ask, origins=None):
        self.number, self.shape, self.blocks, self.pages, self.ask = number, shape, shape.blocks, shape.pages, ask
        self.now = {}  # blocks that hold something else than when they were read: what another one held then, or nothing (None)
        self.origins = {} if origins is None else origins  # {(block, page) of a copy: where that page was before, or None if it says nothing}

    def page(self, block, page, data=0):
        if self.number == 0 and block < ELSE:
            return THEIRS
        block = self.now.get(block, block)
        return NOTHING if block is None or block >= self.blocks else self.ask(block, page, data)

    def emptied(self, block):
        self.now[block] = None

    def copied(self, block, to):
        self.now[to] = self.now.get(block, block)

    def twin(self):
        return Chip(self.number, self.shape, self.ask, self.origins)

    def kind(self, block):
        """The byte that says what a block is, as the first look at it finds it. None: the block is marked as bad"""
        first, second = (self.page(block, p).beside[0] for p in (0, 1))
        return first >> 8 if first & 255 == second & 255 == 255 else None

    def last(self, block):
        """The last page that is written, found by halving, as the boot program does it. None: the block is empty"""
        low, high = 0, self.pages - 1
        while low <= high and low + high > 1:
            middle = (low + high) // 2
            if self.page(block, middle).state == EMPTY:
                high = middle - 1
            else:
                low = middle + 1
        middle = (low + high) // 2
        return middle if middle or self.page(block, 0).state != EMPTY else None

    def age(self, block):
        """Counted from 0 to 15, and then from the beginning again: a log is one ahead of the block that it belongs to"""
        return self.page(block, 0).beside[2] >> 12

    def in_order(self, block):
        """How many pages from the first one on are where they belong; whether anything comes behind them"""
        for i in range(self.pages):
            page = self.page(block, i)
            if page.beside[2] & 0xFFF != i:
                break
        else:
            i = self.pages
        return i, page.beside[0] >> 8 != 0xFF


class Table:
    """What the last page of a block with a table says, and whether the boot program takes it"""

    def __init__(self, chip, block, kind):
        self.block, self.kind, self.page, self.state = block, kind, chip.last(block), EMPTY
        self.beside, self.entries, self.why = None, (), ""
        if self.page is None:
            self.why = "the block is empty"
            return
        found = chip.page(block, self.page, 1)
        self.beside, self.entries = found.beside, numbers(found.data, 0, PART)
        self.data, self.state = found.data, found.state
        if self.page & 1 and kind != LOG:
            self.why = "its last page only says that it is being changed"
        elif total(found.data) != found.beside[1]:
            self.why = "its last page cannot be read" if found.state == BROKEN else "the sum of its last page is wrong"
        elif kind not in (LIST, LOG) and not self.possible(chip.blocks):
            self.why = CANNOT_BE

    def possible(self, blocks):
        n = next((i for i, e in enumerate(self.entries) if e == NO), PART)
        return all(0 < e <= blocks for e in self.entries[:n]) and all(e == NO for e in self.entries[n:])

    @property
    def right(self):
        return not self.why

    @property
    def sure(self):
        """The boot program does not mind a page that cannot be corrected, as long as the sum is right. That may be otherwise the next time"""
        return self.right and self.state == GOOD

    @property
    def part(self):
        return self.beside[2] & 255

    @property
    def count(self):
        """How many parts a directory has"""
        return self.beside[2] >> 8

    @property
    def blocks(self):
        """How many blocks a part of the map has: at least one, and 256 are written as 0"""
        return (self.count - 1 & 255) + 1

    @property
    def is_last(self):
        return self.beside[0] >> 8 & 8

    @property
    def says(self):
        return self.beside[0] >> 12


class Start:
    """What the boot program does with one chip when the player starts. Nothing is written: `does` has the steps that would be, as
    ("empty", block), ("copy", from, to), ("table", block) for the table of a log at its end, and ("tables",).

    anew: why it makes the tables anew; nothing in it if it takes them as they are. stuck: why it never gets any further.
    lasting: whether the next start finds everything in order then, and loses nothing.
    places: the blocks of the directory, of the list and of all parts; image, map: those of the system and of the disk, in their order; logs: what has
    been changed since then and is still in blocks of its own, by their places in the list; spares: the empty blocks that it knows of. All of
    that as it is afterwards."""

    def __init__(self, chip, anew=False, only_read=False, refusing=None, size=None):
        """anew: as if no table counted; only_read: no further than what the tables say, or would say if they were made anew. refusing: blocks that
        take nothing, or not yet. Then the tables are to be written by somebody else, who finds places for those that have none (NO in `places`), and who has
        a better rule for blocks that say the same: worth(). size: so many blocks for the disk then, however few are good ones"""
        self.chip, self.does, self.anew, self.stuck = chip.twin(), [], [], None
        self.first = chip.number == 0  # the first chip has the boot programs and the system as well
        self.lists = 1 if self.first else 0  # parts of the directory that belong to the system
        self.boot, self.system = (BOOT, chip.shape.image) if self.first else (0, 0)  # blocks that are not for the disk
        self.within = 64 + (chip.blocks >> 8) if chip.blocks > 255 else 24  # so many blocks at the beginning may hold tables
        self.used = [FREE] * chip.blocks
        self.directory, self.list, self.parts, self.worn, self.size, self.good = None, None, {}, None, 0, 0
        self.image, self.map, self.logs, self.free, self.often = [], [], [None] * LOGS, [NO] * SPARES, [NO] * SPARES
        self.upto = {}  # which page a table was written to
        self.astray = {}  # blocks of the disk that are in no table any more: {number: block}
        self.ended = []  # logs that were full, and are none any more
        self.doubtful = []  # blocks for a new table that only look empty: with their first page the power went away early
        self.found = {}  # blocks of the disk that the map does not know: it names an empty one in their place. {number: block}
        self.merged = {}  # blocks that two others were copied into: {block: what holds() says of both of them}
        self.tight = None  # a log that the start after this one would end, with a loss
        self.refusing, self.wanted = refusing, size
        try:
            self.look(anew)
            for block in refusing or ():
                self.used[block] = REFUSES
            if self.anew:
                self.make()
            else:
                self.take()
            if only_read:
                return
            changed = self.settle()
            self.write(range(len(self.places)) if self.anew else changed)
        except Stuck as e:
            self.stuck = str(e)
        finally:
            self.lasting = self.stuck is None and not self.tight and not (self.anew and (self.few or not self.kept()))
            self.image, self.map = self.image[:self.system], self.map[:self.size]

    def kept(self):
        """Will the next start find these tables, and take them for right ones?"""
        end = -(-self.size // PART) * PART  # so far the parts go: behind the end of the disk nothing may be in them
        return all(b < self.within for b in self.places[:2]) and all(b == NO for b in self.map[self.size:end]) and all(
            0 < b <= self.chip.blocks for b in self.places[2:] + self.map[:self.size])  # the first block of a chip is none of these

    @property
    def few(self):
        """So few blocks are empty that every start makes the tables anew, although all is right"""
        return sum(log is not None for log in self.logs) + len(self.spares) < FEWEST

    @property
    def spares(self):
        return [b for b in self.free if b != NO]

    def full(self):
        """The logs of the disk without room for one more page and a table behind it: [(log, last page)]. The boot program ends such a log, in the
        next start or in a later one. While the tables count as they are, a whole block is lost with that."""
        out = []
        for log in self.logs[:DISK_LOGS]:
            last = self.chip.last(log.block) if log and log.block < self.chip.blocks and log.block not in self.merged else None
            if last is not None and last >= self.chip.pages - 2:
                has_table = self.chip.page(log.block, last).beside[0] >> 12 == LOG and Table(self.chip, log.block, LOG).right
                if last == self.chip.pages - 1 or not has_table:
                    out.append((log, last))
        return out

    def holds(self, block):
        """The blocks that the pages in this one come from, the older one first. Nothing if it is empty"""
        if self.chip.page(block, 0).state == EMPTY:
            return ()
        return self.merged.get(block) or (self.chip.now.get(block, block),)

    def pieces(self):
        """{number of the disk's block: (what its block holds, what its log holds)}, both as holds() says it. Only those that anything was
        ever written to"""
        out = {i: (self.holds(block), ()) for i, block in enumerate(self.map)}
        for log in self.logs[:DISK_LOGS]:
            if log:
                out[log.number] = out.get(log.number, ((), ()))[0], self.holds(log.block)
        return {i: both for i, both in out.items() if any(both)}

    # ---- the steps that would change something
    def empty(self, block):
        """Returns how often it has been emptied then"""
        if self.first and block == 0:
            raise Stuck("it is to empty the block with the boot program")
        self.does.append(("empty", block))
        page = self.chip.page(block, 0)
        often = 1 if page.state == EMPTY else page.beside[3] + 1 & 0xFFFF
        if block < self.chip.blocks:
            self.used[block] = REFUSES if block in (self.refusing or ()) else FREE if often else BAD
            self.chip.emptied(block)
            self.merged.pop(block, None)
        return often

    def copy(self, block, to):
        self.does.append(("copy", block, to))
        self.chip.copied(block, to)

    def write(self, those):
        """The tables in these places: each behind the last page of its block, and from the beginning again if there is no room"""
        for block in (self.places[i] for i in those):
            last = self.upto.get(block, self.chip.last(block))
            page = 0 if last is None else last + 2 & ~1  # a page in between says that it is being changed
            if page >= self.chip.pages:
                self.empty(block)
                page = 0
            self.upto[block] = page
        if those:
            self.does.append(("tables",))

    # ---- finding the tables
    def look(self, anew):
        chip, found = self.chip, {}
        seen = {DIRECTORY: None, LIST: None}
        for block in range(self.within):
            if all(t and t.right for t in seen.values()):
                break
            kind = chip.kind(block)
            if kind is None:
                self.used[block] = BAD
                continue
            if kind & 7 != chip.number or not kind & 0x80:
                continue
            what, part = kind >> 4, chip.page(block, 0).beside[2] & 255
            if what in seen:
                new, old = self.table(block, what), seen[what]
                if new.right or not old:
                    seen[what] = new
                    if new.right and old:
                        self.empty(old.block)
                else:
                    self.empty(block)
            elif what in (IMAGE, MAP):
                place = part + self.lists & 255 if what == MAP else part
                if place in found or place >= 128 or what == IMAGE and place >= self.lists:
                    self.empty(block)
                else:
                    found[place] = block
            elif what == WORN:
                self.worn = block
                self.used[block] = TABLE
        self.directory, self.list = seen[DIRECTORY], seen[LIST]
        if anew:
            self.anew.append("that is what is asked here")
        if not self.directory or not self.directory.right:
            self.anew.append("no directory" + (f": block {self.directory.block}, {self.directory.why}" if self.directory else " was found"))
            self.places, count = [found.get(i, NO) for i in range(128)], 128
        else:
            self.places, count = list(self.directory.entries[:128]), min(self.directory.count, 128)
        if not self.list or not self.list.right:
            self.anew.append("no list" + (f": block {self.list.block}, {self.list.why}" if self.list else " was found"))
        elif self.known() < FEWEST:
            self.anew.append(f"the list has only {self.known()} logs and empty blocks")
        self.load(count)

    def table(self, block, kind):
        if block < self.chip.blocks:
            self.used[block] = TABLE
        return Table(self.chip, block, kind)

    def known(self):
        """How many places of the list are taken"""
        return len(self.listed()) + len(self.listed_as_empty())

    def listed_as_empty(self):
        return [b for b in numbers(self.list.data, 4 * LOGS, SPARES) if b != NO]

    def listed(self):
        """[(place, number of the disk's block, or of the system's from place 14 on, block)]"""
        data = self.list.data
        return [(i, *numbers(data, 4 * i, 2)) for i in range(LOGS) if numbers(data, 4 * i, 1)[0] != NO]

    def load(self, count):
        """The parts of the map, up to the one that says it is the last"""
        missing = []
        for i, block in enumerate(self.places[:count]):
            name = "the list of the system's blocks" if i < self.lists else f"part {i - self.lists + 1} of the map"
            if block == NO:
                missing.append(f"{name} was not found")
                continue
            t = self.parts[i] = self.table(block, MAP)
            if not t.right:
                missing.append(f"{name}: block {block}, {t.why}")
                continue
            if i == 0 and t.says == IMAGE and t.blocks != self.chip.shape.image:
                missing.append(f"{name} has {t.blocks} blocks, not {self.chip.shape.image}")
                continue
            if t.is_last and t.says == MAP:
                break
        if len(missing) > 3 and count == 128:
            missing[2:] = [f"{len(missing) - 2} more"]
        self.anew += missing
        self.top = max((i for i, t in self.parts.items() if t.right), default=0)
        rows = [list(self.parts[i].entries) if i in self.parts and self.parts[i].right else [NO] * PART for i in range(128)]
        self.image, self.map = ([b for row in half for b in row] for half in (rows[:self.lists], rows[self.lists:]))

    def take(self):
        """They are right: what the boot program goes on with"""
        self.places = [self.directory.block, self.list.block, *(self.parts[i].block for i in range(self.top + 1) if i in self.parts)]
        self.size = sum(self.parts[i].blocks for i in range(self.lists, self.top + 1) if i in self.parts)
        for i, number, block in self.listed():
            self.logs[i] = Log(number, block)
        self.free, self.often = (list(numbers(self.list.data, at, SPARES)) for at in (4 * LOGS, 4 * LOGS + SPARES))

    # ---- making them anew
    def make(self):
        chip = self.chip
        for t in (t for i, t in self.parts.items() if i <= self.top and t.right):  # whatever a right part names is believed, and not looked at
            for block in t.entries[:t.blocks]:
                if block < chip.blocks:
                    self.used[block] = USED
        if self.worn is not None:
            self.factory()
        for block in range(self.boot, chip.blocks):
            if self.used[block] != FREE:
                continue
            kind = chip.kind(block)
            if kind is None:
                self.used[block] = BAD
            elif kind & 0xF7 == DATA << 4 | chip.number:
                loser = self.place(block, chip.page(block, 0).beside[1], bool(kind & 8))
                if loser is not None:
                    self.empty(loser)
            elif kind not in (0xFF, 0x88):
                self.empty(block)
        good = self.good = sum(u != BAD for u in self.used)
        size = good - (good >> 8) - 29
        if size < 0:
            raise Stuck("too few blocks are left")
        size &= 0xFFF0
        if self.first:
            size -= self.boot
            if size < self.system:
                raise Stuck("too few blocks are left for the system")
            size = size - self.system & 0xFFF0
            if (size + 255 >> 8) + self.lists > 128:
                size &= 0xFF00
        size = self.wanted or size
        self.size, parts = size, (size + 255 >> 8) + self.lists
        for i in range(parts, 128):
            if self.places[i] != NO:
                self.empty(self.places[i])
                self.places[i] = NO
        more = chip.blocks - parts - 2 - self.system - self.boot
        for blocks, at, end in (self.image, self.system, PART * self.lists), (self.map, size, min(len(self.map), more)):
            for i in range(at, end):
                if blocks[i] != NO:
                    self.empty(blocks[i])
                    blocks[i] = NO
        self.fill(parts, min(SPARES, good - self.system - self.boot - parts - size - 2))

    def factory(self):
        """The factory's list of bad blocks: a bit for each"""
        page = self.chip.page(self.worn, self.chip.last(self.worn) or 0, 4)
        if total(page.data, 4096) == page.beside[1]:
            for block in range(self.chip.blocks):
                if page.data[block >> 3] >> (block & 7) & 1:
                    self.used[block] = BAD

    def place(self, block, number, of_disk):
        """Puts a block of data where it says that it belongs. Returns the one that is not needed, or None."""
        chip, blocks = self.chip, self.map if of_disk else self.image
        self.used[block] = USED
        if not of_disk and (not self.first or number >= self.system):
            return block
        if number >= len(blocks):
            if self.refusing is None:
                raise Stuck(f"block {block} says that it is number {number} of the disk")
            return None
        there, fair = blocks[number], self.refusing is not None
        if there == NO or fair and not self.has(there, number):
            if there != NO:
                self.used[there], self.found[number] = FREE if chip.page(there, 0).state == EMPTY else USED, block
            blocks[number] = block
            return None
        ages = {b: chip.age(b) for b in (there, block)}
        if ages[there] == ages[block]:
            written = [self.worth(b) if fair else -1 if chip.last(b) is None else chip.last(b) for b in (there, block)]
            if written[1] <= written[0]:
                return block
            blocks[number] = block
            return there
        if (ages[block] - ages[there]) % 16 > 8:  # the one that is there is the newer one
            blocks[number], there, block = block, block, there
        if (ages[there] + 1) % 16 != ages[block]:
            return block
        places = range(DISK_LOGS) if of_disk else range(DISK_LOGS, LOGS)
        at = next((i for i in places if self.logs[i] and self.logs[i].number == number), None)
        if at is None:
            at = next((i for i in places if not self.logs[i]), None)
            if at is None:
                return block
            self.logs[at] = Log(number, block)
            return None
        other = self.logs[at].block
        if chip.age(other) != ages[block]:
            return block
        (n, more), (m, others) = chip.in_order(block), chip.in_order(other)
        if self.worth(block) > self.worth(other) if fair else n > m if more == others else more:
            self.logs[at] = Log(number, block)
            return other
        return block

    def has(self, block, number):
        """Whether anything can be read there that belongs to this piece. A part of the map can name a block that is empty by now, or that has only
        rubbish in it since the power went away while it was emptied"""
        if self.chip.page(block, 0).state == EMPTY:
            return False
        pages = (self.chip.page(block, i) for i in range(self.chip.pages))
        return any(p.state == GOOD and p.beside[0] >> 12 == DATA and p.beside[1] == number for p in pages)

    def worth(self, block):
        """For blocks that say the same, and none is newer: one of them is a copy of the other, with all pages in order. If it has all of them, it is
        the better one. If not, it was only begun, and the other one still has everything: a log that is not in order, or the one with more pages.
        The boot program takes the beginning of a copy for the better one if the power went away in the middle of a page, and empties the log"""
        pages = [self.chip.page(block, i) for i in range(self.chip.pages)]
        good = [i for i, p in enumerate(pages) if p.state == GOOD and p.beside[0] >> 12 == DATA]
        in_order = all(pages[i].beside[2] & 0xFFF == i for i in good)
        return in_order and len(good) == len(pages), not in_order, len(good)

    def fill(self, parts, room):
        """Empty blocks for whatever has none"""
        used, blocks, at, n = self.used, self.chip.blocks, 0, 0
        while n < self.boot:
            if used[at] == FREE:
                n += 1
            elif used[at] != BAD:
                break
            at += 1
        pool, n = [], 0
        while n < parts + 2 and at < blocks:
            if used[at] == FREE:
                pool.append(at)
            n += used[at] in (FREE, TABLE)
            at += 1
        rest = (b for b in range(at, blocks) if used[b] == FREE)
        for entries, end in (self.image, self.system), (self.map, self.size):
            for i in range(end):
                if entries[i] == NO:
                    entries[i] = next(rest, NO)
                    if entries[i] == NO:
                        raise Stuck("no empty block is left")
        for i, block in zip(range(room - sum(log is not None for log in self.logs)), rest):
            self.free[i], self.often[i] = block, 0
        self.low = True
        own = [t.block if t else NO for t in (self.directory, self.list)] + self.places[:parts]
        if self.refusing is not None:
            self.places, self.pool = own, pool
            return
        self.places = [self.for_table(pool) if b == NO else b for b in own]  # the directory, the list, and the parts

    def for_table(self, pool):
        """An empty block for a table. If there is none among the first ones, where the boot program looks for its tables, a block of data moves."""
        if not pool:
            raise Stuck("no empty block is left for the tables")
        block = pool.pop(0)
        if self.chip.page(block, 0).state != EMPTY:
            self.doubtful.append(block)
        if block <= 128 or not self.low:
            return block
        for b in range(128):
            if self.used[b] != USED:
                continue
            beside = self.chip.page(b, 0).beside
            blocks = self.map if beside[0] >> 8 & 8 or not self.first else self.image
            if beside[1] < len(blocks) and blocks[beside[1]] == b:
                blocks[beside[1]] = block
                self.copy(b, block)
                self.empty(b)
                return b
        self.low = False
        return block

    # ---- the logs
    def settle(self):
        """A log that is not in order gets a table at its end, if it has none. One without room for more ends. Returns the places of the tables that
        are to be written then."""
        chip, changed, noted = self.chip, set(), None
        for i, log in enumerate(self.logs):
            last = chip.last(log.block) if log and log.block < chip.blocks else None
            if last is None:
                continue
            table = Table(chip, log.block, LOG) if chip.page(log.block, last).beside[0] >> 12 == LOG else None
            table, noted, in_order = table and table.right and numbers(table.data)[:chip.pages], None, False
            if table:
                different = sum(p != NO for p in table)
            else:
                says = [chip.page(log.block, n).beside for n in range(last + 1)]
                in_order = all(b[0] >> 12 == DATA and b[2] & 0xFFF == n for n, b in enumerate(says))
                different = len({b[2] & 0xFFF for b in says if b[0] >> 12 == DATA})
                noted = (i, log, last) if in_order else None
            if i < DISK_LOGS and last >= chip.pages - (1 if table or in_order else 2):
                changed |= self.end(i, log, in_order, different)
            elif not table and not in_order:
                changed |= self.table_for(log)
        if noted and not self.anew:
            changed |= self.finish(*noted)
        elif noted and noted[0] < DISK_LOGS and noted[2] == chip.pages - 2:
            self.tight = noted[1]
        return changed

    def finish(self, i, log, last):
        """Before the boot program goes on, it writes down what it has in mind of a log. It only has that of one, so the last one gets a table
        as well, even if it is in order. If there is room for no more than that, it ends."""
        if i < DISK_LOGS and last == self.chip.pages - 1:
            raise Stuck(f"block {log.block} is a full log of number {log.number}, in order, and the last one in the list: it ends a second time")
        return (self.end(i, log, True, last) if i < DISK_LOGS and last == self.chip.pages - 2 else set()) | self.table_for(log)

    def table_for(self, log):
        self.does.append(("table", log.block))
        return {1}

    def end(self, i, log, in_order, different):
        """The end of a log: either it becomes the block of the disk itself, or both are copied into an empty one. If it holds only a few different
        pages, those are copied, and the log goes on there. The part of the map with that block is only right afterwards if all tables are
        written anyway: at this stage the boot program does not know yet where it belongs, and writes it somewhere."""
        part = (log.number >> 8) + self.lists  # which one has it
        if self.anew and log.number >= self.size or not self.anew and part not in self.parts:
            raise Stuck(f"block {log.block} is a full log of number {log.number}, and the disk ends before that")
        old = self.map[log.number]
        self.ended.append(log)
        if in_order:
            self.logs[i], now = None, log.block
            self.give_back(old)
        else:
            new = min(range(SPARES), key=lambda k: self.often[k])
            goes_to = self.free[new]
            if goes_to == NO:
                raise Stuck("no empty block is left for ending a log")
            newer, older = self.holds(log.block), self.holds(old)
            self.copy(log.block, goes_to)
            self.merged[goes_to] = older + newer if different > 32 else newer
            if different > 32:
                self.logs[i], now = None, goes_to
                self.give_back(old)
            else:
                self.logs[i], now = Log(log.number, goes_to), old
            self.free[new] = self.often[new] = NO
            self.give_back(log.block)
        if self.anew:
            self.map[log.number] = now
        elif now != old:
            self.astray[log.number] = now
        return {1}

    def give_back(self, block):
        """Emptied, and into the list of the empty ones. Of a number that cannot be the boot program says so, and stands still."""
        if not 0 < block <= self.chip.blocks:
            raise Stuck("block %s is to go into the list of the empty ones" % ("without a number" if block == NO else block))
        often = self.empty(block)
        at = self.free.index(NO) if NO in self.free else None
        if at is not None:
            self.free[at], self.often[at] = block, often


def put_aside(start):
    """Blocks in the list of the empty ones that nothing takes any more, whatever is in them: the player's system counts one that cannot be emptied
    as used so often. The boot program and the driver take the one that was used least. In a chip with very few empty blocks some do not exist:
    they stand for others in that list, because the boot program makes one that is too short anew at every start."""
    return {b for b, often in zip(start.free, start.often) if b != NO and often >= WORN_OUT}


def open_ends(start):
    """What the player's system had still to do when the power went away: {number: (the old block, the new one)}. When a new block takes the place of an
    old one, its last pages come after the tables. Until then only the old one has them, and the list calls that one empty already, with a mark at
    its count."""
    chip, out = start.chip, {}
    for block in sorted(b for b, often in zip(start.free, start.often) if b < chip.blocks and often & REPLACED):
        kind, number, _, _ = chip.page(block, 0).beside
        if kind == DATA << 12 | 0x8FF | chip.number << 8 and number < start.size and start.map[number] < chip.blocks:
            last = chip.last(start.map[number]) or 0  # the power may have gone away with this one
            both = ([chip.page(b, page) for page in range(last, chip.pages)] for b in (block, start.map[number]))
            if any(old.state == GOOD and old.beside[1] == number and new.state != GOOD for old, new in zip(*both)):
                out[number] = block, start.map[number]
    return out


def purposes(start):
    """What the tables say that each block is there for: {block: [words]}"""
    said = {}

    def add(block, what):
        said.setdefault(block, []).append(what)
    directory, listed, *parts = start.places
    add(directory, "the directory")
    add(listed, "the list")
    for i, block in enumerate(parts):
        add(block, f"part {i - start.lists + 1} of the map" if i >= start.lists else "the list of the system's blocks")
    for i, block in enumerate(start.image):
        add(block, f"block {i} of the system")
    for i, block in enumerate(start.map):
        add(block, f"block {i} of the disk")
    for i, log in enumerate(start.logs):
        if log:
            add(log.block, f"changes in block {log.number} of the {'disk' if i < DISK_LOGS else 'system'}")
    for block in start.spares:
        add(block, "empty")
    for block in range(start.boot):
        add(block, "the boot program")
    if start.worn is not None:
        add(start.worn, "the factory's list of bad blocks")
    return said


def left_over(start):
    """Blocks that are in no table and hold a piece of the disk. The boot program leaves such ones behind: a log that it has lost, or a block that looks
    like a bad one, as the power went away with its second page. If another system has written the last list, Nocturne's own driver then writes nothing:
    holds_a_piece() in os/src/nand.c, which goes by the same pages. In a log that was lost the last but one tells, if the first ones do not"""
    chip, named, own = start.chip, purposes(start), DATA << 12 | 0x8FF | start.chip.number << 8
    logs = {log.number for log in start.logs[:DISK_LOGS] if log}

    def is_piece(p):
        return p.state == GOOD and p.beside[0] == own and p.beside[1] < -(-start.size // PART) * PART

    def is_newer(block):
        """The first page of a log can be damaged when the power goes away with one of the next. It may say anything then, also what a bad block says, and the
        boot program goes by nothing else. The others say whose it is, and that it is newer than what the map names"""
        p = next((p for p in (chip.page(block, page) for page in range(1, chip.pages)) if is_piece(p)), None)
        if not p or p.beside[1] in logs:
            return False
        base = start.map[p.beside[1]] if p.beside[1] < start.size else NO
        return base >= chip.blocks or 0 < (p.beside[2] >> 12) - chip.age(base) & 15 < 8

    def holds_one(block):
        first, second, late = (chip.page(block, page) for page in (0, 1, chip.pages - 2))
        if first.state == BROKEN and first.beside[0] & 0xFF != 0xFF and any(first.beside):
            return is_newer(block)
        if first.beside[0] & 0xFF != 0xFF or first.beside[0] == own and 0x800 <= first.beside[1] < 0x7800:  # a bad one, or put aside
            return False
        return (is_piece(first if first.state == GOOD else second) or is_piece(late) or late.state == BROKEN or
                late.state == GOOD and late.beside[0] >> 12 == LOG)
    return [block for block in range(chip.blocks) if block not in named and holds_one(block)]


def is_older(start, block, what):
    """Whether these words for a block only come from a start that made all tables anew, and was cut off. The map comes first, and gives empty blocks to all
    pieces that have nothing. The list still calls them empty then"""
    number = next((n for n, b in enumerate(start.map) if b == block), None)
    first, second = (start.chip.page(block, page) for page in (0, 1))
    return what == [f"block {number} of the disk", "empty"] and (first.state == second.state == EMPTY or
                                                                first.state == GOOD and first.beside[0] >> 12 == DATA and first.beside[1] == number)


def nonsense(start):
    """What cannot be in tables, although the boot program does not notice it: sentences. start: only_read"""
    chip, said, aside, out = start.chip, purposes(start), put_aside(start), []
    if not start.anew:
        out += [f"the last page of the table in block {t.block} {BY_CHANCE}"
                for t in (start.directory, start.list, *start.parts.values()) if t.right and not t.sure]
    if start.size % 16:
        out.append(f"the disk is said to have {start.size} blocks, and it can only be a multiple of 16")
    for block, what in sorted(said.items()):
        if not 0 <= block < chip.blocks:
            out += [] if block in aside else [f"{what[0]} is said to be in block {block}, which does not exist"]
        elif len(what) > 1:
            out.append(f"block {block} is said to be {' and '.join(what)}" + f", {OLDER}" * is_older(start, block, what))
        if "empty" in what and block < chip.blocks and block not in aside and chip.page(block, 0).state != EMPTY:
            out.append(f"block {block} {NOT_EMPTY}")
    for i, log in enumerate(start.logs):
        if log and log.number >= (start.size if i < DISK_LOGS else start.system):
            out.append(f"changes in block {log.number} of the {'disk' if i < DISK_LOGS else 'system'}, which does not exist")
    out += [f"{what} are twice in the list" for what, n in Counter(w for ws in said.values() for w in ws if w.startswith("changes")).items() if n > 1]
    return out + [f"block {old}, which alone has the last pages of block {number} of the disk, {NOT_EMPTY}" for number, (old, _) in open_ends(start).items()]
