#!/usr/bin/env python3
"""Makes os/art/install.art, the words and numbers that the player shows while the computer installs (see tools/screen.py)."""
import zlib

from PIL import Image, ImageDraw, ImageFont

import screen as s

# These are not the colours that one sees: they stand for those of the theme, which are only known then. Each part has one of them, on black.
BG, TEXT, DIM, ACCENT, SLOT = (0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
WORDS = {"read": ("Checking", "Keep it plugged in"), "write": ("Installing", "Do not unplug"), "check": ("Checking again", "Do not unplug"),
         "last": ("Last check", "Do not unplug"), "logo": ("Startup picture", "Do not unplug"),
         "done": ("Finished", "Restarting"), "stopped": ("Stopped", "See the computer")}
RESTARTING = "Restarting once", "to check, please", "leave the cable in"


def font(kind, size):
    return ImageFont.truetype(f"/usr/share/fonts/noto/NotoSans-{kind}.ttf", size)


def cell(w, h, text, f, color):
    big = Image.new("RGB", (w * 4, h * 4), BG)
    ImageDraw.Draw(big).text((w * 2, h * 2), text, color, f, anchor="mm")
    return big.resize((w, h), Image.LANCZOS)


def raw(im):
    """a byte for each pixel: which of the four colours, and how much of it, up to 63"""
    return bytes((3 if r and g else 0 if r else 1 if g else 2) << 6 | max(r, g, b) >> 2 for r, g, b in im.get_flattened_data())


def bar(color):
    im = Image.new("RGB", (s.BAR_W * 4, s.BAR_H * 4), BG)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, s.BAR_W * 4 - 1, s.BAR_H * 4 - 1), s.BAR_H * 2, color)
    return im.resize((s.BAR_W, s.BAR_H), Image.LANCZOS)


parts = []
for name in s.SCENES:
    a, b = WORDS[name]
    parts += [cell(s.W, s.TEXT_H, a, font("Medium", 54), TEXT), cell(s.W, s.NOTE_H, b, font("Regular", 46), DIM)]
for c in "0123456789%":
    parts.append(cell(s.DIGIT_W, s.DIGIT_H, c, font("Medium", 112 if c != "%" else 72), ACCENT if c == "%" else TEXT))
parts += [cell(s.DIGIT_W, s.DIGIT_H, "", font("Medium", 12), TEXT), bar(ACCENT), bar(SLOT)]
lines = Image.new("RGB", (s.W, s.H - s.TEXT_Y), BG)
for i, line in enumerate(RESTARTING):
    lines.paste(cell(s.W, 24, line, font("Medium", 54), TEXT), (0, 2 + 24 * i))
parts.append(lines)
assert [p.width * p.height for p in parts] == s.SIZES[1:]
s.ART.write_bytes(zlib.compress(b"".join(map(raw, parts)), 9))
print(s.ART.stat().st_size, "bytes")
