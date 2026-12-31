#!/usr/bin/env python3
"""Makes os/boot/net_words.h, what the safety net says on the display (os/boot/net.c). It has to say it without the built-in storage, so
the words lie in the program itself, as pictures with four shades, and with them the colours of the nine themes. Needs Pillow.

mknet.py [STARTUP.PIC]    the startup picture that has the colours (os/src/startup.h)"""
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "os/boot/net_words.h"
W, H, THEMES = 128, 160, 9
ASKED, FAILED, PLUGGED, UNPLUGGED = 1, 2, 4, 8  # when a piece is there; neither of two: always
DIM, ACCENT, TEXT = range(3)
NUMBERS = 253, 254, 255  # of these in the startup picture

# (when, colour, the middle of the line, size, text)
LINES = ((0, ACCENT, 15, 19, "USB recovery"),
         (FAILED, DIM, 40, 16, "The start failed"), (FAILED, DIM, 58, 16, "3 times"),
         (PLUGGED, TEXT, 85, 19, "Ready for"), (PLUGGED, TEXT, 106, 19, "the computer"),
         (UNPLUGGED, TEXT, 85, 19, "Connect the"), (UNPLUGGED, TEXT, 106, 19, "USB cable"),
         (0, DIM, 133, 16, "Or hold Play"), (0, DIM, 151, 16, "to start"))
CABLE = (ASKED, ACCENT, 49)  # a drawing in the place of the lines after failed starts


def line(text, size):
    from PIL import Image, ImageDraw, ImageFont
    big = Image.new("L", (W * 4, 32 * 4), 0)
    font = ImageFont.truetype("/usr/share/fonts/noto/NotoSans-Medium.ttf", size * 4)
    wide = font.getlength(text) / 4
    assert wide <= W - 4, f"{text}: {wide:.0f} pixels"
    ImageDraw.Draw(big).text((W * 2, 16 * 4), text, 255, font, anchor="mm")
    return big.resize((W, 32), Image.LANCZOS)


def cable():
    """a computer, a cable and the player"""
    from PIL import Image, ImageDraw
    k = 8
    big = Image.new("L", (W * k, 32 * k), 0)
    d = ImageDraw.Draw(big)
    box = lambda x0, y0, x1, y1, r, ink: d.rounded_rectangle((x0 * k, y0 * k, x1 * k - 1, y1 * k - 1), r * k, ink)
    box(32, 3, 66, 25, 2, 255)
    box(34, 5, 64, 23, 1, 0)
    box(28, 27, 70, 29, 1, 255)
    for x0, y0, x1, y1 in ((70, 27, 78, 29), (76, 15, 78, 29), (76, 15, 84, 17)):
        box(x0, y0, x1, y1, 0, 255)
    box(84, 4, 100, 28, 3, 255)
    box(86, 7, 98, 16, 1, 0)
    d.ellipse([v * k for v in (89, 18.5, 95, 24.5)], 0)
    return big.resize((W, 32), Image.LANCZOS)


def pieces():
    """[(when, colour, x, y, picture)], each cut to what there is of it"""
    out = []
    for when, colour, middle, im in [(w, c, m, line(t, s)) for w, c, m, s, t in LINES] + [(*CABLE, cable())]:
        im = im.point(lambda v: (v * 3 + 127) // 255)
        x0, y0, x1, y1 = im.getbbox()
        x0, x1 = x0 & ~3, (x1 + 3) & ~3
        out.append((when, colour, x0, middle - 16 + y0, im.crop((x0, y0, x1, y1))))
    return out


def drawn(when, theme):
    """What the net draws, out of net_words.h as net.c does it: 128 x 160 numbers, RGB565. when: ASKED or FAILED, and PLUGGED or UNPLUGGED"""
    text = re.sub(r"/\*.*?\*/", "", HEADER.read_text(), flags=re.S)
    colours, parts, ink = [[int(x, 0) for x in re.findall(r"0x[0-9a-f]+|\d+", part)] for part in re.findall(r"\] = \{(.*?)\};", text, re.S)]
    px = [0] * (W * H)
    for w, c, x, y, wide, high, at in zip(*[iter(parts)] * 7):
        if (w & 3 and not w & when & 3) or (w & 12 and not w & when & 12):
            continue
        full = colours[3 * theme + c]
        for i in range(wide * high):
            v = ink[at + i // 4] >> 2 * (i % 4) & 3
            if v:
                px[(y + i // wide) * W + x + i % wide] = (full >> 11) * v // 3 << 11 | (full >> 5 & 63) * v // 3 << 5 | (full & 31) * v // 3
    return px


def colours(pic):
    assert pic[:4] == b"ART2", "not a startup picture in nine colours"
    return [[struct.unpack_from("<H", pic, 512 * (1 + t) + 2 * n)[0] for n in NUMBERS] for t in range(THEMES)]


def main(path):
    parts, ink, rows = pieces(), bytearray(), []
    for when, colour, x, y, im in parts:
        rows.append(f"\t{{ {when}, {colour}, {x}, {y}, {im.width}, {im.height}, {len(ink)} }},")
        v = list(im.get_flattened_data())
        ink += bytes(v[i] | v[i + 1] << 2 | v[i + 2] << 4 | v[i + 3] << 6 for i in range(0, len(v), 4))
    assert all(y >= 0 and y + im.height <= H for _, _, _, y, im in parts)
    out = ["/* Made by tools/mknet.py. The words of the safety net: pictures with four shades, two bits for each pixel, the first one lowest. */",
           "static const uint16_t colours[NTHEMES][3] = { /* pale, accent, text (startup.h) */"]
    out += ["\t{ " + ", ".join(f"0x{c:04x}" for c in t) + " }," for t in colours(path.read_bytes())]
    out += ["};", "static const struct piece {", "\tuint8_t when, colour, x, y, w, h;", "\tuint16_t at;", "} pieces[] = {", *rows, "};",
            f"static const uint8_t ink[{len(ink)}] = {{"]
    out += ["\t" + ", ".join(f"{b}" for b in ink[i:i + 32]) + "," for i in range(0, len(ink), 32)]
    HEADER.write_text("\n".join(out + ["};", ""]))
    print(len(ink), "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "os/art/startup.pic")
