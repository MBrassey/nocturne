#!/usr/bin/env python3
"""Turn assets/boot.png and assets/wallpaper.png into the pictures built into the system, in the colours of every theme. Needs
Pillow and numpy.

  tools/mkart.py [-s SHEET.png]     SHEET: all of them side by side, as the display shows them, for looking at

Each picture has one map of numbers for all themes, and for each theme the colours that these numbers stand for:

  os/art/startup.pic          the startup picture for the player's boot area: struct startup in os/src/startup.h
  os/art/boot.art, boot.pal   the same as the system shows it (style.c): 128x160 numbers of a byte and three palettes; and the other six
  os/art/wallpaper.art        struct wall in style.c: nine palettes of 16 colours; how much of the accent is in each, for a theme that is not here;
                              two pixels a byte, the left one low; and nine palettes for where words lie on the picture. It is darker than
                              the artwork: signs and text stand on it

The files are the same on every computer as long as numpy and Pillow round alike; so they are made when the artwork or an accent in
os/src/ui.c changes, and kept in the repository."""
import argparse
import math
import re
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
W, H = 128, 160
FIXED = 252  # colours of the startup picture from here on, and number 0, always mean the same (startup.h)
LOW = 5  # so many numbers of the wallpaper need no other colours where words lie on it (struct wall in style.c)


def themes():
    """the built-in ones: name, {part: its colour}, in the order of os/src/ui.c"""
    fields = re.search(r"struct theme \{(.*?)\};", (ROOT / "os/src/ui.h").read_text(), re.S)[1]
    fields = re.sub(r"/\*.*?\*/|uint16_t|const char \*name;|[,;\n]", " ", fields).split()
    rows = re.findall(r'\{ "(\w+)", (RGB.*?) \}', (ROOT / "os/src/ui.c").read_text())
    return [(name, dict(zip(fields, [tuple(int(v, 16) for v in c) for c in re.findall(r"RGB\((\w+), (\w+), (\w+)\)", row)]))) for name, row in rows]


# ---------- colours as the eye sees them (OKLCH): lightness, colourfulness, hue ----------

M1 = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]])
M2 = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099], [.0259040371, .7827717662, -.8086757660]])


def lch(c):
    """of colours from 0 to 255"""
    c = np.asarray(c, float) / 255
    lab = np.cbrt(np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4) @ M1.T) @ M2.T
    return lab[..., 0], np.hypot(lab[..., 1], lab[..., 2]), np.arctan2(lab[..., 2], lab[..., 1])


def rgb(light, chroma, hue):
    """the way back; what the display cannot show gets paler until it can"""
    def linear(k):
        lab = np.stack([light, chroma * k * np.cos(hue), chroma * k * np.sin(hue)], -1)
        return (lab @ np.linalg.inv(M2).T) ** 3 @ np.linalg.inv(M1).T

    def shown(k):
        return ((linear(k) > -1e-4) & (linear(k) < 1 + 1e-4)).all(-1)
    low, high = np.zeros_like(light), np.ones_like(light)
    for _ in range(18):
        k = (low + high) / 2
        low, high = np.where(shown(k), k, low), np.where(shown(k), high, k)
    c = np.clip(linear(np.where(shown(np.ones_like(light)), 1, low)), 0, 1)
    return 255 * np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)


def tinted(pixels, was, accent):
    """The artwork, whose accent `was`, with another one. Hue and colourfulness follow the accent; what was as light as the old accent becomes as
    light as the new one, white stays white, and the dark parts stay as dark as they were."""
    if accent == was:
        return np.asarray(pixels, float)
    light, chroma, hue = lch(pixels)
    (l0, c0, h0), (l1, c1, h1) = lch(was), lch(accent)
    k = np.clip(light / l0, 0, 1) ** 1.5
    pale = np.clip(1 - chroma / (.8 * c0 * np.clip(light / l0, .05, 1)), 0, 1)
    light = light * (1 - k) + np.clip(light, 0, 1) ** (math.log(l1) / math.log(l0)) * k
    depth, height = np.clip(1 - light / l1, 0, 1), np.clip((light - l1) / (1 - l1), 0, 1)
    hue, degree = h1 + (hue - h0) * .35, math.pi / 180
    if 60 < h1 / degree < 115:  # a dark yellow is a gold, not an olive
        hue -= depth * 26 * degree
    if -180 < h1 / degree < -150:  # under a teal lies the blue of the sea; its brightest light and what is pale are like ice, not like mint
        hue += (depth * 70 + height * 18 + pale * 35) * degree
    return rgb(light, chroma * c1 / c0, hue)


# ---------- what the display can show: 5, 6 and 5 bits ----------

STEPS = np.array([31, 63, 31])


def shown(numbers):
    """RGB565 as colours from 0 to 255"""
    v = np.asarray(numbers).astype(int)
    return np.stack([v >> 11, v >> 5 & 63, v & 31], -1) * 255 / STEPS


def apart(a, b):
    """how different two colours are to the eye, on a display whose black is never quite black"""
    def lab(c):
        c = np.asarray(c, float) / 255
        return np.cbrt(np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4) @ M1.T + .0012) @ M2.T
    return (lab(a) - lab(b)) ** 2 @ [1, 2, 2]


def nearest(colours):
    """The numbers of the colours next to these. Next to black a single step is a lot, and one of green alone would be seen as green: so the eye
    decides among all those around."""
    colours = np.asarray(colours, float)
    low = np.floor(colours * STEPS / 255).astype(int)
    around = np.stack([np.minimum(low + [r, g, b], STEPS) for r in (0, 1) for g in (0, 1) for b in (0, 1)], -2)
    best = apart(around * 255 / STEPS, colours[..., None, :]).argmin(-1)
    r, g, b = np.moveaxis(np.take_along_axis(around, best[..., None, None], -2)[..., 0, :], -1, 0)
    return r << 11 | g << 5 | b


def shared(pictures, count, spread, share=.9):
    """One map of `count` numbers for all these pictures, which differ in their colours only, and the palette of each: the colours are those
    around which the pixels of all pictures together gather, and what is lost at one pixel goes to those beside and below it. spread:
    how the first guess lies between dark and bright. The palettes begin with black. Also returns the exact colours, from 0 to 255."""
    n = len(pictures)
    all_ = np.concatenate(pictures, -1).reshape(-1, 3 * n)
    centre = all_[np.argsort(all_.sum(1))][(np.linspace(0, 1, count - 1) ** spread * (len(all_) - 1)).astype(int)].copy()
    random = np.random.default_rng(1)
    for _ in range(40):
        near = ((centre ** 2).sum(1) - 2 * all_ @ centre.T).argmin(1)
        for i in range(count - 1):
            mine = all_[near == i]
            centre[i] = mine.mean(0) if len(mine) else all_[random.integers(len(all_))]
    centre = np.concatenate([np.zeros((1, 3 * n)), centre[np.argsort(centre.sum(1))]])
    palettes = np.stack([nearest(centre[:, 3 * t:3 * t + 3]) for t in range(n)])
    seen = np.concatenate([shown(p) for p in palettes], -1)
    left, numbers = all_.reshape(H, W, -1).copy(), np.zeros((H, W), "u1")
    for y in range(H):
        way = 1 if y % 2 == 0 else -1
        for x in range(W)[::way]:
            i = ((seen - left[y, x]) ** 2).sum(1).argmin()
            lost, numbers[y, x] = (left[y, x] - seen[i]) * share, i
            for dx, dy, part in (way, 0, 7), (-way, 1, 3), (0, 1, 5), (way, 1, 1):
                if 0 <= x + dx < W and y + dy < H:
                    left[y + dy, x + dx] += lost * part / 16
    return numbers, palettes, centre.reshape(count, n, 3).swapaxes(0, 1)


def fnv(parts):
    h = 2166136261
    for v in parts:
        h = (h ^ v) * 16777619 & 0xFFFFFFFF
    return h


def art(body):
    """as art_ok() in style.c expects it, in whole words"""
    body += bytes(-len(body) % 4)
    return struct.pack("<II", 0x31545241, fnv(body)) + body


def picture(name):
    return ImageOps.fit(Image.open(ROOT / f"assets/{name}.png").convert("RGB"), (W, H), Image.LANCZOS)


def for_system(pic):
    """boot.art and boot.pal out of startup.pic: with the colours only that the picture has, and their numbers without gaps"""
    text = (ROOT / "os/src/style.h").read_text()
    most, near = (int(re.search(rf"#define {name} (\d+)", text)[1]) for name in ("BOOT_COLOURS", "BOOT_NEAR"))
    colours, pixels = np.frombuffer(pic, "<u2", 9 * 256, 512).reshape(9, 256), np.frombuffer(pic, "u1", W * H, 512 * 10)
    used, numbers = np.unique(pixels, return_inverse=True)
    assert len(used) == most, f"BOOT_COLOURS in os/src/style.h has to be {len(used)}"
    colours = colours[:, used].tobytes()
    return {"boot.art": art(numbers.astype("u1").tobytes() + colours[:2 * most * near]), "boot.pal": colours[2 * most * near:]}


def startup(looks, was):
    """the files of the startup picture, and what each theme shows"""
    painted = picture("boot")
    numbers, some, _ = shared([tinted(painted, was, look["accent"]) for _, look in looks], FIXED, 1)
    palettes = np.zeros((len(looks), 256), int)
    palettes[:, :FIXED] = some
    palettes[:, FIXED:] = [[nearest(look[part]) for part in ("surface", "dim", "accent", "text")] for _, look in looks]
    colours, pixels = palettes.astype("<u2").tobytes(), numbers.tobytes()
    words = struct.unpack(f"<{(len(colours) + len(pixels)) // 4}I", colours + pixels)
    first = struct.pack("<II", 0x32545241, fnv(words)).ljust(512, b"\0")
    pic = (first + colours + pixels).ljust(80 * 512, b"\0")
    return {"startup.pic": pic, **for_system(pic)}, shown(palettes[:, numbers])


def calm(pixels, accent):
    """as the ground for signs and text: less light, and what was white glows in the accent, where it would be grey"""
    (l1, c1, h1), (light, chroma, hue) = lch(accent), lch(pixels)
    glow = np.maximum(np.clip(light / l1, 0, 1) ** 2 * c1 * .85, 1e-9)
    hue = h1 + ((hue - h1 + math.pi) % (2 * math.pi) - math.pi) * np.minimum(1, chroma / glow)
    return rgb(light, np.maximum(chroma, glow), hue) * .62


def wallpaper(looks, was):
    painted = np.asarray(picture("wallpaper"), float)
    # The star of the artwork stands between two names on Home, where it reads like a letter: it keeps a third of its light, all in the accent.
    y, x = np.mgrid[0:H, 0:W]
    there = np.clip(1 - np.hypot(np.maximum(abs(x - 65) - 9, 0), np.maximum(abs(y - 84) - 8, 0)) / 12, 0, 1)[..., None]
    faint = painted.max(-1, keepdims=True) / 255 * np.array(was) / 3
    painted = painted + (faint - painted) * there * there * (3 - 2 * there)
    numbers, palettes, exact = shared([calm(tinted(painted, was, look["accent"]), look["accent"]) for _, look in looks], 16, .5)
    # for the listener's own colours: so many 16ths of the accent on the second background come closest to what the nine themes have
    parts = np.arange(17)[:, None] / 16
    far = sum(apart((np.array(look["bg2"]) * (1 - parts) + np.array(look["accent"]) * parts)[:, None], shown(p)) for p, (_, look) in zip(palettes, looks))
    body = palettes.astype("<u2").tobytes() + far.argmin(0).astype("u1").tobytes() + (numbers[:, ::2] | numbers[:, 1::2] << 4).tobytes()
    # Where words lie on it, it has 9/16 of its light, and the brightest colour, on which pale words would be lost, half of it. The player does not mix
    # these itself: in the few steps that the display has next to black a dark teal would become green, and a dark yellow olive.
    dark = nearest(exact[:, LOW:] * np.array([9] * (15 - LOW) + [8])[:, None] / 16)
    body += dark.astype("<u2").tobytes()
    seen = [shown(p[numbers]) for p in palettes] + [shown(np.concatenate([p[:1], p[:LOW - 1], d])[numbers]) for p, d in zip(palettes, dark)]
    return {"wallpaper.art": art(body)}, seen


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("-s", metavar="SHEET.png")
    args = p.parse_args()
    looks = themes()
    was = dict(looks)["Purple"]["accent"]  # the colour the artwork was painted in
    rows = []
    for make in startup, wallpaper:
        files, seen = make(looks, was)
        for name, data in files.items():
            (ROOT / "os/art" / name).write_bytes(data)
            print(f"os/art/{name}: {len(data)} bytes")
        rows += [np.concatenate(seen[i:i + len(looks)], 1) for i in range(0, len(seen), len(looks))]
    if args.s:
        im = Image.fromarray(np.concatenate(rows).round().astype("u1"))
        im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(args.s)


if __name__ == "__main__":
    main()
