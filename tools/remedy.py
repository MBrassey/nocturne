"""What puts the player's built-in storage in order: which pages to write and which blocks to empty. For tools/mend.py; the rules in words are in
docs/dev/mend.md.

Nothing here talks to a player. Every plan is tried on a picture of the chip first, with all that the player's boot program would make of it
(tools/tables.py), and only one that gets through that without losing a page is a plan at all. There are two kinds. If the boot program can make its
tables anew without losing anything, it does that, after at most one page behind a table, so that this one does not count any more. The rest is
done here, page by page: what the boot program would lose something with, or stand still, and what it never finds."""
import struct
from collections import namedtuple

from tables import (BROKEN, BY_CHANCE, CANNOT_BE, DATA, DIRECTORY, DISK_LOGS, EMPTY, FEWEST, FREE, GOOD, IMAGE, LIST, LOGS, MAP, NEVER, NO, NOBODY, NOTHING, PART,
                    NOT_EMPTY, OLDER, REPLACED, SPARES, WORN_OUT, Chip, Page, Start, Table, left_over, nonsense, numbers, open_ends,
                    put_aside, total)

KB = 1024
NEARLY_ALL = 15  # so many of the 16 that a page has go into one answer of the player
ASIDE = 0x4000  # a worn block says that it holds this piece of the disk, and its own number more. There is none, so nobody uses the block
# What is known of a block: nothing; it did not take a table; nor that; nor that it is bad, in its first page; nor in its second one
SOUND, REFUSED, STUBBORN, DEAF, HOPELESS = range(5)
STAYS = "not all of the songs in it are somewhere else"  # an answer of the player to a step that would empty a block
FEW = 16  # pages that one save can bring before the list has the block they are in
SECOND, WITH_SECOND = 1, 6  # by its second page a block also says whether it is a bad one, and this one shares its cells with that
BEING_CHANGED = 0x2001  # the sum of a page that says that a table is being changed: a wrong one
CUTS = 8  # so many times in a row the power may have gone away while a table was written. Each time leaves a page or two behind the last one that is right
TAIL = 8  # so many pages at its end a block may lack at most, when its log becomes the block itself: TAIL in os/src/nand.c

# what: "write", "empty" or "copy". beside, data: what the page says of itself, as four numbers, and its first kilobyte. A copy fills the whole block:
# data has the places where its pages come from, each as (block, page), or None for a page that nothing was ever written to. near: one or two
# blocks that have the same songs as the one to be emptied
Step = namedtuple("Step", "what block page beside data near", defaults=(0, None, None, ()))
# words: what is done, nothing if there is nothing to do; start: what the boot program makes of the chip then, or None if nothing helps: then steps
# say why; lost: what is not on the disk any more afterwards, as Truth.lost() has it
Plan = namedtuple("Plan", "words steps start lost")
# How a plan ends. start: as above; no: why it is no plan at all; lost: as above; later: what could go wrong once the tables are made anew
End = namedtuple("End", "start no lost later")


class Making:
    """Steps, one after the other, and the chip as it is after them. lacks: whether one of the tables is missing already"""

    def __init__(self, chip, steps=(), lacks=False):
        self.was, self.pages, self.none, self.steps = chip, {}, set(), []
        self.chip = Chip(chip.number, chip.shape, self.ask, dict(chip.origins))
        self.gone = {step.block for step in steps if step.what == "empty"} | ({NO} if lacks else set())  # blocks without the table that belongs there
        self.do(steps)

    def ask(self, block, page, data):
        return self.pages.get((block, page)) or (NOTHING if block in self.none else self.was.ask(block, page, data))

    def do(self, steps):
        origins = self.chip.origins
        for step in steps:
            if step.what == "empty":
                self.none.add(step.block)
                for known in self.pages, origins:
                    for at in [at for at in known if at[0] == step.block]:
                        del known[at]
            elif step.what == "copy":
                kind, number, age, often = step.beside
                for i, place in enumerate(step.data):
                    self.pages[step.block, i] = Page(GOOD, 0, 0, (kind, number, age | i, often), NOTHING.data)
                    origins[step.block, i] = place and origins.get(place, place)
            else:
                self.pages[step.block, step.page] = Page(GOOD, 0, 0, step.beside, step.data.ljust(4 * KB, b"\xff"))
        self.steps += steps

    def mark(self, block):
        """The table in this block does not count any more, see changing()"""
        steps = changing(self.chip, block, any(step.what == "write" and step.block == block for step in self.steps), not self.gone)
        self.gone |= {step.block for step in steps if step.what == "empty"}
        self.do(steps)

    def put(self, block, kind, entries, third, last=True):
        """This table: behind what is in its block, or from the beginning again. last: it is the last part, or the only one"""
        n, often = self.chip.last(block), 0
        if n is not None:
            first = self.chip.page(block, 0)
            often = first.beside[3]
            if n + 4 > self.chip.pages or first.state == EMPTY:  # two marks and the table may not find room; or it only looks empty, and not everywhere
                self.do([Step("empty", block)])
            else:
                self.mark(block)
            n = self.chip.last(block)
            often = often + (n is None) & 0xFFFF
        data = struct.pack(f"<{len(entries)}H", *entries).ljust(KB, b"\xff")
        beside = kind << 12 | (0x8FF if last else 0xFF) | self.chip.number << 8, total(data), third, often
        self.do([Step("write", block, 0 if n is None else n + 1, beside, data)])
        self.gone.discard(block)


# ---- single steps
def changing(chip, block, sure=False, can_empty=True):
    """What comes behind a table, one page or two, and says that it is being changed. From then on the table does not count. Nothing if that is so already, and
    the next page is a good one. sure: whether that is known, as the last one was written just now. Otherwise the power may have gone away with the
    next one. That cannot be seen: it can look empty and lose what is written there, perhaps not at once. So nothing comes there that anybody has to
    read. Near the beginning of a block even that could make it look like a bad one one day. Then it is emptied. can_empty: whether no other table is
    missing. If the power went away with more than one of them gone, nobody could tell that from a storage with something else wrong: odd_tables()"""
    last = chip.last(block)
    if last is None or last & 1 and sure:
        return []
    if can_empty and not sure and last + 1 in (SECOND, WITH_SECOND):
        return [Step("empty", block)]
    kind, _, third, often = chip.page(block, 0).beside
    return [Step("write", block, page, (kind, BEING_CHANGED, third, often), bytes(KB)) for page in range(last + 1, min((last + 1 | 1) + 1, chip.pages))]


def only_marks(step):
    """Whether this is such a page. It does not matter whether anybody can read it, as long as something is there"""
    return step.what == "write" and step.page > SECOND and total(step.data) != step.beside[1]


def all_changing(chip, blocks, lacks):
    """The same for several tables. lacks: whether one is missing"""
    steps = []
    for block in blocks:
        steps += changing(chip, block, can_empty=not lacks)
        lacks = lacks or steps[-1:] == [Step("empty", block)]
    return steps


def before_start(chip, start, lacks):
    """The same before the boot program makes all tables anew, for it does not look where it writes: no table is to come to a page that the power may have gone
    away with, or into a block that only looks empty. start: what it is going to do; lacks: as above"""
    size, less = (good - (good >> 8) - 29 >> 4 for good in (start.good, start.good - 1))
    for block, page in start.upto.items() if start.anew else ():
        last = chip.last(block)
        if chip.page(block, 0).state == EMPTY:
            # while it is emptied it looks like a bad one, and the chip has to do without it if the power goes away then. But if not all of it looks empty,
            # the table would come somewhere in the middle, and nobody would find it there
            if size == less or last is not None:
                yield Step("empty", block)
        elif last is not None and last & 1 and page == last + 1:
            steps = changing(chip, block, can_empty=not lacks)
            lacks = lacks or steps[0].what == "empty"
            yield from steps


def is_marked(chip, block):
    """As bad: with zeros in one of the first two pages"""
    return any(p.state == BROKEN and not any(p.beside) for p in (chip.page(block, 0), chip.page(block, 1)))


def cut_short(chip, block):
    """Whether the power went away with the second page of a block with songs. It also says whether a block is a bad one. If this one looks like that now,
    nobody finds what is in its first page any more once all tables were made anew"""
    first = chip.page(block, 0)
    return first.state == GOOD and first.beside[0] >> 12 == DATA and chip.page(block, 1).state == BROKEN


def headless(chip, block):
    """Whether the first page of this log cannot be read any more, but others can. That is so if the power has gone away while one of the next was written: it
    shares its cells with that. The boot program only knows the log by this page once all tables were made anew, and the page can say anything then"""
    return chip.page(block, 0).state == BROKEN and is_used(chip, block)


def is_used(chip, block):
    """Whether anything that can be read in this block belongs to a song or to the system"""
    def is_table(p):  # the boot program sometimes writes no kind at all into the page that says that a table is being changed
        kind = p.beside[0] >> 12
        return p.beside[0] & 0xFF == 0xFF and (DIRECTORY <= kind <= LIST or p.beside[0] >> 11 == 0) and p.beside[0] >> 8 & 7 == chip.number
    ends = 0, 1, 2, chip.pages - 1
    return any(p.state == GOOD and not is_table(p) for p in (chip.page(block, n) for n in (*ends, *range(3, chip.pages - 1))))


def is_rubbish(chip, block):
    """Nothing in it can be used, but it does not look empty either. The boot program takes it for a bad one, or for an empty one that it is not. That
    is what is left when the power goes away with one of the first two pages, or while the block is emptied. Among the first ones it can be
    the reason why the boot program finds no place for its list where it looks for it. Then every start makes the tables anew."""
    return (chip.kind(block) in (None, 0xFF) and any(chip.page(block, n).state != EMPTY for n in (0, 1)) and not is_marked(chip, block)
            and not is_used(chip, block))


def hides(chip, block, most=3):
    """Whether many pages of this block cannot be read: more than the power takes along that goes away while one is written. It was just being emptied. The boot
    program and the maker's driver go by what such a page says of itself all the same. So if they take the block for a log, it hides the good pages
    of the one that it belongs to. All pages are only read if one of some is like that: slow ones and fast ones are among those"""
    pages = range((chip.last(block) or 0) + 1)
    return any(chip.page(block, page).state == BROKEN for page in pages[::len(pages) // 16 | 1]) and sum(chip.page(block, page).state == BROKEN for page in pages) > most


def hiding(start):
    """The logs of the disk that do that once the player has started: [sentence]"""
    return [f"block {log.block}, with changes in block {log.number} of the disk, was just being emptied, and hides what is good there"
            for log in start.logs[:DISK_LOGS] if log and log.block < start.chip.blocks and hides(start.chip, log.block)]


def is_blank(chip, block, page):
    """Whether all bits in it are set, as if nothing had ever been written there. A copy has such pages where the block that was copied has none.
    The player looks at the last kilobyte, too, before it empties a block with such a page: is_elsewhere() in os/boot/mend.c"""
    try:
        p = chip.page(block, page, NEARLY_ALL)
    except LookupError:  # a file of an earlier look does not have it
        return False
    return p.state == GOOD and len(p.data) >= NEARLY_ALL * KB and not p.data.strip(b"\xff")


def is_empty(chip, block):
    return chip.kind(block) == 0xFF and all(chip.page(block, n).state == EMPTY for n in (0, 1))


def is_aside(chip, block):
    """Or marked as bad"""
    first = chip.page(block, 0).beside
    return is_marked(chip, block) or first[0] == DATA << 12 | 0x8FF | chip.number << 8 and first[1] >= ASIDE and chip.kind(block) is not None


def aside(chip, block, how, near):
    """A worn block is not to be used any more. If it takes one page, the boot program counts it as good all the same, and the disk stays as large
    as it is. Else it is marked as bad, but not if that would make the disk smaller. near: as in Step. Without that, songs stay where they are"""
    songs = is_used(chip, block)
    if is_aside(chip, block) or songs and not near:
        return []
    if how == REFUSED:
        clean = [] if is_empty(chip, block) else [Step("empty", block, near=near)]
        return clean + [Step("write", block, 0, (DATA << 12 | 0x8FF | chip.number << 8, ASIDE + block, 0, 0), bytes(KB))]
    second = () if songs or chip.page(block, WITH_SECOND).state != EMPTY else (SECOND,)  # or else it keeps what it says, and the other one is lost
    pages = {STUBBORN: (0, *second), DEAF: second}.get(how, ())
    marks = [Step("write", block, page, (0, 0, 0, 0), bytes(KB), near) for page in pages]
    size, then = (Start(c, True, only_read=True, refusing=()).size for c in (chip, Making(chip, marks).chip))
    return marks if then >= size else []


# ---- what must not be lost
def content(chip, number, base, log):
    """{page of the disk's block: (block, page) where it is}. base, log: as Start.pieces() has them. What a log belongs to is in order. Each page
    says which piece it belongs to: whatever tables say of another one does not count"""
    out = {}
    for i, block in enumerate(base + log):
        for page in range((chip.last(block) or 0) + 1):
            p = chip.page(block, page)
            at = p.beside[2] & 0xFFF
            if p.state == GOOD and p.beside[0] >> 12 == DATA and p.beside[1] == number and (at == page or i or not base):
                out[at] = block, page
    return out


class Truth:
    """What is on the disk of a chip. pieces: {number of its block: (what has it, what has its changes)}, as Start.pieces() says it. If the tables
    count, it is what they say. But where they only name an empty block, or one that has less by now, as what is in it had been copied and it was
    just being emptied, it is what other blocks say of themselves: unnamed has those pieces. So it is if the list does not have a log yet that was just
    begun. If they do not count, it is what all blocks say of themselves. That is not always what the boot program makes of them: see Start.worth() and has().
    begun: {number: its log} if that one was just begun, no table names it, and it looks like a bad block, so that the boot program would not find it.
    copies: finished_copies(). ends: open_ends() of the others.
    near: {block: one or two others that have the same songs, or newer ones} for blocks with songs that do not count. None if nothing in it can be
    read any more. only: those of them with pages that none of the others has. So they stay as they are.
    named: what the parts of the map name that are right, whether the tables count or not"""

    def __init__(self, chip):
        self.chip, self.now = chip, Start(chip, only_read=True)
        alone = Start(chip, True, only_read=True, refusing=())  # by what the pages say, whatever the tables say
        odd = [] if self.now.stuck or self.now.anew else nonsense(self.now)  # where a copy was only begun, the list still calls its block empty
        self.right = not self.now.stuck and not self.now.anew and all(words.endswith(NOT_EMPTY) for words in odd)
        sizes = [s.size for s in (self.now, alone) if not s.stuck]
        sizes += [t.part * PART + t.blocks for t in self.now.parts.values() if t.right and t.says == MAP and t.is_last]
        self.size = self.now.size if self.right else max((n for n in sizes if not n % 16 and n <= chip.blocks - (chip.blocks >> 8) - 29), default=0)
        if alone.stuck or alone.size < self.size:  # there are fewer good blocks now, but what is behind the end is still on the disk
            alone = Start(chip, True, only_read=True, refusing=(), size=self.size)
        said, seen = ({} if s.stuck else s.pieces() for s in (self.now, alone))
        held = {b for both in said.values() for those in both for b in those}
        # a piece in which there is nothing, say the tables. What a block has of it that was put aside is something old
        bare = {n: tuple(tuple(b for b in those if b not in self.worn) for those in both) for n, both in seen.items() if n not in said}
        self.unnamed = {n: both for n, both in {**seen, **bare}.items() if self.right and n < self.size and any(both) and
                        (not held & {*both[0], *both[1]} if n not in said else odd and (self.has_more(n, both, said[n]) or self.just_begun(n, both, said[n])))}
        self.copies = finished_copies(chip, self.now) if self.right else {}
        self.unnamed.update({n: ((block,), ()) for n, block in self.copies.items()})
        self.ends = {n: both for n, both in (open_ends(self.now) if self.right else {}).items() if n not in self.copies}
        self.pieces = {n: both for n, both in ({**said, **self.unnamed} if self.right else seen).items() if n < self.size}
        self.named = {b for t in self.now.parts.values() if t.right and t.says == MAP for b in t.entries[:t.blocks]}
        self.near, self.begun = self.rest(), {}
        for block in [b for b in self.near if self.right and b not in self.worn and cut_short(chip, b) and chip.last(b) == 1]:
            number = chip.page(block, 0).beside[1]
            base, log = self.pieces[number]
            if len(base) == 1 and not log and chip.age(block) - chip.age(base[0]) & 15 == 1:
                self.begun[number], self.pieces[number] = block, (base, (block,))
                del self.near[block]
        self.only = {b for b, near in self.near.items() if near and self.has_alone(b, near)}

    def pages(self, block):
        """{number of a page of the disk: where the newest one is in this block that can be read}"""
        there = ((i, self.chip.page(block, i)) for i in range((self.chip.last(block) or 0) + 1))
        return {p.beside[2] & 0xFFF: i for i, p in there if p.state == GOOD and p.beside[0] >> 12 == DATA}

    def has_alone(self, block, near):
        """Whether this block has pages that none of the others has, and something is in them"""
        others = {n for other in near for n in self.pages(other)}
        return any(n not in others and not is_blank(self.chip, block, i) for n, i in self.pages(block).items())

    def has_more(self, number, seen, said):
        """Whether these blocks have all that those have which the tables name for this piece, and more: one of them is a copy that takes the place
        of another one, which says that it is just as old. That is never one that the player has put aside"""
        if seen == said or self.worn.intersection(seen[0] + seen[1]):
            return False
        have, had = (content(self.chip, number, *both).keys() for both in (seen, said))
        gone = {b for those in said for b in those} - {*seen[0], *seen[1]}
        return have > had and all(self.chip.age(b) == self.chip.age(seen[0][0]) for b in gone if seen[0])

    def just_begun(self, number, seen, said):
        """Whether the tables only lack the first pages that were saved for this piece, as the power went away before the list had the block they are in. They
        are newer than what the tables name, and nobody else has them. In a block that the player has put aside they would be old ones"""
        new = {*seen[0], *seen[1]} - {*said[0], *said[1]}
        belongs = seen[0] == said[0] or not content(self.chip, number, *said)
        return bool(new) and belongs and not said[1] and not new & self.worn and all(self.chip.last(b) < FEW for b in new)

    @property
    def worn(self):
        """What the list says of blocks that were put aside"""
        return {b for b, often in zip(self.now.free, self.now.often) if WORN_OUT <= often < REPLACED}

    def rest(self):
        """Copies that were only begun, and what a finished one has replaced. The oldest of each piece come first. Before them what nobody can read any
        more, because the power went away while it was emptied: what it says of itself can look right, and the boot program goes by that"""
        chip, counted, rest, out = self.chip, {b for both in self.pieces.values() for those in both for b in those}, {}, {}
        for block in range(self.now.boot, chip.blocks):
            first = chip.page(block, 0)
            songs = first.beside[0] == DATA << 12 | 0x8FF | chip.number << 8 and first.beside[1] in self.pieces
            if first.state == EMPTY or block in counted or not songs and block not in self.named or is_marked(chip, block):
                continue
            if first.state == GOOD and songs:
                rest.setdefault(first.beside[1], []).append(block)
            elif first.state == BROKEN and not is_used(chip, block):
                out[block] = ()
        for number, blocks in rest.items():
            those = [b for both in self.pieces[number] for b in both]
            for block in sorted(blocks, key=lambda b: chip.age(b) - chip.age(those[0]) + 8 & 15):
                newer = [b for b in blocks if chip.age(b) - chip.age(block) & 15 == 1]
                out[block] = tuple([*those, *newer][:2])
        return out

    def spare(self, block):
        """near, for a block that can be emptied at once. While the tables do not count, the boot program believes a part of the map that is right, also
        if the block that it names has just been emptied. Then it takes the one that has the songs for something old, and empties that as well"""
        return () if block in self.only or not self.right and block in self.named else self.near.get(block, ())

    @property
    def replaced(self):
        """Those of them that the list calls empty already, with the mark that they still have to be emptied"""
        return [b for b, often in zip(self.now.free, self.now.often) if self.right and often & REPLACED and b in self.near]

    def lost(self, start):
        """What is not on the disk any more after this start: {number of its block: how many pages}. If a block counts for it now that did not before, and has pages
        that cannot be read, each of them can hide a good one: see hides()"""
        out, there, chip = {}, {} if start.stuck else start.pieces(), start.chip.twin()
        for n, both in self.pieces.items():
            now = there.get(n, ((), ()))
            if now == both and not any((b, 0) in chip.origins for those in both for b in those):
                continue
            got = {at: chip.origins.get(where, where) for at, where in content(chip, n, *now).items()}
            want, new = content(self.chip, n, *both), {*now[0], *now[1]} - {*both[0], *both[1]}
            less = sum(got.get(at) != where for at, where in want.items())
            if any(chip.page(b, page).state == BROKEN for b in new for page in range((chip.last(b) or 0) + 1)):
                less = len(want)
            if less:
                out[n] = less
        return out


def finished_copies(chip, now):
    """{number: the block with a finished copy of that piece, which no table names yet}. The list still calls it empty, but it has all pages, each in its
    place, and what the map names has not: that was just being emptied, or lacks its last pages. The player's own system goes by the same when it
    starts: look_at_empty() in os/src/nand.c. now: a Start whose tables count"""
    out = {}
    for block, often in zip(now.free, now.often):
        if often >= WORN_OUT or block >= chip.blocks:
            continue
        first = chip.page(block, 0)
        number = first.beside[1]
        if (first.state == GOOD and first.beside[0] == DATA << 12 | 0x8FF | chip.number << 8 and number < now.size and
                chip.page(now.map[number], chip.pages - 1).state != GOOD and len(content(chip, number, (block,), ())) == chip.pages):
            out[number] = block
    return out


# ---- the plans
def end(chip, steps, truth, worn, kept=()):
    """What the boot program makes of these steps. worn: {block: what is known of it}; kept: as in plan()"""
    outside = sorted({step.block for step in steps if not truth.now.boot <= step.block < chip.blocks})
    if outside:
        return End(None, [f"tables are said to be in block {', '.join(map(str, outside))}, where none can be"], {}, [])
    then = Making(chip, steps).chip
    start, no = Start(then), []
    if start.stuck:
        return End(start, [f"the boot program stands still: {start.stuck}"], {}, [])
    # sooner or later a start would end such a log. If the tables count then, it is lost, and always a page is written where it does not belong
    no += [f"there is only room for one more page in block {log.block}" for log, _ in start.full()[:1]]
    no += [f"the boot program would end the changes in block {log.block}" for log in start.ended[:1]]
    if start.anew and at_risk(start):
        no.append("another power cut could lose something")
    if start.anew and not start.kept() or not all(truth.now.boot <= block < chip.blocks for block in start.places):
        no.append("the tables do not last")
    if start.size < truth.size:  # and all that comes behind this chip would be in another place
        no.append(f"the disk gets smaller: {start.size} blocks, not {truth.size}")
    no += [f"a table goes into block {b}, which only looks empty" for b in start.doubtful]
    no += [f"a table goes into block {b}, which takes none" for b in start.upto if worn.get(b)]
    no += nonsense(start)[:1] + hiding(start)[:1]
    # once the tables count, the next round can do something about a log that looks like a bad block
    left = [b for b in left_over(start) if b not in worn and b not in kept and (truth.right or not cut_short(then, b))]
    no += [f"block {b} still has songs, and no table names it" for b in left[:1]]
    return End(start, no, truth.lost(start), [] if start.anew or no else some_day(then, truth))


def some_day(chip, truth):
    """The tables count, but sooner or later the boot program makes them anew all the same: those of the first chip in the second start after each
    installation, the others when the power goes away at the wrong moment. What would go wrong then: [sentence]"""
    start = Start(chip, True)
    if start.stuck:
        return [f"the boot program would stand still: {start.stuck}"]
    out = [f"the disk would get smaller: {start.size} blocks, not {truth.size}"] if start.size < truth.size else []
    out += [f"the boot program would end the changes in block {log.block}" for log in start.ended]
    now = truth.now if chip is truth.chip else Start(chip, only_read=True)
    out += [f"the changes in block {log.number} of the disk could be lost: the first page of block {log.block} cannot be read" for log in now.logs[:DISK_LOGS]
            if log and headless(chip, log.block)]
    return out + [f"{pages} pages of block {n} of the disk would be lost, or old ones" for n, pages in truth.lost(start).items()]


def at_risk(start):
    """The blocks of those parts of the map that count and name a block that this start empties. If the power goes away right after that, the next
    start believes them all the same, takes what has come in the place of that block for something old, and empties it as well"""
    gone = {step[1] for step in start.does if step[0] == "empty"}
    return [t.block for t in start.parts.values() if t.right and gone.intersection(t.entries[:t.blocks])]


def in_use(now):
    """The blocks of all tables, and those that the readable ones name for the disk and the system"""
    out = {t.block for t in (now.directory, now.list, *now.parts.values()) if t}
    out.update(b for t in now.parts.values() if t.right for b in t.entries[:t.blocks])
    return out | ({block for _, _, block in now.listed()} if now.list and now.list.right else set())


def listed(logs, empties):
    """What Making.put() needs for the list. logs: four numbers for each place; empties: [(block, how often it was emptied)]. If there are so few that
    the boot program would make the tables anew at every start, some that do not exist make up for the others. The places of the system's logs are
    left as the boot program leaves them: Nocturne signs its own lists there, see sign() in os/src/nand.c. This one is not its own, so it
    looks at everything itself before it saves anything"""
    logs = [log if i < DISK_LOGS or log[0] != NO else (NO, NO, NO, 0) for i, log in enumerate(logs)]
    known = sum(log[0] != NO for log in logs)
    empties = empties[:SPARES - known] + [(NOBODY, NEVER)] * (FEWEST - known - len(empties))
    rest = [NO] * (SPARES - len(empties))
    return LIST, [n for log in logs for n in log] + [n for at in (0, 1) for n in [e[at] for e in empties] + rest], len(empties) << 8


def better_list(chip, now, stubborn):
    """The list once more. Blocks that cannot be emptied are used up in it: whoever needs an empty one takes the one that was used least"""
    logs, steps = [numbers(now.list.data, 4 * i, 4) for i in range(LOGS)], Making(chip)
    steps.put(now.list.block, *listed(logs, [(b, NEVER if b in stubborn else often) for b, often in zip(now.free, now.often) if b != NO]))
    return steps.steps


def plans(chip, truth, worn, stubborn, kept):
    """(words, steps), the smallest first"""
    now, away = truth.now, [step for block, how in worn.items() for step in aside(chip, block, how, truth.spare(block))]
    words = ["a worn block is taken out of use"] if away else []
    known = {*in_use(now), *worn}
    odd = [Step("empty", block) for block in range(now.boot, chip.blocks) if block not in known and is_rubbish(chip, block)]
    spoilt = spoiled(chip, truth, worn)
    offered = {b for b, often in zip(now.free, now.often) if not WORN_OUT <= often < REPLACED}
    if now.list and now.list.sure and len(now.anew) <= now.few and (now.few or stubborn & offered):
        yield "; ".join(words + ["another list of the empty blocks"]), away + better_list(Making(chip, away).chip, now, stubborn)
    parts = [t.block for t in now.parts.values() if t.right and t.block not in worn]
    missing = [t.block for t in now.parts.values() if t.block in parts and t.says == MAP and any(n // PART == t.part for n in truth.unnamed)]
    lists = [t.block for t in (now.list, now.directory) if t and t.block not in worn]
    seen, lacks = [], tables_gone(chip, truth) > 0

    def anew(those):
        """The steps with which these tables do not count any more, and neither do the parts of the map that would be at risk"""
        while True:
            steps = all_changing(chip, those, lacks)
            then = Making(chip, away + steps).chip
            start = Start(then)
            risky = [b for b in at_risk(start) if start.anew and b in parts and b not in those]
            if not risky:
                sure = {step.block for step in steps}
                more = before_start(then, start, lacks or any(step.what == "empty" for step in steps))
                return those, steps + [step for step in more if step.block not in sure]
            those = risky + those  # these first: from then on nobody believes them any more
    for those in [], lists[:1], missing + lists[:1], parts + lists:
        those, steps = anew(those)
        if steps not in seen:
            seen.append(steps)
            what = [name for name, some in (("the list", lists), ("parts of the map", parts)) if any(b in those for b in some)]
            what = "all tables" if those == parts + lists else " and ".join(what)
            all_of_it = words + [f"the player makes {what} anew, from what is there"] * bool(those)
            yield "; ".join(all_of_it), away + steps
            if odd:
                yield "; ".join(["a block that only looks bad is used again", *all_of_it]), odd + away + steps
    all_of_them = all_changing(chip, parts + lists, lacks)
    ways = [([], not truth.right, ""), (all_of_them, True, ", all from what the pages say")]
    ways += [(all_of_them, False, ", in the place of old copies")] * bool(truth.near)
    for before, late, what in ways:
        own = by_hand(chip, truth, worn, kept, before, late, spoilt)
        if own:
            yield own[0] + what, own[1]


def spoiled(chip, truth, worn):
    """The blocks that the list calls empty, and that have something in them that nobody can use, as when the power went away with the first page"""
    known = {*in_use(truth.now), *worn, *truth.near, *put_aside(truth.now)}
    return [b for b in truth.now.spares if b < chip.blocks and b not in known and chip.page(b, 0).state != EMPTY and not is_used(chip, b)]


def by_hand(chip, truth, worn, kept, before=(), late=False, spoilt=()):
    """What the boot program cannot do, or would lose something with. Returns the words for that and the steps, or None. before: steps that come first;
    spoilt: see spoiled()

    1. Blocks with nothing that can be used are emptied, copies that were only begun, and what finished ones have replaced. late: those with songs
       are the last ones, once the tables count. None is emptied before, unless there is no room else, and then no part of the map counts any more.
    2. A log of the disk without room for one more page and its own table, and the block that it belongs to, are copied into an empty block, as
       many as there are. That block counts as old as the one it replaces, so the log still belongs to it, whenever the power goes away. The
       same is done with songs that a worn block has an old version of, see stale(). And with a block that its log has just become, if the power
       went away with one of its last two pages: with new tables it would be a log without room again. So no table is touched as long as that one
       and the old block are there. Both are emptied as soon as the copy has all: finished_copies(). Then the part of the map comes first, as it
       names a block that is empty now, and the boot program would believe it. The player's own system does the same.
    3. If the tables do not count: all of them, as the boot program would make them, but in blocks that take them. It would try one that takes
       nothing again and again. The disk stays as large as it was, even if there are fewer good blocks now. The directory and the list come last,
       and until then nothing counts. If the tables do count, only what changes: the parts of the map, then the list. They go on counting, but for
       the moment in which both are written.
    4. What the copies have replaced is emptied. Until then the list calls it empty with a mark."""
    now, words, copied = Making(chip, before, tables_gone(chip, truth) > 0), [], set()
    for block, how in worn.items():
        now.do(aside(now.chip, block, how, () if late or block in kept else truth.near.get(block, ())))
    if now.steps[len(before):]:
        words.append("a worn block is taken out of use")
    if spoilt:
        words.append("a block that only looks bad is used again")
        now.do([Step("empty", block) for block in spoilt])
    rest = {block: near for block, near in truth.near.items() if block not in kept and block not in worn}
    if rest:
        words.append("a copy that was only begun is emptied, or what one has replaced")
    if not late:
        now.do([Step("empty", block, near=near) for block, near in rest.items()])
    # nobody gets one of these for an empty one. Worn blocks that are missing here are bad ones for the boot program
    refusing = {b for b in worn if now.chip.kind(b) is not None} | {b for b in truth.near if now.chip.page(b, 0).state != EMPTY}
    stay = {*kept, *(b for b, how in worn.items() if b in kept or not aside(now.chip, b, how, truth.near.get(b, ())))}  # the others: in the next round
    counts = truth.right and not {*truth.unnamed} - {*truth.copies, *truth.ends} and not before and not worn.keys() & in_use(truth.now)
    ends = truth.ends if counts else {}
    while True:
        want = Start(now.chip, not counts, only_read=True, refusing=refusing)
        if not counts and not want.stuck and want.size < truth.size:
            want = Start(now.chip, True, only_read=True, refusing=refusing, size=truth.size)
        if want.stuck or counts and want.anew:
            return None
        lists = Lists(now, want, worn, kept, counts, truth)
        lists.replaced += [(block, near) for block, near in rest.items() if late]
        lists.empties[:0] = [(block, REPLACED | (now.chip.page(block, 0).beside[3] + 1 & 0x7FFF if near else 1)) for block, near in lists.replaced]
        late = False
        old = {number: block for number, block in stale(now.chip, truth, stay, counts).items() if lists.better_than(block)}
        full = [n for n in dict.fromkeys([*(log.number for log, _ in want.full()), *old, *ends]) if n not in copied]  # some are lost one day in any case
        if lists.room < 0 or full and not lists.room:
            return None
        # Whenever a table is written the power can go away, and then the boot program makes all of them anew. If that would lose something as it is now,
        # none is written before the copies are there. The list calls their blocks empty for so long: those that would be used as the last ones
        risky = counts and bool(some_day(now.chip, truth))
        alone = bool(ends) and bool(full)
        if alone and (len(full) > 1 or lists.last_one(truth.now) is None):
            return None
        copies = {number: lists.take(lists.last_one(truth.now) if alone else (lists.better_than(old.get(number)) or lists.free)[0 if risky else -1])
                  for number in full[:lists.room]}
        copied |= {*copies}
        if copies:
            words.append("songs are copied to where they belong")
            if counts and not risky and not alone:  # from now on nobody takes these blocks for empty ones, and else it says what it said
                lists.write(LIST)
            now.do([lists.copy_of(number, *to, old.get(number)) for number, to in copies.items()])
        if alone:
            now.do([Step("empty", block, near=near) for block, near in lists.replaced])
            lists.finish()
            lists.replaced = []
        if not counts:
            words.append("new tables")
            if not lists.write_anew():
                return None
        else:
            lists.begin()
            lists.write(MAP)
        lists.write(LIST)
        for block, near in lists.replaced:
            now.do([Step("empty", block, near=near)])
        if lists.replaced:
            lists.finish()
            lists.write(LIST)
        if len(copies) == len(full):
            return "; ".join(dict.fromkeys(words)), now.steps
        counts = True  # now they do, and there are empty blocks again


def stale(chip, truth, those, counts):
    """What the boot program would get wrong if it made the tables anew one day: {number of the disk's block: the worn one that is to blame, or None}.
    It goes by how old blocks say they are, and by which of two comes first. So it can take one with old songs for the right one, if that stays as
    it is: it can neither be emptied nor marked as bad, or not all that it has is somewhere else (those). Not if the right one is just as old, has
    all pages, and comes first. counts: also logs that do not look as if they belonged to the block that the tables name with them"""
    those = {chip.page(b, 0).beside[1]: b for b in truth.near if b in those and not is_aside(chip, b)}
    if not those and not counts:
        return {}
    start = Start(chip, True)
    wrong = {*truth.lost(start), *(log.number for log in start.ended)}
    out = {n: block for n, block in those.items() if start.stuck or n in wrong}
    return out | {n: None for n in sorted(wrong - {*out}) if counts and not start.stuck and truth.pieces.get(n, ((), ()))[1]}


class Lists:
    """The tables as they are to be. now: a Making; want: the Start that says what is to be in them; counts: whether they do, and are only changed"""

    def __init__(self, now, want, worn, kept, counts, truth):
        self.now, self.want, self.worn, self.replaced, self.begun, chip = now, want, worn, [], truth.begun, now.chip
        self.ends = truth.ends if counts else {}
        self.heads = dict(zip((DIRECTORY, LIST), want.places))
        self.places = [b if b and b not in worn else NO for b in want.places[2:]]
        self.image, self.map = list(want.image), list(want.map)
        if counts:
            gone = {step.block for step in now.steps if step.what == "empty" and is_empty(chip, step.block)}
            self.logs = [list(numbers(want.list.data, 4 * i, 4)) for i in range(LOGS)]
            self.empties = [(b, NEVER if b in worn else often & ~REPLACED if b in gone else often) for b, often in zip(want.free, want.often)
                            if b not in (NO, NOBODY, *self.begun.values(), *truth.copies.values()) and (b not in kept or often & ~REPLACED >= WORN_OUT)]
            self.empties += [(b, 1) for b in sorted(gone - {b for b, _ in self.empties})]
            for number, block in truth.copies.items():  # what it was made of: one that was just being emptied may only look empty
                self.empties += [(b, REPLACED | 1) for b in (self.map[number], self.unlist(number)) if b < chip.blocks and b not in dict(self.empties)]
                self.map[number] = block
            can = {b for b, often in self.empties if often < WORN_OUT}
        else:
            self.logs = [[log.number, log.block, chip.last(log.block) or 0, 0] if log else [NO, NO, NO, 0] for log in want.logs]
            used = {*want.places, *want.image, *want.map, *(log.block for log in want.logs if log), *worn, *kept, *range(want.boot)}
            can = {b for b in range(chip.blocks) if want.used[b] == FREE and b not in used and is_empty(chip, b)}
            self.empties = [(b, 0) for b in sorted(can, reverse=True)]
        often = dict(self.empties)
        can = {b for b in can if b < chip.blocks and b not in worn and is_empty(chip, b)}
        # The first block of a chip is only good for a directory or a list. Where the map names it, the boot program takes that for no block at all
        self.free, self.first = sorted(can - {0}, key=lambda b: (-often[b], b)), [0] * (0 in can)
        self.room = len(self.free) - (0 if counts else self.places.count(NO) + 3)

    def take(self, block=None):
        """This empty block, or the one that was used least, and how often it has been emptied"""
        block = self.free[-1] if block is None else block
        often = dict(self.empties)[block]
        (self.free if block else self.first).remove(block)
        self.empties.remove((block, often))
        return block, often

    def unlist(self, number):
        """This piece has no log any more. Returns the block of the one it had"""
        for i, those in enumerate(self.logs[:DISK_LOGS]):
            if those[0] == number:
                self.logs[i] = [NO, NO, NO, 0]
                return those[1]
        return self.begun.get(number, NO)

    def last_one(self, now):
        """The empty block that the player would use last, by what its list says now. None if there is none behind the ones for tables"""
        those = [(often, i, b) for i, (b, often) in enumerate(zip(now.free, now.often)) if b in self.free and b >= now.within and often < WORN_OUT]
        return max(those)[2] if those else None

    def better_than(self, old):
        """The empty blocks for a copy that the boot program prefers to this one, see stale(): of two with all pages it takes the first one"""
        return [b for b in self.free if old is None or b < old or self.now.chip.last(old) < self.now.chip.pages - 1]

    def copy_of(self, number, to, often, old=None):
        """The step that puts together, in this empty block, what the log of this piece has and the block that it belongs to. old: see stale()"""
        chip = self.now.chip
        base, log = self.ends.get(number) or (self.map[number], self.unlist(number))
        held = [b for b in (base, log) if chip.page(b, 0).state != EMPTY]
        where = content(chip, number, tuple(b for b in held if b == base), tuple(b for b in held if b == log))
        self.map[number] = to
        self.empties = [(b, often) for b, often in self.empties if b not in held]
        if base not in held:
            self.empties.append((base, 0))
        for block in held:  # the older one is emptied first: what is not in the copy has something newer in the log
            self.replaced.append((block, (to, log) if block == base and log in held else (to,)))
            self.empties.insert(0, (block, REPLACED | chip.page(block, 0).beside[3] + 1 & 0x7FFF))
        age = chip.age(log) - 1 if old is None else chip.age(old)
        beside = DATA << 12 | 0x8FF | chip.number << 8, number, age << 12 & 0xF000, often
        return Step("copy", to, 0, beside, tuple(where.get(page) for page in range(chip.pages)))

    def finish(self):
        """What the copies have replaced is empty now"""
        gone = [block for block, _ in self.replaced]
        self.empties = [(b, often & ~REPLACED if b in gone else often) for b, often in self.empties]

    def part(self, i):
        """What this part has to say: kind, blocks, third number, whether it is the last one"""
        want = self.want
        if i < want.lists:
            return IMAGE, self.image, len(self.image) << 8, True
        n = i - want.lists
        blocks = self.map[n * PART:min((n + 1) * PART, want.size)]
        return MAP, blocks, (len(blocks) & 255) << 8 | n, i == len(self.places) - 1

    def new_parts(self):
        """The places of all parts of the map that say something else so far"""
        for i, block in enumerate(self.places):
            kind, blocks, _, last = self.part(i)
            t = self.want.parts.get(i)
            if block == NO or not t or not t.sure or (t.says, list(t.entries), bool(t.is_last)) != (kind, blocks + [NO] * (PART - len(blocks)), last):
                yield i

    def begin(self):
        """While the tables count: these parts are being changed, and after them the list. Or else the power could go away when a part names a new block that
        the list still calls empty. The part comes first: while it counts, the boot program believes it, and empties the new block"""
        parts = [self.places[i] for i in self.new_parts()]
        for block in parts + [self.heads[LIST]] * bool(parts):
            self.now.mark(block)

    def write(self, what):
        """The list as it is now, or all parts of the map that say something else so far"""
        if what == LIST:
            self.now.put(self.heads[LIST], *listed(self.logs, self.empties))
            return
        for i in [*self.new_parts()]:
            self.places[i] = self.take()[0] if self.places[i] == NO else self.places[i]
            self.now.put(self.places[i], *self.part(i))

    def place(self, behind, other=None):
        """A block among the first ones, behind this one: the first empty one. If there is none, a part of the map gives away its own. other: where the
        other table could stay, which has to come behind this one as well, or -1 if it needs a place, too"""
        want = self.want
        own = {b: i for i, b in enumerate(self.places) if i >= want.lists and behind < b < want.within}
        can = sorted([*own, *(b for b in self.first + self.free if behind < b < want.within)])
        if other is not None:
            can = [b for b in can if b < max(other, can[-1])]
        if not can:
            return NO
        block = next((b for b in can if b not in own), can[0])
        if block in own:
            i = own[block]
            self.places[i] = self.take()[0]
            self.now.put(self.places[i], *self.part(i))
            self.now.do([Step("empty", block)])
            return block
        return self.take(block)[0]

    def write_anew(self):
        """All but the list, which comes last. Whether there is a place for each"""
        now, old, worn, want = self.now, dict(self.heads), self.worn, self.want
        for block in old.values():
            if block != NO and block not in worn:
                now.mark(block)
        self.write(MAP)
        # The boot program looks until it has a directory and a list that are right, and what is left in a worn block can be right by chance. Of two
        # right ones the later one counts. So the new one comes behind that block, and the other table, too, or it would not get that far
        left = {b: kind for b in worn if b < want.within and (kind := (now.chip.kind(b) or 0) >> 4) in old}
        behind = max(left, default=-1)
        stay = {kind: -1 if block == NO or block in worn else block for kind, block in old.items()}
        first, second = sorted(old, key=lambda kind: kind not in left.values())
        for kind, other in (first, stay[second] if left else None), (second, None):
            self.heads[kind] = stay[kind] if stay[kind] > behind else self.place(behind, other)
            if self.heads[kind] == NO:
                return False
            behind = self.heads[kind] if left else behind
        others = {*old.values(), *want.places[2:], *(block for what, block, *_ in want.does if what == "empty")}
        for block in sorted(others - {*self.heads.values(), *self.places, *worn, NO}):  # tables that nobody needs any more. One of them could still count
            if not is_used(now.chip, block) and now.chip.page(block, 0).state != EMPTY:
                now.do([Step("empty", block)])
                self.empties.append((block, 0))
        if now.chip.number and is_empty(now.chip, 0) and 0 not in {*self.heads.values(), *worn}:
            # one day the boot program would take it for a part of the map, and then every start would make all tables of this chip anew
            self.empties = [(b, often) for b, often in self.empties if b]
            now.do(aside(now.chip, 0, REFUSED, ()))
        now.put(self.heads[DIRECTORY], DIRECTORY, self.places, len(self.places) << 8)
        return True


def plan(chip, truth=None, worn=None, tried=(), stubborn=frozenset(), kept=frozenset()):
    """The first plan that gets through without a loss, now and later, else the one with the smallest. worn: {block: what is known of it}; tried:
    words of plans that did not work; stubborn: blocks that the boot program could not empty; kept: blocks that the player leaves as they are"""
    truth, why, best, least = truth or Truth(chip), [], None, None
    said = truth.now.directory, truth.now.list, *truth.now.parts.values()
    worn = {**{t.block: HOPELESS for t in said if t and is_marked(chip, t.block)}, **(worn or {})}  # the directory may name one marked as bad
    for words, steps in plans(chip, truth, worn, stubborn, kept):
        if words in tried:
            continue
        then = end(chip, steps, truth, worn, kept)
        if then.no:
            why.append(f"{words or 'nothing is done'}: {'; '.join(then.no)}")
            continue
        found, loss = Plan(words, steps, then.start, then.lost), (sum(then.lost.values()), len(then.later))
        if not any(loss):
            return found
        if not best or loss < least:
            best, least = found, loss
    return best or Plan("", why, None, {})


# ---- what is put in order so far
ONLY_CUT = True  # only what is left of something that was being saved when the power went away. All else is refused, see beyond()


def half_done(chip, now, t):
    """Whether this table was just being written: its last page does not count, or only by chance, and the table before it in the same block does. In between
    there may be some that the power went away with in later tries. Nobody can read those, or they only say that it is being changed.
    Or it is a part of the map that was just moved. While there are two blocks with it the boot program empties the second one, whatever is in it"""
    for page in range((t.page or 0) - 1 & ~1, max(-1, (t.page or 0) - 2 * CUTS), -2):
        p = chip.page(t.block, page, 1)
        if p.state == GOOD and total(p.data) == p.beside[1]:
            return True
        if p.state == GOOD and p.beside[1] != BEING_CHANGED and page < (t.page or 0) - 2:
            break
    part = next((i - now.lists for i, other in now.parts.items() if other is t), -1)
    both = (Table(chip, b, MAP) for b in range(now.boot, now.within) if chip.kind(b) in (MAP << 4 | 8 * n | chip.number for n in (0, 1))) if part >= 0 else ()
    return any(other.sure and other.part == part for other in both)


def half_second(chip, now, kind, part=None):
    """The same with the second page of a block in which there is one table so far: then it looks like a bad one, and no such table is found"""
    said = kind << 12 | 0xFF | chip.number << 8
    those = (b for b in range(now.boot, now.within) if chip.kind(b) is None and chip.page(b, 0).beside[0] & 0xF7FF == said)
    return any((p := chip.page(b, 0, 1)).state == GOOD and total(p.data) == p.beside[1] and part in (None, p.beside[2] & 255) and not is_marked(chip, b)
               for b in those)


def worn_out(chip, now):
    """The worn blocks that anything here speaks of: those that the player has put aside, and those marked as bad that a table names all the same.
    Not the good one among the first ones that Nocturne keeps for its tables. It has the lowest of these counts, and nothing in it, or a table that was
    just begun there"""
    used = in_use(now)
    kept = {b for b, often in zip(now.free, now.often) if often == WORN_OUT and b < now.within and (chip.last(b) or 0) < 4 and not is_used(chip, b)}
    out = {b for b, often in zip(now.free, now.often) if b != NO and WORN_OUT <= often < REPLACED} - kept
    return sorted(out | {b for b in range(now.boot, chip.blocks) if (b in used if is_marked(chip, b) else is_aside(chip, b))})


def halves(now):
    """The tables that do not count"""
    return [t for t in (now.directory, now.list, *now.parts.values()) if t and not t.sure]


def tables_gone(chip, truth):
    """How many tables there are of which nothing is left, not even one that was just being written, or moved"""
    now = truth.now
    parts = [(IMAGE, 0)] * now.lists + [(MAP, i) for i in range(-(-truth.size // PART))]  # nothing else says how many there are to be
    return (sum(not half_done(chip, now, t) for t in halves(now)) +
            sum(not t and not half_second(chip, now, kind) for kind, t in ((DIRECTORY, now.directory), (LIST, now.list))) +
            sum(i not in now.parts and not half_second(chip, now, *those) for i, those in enumerate(parts)))


def odd_tables(chip, truth):
    """Whether a cut cannot leave the tables like this. Each table that does not count was just being written, or moved. One of them may be gone, as its
    block was just being emptied, or was empty and got its first page: when a block with tables is full, the boot program begins there anew. That
    is only so if nothing else is odd, and what the pages say of themselves leaves no doubt what is on the disk"""
    now, missing = truth.now, tables_gone(chip, truth)
    short = now.list and now.list.right and now.known() < FEWEST
    whole = any(t.why == CANNOT_BE for t in halves(now))
    return bool(now.stuck or short or whole or missing > 1 or missing and (truth.near or truth.only))


def beyond(chip, truth, found, kept=()):
    """What there is in this chip that a save does not leave behind when it is cut off: [sentence]. found: the Plan for this chip; kept: as in plan()"""
    now, named = truth.now, {**truth.now.pieces(), **truth.copies}
    out = [f"block {block} is worn out" for block in worn_out(chip, now)]
    if odd_tables(chip, truth):
        out.append("; ".join(filter(None, (*now.anew[:2], now.stuck))) or "a table can only be read by chance")
    if not now.anew and not now.stuck:
        out += [why for why in nonsense(now) if not why.endswith((NOT_EMPTY, BY_CHANCE, OLDER))]
    out += [f"there is no room left in block {log.block}, with changes in block {log.number} of the disk" for log, _ in now.full()]
    out += [f"the first page of block {log.block}, with changes in block {log.number} of the disk, cannot be read any more" for log in now.logs[:DISK_LOGS]
            if log and headless(chip, log.block)]
    out += [f"many pages of block {block}, with changes in block {number} of the disk, cannot be read" for number, (_, log) in sorted(truth.pieces.items())
            if number not in {*truth.copies, *truth.ends} for block in log if hides(chip, block)]
    out += [f"block {block} has old songs with pages that nobody else has" for block in sorted({*truth.only, *kept})]
    out += [f"no table names what there is of block {number} of the disk" for number, both in sorted(truth.unnamed.items())
            if number not in named and any(chip.last(block) >= FEW for those in both for block in those)]
    # These are put into another block: logs that look like a bad one, and a block that its log has just become, and that has lost its last pages again
    again = {log.number for log in now.logs[:DISK_LOGS] if log and cut_short(chip, log.block)} | {*truth.begun}
    again |= {number for number, (_, new) in truth.ends.items() if chip.in_order(new)[0] >= chip.pages - TAIL}
    again = again if len(again) == 1 else set()  # with two of them the power could go away when one is there, and the other one is not
    then = end(chip, found.steps, truth, {}) if found.start else None
    if not then or then.no or then.lost or then.later:
        why = "; ".join([*(() if found.start else found.steps), *(then.no if then else ())][:1])
        out.append("nothing puts it in order without a loss" + f": {why}" * bool(why))
    elif any(step.what == "copy" and step.beside[1] not in again or step.what == "write" and not any(step.beside) for step in found.steps):
        out.append(f"it takes more than new tables: {found.words}")
    return out


# ---- all of it, round after round
ROUNDS, MOST = 16, 290  # seconds: a player's own time limit goes up to 300


def patience(starts):
    """How many seconds the maker's driver may take for this. It reads every page of a log that has no table, and may copy whole blocks."""
    copies = sum(step[0] == "copy" for start in starts for step in start.does)
    return min(MOST, 20 + 5 * copies + sum(5 * bool(start.anew) + 2 * sum(log is not None for log in start.logs) for start in starts))


class Repair:
    """player: what can be done with it
      .look(chips): these chips as they are now, {number: tables.Chip}
      .plan(steps): this is what comes next
      .do(number, step): None, or why the chip did not take that. STAYS if something could get lost with it
      .make(seconds): the maker's driver starts once, and makes the tables that are missing. Whether it came to its end
      .agree(pages): whether so many pages of the disk may get lost, if nothing else helps
    Nothing is changed before there is a plan for every chip: that driver always does something to all of them. only_cut: as ONLY_CUT.
    Afterwards .left is empty if all is well: else {number of a chip: [why nothing helps]}. .done: {number: [words of what was done]}; .lost:
    {number: as in Plan}"""

    def __init__(self, player, chips, only_cut=None):
        self.player, self.numbers, self.only_cut, self.beyond = player, range(chips), ONLY_CUT if only_cut is None else only_cut, {}
        kinds = dict, set, list, set, set, set
        self.worn, self.tried, self.done, self.stubborn, self.kept, self.once = ({n: kind() for n in self.numbers} for kind in kinds)
        self.expected, self.left, self.lost, self.agreed = {}, {}, {}, 0
        self.ended = True  # whether the maker's driver came to its end. If not, nothing is known of the chips after the one where it stood still

    def run(self):
        for _ in range(ROUNDS):
            chips = self.player.look(self.numbers)  # every time all of them: that driver always does something to those that were fine as well
            todo = [n for n in self.numbers if not self.fine(n, chips[n])]
            if todo and self.only_cut:
                self.left.update({n: why for n, why in self.beyond.items() if why})
            if self.left or not todo or not self.may():
                break
            if self.change(todo) and any(found.start.anew for found in self.expected.values()):
                self.ended = self.player.make(patience(found.start for found in self.expected.values()))
        else:
            self.left = {n: [f"it did not get better: {'; '.join(self.done[n])}"] for n in todo}
        return not self.left

    def fine(self, n, chip):
        """Whether nothing has to be done with this chip. If something has to, there is a plan then, or a reason why none helps"""
        truth, worn = Truth(chip), self.worn[n]
        if n in self.expected:
            self.learn(n, truth.now, self.expected.pop(n))
        kept = self.kept[n] | truth.only
        as_it_is, rest = end(chip, [], truth, worn, kept), {*truth.replaced} - kept
        found = Plan("", [], as_it_is.start, {})
        if as_it_is.no or as_it_is.lost or as_it_is.start.anew or as_it_is.later:
            found = plan(chip, truth, worn, self.tried[n], self.stubborn[n], kept)
        if rest and found.start and not found.steps and not found.start.anew:  # nothing is wrong, but something is not finished
            words, steps = by_hand(chip, truth, worn, kept) or ("", [])
            found = Plan(words, steps, end(chip, steps, truth, worn, kept).start, {})
        if self.only_cut:
            tired = [f"block {block} takes nothing any more" for block in worn] + [f"block {block} does not get empty" for block in self.stubborn[n]]
            self.beyond[n] = tired + beyond(chip, truth, found, kept)
        if found.start:
            self.expected[n] = found
        else:
            self.left[n] = found.steps
        return bool(found.start) and not found.steps and not found.start.anew  # there may be something odd that nothing makes better or worse

    def learn(self, n, now, plan):
        """Which blocks took no table when the maker's driver started, which ones it could not empty, and whether the plan was a good one"""
        directory, listed, *parts = plan.start.places  # they are written in this order: the parts, the directory, the list
        sure = {t.block for t in (now.directory, now.list, *now.parts.values()) if t and t.sure}
        missing = [b for b in (*parts, directory, listed) if b in plan.start.upto and b not in sure and now.boot <= b < now.chip.blocks]
        for block in missing if self.ended else missing[:1]:
            self.refuse(n, block)
        if not now.anew and not now.stuck:
            to_empty = {step[1] for step in plan.start.does if step[0] == "empty"}
            self.stubborn[n] |= {b for b in to_empty.intersection(now.spares) if now.chip.page(b, 0).state != EMPTY}
        elif not missing:
            self.tried[n].add(plan.words)
        if not self.ended and (now.stuck or now.anew):  # here it stood still
            self.expected.clear()

    def may(self):
        """Asks before something gets lost"""
        lost = {n: {**self.lost.get(n, {}), **found.lost} for n, found in self.expected.items() if found.lost}
        pages = sum(sum(those.values()) for those in {**self.lost, **lost}.values())
        if pages > self.agreed and not self.player.agree(pages):
            self.left = {n: [f"{self.expected[n].words}: {gone} pages of block {number} of the disk would be lost" for number, gone in those.items()]
                         for n, those in lost.items()}
            return False
        self.agreed = max(pages, self.agreed)
        self.lost.update(lost)
        return True

    def refuse(self, n, block):
        """Once is no reason to call a block worn: if the power went away with a page, the one that shares its cells is lost as well, some pages later"""
        if block in self.once[n]:
            self.worn[n][block] = min(self.worn[n].get(block, SOUND) + 1, HOPELESS)
        self.once[n].add(block)

    def change(self, todo):
        """Whether all steps went well. Else it has to be looked at again, and there will be another plan"""
        well = True
        self.player.plan([step for n in todo for step in self.expected[n].steps])
        for n in todo:
            for step in self.expected[n].steps:
                why = self.player.do(n, step)
                if why:
                    if why == STAYS:
                        self.kept[n].add(step.block)
                    else:
                        self.refuse(n, step.block)
                    well = False
                    break
            else:
                self.done[n] += [self.expected[n].words or "the player puts its tables in order by itself"]
        if not well:
            self.expected.clear()
        return well
