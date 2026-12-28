#!/usr/bin/env python3
"""Generate os/src/assets.{c,h}: anti-aliased fonts, icons and the boot logo (4-bit alpha).

Boot logo: put your own image at assets/logo.png (any size; transparent PNG works best, otherwise
its brightness is used) and rebuild. OS name: assets/name.txt.
"""
import math
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/noto/NotoSans-%s.ttf"
SS = 8
out, hdr, ICONS = [], [], []


def pack(im):
    px = [min(15, (p + 8) // 17) for p in im.convert("L").tobytes()]
    if len(px) & 1:
        px.append(0)
    return bytes(px[i] | px[i + 1] << 4 for i in range(0, len(px), 2))


def arr(name, data):
    body = ",".join(str(b) for b in data)
    out.append(f"static const uint8_t {name}[] HI = {{{body}}};")


def font(name, style, size, chars):
    f = ImageFont.truetype(FONT % style, size)
    asc, desc = f.getmetrics()
    top = f.getbbox("Ål")[1]
    blob, gl = b"", []
    for c in chars:
        x0, y0, x1, y1 = f.getbbox(chr(c))
        w, h = max(0, x1 - x0), max(0, y1 - y0)
        off = len(blob)
        if w and h:
            im = Image.new("L", (w, h))
            ImageDraw.Draw(im).text((-x0, -y0), chr(c), font=f, fill=255)
            blob += pack(im)
        gl.append(f"{{{off},{w},{h},{x0},{y0 - top},{round(f.getlength(chr(c)))}}}")
    arr(name + "_bits", blob)
    out.append(f"static const struct glyph {name}_gl[] HI = {{{','.join(gl)}}};")
    height = f.getbbox("g")[3] - top + 1
    out.append(f"const struct font {name} HI = {{{name}_bits, {name}_gl, {len(gl)}, {height}}};")
    hdr.append(f"extern const struct font {name};")
    return len(blob) + 8 * len(gl)


def icon(name, size, fn):
    im = Image.new("L", (size * SS, size * SS))
    fn(ImageDraw.Draw(im), size * SS / 24)
    im = im.resize((size, size), Image.LANCZOS)
    if size > 12:  # the neon glow of the artwork
        im = ImageChops.lighter(im, im.filter(ImageFilter.GaussianBlur(size / 13)).point(lambda p: int(p * .62)))
    ICONS.append((name, im))
    arr(name + "_bits", pack(im))
    out.append(f"const struct icon {name} HI = {{{name}_bits, {size}, {size}}};")
    hdr.append(f"extern const struct icon {name};")


def S(k, *v):
    return [x * k for x in v]


# The Nocturne icon set, drawn on a 24 unit grid from the shapes of the startup picture: the eclipse,
# orbit rings with their dots, triangles, the waveform and the dotted axis. All strokes are round.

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


def i_music(d, k):  # the eclipse with the waveform through it
    ring(d, k, 12, 12, 10, 1.5, -62, 62); ring(d, k, 12, 12, 10, 1.5, 118, 242)
    bars(d, k, 1.5, 12, 1.2, 4, 8, 11, 6.5, 3, 1.2)


def i_bt(d, k):  # the rune between two orbits
    line(d, k, 1.7, 8, 8, 16, 16, 12, 20.5, 12, 3.5, 16, 8, 8, 16)
    ring(d, k, 12, 12, 10.6, 1.3, -38, 38); ring(d, k, 12, 12, 10.6, 1.3, 142, 218)


def i_now(d, k):  # triangle in orbit
    ring(d, k, 12, 12, 10, 1.6, -60, 240); dot(d, k, 12, 2.1, 1.9)
    d.polygon(S(k, 9, 7.2, 17.4, 12, 9, 16.8), fill=255)


def i_mic(d, k):
    d.rounded_rectangle(S(k, 8.7, 2, 15.3, 14.2), 3.3 * k, fill=255)
    for y in (5.6, 8.2, 10.8):
        d.rectangle(S(k, 10.8, y - .45, 13.2, y + .45), fill=0)
    ring(d, k, 12, 11, 7.6, 1.6, 12, 168); line(d, k, 1.5, 12, 18.6, 12, 20); dot(d, k, 12, 21.8, 1.3)


def i_theme(d, k):  # moon and star
    moon(d, k, 11, 13, 9.4); spark(d, k, 18, 6.5, 5.2); dot(d, k, 21.2, 14.5, 1.1)


def i_gear(d, k):  # sun with diamond rays
    ring(d, k, 12, 12, 6.6, 1.8); dot(d, k, 12, 12, 2.4)
    for i in range(8):
        a, r = i * math.pi / 4, 9.9
        x, y, q = 12 + r * math.cos(a), 12 + r * math.sin(a), 1.7 if i % 2 == 0 else 1.1
        d.polygon(S(k, x, y - q, x + q, y, x, y + q, x - q, y), fill=255)


def i_power(d, k):  # orbit cut by the axis
    ring(d, k, 12, 13, 9, 1.9, -52, 232); line(d, k, 1.9, 12, 4.4, 12, 12.4); dot(d, k, 12, 1.5, 1.2)


def i_folder(d, k):  # a crate with the moon on it
    d.rounded_rectangle(S(k, 1.5, 3.5, 11, 12), 2 * k, fill=255)
    d.rounded_rectangle(S(k, 1.5, 6, 22.5, 21), 3 * k, fill=255)
    d.rounded_rectangle(S(k, 3.1, 7.6, 20.9, 19.4), 1.8 * k, fill=0)
    moon(d, k, 12, 13.6, 4.4)


# small ones, for rows and the status line
def s_note(d, k):
    for x, h in ((2, 3), (6, 8), (10, 11), (14, 6), (18, 3)):  # on whole pixels
        d.rectangle(S(k, x, 12 - h, x + 2, 12 + h) if h != 11 else S(k, x, 0, x + 2, 24), fill=255)


def s_folder(d, k):
    d.rounded_rectangle(S(k, 1, 3, 12, 12), 2 * k, fill=255); d.rounded_rectangle(S(k, 1, 6, 23, 21), 3 * k, fill=255)
    dot(d, k, 12, 13.5, 4.6, 0); dot(d, k, 14.2, 11.9, 3.2)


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


def s_repeat(d, k):
    ring(d, k, 12, 12, 8.8, 2.4, -40, 262); d.polygon(S(k, 10, -.5, 18, 3.4, 11.5, 9), fill=255)


def s_bt(d, k):
    line(d, k, 2.3, 6, 7.5, 17.5, 16.5, 12, 21.5, 12, 2.5, 17.5, 7.5, 6, 16.5)


def s_find(d, k):
    ring(d, k, 10.5, 10.5, 8.5, 2.4); dot(d, k, 10.5, 10.5, 2.2); line(d, k, 2.8, 17, 17, 21.5, 21.5)


def s_moon(d, k):
    moon(d, k, 11, 13, 10)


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


def s_star(d, k):
    spark(d, k, 12, 12, 11.5)


def s_orbit(d, k):
    ring(d, k, 12, 12, 9.5, 2.2); dot(d, k, 12, 12, 3.6); dot(d, k, 18.8, 5.2, 3.2)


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
        im.thumbnail((96, 64), Image.LANCZOS)
        print("boot logo: assets/logo.png", im.size)
    else:
        im = default_logo()
    if im.width & 1:
        im = im.crop((0, 0, im.width + 1, im.height))
    arr("logo_bits", pack(im))
    out.append(f"const struct icon logo HI = {{logo_bits, {im.width}, {im.height}}};")
    hdr.append("extern const struct icon logo;")


np = ROOT / "assets/name.txt"
name = np.read_text().strip()[:14] if np.exists() else "Nocturne"
n = font("f_body", "Medium", 12, list(range(32, 127)) + list(range(0xa0, 0x100)))
n += font("f_bold", "Bold", 15, range(32, 127))
for nm, size in (("music", 32), ("bt", 32), ("folder", 32), ("now", 26), ("mic", 24), ("theme", 24), ("gear", 24), ("power", 24)):
    icon("i_" + nm, size, globals()["i_" + nm])
for nm in "note folder check pause play prev next vol shuffle repeat bt find moon sun bolt card star orbit usb back".split():
    icon("s_" + nm, 12, globals()["s_" + nm])
logo()
src = ROOT / "os/src"
(src / "assets.h").write_text("""/* generated by tools/mkassets.py */
#ifndef ASSETS_H
#define ASSETS_H
#include <stdint.h>
struct glyph { uint16_t off; uint8_t w, h; int8_t xo, yo; uint8_t adv; };
struct font { const uint8_t *bits; const struct glyph *gl; uint16_t n; uint8_t height; };
struct icon { const uint8_t *bits; uint8_t w, h; };
#define OS_NAME "%s"
%s
#endif
""" % (name.replace('"', ''), "\n".join(hdr)))
(src / "assets.c").write_text('/* generated by tools/mkassets.py */\n#include "assets.h"\n#ifdef SIM\n#define HI\n#else\n'
                              '#define HI __attribute__((section(".hirodata")))\n#endif\n' + "\n".join(out) + "\n")
print("fonts", n, "bytes")
if "--sheet" in sys.argv:  # a look at the icons, enlarged
    sheet = Image.new("L", (8 * 132, 4 * 132))
    for i, (_, im) in enumerate(ICONS):
        sheet.paste(im.resize((im.width * (120 // im.width),) * 2, 0), (i % 8 * 132 + 4, i // 8 * 132 + 4))
    sheet.save(sys.argv[sys.argv.index("--sheet") + 1])
