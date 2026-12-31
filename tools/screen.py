"""What the installer does on the player with a small program of its own (os/boot/panel.c): progress on the screen,
the watchdog, and calls of the maker's programs with a time limit. The words and numbers are made by tools/mkinstall.py; above them
stands the startup picture. All has the colours that the player has."""
import struct
import zlib
from pathlib import Path

import bootlogo
import kept
from usb import NoReply

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "os/art/install.art"
CODE, JOB, PIXELS, ROOM = 0x134000, 0x134C00, 0x135400, 0x2800  # os/boot/panel.ld
DRAW, SCREEN_ON, GUARD_ON, GUARD_OFF, CALL, RESTART, PEEK, POKE = range(8)  # the jobs it knows
W, H = 128, 160
SCENES = ("read", "write", "check", "last", "logo", "done", "stopped")
TEXT_Y, TEXT_H, NOTE_Y, NOTE_H = 82, 18, 143, 16  # a line above and one below the number, for each scene
DIGIT_W, DIGIT_H, DIGIT_Y = 18, 28, 101  # 0-9, %, empty
BAR_X, BAR_Y, BAR_W, BAR_H = 12, 134, 104, 5  # full, empty
ART_Y, ART_H, FADE = 24, 80, 18  # which rows of the startup picture stand at the top, its name in their middle, and how many of them fade
SIZES = [W * H] + [W * TEXT_H, W * NOTE_H] * len(SCENES) + [DIGIT_W * DIGIT_H] * 12 + [BAR_W * BAR_H] * 2 + [W * (H - TEXT_Y)]


def load(theme=0):
    """The ground with the artwork, and all parts of ART, as the display takes them (RGB565, the upper byte first), in the colours of a theme"""
    picture = bootlogo.startup()  # with the theme's own colours: see os/src/startup.h
    colours = [(c >> 11, c >> 5 & 63, c & 31) for c in struct.unpack_from("<256H", picture, 512 * (1 + theme))]

    def shown(colour, part):
        r, g, b = (int(v * part + .5) for v in colour)
        return struct.pack(">H", r << 11 | g << 5 | b)
    ground = b""
    for y in range(ART_H):
        row = [shown(c, min(1, (ART_H - 1 - y) / FADE)) for c in colours]
        at = 512 * 10 + W * (ART_Y + y)
        ground += b"".join(row[i] for i in picture[at:at + W])
    # in ART the upper two bits of a pixel say which colour it has, the others how much of it, on black
    marks = [shown(colours[(255, 253, 254, 252)[i >> 6]], (i & 63) / 63) for i in range(256)]
    raw, parts, at = zlib.decompress(ART.read_bytes()), [ground.ljust(2 * W * H, b"\0")], 0
    for n in SIZES[1:]:
        parts.append(b"".join(marks[i] for i in raw[at:at + n]))
        at += n
    assert at == len(raw)
    return parts


def ready(session, job):
    session.write(CODE, (ROOT / "os/boot/panel.bin").read_bytes())
    session.write(JOB, struct.pack("<III", job, 0, 0))


def guard(session, on):
    """The watchdog: while it is on, the player restarts when it hangs for a few seconds. The loader may be about to
    write the old setting back, so this goes on until the player has found it as it should be."""
    ready(session, GUARD_ON if on else GUARD_OFF)
    for _ in range(100):
        if session.call(CODE)[5]:
            return
    raise NoReply("The player's watchdog cannot be set.")


def restart(session):
    """Within half a second, and whatever state the loader is in. There is no answer."""
    ready(session, RESTART)
    session.ask(0x21, 0, CODE)


class Registers:
    """Those of the player's chip. Only its own processor reaches them, so that has to do it."""

    def __init__(self, session):
        self.s = session
        session.write(CODE, (ROOT / "os/boot/panel.bin").read_bytes())

    def job(self, what, address, value=0):
        self.s.write(JOB, struct.pack("<III", what, address, value))
        return self.s.call(CODE)[8:12]

    def peek(self, address, size=4):
        return self.job(PEEK, address)[:size]

    def poke(self, address, value):
        self.job(POKE, address, value)


class Screen:
    """Draws through `session`, which has the loader running."""

    def __init__(self, session):
        self.s, self.art = session, load(kept.chosen(Registers(session)))
        self.scene = self.number = self.bar = None
        session.write(CODE, (ROOT / "os/boot/panel.bin").read_bytes())
        self.what = SCREEN_ON
        self.draw(0, 0, W, H, self.art[0])
        self.job(0, 0, 0, 0)  # the light, now that there is something to see

    def job(self, *place):
        self.s.write(JOB, struct.pack("<I4H", self.what, *place))
        self.s.ask(0x21, 0, CODE)
        self.what = DRAW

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
            full, empty = self.art[-3:-1]
            self.draw(BAR_X, BAR_Y, BAR_W, BAR_H, b"".join(
                full[2 * BAR_W * y:2 * (BAR_W * y + bar)] + empty[2 * (BAR_W * y + bar):2 * BAR_W * (y + 1)] for y in range(BAR_H)))
            self.bar = bar

    def restarting(self):
        """What comes next and what the person has to do, in the place of all else. It stays until the player restarts."""
        self.draw(0, TEXT_Y, W, H - TEXT_Y, self.art[-1])
