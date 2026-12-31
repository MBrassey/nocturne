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
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("out", type=Path)
ap.add_argument("--boot")
ap.add_argument("--wallpaper")
ap.add_argument("--dim", type=int, default=35, help="darken the wallpaper so text stays readable (percent)")
ap.add_argument("--title")
ap.add_argument("--color", action="append", default=[])
a = ap.parse_args()
d = a.out / "Style"
d.mkdir(parents=True, exist_ok=True)


def picture(src, name, dim=0):
    im = ImageOps.exif_transpose(Image.open(src))
    if "A" in im.getbands():
        bg = Image.new("RGBA", im.size, "black")
        im = Image.alpha_composite(bg, im.convert("RGBA"))
    im = ImageOps.fit(im.convert("RGB"), (128, 160), Image.LANCZOS)
    if dim:
        im = ImageEnhance.Brightness(im).enhance(1 - dim / 100)
    im.save(d / name, "BMP")
    print(d / name)


if a.boot:
    picture(a.boot, "boot.bmp")
if a.wallpaper:
    picture(a.wallpaper, "wallpaper.bmp", a.dim)
lines = [f"title = {a.title}"] if a.title else []
for c in a.color:
    k, _, v = c.partition("=")
    if k.strip() not in KEYS or not re.fullmatch(r"#?[0-9a-fA-F]{6}", v.strip()):
        ap.error(f"bad color {c!r}")
    lines.append(f"{k.strip()} = {v.strip()}")
if lines:
    (d / "theme.txt").write_text("\n".join(lines) + "\n")
    print(d / "theme.txt")
