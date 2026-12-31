#!/usr/bin/env python3
"""Generate os/src/assets.{c,h}: anti-aliased fonts and icons (4-bit alpha).

The pictures are packed: each of them is one long number. All that are possible are parted among the shades of the first pixel, as
large a part for each as it is likely, and the part that the number lies in is parted among those of the next pixel, and so on. So a
shade that was to be expected costs next to nothing. What is likely follows from the pixels to the left and above: each leaves one of
16 states, and a table says which of 16 lists of parts belongs to these two. Lists and table are worked out from the pictures. gfx.c
unpacks them while drawing; "make -C os route-test" compares the result with os/host/assets_raw.h.

Letters with accents are not kept as pictures: glyphs.c puts them together from the letter and its marks, by a
table that is made here from what Python knows of Unicode.

OS name: assets/name.txt.
"""
import math
import sys
import unicodedata
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/noto/NotoSans-%s.ttf"
SS = 8
out, hdr, ICONS, FONTS = [], [], [], []


PICS = []  # (width, height, shades 0..15)
LARGE = 18  # from this width on a picture is a large one
SHADES = (0, 15, 3, 12, 9, 6), (0, 15, 2, 12, 9, 6, 4)  # of a small and of a large one, the most frequent first
LISTS = 16
# The state that a pixel leaves: by that of the one to its left (a word for each; 0 at the beginning of a row) and the number of its shade.
# The best of some millions that were tried. Any other would do, too: the pictures stay the same and only need more room.
STATES = "09f42e8 84ceda3 8b3f302 82c4ee3 5b81365 09c4ef3 09c4ee3 5b571a3 09c47ed 0b51c64 84cbea3 5b81365 04c4ee3 82ced3c 84c7da3 8467e1d".split()
ABOVE = 10  # what stands above the first row


def add(im):  # gfx.c keeps one row of up to 64
    """Queues a picture for packing and returns its number. It gets only some of the 16 shades: that changes no pixel by more than
    1/15, which nobody sees, and it packs much better. The soft glow of the large icons would suffer: they have shades of their own."""
    shades = sorted(SHADES[im.width >= LARGE])
    PICS.append((im.width, im.height, [min(shades, key=lambda s: abs(s - (p + 8) // 17)) for p in im.convert("L").tobytes()]))
    return len(PICS) - 1


def inside(pic):
    """A large picture without its empty edges: how much that is at each side, how much above and below, and what is left."""
    w, h, px = pic
    if w < LARGE:
        return 0, 0, pic
    rows, columns = [y for y in range(h) if any(px[y * w:(y + 1) * w])], [x for x in range(w) if any(px[x::w])]
    side, end = min(columns[0], w - 1 - columns[-1], 15), min(rows[0], h - 1 - rows[-1], 15)
    return side, end, (w - 2 * side, h - 2 * end, [v for y in range(end, h - end) for v in px[y * w + side:(y + 1) * w - side]])


def coded(pic):
    """The number of each shade, and its place in the table of lists. The second half of that is for large pictures."""
    large = pic[0] >= LARGE
    w, _, px = inside(pic)[2]
    above = [ABOVE] * w
    for i in range(0, len(px), w):
        state = 0
        for x, v in enumerate(px[i:i + w]):
            v = SHADES[large].index(v)
            yield large, above[x], state, v
            above[x] = state = int(STATES[state][v], 16)


def parts(count):
    """Whole numbers with the sum of 256, so that these shades cost the least."""
    all_ = sum(count)
    n = [max(256 * c // all_, 1) if c else 0 for c in count]
    while sum(n) != 256:
        more = 1 if sum(n) < 256 else -1
        n[min((i for i, c in enumerate(count) if c and n[i] + more), key=lambda i: count[i] * math.log2(n[i] / (n[i] + more)))] += more
    return n


def cost(count, part):
    return sum(c * (8 - math.log2(p) if p else math.inf) for c, p in zip(count, part) if c)


def pack():
    """Finds the lists. Returns them, which one serves each place in the table, and what packs a picture into a string of bits that others
    follow."""
    seen = {}
    for pic in PICS:
        for *place, v in coded(pic):
            seen.setdefault(tuple(place), [0] * len(STATES[0]))[v] += 1
    seen = dict(sorted(seen.items()))

    def best(place):
        return min(range(len(lists)), key=lambda n: cost(seen[place], lists[n]))

    def together(places):
        return parts([sum(c) for c in zip(*(seen[p] for p in places))])
    lists = [together(seen)]
    while len(lists) < LISTS:  # the place that fares worst with them gets the next one for itself
        lists.append(parts(max(seen.values(), key=lambda c: min(cost(c, n) for n in lists) - cost(c, parts(c)))))
    before = math.inf
    while (now := sum(cost(c, lists[best(place)]) for place, c in seen.items())) < before:
        use, before = {place: best(place) for place in seen}, now
        lists = [together([p for p in use if use[p] == n]) if n in use.values() else lists[n] for n in range(LISTS)]

    def packed(pic, rest):
        low, size, bits = 0, 1 << 24, 24
        for *place, v in coded(pic):
            part = lists[use[tuple(place)]]
            low += (size >> 8) * sum(part[:v])
            size = (size >> 8) * part[v]
            if size < 1 << 24:
                low, size, bits = low << 8, size << 8, bits + 8
        for n in range(0, bits + 1, 4):  # the shortest beginning that is right with what follows
            open_ = bits - n
            tail = int(rest[:open_].ljust(open_, "0") or "0", 2)
            head = -(tail - low >> open_)
            if (head << open_) + tail < low + size:
                break
        side, end, _ = inside(pic)
        return (f"{side:04b}{end:04b}" if pic[0] >= LARGE else "") + (f"{head:0{n}b}" if n else "") + rest
    assert max(map(max, lists)) < 256
    return lists, use, packed


def octets(bits):
    return bytes(int(bits[i:i + 8].ljust(8, "0"), 2) for i in range(0, len(bits), 8))


# The marks, each with a letter to cut it from. Up to 030c they stand above their letter. glyphs.c has the same order.
MARKS = [(0x300, "è"), (0x301, "é"), (0x302, "ô"), (0x303, "õ"), (0x304, "ō"), (0x306, "ă"), (0x307, "ė"), (0x308, "ö"), (0x309, "ỏ"),
         (0x30a, "ů"), (0x30b, "ő"), (0x30c, "ě"), (0x31b, "ơ"), (0x323, "ọ"), (0x326, "ș"), (0x327, "ç"), (0x328, "ę")]
# Letters that are not another one with a mark, capital and small in turn, and three more
MORE = "ÆæØøŒœŁłĐđÞþÐðßı…"
assert 127 + len(MORE) + len(MARKS) == 0xa1  # so that the signs that follow are at their place: a glyph's number is its code - 32


def font(name, style, size, signs):
    """The glyphs: ASCII, MORE, MARKS, and the signs, from 0xa1 on."""
    f = ImageFont.truetype(FONT % style, size)
    top = f.getbbox("Ål")[1]
    gl, seen = [], {}

    def picture(c):
        x0, y0, x1, y1 = f.getbbox(c)
        im = Image.new("L", (32, 32))
        ImageDraw.Draw(im).text((8, 8 - top), c, font=f, fill=255)
        return im, (x0 + 8, y0 - top + 8, x1 + 8, y1 - top + 8)

    def glyph(im, box, middle, adv):
        n, w, h, x, y = -1, box[2] - box[0], box[3] - box[1], box[0] - 8 - middle, box[1] - 8
        if w > 0 and h > 0:
            key = im.crop(box).tobytes() + bytes([w])
            n = seen[key] = seen.get(key) or add(im.crop(box))
        else:
            w = h = x = y = 0
        assert w < 16 and h < 16 and -4 <= x < 4 and 0 <= y < 16 and 0 <= adv < 16
        gl.append((n, w, h, x, y, adv))

    for c in [chr(c) for c in range(32, 127)] + list(MORE):
        glyph(*picture(c), 0, round(f.getlength(c)))
    for _, c in MARKS:  # where the letter with it is darker than the one without. Placed from the letter's middle, the horn from its end
        bare = unicodedata.normalize("NFD", c)[0]
        im = picture(c)[0]
        im.paste(0, mask=ImageChops.subtract(im, picture(bare)[0]).point(lambda p: 255 * (p < 24)))
        adv = round(f.getlength(bare))
        glyph(im, im.getbbox(), adv if c == "ơ" else (adv - 1) // 2, 0)
    for c in signs:
        glyph(*picture(c), 0, round(f.getlength(c)))
    height = f.getbbox("g")[3] - top + 1
    FONTS.append((name, gl, height))
    hdr.append(f"extern const struct font {name};")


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
    ICONS.append((name, im, add(im)))
    hdr.append(f"extern const struct icon {name};")


def button(name, w, h, fn):
    """The sign on a button: so small that its strokes have to lie on whole pixels. Those are its units."""
    im = Image.new("L", (w * SS, h * SS))
    fn(ImageDraw.Draw(im), SS)
    im = im.resize((w, h), Image.BOX)
    ICONS.append((name, im, add(im)))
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


def moon(d, k, x, y, r, dx=.45, dy=-.35):
    dot(d, k, x, y, r); dot(d, k, x + r * dx, y + r * dy, r * .86, 0)


def spark(d, k, x, y, r):
    q = r * .26
    d.polygon(S(k, x, y - r, x + q, y - q, x + r, y, x + q, y + q, x, y + r, x - q, y + q, x - r, y, x - q, y - q), fill=255)


def turned(x, y, a, b, deg, tilt=-.35):
    """A point of a tilted ellipse: the head of a note."""
    p, q = a * math.cos(math.radians(deg)), b * math.sin(math.radians(deg))
    return x + p * math.cos(tilt) - q * math.sin(tilt), y + p * math.sin(tilt) + q * math.cos(tilt)


def cog(d, k, n, outer, inner, hole):
    step, p = 2 * math.pi / n, []
    for i in range(n):
        for r, off in ((inner, -.31), (outer, -.19), (outer, .19), (inner, .31)):
            a = i * step + off * step
            p += [12 + r * math.cos(a), 12 + r * math.sin(a)]
    d.polygon(S(k, *p), fill=255); dot(d, k, 12, 12, inner); dot(d, k, 12, 12, hole, 0)


def i_music(d, k):  # two notes under one beam
    for x, y in ((6.6, 18.6), (17.6, 16.4)):
        d.polygon(S(k, *[v for a in range(0, 360, 10) for v in turned(x, y, 3.9, 2.9, a)]), fill=255)
    line(d, k, 1.8, 9.5, 18, 9.5, 5.4); line(d, k, 1.8, 20.5, 15.8, 20.5, 3.2)
    d.polygon(S(k, 8.6, 4.6, 21.4, 2, 21.4, 6.8, 8.6, 9.4), fill=255)


i_notes = i_music  # the same, large


def i_bt(d, k):  # the Bluetooth sign
    line(d, k, 2.1, 6, 7, 18, 17, 12, 22, 12, 2, 18, 7, 6, 17)


def i_now(d, k):  # play, in a circle
    ring(d, k, 12, 12, 10.6, 1.9)
    d.polygon(S(k, 9, 6.8, 17.8, 12, 9, 17.2), fill=255)


def i_mic(d, k):  # the one that memos.c draws on its disc, in any size
    d.rounded_rectangle(S(k, 8.4, 2, 15.6, 14.7), 3.6 * k, fill=255)
    ring(d, k, 12, 10.4, 7.8, 1.8, 0, 180); line(d, k, 1.8, 12, 17.6, 12, 21)
    d.rounded_rectangle(S(k, 7.6, 20.2, 16.4, 22), .9 * k, fill=255)


def i_radio(d, k):  # a portable radio: aerial, loudspeaker, dial, two knobs
    line(d, k, 1.8, 6.5, 8.5, 18.5, 2.4)
    d.rounded_rectangle(S(k, 1.4, 7.8, 22.6, 21.6), 2.8 * k, fill=255)
    dot(d, k, 8.2, 14.7, 4.6, 0); dot(d, k, 8.2, 14.7, 2.3)
    d.rectangle(S(k, 14.6, 11, 20.2, 13), fill=0)
    for x in (15.7, 19.1):
        dot(d, k, x, 17.4, 1.3, 0)


def i_gear(d, k):  # a cogwheel
    cog(d, k, 8, 11.4, 8.3, 3.7)


def i_power(d, k):
    ring(d, k, 12, 13, 9.4, 2.1, -55, 235); line(d, k, 2.1, 12, 2.2, 12, 12)


def i_folder(d, k):  # an empty folder: the small sign of what is in it is drawn on it
    d.rounded_rectangle(S(k, 1.5, 3.5, 11, 12), 2 * k, fill=255)
    d.rounded_rectangle(S(k, 1.5, 6, 22.5, 21), 2.4 * k, fill=255)
    d.rounded_rectangle(S(k, 3.1, 7.6, 20.9, 19.4), 1.2 * k, fill=0)


def i_more(d, k):  # four tiles
    for x in (3, 13):
        for y in (3, 13):
            d.rounded_rectangle(S(k, x, y, x + 8, y + 8), 2.4 * k, fill=255)


def i_photo(d, k):  # a picture with the moon over two hills
    d.rounded_rectangle(S(k, 1.5, 3.5, 22.5, 20.5), 3 * k, outline=255, width=round(1.8 * k))
    dot(d, k, 16.2, 9, 2.2)
    d.polygon(S(k, 4, 18, 9.6, 9.6, 13, 14.4, 15, 12.2, 20, 18), fill=255)


def i_video(d, k):  # a camera with the sign for playing on it
    s_video(d, k); d.polygon(S(k, 6.5, 8.8, 11.6, 12, 6.5, 15.2), fill=0)


def i_book(d, k):  # an open book, with lines on its pages
    for m in (-1, 1):
        d.polygon(S(k, 12, 6.2, 12 + 5 * m, 3.8, 12 + 10.6 * m, 4.6, 12 + 10.6 * m, 18.6, 12 + 5 * m, 17.8, 12, 20.2), fill=255)
    for m in (-1, 1):
        d.polygon(S(k, 12 + .8 * m, 7.5, 12 + 5 * m, 5.5, 12 + 9 * m, 6.1, 12 + 9 * m, 16.9, 12 + 5 * m, 16.2, 12 + .8 * m, 18.2), fill=0)
        for y in (9, 12.4):
            line(d, k, 1.2, 12 + 3.4 * m, y + .5, 12 + 6.6 * m, y)


def i_clock(d, k):
    ring(d, k, 12, 12, 10.6, 1.9); line(d, k, 1.9, 12, 6.6, 12, 12, 15.6, 14.1)
    for x, y in ((12, 3.9), (12, 20.1), (3.9, 12), (20.1, 12)):
        dot(d, k, x, y, .95)


def i_tone(d, k):  # three sliders
    for x, y in ((4.4, 15.6), (12, 7.4), (19.6, 13)):
        line(d, k, 2, x, 2.2, x, 21.8); dot(d, k, x, y, 4.7, 0); dot(d, k, x, y, 3.3)


def person(d, k, x, y, r, w):
    dot(d, k, x, y, r); d.pieslice(S(k, x - w, y + 1.3 * r, x + w, y + 1.3 * r + 2 * w), 180, 360, fill=255)


def i_find(d, k):  # a magnifying glass over a note
    ring(d, k, 10.4, 10.4, 9, 1.8); line(d, k, 2.9, 17.3, 17.3, 22, 22)
    d.rectangle(S(k, 10.4, 5.4, 11.7, 13), fill=255); d.rectangle(S(k, 10.4, 5.4, 14.2, 7.4), fill=255); dot(d, k, 9.6, 13, 2.1)


def i_steps(d, k):  # the prints of two shoes
    for x, y in ((6.6, 13), (17.2, 8.4)):
        d.ellipse(S(k, x - 3.4, y - 7, x + 3.4, y + 3.8), fill=255); d.rounded_rectangle(S(k, x - 2.5, y + 5.2, x + 2.5, y + 9.6), 2 * k, fill=255)


def i_sound(d, k):  # a loudspeaker
    d.polygon(S(k, 1.6, 8.6, 5.6, 8.6, 11.6, 3.4, 11.6, 20.6, 5.6, 15.4, 1.6, 15.4), fill=255)
    ring(d, k, 10.6, 12, 6.2, 2, -46, 46); ring(d, k, 10.6, 12, 10.8, 2, -46, 46)


def frame(d, k, x0, y0, x1, y1):
    d.rounded_rectangle(S(k, x0, y0, x1, y1), 3 * k, fill=255); d.rounded_rectangle(S(k, x0 + 1.9, y0 + 1.9, x1 - 1.9, y1 - 1.9), 1.4 * k, fill=0)


def i_screen(d, k):  # a display that shows a sun
    frame(d, k, 1.2, 3, 22.8, 18.6); line(d, k, 2, 7.6, 21.6, 16.4, 21.6); dot(d, k, 12, 10.8, 2)
    for i in range(8):
        x, y = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
        line(d, k, 1.1, 12 + 3.4 * x, 10.8 + 3.4 * y, 12 + 4.3 * x, 10.8 + 4.3 * y)


def i_battery(d, k):
    frame(d, k, .8, 5.4, 20.6, 18.6); d.rounded_rectangle(S(k, 21.4, 9.4, 23.4, 14.6), 1 * k, fill=255)
    d.polygon(S(k, 12, 7.4, 6.4, 13, 10.2, 13, 9.2, 16.8, 14.9, 11, 11.1, 11), fill=255)


def i_phones(d, k):  # headphones
    ring(d, k, 12, 12.4, 10.2, 2.1, 180, 360)
    for x, cup in ((1.8, 1.2), (20.1, 16.4)):
        d.rectangle(S(k, x, 12.2, x + 2.1, 15), fill=255); d.rounded_rectangle(S(k, cup, 13, cup + 6.4, 21.8), 2.4 * k, fill=255)


def i_card(d, k):  # a memory card
    d.polygon(S(k, 4.6, 3.4, 6, 2, 14.6, 2, 20, 7.4, 20, 20.6, 18.6, 22, 6, 22, 4.6, 20.6), fill=255)
    for x in (7.4, 10.6, 13.8):
        d.rounded_rectangle(S(k, x, 4.6, x + 1.7, 9.2), .5 * k, fill=0)


def i_tools(d, k):  # a wrench
    line(d, k, 4.6, 5, 19, 14, 10); dot(d, k, 16.6, 7.4, 6.2)
    d.polygon(S(k, 16.2, 7.8, 17, 0, 24.5, 0, 24.5, 7), fill=0); dot(d, k, 17.6, 6.4, 2.6, 0); dot(d, k, 5, 19, 1.1, 0)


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


def s_moon(d, k):
    moon(d, k, 11, 13, 10)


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
    person(d, k, 12, 6.8, 5.2, 10)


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


np = ROOT / "assets/name.txt"
name = np.read_text().strip()[:14] if np.exists() else "Nocturne"
font("f_body", "Medium", 12, "".join(map(chr, range(0xa1, 0xc0))))
font("f_bold", "Bold", 15, "")
for nm, size in (("music", 32), ("notes", 46), ("bt", 46), ("folder", 32), ("now", 26), ("mic", 26), ("radio", 25), ("gear", 25), ("power", 28), ("more", 28)):
    icon("i_" + nm, size, globals()["i_" + nm])
for nm in "folder check pause play prev next vol order shuffle once repeat repeat1 bt find moon tone theme stereo screen power lock sun bolt card info usb back note photo video book mic clock list heart heart0 bin station speed part lyrics person disc steps undo player limit".split():
    icon("s_" + nm, 12, globals()["s_" + nm])
for nm, size in (("photo", 32), ("video", 32), ("book", 32), ("clock", 26), ("tone", 26), ("find", 26), ("steps", 26),
                 ("sound", 26), ("screen", 26), ("battery", 26), ("phones", 26), ("card", 26), ("tools", 26)):
    icon("i_" + nm, size, globals()["i_" + nm])
icon("i_usb", 28, s_usb)
icon("s_tag", 12, s_tag)
for nm, w, h in (("ring", 17, 17), ("back", 11, 10), ("pause", 9, 9), ("play", 9, 9), ("next", 9, 9), ("prev", 9, 9), ("menu", 9, 9), ("vol", 11, 5)):
    button("k_" + nm, w, h, globals()["k_" + nm])
lists, use, packed = pack()
start, bits = [], ""
for pic in reversed(PICS):
    bits = packed(pic, bits)
    start.insert(0, len(bits))
start = [(len(bits) - n) // 4 for n in start]
data = octets(bits)
for name_, gl, height in FONTS:
    base = min(start[g[0]] for g in gl if g[0] >= 0)
    rows = ",".join("{%d,%d,%d,%d,%d,%d}" % (start[g[0]] - base if g[0] >= 0 else 0, *g[1:]) for g in gl)
    assert all(start[g[0]] - base < 8192 for g in gl if g[0] >= 0)
    out.append(f"static const struct glyph {name_}_gl[] HI = {{{rows}}};")
    out.append(f"const struct font {name_} HI = {{{name_}_gl, {base}, {len(gl)}, {height}}};")
for name_, im, n in ICONS:
    out.append(f"const struct icon {name_} HI = {{{start[n]}, {im.width}, {im.height}}};")
out.append("const uint16_t capitals[][2] HI = {%s};" % ",".join("{%d,%d}" % (first, n) for first, _, n in CAPITALS))
out.append("const uint16_t accented[] HI = {%s};" % ",".join(map(str, accented())))
def table(rows):
    return "{%s}" % ",".join("{%s}" % ",".join(map(str, r)) for r in rows)


out.append("const uint8_t art_states[16][8] HI = %s;" % table([int(v, 16) for v in n] for n in STATES))
out.append("const uint8_t art_lists[16][16] HI = %s;" % table([use.get((0, up, left), 0) | use.get((1, up, left), 0) << 4 for left in range(16)] for up in range(16)))
out.append("const uint8_t art_parts[%d][8] HI = %s;" % (LISTS, table(lists)))
out.append("const uint8_t art_bits[] HI = {%s};" % ",".join(map(str, data + bytes(7))))  # the reader looks ahead
src = ROOT / "os/src"
(src / "assets.h").write_text("""/* generated by tools/mkassets.py */
#ifndef ASSETS_H
#define ASSETS_H
#include <stdint.h>
/* off: start of the picture in art_bits, in half bytes, for a glyph counted from the font's base */
struct glyph { unsigned off : 13, w : 4, h : 4; signed xo : 3; unsigned yo : 4, adv : 4; };
struct font { const struct glyph *gl; uint16_t base; uint8_t n, height; }; /* n glyphs, from the space on, see tools/mkassets.py */
struct icon { uint16_t off; uint8_t w, h; };
/* How they are packed: see tools/mkassets.py. Shades have numbers, and here are those of a small and of a large picture, half a byte each */
enum { ART_LARGE = %d /* from this width on */, ART_ABOVE = %d, ART_SHADES = %s, ART_GLOW = %s };
extern const uint8_t art_states[16][8]; /* the state after a pixel: by the one to its left, and its shade */
extern const uint8_t art_lists[16][16]; /* the list that counts: by the states above and to the left; for large ones in the upper half */
extern const uint8_t art_parts[%d][8];  /* the part of 256 that each shade has */
extern const uint8_t art_bits[];
enum { RANGES = 13, CLOSE = 7 };
extern const uint16_t capitals[RANGES][2]; /* letters with accents: the first, and how many; in all but the first CLOSE ranges every other one */
extern const uint16_t accented[];    /* each of them: letter | mark << 6 | mark << 11, see tools/mkassets.py */
#define OS_NAME "%s"
%s
#endif
""" % (LARGE, ABOVE, *("0x%x" % sum(v << 4 * i for i, v in enumerate(n)) for n in SHADES), LISTS, name.replace('"', ''), "\n".join(hdr)))
(src / "assets.c").write_text('/* generated by tools/mkassets.py */\n#include "assets.h"\n#include "hw.h"\n#ifdef SIM\n#define HI\n#else\n'
                              '#define HI __attribute__((section(".hirodata")))\n#endif\n' + "\n".join(out) + "\n")
(src / "radioart.h").write_text("/* generated by tools/mkassets.py: signs of the radio's program, 12 x 12 pixels in four shades, four to a byte */\n" + "".join(
    "static const uint8_t %s[36] = { %s };\n" % (nm, ", ".join(str(sum(v << 6 - 2 * k for k, v in enumerate(px[i:i + 4]))) for i in range(0, 144, 4)))
    for nm in ("r_star", "r_list", "r_globe", "r_cross") for px in [[(p + 42) // 85 for p in drawn(12, globals()[nm]).tobytes()]]))
(ROOT / "os/host/assets_raw.h").write_text('/* generated by tools/mkassets.py: every glyph and icon, unpacked, one hex digit a pixel */\n'
    "static const struct { const struct font *f; int n; const struct icon *i; const char *px; } raw[] = {\n"
    + "".join('\t{ &%s, %d, 0, "%s" },\n' % (name_, k, "".join("%x" % v for v in PICS[g[0]][2]) if g[0] >= 0 else "")
              for name_, gl, _ in FONTS for k, g in enumerate(gl))
    + "".join('\t{ 0, 0, &%s, "%s" },\n' % (name_, "".join("%x" % v for v in PICS[n][2])) for name_, _, n in ICONS) + "};\n")
print("pictures", sum((len(p[2]) + 1) // 2 for p in PICS), "bytes, packed", len(data))
if "--sheet" in sys.argv:  # a look at the icons, enlarged
    sheet = Image.new("L", (8 * 132, (len(ICONS) + 7) // 8 * 132))
    for i, (_, im, _) in enumerate(ICONS):
        sheet.paste(im.resize((im.width * (120 // im.width),) * 2, 0), (i % 8 * 132 + 4, i // 8 * 132 + 4))
    sheet.save(sys.argv[sys.argv.index("--sheet") + 1])
