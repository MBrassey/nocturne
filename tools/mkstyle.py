#!/usr/bin/env python3
"""Make a Style folder for the player: startup picture, home wallpaper, colors, name.

  tools/mkstyle.py OUT [--boot picture] [--wallpaper picture] [--dim 0..100] [--title "My Player"]
                   [--color name=#rrggbb ...]
OUT is the drive: the player's own or its microSD card (or any folder); the files go to OUT/Style. Pictures of any size are cropped to 128x160.
Color names: background, background2, panel, text, dim, accent, accent2, "accent text".
"""
import argparse
import re
from pathlib import Path
from PIL import Image, ImageEnhance, ImageOps

KEYS = ("background", "background2", "panel", "text", "dim", "accent", "accent2", "accent text")
TEAL = {"background": "000810", "text": "e2f5f5"}  # what the player takes for a color that is left out (themes[] in os/src/ui.c)
NAME = 15  # bytes of a title that the player keeps (os_name in style.h)
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("out", type=Path)
ap.add_argument("--boot")
ap.add_argument("--wallpaper")
ap.add_argument("--dim", type=int, metavar="0..100",
                help="how much darker the wallpaper gets, in percent, or lighter if your words are dark. Without it: as much as the words need")
ap.add_argument("--title")
ap.add_argument("--color", action="append", default=[])
a = ap.parse_args()
d = a.out / "Style"
theme = d / "theme.txt"

colors = {}
for c in a.color:
    k, _, v = (x.strip() for x in c.partition("="))
    if k not in KEYS or not re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        ap.error(f"bad color {c!r}")
    colors[k] = v
if len((a.title or "").encode()) > NAME:
    ap.error(f"--title is too long: there is room for {NAME} letters, and for fewer with accents or in other scripts")
if a.dim is not None and not 0 <= a.dim <= 100:
    ap.error("--dim is a number from 0 to 100")
d.mkdir(parents=True, exist_ok=True)


def dark_words():
    """Are the words darker than what is behind them? By the greens, as the player finds out (on_paper() in ui.h)"""
    before = theme.read_text("utf-8", "replace") if theme.exists() and not (a.title or colors) else ""
    have = {**TEAL, **dict(re.findall(r"^\s*(background|text)\s*=\s*#?([0-9a-fA-F]{6})\s*$", before, re.M)), **colors}
    green = {k: int(have[k].lstrip("#")[2:4], 16) >> 2 for k in TEAL}
    return green["background"] > green["text"]


def for_words(im):
    """Words lie on this picture. So it loses a third of its light, and more if a sixteenth of it would still be brighter than a middle gray. For dark words
    light and dark change places. Photos on the player does the same with a photo (light_left() in photo_light.h)"""
    flip = ImageOps.invert if dark_words() else lambda x: x
    im = flip(im)
    left = 1 - (a.dim or 0) / 100
    if a.dim is None:
        bright, most, some = im.convert("L").histogram(), 255, 0
        while most and (some + bright[most]) * 16 < im.width * im.height:
            some += bright[most]
            most -= 1
        left = min(.65, 88 / (most + 1))
    return flip(ImageEnhance.Brightness(im).enhance(left))


def picture(src, name, ready=lambda im: im):
    im = ImageOps.exif_transpose(Image.open(src))
    if "A" in im.getbands():
        bg = Image.new("RGBA", im.size, "black")
        im = Image.alpha_composite(bg, im.convert("RGBA"))
    ready(ImageOps.fit(im.convert("RGB"), (128, 160), Image.LANCZOS)).save(d / name, "BMP")
    print(d / name)


if a.boot:
    picture(a.boot, "boot.bmp")
if a.wallpaper:
    picture(a.wallpaper, "wallpaper.bmp", for_words)
if a.title or colors:
    lines = [f"title = {a.title}"] if a.title else []
    lines += [f"{k} = {colors[k]}" for k in KEYS if k in colors]  # "background" before "background2", or the player would take the first one for both
    theme.write_text("\n".join(lines) + "\n", "utf-8")
    print(theme)
