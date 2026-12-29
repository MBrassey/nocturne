"""Progress on the player's own screen while the computer installs: os/boot/panel.c draws what is sent from here.
The pictures are made by tools/mkinstall.py."""
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "os/art/install.art"
CODE, JOB, PIXELS, ROOM = 0x132000, 0x132C00, 0x133000, 0x4000
W, H = 128, 160
SCENES = ("read", "write", "check", "last", "logo", "done", "stopped")
TEXT_Y, TEXT_H, NOTE_Y, NOTE_H = 82, 18, 143, 16  # a line above and one below the number, for each scene
DIGIT_W, DIGIT_H, DIGIT_Y = 18, 28, 101  # 0-9, %, empty
BAR_X, BAR_Y, BAR_W, BAR_H = 12, 134, 104, 5  # full, empty
SIZES = [W * H] + [W * TEXT_H, W * NOTE_H] * len(SCENES) + [DIGIT_W * DIGIT_H] * 12 + [BAR_W * BAR_H] * 2


def load():
    raw, parts, at = zlib.decompress(ART.read_bytes()), [], 0
    for n in SIZES:
        parts.append(raw[at:at + 2 * n])
        at += 2 * n
    assert at == len(raw)
    return parts


def guard(session, on):
    """While it is on, the player restarts when it hangs for a few seconds."""
    if on:
        session.write(CODE, (ROOT / "os/boot/panel.bin").read_bytes())
    session.write(JOB, struct.pack("<I4H", 2 if on else 3, 0, 0, 0, 0))
    session.ask(0x21, 0, CODE)


class Screen:
    """Draws through `session`, which has the loader running."""

    def __init__(self, session):
        self.s, self.art = session, load()
        self.scene = self.number = self.bar = None
        session.write(CODE, (ROOT / "os/boot/panel.bin").read_bytes())
        self.start = 1
        self.draw(0, 0, W, H, self.art[0])
        self.job(0, 0, 0, 0)  # the light, now that there is something to see

    def job(self, *place):
        self.s.write(JOB, struct.pack("<I4H", self.start, *place))
        self.s.ask(0x21, 0, CODE)
        self.start = 0

    def draw(self, x, y, w, h, pixels):
        rows = ROOM // (2 * w)
        for i in range(0, h, rows):
            n = min(rows, h - i)
            self.s.write(PIXELS, pixels[2 * w * i:2 * w * (i + n)])
            self.job(x, y + i, w, n)

    def show(self, scene, part):
        """part: how much of everything is done, 0 to 1"""
        if scene != self.scene:
            i = SCENES.index(scene)
            self.draw(0, TEXT_Y, W, TEXT_H, self.art[1 + 2 * i])
            self.draw(0, NOTE_Y, W, NOTE_H, self.art[2 + 2 * i])
            self.scene = scene
        number = int(part * 100)
        if number != self.number:
            cells = [self.art[1 + 2 * len(SCENES) + int(c)] for c in str(number)] + [self.art[1 + 2 * len(SCENES) + 10]]
            line = b"".join(c[2 * DIGIT_W * y:2 * DIGIT_W * (y + 1)] for y in range(DIGIT_H) for c in cells)
            w = DIGIT_W * len(cells)
            if self.number is not None and len(str(self.number)) != len(str(number)):  # it moves: clear all of its line
                empty = self.art[1 + 2 * len(SCENES) + 11]
                self.draw(28, DIGIT_Y, 72, DIGIT_H, b"".join(empty[2 * DIGIT_W * y:2 * DIGIT_W * (y + 1)] for y in range(DIGIT_H) for _ in range(4)))
            self.draw((W - w) // 2, DIGIT_Y, w, DIGIT_H, line)
            self.number = number
        bar = int(part * BAR_W)
        if bar != self.bar:
            full, empty = self.art[-2:]
            self.draw(BAR_X, BAR_Y, BAR_W, BAR_H, b"".join(
                full[2 * BAR_W * y:2 * (BAR_W * y + bar)] + empty[2 * (BAR_W * y + bar):2 * BAR_W * (y + 1)] for y in range(BAR_H)))
            self.bar = bar
