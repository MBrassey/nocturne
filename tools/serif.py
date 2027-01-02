"""The typeface that Books is read in: Noto Serif, a narrow cut of it, drawn for this display. mkassets.py puts what is made here into os/art.

Its strokes lie on whole pixels like those of our other letters (strokes.py). What is different is how it is spaced. A letter takes whole pixels, so
each is a little further from the next one or closer than it was drawn, and in a page of text that is what the eye stumbles over. So every letter is
tried in many ways: one pixel wider or narrower, drawn by a few percent wider or narrower, a little to the left or right. The one that is taken has
nearly as much room at both sides as it was drawn with, and its strokes are sharp.

The font file is the one of Google Fonts that leaves weight and width open: ofl/notoserif/NotoSerif[wdth,wght].ttf of https://github.com/google/fonts.
NOTO_SERIF says where it is. Linux distributions have the normal width alone."""
import hashlib
import math
import os
import struct
import unicodedata
from collections import Counter
from pathlib import Path
from typing import NamedTuple
from outline import DRAWN, ROWS, Font, covered, moved, reach, turned
from packing import LARGE, SHADES, chained, octets, shaded
from strokes import SAME, Weight, drawn, edges, fitted, mark, strokes, uneven

PATH = Path(os.environ.get("NOTO_SERIF", Path.home() / ".local/share/fonts/NotoSerif[wdth,wght].ttf"))
SUM = "4d8e6761424656867019081a1a01336f3cb086982682698714054fc33f782713"
WIDTH = 80  # percent: so a line holds as many letters as with the sans serif one


class Size(NamedTuple):
    small: int     # rows of a small letter: x
    line: int      # from one line to the next
    weight: int    # 400 is Regular, 500 Medium
    stroke: float  # how wide an upright stroke is
    bold: int = 0  # whose letters of other scripts stand beside its own: 0 = those of f_body, 1 = of f_bold
    plus: int = 0  # the numbers in a struct glyph are too small for its largest letters: so much is left out


TEXT = Size(8, 16, 420, 1.4), Size(10, 21, 420, 1.7, 1, 3), Size(7, 14, 420, 1.25)  # Medium, Large, Small: numbered as in books.h
HEAD = Size(10, 20, 500, 1.9, 1, 4), Size(11, 22, 500, 2.05, 1, 6), Size(9, 18, 500, 1.7, 1, 2)  # the headings in a text of that size, one step larger..
LONG = Size(8, 16, 600, 1.9, 1, 2), Size(10, 21, 600, 2.25, 1, 4), Size(7, 14, 600, 1.7, 1)  # ..and those that would fill a page that way
# What more there is than what all our fonts have and the signs from ¡ to ¿. The last ones are for the number of a page: small figures
SIGNS = "“”‘’„‚‹›–—―−†‡•×÷€™′″№"
RARE = "¢£¤¥¦§¨©ª¬®¯±²³´µ¶¸¹º¼½¾−†‡×÷€™′″№"  # Books has no room for these in its memory: they are read when they are needed
LITTLE, FIRST_LITTLE = "0123456789%", 0xe010
ALIKE = {"'": "’", "−": "–", "―": "—"}  # the apostrophe of a typewriter, the sign for minus, and the dash before what somebody says


def top(font, c):
    """how far this letter reaches above the line"""
    return reach(turned(font.outline(c)[0]))[1]


def noto(c, rows, how, **axes):
    """the font in the size in which this letter is so many rows high"""
    return Font(PATH, 1000 * rows / top(Font(PATH, 1000, DRAWN, **axes), c), how, **axes)


# ---------- a letter in its place ----------

class Way(NamedTuple):
    """One way to draw a letter"""
    left: float   # how much more room there is at its left than it was drawn with..
    right: float  # ..and at its right
    bad: float    # what else speaks against it
    wide: int     # from it to the next one
    shape: list
    twice: int    # of a letter that is the same on both sides: two times its middle


def columns(shape):
    """how many its picture has"""
    a, b = reach(shape)
    return math.ceil(b - .1) - math.floor(a + .1)


def clear(stroke):
    """how dark the darkest column of an upright stroke is"""
    x0, x1 = stroke.x0, stroke.x1
    return max(min(x1, i + 1) - max(x0, i) for i in range(math.floor(x0), math.ceil(x1)))


class Typeface:
    """Noto Serif in this size"""
    def __init__(self, size):
        assert hashlib.sha256(PATH.read_bytes()).hexdigest() == SUM, f"{PATH} is another version"
        self.size, self.known = size, {}
        self.plain, self.level = (noto("x", size.small, how, wdth=WIDTH, wght=size.weight) for how in (DRAWN, ROWS))
        self.high = round(top(self.level, "H")) - size.small
        self.base = size.small + 5  # rows of a line above the one that the letters stand on: letters() in glyphs.c wants small ones to begin in the sixth
        # Where a line begins does not matter to anybody: so all letters may stand a part of a pixel further to the left, the part that suits them best.
        # Not to the right: glyphs.c puts an accent over the middle pixel, or the one to the left of the middle.
        self.aside = min((d / 32 for d in range(13)), key=self.uneven)
        figures = Counter(self.way(c).wide for c in "0123456789").most_common(1)[0][0]  # all of one width
        self.known.update({c: (self.known[c][0], figures) for c in "0123456789"})

    def has(self, c):
        return self.plain.has(c)

    def outline(self, c):
        """as Font.outline(), but with what we have chosen as the room that it takes"""
        return self.on_rows(c), self.plain.outline(c)[1], 0 if unicodedata.combining(c) else self.way(c).wide

    def on_rows(self, c):
        """Its outline, with what is level on whole rows. A quote has nothing level: it hangs from the row that capital letters end in"""
        if c not in "“”‘’\"":
            return self.level.outline(c)[0]
        return moved(self.plain.outline(c)[0], 0, self.size.small + self.high - top(self.plain, c))

    def strokes(self, shape):
        found = [e for e in edges(shape, .75) if e.y1 - e.y0 >= .3 * self.size.small]
        return strokes(shape, found, 1.7 * self.size.stroke)

    def ends(self, shape, all_):
        """Where it begins and ends for the eye: at its first and last upright stroke, or a pixel within where there is none"""
        a, b = reach(shape)
        return min([a + 1.1] + [s.x0 for s in all_]), max([b - 1.1] + [s.x1 for s in all_])

    def ways(self, c):
        """All that have room in a picture. A letter for which there is none gets narrower until there is one"""
        shape, advance = self.on_rows(c), self.plain.outline(c)[1]
        if not shape:
            return [Way(0, 0, 0, max(3, self.size.plus, round(advance + .2)), [], None)]
        least, most = max(2, self.size.plus), 15 + self.size.plus
        wide, narrower, out = sorted({min(max(least, n), most) for n in (math.floor(advance), math.ceil(advance))}), 0, []
        while not out:
            out = [way for way in self.tried(shape, advance, wide, 1 - narrower / 50) if columns(way.shape) <= min(most, LARGE - 1)]
            narrower += 1
        return out

    def tried(self, shape, advance, wide, narrower):
        first, last = self.ends(shape, self.strokes(shape))
        same = uneven(shape)[0] < SAME
        for to_next in wide:
            for k in sorted({1, *(max(1 - most, min(1 + most, to_next / advance)) for most in (.03, .06))}):
                here = moved(shape, 0, 0, k * narrower)
                there, twice = fitted(here, self.size.stroke, same)
                before, after = self.strokes(here), self.strokes(there)
                apart = [q.x0 - p.x0 for p, q in zip(before, after)] if len(before) == len(after) else []
                for new, all_, steps, moved_apart in (here, before, 0 if same else 8, 0), (there, after, 1, sum((d - apart[0]) ** 2 for d in apart)):
                    a, b = self.ends(new, all_)
                    bad = 20 * (k - 1) ** 2 + .25 * moved_apart
                    for to in (i / steps for i in range(-max(1, steps // 2), max(1, steps // 2) + 1)) if steps else ():
                        dim = math.fsum((min(1, s.x1 - s.x0) - clear(type(s)(None, None, s.x0 + to, s.x1 + to, 0, 0))) ** 2 for s in all_)
                        left, right = a + to - first, to_next - b - to - advance + last
                        yield Way(left, right, bad + 2.5 * dim, to_next, moved(new, to), twice + round(2 * to) if new is there and same else None)

    def best(self, c, aside, wide=None):
        """the best way, if all letters stand so much further to the left"""
        if c not in self.known:
            self.known[c] = self.ways(c), None
        all_, its = self.known[c]
        wide = wide or its
        return min((w for w in all_ if not wide or w.wide == wide), key=lambda w: round((w.left + aside) ** 2 + (w.right - aside) ** 2 + w.bad, 6))

    def way(self, c):
        return self.best(c, self.aside)

    def uneven(self, aside):
        """how far the small letters are from what they should be"""
        all_ = [self.best(c, aside) for c in "abcdefghijklmnopqrstuvwxyz"]
        return round(math.fsum((w.left + aside) ** 2 + (w.right - aside) ** 2 + w.bad for w in all_), 6)

    # ---------- pictures ----------

    def letter(self, c):
        """(room to the next one, x and y from the top left corner of its place in a line, width, height, [how much of each pixel])"""
        way = self.way(ALIKE.get(c, c))
        if not way.shape:
            return way.wide, 0, 0, 0, 0, []
        x, y, w, h, px = drawn(way.shape, way.twice)
        if c == "№":  # in letters.art is no room for it with all shades
            px = [min((0, .6, 1), key=lambda shade: abs(shade - v)) for v in px]
        while h > 15 + self.size.plus:  # ξ has a little more above it than d
            up = max(px[:w]) < max(px[-w:])
            assert min(max(px[:w]), max(px[-w:])) < .4, c
            y, h, px = y + up, h - 1, px[w:] if up else px[:-w]
        return way.wide, x, y + self.base, w, h, px

    def accent(self, c, sign):
        """the same for this one, from the middle pixel of the letter c without it, or from its end"""
        x, y, *pic = mark(self, Weight(self.size.stroke, 1), c, sign, c == "ơ")
        return 0, x, y + self.base, *pic


def little(base):
    """the small figures for the number of a page, seven rows high"""
    f, out = noto("8", 7, ROWS, wdth=WIDTH + 10, wght=500), []
    for c in LITTLE:
        shape = f.outline(c)[0]
        x, y, w, *pic = drawn(*fitted(shape, 1, uneven(shape)[0] < SAME))
        out.append((w + 1, 0, y + base, w, *pic))
    wide = max(one[0] for one in out[:10])
    return [(wide, (wide - 1 - w) // 2, y, w, *pic) for _, _, y, w, *pic in out[:10]] + out[10:]


def numbered(face, more, marks):
    """All its letters by their numbers, as font() in mkassets.py has them: ASCII from the space on, `more`, the marks (each with a letter that shows
    where it stands), the signs from ¡ to ¿; and then those of CODES"""
    signs = [face.letter(chr(c)) if c != 0xad else (0, 0, 0, 0, 0, []) for c in range(0xa1, 0xc0)]  # that one is never seen
    accents = [face.accent(c, chr(m)) for m, c in marks]
    return [*(face.letter(chr(c)) for c in range(32, 127)), *map(face.letter, more), *accents, *signs, *map(face.letter, SIGNS), *little(face.base)]


# The large letter that a chapter begins with, two lines high: for each size a file of Latin ones, one of Greek and one of Cyrillic ones. As many as have
# room, those first that are needed most
LARGE_ONES = ("ABCDEFGHIJKLMNOPQRSTUVWXYZÉÄÖÜÅÀØÆČŠŽŁÓÁÍÚÇÈÊÎÔŚŻÑĐÞŒÂĆÕÃŘÝŐŰİŞȘȚ", "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩΆΈΉΊΌΎΏ",
              "ВОНПСКДТЯМИАЭУБГЗЕЛРЧХЖІЄШЮФЇЦЁЩЙҐЈЋЂЊЉЏ")
TONOS = "ΆΈΉΊΌΎΏ"  # its accent is left out when a letter is as large as that
LARGE_BYTES, LARGE_MOST = 5120, 250  # of a file, and of a letter


def large_letters(face, ones):
    """{letter: (width, height, rows above the line that it stands on, columns from its left edge, [shades])}"""
    rows, out = face.size.line + face.size.small + face.high, {}
    f = noto("H", rows, DRAWN, wdth=WIDTH + 5, wght=480)
    e = f.outline("E")[0]
    wide, high = (round(one.x1 - one.x0) for one in (strokes(shape, edges(shape, 5), 9)[0] for shape in (e, turned(e))))
    for c in ones:
        shape = f.outline(unicodedata.normalize("NFD", c)[0] if c in TONOS else c)[0]
        low = reach(turned(shape))[0]
        if c in "JЈ":  # it would hang into the third line
            shape = [[(x, (y - low) * rows / (rows - low)) for x, y in p] for p in shape]
        elif low < -4:  # so would the tail of a Q
            shape = [[(x, y * -4 / low if y < 0 else y) for x, y in p] for p in shape]
        shape = turned(fitted(turned(shape), high, held=True)[0])
        shape = fitted(shape, wide, uneven(shape)[0] < SAME)[0]
        (x0, x1), (y0, y1) = ((math.floor(a + .1), math.ceil(b - .1)) for a, b in (reach(shape), reach(turned(shape))))
        out[c] = x1 - x0, y1 - y0, y1, x0, shaded(covered(shape, x0, y0, x1 - x0, y1 - y0), sorted(SHADES[x1 - x0 >= LARGE]))
    return out


# ---------- files ----------

def glyph(letter, plus, lowest=15):
    """Width, height, x and y as they are in a struct glyph, and the picture. Where a number would be too large or too small for its bits, the picture
    gets empty rows and columns. lowest: the last row that it may begin in."""
    _, x, y, w, h, px = letter
    least = plus + 1  # the space, too, has a picture: an empty one
    left, more = max(x - 3, 0), max(y - lowest, least - h, 0)
    above = min(y, more)
    x, y, w, h = x - left, y - above, max(w + left, least), h + more
    rows = [[]] * above + [[0] * left + px[i:i + letter[3]] for i in range(0, len(px), letter[3] or 1)] + [[]] * (more - above)
    assert -4 <= x < 4 and 0 <= y < 16 and 0 <= w - plus < 16 and 0 <= h - plus < 16, letter
    return (w - plus, h - plus, x, y), (w, h, shaded([v for r in rows for v in r + [0] * (w - len(r))], sorted(SHADES[w >= LARGE])))


CODES = [*map(ord, SIGNS), *range(FIRST_LITTLE, FIRST_LITTLE + len(LITTLE))]  # which characters the last ones are
HEADS = 3 * 16 + 4  # bytes: so each of the files begins (struct typefaces in os/src/typeface.h)
GAP = 2  # pixels from a large letter to the text beside it
READ = 8191  # GLYPH_READ in assets.h


def head(face, n, number, gl=0, art=0):
    """struct typeface. gl, art: bytes from the beginning of the file, 0 = the letters are in letters.art alone. number: of the first Greek one there."""
    size, extra = face.size, len(CODES)
    return struct.pack("<4H8B", gl, art, HEADS, number, n - extra, extra, 14 + face.high, face.base, size.bold, size.plus, size.line, 0)


def in_memory(letters, plus, packed):
    """A struct glyph for each of these letters, and the pictures. That of a letter in RARE says only that it is read"""
    signs = [*map(chr, range(0xa1, 0xc0)), *SIGNS]
    first, rows = len(letters) - len(LITTLE) - len(signs), b""
    there = {i: glyph(one, plus) for i, one in enumerate(letters) if not (0 <= i - first < len(signs) and signs[i - first] in RARE)}
    pics = {i: (w, h, tuple(px)) for i, (_, (w, h, px)) in there.items()}
    different = list(dict.fromkeys(pics.values()))
    data, start = chained(different, packed)
    at = dict(zip(different, start))
    for i, (wide, *_) in enumerate(letters):
        w, h, x, y = there[i][0] if i in there else (0, 0, 0, 0)
        rows += struct.pack("<I", (at[pics[i]] if i in there else READ) | w << 13 | h << 17 | (x & 7) << 21 | y << 24 | max(wide - plus, 0) << 28)
    return rows, data + bytes(7)  # the reader looks ahead


def font_file(faces, letters, numbers, large, packed):
    """What Books has in memory of a size: three heads, for the text, for headings and for long ones; where the list of the large letters begins, and how
    many there are; CODES; that list, with how far from the margin the text beside each begins; and the letters of the text."""
    codes = struct.pack(f"<{len(CODES)}H", *CODES)
    beside = b"".join(struct.pack("<H2B", ord(c), left + w + GAP, 0) for c, (w, _, _, left, _) in large.items())
    rows, data = in_memory(letters, faces[0].size.plus, packed)
    list_ = HEADS + len(codes) + 3 & ~3
    gl = list_ + len(beside)
    heads = b"".join(head(face, len(letters), number, *at) for face, number, at in zip(faces, numbers, ((gl, gl + len(rows)), (), ())))
    return (heads + struct.pack("<2H", list_, len(large)) + codes).ljust(list_, b"\0") + beside + rows + data


def large_file(letters, packed):
    """Large letters of a size, those that have room: how many, for each its character and where it is, in bytes from the beginning; and there its width
    and height, the rows above its line, the columns from its left edge, and the picture. And which ones these are."""
    at, body = {}, b""
    for c, (w, h, up, left, px) in letters.items():
        part = struct.pack("<3Bb", w, h, up, left) + octets(packed((w, h, px), None))
        more = part if part not in body else b""
        if len(part) <= LARGE_MOST and 2 + 4 * (len(at) + 1) + len(body + more) + 7 <= LARGE_BYTES:
            body += more
            at[c] = body.index(part)
    rows = b"".join(struct.pack("<2H", ord(c), 2 + 4 * len(at) + at[c]) for c in sorted(at))
    return struct.pack("<H", len(at)) + rows + body + bytes(7), sorted(at)
