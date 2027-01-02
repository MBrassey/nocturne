#!/usr/bin/env python3
"""Generate os/src/assets.{c,h}: anti-aliased fonts and icons (4-bit alpha).

The pictures are packed (packing.py). gfx.c unpacks them while drawing; "make -C os route-test" compares the result with os/host/assets_raw.h.

Letters with accents are not kept as pictures: glyphs.c puts them together from the letter and its marks, by a
table that is made here from what Python knows of Unicode.

The letters of other scripts are not part of the system. They go to os/art/letters.art, a file of the firmware image, and glyphs.c reads
those that are on show. strokes.py draws the letters, with their strokes on whole pixels.

OS name: assets/name.txt.
"""
import functools
import math
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
import serif
from outline import Font, reach, turned
from packing import ABOVE, DARK, HOT, LARGE, LISTS, SHADES, STATES, TABLES, chained, octets, pack, shaded
from strokes import Weight, mark, picture

ROOT = Path(__file__).resolve().parent.parent
NOTO, KANA = "/usr/share/fonts/noto/%s-%s.ttf", "/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc"
WEIGHTS = {12: Weight(1.2, 1), 15: Weight(2.2, 1.6), 13: Weight(2, 1.8)}  # by the size. Less than 1.2 looks weak where it is dark on light
SS = 8
out, hdr, ICONS, FONTS = [], [], [], []
PICS = []  # (width, height, shades 0..15)


def add(w, h, px):  # gfx.c keeps one row of up to 64
    """Queues a picture for packing and returns its number. px: how much of each pixel, 0 to 1. It gets only some of the 16 shades: that changes
    no pixel by more than 1/15, which nobody sees, and it packs much better. The soft glow of the large icons would suffer: they have shades
    of their own."""
    PICS.append((w, h, shaded(px, sorted(SHADES[w >= LARGE]))))
    return len(PICS) - 1


def add_image(im):
    return add(im.width, im.height, [p / 255 for p in im.convert("L").tobytes()])


# The marks, each with a letter that shows where it stands. Up to 030c that is above the letter. glyphs.c has the same order.
MARKS = [(0x300, "è"), (0x301, "é"), (0x302, "ô"), (0x303, "õ"), (0x304, "ō"), (0x306, "ă"), (0x307, "ė"), (0x308, "ö"), (0x309, "ỏ"),
         (0x30a, "ů"), (0x30b, "ő"), (0x30c, "ě"), (0x31b, "ơ"), (0x323, "ọ"), (0x326, "ș"), (0x327, "ç"), (0x328, "ę")]
# Letters that are not another one with a mark, capital and small in turn, and three more
MORE = "ÆæØøŒœŁłĐđÞþÐðßı…"
assert 127 + len(MORE) + len(MARKS) == 0xa1  # so that the signs that follow are at their place: a glyph's number is its code - 32


def latin(size):
    """the font file of our own letters, and how many rows of a line are above their base line: as many as Å needs"""
    f = Font(NOTO % ("NotoSans", {12: "Medium", 15: "Bold"}[size]), size)
    return f, round(reach(turned(f.outline("Å")[0]))[1])


def font(name, size, signs):
    """The glyphs: ASCII, MORE, MARKS, and the signs, from 0xa1 on."""
    (f, base), weight = latin(size), WEIGHTS[size]
    gl, seen = [], {}

    def glyph(x, y, w, h, px, adv):
        n = -1
        if px:
            key = w, *px
            n = seen[key] = seen[key] if key in seen else add(w, h, px)
            y += base
        assert w < 16 and h < 16 and -4 <= x < 4 and 0 <= y < 16 and 0 <= adv < 16
        gl.append((n, w, h, x, y, adv))

    def letter(c):
        cell = round(round(f.outline(c)[1] * 64) / 64)  # in 64ths, as text is measured: a bold W is not 15 wide for 5 thousandths
        glyph(*picture(f, weight, c, cell), cell)

    for c in [chr(c) for c in range(32, 127)] + list(MORE):
        letter(c)
    for sign, c in MARKS:
        glyph(*mark(f, weight, c, chr(sign), c == "ơ"), 0)
    for c in signs:
        if c == "\xad":  # it only tells where a word may be divided
            glyph(0, 0, 0, 0, [], 0)
        else:
            letter(c)
    FONTS.append((name, gl, base + 1 - round(reach(turned(f.outline("g")[0]))[0]), base))
    hdr.append(f"extern const struct font {name};")


# The letters of os/art/letters.art: the first and the last of each script, and the file of its font. Of Arabic they are the looks of the
# letters within a word. The Japanese ones stand among characters of the original font, and are made of black and white pixels like those.
SCRIPTS = [(0x390, 0x3c9, "NotoSans"), (0x402, 0x45f, "NotoSans"), (0x490, 0x491, "NotoSans"), (0x5d0, 0x5ea, "NotoSansHebrew"),
           (0x60c, 0x60c, "NotoSansArabic"), (0x61f, 0x61f, "NotoSansArabic"), (0xe01, 0xe5b, "NotoSansThai"), (0xfb56, 0xfb95, "NotoSansArabic"), (0xfb9e, 0xfbb1, "NotoSansArabic"),
           (0xfbfc, 0xfbff, "NotoSansArabic"), (0xfe80, 0xfefc, "NotoSansArabic"), (0x3041, 0x30ff, KANA)]
BOTH = sum(last - first + 1 for first, last, _ in SCRIPTS[:3])  # the Greek and the Cyrillic ones: the typeface for reading has them, too
LETTER = 64  # bytes: how many of them are in use and 2 more, width; x + 10 | (y + 1) << 4, w | h << 4, and the picture, packed. Or
             # first row, 0, and 14 rows of 16 pixels


class Other(NamedTuple):
    """One of those: how far it is to the next one, where its picture begins, and (width, height, shades), or its rows as they are in the file"""
    wide: int
    x: int
    y: int
    pic: tuple = ()
    rows: bytes = b""


def letters():
    """For each of them a body and a bold one. None: there is no such character."""
    return [None if not unicodedata.name(c, "") else kana(c) if name == KANA else letter(c, name, size)
            for first, last, name in SCRIPTS for c in map(chr, range(first, last + 1)) for size in (12, 15)]


@functools.cache
def script(name, size):
    """Their font files. Arabic letters are large in theirs, the bold ones too large."""
    if "Arabic" in name and size == 15:
        size = 13
    return Font(NOTO % (name, "Medium" if size == 12 else "Bold"), size), WEIGHTS[size]


def letter(c, name, size):
    (f, weight), base = script(name, size), latin(size)[1]
    assert f.has(c), f"{c} is not in this font"
    wide = f.outline(c)[2]
    x, y, w, h, px = picture(f, weight, c, wide, below=4, widest=15)  # a bowl or a mark far below comes closer
    y = max(-1, y + base)
    assert -10 <= x < 6 and y + h <= base + 4, c
    return Other(wide, x, y, (w, h, shaded(px, sorted(SHADES[0]))))


def kana(c):
    im = Image.new("L", (16, 16))
    ImageDraw.Draw(im).text((0, 12), c, font=ImageFont.truetype(KANA, 13, 0), fill=255, anchor="ls")
    px = [sum((im.getpixel((x, y)) > 110) << 15 - x for x in range(12)) for y in range(16)]
    first = 2 if px[14] or px[15] else 1
    return Other(12, 0, first, rows=b"".join(row.to_bytes(2, "big") for row in px[first:first + 14]))


class Reading(NamedTuple):
    """A size of the typeface for Books (serif.py), which has one file for each"""
    faces: list    # of its text, of headings and of long ones
    letters: list  # of the text: these are in memory
    numbers: list  # of the first Greek letter of each in letters.art


def whole(c):
    """Is there such a letter, and glyphs.c does not put it together from its parts? ΐ is no small form of another one, so it does not do that."""
    return unicodedata.name(c, "") and (len(unicodedata.normalize("NFD", c)) == 1 or len(c.upper()) > 1)


def reading(first):
    """Its sizes, and what stands behind the other letters in letters.art, from number `first` on: of each typeface all its own, and then the Greek
    and Cyrillic ones."""
    both = [chr(c) for begin, end, _ in SCRIPTS[:3] for c in range(begin, end + 1)]
    sizes, last = [], []

    def put(face, letters):
        for one in letters:
            (_, _, x, y), pic = serif.glyph(one, face.size.plus, 14) if one else (4 * (0,), ())
            last.append((Other(one[0], x, y, pic) if one else None, face.size.plus))
    for of in zip(serif.TEXT, serif.HEAD, serif.LONG):
        size = Reading([serif.Typeface(one) for one in of], [], [])
        for face in size.faces:
            own = serif.numbered(face, MORE, MARKS)
            size.letters.extend(own if face is size.faces[0] else [])
            put(face, own)
            size.numbers.append(first + len(last))
            put(face, [face.letter(c) if whole(c) else None for c in both])
        sizes.append(size)
    return sizes, last


def filed(one, packed, plus=0):
    """such a letter as it is in the file"""
    if not one:
        return bytes(LETTER)
    if one.rows:
        return (bytes([34, one.wide, one.y, 0]) + one.rows).ljust(LETTER, b"\0")
    w, h, _ = one.pic
    bits = octets(packed(one.pic, None))
    assert len(bits) <= LETTER - 4 and (w, h) != (plus, plus), (len(bits), w, h)
    return (bytes([len(bits) + 7 & ~1, one.wide, one.x + 10 | one.y + 1 << 4, w - plus | h - plus << 4]) + bits).ljust(LETTER, b"\0")


# Where Unicode has capital letters with accents: the first, how far apart they are, and how many. First those that are side by
# side. Greek and Cyrillic ones are among them because those of the font file are blurred
CAPITALS = [(0xc0, 1, 32), (0x386, 1, 10), (0x3aa, 1, 2), (0x400, 1, 2), (0x403, 1, 1), (0x40c, 1, 3), (0x419, 1, 1),
            (0xff, 2, 64), (0x1ea0, 2, 45), (0x1cd, 2, 8), (0x218, 2, 2), (0x1a0, 2, 1), (0x1af, 2, 1)]
assert [step for _, step, _ in CAPITALS] == [1] * 7 + [2] * 6  # CLOSE and RANGES


def accented():
    """For each of them the letter (1-26, from 27 on the pairs of MORE, or from 34 on those after the Greek Alpha or the Cyrillic Ghe)
    and its marks (1 = the first of MARKS). 0 = none of ours."""
    marks, table = [m for m, _ in MARKS], []
    for first, step, n in CAPITALS:
        for c in range(first, first + step * n, step):
            c = next((x for x in map(chr, range(c, c + step)) if x.isupper()), chr(c))  # among small ones their place changes
            letter, *above = unicodedata.normalize("NFD", c)
            above = [0x326 if ord(m) == 0x327 and letter in "KLNRT" else ord(m) for m in above]  # as it is printed
            k = ord(letter) - 64 if letter < "[" else 27 + MORE.index(letter) // 2 if letter in MORE[:14:2] else 34 + ord(letter) - (0x391 if letter < "Ѐ" else 0x413)
            if 0 < k < 64 and all(m in marks for m in above) and c != "Ģ":  # the small one looks different
                table.append(k + sum(marks.index(m) + 1 << 6 + 5 * i for i, m in enumerate(above)))
            else:
                table.append(0)
    return table


def drawn(size, fn):
    im = Image.new("L", (size * SS, size * SS))
    fn(ImageDraw.Draw(im), size * SS / 24)
    return im.resize((size, size), Image.LANCZOS)


def icon(name, size, fn):
    im = drawn(size, fn)
    if size > 12:  # the neon glow of the artwork
        im = ImageChops.lighter(im, im.filter(ImageFilter.GaussianBlur(size / 13)).point(lambda p: int(p * .62)))
    ICONS.append((name, im, add_image(im)))
    hdr.append(f"extern const struct icon {name};")


def button(name, w, h, fn):
    """The sign on a button: so small that its strokes have to lie on whole pixels. Those are its units."""
    im = Image.new("L", (w * SS, h * SS))
    fn(ImageDraw.Draw(im), SS)
    im = im.resize((w, h), Image.BOX)
    ICONS.append((name, im, add_image(im)))
    hdr.append(f"extern const struct icon {name};")


def S(k, *v):
    return [x * k for x in v]


# The Nocturne icon set: familiar signs on a 24 unit grid, with round strokes and a soft glow.

def line(d, k, w, *p):
    q = S(k, *p)
    d.line(q, fill=255, width=round(w * k), joint="curve")
    for x, y in ((q[0], q[1]), (q[-2], q[-1])):
        r = w * k / 2
        d.ellipse((x - r, y - r, x + r, y + r), fill=255)


def dot(d, k, x, y, r, c=255):
    d.ellipse(S(k, x - r, y - r, x + r, y + r), fill=c)


def ring(d, k, x, y, r, w, a=0, b=360):
    d.arc(S(k, x - r, y - r, x + r, y + r), a, b, fill=255, width=round(w * k))


def bars(d, k, w, y, *hs):
    x = 12 - (len(hs) - 1) * w
    for i, h in enumerate(hs):
        line(d, k, w, x + 2 * w * i, y - h, x + 2 * w * i, y + h)


def spark(d, k, x, y, r):
    q = r * .26
    d.polygon(S(k, x, y - r, x + q, y - q, x + r, y, x + q, y + q, x, y + r, x - q, y + q, x - r, y, x - q, y - q), fill=255)


# ---------- the large signs: lines of light ----------
# Each is made of thin lines with a soft glow, and what matters most in it is as bright as words: HOT, a shade of its own. They are measured
# in pixels from the middle. With an even number of them across, the pixels have their middles at a half, else at whole numbers: upright and
# level lines go there, so that they are as sharp as the display allows. Degrees go clockwise from the top.

def way(*p, closed=False):
    return [(*a, *b) for a, b in zip(p, p[1:] + p[:1] if closed else p[1:])]


def arc(x, y, r, a=0, b=360):
    n = max(2, round((b - a) / 9))
    return way(*((x + r * math.sin(math.radians(a + (b - a) * i / n)), y - r * math.cos(math.radians(a + (b - a) * i / n))) for i in range(n + 1)))


def box(x0, y0, x1, y1, r):
    return arc(x1 - r, y0 + r, r, 0, 90) + arc(x1 - r, y1 - r, r, 90, 180) + arc(x0 + r, y1 - r, r, 180, 270) + arc(x0 + r, y0 + r, r, 270, 360) + [
        (x0 + r, y0, x1 - r, y0), (x0 + r, y1, x1 - r, y1), (x0, y0 + r, x0, y1 - r), (x1, y0 + r, x1, y1 - r)]


def gear(n, outer, inner, foot=.26, head=.18):
    step = 2 * math.pi / n
    return way(*((r * math.sin((i + d) * step), -r * math.cos((i + d) * step)) for i in range(n) for r, d in ((inner, -foot), (outer, -head), (outer, head), (inner, foot))), closed=True)


def wrench(head=5.3, jaw=2, deep=1.2, hand=2, tail=3.2, u0=6, u1=-10.6):
    """from the lower left to the upper right; u runs along it, v across"""
    a, b, c = math.atan2(jaw, head * .92), math.pi - math.asin(hand / head), math.asin(hand / tail)
    p = [(u0 + head * .92, jaw), (u0 - deep, jaw), (u0 - deep, -jaw), (u0 + head * .92, -jaw)]
    p += [(u0 + head * math.cos(t), -head * math.sin(t)) for t in (a + (b - a) * i / 10 for i in range(11))]
    p += [(u1 + tail * math.cos(t), -tail * math.sin(t)) for t in (c + 2 * (math.pi - c) * i / 14 for i in range(15))]
    p += [(u0 + head * math.cos(t), head * math.sin(t)) for t in (b + (a - b) * i / 10 for i in range(11))]
    return way(*(((u + v) * math.sqrt(.5), (v - u) * math.sqrt(.5)) for u, v in p), closed=True)


def both(lines):
    return lines + [(-a, b, -c, d) for a, b, c, d in lines]


# canvas, width of the lines, reach of their glow; the lines; and points (x, y, radius) or lines (from x, y to x, y, half their width) that are HOT
MUSIC = way((-8, 11), (-8, -10.5), (14, -15), (14, 7)) + way((-8, -5), (14, -9.5)), [(-12, 11, 4), (10, 7, 4)]
FAMILY = {
    "notes": (46, 2.4, 3, *MUSIC),
    "music": (32, 1.9, 2.3, *[[tuple(v * .75 for v in p) for p in part] for part in MUSIC]),
    "bt": (46, 2.3, 3, way((-9, -9), (9, 9), (0, 18), (0, -18), (9, -9), (-9, 9)), []),
    "now": (26, 1.6, 2, arc(0, 0, 10), [(-1.7, -3.2, -1.7, 3.2, 1), (-1.7, -3.2, 3.6, 0, 1), (3.6, 0, -1.7, 3.2, 1), (-.4, 0, 1.4)]),
    "more": (28, 1.6, 2, way((-7.5, -7.5), (-2.5, -7.5), (-2.5, -2.5), (-7.5, -2.5), closed=True) + way((-7.5, 2.5), (-2.5, 2.5), (-2.5, 7.5), (-7.5, 7.5), closed=True)
             + way((2.5, 2.5), (7.5, 2.5), (7.5, 7.5), (2.5, 7.5), closed=True), [(5, -7, 5, -3, .8), (3, -5, 7, -5, .8), (5, -5, 1.8)]),
    "radio": (28, 1.6, 2, box(-8.5, -2.5, 8.5, 7.5, 2.2) + arc(-3.7, 2.5, 2.5) + way((-5.5, -3), (5, -8.5)) + way((1.5, 4.5), (6, 4.5)), [(4, .5, 1.6)]),
    "gear": (28, 1.6, 2, gear(8, 10.3, 7.4), [(0, 0, 2)]),
    "power": (29, 1.6, 2, arc(0, .6, 9, 38, 322) + way((0, -10), (0, -2)), []),
    "find": (29, 1.6, 2, arc(-2, -2, 7.8) + way((4, 4), (11, 11)), [(-2, -2, 2.05)]),
    "photo": (32, 1.6, 2, both(way((-11.5, -5), (-11.5, -9.5), (-7, -9.5)) + way((-11.5, 5), (-11.5, 9.5), (-7, 9.5))) + way((-8.5, 5.5), (-2.5, -2), (1.5, 2.5), (4, -.5), (8.7, 5.5)), [(5.5, -4.5, 1.7)]),
    "video": (32, 1.6, 2, arc(0, 0, 10.8, 120, 420) + way((-3.5, -5), (-3.5, 5), (5.5, 0), closed=True), [(9.5, 5.5, 1.7)]),
    "book": (33, 1.6, 2, both(way((0, -5), (-5, -7.4), (-11, -7), (-11, 6), (-5, 5.5), (0, 8))) + way((0, -5), (0, 8)), [(0, -9, 1.7)]),
    "mic": (29, 1.6, 2, arc(0, -7, 4, 270, 450) + arc(0, -1, 4, 90, 270) + way((-4, -7), (-4, -1)) + way((4, -7), (4, -1)) + arc(0, -1, 8, 100, 260) + way((0, 7), (0, 11)) + way((-4, 11), (4, 11)), [(0, -5, 1.6)]),
    "sound": (28, 1.7, 2, way((-10.5, -3.2), (-6.6, -3.2), (-1.5, -7.5), (-1.5, 7.5), (-6.6, 3.2), (-10.5, 3.2), closed=True) + arc(-1.5, 0, 5.5, 45, 135) + arc(-1.5, 0, 10, 48, 132), []),
    "screen": (31, 1.6, 2, box(-11, -8, 11, 6, 2) + way((-5, 10), (5, 10)) + [(3.4 * math.sin(a), -1 - 3.4 * math.cos(a), 4.8 * math.sin(a), -1 - 4.8 * math.cos(a)) for a in (math.pi * i / 4 for i in range(8))], [(0, -1, 1.7)]),
    "card": (28, 1.6, 2, way((-7.5, -10.5), (3.5, -10.5), (7.5, -6.5), (7.5, 10.5), (-7.5, 10.5), closed=True) + [(x, -7, x, -3.5) for x in (-3.5, -.5, 2.5)], [(0, 5, 1.9)]),
    "battery": (30, 1.6, 2, box(-11.5, -6.5, 8.5, 6.5, 3) + way((.2, -4.1), (-3.5, .7), (1.2, -.5), (-2.3, 4.1)), [(11, -1.4, 11, 1.4, .8)]),
    "tools": (30, 1.6, 2, wrench(), [(-7.5, 7.5, 1.7)]),
    "folder": (32, 1.7, 2.2, way((-13.5, 10.5), (-13.5, -9.5), (-4.5, -9.5), (-1.5, -6.5), (13.5, -6.5), (13.5, 10.5), closed=True), []),
    "clock": (29, 1.6, 2, arc(0, 0, 10.3) + way((0, -6.3), (0, 0), (4.2, 2.7)), [(0, 0, 1.6)]),
    "bell": (29, 1.6, 2, arc(0, -3, 7, 270, 450) + way((-7, -3), (-7, 2), (-10, 7), (10, 7), (7, 2), (7, -3)) + way((0, -10), (0, -12)), [(0, 11, 2.05)]),
    "tone": (29, 1.6, 2, way((-7, -10), (-7, .6)) + arc(-7, 3, 2.3) + way((-7, 5.4), (-7, 10)) + way((0, -10), (0, -7)) + way((0, -2), (0, 10)) + way((7, -10), (7, -1.4)) + arc(7, 1, 2.3) + way((7, 3.4), (7, 10)), [(0, -4, 2.6)]),
    "steps": (30, 1.6, 2, way((-10.5, 5.5), (-10.5, -5.5), (-8.5, -5.5), (-6.5, -3.5), (-4.5, -3.5), (-2, -6), (3.5, -.5), (9, 1), (10.5, 2.5), (10.5, 5.5), closed=True) + way((.4, -3.4), (-1.2, -1.8)) + way((2.9, -.9), (1.3, .7)), [(-10, 8.5, 10, 8.5, .8)]),
    "pulse": (29, 1.6, 2, arc(0, 0, 10.7) + way(*((7 * math.sin(math.radians(t)), -7 * math.cos(math.radians(t))) for t in (14, 134, 254)), closed=True), [(2, -7, 2.05)]),
    "liquid": (31, 1.6, 2, arc(0, 3, 8, 56.5, 303.5) + way((6.67, -1.42), (0, -11.5), (-6.67, -1.42)) + way(*((x, 2.4 + 1.6 * math.sin(x * math.pi / 7.4)) for x in (-7.4 + 14.8 * i / 12 for i in range(13)))), [(-3, 7, 1.7)]),
    "phones": (28, 1.6, 2, arc(0, .5, 9.5, 270, 450) + box(-11.5, 1.5, -6.5, 9.5, 1.8) + box(6.5, 1.5, 11.5, 9.5, 1.8), [(-9, 4.5, -9, 6.5, .9), (9, 4.5, 9, 6.5, .9)]),
    "usb": (29, 1.6, 2, way((0, 7), (0, -7)) + way((-2.8, -7), (0, -11.2), (2.8, -7), closed=True) + way((0, 5), (-6, 1.6), (-6, -1.5)) + way((0, 2), (6, -1.4), (6, -4)), [(0, 9, 2.3), (-6, -3, 1.7), (5, -6, 7, -6, .5), (5, -5, 7, -5, .5), (5, -7, 7, -7, .5)]),
}


def far(x, y, shape):
    """from that point to the nearest of these lines, or to the edge of a point"""
    least = 9e9
    for x0, y0, *more in shape:
        if len(more) < 2:
            least = min(least, math.hypot(x - x0, y - y0) - more[0])
            continue
        dx, dy = more[0] - x0, more[1] - y0
        t = min(max(((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy), 0), 1)
        least = min(least, math.hypot(x - x0 - t * dx, y - y0 - t * dy) - sum(more[2:]))
    return least


def sign(name):
    """its shades"""
    n, wide, glow, lines, points = FAMILY[name]
    px = []
    for i in range(n * n):
        full = hot = shine = 0
        for sx, sy in ((.25, .25), (.75, .25), (.25, .75), (.75, .75)):
            at = i % n + sx - n / 2, i // n + sy - n / 2
            d, e = far(*at, lines) - wide / 2, far(*at, points)
            full += min(max(.5 - 2 * d, 0), 1) / 4
            hot += min(max(.5 - 2 * e, 0), 1) / 4
            shine += max(.40 * math.exp(-(max(d, 0) / glow) ** 1.4), .48 * math.exp(-(max(e, 0) / glow / 1.2) ** 1.4)) / 4
        light = 15 * max(full + shine * (1 - full), hot + shine * (1 - hot))
        px.append(HOT if hot > .5 else min(set(SHADES[True]) - {HOT}, key=lambda s: abs(s - light)))
    return n, px


# small ones, for rows, the status line and on folders
def s_note(d, k):  # like i_music
    d.rectangle(S(k, 6, 4, 8, 19), fill=255); d.rectangle(S(k, 18, 2, 20, 17), fill=255)
    d.polygon(S(k, 6, 4, 20, 2, 20, 7, 6, 9), fill=255); dot(d, k, 4.8, 19, 3.4); dot(d, k, 16.8, 17, 3.4)


def s_photo(d, k):
    d.rounded_rectangle(S(k, 1.5, 3.5, 22.5, 20.5), 3.4 * k, outline=255, width=round(2.4 * k))
    d.polygon(S(k, 5, 17, 10.5, 9, 14, 13.6, 16, 11.6, 19.6, 17), fill=255)


def s_video(d, k):
    d.rounded_rectangle(S(k, 1.5, 6, 15.5, 18), 3 * k, fill=255)
    d.polygon(S(k, 17, 10.6, 22.5, 7, 22.5, 17, 17, 13.4), fill=255)


def s_book(d, k):
    for m in (-1, 1):
        d.polygon(S(k, 12 + m, 6.4, 12 + 5 * m, 4.2, 12 + 10.4 * m, 4.8, 12 + 10.4 * m, 18.4, 12 + 5 * m, 17.8, 12 + m, 20), fill=255)


def s_mic(d, k):
    d.rounded_rectangle(S(k, 8, 1.5, 16, 13.5), 4 * k, fill=255)
    ring(d, k, 12, 10.5, 7.8, 2.2, 10, 170); line(d, k, 2.2, 12, 18.5, 12, 22)


def s_clock(d, k):
    ring(d, k, 12, 12, 10.6, 2.4); line(d, k, 2.4, 12, 6.4, 12, 12.4, 16, 14.6)


def s_bell(d, k):  # of an alarm
    d.pieslice(S(k, 5.2, 3.2, 18.8, 16.8), 180, 360, fill=255); d.rectangle(S(k, 5.2, 10, 18.8, 14), fill=255); dot(d, k, 12, 2.7, 1.9)
    d.polygon(S(k, 5.2, 13, 18.8, 13, 22, 18, 2, 18), fill=255); d.rectangle(S(k, 1.6, 16.6, 22.4, 19), fill=255); dot(d, k, 12, 21.4, 2.6)


def s_folder(d, k):
    d.rounded_rectangle(S(k, 1, 3, 11, 12), 2 * k, fill=255); d.rounded_rectangle(S(k, 1, 6, 23, 21), 2.4 * k, fill=255)


def s_check(d, k):
    line(d, k, 3, 3.5, 13, 9.5, 19, 20.5, 6)


def s_pause(d, k):
    line(d, k, 4, 7, 4.5, 7, 19.5); line(d, k, 4, 17, 4.5, 17, 19.5)


def s_play(d, k):
    d.polygon(S(k, 5, 2, 22, 12, 5, 22), fill=255)


def s_next(d, k):
    d.polygon(S(k, 3, 3, 17, 12, 3, 21), fill=255); line(d, k, 3, 20, 4.5, 20, 19.5)


def s_prev(d, k):
    d.polygon(S(k, 21, 3, 7, 12, 21, 21), fill=255); line(d, k, 3, 4, 4.5, 4, 19.5)


def s_vol(d, k):
    d.polygon(S(k, 1.5, 12, 11, 3, 11, 21), fill=255); ring(d, k, 11, 12, 6, 2.2, -50, 50); ring(d, k, 11, 12, 11, 2.2, -50, 50)


def s_shuffle(d, k):
    line(d, k, 2.4, 2, 6, 7, 6, 15, 18, 18, 18); line(d, k, 2.4, 2, 18, 7, 18, 15, 6, 18, 6)
    for y in (6, 18):
        d.polygon(S(k, 17.5, y - 4, 23, y, 17.5, y + 4), fill=255)


def s_order(d, k):  # one after the other
    for y in (6, 18):
        line(d, k, 2.4, 2, y, 18, y); d.polygon(S(k, 16, y - 5, 23.5, y, 16, y + 5), fill=255)


def s_repeat(d, k):
    ring(d, k, 12, 12, 8.8, 2.4, -40, 262); d.polygon(S(k, 10, -.5, 18, 3.4, 11.5, 9), fill=255)


def loop_with(d, k):  # a corner is left for a sign
    ring(d, k, 10, 12, 8.8, 2.4, -40, 262); d.polygon(S(k, 8, -.5, 16, 3.4, 9.5, 9), fill=255)


def s_repeat1(d, k):
    loop_with(d, k); d.rectangle(S(k, 13, 9, 24, 24), fill=0)
    d.rectangle(S(k, 18, 10, 22, 24), fill=255); d.rectangle(S(k, 16, 12, 18, 14), fill=255)


def s_once(d, k):  # no repeat
    loop_with(d, k); d.rectangle(S(k, 13, 12, 24, 24), fill=0); line(d, k, 2.2, 15.5, 15.5, 22, 22); line(d, k, 2.2, 22, 15.5, 15.5, 22)


def s_bt(d, k):
    line(d, k, 2.3, 6, 7.5, 17.5, 16.5, 12, 21.5, 12, 2.5, 17.5, 7.5, 6, 16.5)


def s_find(d, k):
    ring(d, k, 10.5, 10.5, 8.5, 2.4); dot(d, k, 10.5, 10.5, 2.2); line(d, k, 2.8, 17, 17, 21.5, 21.5)


def s_sleep(d, k):  # Zz
    for x, y, w, h, bold in ((2.6, 9, 11, 12, 2.6), (16.4, 3, 5.2, 6, 2.1)):
        line(d, k, bold, x, y, x + w, y, x, y + h, x + w, y + h)


def s_tone(d, k):  # three sliders
    for x, y in ((4.5, 15), (12, 7.5), (19.5, 13)):
        line(d, k, 2.2, x, 2.5, x, 21.5); dot(d, k, x, y, 4.8, 0); dot(d, k, x, y, 3.4)


def s_theme(d, k):  # a palette
    dot(d, k, 11.5, 12, 10.6); dot(d, k, 17.8, 18.8, 4.6, 0)
    for x, y in ((5.8, 13.6), (8.6, 6.8), (15.4, 7)):
        dot(d, k, x, y, 2.3, 0)


def s_stereo(d, k):  # two rings, one through the other
    ring(d, k, 8, 12, 7, 2.6); ring(d, k, 16, 12, 7, 2.6)


def s_screen(d, k):  # a dark display
    d.rounded_rectangle(S(k, 1, 3, 23, 18), 3 * k, fill=255); d.rounded_rectangle(S(k, 3.4, 5.4, 20.6, 15.6), 1.4 * k, fill=0)
    line(d, k, 2.4, 7, 21.4, 17, 21.4)


def s_power(d, k):
    ring(d, k, 12, 13, 9, 2.6, -48, 228); line(d, k, 2.6, 12, 2.4, 12, 12)


def s_lock(d, k):
    ring(d, k, 12, 8.6, 6.2, 2.6, 180, 360); line(d, k, 2.6, 7.1, 8.6, 7.1, 13); line(d, k, 2.6, 16.9, 8.6, 16.9, 13)
    d.rounded_rectangle(S(k, 3.4, 11, 20.6, 23), 2.4 * k, fill=255); d.rounded_rectangle(S(k, 10.8, 14.6, 13.2, 19.4), 1 * k, fill=0)


def s_undo(d, k):  # an arrow that turns back
    line(d, k, 2.8, 5, 8, 14, 8); ring(d, k, 14, 14, 7.4, 2.8, -90, 90); line(d, k, 2.8, 8, 20, 14, 20)
    d.polygon(S(k, 1, 8, 9, 1.6, 9, 14.4), fill=255)


def s_player(d, k):  # the player itself: screen above, buttons below
    d.rounded_rectangle(S(k, 4, 0.6, 20, 23.4), 3 * k, fill=255); d.rounded_rectangle(S(k, 6.8, 3.6, 17.2, 11.6), 1 * k, fill=0)
    dot(d, k, 12, 17.4, 3, 0)


def s_limit(d, k):  # a loudspeaker under a line
    d.polygon(S(k, 2, 11, 6, 11, 12, 6, 12, 23, 6, 18, 2, 18), fill=255); ring(d, k, 11, 14.5, 7.6, 2.4, -48, 48); line(d, k, 2.6, 2, 2, 22, 2)


def s_sun(d, k):
    dot(d, k, 12, 12, 5)
    for i in range(8):
        a = i * math.pi / 4
        line(d, k, 2, 12 + 8.3 * math.cos(a), 12 + 8.3 * math.sin(a), 12 + 10.4 * math.cos(a), 12 + 10.4 * math.sin(a))


def s_bolt(d, k):
    d.polygon(S(k, 14, 1, 4.5, 13.5, 11, 13.5, 9.5, 23, 19.5, 10, 13, 10), fill=255)


def s_card(d, k):
    d.polygon(S(k, 4, 2, 15, 2, 20, 7, 20, 22, 4, 22), fill=255)
    for x in (6, 10, 14):
        d.rectangle(S(k, x, 5, x + 2, 10), fill=0)


def s_info(d, k):
    ring(d, k, 12, 12, 11, 2.2); d.rectangle(S(k, 10.8, 10.4, 13.2, 17.6), fill=255); dot(d, k, 12, 7, 1.6)


def s_usb(d, k):
    line(d, k, 2.2, 12, 20, 12, 4); d.polygon(S(k, 7.8, 6, 12, 0, 16.2, 6), fill=255); dot(d, k, 12, 20.5, 3.2)
    line(d, k, 2, 12, 17, 5, 13, 5, 9); line(d, k, 2, 12, 14, 19, 10.5, 19, 8); dot(d, k, 5, 8.6, 2.4); d.rectangle(S(k, 16.8, 5.4, 21.2, 9.6), fill=255)


def s_back(d, k):
    line(d, k, 2.8, 14.5, 4, 6.5, 12, 14.5, 20)


def s_list(d, k):  # a playlist
    for y, x in ((3, 13), (9, 13), (15, 9)):
        d.rectangle(S(k, 1, y - 1, x, y + 1), fill=255)
    d.rectangle(S(k, 18, 3, 20, 18), fill=255); d.rectangle(S(k, 18, 3, 23.5, 6), fill=255); dot(d, k, 16.6, 18.4, 3.6)


def heart(d, k, x, y, r, low, c=255):
    for m in (-1, 1):
        dot(d, k, 12 + m * x, y, r, c)
    a, b = x + .72 * r, y + .68 * r
    d.polygon(S(k, 12 - a, b, 12, y - 1, 12 + a, b, 12, low), fill=c)


def s_heart(d, k):
    heart(d, k, 5.6, 7.8, 5.7, 22)


def s_heart0(d, k):  # only its outline
    s_heart(d, k); heart(d, k, 5.4, 7.9, 3.4, 18.6, 0)


def s_bin(d, k):
    d.rounded_rectangle(S(k, 1.6, 4, 22.4, 7), 1.2 * k, fill=255); d.rounded_rectangle(S(k, 8, 0, 16, 6), 1.6 * k, fill=255)
    d.polygon(S(k, 3.6, 9, 20.4, 9, 18.8, 24, 5.2, 24), fill=255)
    for x in (9.4, 14.6):
        d.rectangle(S(k, x - 1, 12, x + 1, 21), fill=0)


def s_station(d, k):  # a mast that sends
    dot(d, k, 11, 9, 2.4); d.rectangle(S(k, 10, 9, 12, 24), fill=255)
    for r in (6.6, 10.8):
        for a in (-46, 134):
            ring(d, k, 11, 9, r, 2.1, a, a + 92)


def s_speed(d, k):  # a speedometer
    ring(d, k, 12, 13.5, 10.8, 2.6, 160, 380); line(d, k, 2.6, 12, 14, 17.5, 8.5); dot(d, k, 12, 14, 2.6)


def s_part(d, k):  # back again, between two marks
    for x in (0, 22):
        d.rectangle(S(k, x, 2, x + 2, 22), fill=255)
    ring(d, k, 12, 12, 7.2, 2.2, 200, 510); d.polygon(S(k, 4, 3, 4, 11, 11, 9), fill=255)


def s_lyrics(d, k):  # a note in a speech bubble
    d.rounded_rectangle(S(k, 0, 1, 24, 19), 4 * k, fill=255); d.polygon(S(k, 4, 16, 4, 24, 12, 18), fill=255)
    d.rectangle(S(k, 12, 4, 14, 14), fill=0); d.rectangle(S(k, 12, 4, 18, 6.5), fill=0); dot(d, k, 11, 13.6, 2.9, 0)


def s_person(d, k):
    dot(d, k, 12, 6.8, 5.2); d.pieslice(S(k, 2, 13.56, 22, 33.56), 180, 360, fill=255)


def s_disc(d, k):  # a record with a gloss on it
    dot(d, k, 12, 12, 11.6); dot(d, k, 12, 12, 3, 0)
    for a in (200, 20):
        d.arc(S(k, 4, 4, 20, 20), a, a + 60, fill=0, width=round(1.8 * k))


def s_tag(d, k):  # as on a parcel, for the kinds of music
    p = (2.8, 2.8, 11.2, 2.8, 21.4, 13, 13, 21.4, 2.8, 11.2)
    d.polygon(S(k, *p), fill=255); line(d, k, 3.2, *p, *p[:2]); dot(d, k, 7.4, 7.4, 2.7, 0)


def s_steps(d, k):
    for x, y in ((6, 6), (18, 0)):
        d.rounded_rectangle(S(k, x - 4, y, x + 4, y + 11), 3.8 * k, fill=255); d.rounded_rectangle(S(k, x - 3, y + 13, x + 3, y + 18), 2 * k, fill=255)


# The signs that are printed on the buttons, for ui_button(): each stands in the middle of the ring.

def block(d, k, x, y, x1, y1):  # just these pixels, or parts of them
    d.rectangle((x * k, y * k, x1 * k - 1, y1 * k - 1), fill=255)


def k_ring(d, k):
    dot(d, k, 8.5, 8.5, 8.4); dot(d, k, 8.5, 8.5, 7.1, 0)


def k_back(d, k):  # an arrow that turns back
    d.polygon(S(k, 0, 3.25, 4.5, -.25, 4.5, 6.75), fill=255); block(d, k, 4, 2.5, 7, 4); block(d, k, 2.5, 8, 7, 9.5)
    d.arc((3.5 * k, 2.5 * k, 10.5 * k - 1, 9.5 * k - 1), -90, 90, fill=255, width=round(1.5 * k))


def k_pause(d, k):
    block(d, k, 1, 0, 3, 9); block(d, k, 6, 0, 8, 9)


def k_play(d, k):
    d.polygon(S(k, 2, 0, 3, 0, 8.8, 4.5, 3, 9, 2, 9), fill=255)


def k_next(d, k):
    d.polygon(S(k, 0, 0, 1, 0, 6.6, 4.5, 1, 9, 0, 9), fill=255); block(d, k, 7, .5, 9, 8.5)


def k_prev(d, k):  # the same, the other way round
    d.polygon(S(k, 9, 0, 8, 0, 2.4, 4.5, 8, 9, 9, 9), fill=255); block(d, k, 0, .5, 2, 8.5)


def k_menu(d, k):  # M
    block(d, k, 0, .7, 1.7, 8.7); block(d, k, 7.3, .7, 9, 8.7)
    d.line(S(k, .9, 1.4, 4.5, 6.6, 8.1, 1.4), fill=255, width=round(1.6 * k), joint="curve")


def k_vol(d, k):  # VOL, in letters of 3 x 5 pixels
    for x, letter in (0, "X.X X.X X.X X.X .X."), (4, "XXX X.X X.X X.X XXX"), (8, "X.. X.. X.. X.. XXX"):
        for y, row in enumerate(letter.split()):
            for i, c in enumerate(row):
                if c == "X":
                    block(d, k, x + i, y, x + i + 1, y + 1)


# Only for the radio's program: they are in memory with it.

def r_star(d, k):
    p = []
    for i in range(10):
        r, a = (4.9 if i % 2 else 11.4), math.pi * i / 5
        p += [12 + r * math.sin(a), 12.6 - r * math.cos(a)]
    d.polygon(S(k, *p), fill=255)


def r_list(d, k):
    for y in (5, 12, 19):
        dot(d, k, 4, y, 2); line(d, k, 2.6, 10, y, 20.5, y)


def r_globe(d, k):
    ring(d, k, 12, 12, 10.5, 2.1); line(d, k, 1.7, 2, 12, 22, 12)
    d.ellipse(S(k, 7, 1.6, 17, 22.4), outline=255, width=round(1.8 * k))


def r_cross(d, k):
    line(d, k, 2.9, 5.5, 5.5, 18.5, 18.5); line(d, k, 2.9, 18.5, 5.5, 5.5, 18.5)


# Only for the page of letters: the keys beside them.

def n_delete(d, k):  # what stands to the left goes away
    d.polygon(S(k, .6, 12, 8.2, 4.2, 8.2, 19.8), fill=255); d.rounded_rectangle(S(k, 6.6, 4.2, 23.4, 19.8), 2.4 * k, fill=255)
    for y, y1 in (8.6, 15.4), (15.4, 8.6):
        d.line(S(k, 11, y, 17.8, y1), fill=0, width=round(2.4 * k))


def shift(d, k, end, full):  # an arrow up
    p = (12, 1.6, 22, 11.8, 16.6, 11.8, 16.6, end, 7.4, end, 7.4, 11.8, 2, 11.8)
    if full:
        d.polygon(S(k, *p), fill=255)
    line(d, k, 2, *p, *p[:2])


def n_shift(d, k):
    shift(d, k, 20.6, 0)


def n_next(d, k):  # the next letter will be a capital
    shift(d, k, 20.6, 1)


def n_caps(d, k):  # ..or all of them
    shift(d, k, 15.8, 1); d.rounded_rectangle(S(k, 6.4, 19.4, 17.6, 22.6), 1 * k, fill=255)


def n_space(d, k):
    line(d, k, 2.6, 2.4, 11, 2.4, 17, 21.6, 17, 21.6, 11)


np = ROOT / "assets/name.txt"
name = np.read_text().strip()[:14] if np.exists() else "Nocturne"
font("f_body", 12, "".join(map(chr, range(0xa1, 0xc0))))
font("f_bold", 15, "")
for nm in FAMILY:
    n, px = sign(nm)
    im = Image.new("L", (n, n))
    im.putdata([v * 17 for v in px])
    ICONS.append(("i_" + nm, im, len(PICS)))
    PICS.append((n, n, px))
    hdr.append(f"extern const struct icon i_{nm};")
for nm in "folder check pause play prev next vol order shuffle once repeat repeat1 bt find sleep tone theme stereo screen power lock sun bolt card info usb back note photo video book mic clock list heart heart0 bin station speed part lyrics person disc steps undo player limit".split():
    icon("s_" + nm, 12, globals()["s_" + nm])
icon("s_tag", 12, s_tag)
for nm, w, h in (("ring", 17, 17), ("back", 11, 10), ("pause", 9, 9), ("play", 9, 9), ("next", 9, 9), ("prev", 9, 9), ("menu", 9, 9), ("vol", 11, 5)):
    button("k_" + nm, w, h, globals()["k_" + nm])
icon("s_globe", 12, r_globe)
icon("s_bell", 12, s_bell)
others = [(one, 0) for one in letters()]
books, more = reading(len(others))
large = [[serif.large_letters(size.faces[0], ones) for ones in serif.LARGE_ONES] for size in books]
read = [one.pic for one, _ in others + more if one and one.pic]
read += [serif.glyph(one, size.faces[0].size.plus)[1] for size in books for one in size.letters]
read += [(w, h, px) for scripts in large for ones in scripts for w, h, _, _, px in ones.values()]
lists, use, packed = pack(PICS, read)
data, start = chained(PICS, packed)
for bold, (name_, gl, height, base) in enumerate(FONTS):
    first = min(start[g[0]] for g in gl if g[0] >= 0) // 2  # bytes
    rows = ",".join("{%d,%d,%d,%d,%d,%d}" % (start[g[0]] - 2 * first if g[0] >= 0 else 0, *g[1:]) for g in gl)
    assert all(start[g[0]] - 2 * first < 8191 for g in gl if g[0] >= 0)
    out.append(f"static const struct glyph {name_}_gl[] HI = {{{rows}}};")
    out.append(f"const struct font {name_} HI = {{ .gl = {name_}_gl, .art = art_bits + {first}, .n = {len(gl)}, .height = {height}, .base = {base}, .bold = {bold} }};")
for name_, im, n in ICONS:
    out.append(f"const struct icon {name_} HI = {{{start[n]}, {im.width}, {im.height}}};")
out.append("const uint16_t capitals[][2] HI = {%s};" % ",".join("{%d,%d}" % (first, n) for first, _, n in CAPITALS))
out.append("const uint16_t accented[] HI = {%s};" % ",".join(map(str, accented())))
def table(rows):
    return "{%s}" % ",".join("{%s}" % ",".join(map(str, r)) for r in rows)


out.append("const uint8_t art_states[16][8] HI = %s;" % table([int(v, 16) for v in n] for n in STATES))
out.append("const uint8_t art_lists[16][16] HI = %s;" % table([use.get((1, up, left), 0) << 4 | int(n, 16) for left, n in enumerate(row)] for up, row in enumerate(TABLES[0])))
out.append("const uint8_t art_parts[%d][8] HI = %s;" % (LISTS, table(lists)))
out.append("const uint8_t art_bits[] HI = {%s};" % ",".join(map(str, data + bytes(7))))  # the reader looks ahead
out.append("const uint16_t scripts[][2] HI = {%s};" % ",".join("{%d,%d}" % (first, last - first + 1) for first, last, _ in SCRIPTS))
art = b"".join(filed(one, packed, plus) for one, plus in others + more)
(ROOT / "os/art/letters.art").write_bytes(art + bytes(-len(art) % 512))
print("letters of other scripts", len(art), "bytes; the longest", max(art[::LETTER]) - 2)
for i, (size, scripts) in enumerate(zip(books, large)):
    there = {}
    for n, ones in enumerate(scripts):
        body, has = serif.large_file(ones, packed)
        there.update({c: ones[c] for c in has})
        (ROOT / f"os/art/bookcap{i + 3 * n}.art").write_bytes(body + bytes(-len(body) % 4))
        print("large letters for Books:", len(body), "bytes;", len(has), "of", len(ones), "without", "".join(c for c in ones if c not in has))
    body = serif.font_file(*size, there, packed)
    (ROOT / f"os/art/book{i}.art").write_bytes(body + bytes(-len(body) % 4))
    print("typeface for Books, size", i, "without these:", len(body), "bytes")
src = ROOT / "os/src"
(src / "assets.h").write_text("""/* generated by tools/mkassets.py */
#ifndef ASSETS_H
#define ASSETS_H
#include <stdint.h>
struct glyph { unsigned off : 13, w : 4, h : 4; signed xo : 3; unsigned yo : 4, adv : 4; }; /* off: its picture, in half bytes from the font's first one.. */
enum { GLYPH_READ = 8191 }; /* ..or this: it is read from letters.art */
struct font {
	const struct glyph *gl; /* 0: its letters are read one by one, from letters.art */
	const uint8_t *art;     /* the pictures */
	const uint16_t *more;   /* which characters the last `extra` of them are */
	uint16_t set;           /* a typeface for reading has Greek and Cyrillic letters of its own in letters.art: the number of the first one; or 0 */
	uint8_t n, extra;       /* n glyphs from the space on, see tools/mkassets.py, and those of `more` */
	uint8_t height;         /* rows; 14 and as many as a capital letter is higher than a small one */
	uint8_t base;           /* rows of a line above the one that the letters stand on */
	uint8_t bold;           /* whose letters of other scripts are beside its own: 0 = those of f_body, 1 = of f_bold */
	uint8_t plus;           /* so much is missing in w, h and adv of each glyph: for a large typeface */
};
struct icon { uint16_t off; uint8_t w, h; };
/* How they are packed: see tools/mkassets.py. Shades have numbers, and here are those of a small and of a large picture, half a byte each */
enum { ART_LARGE = %d /* from this width on */, ART_ABOVE = %d, ART_SHADES = %s, ART_GLOW = %s };
enum { ART_DARK = %s }; /* instead of ART_SHADES for what is dark on light */
enum { ART_HOT = %d }; /* this one is no shade, but another color */
extern const uint8_t art_states[16][8]; /* the state after a pixel: by the one to its left, and its shade */
extern const uint8_t art_lists[16][16]; /* the list that counts: by the states above and to the left; for large ones in the upper half */
extern const uint8_t art_parts[%d][8];  /* the part of 256 that each shade has */
extern const uint8_t art_bits[];
enum { RANGES = 13, CLOSE = 7 };
extern const uint16_t capitals[RANGES][2]; /* letters with accents: the first, and how many; in all but the first CLOSE ranges every other one */
extern const uint16_t accented[];    /* each of them: letter | mark << 6 | mark << 11, see tools/mkassets.py */
enum { SCRIPTS = %d };
extern const uint16_t scripts[SCRIPTS][2]; /* the letters of the file letters.art: the first of each script, and how many it has */
enum { ART_SET = %d, ART_SETS = %d, ART_READING = %d }; /* so many Greek and Cyrillic ones; where those of the typefaces for reading begin; how many these are */
#define OS_NAME "%s"
%s
#endif
""" % (LARGE, ABOVE, *("0x%x" % sum(v << 4 * i for i, v in enumerate(n)) for n in (*SHADES, DARK)), HOT, LISTS, len(SCRIPTS), BOTH, len(others), len(more), name.replace('"', ''), "\n".join(hdr)))
(src / "assets.c").write_text('/* generated by tools/mkassets.py */\n#include "assets.h"\n#include "hw.h"\n#ifdef SIM\n#define HI\n#else\n'
                              '#define HI __attribute__((section(".hirodata")))\n#endif\n' + "\n".join(out) + "\n")
for file, whose, size, signs in ("radioart.h", "radio's program", 12, "r_star r_list r_globe r_cross"), ("nameart.h", "page of letters", 16, "n_delete n_shift n_next n_caps n_space"):
    px = {nm: [(p + 42) // 85 for p in drawn(size, globals()[nm]).tobytes()] for nm in signs.split()}
    (src / file).write_text(f"/* generated by tools/mkassets.py: signs of the {whose}, {size} x {size} pixels in four shades, four to a byte */\n" + "".join(
        "static const uint8_t %s[%d] = { %s };\n" % (nm, size * size // 4, ", ".join(str(sum(v << 6 - 2 * k for k, v in enumerate(p[i:i + 4]))) for i in range(0, size * size, 4)))
        for nm, p in px.items()))
(ROOT / "os/host/assets_raw.h").write_text('/* generated by tools/mkassets.py: every glyph and icon, unpacked, one hex digit a pixel */\n'
    "static const struct { const struct font *f; int n; const struct icon *i; const char *px; } raw[] = {\n"
    + "".join('\t{ &%s, %d, 0, "%s" },\n' % (name_, k, "".join("%x" % v for v in PICS[g[0]][2]) if g[0] >= 0 else "")
              for name_, gl, *_ in FONTS for k, g in enumerate(gl))
    + "".join('\t{ 0, 0, &%s, "%s" },\n' % (name_, "".join("%x" % v for v in PICS[n][2])) for name_, _, n in ICONS) + "};\n")
print("pictures", sum((len(p[2]) + 1) // 2 for p in PICS), "bytes, packed", len(data))
if "--sheet" in sys.argv:  # a look at the icons, enlarged
    sheet = Image.new("L", (8 * 132, (len(ICONS) + 7) // 8 * 132))
    for i, (_, im, _) in enumerate(ICONS):
        sheet.paste(im.resize((im.width * (120 // im.width),) * 2, 0), (i % 8 * 132 + 4, i // 8 * 132 + 4))
    sheet.save(sys.argv[sys.argv.index("--sheet") + 1])
