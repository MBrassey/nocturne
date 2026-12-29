#!/usr/bin/env python3
"""Makes os/art/install.art, the pictures the player shows while the computer installs (see tools/screen.py)."""
import struct
import zlib

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

import screen as s

BG, DIM, TEXT, ACCENT, SLOT = (6, 2, 14), (178, 150, 214), (240, 232, 255), (168, 92, 236), (44, 24, 72)
WORDS = {"read": ("Checking", "Keep it plugged in"), "write": ("Installing", "Do not unplug"), "check": ("Checking again", "Do not unplug"),
         "last": ("Last check", "Do not unplug"), "logo": ("Startup picture", "Do not unplug"),
         "done": ("Finished", "Restarting"), "stopped": ("Stopped", "See the computer")}


def font(kind, size):
    return ImageFont.truetype(f"/usr/share/fonts/noto/NotoSans-{kind}.ttf", size)


def cell(w, h, text, f, color):
    big = Image.new("RGB", (w * 4, h * 4), BG)
    ImageDraw.Draw(big).text((w * 2, h * 2), text, color, f, anchor="mm")
    return big.resize((w, h), Image.LANCZOS)


def raw(im):
    return b"".join(struct.pack(">H", (r >> 3) << 11 | (g >> 2) << 5 | b >> 3) for r, g, b in im.convert("RGB").get_flattened_data())


def bar(color):
    im = Image.new("RGB", (s.BAR_W * 4, s.BAR_H * 4), BG)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, s.BAR_W * 4 - 1, s.BAR_H * 4 - 1), s.BAR_H * 2, color)
    return im.resize((s.BAR_W, s.BAR_H), Image.LANCZOS)


back = Image.new("RGB", (s.W, s.H), BG)
art = ImageOps.fit(Image.open(s.ROOT / "assets/boot.png").convert("RGB"), (s.W, s.H), Image.LANCZOS)
art = ImageEnhance.Brightness(art).enhance(1.05).crop((0, 24, s.W, 104))  # the name in the middle
fade = Image.new("L", (s.W, 80))
for y in range(80):
    ImageDraw.Draw(fade).line((0, y, s.W, y), 255 if y < 62 else 255 * (79 - y) // 17)
back.paste(art, (0, 0), fade)
parts = [back]
for name in s.SCENES:
    a, b = WORDS[name]
    parts += [cell(s.W, s.TEXT_H, a, font("Medium", 54), TEXT), cell(s.W, s.NOTE_H, b, font("Regular", 46), DIM)]
for c in "0123456789%":
    parts.append(cell(s.DIGIT_W, s.DIGIT_H, c, font("Medium", 112 if c != "%" else 72), ACCENT if c == "%" else TEXT))
parts += [cell(s.DIGIT_W, s.DIGIT_H, "", font("Medium", 12), TEXT), bar(ACCENT), bar(SLOT)]
assert [p.width * p.height for p in parts] == s.SIZES
s.ART.write_bytes(zlib.compress(b"".join(map(raw, parts)), 9))
print(s.ART.stat().st_size, "bytes")
