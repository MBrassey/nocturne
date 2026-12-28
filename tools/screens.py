#!/usr/bin/env python3
"""Draws the pictures in docs/ with the simulator, from a made-up card. Needs Pillow, numpy, ffmpeg and mkfs.fat.

  make -C sim && tools/screens.py"""
import math
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SIM, OUT = ROOT / "sim/sim", ROOT / "docs/screens"
CARD = {
    "Night Drive": ["Neon Harbor", "Afterglow", "Slow Motion City", "Last Exit", "Ultraviolet", "Home by Dawn"],
    "Deep Space": ["Event Horizon", "Pale Moons", "Signal Lost"],
    "Rain": ["Window Seat", "Paper Boats"],
    "Focus": ["One Thing", "Quiet Engine"],
}
BT, PAIRED = "wait:3500,next,play,wait:4000", {"BTPAIRED": "1"}
PLAY = "wait:3500,play,wait:300,play,wait:300,play"
SCREENS = {  # name: steps before the picture, settings
    "boot": ("wait:900", {}),
    "home": ("wait:3500", {}),
    "folders": ("wait:3500,play,wait:600", {}),
    "folder": ("wait:3500,play,wait:300,play,wait:600", {}),
    "playing": (PLAY + ",wait:9400", {}),
    "paused": (PLAY + ",wait:21000,play,wait:900", {}),
    "homeplay": (PLAY + ",wait:5000,back,wait:200,back,wait:200,back,wait:900", {}),
    "btfind": ("wait:3500,next,play,wait:3000", {}),
    "btok": (BT + ",wait:3000", PAIRED),
    "recorder": ("wait:3500,down,down,play,wait:600,play,wait:2600", {}),
    "style": ("wait:3500,down,down,next,play,wait:600", {}),
    "settings": ("wait:3500,down,down,next,next,play,wait:600", {}),
}


def cover(i, path):
    rng, n = np.random.default_rng(i), 384
    y, x = np.mgrid[0:n, 0:n] / n
    g = np.zeros((n, n))
    for _ in range(5):
        a, f, p = rng.uniform(0, math.pi), rng.uniform(1, 3.5), rng.uniform(0, 6)
        g += np.sin(2 * math.pi * f * (x * math.cos(a) + y * math.sin(a)) + p + 1.5 * np.sin(4 * x + p))
    g = np.clip((np.abs(np.sin(g * 1.3)) ** 6) * 0.9 + 0.12 * (1 - y), 0, 1)[..., None]
    lo, hi = np.array([14, 6, 34]), np.array([[214, 150, 255], [120, 130, 255], [255, 130, 210], [150, 220, 255]][i % 4])
    im = Image.fromarray((lo + (hi - lo) * g).astype("u1"))
    d = ImageDraw.Draw(im)
    r, c = 74, (n // 2, n // 2 - 10)
    d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=(8, 3, 20), outline=tuple(int(v) for v in hi), width=7)
    im.filter(ImageFilter.GaussianBlur(1)).resize((96, 96), Image.LANCZOS).save(path)


def song(path, title, i):
    hz, secs = 44100, 40
    t = np.arange(hz * secs) / hz
    beat, root = t * 2 % 1, 55 * 2 ** ((i * 5 % 12) / 12)
    s = 0.5 * np.sin(2 * math.pi * 52 * t + 5 * np.exp(-beat * 18)) * np.exp(-beat * 7)
    for k, st in enumerate((0, 7, 12, 15, 19, 24, 31, 36, 43)):
        f = root * 2 ** (st / 12)
        s += 0.11 * np.sin(2 * math.pi * f * t + k) * (0.55 + 0.45 * np.sin(2 * math.pi * t / (1.7 + k * 0.6) + k))
    s += 0.10 * np.random.default_rng(i).normal(size=t.size) * np.exp(-((t * 4 + 0.5) % 1) * 14)
    pcm = (np.clip(s / 1.7, -1, 1) * 30000).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(hz), "-ac", "1", "-i", "-", "-ac", "2", "-b:a", "192k",
                    "-metadata", f"title={title}", "-metadata", "artist=Nocturne", str(path)], input=pcm, check=True)


def main():
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        img, puts, jobs = t / "card.img", [], []
        with ThreadPoolExecutor(6) as pool:
            for i, (folder, songs) in enumerate(CARD.items()):
                cover(i, t / f"c{i}.bmp")
                puts += [t / f"c{i}.bmp", f"/Music/{folder}/cover.bmp"]
                for k, name in enumerate(songs):
                    f = t / f"{i}{k}.mp3"
                    jobs.append(pool.submit(song, f, name, i * 7 + k))
                    puts += [f, f"/Music/{folder}/{name}.mp3"]
            for j in jobs:
                j.result()
            with open(img, "wb") as f:
                f.truncate(200 << 20)
            subprocess.run(["mkfs.fat", "-F", "32", img], check=True, stdout=subprocess.DEVNULL)
            subprocess.run([SIM, img, "put", *map(str, puts)], check=True, env=env, stdout=subprocess.DEVNULL)

            def shoot(item):
                name, (steps, extra) = item
                card, ppm = t / f"{name}.img", t / f"{name}.ppm"
                subprocess.run(["cp", "--reflink=auto", img, card], check=True)
                r = subprocess.run([SIM, card, f"{steps},shot:{ppm}"], env={**env, **extra}, capture_output=True, text=True, timeout=120)
                if not ppm.exists():
                    sys.exit(f"{name}: {r.stdout[-300:]}{r.stderr[-300:]}")
                Image.open(ppm).convert("RGB").resize((256, 320), Image.NEAREST).save(OUT / f"{name}.png", optimize=True)

            list(pool.map(shoot, SCREENS.items()))
    OUT.mkdir(exist_ok=True)
    hero = Image.new("RGB", (1540, 400), (5, 2, 14))
    for i, name in enumerate(("boot", "home", "folders", "playing", "btok")):
        hero.paste(Image.open(OUT / f"{name}.png"), (42 + i * 300, 40))
    hero.save(ROOT / "docs/hero.png", optimize=True)


if __name__ == "__main__":
    main()
