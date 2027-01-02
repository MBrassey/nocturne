"""Letters with their strokes on whole pixels.

At this size a stroke is hardly wider than a pixel. Where the outline has it, it mostly lies between two columns: both are gray, and in the next
letter it is another gray. So each outline is bent before it is drawn. The font's own instructions have already put it on the rows. Here every
upright stroke gets the same width and goes to the nearest place where one of its edges lies between two pixels. What is between the strokes
follows in proportion, as TrueType does it: so a letter keeps its shape and its weight. Level strokes get one thickness in the same way.

A letter that looks the same from both sides becomes exactly that. This is measured, but for M: in the font its right stroke is thicker."""
import itertools
import math
import unicodedata
from typing import NamedTuple
from outline import covered, moved, reach, sides, turned

SAME = .03  # no more differs in a letter that looks the same from both sides. ค has .04
EVEN = "MΜМ"  # those that should, though more differs: Latin, Greek, Cyrillic
LEAN = .28  # an edge may lean so much, and has to go straight up somewhere


class Weight(NamedTuple):
    """how wide upright strokes are, and how thick level ones"""
    wide: float
    high: float


# ---------- finding strokes ----------

class Edge(NamedTuple):
    """A piece of a contour that goes up or down."""
    contour: int
    points: tuple
    x: float      # where it goes straight up
    y0: float
    y1: float
    bent: bool    # most of it does not
    left: bool    # the ink begins here


class Stroke:
    def __init__(self, left, right, x0, x1, y0, y1):
        self.left, self.right, self.x0, self.x1, self.y0, self.y1 = {left}, {right}, x0, x1, y0, y1
        self.wide = x1 - x0  # what it is to have

    def joins(self, other):
        """parts of one: they share an edge, or lie at the same place"""
        if self.left & other.left or self.right & other.right or abs(self.x0 - other.x0) + abs(self.x1 - other.x1) < .2:
            self.left |= other.left
            self.right |= other.right
            self.y0, self.y1 = min(self.y0, other.y0), max(self.y1, other.y1)
            return True
        return False

    def crowds(self, other):
        """of another piece of the letter, and less than a pixel beside this one: the bars of a bold ="""
        apart = {e.contour for e in self.left | self.right}.isdisjoint(e.contour for e in other.left | other.right)
        return apart and other.x0 - self.x1 < 1 and min(self.y1, other.y1) > max(self.y0, other.y0)


def edges(shape, least):
    """those that are at least so high"""
    area = math.fsum(a[0] * b[1] - b[0] * a[1] for c in shape for a, b in sides(c))
    out = []
    for k, c in enumerate(shape):
        n = len(c)
        lean = [(abs(b[0] - a[0]) / (abs(b[1] - a[1]) or 1e-9), b[1] > a[1]) for a, b in sides(c)]
        way = [0 if l > LEAN else 1 if up else -1 for l, up in lean]
        for s in [i for i in range(n) if way[i] and way[i] != way[i - 1]]:
            run = [s]
            while way[run[-1] % n] == way[s] and len(run) <= n:
                run.append(run[-1] + 1)
            p = [c[i % n] for i in run]
            y0, y1 = min(y for _, y in p), max(y for _, y in p)
            straight, x = min((lean[i % n][0], (a[0] + b[0]) / 2) for i, a, b in zip(run, p, p[1:]))
            upright = sum(abs(a[1] - b[1]) for a, b in zip(p, p[1:]) if abs(a[0] - x) < .05 and abs(b[0] - x) < .05)
            if y1 - y0 >= least and straight < .08:
                out.append(Edge(k, tuple(i % n for i in run), x, y0, y1, upright < .6 * (y1 - y0), (way[s] > 0) == (area < 0)))
    return out


def across(contour, points, y):
    """where this piece of a contour is at the height y"""
    p = [contour[i] for i in points]
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        if min(y0, y1) <= y <= max(y0, y1):
            return x0 + (x1 - x0) * (y - y0) / ((y1 - y0) or 1)
    return min((p[0], p[-1]), key=lambda q: abs(q[1] - y))[0]


def strokes(shape, found, widest):
    """Two edges with ink between them, the nearest ones: each a stroke. Those that belong together are one."""
    def mate(e):
        best = None
        for o in found:
            y0, y1 = max(e.y0, o.y0), min(e.y1, o.y1)
            if o.left == e.left or y1 - y0 < .35 * min(e.y1 - e.y0, o.y1 - o.y0):
                continue
            a, b = (e, o) if e.left else (o, e)
            x0, x1 = (across(shape[q.contour], q.points, (y0 + y1) / 2) for q in (a, b))
            if 0 < x1 - x0 <= widest and (not best or x1 - x0 < best.x1 - best.x0):
                best = Stroke(a, b, x0, x1, y0, y1)
        return best
    out = []
    for s in sorted(filter(None, map(mate, found)), key=lambda s: s.y0 - s.y1):  # the longest first
        if not any(t.joins(s) for t in out):
            out.append(s)
    return sorted(out, key=lambda s: s.x0)


# ---------- both sides ----------

def crossing(shape, y):
    """where the outline is at this height, from the left: the ink begins at every other one"""
    return sorted(x0 + (x1 - x0) * (y - y0) / (y1 - y0) for c in shape for (x0, y0), (x1, y1) in sides(c) if (y0 <= y) != (y1 <= y))


def uneven(shape, low=-math.inf, high=math.inf):
    """Of what is between these heights: how much is not the same on both sides, 0 to 1, and twice the middle of it"""
    fine, (bottom, top) = 8, reach(turned(shape))
    low, high = max(low, bottom), min(high, top)
    xs = [x0 + (x1 - x0) * (y - y0) / ((y1 - y0) or 1) for c in shape for (x0, y0), (x1, y1) in sides(c) for y in (y0, y1, low, high)
          if low <= y <= high and min(y0, y1) <= y <= max(y0, y1)]
    both, w, h = min(xs) + max(xs), math.ceil((max(xs) - min(xs)) * fine), math.ceil((high - low) * fine)
    px = covered([[(x * fine, y * fine) for x, y in c] for c in shape], both / 2 * fine - w / 2, low * fine, w, h)
    other = [px[y + w - 1 - x] for y in range(0, w * h, w) for x in range(w)]
    return math.fsum(abs(a - b) for a, b in zip(px, other)) / math.fsum(px) / 2, both


def body(shape):
    """Twice the middle of a letter that looks the same from both sides, but for a tail above or below: y, ฟ. None: it is no such letter."""
    low, top = (round(y) for y in reach(turned(shape)))
    heights = range(top, top // 2, -1) if low <= 0 and top > 4 else ()
    return next((both for off, both in (uneven(shape, 0, high) for high in heights) if off < SAME), None)


def meets(shape, wide):
    """Do slanted strokes meet in the middle, between others, as in w? For a whole row at least they are one stroke there, and then they part."""
    low, high = reach(turned(shape))
    rows = [crossing(shape, low + (k + .5) / 4) for k in range(int((high - low) * 4))]
    one = [x for x in rows if len(x) == 6 and x[3] - x[2] < 1.7 * wide]
    return len(one) >= 4 and any(len(x) == 8 for x in rows)


# ---------- the places of strokes ----------

def places(s, x, held):
    """Where a stroke may begin that should begin at x: one of its edges lies between two pixels. And whether its left one is the soft one.
    held: an edge that is there already stays."""
    wide, soft = s.wide, s.wide % 1
    off = [abs(x - round(x)) for x in (s.x0, s.x1)]
    if held and min(off) < .04:
        return [(round(s.x0), False)] if off[0] <= off[1] else [(round(s.x1) - wide, True)]
    near = range(math.floor(x) - 1, math.floor(x) + 3)
    return [(p, False) for p in near if abs(p - x) < 1] + [(p - soft, True) for p in near if soft and abs(p - soft - x) < 1]


def likes(all_):
    """Which strokes should have their soft edge on the left (True), on the right, or do not mind (None): on the outside of a letter a straight
    edge is sharp and a round one soft."""
    x0, x1 = min(s.x0 for s in all_), max(s.x1 for s in all_)
    for s in all_:
        first, last = s.x0 < x0 + .5, s.x1 > x1 - .5
        bent = [e.bent for e in (s.left if first else s.right)]
        yield None if first == last else (sum(bent) * 2 > len(bent)) == first


def chosen(all_, want, held):
    """The places that change the least: where each stroke is, and how far it is from the others."""
    best, like = (math.inf, ()), list(likes(all_)) if all_ and not held else [None] * len(all_)
    for pick in itertools.product(*(places(s, x, held) for s, x in zip(all_, want))):
        cost = sum((p - x) ** 2 + .06 * (l is not None and soft != l) for (p, soft), x, l in zip(pick, want, like))
        for (s, (p, _), x), (t, (q, _), y) in itertools.combinations(zip(all_, pick, want), 2):
            if min(s.y1, t.y1) > max(s.y0, t.y0):  # one beside the other: what was apart stays apart
                cost += .5 * (q - p - y + x) ** 2 + 9 * (y - x > s.wide and q - p < s.wide + .9)
        best = min(best, (round(cost, 6), [p for p, _ in pick]))
    return best[1]


def mirrored(all_, want, both, whole):
    """The same for a letter that looks the same from both sides, with `both` as twice its middle: what is to the right follows from what is to
    the left. whole: how many pixels wide that is which stands in the middle, if anything does. Returns the new `both` too."""
    half, best = len(all_) // 2, (math.inf, (), 0)
    for twice in range(round(both) - 2, round(both) + 3):
        if whole and twice % 2 != whole % 2:
            continue  # it would be two gray ones
        cost, left = ((twice - both) / 2) ** 2 + .02 * (twice > both), []  # as near to the right: then to the left, where it is free
        for s, x in zip(all_[:half], want):
            p = min((round(abs(p - x), 6), p) for p, _ in places(s, x, False))[1]
            cost += (p - x) ** 2
            left.append(p)
        center = [(twice - s.wide) // 2 for s in all_[half:len(all_) - half]]
        right = [twice - s.wide - p for s, p in zip(all_, left)]
        best = min(best, (round(cost, 6), left + center + right[::-1], twice))
    return best[1:]


# ---------- bending ----------

def through(pairs, shift):
    """A map that takes each first number of a pair to the second, and what is between them in proportion; without pairs it only shifts."""
    pairs = sorted(pairs) or [(0, shift)]

    def to(x):
        for (a, na), (b, nb) in zip(pairs, pairs[1:]):
            if a < x <= b:
                return na + (x - a) * (nb - na) / (b - a)
        a, na = pairs[0] if x <= pairs[0][0] else pairs[-1]
        return x + na - a
    return to


def bent(shape, goes, other):
    """goes: {(contour, point): its new x}. What lies between two of these along the contour follows in proportion, and a contour that has none
    of them goes where other(x) says."""
    out = []
    for k, c in enumerate(shape):
        new = {i: x for (contour, i), x in goes.items() if contour == k}
        known = sorted(new)
        for a, b in zip(known, known[1:] + [known[0] + len(c)] if known else ()):
            (x0, n0), (x1, n1) = sorted([(c[a][0], new[a]), (c[b % len(c)][0], new[b % len(c)])])
            for i in range(a + 1, b):
                x = c[i % len(c)][0]
                new[i % len(c)] = x + n0 - x0 if x <= x0 else x + n1 - x1 if x >= x1 else n0 + (x - x0) * (n1 - n0) / (x1 - x0)
        out.append([(new[i] if known else other(x), y) for i, (x, y) in enumerate(c)])
    return out


def fitted(shape, wide, same=False, held=False):
    """The shape with its upright strokes on the grid. same: the letter looks the same from both sides; then the second result is twice its
    middle. held: what lies between two pixels already stays there."""
    found = edges(shape, .75)
    all_ = strokes(shape, [e for e in found if e.y1 - e.y0 >= .9], 1.25 * wide)
    for s in all_:
        s.wide = wide if s.x1 - s.x0 > .9 * wide else round(5 * (s.x1 - s.x0)) / 5
    both = sum(reach(shape)) if same else None if all_ or held else body(shape)
    if same:
        all_ = [s for s in all_ if any(abs(s.x0 + t.x1 - both) < .15 for t in all_)]
        for s in all_[len(all_) // 2:(len(all_) + 1) // 2]:  # the one in the middle has no soft edge
            s.wide = round(s.wide)
    want = [(s.x0 + s.x1) / 2 - s.wide / 2 for s in all_]
    if both is None:
        crowd = len(all_) == 2 and all_[0].crowds(all_[1])  # where they are, there is only gray between them
        new, twice, shift = chosen(all_, want, held and not crowd), None, 0
    else:
        whole = all_[len(all_) // 2].wide if len(all_) % 2 else round(wide) == 1 and meets(shape, wide)
        new, twice = mirrored(all_, want, both, whole)
        shift = (twice - both) / 2
    goes = {}

    def put(e, to):
        goes.update({(e.contour, i): shape[e.contour][i][0] + to - e.x for i in e.points})
    for e in found if held else ():
        if abs(e.x - round(e.x)) < .04:
            put(e, round(e.x))
    for s, x in zip(all_, new):
        for e in s.left:
            put(e, x)
        for e in s.right:
            put(e, x + s.wide)
    pairs = () if held else [p for s, x in zip(all_, new) for p in ((s.x0, x), (s.x1, x + s.wide))]
    return bent(shape, goes, through(pairs, shift)), twice if same else None


# ---------- the picture ----------

AREA = X0, Y0, W, H = -16, -12, 48, 40  # where a letter may be, from its origin


def drawn(shape, twice=None):
    """(x, y, width, height, [how much of each pixel, 0 to 1]) from the letter's origin, y down to the top of it. twice: two times the middle of a
    letter that is the same on both sides."""
    px = covered(shape, *AREA)
    if twice is not None:  # each half is the other one's mirror image
        m = twice - 2 * X0 - 1
        px = [(v + (px[y + m - x] if 0 <= m - x < W else 0)) / 2 for y in range(0, W * H, W) for x, v in enumerate(px[y:y + W])]
    both = round(sum(reach(turned(shape))))
    if abs(sum(reach(turned(shape))) - both) < .1 and uneven(turned(shape))[0] < SAME / 2:  # and upside down
        m = 2 * (H + Y0) - both - 1
        px = [(v + (px[(m - i // W) * W + i % W] if 0 <= m - i // W < H else 0)) / 2 for i, v in enumerate(px)]
    px = [v if v > .1 else 0 for v in px]
    rows, columns = [y for y in range(H) if any(px[y * W:y * W + W])], [x for x in range(W) if any(px[x::W])]
    x0, x1, y0, y1 = columns[0], columns[-1] + 1, rows[0], rows[-1] + 1
    return x0 + X0, y0 - H - Y0, x1 - x0, y1 - y0, [v for y in range(y0, y1) for v in px[y * W + x0:y * W + x1]]


def picture(font, weight, c, cell, below=99, widest=99):
    """The same as drawn() for this character, `cell` pixels before the next one. It gets no more than so many rows below the line, and is no
    wider: then it keeps its right end, where an Arabic letter is joined to the one before it."""
    shape, advance, _ = font.outline(c)
    if not shape:
        return 0, 0, 0, 0, []
    same, deep = c in EVEN or uneven(shape)[0] < SAME, -reach(turned(shape))[0]
    if deep > below:
        shape = [[(x, y * below / deep if y < 0 else y) for x, y in c] for c in shape]
    shape = turned(fitted(turned(shape), weight.high, held=True)[0])
    for less in range(20):
        scale = (1 - less / 50) * (cell / advance if cell and advance else 1)
        out = drawn(*fitted(moved(shape, cell - advance * scale if less else 0, 0, scale), weight.wide, same))
        if out[2] <= widest:
            return out
    raise ValueError(f"{c} is too wide")


def crisp(shape):
    """The way to the side, half a pixel at most, that leaves the fewest gray ones."""
    def gray(d):
        px = covered(moved(shape, d), *AREA)
        return round(math.fsum(v * (1 - v) for v in px) / math.fsum(px) + d * d, 6)
    return min((d / 8 for d in range(-4, 5)), key=gray)


def mark(font, weight, c, sign, end=False):
    """The accent of the letter c, drawn from the middle pixel of the letter without it, or from its end. sign: the same accent as a character
    of its own."""
    letter, advance, cell = font.outline(unicodedata.normalize("NFD", c)[0])
    low, high = reach(turned(letter))
    above = ord(sign) < 0x320

    def outside(shape):
        """where what stands above or below the letter begins at the left, and how far it goes"""
        p = [(x, y) for c in shape for x, y in c if (y > high + .3 if above else y < low - .3)]
        return min(x for x, _ in p), (max if above else min)(y for _, y in p)
    shape = font.outline(sign)[0]
    (x0, y0), (x1, y1) = outside(shape), outside(font.outline(c)[0])
    shape = moved(shape, x1 - x0 - (cell if end else advance / 2 - .5), y1 - y0)
    up = min((round(y) - y for y in reach(turned(shape))), key=abs)  # the font has put it near the rows only
    shape = turned(fitted(turned(moved(shape, 0, up)), weight.high, held=True)[0])
    same = uneven(shape)[0] < SAME
    return drawn(moved(shape, .5 - sum(reach(shape)) / 2 if same else crisp(shape)), 1 if same else None)
