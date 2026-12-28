#!/usr/bin/env python3
"""Generate os/src/assets.{c,h}: anti-aliased fonts, icons and the boot logo (4-bit alpha).

Boot logo: put your own image at assets/logo.png (any size; transparent PNG works best, otherwise
its brightness is used) and rebuild. OS name: assets/name.txt.
"""
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/noto/NotoSans-%s.ttf"
SS = 8
out, hdr = [], []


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
    arr(name + "_bits", pack(im))
    out.append(f"const struct icon {name} HI = {{{name}_bits, {size}, {size}}};")
    hdr.append(f"extern const struct icon {name};")


def S(k, *v):
    return [x * k for x in v]


def note(d, k):
    d.ellipse(S(k, 3, 15, 10, 21), fill=255); d.ellipse(S(k, 13, 13, 20, 19), fill=255)
    d.rectangle(S(k, 8, 5, 10, 18), fill=255); d.rectangle(S(k, 18, 3, 20, 16), fill=255)
    d.polygon(S(k, 8, 5, 20, 2, 20, 7, 8, 10), fill=255)


def play(d, k):
    d.ellipse(S(k, 2, 2, 22, 22), fill=255); d.polygon(S(k, 9.5, 7, 17.5, 12, 9.5, 17), fill=0)


def mic(d, k):
    d.rounded_rectangle(S(k, 8.5, 2, 15.5, 14), 3.5 * k, fill=255)
    d.arc(S(k, 5, 5, 19, 18), 0, 180, fill=255, width=int(2 * k))
    d.rectangle(S(k, 11, 17, 13, 21), fill=255); d.rounded_rectangle(S(k, 7, 20, 17, 22), k, fill=255)


def palette(d, k):
    d.ellipse(S(k, 2, 3, 22, 21), fill=255); d.ellipse(S(k, 12, 14, 19, 22), fill=0)
    for x, y in ((6, 10), (10, 6.5), (15, 6.5), (18.5, 10.5)):
        d.ellipse(S(k, x - 1.7, y - 1.7, x + 1.7, y + 1.7), fill=0)


def gear(d, k):
    c = 12
    for i in range(8):
        a = i * math.pi / 4
        p = [(c + r * math.cos(a + s) , c + r * math.sin(a + s)) for r, s in ((7, -.33), (10.5, -.2), (10.5, .2), (7, .33))]
        d.polygon([(x * k, y * k) for x, y in p], fill=255)
    d.ellipse(S(k, 4.3, 4.3, 19.7, 19.7), fill=255); d.ellipse(S(k, 8.5, 8.5, 15.5, 15.5), fill=0)


def power(d, k):
    d.arc(S(k, 3, 4, 21, 22), -55, 235, fill=255, width=int(2.6 * k))
    d.rounded_rectangle(S(k, 10.6, 1.5, 13.4, 12), 1.3 * k, fill=255)


def folder(d, k):
    d.rounded_rectangle(S(k, 1, 4, 12, 12), 2 * k, fill=255); d.rounded_rectangle(S(k, 1, 7, 23, 21), 2.5 * k, fill=255)


def pause(d, k):
    d.rounded_rectangle(S(k, 5, 3, 10, 21), 1.5 * k, fill=255); d.rounded_rectangle(S(k, 14, 3, 19, 21), 1.5 * k, fill=255)


def tri(d, k):
    d.polygon(S(k, 6, 2, 21, 12, 6, 22), fill=255)


def check(d, k):
    d.line(S(k, 3, 13, 9, 19, 21, 5), fill=255, width=int(4 * k), joint="curve")


def speaker(d, k):
    d.polygon(S(k, 2, 8, 7, 8, 13, 3, 13, 21, 7, 16, 2, 16), fill=255)
    d.arc(S(k, 8, 6, 18, 18), -50, 50, fill=255, width=int(2.4 * k)); d.arc(S(k, 6, 2, 22, 22), -50, 50, fill=255, width=int(2.4 * k))


def shuffle(d, k):
    w = int(2.4 * k)
    d.line(S(k, 2, 6, 7, 6, 15, 18, 19, 18), fill=255, width=w, joint="curve")
    d.line(S(k, 2, 18, 7, 18, 15, 6, 19, 6), fill=255, width=w, joint="curve")
    for y in (6, 18):
        d.polygon(S(k, 18, y - 4, 23, y, 18, y + 4), fill=255)


def repeat(d, k):
    d.rounded_rectangle(S(k, 2, 6, 22, 19), 5 * k, outline=255, width=int(2.4 * k))
    d.polygon(S(k, 11, 1, 18, 7, 11, 13), fill=255)


def bluetooth(d, k):
    d.line(S(k, 6, 7.5, 17.5, 16.5, 12, 21.5, 12, 2.5, 17.5, 7.5, 6, 16.5), fill=255, width=int(2.3 * k), joint="curve")


def chevron(d, k):
    d.line(S(k, 8, 4, 16, 12, 8, 20), fill=255, width=int(3.2 * k), joint="curve")


def lens(d, k):
    d.ellipse(S(k, 3, 3, 17, 17), outline=255, width=int(2.8 * k))
    d.line(S(k, 15.5, 15.5, 21, 21), fill=255, width=int(3.4 * k))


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
for nm, fn in (("music", note), ("now", play), ("mic", mic), ("theme", palette), ("gear", gear), ("power", power), ("bt", bluetooth)):
    icon("i_" + nm, 24, fn)
for nm, fn in (("note", note), ("folder", folder), ("check", check), ("pause", pause), ("play", tri),
               ("vol", speaker), ("shuffle", shuffle), ("repeat", repeat), ("bt", bluetooth), ("more", chevron), ("find", lens)):
    icon("s_" + nm, 12, fn)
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
