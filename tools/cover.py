#!/usr/bin/env python3
"""Makes the cover of a book as the shelf of the player shows it (os/src/bookshelf.c): as wide as the display, and as high at the most.

  tools/cover.py PICTURE FILE

It lies beside the book, by the name of that and with the ending .cvr, in blocks of 4 by 4 pixels: two colours, and for each pixel how much it
has of the second one (os/src/blocks.h). ffmpeg reads the picture."""
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from usb import Problem, reason
from video import PROBE, begin, end, forms

ACROSS, MOST = 128, 160
MIX = [(m * 147 + 28 >> 6) / 16 for m in range(8)]  # cover_mix()
MARK = b"EPB3"          # os/src/epub.h
ENDING = ".cvr"


def shade(c):
    """The nearest colour that the display has"""
    r, g, b = (min(max(int(v * most / 255 + .5), 0), most) for v, most in zip(c, (31, 63, 31)))
    return r << 11 | g << 5 | b


def shown(c):
    return (c >> 11) * 255 / 31, (c >> 5 & 63) * 255 / 63, (c & 31) * 255 / 31


def block(px):
    """Sixteen pixels in 10 bytes. The line along which their colours differ most is found first, then its ends move to where they fit best."""
    mean = [sum(c) / 16 for c in zip(*px)]
    off = [(r - mean[0], g - mean[1], b - mean[2]) for r, g, b in px]
    both = [[sum(p[i] * p[k] for p in off) + .001 for i in range(3)] for k in range(3)]
    line = [1., 1., 1.]
    for _ in range(5):
        line = [sum(a * b for a, b in zip(row, line)) for row in both]
        most = max(map(abs, line)) or 1
        line = [v / most for v in line]
    far = [sum(a * b for a, b in zip(p, line)) for p in off]
    size, low, high = sum(v * v for v in line), min(far), max(far)
    less = (high - low) / 32  # than the outermost pixels
    ends = [[m + v * at / size for m, v in zip(mean, line)] for at in (low + less, high - less)]
    best = None
    for _ in range(3):
        a, b = map(shade, ends)
        one, other = shown(a), shown(b)
        way = [q - p for p, q in zip(one, other)]
        length = sum(v * v for v in way) or 1
        mix = [min(max(int(sum((c - p) * v for c, p, v in zip(x, one, way)) * 7 / length + .5), 0), 7) for x in px]
        wrong = sum((c - p - v * MIX[m]) ** 2 for x, m in zip(px, mix) for c, p, v in zip(x, one, way))
        if best is None or wrong < best[0]:
            best = wrong, a, b, mix
        # the ends that suit these shares best: the least squares
        w = [MIX[m] for m in mix]
        w1, w2 = sum(w), sum(v * v for v in w)
        by = 16 * w2 - w1 * w1
        if by < .01:
            break
        sums = [(sum(c), sum(v * k for v, k in zip(c, w))) for c in zip(*px)]
        ends = [[(s * w2 - t * w1) / by for s, t in sums], [(16 * t - s * w1) / by for s, t in sums]]
    _, a, b, mix = best
    return struct.pack("<HH", a, b) + sum(m << 3 * i for i, m in enumerate(mix)).to_bytes(6, "little")


def blocks(px):
    """All of a picture that is as wide as the display, row by row"""
    return b"".join(block([px[(y + i // 4) * ACROSS + x + i % 4] for i in range(16)]) for y in range(0, len(px) // ACROSS // 4 * 4, 4) for x in range(0, ACROSS, 4))


def pixels(data):
    """[(red, green, blue)] of the picture, as wide as the display. What is too high is cut off below, where the words stand, and what is transparent lies on white.
    Raises Problem if there is no picture in it"""
    if not data or not shutil.which("ffmpeg"):
        raise Problem("There is no picture, or no ffmpeg.")
    how = f"scale={ACROSS}:-1:flags=lanczos+accurate_rnd,crop={ACROSS}:'min(ih,{MOST})':0:0"
    p = begin("ffmpeg", "-hide_banner", "-v", "error", "-threads", 1, *PROBE, *forms(), "-i", "pipe:0", "-map", "0:v:0", "-frames:v", 1, "-vf", how, "-f", "rawvideo", "-pix_fmt", "rgba", "-",
              stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        out = p.communicate(data, timeout=60)[0]
    except subprocess.TimeoutExpired:
        out = b""
    finally:
        end(p)
    if len(out) < ACROSS * 4 * 4:
        raise Problem("The picture can't be read.")
    return [(r, g, b) if a == 255 else tuple(255 + (v - 255) * a // 255 for v in (r, g, b)) for r, g, b, a in zip(*[iter(out)] * 4)]


def beside(made, size=0, total=0):
    """The file beside a book that has nothing else in it: no text, the cover, and what it belongs to"""
    return made + struct.pack("<4s3I", MARK, size, total, 0)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        Path(sys.argv[2]).write_bytes(beside(blocks(pixels(Path(sys.argv[1]).read_bytes()))))
    except (Problem, OSError) as e:
        sys.exit(reason(e))


if __name__ == "__main__":
    main()
