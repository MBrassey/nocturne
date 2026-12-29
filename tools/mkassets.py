#!/usr/bin/env python3
"""Generate os/src/assets.{c,h}: anti-aliased fonts, icons and the boot logo (4-bit alpha).

The pictures are packed: every value is written with a Huffman code chosen by the values to its left and
above it (none, partly, solid). gfx.c unpacks them while drawing; "make -C os route-test" compares the
result with os/host/assets_raw.h.

Boot logo: put your own image at assets/logo.png (any size; transparent PNG works best, otherwise
its brightness is used) and rebuild. OS name: assets/name.txt.
"""
import heapq
import math
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/noto/NotoSans-%s.ttf"
SS = 8
out, hdr, ICONS, FONTS = [], [], [], []


PICS = []  # (width, height, values 0..15)


def add(im):  # gfx.c keeps one row of up to 64
    """Queues a picture for packing and returns its number."""
    PICS.append((im.width, im.height, [min(15, (p + 8) // 17) for p in im.convert("L").tobytes()]))
    return len(PICS) - 1


def coded(pic):
    w, _, px = pic
    kind = [0 if v == 0 else 2 if v == 15 else 1 for v in px]
    for i, v in enumerate(px):
        yield (kind[i - 1] * 3 if i % w else 0) + (kind[i - w] if i >= w else 0), v


def lengths(count, limit=7):
    """Huffman code lengths; rare values are counted higher until no code is longer than the limit."""
    count = [c or 1 for c in count]
    while True:
        heap = [(c, v, (v,)) for v, c in enumerate(count)]
        heapq.heapify(heap)
        n = [0] * 16
        while len(heap) > 1:
            a, b = heapq.heappop(heap), heapq.heappop(heap)
            for v in a[2] + b[2]:
                n[v] += 1
            heapq.heappush(heap, (a[0] + b[0], a[1], a[2] + b[2]))
        if max(n) <= limit:
            return n
        count = [(c + 1) // 2 for c in count]


def pack():
    """Returns the packed bytes, where each picture starts, and the code lengths."""
    count = [[0] * 16 for _ in range(9)]
    for pic in PICS:
        for c, v in coded(pic):
            count[c][v] += 1
    lens, code = [lengths(c) for c in count], []
    for n in lens:
        at, codes = 0, {}
        for v in sorted(range(16), key=lambda v: (n[v], v)):
            codes[v] = format(at >> (7 - n[v]), f"0{n[v]}b")
            at += 128 >> n[v]
        code.append(codes)
    data, start = b"", []
    for pic in PICS:
        start.append(len(data))
        bits = "".join(code[c][v] for c, v in coded(pic))
        bits += "0" * (-len(bits) % 8)
        data += int("1" + bits, 2).to_bytes(len(bits) // 8 + 1, "big")[1:]
    return data, start, lens


def font(name, style, size, chars):
    f = ImageFont.truetype(FONT % style, size)
    top = f.getbbox("Ål")[1]
    gl = []
    for c in chars:
        x0, y0, x1, y1 = f.getbbox(chr(c))
        w, h = max(0, x1 - x0), max(0, y1 - y0)
        n = -1
        if w and h:
            im = Image.new("L", (w, h))
            ImageDraw.Draw(im).text((-x0, -y0), chr(c), font=f, fill=255)
            n = add(im)
        else:
            w = h = 0
        adv = round(f.getlength(chr(c)))
        assert w < 16 and h < 16 and -4 <= x0 < 4 and 0 <= y0 - top < 16 and 0 <= adv < 16, chr(c)
        gl.append((n, w, h, x0, y0 - top, adv))
    height = f.getbbox("g")[3] - top + 1
    FONTS.append((name, gl, height))
    hdr.append(f"extern const struct font {name};")


def icon(name, size, fn):
    im = Image.new("L", (size * SS, size * SS))
    fn(ImageDraw.Draw(im), size * SS / 24)
    im = im.resize((size, size), Image.LANCZOS)
    if size > 12:  # the neon glow of the artwork
        im = ImageChops.lighter(im, im.filter(ImageFilter.GaussianBlur(size / 13)).point(lambda p: int(p * .62)))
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


def i_bt(d, k):  # the Bluetooth sign
    line(d, k, 2.1, 6, 7, 18, 17, 12, 22, 12, 2, 18, 7, 6, 17)


def i_now(d, k):  # play, in a circle
    ring(d, k, 12, 12, 10.6, 1.9)
    d.polygon(S(k, 9, 6.8, 17.8, 12, 9, 17.2), fill=255)


def i_mic(d, k):
    d.rounded_rectangle(S(k, 8.7, 2, 15.3, 14.2), 3.3 * k, fill=255)
    for y in (5.6, 8.2, 10.8):
        d.rectangle(S(k, 10.8, y - .45, 13.2, y + .45), fill=0)
    ring(d, k, 12, 11, 7.6, 1.6, 12, 168); line(d, k, 1.5, 12, 18.6, 12, 20); dot(d, k, 12, 21.8, 1.3)


def i_theme(d, k):  # a palette
    dot(d, k, 11.5, 12, 10.2); dot(d, k, 17.6, 18.6, 4.4, 0); dot(d, k, 13.6, 17, 2.2, 0)
    for x, y in ((6, 13.5), (8.2, 7.6), (14, 6), (18.4, 10.4)):
        dot(d, k, x, y, 1.7, 0)


def i_gear(d, k):  # a cogwheel
    cog(d, k, 8, 11.4, 8.3, 3.7)


def i_power(d, k):
    ring(d, k, 12, 13, 9.4, 2.1, -55, 235); line(d, k, 2.1, 12, 2.2, 12, 12)


def i_folder(d, k):  # a folder with a note on it
    d.rounded_rectangle(S(k, 1.5, 3.5, 11, 12), 2 * k, fill=255)
    d.rounded_rectangle(S(k, 1.5, 6, 22.5, 21), 2.4 * k, fill=255)
    d.rounded_rectangle(S(k, 3.1, 7.6, 20.9, 19.4), 1.2 * k, fill=0)
    d.polygon(S(k, *[v for a in range(0, 360, 10) for v in turned(10.4, 16.2, 2.4, 1.8, a)]), fill=255)
    line(d, k, 1.2, 12.3, 15.9, 12.3, 9.8); line(d, k, 1.8, 12.5, 10, 15.2, 11.6)


# small ones, for rows and the status line
def s_note(d, k):
    dot(d, k, 7.5, 18.5, 4.3); line(d, k, 2.6, 10.6, 18, 10.6, 3); line(d, k, 3.4, 11, 3.6, 18, 8)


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


def s_screen(d, k):  # a dark display
    d.rounded_rectangle(S(k, 1, 3, 23, 18), 3 * k, fill=255); d.rounded_rectangle(S(k, 3.4, 5.4, 20.6, 15.6), 1.4 * k, fill=0)
    line(d, k, 2.4, 7, 21.4, 17, 21.4)


def s_power(d, k):
    ring(d, k, 12, 13, 9, 2.6, -48, 228); line(d, k, 2.6, 12, 2.4, 12, 12)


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


def default_logo():
    """Crescent built from equalizer bars."""
    n = 56
    im = Image.new("L", (n * SS, n * SS)); d = ImageDraw.Draw(im); k = SS
    d.ellipse(S(k, 2, 2, 54, 54), fill=255); d.ellipse(S(k, 19, -5, 64, 40), fill=0)
    for x, t in ((27, 25), (33, 15), (39, 20), (45, 11)):
        d.rounded_rectangle(S(k, x, t, x + 3.4, 62 - t if t > 20 else 35), 1.7 * k, fill=255)
    return im.resize((n, n), Image.LANCZOS)


def logo():
    p = ROOT / "assets/logo.png"
    if p.exists():
        im = Image.open(p)
        im = im.getchannel("A") if "A" in im.getbands() and im.getchannel("A").getextrema()[0] < 255 else im.convert("L")
        im.thumbnail((48, 32), Image.LANCZOS)
        print("boot logo: assets/logo.png", im.size)
    else:
        im = default_logo()
    ICONS.append(("logo", im, add(im)))
    hdr.append("extern const struct icon logo;")


np = ROOT / "assets/name.txt"
name = np.read_text().strip()[:14] if np.exists() else "Nocturne"
font("f_body", "Medium", 12, list(range(32, 127)) + list(range(0xa0, 0x100)) + [0x2026])
font("f_bold", "Bold", 15, list(range(32, 127)) + [0x2026])
for nm, size in (("music", 32), ("bt", 32), ("folder", 32), ("now", 26), ("mic", 24), ("theme", 24), ("gear", 24), ("power", 24)):
    icon("i_" + nm, size, globals()["i_" + nm])
for nm in "note folder check pause play prev next vol order shuffle once repeat repeat1 bt find moon screen power sun bolt card info usb back".split():
    icon("s_" + nm, 12, globals()["s_" + nm])
logo()
data, start, lens = pack()
for name_, gl, height in FONTS:
    base = min(start[g[0]] for g in gl if g[0] >= 0)
    rows = ",".join("{%d,%d,%d,%d,%d,%d}" % (start[g[0]] - base if g[0] >= 0 else 0, *g[1:]) for g in gl)
    assert all(start[g[0]] - base < 8192 for g in gl if g[0] >= 0)
    out.append(f"static const struct glyph {name_}_gl[] HI = {{{rows}}};")
    out.append(f"const struct font {name_} HI = {{{name_}_gl, {base}, {len(gl)}, {height}}};")
for name_, im, n in ICONS:
    out.append(f"const struct icon {name_} HI = {{{start[n]}, {im.width}, {im.height}}};")
out.append("const uint8_t art_len[9][8] HI = {%s};" % ",".join("{%s}" % ",".join(str(n[i] | n[i + 1] << 4) for i in range(0, 16, 2)) for n in lens))
out.append("const uint8_t art_bits[] HI = {%s};" % ",".join(map(str, data + bytes(4))))  # the reader looks ahead
src = ROOT / "os/src"
(src / "assets.h").write_text("""/* generated by tools/mkassets.py */
#ifndef ASSETS_H
#define ASSETS_H
#include <stdint.h>
/* off: start of the picture in art_bits, for a glyph counted from the font's base */
struct glyph { unsigned off : 13, w : 4, h : 4; signed xo : 3; unsigned yo : 4, adv : 4; };
struct font { const struct glyph *gl; uint16_t base; uint8_t n, height; };
struct icon { uint16_t off; uint8_t w, h; };
extern const uint8_t art_len[9][8]; /* code lengths of the 16 values, for each kind of surroundings */
extern const uint8_t art_bits[];
#define OS_NAME "%s"
%s
#endif
""" % (name.replace('"', ''), "\n".join(hdr)))
(src / "assets.c").write_text('/* generated by tools/mkassets.py */\n#include "assets.h"\n#ifdef SIM\n#define HI\n#else\n'
                              '#define HI __attribute__((section(".hirodata")))\n#endif\n' + "\n".join(out) + "\n")
(ROOT / "os/host/assets_raw.h").write_text('/* generated by tools/mkassets.py: every glyph and icon, unpacked, one hex digit a pixel */\n'
    "static const struct { const struct font *f; int n; const struct icon *i; const char *px; } raw[] = {\n"
    + "".join('\t{ &%s, %d, 0, "%s" },\n' % (name_, k, "".join("%x" % v for v in PICS[g[0]][2]) if g[0] >= 0 else "")
              for name_, gl, _ in FONTS for k, g in enumerate(gl))
    + "".join('\t{ 0, 0, &%s, "%s" },\n' % (name_, "".join("%x" % v for v in PICS[n][2])) for name_, _, n in ICONS) + "};\n")
print("pictures", sum((len(p[2]) + 1) // 2 for p in PICS), "bytes, packed", len(data))
if "--sheet" in sys.argv:  # a look at the icons, enlarged
    sheet = Image.new("L", (8 * 132, 4 * 132))
    for i, (_, im, _) in enumerate(ICONS[:-1]):
        sheet.paste(im.resize((im.width * (120 // im.width),) * 2, 0), (i % 8 * 132 + 4, i // 8 * 132 + 4))
    sheet.save(sys.argv[sys.argv.index("--sheet") + 1])
