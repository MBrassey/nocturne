#!/usr/bin/env python3
"""A picture of what is on the real player's screen, read out of the display itself. For developers; it needs Pillow.

  shot.py [-s SCALE] [-n TIMES] OUT.png

The player has to be in USB recovery, where the last picture of Nocturne stays on the screen."""
import argparse
import struct
import sys
from pathlib import Path

import flash
import player
from usb import Problem

CODE, JOB = 0x12F000, 0x12F400  # os/boot/shot.ld
W, H, ROWS = 128, 160, 10  # an answer of the loader has 4,096 bytes at most
BIN = Path(__file__).resolve().parent.parent / "os/boot/shot.bin"


def once(m):
    """The picture as red, green and blue for each of its points."""
    out = b""
    for y in range(0, H, ROWS):
        m.write(JOB, struct.pack("<II", y, ROWS))
        part = m.call(CODE | 1)
        if len(part) != W * ROWS * 3:
            raise Problem(f"The display gave {len(part)} bytes.")
        out += part
    return out


def read(m, times=5):
    """[RGB565] of the whole screen. A few points in ten thousand come back wrong, others each time: so the middle one counts."""
    m.write(CODE, BIN.read_bytes())
    seen = [once(m) for _ in range(times)]
    best = bytes(sorted(v)[len(v) // 2] for v in zip(*seen))
    return [(r >> 3) << 11 | (g >> 2) << 5 | b >> 3 for r, g, b in zip(best[0::3], best[1::3], best[2::3])]


def rgb(pixels):
    """As the simulator shows them."""
    return b"".join(bytes(((p >> 11) * 255 // 31, (p >> 5 & 63) * 255 // 63, (p & 31) * 255 // 31)) for p in pixels)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("-s", "--scale", type=int, default=1)
    a.add_argument("-n", "--times", type=int, default=5)
    a.add_argument("out")
    a = a.parse_args()
    from PIL import Image
    flash.connect()
    m = player.Memory(player.kit())
    try:
        pixels = read(m, a.times)
    finally:
        m.close()
    Image.frombytes("RGB", (W, H), rgb(pixels)).resize((W * a.scale, H * a.scale), 0).save(a.out)


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        sys.exit(str(e))
