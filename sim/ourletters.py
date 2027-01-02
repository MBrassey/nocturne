"""The pictures of our own letters, as tools/mkassets.py has made them, unpacked with the tables that the player unpacks them with"""
import re
import struct
import unicodedata
from collections import namedtuple
from pathlib import Path

OS = Path(__file__).resolve().parent.parent / "os"
SOURCE, HEADER, MAKER = ((OS / name).read_text() for name in ("src/assets.c", "src/assets.h", "../tools/mkassets.py"))
STATES, LISTS, PARTS, SCRIPTS = ([[int(n) for n in row.split(",")] for row in re.search(name + r"\[.*?= \{\{(.*?)\}\};", SOURCE)[1].split("},{")]
                                 for name in ("art_states", "art_lists", "art_parts", "scripts"))
LARGE, ABOVE, *SHADES = (int(re.search(name + r" = (\w+)", HEADER)[1], 0) for name in ("ART_LARGE", "ART_ABOVE", "ART_SHADES", "ART_GLOW"))
ART = (OS / "art/letters.art").read_bytes()
LETTER = 64  # bytes of each in ART, a small and a bold one in turn; then those of the typeface for Books
MORE = re.search(r'^MORE = "(.*)"', MAKER, re.M)[1]
MARKS = [chr(int(x, 16)) for x in re.findall(r"\((0x3\w\w), ", re.search(r"^MARKS = \[.*?\]", MAKER, re.M | re.S)[0])]
GREEK = [sum(n for _, n in SCRIPTS[:i]) for i in range(3)]  # where the Greek ones and both pieces of the Cyrillic ones begin: a typeface for Books has these, too
SIGNS = [*map(chr, range(0xa1, 0xc0))]
BASE = 12, 13  # so many rows of a line are above the one that the letters stand on
Letter = namedtuple("Letter", "x y advance rows")  # from the top of the line; rows of shades, 0 to 15


def unpacked(packed, w, h):
    """A picture's shades, and how many bytes of it were read. None for the shades: it has one that there is not. The last byte of packed is
    what lies behind the picture, as far as a damaged one may go."""
    large = w >= LARGE
    if large:  # its empty edges are left out
        side, end, packed = packed[0] >> 4, packed[0] & 15, packed[1:]
        w, h = w - 2 * side, h - 2 * end
    packed += packed[-1:] * w * h
    bits, all_, at, row, shades = int.from_bytes(packed, "big"), 1 << 24, 24, [ABOVE] * w, []
    long = 8 * len(packed)
    now = bits >> long - 24
    for _ in range(h):  # as rows() of gfx.c
        state = 0
        for x, up in enumerate(row):
            part, step, n = PARTS[LISTS[up][state] >> 4 * large & 15], all_ >> 8, 0
            while n < len(part) and now >= step * part[n]:
                now -= step * part[n]
                n += 1
            if n == len(part):
                return None, at // 8
            all_, row[x] = step * part[n], (state := STATES[state][n])
            shades.append(SHADES[large] >> 4 * n & 15)
            if all_ < 1 << 24:
                all_, now, at = all_ << 8, now << 8 | bits >> long - 8 - at & 255, at + 8
    if large:
        rows = [[0] * side + shades[i:i + w] + [0] * side for i in range(0, w * h, w)]
        empty = [0] * (w + 2 * side) * end
        shades = [*empty, *sum(rows, []), *empty]
    return shades, at // 8 + 1 + large


def rows_of(shades, w):
    return [shades[i:i + w] for i in range(0, len(shades), w or 1)]


def in_system(bold):
    """{letter or mark: Letter} of a font in the system"""
    raw = re.findall(r"\{ &f_%s, \d+, 0, \"(\w*)\" \}" % ("bold" if bold else "body"), (OS / "host/assets_raw.h").read_text())
    places = re.search(r"f_%s_gl\[\] HI = \{\{(.*?)\}\};" % ("bold" if bold else "body"), SOURCE)[1].split("},{")
    names = [*map(chr, range(32, 127)), *MORE, *MARKS, *SIGNS]
    out = {}
    for c, px, place in zip(names, raw, places):
        _, w, _, x, y, advance = map(int, place.split(","))
        out[c] = Letter(x, y, advance, rows_of([int(v, 16) for v in px], w))
    return out


def record(n, plus=0):
    """number n of letters.art: a Letter, or None if there is none, or no soft picture (the Japanese syllables)"""
    b = ART[n * LETTER:][:LETTER]
    if not b[3]:
        return None
    w, h = (b[3] & 15) + plus, (b[3] >> 4) + plus
    return Letter((b[2] & 15) - 10, (b[2] >> 4) - 1, b[1], rows_of(unpacked(b[4:b[0] - 1], w, h)[0], w))


def in_file(bold):
    """{letter: Letter} of letters.art, without the Japanese syllables"""
    every = [chr(first + i) for first, n in SCRIPTS for i in range(n)]
    return {c: one for i, c in enumerate(every) if (one := record(2 * i + bold))}


Typeface = namedtuple("Typeface", "letters codes first end height base bold plus line")  # codes: of its last letters; first, end: its numbers in letters.art
HEADS = 48  # bytes of a file with such, before it says where its list of large letters is, and how many
READ = int(re.search(r"GLYPH_READ = (\d+)", HEADER)[1])


def book(size):
    """The typefaces of this size of Books: for text, for headings, and for long ones"""
    body = (OS / f"art/book{size}.art").read_bytes()
    out = []
    for i in range(3):
        gl, art, more, number, n, extra, height, base, bold, plus, line, _ = struct.unpack_from("<4H8B", body, 16 * i)
        codes = struct.unpack_from(f"<{extra}H", body, more)
        names, letters = [*map(chr, range(32, 127)), *MORE, *MARKS, *SIGNS, *map(chr, codes)], {}
        assert len(names) == n + extra and (not gl or n + extra == (art - gl) // 4), "the numbers in a head"
        for k, c in enumerate(names):
            b = struct.unpack_from("<I", body, gl + 4 * k)[0] if gl else READ
            if b & 8191 == READ:
                letters[c] = record(number - len(names) + k, plus)
                continue
            w, h, at = (b >> 13 & 15) + plus, (b >> 17 & 15) + plus, art + (b & 8191) / 2
            packed = body[int(at):int(at) + 64]
            px = unpacked(bytes.fromhex(packed.hex()[1:] + "0") if at % 1 else packed, w, h)[0]
            letters[c] = Letter((b >> 21 & 7 ^ 4) - 4, b >> 24 & 15, 0 if c in MARKS else (b >> 28) + plus, rows_of(px, w))
        letters.update({chr(first + k): record(number + at + k, plus) for (first, count), at in zip(SCRIPTS[:3], GREEK) for k in range(count)})
        first, end = number - len(names), number + sum(n for _, n in SCRIPTS[:3])
        out.append(Typeface({c: one for c, one in letters.items() if one}, codes, first, end, height, base, bold, plus, line))
    return out


def large_ones(size):
    """{letter: Letter} of the large ones that a chapter begins with; y: from the line that they stand on, downwards; advance: where the text beside begins"""
    body = (OS / f"art/book{size}.art").read_bytes()
    at, n = struct.unpack_from("<2H", body, HEADS)
    beside, out = {chr(c): to for c, to, _ in struct.iter_unpack("<H2B", body[at:at + 4 * n])}, {}
    for i in range(3):  # Latin, Greek and Cyrillic ones
        body = (OS / f"art/bookcap{size + 3 * i}.art").read_bytes()
        for c, at in struct.iter_unpack("<2H", body[2:2 + 4 * struct.unpack_from("<H", body)[0]]):
            assert (c >= 0x370) + (c >= 0x400) == i, f"{chr(c)} is in the wrong file"
            w, h, up, left = struct.unpack_from("<3Bb", body, at)
            out[chr(c)] = Letter(left, -up, beside.pop(chr(c)), rows_of(unpacked(body[at + 4:at + 260], w, h)[0], w))
    assert not beside, f"in the list, but not there: {beside}"
    return out


def name(c):
    return f"{c if not unicodedata.combining(c) else ''} U+{ord(c):04X} {unicodedata.name(c, '')}"
