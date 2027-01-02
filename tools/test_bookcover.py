#!/usr/bin/env python3
"""What makes the covers of EPUBs on the player (os/src/bookcover.c), as the processor runs it, in an emulator: its two parts come into their places when they are
needed, nothing is written but into the memory that it borrows, the buttons never wait, and the cover is as good as the one that the computer makes. What it does
with the rest of the player is in sim/jacket_test.py. Needs the unicorn package, arm-none-eabi-nm and ffmpeg."""
import io
import random
import struct
import subprocess
import sys
import zipfile

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

from emulator import watch
from test_motion import LOW, ROOT, STACK, SYMBOLS, TIMER, System
import cover
import test_book

BOOK, BESIDE = "/Books/A.epub", "/Books/A.A02"
SIZE, AT, FIL = 16, 56, 80  # where an open file (FIL, ff.h) has how long it is, and where it is read; and how much memory that takes
ROW = cover.ACROSS // 4 * 10  # bytes of four rows of pixels
PATHS, DRAFT = SYMBOLS["art_wall"] + 0x2400, SYMBOLS["art_wall"] + 0x2800  # where the shelf would have them
bad = 0


def says(what, good):
    global bad
    bad += not good
    print("PASS" if good else "FAIL", what)


class Maker(System):
    """The program in its place, with files that lie in `files`"""
    hurry = 0  # so much later it is with every look at the clock

    def __init__(self, files):
        super().__init__(False, "bookshelf", "app_bookshelf")
        self.files, self.open, self.parts, self.astray = files, {}, [], []
        for name in ("f_open", "f_read", "f_write", "f_lseek", "f_truncate", "f_close", "f_unlink"):
            self.put_instead(name, getattr(self, name))
        self.put_instead("wdt_feed", lambda: 0)
        self.write(SYMBOLS["__codec_start"], (ROOT / "os/parts/bookcover.bin").read_bytes())
        _, self.begin, self.on, self.put = struct.unpack("<4I", self.u.mem_read(SYMBOLS["bookcover"], 16))
        place = SYMBOLS["__codec_start"]
        # the place of the decoders, and what a song and its sound have: nobody else uses that while nothing is to be heard
        its = [(place, SYMBOLS["__codec_most"] - 16), (SYMBOLS["codec_mem"], 19200), (SYMBOLS["codec_more"], 7176), (SYMBOLS["more_buf"], 13824), (SYMBOLS["song_in"], 8192),
               (SYMBOLS["shared_buf"], 18432), (LOW, STACK - LOW), (DRAFT, FIL)]
        for start, most in (0x100000, 0x40000), (0x158000, 0x8000), (0x200000, 0x8000), (0x300000, 0x8000):
            at = start
            for a, n in [*sorted(x for x in its if start <= x[0] < start + most), (start + most, 0)]:
                if at < a:
                    watch(self.u, UC_HOOK_MEM_WRITE, lambda u, k, to, *_: self.astray.append((hex(to), hex(u.reg_read(UC_ARM_REG_PC)))), at, a - 1)
                at = a + n

    def reads(self, u, kind, a, *rest):
        self.cycles += self.hurry * (a == TIMER)
        super().reads(u, kind, a, *rest)

    def name(self, at):
        b = bytes(self.u.mem_read(at, 512))
        return b[:b.index(0)].decode()

    def args(self): return [self.u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]

    def stands(self, f, at):
        """so the program sees how long it is, and where it is read"""
        self.open[f][1:] = [at]
        self.write(f + SIZE, struct.pack("<Q", len(self.files[self.open[f][0]])))
        self.write(f + AT, struct.pack("<Q", at))
        return 0

    def load(self):
        name, to, most, _ = self.args()
        b = (ROOT / f"os/parts/bookcover{self.name(name)[7]}.bin").read_bytes()
        b += bytes(-len(b) % 512)
        assert self.name(name)[:7] == "NOCBCOV" and to == SYMBOLS["bookcover_part"] and len(b) <= most
        self.parts.append(int(self.name(name)[7]))
        self.write(to, b)
        self.u.ctl_remove_cache(to, to + len(b))
        self.weight = {}
        return len(b)

    def f_open(self):
        f, name, how, _ = self.args()
        name = self.name(name)
        if name not in self.files and not how & 0x1C:  # none of those that make a new one
            return 4  # FR_NO_FILE
        if name not in self.files or how & 8:  # FA_CREATE_ALWAYS
            self.files[name] = bytearray()
        self.open[f] = [name]
        self.written |= {f} if how & 2 else set()  # FA_WRITE
        return self.stands(f, 0)

    def f_read(self):
        f, to, n, told = self.args()
        name, at = self.open[f]
        b = self.files[name][at:at + n]
        self.write(to, b)
        self.write(told, struct.pack("<I", len(b)))
        return self.stands(f, at + len(b))

    def f_write(self):
        f, of, n, told = self.args()
        name, at = self.open[f]
        self.files[name][at:at + n] = self.u.mem_read(of, n)
        self.write(told, struct.pack("<I", n))
        return self.stands(f, at + n)

    def f_lseek(self):
        f, _, low, high = self.args()
        assert not high
        name = self.open[f][0]
        self.files[name] += bytes(max(low - len(self.files[name]), 0))
        return self.stands(f, low)

    def f_truncate(self):
        name, at = self.open[self.args()[0]]
        del self.files[name][at:]
        return 0

    def f_close(self):
        self.written -= {self.args()[0]}
        return 0

    def f_unlink(self): return 0 if self.files.pop(self.name(self.args()[0]), None) is not None else 4

    def makes(self, counted=0):
        """The cover of BOOK. counted: no more than so many turns, once the picture begins, and how long do they take? Returns the longest of them, and the stack"""
        self.write(PATHS, BOOK.encode() + b"\0")
        self.files["draft"], self.open[DRAFT], self.written = bytearray(), ["draft"], set()
        self.stands(DRAFT, 0)
        self.hurry = 100000 * (counted > 0)
        r, _, stack = self.run(self.begin, PATHS, DRAFT)
        assert r == 1
        took = []
        while not (r := self.run(self.on))[0]:
            stack = max(stack, r[2])
            if self.parts and counted and self.hurry:
                self.u.hook_add(UC_HOOK_CODE, self.step)
                self.u.ctl_flush_tb()
                self.hurry = 0
            elif counted and not self.hurry:
                took.append(r[1])
                if len(took) == counted:
                    return max(took), stack
        assert r[0] == 1, r
        stack = max(stack, r[2])
        r = self.run(self.put, PATHS, 0)
        assert r[0] == 1, r
        return 0, max(stack, r[2])


def archive(picture, kind, plain):
    b = io.BytesIO()
    item = f'<item id="c" href="c.{kind}" media-type="image/{kind}" properties="cover-image"/></manifest>'
    files = test_book.epub({"one.xhtml": f"<h1>Chapter 1</h1><p>{test_book.LONG[0]}</p>"}, more={f"OEBPS/c.{kind}": picture})
    files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace("</manifest>", item)
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data, zipfile.ZIP_STORED if plain and name.endswith(kind) else zipfile.ZIP_DEFLATED)
    return b.getvalue()


def marked(b):
    """book_sum() in epub.h"""
    n = 2166136261
    for v in b[-512:]:
        n = (n ^ v) * 16777619 & 0xFFFFFFFF
    return n


def drawn(size, *how):
    """A picture with edges and areas of many colors"""
    return subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}", "-frames:v", "1", *how, "-"], capture_output=True, check=True).stdout


def colors(blocks):
    """of each pixel, block after block"""
    for i in range(0, len(blocks), 10):
        a, b = struct.unpack_from("<HH", blocks, i)
        mix, one, other = int.from_bytes(blocks[i + 4:i + 10], "little"), cover.shown(a), cover.shown(b)
        for k in range(16):
            m = cover.MIX[mix >> 3 * k & 7]
            yield from (x + (y - x) * m for x, y in zip(one, other))


def right(what, size, how, plain, text):
    """The cover of one book, against the one that the computer makes of the same picture. text: it has been opened before"""
    picture, kind = drawn(size, *how), "png" if "png" in how else "jpeg"
    files = {BOOK: archive(picture, kind, plain)}
    words = random.Random(1).randbytes(900) if text else b"# The Old Mill\n"
    if text:  # as the converter leaves it: of which book it is, and how long (struct made_from in epub.h)
        files[BESIDE] = bytearray(words + struct.pack("<4s3I", cover.MARK, len(files[BOOK]), marked(files[BOOK]), len(words)))
    m = Maker(files)
    stack = m.makes()[1]
    b, want = bytes(files.get(BESIDE, b"")), cover.blocks(cover.pixels(picture))
    got = b[len(b) - 16 - len(want):-16]
    off = sum(abs(x - y) for x, y in zip(colors(got), colors(want))) / (len(want) // 10 * 48) if len(got) == len(want) else 999
    says(f"{what}: {off:.1f} of 255 away from the computer's, {stack} bytes of stack", off < 12 and b.startswith(words) and stack < 1500)
    if m.parts != [int(kind == "png")] or m.written or m.astray:
        says(f"{what}: the parts {m.parts}, {len(m.written)} files are still open, and what was written elsewhere: {m.astray[:3]}", False)


def quick(what, size, how):
    longest = Maker({BOOK: archive(drawn(size, *how), "png" if "png" in how else "jpeg", True)}).makes(counted=6)[0]
    says(f"{what}: a turn of the work takes {longest / 96000:.1f} ms, and then the buttons are looked at", 0 < longest < 20 * 96000)


JPG, PNG = ("-c:v", "mjpeg", "-q:v", "3", "-f", "mjpeg"), ("-c:v", "png", "-f", "image2pipe", "-pix_fmt")

if __name__ == "__main__":
    right("a JPEG, packed once more", "600x900", JPG, False, False)
    right("a JPEG as it is, beside a text", "400x560", JPG, True, True)
    right("a PNG, packed once more, beside a text", "600x900", (*PNG, "rgb24"), False, True)
    right("a PNG with a table of colors, as it is", "500x700", (*PNG, "pal8"), True, False)
    right("a PNG with the longest rows that have room", "1645x2400", (*PNG, "rgba"), True, False)
    quick("JPEG", "600x900", JPG)
    quick("PNG", "600x900", (*PNG, "rgb24"))
    sys.exit(bad > 0)
