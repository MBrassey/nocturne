"""What the cells of the storage chips do, for the model in storage_sim.py: what is left if the power goes away while a page is written or a block is
emptied, and what comes of it later. Switched on with CHIPS=real in the environment: docs/dev/store.md.

All numbers were measured on the chips of a player, on blocks that were not in use: 512 pages of 16 KB in a block, two bits in a cell, about 20,000
pages written and 500 orders broken off. The chip says "done" after each of them. tools/test_chips.py has the same numbers once more, as they were
measured, and compares.

- Two pages share their cells. The first one of a pair is written fast. The second one comes some pages later and is slow, and while it is written the
  first one is in danger, however long it has been there.
- A page that was broken off early looks empty at every reading level, and is not. What is written over it is whole if it is the same again. Anything
  else cannot be read, often not at once but when more pages are behind it, and neither can its partner. Reading back does not show that.
- The same once more over a slow page that had got far is whole as well. But its partner, which could still be read until then, is gone: a quarter of its
  bits are wrong.
- A block whose emptying was broken off late looks empty, too, and loses much of what is written to it. If it was broken off early, its first page still
  says what the block was, and next to nothing behind that can be read.
- Zeros over a page that is there make it unreadable only if its partner is not written yet. Else the page stays as it was, and its partner is gone."""
import math, random, struct

FAST, SLOW, EMPTYING = 606, 2600, 6000  # microseconds, for a page and for a block
MOST = 40                               # so many wrong bits in a KB can be corrected
UNTOUCHED, LOOKS_EMPTY = 'untouched', 'looks empty'

# The rows of what was measured, in microseconds: with ('row', n) as Flash.way the power goes away in the n-th one
ROWS = {'fast': ((0, 45), (55, 200), (225, 340), (350, 374), (376, 430), (450, 606)),
        'slow': ((0, 90), (120, 200), (240, 800), (900, 1350), (1400, 1600), (1700, 2000), (2100, 2300), (2400, 2600)),
        'erase': ((0, 470), (600, 1200), (1500, 1800), (2100, 2900), (3100, 3400), (3500, 3900), (4000, 4150), (4300, 6000))}
AIMED = tuple(('row', n) for n in range(8))
# The ways of the plain model, so that whoever asks for one of them gets what is like it: what the page says of itself is right, twice; it is anything; it looks empty. Of a block that is emptied:
# its slow pages are gone; all but the first ones; all; it looks empty
HALF = {'fast': ((345, 374), (290, 344), (225, 289), (55, 155)),
        'slow': ((1700, 2050), (1350, 1690), (850, 1340), (110, 440)),
        'erase': ((600, 1340), (1400, 1900), (2000, 3000), (3100, 4150))}

# What is left of a page: up to so many microseconds, and then (how often, from, to): so many wrong bits in its worst KB, None = it looks empty. At once | with more pages behind it
E = None
ITSELF_FAST = ((160, ((1, E),), ((1, E),)),
               (212, ((.85, E), (.15, 1200, 2800)), ((.5, E), (.5, 1900, 2800))),
               (290, ((.4, E), (.6, 1180, 3290)), ((.1, E), (.9, 340, 2000))),
               (345, ((1, 60, 2000),), ((.85, 135, 630), (.15, 5, 12))),
               (375, ((1, 250, 670),), ((1, 43, 166),)),
               (440, ((.7, 49, 330), (.3, 21, 39)), ((.25, 43, 55), (.75, 2, 39))))
ITSELF_SLOW = ((450, ((1, E),), ((.93, E), (.07, 2500, 3300))),
               (850, ((.6, E), (.4, 2500, 3800)), ((.4, E), (.6, 2200, 3000))),
               (1350, ((1, 2100, 2600),), ((1, 2000, 2400),)),
               (1680, ((1, 1340, 2100),), ((1, 1030, 2050),)),
               (2060, ((1, 58, 1290),), ((1, 44, 860),)),
               (2260, ((.6, 42, 216), (.4, 9, 39)), ((.3, 62, 102), (.7, 6, 31))))
# The same of the first page of the pair, when the second one is broken off. That of a page 4k+1 takes the blow a little later
FIRST = ((105, (), ()), (220, ((1, 3, 9),), ((1, 42, 88),)), (1350, ((1, 60, 3900),), ((1, 80, 2460),)), (1550, ((1, 83, 790),), ((.7, 22, 35), (.3, 42, 140))),
         (1680, ((.25, 42, 228), (.75, 8, 38)), ((1, 3, 30),)), (2400, ((1, 1, 19),), ()))
FIRST_LATE = ((290, (), ()), (430, ((1, 2, 9),), ((1, 3, 20),)), (520, ((.5, 42, 49), (.5, 36, 40)), ((1, 58, 81),))) + FIRST[2:]
# And of the second one, if it is written behind a first one that was broken off
SECOND = ((50, ()), (290, ((1, 64, 490),)), (345, ((.85, 55, 230), (.15, 2, 4))), (375, ((.2, 41, 42), (.8, 18, 35))), (440, ((1, 1, 25),)))


def pairs(pages):
    """The second page of each pair: the first one. The beginning and the end of a block are not like the rest. A chip with 16 pages in a block has one bit in a cell, and no pairs"""
    if pages < 24: return {}
    return {6: 1, 9: 5, 12: 7, 13: 8, **{page + 6: page for page in range(10, pages - 12) if page % 4 > 1}, pages - 4: pages - 9, pages - 1: pages - 5}


def one_of(*rows):
    """(how often, from, to) or (how often, None): one of them by chance"""
    share, *what = random.choices(rows, [row[0] for row in rows])[0]
    return random.randint(*what) if what[0] is not None else LOOKS_EMPTY


def until(table, us):
    """the first row that goes so far, without that number; None: the page is done by then"""
    return next((row[1:] for row in table if us < row[0]), None)


def garbled(data, wrong):
    """the same with about so many wrong bits in each KB"""
    size, mask = len(data), -1
    for _ in range(max(1, round(math.log2(8192 / min(wrong, 4096))))): mask &= int.from_bytes(random.randbytes(size), 'little')
    return (int.from_bytes(data, 'little') ^ mask).to_bytes(size, 'little')


class Cut:
    """Where the power went away: what, which page, after how many microseconds, and what that leaves of the page and of the one that shares its cells, at once and later"""
    def __init__(self, what, page, us, first, itself=(UNTOUCHED, UNTOUCHED), other=(None, None)):
        self.what, self.page, self.us, self.first, self.itself, self.other = what, page, us, first, itself, other

    def hurts(self):
        """Can the block look like a bad one after that? That is for its first two pages to say"""
        if self.what == 'erase': return 1350 <= self.us < 3420
        gone = lambda wrong: isinstance(wrong, int) and wrong > MOST
        return self.page < 2 and any(map(gone, self.itself)) or self.first is not None and self.first < 2 and any(map(gone, self.other))

    def how(self):
        if self.what == 'erase': return 'before' if self.us < 530 else 'after' if self.us >= 4200 else 'half'
        return 'before' if self.itself[0] == UNTOUCHED else 'after' if self.itself[0] == 'whole' else 'half'


class Cells:
    """What is known of the cells and nobody can see: of one Flash, whose pages (p), and those of them that cannot be read (fail, hard), it changes"""
    def __init__(self, pages, end=None, rules=False):
        self.pages, self.first = pages, pairs(pages)
        self.rules = rules                  # is a system wrong that does what these chips do not forgive? See broken_rules()
        self.fresh, self.marks, self.ours = set(), {}, set()    # in this run of the system: blocks that it has emptied; chips with a mark as the last page of a list; blocks it has written to
        self.second = {first: second for second, first in self.first.items()}
        self.end = end                      # how the last page of a block is after a while if its number can be divided by four: so many wrong bits, 'level' (only to be read with another one), 'lost', or None: as measured
        self.cut = {}                       # (block, page): what was to be written there, after how many us it was broken off, and whether something else had been begun there before
        self.doomed = {}                    # (block, page): so many wrong bits it will have if it is written, because of the first one of its pair
        self.shallow = {}                   # blocks that were not quite emptied: after how many us that was broken off, and which pages were there
        self.bits = {}                      # so many wrong bits in the worst KB of a page that is not quite healthy
        self.soon = {}                      # (block, page): after so many more pages it will be so: wrong bits, or LOOKS_EMPTY; and what was written there
        self.last = {}                      # the weak last pages: what they hold, and how weak they are
        self.taken = ()                     # what the power took along with the second page of a pair: block, page, and what the first one held
        self.story = []                     # what has happened to them, in words, for whoever looks for the reason of a loss

    def twin(self):
        c = Cells.__new__(Cells)
        c.__dict__ = {**self.__dict__, 'cut': dict(self.cut), 'doomed': dict(self.doomed), 'shallow': dict(self.shallow), 'bits': dict(self.bits), 'soon': dict(self.soon), 'last': dict(self.last),
                      'story': self.story[-200:], 'fresh': set(self.fresh), 'marks': dict(self.marks), 'ours': set(self.ours)}
        return c

    def kind(self, what, page): return 'erase' if what == 'erase' else 'slow' if page in self.first else 'fast'

    def tell(self, at, *what): self.story.append('block %d page %d: ' % at + ' '.join(map(str, what)))

    def about(self, block):
        """what has happened to this block"""
        return [line for line in self.story if line.startswith('block %d ' % block)]

    # ---- the power goes away

    def moment(self, what, page, way):
        """After how many microseconds? way: a number; ('row', n); one of the plain model; or None: by chance, half of them at any time, the others in one of the rows, as some are short"""
        kind = self.kind(what, page)
        rows, whole = ROWS[kind], {'fast': FAST, 'slow': SLOW, 'erase': EMPTYING}[kind]
        if way is None: way = ('row', random.randrange(len(rows))) if random.random() < .5 else random.uniform(0, whole)
        if not isinstance(way, tuple): return way
        how, n = way
        return 0 if how == 'before' else whole if how == 'after' else random.uniform(*(rows[n % len(rows)] if how == 'row' else HALF[kind][n]))

    def draw(self, what, page, way):
        us, first = self.moment(what, page, way), self.first.get(page)
        if what == 'erase': return Cut(what, page, us, None)
        slow = first is not None
        if us < (105 if slow else 50): return Cut(what, page, us, first)
        row = until(ITSELF_SLOW if slow else ITSELF_FAST, us)
        itself = [one_of(*part) for part in row] if row else ['whole', 'whole']
        if itself[0] != LOOKS_EMPTY and itself[1] == LOOKS_EMPTY: itself[1] = itself[0]      # what can be seen does not go away again
        if not slow: return Cut(what, page, us, first, tuple(itself), (self.to_come(us), None))
        now, then = until(FIRST_LATE if page % 4 == 1 and page < self.pages - 1 and page > 9 else FIRST, us) or ((), ())
        now, then = one_of(*now) if now else None, one_of(*then) if then else None
        if now and now > MOST and then and then <= MOST and us < 1350: then = now
        return Cut(what, page, us, first, tuple(itself), (now, then))

    def to_come(self, us):
        """how many wrong bits the second page of a pair will have if the first one was broken off then"""
        row = until(SECOND, us)
        return one_of(*row[0]) if row and row[0] else None

    def broken_off(self, f, block, page, new, cut):
        """what the chip holds after that"""
        at = block, page
        if cut.what == 'erase': return self.emptied_to(f, block, cut.us)
        if cut.itself[0] == UNTOUCHED: return self.tell(at, f'broken off after {cut.us:.0f} us: nothing has happened')
        was = self.cut.get(at)
        if at in f.p and not was: self.over(f, at, new); return self.tell(at, 'and that was broken off')      # over something that was there
        self.behind(f, at)
        if cut.itself[0] == 'whole':
            f.top[block] = max(page, f.top.get(block, -1))
            self.write(f, at, new); return self.tell(at, f'off after {cut.us:.0f} us: it was done by then')
        mixed = bool(was and (was[2] or was[0] != new))
        if was and not mixed and was[1] >= cut.us: return self.tell(at, 'broken off once more, earlier: as before')
        self.cut[at] = new, cut.us, mixed
        now, then = cut.itself
        if at in f.p and now == LOOKS_EMPTY: now = then = 2000                                                # it was broken already, and everybody could see that
        if mixed and isinstance(then, int) and then <= MOST: then = 200
        self.become(f, at, now, new)
        if then != now: self.soon[at] = random.randint(1, 8), then, new
        self.tell(at, f'broken off after {cut.us:.0f} us,', 'over something else:' if mixed else '', now if now == LOOKS_EMPTY else f'{now} wrong bits')
        if cut.first is None:
            if page in self.second and cut.other[0]: self.doomed[block, self.second[page]] = 200 if mixed else cut.other[0]
            return
        first, (now, then) = (block, cut.first), cut.other
        if first not in f.p: return
        held = f.p[first] if first not in f.fail else None
        if held and (now or then): self.taken += ((*first, held),)
        if now: self.become(f, first, now); self.tell(first, f'the second page of its cells was broken off: {now} wrong bits')
        if then and then != now: self.soon[first] = random.randint(1, 8), then, held

    def emptied_to(self, f, block, us):
        """An emptying was broken off. What a page is then goes by how far it got, and by nothing that came after"""
        before, pages = self.shallow.get(block, (0, ()))
        there = [page for page in range(self.pages) if (block, page) in f.p or (block, page) in self.cut]
        if us < 530 or us <= before: return self.tell((block, 0), f'its emptying was broken off after {us:.0f} us: nothing has happened')
        if us >= 4200: f.empty(block); return self.tell((block, 0), f'its emptying was broken off after {us:.0f} us: it was done by then')
        cells = set(pages) | set(there)
        cells |= {other for page in cells for other in (self.first.get(page), self.second.get(page)) if other is not None}
        self.tell((block, 0), f'its emptying was broken off after {us:.0f} us, with {len(there)} pages in it')
        sooner = random.gauss(0, 50)                        # one block is a little faster than another
        for page in there:
            at = block, page
            slow, alone = page in self.first, page not in self.first and page not in self.second
            if us > random.gauss(2750, 60) + sooner if alone else us > random.gauss(2940 if slow else 3070, 120) + sooner or us >= 3420: self.nothing(f, at); continue
            if us < 1350 and not slow or us < 1950 and alone and random.random() < (1 if us < 1700 else .75) or us < 650 and random.random() < .06:
                if us > 1000 and at in f.p and at not in f.fail: self.bits[at] = max(self.bits.get(at, 0), random.randint(1, 12) if us < 1350 else random.randint(2, 32))
                continue
            self.soon.pop(at, None); self.bits.pop(at, None)
            wrong = random.randint(*((1900, 2150) if slow else (70, 725)) if us >= 1350 else (49, 63) if us < 650 else (397, 1435)) if us < 1950 else \
                random.randint(*(164, 2800) if alone else (1900, 4015))
            if at in f.p: self.become(f, at, wrong)
            elif us >= 1950 and us < 3100: self.become(f, at, wrong, (b'\xff' * f.spp * 512, b'\xff' * 8))
        for at in [at for at in self.cut if at[0] == block]: del self.cut[at]
        for at in [at for at in self.doomed if at[0] == block]: del self.doomed[at]
        if us >= 1950: f.blurred.add(block)
        if not any(at[0] == block for at in f.p): f.top[block] = -1
        self.shallow[block] = us, frozenset(cells)

    def nothing(self, f, at):
        """it looks as if nothing were there"""
        f.p.pop(at, None); f.fail.discard(at); f.hard.pop(at, None)
        for of in (self.soon, self.bits, self.last): of.pop(at, None)

    def become(self, f, at, wrong, new=None):
        """From now on a page has so many wrong bits, or looks empty. new: what was written there, if it cannot be read now"""
        if wrong == LOOKS_EMPTY: return self.nothing(f, at)
        data, extra = new or f.p[at]
        f.fail.discard(at); f.hard.pop(at, None); self.bits[at] = min(wrong, 63)
        f.top[at[0]] = max(at[1], f.top.get(at[0], -1))
        if wrong <= MOST: f.p[at] = data, extra; return
        if at[1] < 2: (f.torn if f.board and f.board.moved else f.spoilt).add(at[0])                          # the block may look like a bad one
        kilobytes = max(1, f.spp // 2)
        if wrong <= 65 and kilobytes > 1:                                                                     # only some of them
            f.p[at] = data, extra
            f.hard[at] = {k: None for k in random.sample(range(kilobytes), min(kilobytes, max(1, round((wrong - MOST) / 25 * kilobytes))))}
        else:
            f.p[at] = garbled(data, wrong), garbled(extra, max(1, wrong / 2))
            f.fail.add(at)

    # ---- what comes of it

    def behind(self, f, at):
        """another page is written in this block"""
        for old in [old for old in self.soon if old[0] == at[0] and old != at]:
            left, wrong, new = self.soon[old]
            if left > 1: self.soon[old] = left - 1, wrong, new
            else: self.happens(f, old)

    def happens(self, f, at):
        _, wrong, new = self.soon.pop(at)
        if at not in f.p and wrong == LOOKS_EMPTY: return
        if new is None and (at not in f.p or wrong <= MOST): return                                           # nobody knows any more what was there
        self.become(f, at, wrong, new)
        self.tell(at, 'some pages later:', wrong if wrong == LOOKS_EMPTY else f'{wrong} wrong bits')

    def rest(self, f):
        """The player was off for a while. What was doubtful may be gone by now"""
        for at in [at for at in self.soon if random.random() < .3]: self.happens(f, at)
        self.last = {at: (what, None) for at, (what, _) in self.last.items()}
        self.fresh, self.marks, self.ours = set(), {}, set()

    def age(self, f):
        """everything that can still be lost is lost: for a test that wants to know the worst"""
        for at in list(self.soon): self.happens(f, at)

    def clean(self, block):
        """the block was really emptied"""
        self.shallow.pop(block, None)
        for of in (self.cut, self.doomed, self.bits, self.soon, self.last):
            for at in [at for at in of if at[0] == block]: del of[at]

    # ---- what the system must not do

    def broken_rules(self, f, what, block, page=0, new=None):
        """What it does next, and would not be forgiven if the power went away at the wrong moment, or has already. A block is emptied right before its first page, in the same run: that it looks empty
        says nothing. While a mark is the last page of a list, none of the lists of that chip counts: nothing but the page that follows it is written then, and nothing is emptied. And nothing is
        written over a page that was broken off, or behind it, but the same once more"""
        chip, kind = block // 10000, lambda extra: extra[1] >> 4
        first = f.p.get((block, 0), (b'', bytes(8)))[1]
        out, marked = [], self.marks.get(chip)
        if what == 'erase':
            if marked: out.append(('block %d is emptied while a mark is the last page of a list' % block, marked))
            self.fresh.add(block)
            return out
        zeros = not any(new[1])
        valid = new[1][0] == 0xff and kind(new[1]) in (9, 10, 11, 12) and sum(struct.unpack('<512H', new[0][:1024])) & 0xffff == new[1][2] | new[1][3] << 8
        if marked and not (valid and kind(new[1]) == marked[2]): out.append(('something else is written while a mark is the last page of a list', marked, (block, page)))
        if not page and not zeros and block not in self.fresh: out.append(('the first page of a block that was not emptied in this run', block))
        self.fresh.discard(block)
        if valid: self.marks.pop(chip, None)
        elif page and first[0] == 0xff and kind(first) in (9, 10, 11, 12) and not zeros: self.marks[chip] = block, page, kind(first)
        broken = min((q for b, q in self.cut if b == block and q <= page and not zeros), default=None)
        if broken is not None and (broken < page or self.cut[block, page][2] or self.cut[block, page][0] != new):
            out.append(('something else over' if broken == page else 'written behind', 'a page that was broken off', (block, broken), page))
        if kind(new[1]) == 4: self.ours.add(block)
        return out

    def exposed(self, f):
        """What was written in this run, and a cut in a later page of its block could still take along: songs without the second page of their pair, or without the one seven further on, if that is a slow
        one. When nand_flush() has said 0 there must be none"""
        songs = lambda at: f.p.get(at, (b'', bytes(8)))[1][1] >> 4 == 4
        return [(block, page) for block in sorted(self.ours) for page in range(f.top.get(block, -1) + 1) if songs((block, page)) and
                any(later > f.top[block] for later in (self.second.get(page, -1), page + 7 if page + 7 in self.first else -1))]

    # ---- a page is written to its end

    def write(self, f, at, new):
        block, page = at
        was, first, second = self.cut.pop(at, None), self.first.get(page), self.second.get(page)
        if at in f.p and not was: return self.over(f, at, new)
        if was: self.soon.pop((block, first), None)         # what comes of the first page of the pair is settled now, one way or the other
        self.behind(f, at)
        self.soon.pop(at, None)
        now, seen = 0, at in f.p
        f.p[at] = new; f.fail.discard(at); f.hard.pop(at, None); self.bits.pop(at, None)
        then = None
        if was and not was[2] and was[0] == new:                                                              # the same again: it gets whole, and so does a partner that was only weak
            self.doomed.pop((block, second), None)
            self.tell(at, f'the same once more over what was broken off after {was[1]:.0f} us: whole')
            if first is not None and was[1] > 850: self.takes_along(f, (block, first))
        elif was: now, then = self.mixed(f, at, was, seen)
        if (wrong := self.doomed.pop(at, None)): now = max(now, wrong); self.tell(at, f'the first page of its cells was broken off: {wrong} wrong bits')
        if page in (shallow := self.shallow.get(block, (0, ())))[1]:
            at_once, later = self.loses(shallow[0])
            chance = random.random()
            if chance < at_once: now = max(now, random.randint(42, 936))
            elif chance < later: now, then = max(now, random.randint(5, 20)), random.randint(42, 400)
            elif random.random() < .6: now = max(now, random.randint(10, 40))
            if now: self.tell(at, f'on a block whose emptying was broken off after {shallow[0]:.0f} us: {now} wrong bits', f'now, {then} some pages later' if then else '')
        if now: self.become(f, at, now)
        if self.can_be_weak(page): self.last[at] = f.p[at][0], now or min(19, max(4, round(random.gauss(8, 3))))      # right after it was written
        if then and now <= MOST: self.soon[at] = random.randint(1, 8), then, new

    def takes_along(self, f, first):
        """A slow page is written once more when its cells had got far: the chip takes what it finds in them for what the first page holds, and a quarter of them go astray"""
        if first not in f.p or first in f.fail: return
        self.taken += ((*first, f.p[first]),)
        self.become(f, first, random.randint(2050, 2160)); self.soon.pop(first, None)
        self.tell(first, 'the second page of its cells was written once more: gone')

    @staticmethod
    def loses(us):
        """so many of the pages are lost that are written to a block whose emptying was broken off then: at once, and when more of them are there"""
        if us < 3420: return .95, .99
        if us < 3800: return .65, .92
        if us < 3970: return .2, .72
        return 0, max(.06, (4100 - us) / 100 * .34 + .06)

    def mixed(self, f, at, was, seen):
        """Something else over a page that was broken off. Returns how many bits are wrong now, and later: what reads well at first is often gone when more pages are there"""
        block, page = at
        _, us, mixed = was
        first, second = self.first.get(page), self.second.get(page)
        if first is None:
            if second is not None: self.doomed[block, second] = random.randint(49, 266)
            now, then = (random.randint(5, 17), random.choice((29, 30, *[random.randint(42, 184) for _ in range(5)]))) if us < 115 and not mixed else (random.randint(82, 1225), None)
        else:
            late = page % 4 == 1 and 9 < page < self.pages - 1
            if us < (430 if late else 220): now, then = random.randint(3, 10), random.randint(1, 18)
            elif late: now, then = (random.randint(13, 40), random.randint(51, 78)) if us < 600 else (random.randint(103, 279), None)
            elif us < 1200: now, then = random.randint(5, 9), random.randint(110, 232)
            else: now, then = random.randint(279, 299), None
            if us > 850 or mixed: self.takes_along(f, (block, first))
            if us > 850 and (block, page - 7) in f.p and (block, page - 7) not in f.fail: self.bits[block, page - 7] = random.randint(20, 30)
        self.tell(at, f'something else over what was broken off after {us:.0f} us', '(that could be seen)' if seen else '(it looked empty)', f': {now} wrong bits now,', f'{then} some pages later' if then else '')
        return now, then

    def over(self, f, at, new):
        """Once more over a page that is there. Nothing but emptying takes charge away, so a bit can only become 0"""
        block, page = at
        first, second, (data, extra) = self.first.get(page), self.second.get(page), f.p[at]
        if at not in f.fail and new == (data, extra):
            self.tell(at, 'written twice, the same')
            return self.takes_along(f, (block, first)) if first is not None else None
        zeros = not any(new[0]) and not any(new[1])
        if zeros and second is not None and (block, second) in f.p and at not in f.fail:
            self.become(f, (block, second), random.randint(1000, 1100))
            return self.tell(at, 'zeros over it, and its partner is written: it stays, and the partner is gone')
        less = lambda old, to: bytes(a & (b | r & s) for a, b, r, s in zip(old, to, random.randbytes(len(old)), random.randbytes(len(old))))
        self.soon.pop(at, None); self.bits.pop(at, None); f.hard.pop(at, None)
        f.p[at] = less(data, new[0]), less(extra, new[1])
        f.fail.add(at)
        if first is not None and (block, first) in f.p: self.become(f, (block, first), random.randint(2085, 2160))
        if second is not None: self.doomed[block, second] = random.randint(66, 266)
        self.tell(at, 'zeros' if zeros else 'something else', 'over a page that was there: nobody can read it')

    # ---- reading

    def can_be_weak(self, page): return page % 4 == 0 and page in self.first and page + 1 < self.pages

    def weak_end(self, f, at):
        """How weak the last page of a block is: wrong bits, or (KB, level it takes, or None: none). It gets well as soon as another page is behind it"""
        block, page = at
        if not self.can_be_weak(page) or f.top.get(block, -1) != page or at not in f.p or at in f.fail: return 0
        what, weak = self.last.get(at, (None, None))
        if what is not f.p[at][0]: weak = None
        if weak is None:                                    # the player was off since it was written
            end = self.end or ('level' if (chance := random.random()) < .03 else random.randint(27, 40) if chance < .2 else random.randint(14, 26))
            weak = (random.randrange(max(1, f.spp // 2)), None if end == 'lost' else random.randint(1, 7)) if isinstance(end, str) else end
        self.last[at] = f.p[at][0], weak
        return weak

    def needs(self, f, at):
        """{KB: the level it can be read with, or None}, as in Flash.hard"""
        weak = self.weak_end(f, at)
        return {weak[0]: weak[1]} if isinstance(weak, tuple) else {}

    def counts(self, f, at):
        """wrong bits in each KB of a page, as the controller has counted them"""
        if at not in f.p: return [0] * 16
        weak = self.weak_end(f, at)
        worst = max(self.bits.get(at, 2 + sum(at) % 3), 40 if isinstance(weak, tuple) else weak)
        kilobytes = max(1, f.spp // 2)
        out = [random.randint(worst // 3, worst) for _ in range(kilobytes)]
        out[sum(at) % kilobytes] = worst
        return [min(n, MOST) for n in out] + [0] * (16 - kilobytes)
