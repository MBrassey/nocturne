#!/usr/bin/env python3
"""Makes photos ready for the player: upright, as large as it can use, with a small picture inside and the day they were taken.

  tools/photo.py FILE... [-o FOLDER]

ffmpeg reads the pictures. What it does not know of a file is found out here: how the camera was held, and when; and where the picture is in
the files of iPhones (HEIC) and in those of cameras (RAW)."""
import argparse
import json
import mmap
import os
import re
import shutil
import struct
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from storage import Full, legal, numbered, plain
from usb import Problem, how_to_install, reason
from video import ff, file, known

LONG, SHORT, LONGEST = 640, 256, 1600  # a photo is so long, or if it is a strip, so high
SMALL, LOW, WIDEST = 160, 80, 320  # and the same for the small picture inside
QUALITY = 2             # of ffmpeg's scale: what other programs call 88
TINY, TINY_MOST = (3, 5, 8), 5500  # the best of these that is not larger, in bytes
MOVES = 240             # an animation is not longer: the player has to unpack all of it for each picture
TURNS = {1: "", 2: "hflip,", 3: "hflip,vflip,", 4: "vflip,", 5: "transpose=0,", 6: "transpose=1,", 7: "transpose=3,", 8: "transpose=2,"}  # what a camera noted, for ffmpeg
RAW = b"II*\0", b"MM\0*", b"IIRO", b"IIRS", b"MMOR", b"IIU\0", b"FUJI", b"FOVb", b"\0MRM"  # the first two are those of TIFF as well
MOST = 500e6            # pixels: nobody has such photos, but a small file can say so and fill the memory


def kind_of(b):
    """What a file is by its first 32 bytes; None if it is no photo"""
    if b[4:8] == b"ftyp":
        brand = b[8:12]
        return "HEIC" if brand in (b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1", b"hevc", b"hevx") else "AVIF" if brand in (b"avif", b"avis") else "RAW" if brand == b"crx " else None
    if b[:4] in RAW:
        return "RAW"  # or TIFF: that shows when it is opened
    for begin, name in ((b"\xff\xd8\xff", "JPEG"), (b"\x89PNG\r\n\x1a\n", "PNG"), (b"GIF8", "GIF"), (b"BM", "BMP"), (b"8BPS", "PSD"), (b"\xff\x0a", "JPEG XL"), (b"\0\0\0\x0cJXL ", "JPEG XL"),
                        (b"\0\0\0\x0cjP  ", "JPEG 2000"), (b"\xff\x4f\xff\x51", "JPEG 2000")):
        if b.startswith(begin):
            return name if name != "BMP" or b[14:18] in (b"\x28\0\0\0", b"\x0c\0\0\0", b"\x40\0\0\0", b"\x6c\0\0\0", b"\x7c\0\0\0") else None
    return "WebP" if b[:4] == b"RIFF" and b[8:12] == b"WEBP" else None


# ---------- what a camera has noted ----------

DATE = re.compile(rb"((?:19|20)\d\d):(0[1-9]|1[0-2]):(0[1-9]|[12]\d|3[01]) [0-2]\d:[0-5]\d:[0-5]\d")
NO_DAY = "    :  :     :  :  "  # as EXIF has it
IN_NAME = re.compile(r"(?<!\d)((?:19|20)\d\d)([-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")


def noted(b, found=None):
    """From an EXIF table, or a file that begins like one: {"held": how the camera was held, "day": when the photo was taken}"""
    found = {} if found is None else found
    big = {b"MM": ">", b"II": "<"}.get(bytes(b[:2]))

    def table(at, inner):
        for i in range(min(500, struct.unpack_from(big + "H", b, at)[0])):
            tag, _, n, value = struct.unpack_from(big + "HHII", b, at + 2 + 12 * i)
            if tag == 0x8769 and not inner:
                table(value, True)
            elif tag == 0x112 and not inner:
                value = struct.unpack_from(big + "H", b, at + 10 + 12 * i)[0]
                if value in TURNS:
                    found.setdefault("held", value)
            elif tag in (0x9003, 0x9004, 0x132):  # taken, made a file of, changed
                day = DATE.match(bytes(b[value:value + 20]))
                if day:
                    found[tag] = day[0].decode()
    if big:
        try:
            table(struct.unpack_from(big + "I", b, 4)[0], False)
        except (struct.error, RecursionError):
            pass
        day = found.get(0x9003) or found.get(0x9004) or found.get(0x132)
        if day:
            found["day"] = day
    return found


def segments(b, at=0):
    """The pieces of a JPEG picture before its data: (number, from, to)"""
    at += 2
    while at + 4 <= len(b) and b[at] == 0xff:
        if b[at + 1] == 0xff:  # filling
            at += 1
            continue
        n = struct.unpack_from(">H", b, at + 2)[0]
        yield b[at + 1], at, at + 2 + n
        if b[at + 1] == 0xda:
            return
        at += 2 + n


def jpeg(b, at=0):
    """(width, height, how: 0 = the simple kind, channels) of a JPEG picture that begins there, or None"""
    for number, begin, end in segments(b, at):
        if number in range(0xc0, 0xd0) and number not in (0xc4, 0xc8, 0xcc) and end - begin >= 10:
            bits, h, w, channels = struct.unpack_from(">BHHB", b, begin + 4)
            return (w, h, number - 0xc0, channels) if w and h and bits == 8 else None
    return None


def chunks(b, kind):
    """{name: (from, to)} for the first piece of each name in a PNG or WebP file"""
    found, at = {}, 8 if kind == "PNG" else 12
    while at + 8 <= len(b):
        name, n = (b[at + 4:at + 8], struct.unpack_from(">I", b, at)[0]) if kind == "PNG" else struct.unpack_from("<4sI", b, at)
        found.setdefault(bytes(name), (at + 8, min(len(b), at + 8 + n)))
        at += 8 + n + (4 if kind == "PNG" else n % 2)
    return found


def table_in(b, kind):
    """The EXIF table of a photo, or nothing"""
    if kind == "JPEG":
        return next((b[at + 10:end] for number, at, end in segments(b) if number == 0xe1 and b[at + 4:at + 10] == b"Exif\0\0"), b"")
    if kind in ("PNG", "WebP"):
        at, end = chunks(b, kind).get(b"eXIf" if kind == "PNG" else b"EXIF", (0, 0))
        return b[at + 6 * (b[at:at + 6] == b"Exif\0\0"):end]
    return b""


def simple(b):
    """The pieces of a JPEG file that a player needs, if it is of the simple kind and whole; otherwise nothing"""
    pieces, data, how = [], 0, jpeg(b)
    for number, at, end in segments(b):
        if number == 0xee and b[at + 4:at + 9] == b"Adobe" and not b[at + 15]:  # red, green and blue
            return b""
        if number == 0xda:
            data = b.find(b"\xff\xd9", end)
            end = data + 2
        if number not in range(0xe0, 0xf0) and number != 0xfe:
            pieces.append(b[at:end])
    return b"".join(pieces) if data > 0 and how and how[2:] == (0, 3) else b""


# ---------- HEIC and AVIF: a photo in many tiles, each compressed like a picture of a film ----------

def boxes(b, at, end):
    while at + 8 <= end:
        n, name = struct.unpack_from(">I4s", b, at)
        head = 8
        if n == 1:
            n, head = struct.unpack_from(">Q", b, at + 8)[0], 16
        n = n or end - at
        if n < head or at + n > end:
            return
        yield name, at + head, at + n
        at += n


class Heic:
    """Which tiles there are, how they are put together, and how the camera was held. Raises an error if it is of another kind."""

    def __init__(self, b):
        self.b = b
        at, end = next((a, z) for name, a, z in boxes(b, 0, len(b)) if name == b"meta")
        parts = {name: (a, z) for name, a, z in boxes(b, at + 4, end)}
        wide = lambda a: "I" if b[a] else "H"  # numbers of items are longer in later versions of a table
        a, z = parts[b"pitm"]
        photo = self.number(a + 4, wide(a))
        self.where, self.data = {}, parts.get(b"idat", (0, 0))[0]
        self.places(*parts[b"iloc"])
        kinds, tiles = {}, []
        a, z = parts[b"iinf"]
        for _, a, z in boxes(b, a + (8 if b[a] else 6), z):
            n = "H" if b[a] == 2 else "I"
            kinds[self.number(a + 4, n)] = b[a + 6 + struct.calcsize(n):][:4]
        for name, a, z in boxes(b, parts[b"iref"][0] + 4, parts[b"iref"][1]) if b"iref" in parts else ():
            n = wide(parts[b"iref"][0])
            each = struct.calcsize(n)
            if name == b"dimg" and self.number(a, n) == photo:
                tiles = struct.unpack_from(f">{self.number(a + each, 'H')}{n}", b, a + each + 2)
        a, z = parts[b"iprp"]
        inner = {name: (x, y) for name, x, y in boxes(b, a, z)}
        self.properties, self.of = list(boxes(b, *inner[b"ipco"])), {}
        self.owners(*[inner[b"ipma"][0]] * 2)
        self.columns = self.rows = 1
        self.size = next(struct.unpack_from(">II", b, a + 4) for name, a, _ in self.its(photo) if name == b"ispe")
        if kinds[photo] == b"grid":
            grid = self.item(photo)
            self.rows, self.columns = grid[2] + 1, grid[3] + 1
            self.size = struct.unpack_from(">II" if grid[1] & 1 else ">HH", grid, 4)
        else:
            tiles = [photo]
        self.tiles, self.turn, self.form = tiles, "", {b"hvc1": "hevc", b"av01": "obu"}[kinds[tiles[0]]]
        self.inside = f"{self.size[0]}:{self.size[1]}:0:0"
        if len(tiles) != self.rows * self.columns or len({kinds[t] for t in tiles}) != 1:
            raise ValueError
        for name, a, _ in self.its(photo):
            if name == b"irot":
                self.turn += {0: "", 1: "transpose=2,", 2: "hflip,vflip,", 3: "transpose=1,"}[b[a] & 3]
            elif name == b"imir":
                self.turn += "hflip," if b[a] & 1 else "vflip,"
            elif name == b"clap" and not self.turn:  # the tiles have an even number of lines, and the photo has not
                w, h, x, y = (n / max(1, d) for n, d in (struct.unpack_from(">iI", b, a + 8 * i) for i in range(4)))
                if 0 < w <= self.size[0] and 0 < h <= self.size[1]:
                    self.inside = f"{w:.0f}:{h:.0f}:{max(0, (self.size[0] - w) / 2 + x):.0f}:{max(0, (self.size[1] - h) / 2 + y):.0f}"
                    self.size = round(w), round(h)
        table = next((self.item(n) for n, kind in kinds.items() if kind == b"Exif"), b"")
        self.table = table[4 + struct.unpack_from(">I", table)[0]:] if len(table) > 8 else b""

    def number(self, at, kind):
        return struct.unpack_from(">" + kind, self.b, at)[0]

    def places(self, at, _):
        """Where the data of each item is: {number: [(from, length), ...]}"""
        b, version, sizes = self.b, self.b[at], struct.unpack_from(">H", self.b, at + 4)[0]
        kind = {0: "", 4: "I", 8: "Q"}
        a, n, base, index = (kind[sizes >> i & 15] for i in (12, 8, 4, 0))
        head = f">{'I' if version == 2 else 'H'}{'H' if version else ''}H{base}H"
        each = f">{index if version else ''}{a}{n}"
        count = self.number(at + 6, "I" if version == 2 else "H")
        at += 10 if version == 2 else 8
        for _ in range(count):
            item, *how = struct.unpack_from(head, b, at)
            at += struct.calcsize(head)
            begin = (how[-2] if base else 0) + (self.data if version and how[0] & 15 == 1 else 0)
            pieces = [struct.unpack_from(each, b, at + i * struct.calcsize(each)) for i in range(how[-1])]
            at += how[-1] * struct.calcsize(each)
            self.where[item] = [(begin + (p[-2] if a else 0), p[-1]) for p in pieces]

    def owners(self, at, _):
        """Which properties each item has: {number: [index, ...]}"""
        b, long = self.b, self.b[at + 3] & 1
        head = ">IB" if b[at] else ">HB"
        count, at = self.number(at + 4, "I"), at + 8
        for _ in range(count):
            item, n = struct.unpack_from(head, b, at)
            at += struct.calcsize(head)
            self.of[item] = [x & (0x7fff if long else 0x7f) for x in struct.unpack_from(f">{n}{'H' if long else 'B'}", b, at)]
            at += n * (1 + long)

    def its(self, item):
        return [self.properties[i - 1] for i in self.of.get(item, []) if 0 < i <= len(self.properties)]

    def item(self, n):
        return b"".join(self.b[at:at + size] for at, size in self.where[n])

    def stream(self):
        """The tiles one after the other, like the pictures of a film"""
        out, before = [], None
        for tile in self.tiles:
            if self.form == "obu":
                out += b"\x12\0", self.item(tile)
                continue
            at, end = next((a, z) for name, a, z in self.its(tile) if name == b"hvcC")
            how = self.b[at:end]
            if how != before:  # what the decoder has to know first
                before, at = how, 23
                for _ in range(how[22]):
                    count, at = struct.unpack_from(">H", how, at + 1)[0], at + 3
                    for _ in range(count):
                        n = struct.unpack_from(">H", how, at)[0]
                        out += b"\0\0\0\1", how[at + 2:at + 2 + n]
                        at += 2 + n
            data, at, each = self.item(tile), 0, (how[21] & 3) + 1
            while at + each < len(data):
                n = int.from_bytes(data[at:at + each], "big")
                out += b"\0\0\0\1", data[at + each:at + each + n]
                at += each + n
        return b"".join(out)

    def filters(self):
        tile = f"tile={self.columns}x{self.rows}:nb_frames={len(self.tiles)}," if len(self.tiles) > 1 else ""
        return f"{tile}crop={self.inside}:exact=1,{self.turn}"


def picture_in(b):
    """The JPEG picture that a camera has put into its raw data: (from, to, size). Of several, the smallest that is large enough."""
    found, at = [], b.find(b"\xff\xd8\xff")
    while at >= 0:
        size = jpeg(b, at)
        behind = b.find(b"\xff\xd8\xff", at + 3)
        if size and size[2] <= 2 and size[3] == 3:
            found.append((max(size[:2]) < 2 * LONG, max(size[:2]) * (1 if max(size[:2]) >= 2 * LONG else -1), at, size[:2]))
        at = behind
    return min(found)[2:] if found else None


# ---------- a photo ----------

def measured(path):
    """The size that ffmpeg sees, and whether there are transparent places"""
    r = ff("ffprobe", "-v", "error", "-of", "json", "-show_streams", *file(path))
    s = max((s for s in json.loads(r.stdout or "{}").get("streams", []) if s.get("width")), key=lambda s: s["width"] * s["height"], default=None)
    if not s:
        raise Problem(f"{path.name} is damaged, or of a kind that the ffmpeg on this computer can't read.")
    if s.get("codec_name") not in known():
        raise Problem(f"The ffmpeg on this computer can't read pictures of the kind {s.get('codec_name', 'unknown')}, as {path.name} has them. Install a complete one, from https://ffmpeg.org.")
    return (s["width"], s["height"]), "a" in s.get("pix_fmt", "").replace("gray", "").replace("bayer", "").replace("pal8", "a"), s["index"]


COMMENT = b"\x21\xfe\x14NOCT"  # and then a mark of 16 bytes


def colors_end(b):
    """Where the pictures of a GIF file begin, and what is said about them"""
    return 13 + (3 << (b[10] & 7) + 1) * (b[10] >> 7)


def moves(b):
    """Has this GIF file more than one picture?"""
    at, seen = colors_end(b), 0
    while at < len(b) and b[at] in (0x21, 0x2c):
        if b[at] == 0x2c:
            seen += 1
            if seen > 1:
                return True
            at += 11 + (3 << (b[at + 9] & 7) + 1) * (b[at + 9] >> 7)
        else:
            at += 2
        while at < len(b) and b[at]:
            at += b[at] + 1
        at += 1
    return False


@contextmanager
def opened(path):
    with open(path, "rb") as f:
        if not os.fstat(f.fileno()).st_size:
            raise Problem(f"{path.name} is empty.")
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as b:
            yield b


def look(path):
    """What there is to know about a photo before anything is made of it"""
    if not path.is_file():
        raise Problem(f"There is no file {path}.")
    with opened(path) as b:
        kind = kind_of(b[:32])
        if not kind:
            raise Problem(f"{path.name} is no photo, or it is damaged.")
        photo = {"path": path, "kind": kind, "size": None, "turn": "", "tiles": None, "from": None, "clear": False, "moves": False, "index": 0}
        found = {}
        if kind in ("HEIC", "AVIF"):
            try:
                photo["tiles"] = it = Heic(b)
                found, photo["size"], photo["turn"] = noted(it.table), it.size, it.turn
                found.pop("held", None)  # that is said twice
            except (LookupError, ValueError, StopIteration, struct.error):  # another kind of it: perhaps ffmpeg knows it
                pass
        elif kind == "RAW":
            inside = picture_in(b)
            if bytes(b[:2]) in (b"II", b"MM"):
                noted(b[:4 << 20], found)
            for name in (b"CMT1", b"CMT2") if kind_of(b[:32]) == "RAW" and b[4:8] == b"ftyp" else ():  # Canon has two tables there
                at = b.find(name, 0, 1 << 20) + 4
                more = noted(b[at:at + 65536]) if at > 4 else {}
                found = {**more, **found}
            if inside and (max(inside[1]) >= LONG or b[:4] not in RAW[:2]):
                photo["from"], photo["size"] = inside
                found = {**noted(table_in(b[inside[0]:inside[0] + (1 << 18)], "JPEG")), **found}
            elif b[:4] in RAW[:2]:
                photo["kind"] = kind = "TIFF"
            else:
                raise Problem(f"{path.name} holds the raw data of a camera, but no picture. Save it as JPEG with the program of the camera.")
        elif kind == "GIF":
            photo["moves"] = moves(b)
        else:
            noted(table_in(b, kind), found)
        if kind == "JPEG":
            size = jpeg(b)
            photo["size"] = size and size[:2]
    if not photo["size"]:
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            raise Problem(how_to_install("ffmpeg"))
        photo["size"], photo["clear"], photo["index"] = measured(path)
    if photo["size"][0] * photo["size"][1] > MOST:
        raise Problem(f"{path.name} is too large: {photo['size'][0]} x {photo['size'][1]} pixels.")
    photo["turn"] = photo["turn"] or TURNS[found.get("held", 1)]
    if photo["turn"].count("transpose") % 2:
        photo["size"] = photo["size"][::-1]
    photo["day"] = found.get("day") or day_of(path)
    return photo


def day_of(path):
    """When a photo was taken that does not say it: many programs write it into the name. The date of the file is that of a download or of a copy as often as
    not, so nobody knows then, and the player has its name at the top"""
    named = IN_NAME.search(path.name)
    return f"{named[1]}:{named[3]}:{named[4]} 12:00:00" if named and named[1] <= str(time.localtime().tm_year) else NO_DAY


def fitted(size, long, short, longest):
    """The size of a picture that is no longer than it has to be, but if it is a strip, as high as it should be"""
    much, little = max(size), min(size)
    by = min(1, longest / much, max(long / much, short / little))
    return tuple(max(1, round(n * by)) for n in size)


def table(day, mark, small):
    """An EXIF table: upright, the day, a mark of 16 bytes as the number of the picture, and the small picture"""
    day, mark = day.encode() + b"\0", mark.hex().encode() + b"\0"

    def part(at, entries, behind=0):
        """The entries begin at this place, and what is longer than four bytes lies behind them"""
        head, more = struct.pack(">H", len(entries)), b""
        end = at + 2 + 12 * len(entries) + 4
        for tag, kind, count, value in entries:
            if isinstance(value, bytes):
                value, more = struct.pack(">I", end + len(more)), more + value + b"\0" * (len(value) % 2)
            else:
                value = struct.pack(">HH", value, 0) if kind == 3 else struct.pack(">I", value)
            head += struct.pack(">HHI", tag, kind, count) + value
        return head + struct.pack(">I", behind) + more
    first = lambda camera, behind: part(8, [(0x112, 3, 1, 1), (0x132, 2, 20, day), (0x8769, 4, 1, camera)], behind)
    taken = lambda at: part(at, [(0x9003, 2, 20, day), (0xa420, 2, 33, mark)])
    at = 8 + len(first(0, 0))
    behind = at + len(taken(at))
    its = part(behind, [(0x103, 3, 1, 6), (0x201, 4, 1, 0), (0x202, 4, 1, len(small))])
    its = part(behind, [(0x103, 3, 1, 6), (0x201, 4, 1, behind + len(its)), (0x202, 4, 1, len(small))])
    return b"MM\0*\0\0\0\x08" + first(at, behind) + taken(at) + its + small


def mark_of(b):
    """The mark in the first bytes of a photo that make() has made"""
    if b[:4] == b"GIF8":
        at = colors_end(b)
        return b[at + 7:at + 23] if b[at:at + 7] == COMMENT else None
    found = re.match(rb"\xff\xd8\xff\xe1..Exif\0\0MM\0\*.{8,400}?([0-9a-f]{32})\0", b[:512], re.S)
    return bytes.fromhex(found[1].decode()) if found else None


def make(photo, folder, mark=bytes(16)):
    """Makes the file for the player out of a photo that look() has seen, and returns it. Raises Problem or OSError; nothing is left behind then."""
    path, size = photo["path"], photo["size"]
    large, small = fitted(size, LONG, SHORT, LONGEST), fitted(size, SMALL, LOW, WIDEST)
    to = folder / numbered(legal(path.stem) or "Photo", ".gif" if photo["moves"] else ".jpg", {plain(n) for n in os.listdir(folder)})
    source, before, data, keep = file(path), photo["turn"], None, b""
    with opened(path) as b, tempfile.TemporaryDirectory(dir=folder) as d:
        if photo["tiles"]:
            it = Heic(b)
            source, before, data = ["-f", it.form, "-i", "pipe:0"], it.filters(), it.stream()
        elif photo["from"] is not None:
            source, data = ["-f", "mjpeg", "-i", "pipe:0"], b[photo["from"]:photo["from"] + (64 << 20)]
        elif photo["kind"] == "JPEG" and not before and large == size:
            keep = simple(b)
        start, how = f"[0:{photo['index']}]{before}", "flags=lanczos+accurate_rnd+full_chroma_inp"
        if photo["moves"]:
            w, h = fitted(size, MOVES, 1, MOVES)
            steps = f"{start}scale={w}:{h}:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
            files = [Path(d, "all")]
            outs = ["-loop", 0, "-f", "gif", f"file:{files[0]}"]
        else:
            if photo["clear"]:  # what is transparent lies on white
                start += f"format=rgba[p];color=white:s={size[0]}x{size[1]}:r=1:d=1[w];[w][p]overlay=format=rgb,"
            steps = f"{start}scale={large[0]}:{large[1]}:{how}:out_color_matrix=bt601:out_range=pc,setsar=1,format=yuvj420p,split={1 + len(TINY)}[o0]"
            steps += "".join(f"[t{q}]" for q in TINY) + "".join(f";[t{q}]scale={small[0]}:{small[1]}:{how},setsar=1[o{q}]" for q in TINY)
            files = [Path(d, str(q)) for q in (0, *TINY)]
            outs = [x for f in files for x in ("-map", f"[o{f.name}]", "-frames:v", 1, "-c:v", "mjpeg", "-q:v", int(f.name) or QUALITY, "-flags:v", "+bitexact", "-f", "mjpeg", f"file:{f}")]
        alone = "-threads", 1, "-filter_complex_threads", 1  # several photos are made at the same time
        said = ff("ffmpeg", "-v", "error", "-y", *alone, "-noautorotate", *source, "-filter_complex", steps, *outs, data=data).stderr
        if "No space left" in said:
            raise Full(f"There is no more room in {folder}.")
        made = [f.read_bytes() if f.exists() else b"" for f in files]
        if not all(m if photo["moves"] else jpeg(m) for m in made):
            raise Problem(f"{path.name} can't be read: it is damaged, or of a rare kind.")
        if photo["moves"]:
            at = colors_end(made[0])
            made = [made[0][:at], COMMENT, mark, b"\0", made[0][at:]]
        else:
            inside = next((m for m in made[1:] if len(m) <= TINY_MOST), made[-1])
            notes = b"Exif\0\0" + table(photo["day"], mark, inside)
            made = [b"\xff\xd8\xff\xe1", struct.pack(">H", len(notes) + 2), notes, keep or simple(made[0])]
        to.write_bytes(b"".join(made))
    return to


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path, metavar="FILE")
    p.add_argument("-o", dest="out", type=Path, default=Path("."), metavar="FOLDER")
    a, bad = p.parse_args(), 0
    a.out.mkdir(parents=True, exist_ok=True)
    for f in a.files:
        try:
            print(make(look(f), a.out))
        except (Problem, OSError) as e:
            bad += 1
            print(reason(e), file=sys.stderr)
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
