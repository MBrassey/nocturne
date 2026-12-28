#!/usr/bin/env python3
"""Turn assets/boot.png and assets/wallpaper.png into the pictures built into the system (os/art/*.art)
and assets/source/logo-large.png into the small startup logo assets/logo.png.
Format: magic, checksum, colors (r, g, b, 0), 128x160 color numbers from the top. The startup picture
has 256 colors and a byte per pixel, the wallpaper 16 colors and two pixels per byte (left one low)."""
import struct
from pathlib import Path
from PIL import Image, ImageEnhance, ImageOps

ROOT = Path(__file__).resolve().parent.parent
for name, gain, n in (("boot", 1.0, 256), ("wallpaper", 1.35, 16)):
    src = ROOT / f"assets/{name}.png"
    if not src.exists():
        continue
    im = ImageOps.fit(Image.open(src).convert("RGB"), (128, 160), Image.LANCZOS)
    im = ImageEnhance.Brightness(im).enhance(gain)
    pal = im.quantize(n, Image.Quantize.MEDIANCUT, kmeans=3)
    im = im.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
    pal = (im.getpalette() + [0] * 768)[:3 * n]
    px = im.tobytes()
    if n == 16:
        px = bytes(px[i] | px[i + 1] << 4 for i in range(0, len(px), 2))
    body = b"".join(bytes(pal[i:i + 3]) + b"\0" for i in range(0, 3 * n, 3)) + px
    h = 2166136261
    for b in body:
        h = (h ^ b) * 16777619 & 0xFFFFFFFF
    (ROOT / f"os/art/{name}.art").write_bytes(struct.pack("<II", 0x31545241, h) + body)
big = ROOT / "assets/source/logo-large.png"
if big.exists():
    im = Image.open(big)
    al = im.getchannel("A")
    al.thumbnail((96, 64), Image.LANCZOS)
    al = al.point(lambda p: min(255, int(p * 1.9)))  # thin lines fade when shrunk
    out = Image.new("RGBA", al.size, (255, 255, 255, 0))
    out.putalpha(al)
    out.save(ROOT / "assets/logo.png")
