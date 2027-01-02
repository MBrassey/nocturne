#!/usr/bin/env python3
"""A card with more music than most people own, as a file that takes only the room of what is written: 200,000 songs of 1.2 TB on a card of
2 TB need less than a minute and 1.2 GB. All of them have names in a tag. What can be heard: the songs of albums whose number can be divided
by eight (silence, as WAV, of the length that they say), and those that are given to add().

  big.py CARD [NAME=VALUE]...

  size=2000      GB, as they are sold            songs=200000    of them in one folder: one=20000
  cluster=256    KB                              albums=15000    artists=6000
  fs=exfat       or fat32                        photos=0        in folders of a thousand
  first=131072   the sector where it begins      seed=1          other names
  other=0        GB of something else, which is there before all of that

As a module: Card for any files and folders, collection() for the songs, and what they are called."""
import os
import random
import struct
import subprocess
import sys
import tempfile
import zlib
from array import array
from itertools import accumulate
from pathlib import Path

from tagged import flac, id3v2, m4a, ogg, wav

SECTOR = 512
FRAMES = (b"\xff\xfb\x90\x64" + bytes(413)) * 6
DIR, ARC = 16, 32


def when(n):
    """the minute n, from 2012 on, as a file system has it: no month is longer than four weeks here"""
    return (32 + n // 483840) << 25 | (n // 40320 % 12 + 1) << 21 | (n // 1440 % 28 + 1) << 16 | n // 60 % 24 << 11 | n % 60 << 5


def upper(s):
    return s.upper() if s.isascii() else "".join(c if len(c.upper()) != 1 else c.upper() for c in s)


class Card:
    """Files and folders in the order in which they are added, as a computer copies them: each folder takes another cluster when it is
    needed, between the files that lie in it."""

    def __init__(self, path, size=2000 * 10**9, cluster=256, fs="exfat", first=131072, sectors=0):
        self.path, self.ex, self.csize, self.first = Path(path), fs == "exfat", cluster * 1024, first
        self.sectors = sectors or size // SECTOR
        self.top, self.count = {}, 0

    def add(self, path, data=b"", size=None, minute=0):
        """data: what is in it; size: how long it is, if there are only zeros behind that. Or a function that returns both when it is
        written. minute: when it was made, from 2012 on"""
        *folders, name = path.strip("/").split("/")
        at = self.top
        for f in folders:
            at = at.setdefault(f, {})
        at[name] = data, size, when(minute)
        self.count += 1

    def write(self):
        """Makes the file system with the usual program, and then writes all of it, front to back"""
        part = self.path.with_suffix(".part")
        try:
            for p, n in (part, self.sectors - self.first), (self.path, self.sectors):
                with open(p, "wb") as f:
                    f.truncate(n * SECTOR)
            tool = ["mkfs.exfat", "-c", f"{self.csize >> 10}K"] if self.ex else ["mkfs.fat", "-F", "32", "-s", str(self.csize // SECTOR)]
            subprocess.run([*tool, str(part)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.fd = os.open(self.path, os.O_RDWR)
            self.base = self.first * SECTOR
            move(part, self.fd, self.base)
        finally:
            part.unlink(missing_ok=True)
        if self.first:
            kind = 7 if self.ex else 12
            entry = struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", kind, b"\xfe\xff\xff", self.first, self.sectors - self.first)
            os.pwrite(self.fd, bytes(446) + entry + bytes(48) + b"\x55\xaa", 0)
        b = os.pread(self.fd, SECTOR, self.base)
        if self.ex:
            self.fat, self.fats = struct.unpack_from("<I", b, 80)[0] * SECTOR, [0]
            self.data, self.clusters, root = struct.unpack_from("<III", b, 88)
        else:
            reserved, copies = struct.unpack_from("<HB", b, 14)
            all_, length, root = (struct.unpack_from("<I", b, o)[0] for o in (32, 36, 44))
            self.fat, self.fats = reserved * SECTOR, [i * length * SECTOR for i in range(copies)]
            self.data = reserved + copies * length
            self.clusters = (all_ - self.data) // (self.csize // SECTOR)
        self.data = self.base + self.data * SECTOR - 2 * self.csize
        self.next = root + 1  # what the program has made lies before that
        self.folder(self.top, root, 0, [root])
        self.settle()
        os.close(self.fd)

    def take(self, n):
        c = self.next
        self.next += n
        if self.next > self.clusters + 2:
            raise ValueError("the card is full")
        return c

    def link(self, chain):
        """a chain of single clusters in the table"""
        for c, to in zip(chain, chain[1:] + [0xFFFFFFFF if self.ex else 0x0FFFFFFF]):
            for f in self.fats:
                os.pwrite(self.fd, struct.pack("<I", to), self.base + self.fat + f + c * 4)

    def row(self, start, n):
        """the same for n of them in a row"""
        table = array("I", range(start + 1, start + n))
        table.append(0x0FFFFFFF)
        for f in self.fats:
            os.pwrite(self.fd, table.tobytes(), self.base + self.fat + f + start * 4)

    def folder(self, what, start, up, chain):
        """Writes all that is in a folder, and returns the clusters that it takes"""
        fd, size, data = self.fd, self.csize, self.data
        entry, take = self.entry_ex if self.ex else self.entry, self.take
        b = bytearray()
        if start == chain[0] and not up:
            old = os.pread(fd, 4096, data + start * size)
            while old[len(b)]:  # what the root begins with
                b += old[len(b):len(b) + 32]
        elif not self.ex:
            b += self.entry(".", DIR, start, 0, 0, 0) + self.entry("..", DIR, 0 if up == self.top_at else up, 0, 0, 0)
        if not up:
            self.top_at = start
        for i, (name, is_) in enumerate(what.items()):
            if isinstance(is_, dict):
                inside = [take(1)]
                inside = self.folder(is_, inside[0], start, inside)
                whole = inside[-1] - inside[0] == len(inside) - 1
                b += entry(name, DIR, inside[0], len(inside) * size, whole, when(0), i)
            else:
                body, length, date = is_
                if callable(body):
                    body, length = body()
                length = len(body) if length is None else length
                n = -(-length // size)
                c = take(n) if n else 0
                if body:
                    os.pwrite(fd, body, data + c * size)
                if n and not self.ex:
                    self.row(c, n)
                b += entry(name, ARC, c, length, True, date, i)
            if len(b) > len(chain) * size:
                chain.append(take(1))
        for i, c in enumerate(chain):
            os.pwrite(fd, b[i * size:i * size + size], data + c * size)
        if not self.ex or not up or chain[-1] - chain[0] != len(chain) - 1:
            self.link(chain)
        return chain

    @staticmethod
    def entry_ex(name, attr, start, size, whole, date, i=0):
        raw = name.encode("utf-16-le", "surrogatepass")
        h = 0
        for x in upper(name).encode("utf-16-le", "surrogatepass"):
            h = ((h & 1) << 15 | h >> 1) + x & 0xFFFF
        k = -(-len(raw) // 30)
        b = struct.pack("<BBHHHIII12xBBBBHHQIIQ", 0x85, 1 + k, 0, attr, 0, date, date, date,
                        0xC0, 3 if start and whole else 1, 0, len(raw) // 2, h, 0, size, 0, start, size)
        b += b"".join(b"\xc1\0" + raw[j:j + 30] for j in range(0, len(raw), 30))
        b += bytes(-len(b) % 32)
        c = 0
        for x in b[:2] + b[4:]:
            c = ((c & 1) << 15 | c >> 1) + x & 0xFFFF
        return b[:2] + struct.pack("<H", c) + b[4:]

    @staticmethod
    def entry(name, attr, start, size, whole, date, i=0):
        b = b""
        if name in (".", ".."):
            short = name.encode().ljust(11)
        else:
            end = "" if attr & DIR else name.rpartition(".")[2].upper()
            short = f"{i:06X}~1".encode() + "".join(c for c in end if c.isascii() and c.isalnum())[:3].ljust(3).encode()
            total = 0
            for x in short:
                total = ((total & 1) << 7 | total >> 1) + x & 0xFF
            raw = name.encode("utf-16-le", "surrogatepass")
            raw += b"\0\0" if len(raw) % 26 else b""
            raw += b"\xff" * (-len(raw) % 26)
            k = len(raw) // 26
            for j in range(k, 0, -1):
                p = raw[(j - 1) * 26:j * 26]
                b += bytes([j | 0x40 * (j == k)]) + p[:10] + bytes([0x0F, 0, total]) + p[10:22] + b"\0\0" + p[22:]
        return b + short + struct.pack("<BBBHHHHHHHI", attr, 0, 0, 0, 0, 0, start >> 16, date & 0xFFFF, date >> 16, start & 0xFFFF, 0 if attr & DIR else size)

    def settle(self):
        """How much is in use"""
        used = self.next - 2
        if self.ex:
            root = os.pread(self.fd, 4096, self.data + self.top_at * self.csize)
            at = next(i for i in range(0, 4096, 32) if root[i] == 0x81)
            bitmap = struct.unpack_from("<I", root, at + 20)[0]
            for i in range(0, used // 8, 1 << 20):
                os.pwrite(self.fd, b"\xff" * min(1 << 20, used // 8 - i), self.data + bitmap * self.csize + i)
            os.pwrite(self.fd, bytes([(1 << used % 8) - 1]), self.data + bitmap * self.csize + used // 8)
            os.pwrite(self.fd, bytes([used * 100 // self.clusters]), self.base + 112)
        else:
            os.pwrite(self.fd, struct.pack("<II", self.clusters - used, self.next - 1), self.base + SECTOR + 488)
        self.free = (self.clusters - used) * self.csize


def move(src, dst, at):
    """Copies what is there, and leaves out the holes"""
    with open(src, "rb") as f:
        o = 0
        while True:
            try:
                o = os.lseek(f.fileno(), o, os.SEEK_DATA)
            except OSError:
                return
            end = os.lseek(f.fileno(), o, os.SEEK_HOLE)
            while o < end:
                b = os.pread(f.fileno(), min(1 << 20, end - o), o)
                if any(b):
                    os.pwrite(dst, b, at + o)
                o += len(b)


# ---------- songs ----------

WORDS = """Love Night Day Blue Fire Rain Heart Time Road Dream Light Dark Sun Cloud River Ocean Mountain Sky Star Wind Summer Winter Dance Song Life World
Girl Boy Baby Angel Devil Gold Silver Stone Glass City Street Train Car Home House Door Window Mirror Shadow Smoke Water Snow Flower Rose Yellow Island Jungle
Kingdom Letter Queen Under Victory Zero Universe Echo Paper Violet Xylophone""".split()
FIRST = """Anna Ben Carla David Elena Frank Greta Henry Ines Jack Karin Leo Maria Nils Olga Paul Quentin Rosa Simon Tina Ulrich Vera Walter Xenia Yusuf Zoe
Björk Édith Øyvind Šárka Ángel Çetin""".split()
LAST = """Adams Brown Clark Dixon Evans Fisher Garcia Hughes Ivanov Jones King Lopez Miller Novak Olsen Parker Quinn Rossi Smith Taylor Usher Vega White Xu Young
Zimmer Müller Señor Håkansson Dvořák""".split()
FAR = ["Кино", "Аквариум", "Земфира", "Μίκης Θεοδωράκης", "Χάρις Αλεξίου", "周杰倫", "王菲", "宇多田ヒカル", "久石譲", "방탄소년단", "아이유", "فيروز", "أم كلثوم", "עפרה חזה"]
KINDS_OF_MUSIC = """Rock Pop Jazz Classical Electronic Metal Folk Country Blues Reggae Soul Funk Disco House Techno Ambient Punk Ska Latin Opera Soundtrack""".split()


def collection(songs=200000, albums=15000, artists=6000, one=20000, seed=1, genres=None):
    """Each song: its path, its title, artist, album artist ("" = none), album, genre, track, and the number of its album. The songs that lie
    in one folder come last. Names are as unlike as those in real collections: many albums are called "Live"."""
    r = random.Random(seed)
    kinds = KINDS_OF_MUSIC + [f"{a} {b}" for a in ("Alternative", "Classic", "Progressive", "Indie", "Early", "Modern") for b in KINDS_OF_MUSIC]
    kinds = (kinds + [f"{w} {k}" for w in WORDS for k in KINDS_OF_MUSIC])[:genres or len(kinds)]
    names, known = [], set()
    while len(names) < artists:
        n = r.randrange(20)
        name = (f"{r.choice(FIRST)} {r.choice(LAST)}" if n < 9 else f"The {r.choice(WORDS)} {r.choice(WORDS)}s" if n < 13 else f"{r.choice(WORDS)} {r.choice(WORDS)}"
                if n < 17 else f"{r.choice(FAR)} {len(names)}" if n < 18 else f"{r.choice(WORDS)} {r.randrange(1, 1000)}")
        if n < 17 and artists > 1000:
            name += r.choice(("", " Band", " Trio", " Orchestra", " Project", f" & {r.choice(FIRST)}", f" {r.randrange(2, 99)}"))
        if upper(name) not in known:
            known.add(upper(name))
            names.append(name)
    weights = list(accumulate(1 / (i + 20) for i in range(artists)))  # a few have made many albums
    per = songs - min(one, songs)
    whose = names[:albums] + r.choices(names, cum_weights=weights, k=max(albums - artists, 0))
    whose.sort(key=names.index) if artists < 1000 else whose.sort(key={n: i for i, n in enumerate(names)}.__getitem__)
    before, folders = None, set()
    for a, artist in enumerate(whose):
        n = per * (a + 1) // len(whose) - per * a // len(whose)
        album = r.choice(("Live", "Greatest Hits", "Unplugged")) if r.randrange(12) == 0 else f"{r.choice(WORDS)} {r.choice(('of', 'and', 'in the', 'without'))} {r.choice(WORDS)}"
        folders = folders if artist == before else set()
        before = artist
        folder = album if r.randrange(3) else f"{album} ({r.randrange(1960, 2026)})"
        while upper(folder) in folders:
            folder += " II"
        folders.add(upper(folder))
        genre, mixed = r.choice(kinds), r.randrange(25) == 0
        path = f"/Music/{artist}/{folder}" if a % 50 else f"/Music/{artist}/Albums/{folder}/CD {a % 3 + 1}"
        for t in range(1, n + 1):
            title = " ".join(r.choices(WORDS, k=r.randrange(1, 5)))
            by = r.choice(names) if mixed else artist
            yield f"{path}/{t:02} {title}", title, by, artist if mixed else "", album if folder[-1] != "I" else folder, genre, t, a
    for i in range(min(one, songs)):
        title = " ".join(r.choices(WORDS, k=r.randrange(1, 5)))
        artist = r.choice(names)
        yield f"/Music/All my singles/{artist} - {title} {i}", f"{title} {i}", artist, "", f"Single {i // 10}", r.choice(kinds), 0, albums + i


def ending(of):
    return ".wav" if not of % 8 else (".mp3", ".mp3", ".mp3", ".flac", ".m4a" if of % 2 else ".ogg")[of % 5]


def song(i, title, artist, band, album, genre, track, of):
    """What is in the file of a song, and how long that is if it ends with zeros. Most have hardly any sound"""
    said = {k: v for k, v in dict(title=title, artist=artist, band=band, album=album, genre=genre, track=str(track or "")).items() if v}
    kind = ending(of)
    if kind == ".wav":
        b, sound = wav({}, b"", first=True, tag=id3v2(said)), (120 + i * 7 % 180) * 176400
        return b[:4] + struct.pack("<I", len(b) - 8 + sound) + b[8:-4] + struct.pack("<I", sound), len(b) + sound
    if kind == ".mp3":
        return id3v2(said, 3 + of % 2, sound=FRAMES), None
    return {".flac": flac, ".m4a": m4a, ".ogg": ogg}[kind](said), None


def fill(card, lists=(), **k):
    """A collection goes onto a card. Returns what each song is called, by its path. lists: so many songs are in playlists, one after the other"""
    said, folders = {}, set()
    for i, (path, *is_) in enumerate(collection(**k)):
        path += ending(is_[-1])
        card.add(path, lambda i=i, is_=is_: song(i, *is_), minute=i // 7)
        said[path] = is_
        folder = path[:path.rindex("/")]
        if is_[-1] % 3 == 0 and is_[5] and folder not in folders:  # every third album has a cover
            folders.add(folder)
            card.add(folder + "/cover.jpg", picture(120, 120, is_[-1] % 24), minute=i // 7)
    names = sorted(said, key=lambda p: hash_of(p))
    heard = sorted(names, key=lambda p: not p.endswith(".wav"))  # first those with some minutes of sound
    for name, which, n in zip(("Favorites", "Everything", "All of it"), (heard, heard, names), lists):
        card.add(f"/Music/{name}.m3u8", "".join(p + "\n" for p in which[:n]).encode())
    return said


def hash_of(s):
    return zlib.crc32(s.encode())


def odd(card):
    """Names that are as long as they can be, or strange, and folders in folders. Returns the songs that can be played: a path has 255 bytes"""
    b, fine = id3v2(dict(title="An odd one"), 3, sound=FRAMES), []
    for name in ("x" * 251, "\u97f3" * 251, "\u0436" * 120, " in front", "#hash", "100% & more; or [less] {all}", "two..dots", "\U0001f3b5 note", "e\u0301 in two",
                 "tail of 63 letters " + "y" * 44, ".hidden", "CON", "~1"):
        card.add(f"/Music/Odd names/{name}.mp3", b)
        if len(f"/Music/Odd names/{name}.mp3".encode()) < 256 and name[0] != ".":
            fine.append(f"/Music/Odd names/{name}.mp3")
    path = "/Music/Folders in folders"
    for i in range(40):
        path += f"/{i:02} further in"
        card.add(f"{path}/song {i}.mp3", b)
        if len(f"{path}/song {i}.mp3") < 256:
            fine.append(f"{path}/song {i}.mp3")
    return fine


PICTURES = {}


def picture(w, h, colour=0):
    if (w, h, colour) not in PICTURES:
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:d=1:r=1,hue=h={colour * 15}", "-frames:v", "1", "-q:v", "20", f"{d}/a.jpg"], check=True)
            PICTURES[w, h, colour] = Path(d, "a.jpg").read_bytes()
    return PICTURES[w, h, colour]


def photos(card, n, to="/Photos"):
    """n pictures in folders of a thousand, all the same one of 64 x 48"""
    for i in range(n):
        card.add(f"{to}/{2000 + i // 12000}-{i // 1000 % 12 + 1:02}/IMG_{i:05}.JPG", picture(64, 48), minute=i * 9)


def others(card, size):
    """What is no music: files as large as a card can have them, so many bytes. What is added after them lies behind them"""
    for i in range(size >> 32):
        card.add(f"/Other/{i}.bin", size=(1 << 32) - 1)


def whole(card, pictures=0, other=0, **k):
    """All that a listener may have on a card: songs, three playlists, odd names, pictures"""
    others(card, other)
    said = fill(card, lists=(k["songs"] // 100, k["songs"] // 10, k["songs"]), **k)
    odd(card)
    photos(card, pictures)
    card.write()
    return said


def main(path, *said):
    k = dict(size=2000, cluster=256, fs="exfat", first=131072, songs=200000, albums=15000, artists=6000, one=20000, photos=0, seed=1, other=0)
    for s in said:
        name, _, v = s.partition("=")
        if name not in k:
            sys.exit(__doc__)
        k[name] = v if name == "fs" else int(v)
    card = Card(path, k["size"] * 10**9, k["cluster"], k["fs"], k["first"])
    whole(card, k["photos"], k["other"] * 10**9, **{n: k[n] for n in ("songs", "albums", "artists", "one", "seed")})
    print(f"{path}: {card.count} files, {card.free / 1e9:.1f} of {card.sectors * SECTOR / 1e9:.1f} GB are free, {os.stat(path).st_blocks / 2048:.0f} MB on this computer")


if __name__ == "__main__":
    main(*sys.argv[1:]) if len(sys.argv) > 1 else sys.exit(__doc__)
