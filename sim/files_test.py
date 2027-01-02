#!/usr/bin/env python3
"""Files: everything it does with files, through its real screens, on cards of every kind and on the built-in storage. After
each check both file systems have to be in order (fat.py) and everything that was not meant untouched, byte for byte.
The cut checks take the log of all writes and put the storages together as they were after each single one, as if the battery
had gone empty or the card had been pulled out there; the next start has to put that in order.
files_test.py [part of a name]...   JOBS processes at a time (4). FULL=1: a cut after every write instead of some, every
song at every speed of the storage, and really 4.6 GB: 40 minutes for one processor."""
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
from array import array
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import fat
from rows import APPS, ENTRY, IN_SONG, ROW, names
from wakes import chip

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
FULL = os.environ.get("FULL", "0") != "0"
TO_FILES = "wait:3000," + "next,wait:60," * 3 + "play,wait:300,expect:screen=11," + "next,wait:60," * ENTRY["files"] + "play,wait:300,expect:screen=12,"
TO_SETTINGS = "wait:3000," + "next,wait:60," * 5 + "play,wait:300,expect:screen=6,"
PROGRAM = {n.lower(): i for i, n in enumerate(names(APPS, "APP"))}  # also those that are not in More
CARD, OWN = 0, 1
KEPT = {"/A02OS.CFG", "/A02OS.CLK", "/A02OS.ALM", "/A02OS.PIC", "/A02OS.PLC", "/A02OS.PUL", "/A02OS.VID", "/A02OS.STP", "/A02BOOKS.CFG", "/LIBRARY.IDX"}  # what the player writes by itself..
OURS = set(KEPT)  # ..and is no matter of Files


# ---- the storages

def make(path, kind, mb, cluster=None, sector=512, start=2048, gpt=False, name=None):
    """An empty one. start: with a partition there, as cards have it; 0 without. gpt: with the newer kind of partition table"""
    with open(path, "wb") as f:
        f.truncate(mb << 20)
    part = f"{path}.part" if start else str(path)
    if start:
        with open(part, "wb") as f:
            f.truncate((mb << 20) - start * 512 - gpt * 40960)
    if kind == "exfat":
        cmd = ["mkfs.exfat", "-c", str(cluster or 4096), part]
    else:
        cmd = ["mkfs.fat", "-F", kind[3:], "-S", str(sector), "-s", str((cluster or sector) // sector), part]
    r = subprocess.run(cmd + (["-L" if kind == "exfat" else "-n", name] if name else []), capture_output=True, text=True)
    assert not r.returncode, r.stdout + r.stderr
    if start:
        n = (mb << 11) - start
        with open(part, "rb") as old, open(path, "r+b") as new:  # only where something is: of 2 TB nearly nothing is
            at, end = 0, os.path.getsize(part)
            while at < end:
                try:
                    at = os.lseek(old.fileno(), at, os.SEEK_DATA)
                except OSError:  # nothing more
                    break
                hole = os.lseek(old.fileno(), at, os.SEEK_HOLE)
                while at < hole:
                    piece = os.pread(old.fileno(), min(hole - at, 1 << 20), at)
                    if any(piece):
                        new.seek(start * 512 + at), new.write(piece)
                    at += len(piece)
        with open(path, "r+b") as f:
            f.seek(446)
            if gpt:
                subprocess.run(["sfdisk", "-q", path], input=f"label: gpt\nstart={start}, size={n - 80}, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n", text=True, check=True, capture_output=True)
            else:
                f.write(struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 7 if kind == "exfat" else 12, b"\xfe\xff\xff", start, n) + bytes(48) + b"\x55\xaa")
        os.remove(part)
    v = fat.Volume(fat.opened(path))
    assert v.kind.lower() == kind, f"{v.kind} instead of {kind}: the wrong number of clusters"
    return v


SMALL = {"fat12": ("fat12", 3), "fat16": ("fat16", 12), "fat32": ("fat32", 36), "exfat": ("exfat", 6), "own": ("fat32", 72, 1024, 1024, 0)}


def small(path, kind):
    return make(path, *SMALL[kind])


def fill(v, tree, **how):
    for p, c in tree.items():
        v.add(p, c, **how)
    v.settle()
    wrong = v.check()
    assert not wrong, wrong


def tree(rnd=None):
    """Something of everything: a few folders, files of no and any length, names of every kind"""
    rnd = rnd or random.Random(5)
    b = lambda n: rnd.randbytes(n)
    return {"/Music": None, "/Music/Album": None, "/Music/Album/01 One.mp3": b(5000), "/Music/Album/02 Two with a name that is quite long.mp3": b(1024),
            "/Music/Album/Empty.txt": b"", "/Music/Album/Inside": None, "/Music/Album/Inside/Deep.ogg": b(700), "/Music/Album/Inside/Nothing here": None,
            "/Music/Other": None, "/Music/Other/x.wav": b(2600), "/Photos": None, "/Photos/Å 漢字 \U0001f3b5.jpg": b(1500), "/Zebra.txt": b(9000), "/NOTES.TXT": b(33)}


def largest(what, files):
    """The folder with most in it, and all files. One that is to be moved is not called Music: that stays in its place (FIXED)"""
    if what != "move":
        return "/Music", files
    return "/Mine", {p.replace("/Music", "/Mine", 1): c for p, c in files.items()}


# ---- the way there

def order(names):
    def key(s):
        return [(0, int(x), "") if x.isdigit() else (1, 0, x.lower()) for x in re.split(r"(\d+)", s) if x]
    return sorted(names, key=lambda s: (key(s), s.encode()))


def under(files, folder, dirs):
    n = len(folder.rstrip("/")) + 1
    return order(p[n:] for p, c in files.items() if p.startswith(folder.rstrip("/") + "/") and "/" not in p[n:] and (c is None) == dirs)


def up(p):
    return p.rsplit("/", 1)[0] or "/"


KNOWN = (".mp3", ".m3u", ".m3u8", ".pls", ".wav", ".flac", ".ogg", ".wma", ".ape", ".m4a", ".jpg", ".bmp", ".txt", ".epub", ".avi", ".amv")
UNKNOWN = ("cover.bmp", "cover.jpg", "folder.jpg", "radio.txt", "theme.txt")  # neither photos nor books: is_kind()
W = "wait:60,"
ENDS = {"copy": "Copied$", "move": "Moved$", "delete": "Deleted$"}
SEEN = "wait:2700,"  # it says so for two seconds


MENU = ["open", "copy", "move", "name", "delete", "details"]  # of a file or folder that can be opened, on a storage that can be written
# What the player finds only under its name and in its place: it is neither moved nor called otherwise
FIXED = ["/Music", "/Photos", "/Videos", "/Books", "/REC", "/Style", "/Radio.txt", "/Music/Favorites.m3u8", "/Style/theme.txt", "/Style/wallpaper.bmp", "/Style/wallpaper before.bmp", "/Style/boot.bmp"]


def can_open(path, c):
    """Does its menu begin with Open? c: what is in the file, None = it is a folder"""
    name = path.rsplit("/", 1)[1].lower()
    return c is None or name.endswith(KNOWN) and name not in UNKNOWN


def in_menu(what):
    return "next,wait:200," + ("down," + W) * MENU.index(what) + "play,"


def downs(n):
    """So many rows down. More than twelve quick steps on end are taken for a button that is held, and the list goes faster then"""
    return "".join("down," + W + "wait:200," * (i % 12 == 11) for i in range(n))


class Pilot:
    """Finds the keys to press. files: what is on the card and in the built-in storage"""

    def __init__(self, *files, writable=(True, True)):
        self.files, self.store, self.folder, self.writable = files, CARD if files[CARD] is not None else OWN, None, writable

    def rows(self, store, folder, dirs_only=False):
        f = self.files[store]
        return under(f, folder, True) + ([] if dirs_only else under(f, folder, False))

    def into(self, store, path):
        """from the first page to where the folder or file is highlighted"""
        s = "" if store == self.store else "down," + W
        self.store = store
        s += "play,wait:200,"
        folder = "/"
        for name in path.strip("/").split("/")[:-1]:
            s += downs(self.rows(store, folder).index(name)) + "play,wait:200,"
            folder = folder.rstrip("/") + "/" + name
        self.folder, self.path = folder, path
        return s + downs(self.rows(store, folder).index(path.rsplit("/", 1)[1]))

    def menu(self, what):
        can = {**dict.fromkeys(MENU, self.writable[self.store]), "open": can_open(self.path, self.files[self.store][self.path]), "copy": any(self.writable), "details": True}
        return "next,wait:150," + ("down," + W) * [m for m in MENU if can[m]].index(what) + "play,wait:300,"

    def pick(self, what, store, folder):
        """The target: first the storage, the other one is proposed for a copy; then it begins in the same folder there"""
        at, here = self.store, self.folder
        if (what == "copy" or not self.writable[at]) and self.writable[not at] and self.files[not at] is not None:
            at = int(not at)
        s = f"expect:text={what.capitalize()} to$," + ("down," + W) * (at != store) + "play,wait:200,"
        while here != "/" and here not in self.files[store]:
            here = up(here)
        while not (folder + "/").startswith(here.rstrip("/") + "/"):
            s += "back,wait:200,"
            below, here = here.rsplit("/", 1)[1], up(here)
            s += ("m," + W) * (1 + self.rows(store, here, True).index(below))  # from the one it came out of to "Copy here"
        for name in folder[len(here.rstrip("/")):].strip("/").split("/") if folder != here else ():
            s += "down," + W + ("down," + W) * self.rows(store, here, True).index(name) + "play,wait:200,"
            here = here.rstrip("/") + "/" + name
        return s + "play,wait:400,"

    def do(self, what, store, path, to=None, folder="/", end=None, taken=None, called=None):
        """taken: the answer if there is something of that name; called: what it is said to be called there, at the end"""
        s = self.into(store, path) + self.menu(what)
        if what in ("copy", "move"):
            s += self.pick(what, to, folder)
        if taken:
            answers = ["Keep both"] + ["Only new ones"] * (what == "copy" and self.files[store][path] is None and self.files[to].get(folder.rstrip("/") + "/" + path.rsplit("/", 1)[1], 0) is None) + ["Not now"]
            s += "until:text=There is a,wait:100," + ("down," + W) * answers.index(taken) + "play,"
            if taken == "Not now":
                return s + "wait:1500,expect:screen=12,"
        if what == "delete":
            s += "until:text=Keep it$,wait:100,down," + W + "play,"
        return s + f"until:text={end or ENDS[what]}," + (f"expect:text={called}$," if called else "") + f"{SEEN}expect:screen=12,"


def before(steps):
    """without what comes once everything has been answered"""
    return steps[:steps.rindex("until:")]


def expected(files, what, store, path, to=None, folder="/", name=None):
    """What should be there afterwards"""
    new = [dict(f) if f is not None else None for f in files]
    item = {p: c for p, c in files[store].items() if p == path or p.startswith(path + "/")}
    if what in ("delete", "move"):
        for p in item:
            del new[store][p]
    if what in ("copy", "move"):
        base = folder.rstrip("/") + "/" + (name or path.rsplit("/", 1)[1])
        for p, c in item.items():  # no new name ends in a dot or a space, as other systems want it
            inside = p[len(path):]
            short = lambda s: "/".join(x.rstrip(". ") for x in s.split("/"))
            new[to][short(base) + (inside if what == "move" and to == store else short(inside))] = c
    return new


# ---- running

class Run:
    """A pair of storages in a folder of its own, and the simulator on them"""

    def __init__(self, d, card="fat32", own="own"):
        self.d = Path(d)
        self.img, self.own = str(self.d / "card.img"), str(self.d / "own.img")
        self.v = [small(self.img, card) if isinstance(card, str) else card and card(self.img), small(self.own, own) if isinstance(own, str) else own and own(self.own)]

    def files(self, places=(CARD, OWN)):
        return [v and {p: c for p, c in fat.Volume(v.card).files().items() if p not in OURS} for v in (self.v[i] for i in places)]

    def keep(self):
        """Both as they are now, for back()"""
        kept = [(p, p + ".was") for p, v in zip((self.img, self.own), self.v) if v]
        for p, was in kept:
            subprocess.run(["cp", "--sparse=always", p, was], check=True)
        return kept

    def back(self, kept):
        for p, was in kept:
            subprocess.run(["cp", "--sparse=always", was, p], check=True)
        there = [p for p, _ in kept]
        self.v = [fat.Volume(fat.opened(p)) if p in there else None for p in (self.img, self.own)]

    def go(self, steps, ok=True, **env):
        e = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", **{k: str(x) for k, x in env.items()}}
        if self.v[OWN]:
            e.update(BUILTIN=self.own, BUILTIN_WRITE=e.get("BUILTIN_WRITE", "0"))
            if not e["BUILTIN_WRITE"]:  # it can only be read
                del e["BUILTIN_WRITE"]
        r = subprocess.run([str(SIM), self.img if self.v[CARD] else "none", steps.rstrip(",")], capture_output=True, text=True, env=e, errors="replace")
        self.out = r.stdout + r.stderr
        if ok:
            assert not r.returncode, self.out[-1500:]
        return r.returncode

    def check(self, want=None, note=True, taped=()):
        """taped: something may have been recorded, on storages with files made of these pieces"""
        for i, v in enumerate(self.v):
            if not v:
                continue
            v = fat.Volume(v.card)
            wrong = v.check()
            if wrong and taped:
                wrong = not_recorded(v, wrong, taped)
            assert not wrong, f"{('card', 'built-in')[i]}: {wrong[:6]}"
            if note:
                assert not busy(v), "the note is still there"
        if want:
            differ(self.files(), want)


def not_recorded(v, wrong, pieces):
    """Without what is left of a recording that was cut off: what was written since the last time it was made safe is nobody's, or more
    than its file is long, and that is as it should be (recorder.c). A folder or a piece of one of the files is never excused."""
    if any(e.path == "/REC" for e in v.tree()):
        lost = [v.get(v.at(c), 64) for c in v.nobodys]
        if not any(b in pieces or b[:11] == b".          " or (b[0], b[32]) == (0x85, 0xc0) for b in lost):
            return [w for w in wrong if not (w.endswith("belong to nothing") or w.startswith("/REC/") and "clusters instead of" in w)]
    return wrong


def fsck(path, ex, start, size):
    """The computer's own program has nothing to say against the file system in these sectors, which it wants to have as a file of its own"""
    part = path + ".part"
    a, o = os.open(path, os.O_RDONLY), os.open(part, os.O_WRONLY | os.O_CREAT)
    os.ftruncate(o, size * 512)
    at = start * 512
    while at < (start + size) * 512:
        try:
            at = os.lseek(a, at, os.SEEK_DATA)
        except OSError:
            break
        end = min(os.lseek(a, at, os.SEEK_HOLE), (start + size) * 512)
        while at < end:
            c = os.pread(a, min(1 << 20, end - at), at)
            os.pwrite(o, c, at - start * 512)
            at += len(c)
    os.close(a)
    os.close(o)
    r = subprocess.run(["fsck.exfat", "-n", part] if ex else ["fsck.fat", "-n", part], capture_output=True, text=True)
    os.remove(part)
    assert not r.returncode and ("clean" in r.stdout if ex else "Free cluster" not in r.stdout), r.stdout + r.stderr


def busy(v):
    """Is something unfinished noted in front of the tables?"""
    v = fat.Volume(v.card)
    at = v.fat_at * v.ss - v.ss if v.kind in ("FAT32", "exFAT") else -v.ss
    return v.base + at >= 0 and v.get(at, 4) == b"BUSY"


def differ(have, want):
    for i, (a, b) in enumerate(zip(have, want)):
        if a == b:
            continue
        bad = [f"gone: {p}" for p in b.keys() - a.keys()] + [f"too much: {p}" for p in a.keys() - b.keys()] + [f"changed: {p}" for p in a if p in b and a[p] != b[p]]
        raise AssertionError(f"{('card', 'built-in')[i]}: {bad[:6]}")


CHECKS = {}


def check(name):
    def add(f):
        CHECKS[name] = f
        return f
    return add


# ---- each thing once, everywhere

JOBS = {
    "copy to the player": ("copy", CARD, "/Music/Album", OWN, "/Music"),
    "copy to the card": ("copy", OWN, "/Music/Album", CARD, "/"),
    "copy on the card": ("copy", CARD, "/Music/Album", CARD, "/Photos"),
    "copy one file": ("copy", CARD, "/Photos/Å 漢字 \U0001f3b5.jpg", CARD, "/Music/Album/Inside"),
    "move on the card": ("move", CARD, "/Music/Album", CARD, "/Photos"),
    "move one file": ("move", CARD, "/Zebra.txt", CARD, "/Music"),
    "move to the player": ("move", CARD, "/Music/Album", OWN, "/"),
    "move to the card": ("move", OWN, "/Photos/Å 漢字 \U0001f3b5.jpg", CARD, "/Music"),
    "move in the player": ("move", OWN, "/Music/Album", OWN, "/"),
    "delete on the card": ("delete", CARD, "/Music/Album"),
    "delete one file": ("delete", CARD, "/Zebra.txt"),
    "delete in the player": ("delete", OWN, "/Music"),
}


def start(d, kind, name):
    r = Run(d, kind)
    fill(r.v[CARD], tree())
    fill(r.v[OWN], {p: c for p, c in tree(random.Random(6)).items() if not (name == "copy to the player" and p.startswith("/Music/Album"))
                    and not (name == "move to the card" and p.startswith("/Zebra"))})
    for v in r.v:
        v.remains()
    return r


for kind in ("fat12", "fat16", "fat32", "exfat"):
    for name, job in JOBS.items():
        @check(f"{kind}: {name}")
        def once(d, kind=kind, name=name, job=job):
            r = start(d, kind, name)
            files = r.files()
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(expected(files, *job))


# ---- players without a card, and cards of a rarer kind

ODD = {
    "no card": (None, "own", (True, True), {"copy": ("copy", OWN, "/Music/Album", OWN, "/Photos"), "copy one file": ("copy", OWN, "/Zebra.txt", OWN, "/Music/Other"),
                "move": ("move", OWN, "/Music/Album", OWN, "/"), "delete": ("delete", OWN, "/Music")}),
    "no built-in storage": ("fat32", None, (True, True), {"copy": ("copy", CARD, "/Music/Album", CARD, "/Photos"), "move": ("move", CARD, "/Music/Album", CARD, "/"), "delete": ("delete", CARD, "/Music")}),
    "built-in storage read-only": ("exfat", "own", (True, False), {"copy to the card": ("copy", OWN, "/Music/Album", CARD, "/Photos"), "copy": ("copy", CARD, "/Zebra.txt", CARD, "/Music")}),
    "GPT, exFAT": (lambda p: make(p, "exfat", 12, 4096, gpt=True), "own", (True, True), JOBS),
    "GPT, FAT32": (lambda p: make(p, "fat32", 40, 512, gpt=True), "own", (True, True), JOBS),
    "no partition table, FAT32": (lambda p: make(p, "fat32", 40, 512, start=0), "own", (True, True), JOBS),
    "no partition table, exFAT": (lambda p: make(p, "exfat", 12, 4096, start=0), "own", (True, True), JOBS),
    "no partition table, FAT16": (lambda p: make(p, "fat16", 12, 512, start=0), "own", (True, True), JOBS)}


for kind in ODD:
    @check(kind)
    def odd(d, kind=kind):
        card, own, writable, jobs = ODD[kind]
        for name, job in jobs.items():
            r = Run(d, card, own)
            for s in CARD, OWN:
                if r.v[s]:
                    fill(r.v[s], {p: c for p, c in tree(random.Random(5 + s)).items() if s == job[1] or not p.startswith(("/Music/Album", "/Zebra"))})
            files = r.files()
            try:
                r.go(TO_FILES + Pilot(*files, writable=writable).do(*job), **({} if writable[OWN] else {"BUILTIN_WRITE": ""}))
                r.check(expected(files, *job))
            except AssertionError as e:
                raise AssertionError(f"{name}: {e}")
        return f"{len(jobs)} jobs"


@check("the checker itself")
def checker(d):
    """It reads what others have made and the other way round, and it sees every kind of damage"""
    kinds, seen = {"fat12": ("fat12", 8, 4096), "fat16": ("fat16", 40, 2048), "fat32": ("fat32", 64), "exfat": ("exfat", 64)}, 0
    rnd = random.Random(1)
    for kind, how in kinds.items():
        path = f"{d}/{kind}.img"
        v = make(path, *how, start=0)
        want = {"/Music": None, "/Music/A long folder name": None, "/Nothing.txt": b"", "/Other": None, "/Other/one.txt": rnd.randbytes(50000), "/Other/two.txt": rnd.randbytes(50000)}
        want.update({f"/Music/A long folder name/Song number {i} \u00e4\u4e2d.mp3": rnd.randbytes(rnd.randrange(1, 20000)) for i in range(60)})
        for i, (p, c) in enumerate(want.items()):
            v.add(p, c, scattered=1 + i % 3) if c else v.add(p, c)
        v.settle()
        assert not v.check() and v.files() == want, v.check()
        r = subprocess.run(["fsck.exfat" if v.ex else "fsck.fat", "-n", path], capture_output=True, text=True)
        assert not r.returncode, r.stdout + r.stderr
        r = subprocess.run([str(SIM), path, "ls"], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
        assert len(r.stdout.splitlines()) >= len(want), r.stdout + r.stderr
        whole = Path(path).read_bytes()

        def there(name):
            return next(e for e in v.tree() if e.path == name)

        def freed():
            c = v.chain(*(lambda e: (e.start, e.whole, e.size))(there("/Other/two.txt")))[1]
            v.bit(c, 0) if v.ex else v.fat_set(c, 0)

        def gone():
            e = there("/Other/one.txt")
            at, last = v.entry_at(e.parent, e.place), False
            while not last:
                b = bytearray(v.get(at, 32))
                last = b[0] == 0x85 if v.ex else b[11] & 0x3F != 0x0F
                b[0] = b[0] & 0x7F if v.ex else 0xE5
                v.put(at, b)
                at += 32

        def letter():
            e = there("/Other/one.txt")
            at = v.entry_at(e.parent, e.place) + (66 if v.ex else 13)
            v.put(at, bytes([v.get(at, 1)[0] ^ 1]))

        damage = {
            "a cluster of nobody": lambda: v.allot([v.take(1)[0]]),
            "a used cluster marked free": freed,
            "two files on one chain": lambda: v.change(there("/Other/one.txt"), start=there("/Other/two.txt").start, flags=1 if v.ex else None),
            "longer than its chain": lambda: v.change(there("/Other/two.txt"), size=50000 + 40 * v.size),
            "shorter than its chain": lambda: v.change(there("/Other/two.txt"), size=1),
            "an entry gone, its chain left": gone,
            "a letter of a long name": letter,
            "something behind the end of a folder": lambda: v.put(v.at(v.chain(*(lambda e: (e.start, e.whole, e.size))(there("/Other")))[-1]) + v.size - 32, b"OLD"),
        }
        if v.ex:
            damage["the boot sector"] = lambda: v.put(200, b"\x01")
        else:
            damage["the second table"] = lambda: v.put((v.fat_at + v.fat_len) * v.ss + 60, b"\x55")
            damage["the way back from a folder"] = lambda: v.put(v.at(there("/Other").start) + 26, b"\x09\x00")
        if kind == "fat32":
            damage["how much is free"] = lambda: v.put(v.ss + 488, struct.pack("<I", 5))
        for name, do in damage.items():
            Path(path).write_bytes(whole)
            v = fat.Volume(fat.opened(path))
            do()
            assert v.check(), f"{kind}: {name} is not seen"
            seen += 1
        os.remove(path)
    return f"{seen} kinds of damage"


@check("a program that cannot be read")
def no_program(d):
    """All of them, one of those that Files opens, or a part of Files itself: it is said, and nothing has changed"""
    r = Run(d)
    fill(r.v[CARD], tree())
    files, keep = r.files(), r.keep()
    r.go(TO_FILES.replace("expect:screen=12,", "") + "expect:screen=11,expect:text=Can't open: try again", NOPROGRAM=1)
    gone, again = "wait:300,expect:screen=11,expect:text=Can't open: try again,wait:2500,", "play,wait:600,expect:screen=12,expect:text=Files$,play,wait:300,expect:text=Zebra"
    for nth, steps in enumerate(("", "play,", "play,wait:300,back,", "play,wait:300,back,wait:300,play,")):  # by turns the one for storages and the one for folders
        r.go(TO_FILES.replace("expect:screen=12,", "") + steps + gone + again, NOPART=1 + nth)
    for nth in 3, 4:  # coming back from another program
        r.go(TO_FILES + "play,wait:300,next,wait:300,m,wait:100,play,wait:600,expect:text=Details$,back," + gone + again, NOPART=nth)
    r.go(TO_FILES + "play,wait:300,cardout,wait:4200," + gone.replace("wait:300,", "", 1) + "play,wait:600,expect:text=No card$", NOPART=3)
    p = lambda *job: Pilot(*files).do(*job)
    r.go(TO_FILES + p("delete", CARD, "/Zebra.txt").split("until:")[0] + "expect:text=Can't open: try again,wait:1500,expect:screen=12,expect:text=Zebra", NOPROGRAM=10 + PROGRAM["fileask"])
    r.go(TO_FILES + before(p("delete", CARD, "/Zebra.txt")) + "until:text=Can't open: try again,wait:1500,expect:screen=12,expect:text=Zebra", NOPROGRAM=10 + PROGRAM["filejob"])
    r.go(TO_FILES + "next,wait:200,down,wait:60,play,wait:300,expect:text=Can't open: try again,wait:1500,expect:screen=12,expect:text=Check card", NOPROGRAM=10 + PROGRAM["card"])
    r.check(files)
    r.back(keep)
    r.go(TO_FILES + before(p("delete", CARD, "/Music")) + "wait:300", ok=False)  # the power goes in the middle
    assert busy(r.v[CARD]), "it is not in the middle"
    r.go(TO_FILES + "until:text=Can't open: try again,wait:3000,expect:screen=12,expect:text=Files,play,wait:300,expect:text=Music,back,wait:300,back,wait:300,expect:screen=11", NOPROGRAM=10 + PROGRAM["filejob"])
    r.go("wait:4000," + "expect:notext=Card ready,wait:400," * 12, NOPROGRAM=10 + PROGRAM["filejob"])  # once is enough
    r.go("wait:3500")
    r.check()


# ---- the alarm and the radio

COMES = "clock:2026-12-29 06:59:59" + chip("2026-12-29 07:00", 0) + ","  # in a second
RINGS = COMES + "until:rings=1,wait:1500,"
SILENT = "ladder:560,wait:1300,ladder:837,until:rings=0,wait:3500,expect:screen=12,"  # Back held: it is off, and what was open comes again


@check("an alarm in between")
def alarm(d):
    """It takes the place of whatever is open. Afterwards Files is at the same place, and says so if any work was cut short."""
    r = Run(d, lambda p: make(p, "fat32", 100, 1024))
    t = {**tree(), "/Long.txt": random.Random(8).randbytes(200000)}
    fill(r.v[CARD], t)
    fill(r.v[OWN], tree(random.Random(6)))
    files, keep, ring = r.files(), r.keep(), RINGS + SILENT
    song = "/Music/Album/02 Two with a name that is quite long.mp3"
    out = "back,wait:300," * 3 + "expect:text=Files$,back,wait:300,expect:screen=11"
    # what is on show in files.c: the first page, that of a card, a folder, the menu, and where to
    r.go(TO_FILES + ring + "expect:text=Files$,back,wait:300,expect:screen=11")
    r.go(TO_FILES + "next,wait:300," + ring + "expect:text=Files$,back,wait:300,expect:screen=11")
    to = "next,wait:200,down,wait:60,play,wait:400,"  # the page that asks for the storage, the folder there, and the one above it
    for more in "", "next,wait:200,", to, to + "play,wait:300,", to + "play,wait:300,back,wait:200,":
        r.go(TO_FILES + Pilot(*files).into(CARD, song) + more + ring + "expect:text=Album$,next,wait:200,expect:text=02 Two with,back,wait:300," + out)
    r.go(TO_FILES + Pilot(*files).into(OWN, "/Music/Album") + ring + "expect:text=Music$,next,wait:200,expect:text=Album$,back,wait:300,back,wait:300,back,wait:300,expect:text=Files$,back,wait:300,expect:screen=11")
    # a question, and counting
    p = Pilot(*files)
    ask = TO_FILES + p.into(CARD, "/Music/Album") + p.menu("delete")
    r.go(ask + "until:text=Keep it$," + ring + "expect:text=Music$,expect:notext=Keep it$,next,wait:200,expect:text=Album$")
    r.go(ask.removesuffix("play,wait:300,") + COMES + "play,until:rings=1,wait:1500," + SILENT + "expect:text=Music$,expect:notext=Keep it$", SECTOR=300000)
    r.check(files)
    # work, at some moments
    n = 0
    for job in ("copy", CARD, "/Long.txt", OWN, "/"), ("copy", OWN, "/Music", CARD, "/Photos"), ("move", CARD, "/Music/Album", OWN, "/Photos"), ("delete", CARD, "/Music"):
        what, at, to = job[0], job[1], job[3] if len(job) > 3 else None
        steps = before(Pilot(*files).do(*job))
        last = steps.rindex("play,")  # that begins it
        for wait in 940, 850, 700, 500, 100:
            for text in "expect:text=Stopped$,expect:text=The alarm rang.,back,wait:500,", "":  # without: it had not begun, or was over
                r.back(keep)
                if not r.go(TO_FILES + steps[:last] + COMES + f"wait:{wait}," + steps[last:] + "until:rings=1,wait:1500," + SILENT + text + "expect:screen=12,expect:notext=Stopped$,back,wait:300",
                            ok=not text, WRITE=12000, FLASHWRITE=100000):
                    n += text != ""
                    break
                assert "text=Stopped$" in r.out, r.out[-900:]
            r.check()
            allowed(r.files(), files, expected(files, *job), what, at, to)
    # a card that is checked, and one that is formatted: that is not cut short
    r.back(keep)
    slow = {"SECTOR": 9000, "WRITE": 1000}
    r.go(CHECK + "wait:900," + ring + "expect:text=Stopped$,expect:text=The alarm rang$,back,wait:500,expect:text=Check card$,back,wait:300,expect:text=Files$", **slow)
    r.check(files)
    r.go(to_format(True) + FORMAT + COMES + "wait:3000,expect:rings=0,expect:notext=Ready$,until:text=Ready$,until:rings=1,wait:1500," + SILENT + "expect:text=Check card$,expect:notext=Stopped$", **slow)
    r.check([{f: None for f in ("/Books", "/Music", "/Photos", "/Videos")}, files[OWN]])
    assert n > 9, n
    return f"{n} times in the middle"


@check("an alarm, and a card that was cut short")
def alarm_cut(d):
    """The card comes in while a song of the player's own pauses over Files. If it is gone again when the alarm is over, there is
    nothing to be put in order, and Back leads out of Files"""
    r = Run(d, lambda p: make(p, "fat32", 100, 1024))
    fill(r.v[CARD], {**tree(), "/Long.txt": random.Random(8).randbytes(400000)})
    fill(r.v[OWN], {"/Music": None, "/Music/S": None, "/Music/S/1.mp3": song(d, "mp3")})
    files = r.files()
    steps = before(Pilot(*files).do("copy", CARD, "/Long.txt", CARD, "/Music"))
    at = steps.rindex("play,")
    r.go(TO_FILES + steps[:at] + "wait:900,play,wait:900,cardout,until:text=You took the card$", WRITE=20000)
    assert busy(r.v[CARD])
    keep = r.keep()
    comes = "cardout,wait:3500," + TO_FILES + Pilot(None, files[OWN]).into(OWN, "/Music/S/1.mp3") + "play,wait:1500,expect:screen=100,expect:playing=1,play,wait:700,cardin,wait:4000,"
    for then in "back,", RINGS + SILENT:
        r.go(comes + then + "wait:4000,expect:screen=12")
        r.check(files)
        r.back(keep)
    r.go(comes + RINGS + "cardout,wait:200," + SILENT + "back,wait:900," * 4 + "expect:screen=11,expect:notext=Can't show this file$")


@check("the radio is recorded")
def taping(d):
    """That needs the storage and the memory: nothing is changed meanwhile, and the recording has no gap. Without a card it is made in the player"""
    radio = "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:7000,expect:air=3,"
    record = "m,wait:150,down,wait:150,play,until:text=0:02$,"
    there = "back,wait:300,expect:screen=0,next,wait:120," + GO_ON.removeprefix("next,wait:60," * 3)
    no = "expect:text=Radio is recording,wait:1800,expect:screen=12,"
    for to in OWN, CARD:
        r = Run(d, (lambda p: make(p, "fat32", 100, 1024)) if to == CARD else None, lambda p: make(p, "fat32", 300, 4096, 1024, 0))
        if to == CARD:
            fill(r.v[CARD], tree())
        fill(r.v[OWN], tree(random.Random(6)))
        files = r.files()
        p = Pilot(*files)
        s = p.into(to, "/Music/Album") + "".join(p.menu(what) + no + "back,wait:200," for what in ("copy", "move", "name", "delete"))
        s += "m," + W + "expect:text=New folder$,play,wait:200," + no + "expect:notext=New name,down," + W
        s += p.menu("details") + "wait:500,expect:text=Files$,expect:text=4$,expect:text=Folders$,expect:text=2$,back,wait:300," + "back,wait:200," * 2 + "expect:text=Files$,"
        if to == CARD:
            s += "next,wait:200,down,wait:60,play,wait:300," + no + "down,wait:60,play,wait:300," + no + "back,wait:300,"
        r.go(radio + record + there + s + "expect:air=3,back,wait:300,gaps:0,power,wait:300,play,wait:5000", WRITE=1000)
        assert "POWER OFF" in r.out
        r.check()
        now = r.files()
        new = [p for p in now[to] if p.startswith("/REC/")]
        assert len(new) == 1 and len(now[to][new[0]]) > 500000, new
        now[to] = {p: c for p, c in now[to].items() if not p.startswith("/REC")}
        differ(now, files)
    # the radio alone may play on
    job = ("copy", CARD, "/Music", OWN, "/Photos")
    r.go(radio + there + Pilot(*files).do(*job) + "expect:air=3,gaps:0", WRITE=1000)
    want = expected([{**files[CARD], **{p: c for p, c in r.files()[CARD].items() if p.startswith("/REC")}}, files[OWN]], *job)
    r.check(want)


# ---- cut short at every write

def allowed(have, files, want, what, store, to):
    """Whole or not at all: each file as it was or as it should become, and nothing in between"""
    for s in CARD, OWN:
        if files[s] is None:
            continue
        for p, c in have[s].items():
            assert p in files[s] and c == files[s][p] or p in want[s] and c == want[s][p], f"{('card', 'built-in')[s]}: {p} is neither old nor new"
        for p in files[s].keys() & want[s].keys():
            assert p in have[s], f"{('card', 'built-in')[s]}: {p} is gone"
    if what == "move" and store == to:
        assert have == files or have == want, "moved in part"
    if what == "name":  # first the name, then what follows it
        assert have == files or all(h is None or h.keys() == w.keys() for h, w in zip(have, want)), "neither the old name nor the new one"
    if what == "move" and files[store].keys() - have[store].keys():
        assert have[to] == want[to], "deleted here, but not all of it is there"


class Replay:
    """Both storages as they were after each write of a log"""

    def __init__(self, r, old, log):
        self.r, self.pair = r, {}
        for s, name in (CARD, r.img), (OWN, r.own):
            if r.v[s]:  # as it is at the moment of the cut, and one more to work with
                self.pair[s] = [fat.opened(p) for p in (old[s], name)]
        b = Path(log).read_bytes()
        self.writes = [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]
        self.at = 0

    def put(self, w, both=True):
        s, o = w[0] >> 31, (w[0] & 0x7FFFFFFF) * 512
        for m in self.pair[s][0 if both else 1:]:
            m[o:o + 512] = w[1]

    def on(self):
        self.put(self.writes[self.at])
        self.at += 1

    def mend(self, how="mend", **env):
        """What the next start does; the writes that took"""
        log = str(self.r.d / "mend.log")
        Path(log).unlink(missing_ok=True)
        self.r.go(how, BOTHLOG=log, **env)
        b = Path(log).read_bytes() if os.path.exists(log) else b""
        return [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]

    def back(self, writes):
        """as if they had not been"""
        for n, _ in writes:
            s, o = n >> 31, (n & 0x7FFFFFFF) * 512
            self.pair[s][1][o:o + 512] = self.pair[s][0][o:o + 512]


def replay(r, want, steps):
    """Does it, and puts both storages back to where they were: now it can be done again write by write"""
    log, old = str(r.d / "log"), [str(r.d / "old0"), str(r.d / "old1")]
    for s, name in (CARD, r.img), (OWN, r.own):
        if r.v[s]:
            subprocess.run(["cp", "--sparse=always", name, old[s]], check=True)
    r.go(TO_FILES + steps, BOTHLOG=log)
    r.check(want)
    for s, name in (CARD, r.img), (OWN, r.own):
        if r.v[s]:
            subprocess.run(["cp", "--sparse=always", old[s], name], check=True)
            r.v[s] = fat.Volume(fat.opened(name))
    return Replay(r, old, log)


def cut(r, files, want, job, steps, every=1, seed=1):
    """Does it, then undoes it from after every write. Returns how many cuts that were"""
    what, store, to = job[0], job[1], job[3] if len(job) > 3 else None
    p, rnd, n, seen = replay(r, want, steps), random.Random(seed), 0, set()
    while True:
        if p.at % every == 0 or p.at == len(p.writes):
            def judge(text):
                try:
                    r.check()
                    have = r.files()
                    allowed(have, files, want, what, store, to)
                    return have
                except AssertionError as e:
                    raise AssertionError(f"cut after write {p.at} of {len(p.writes)}{text}: {e}")
            took = p.mend()
            have = judge("")
            seen.add(tuple(len(h) if h is not None else 0 for h in have))
            n += 1
            for k in rnd.sample(range(len(took)), min(len(took), 2)):  # that is cut short as well
                p.back(took)
                for w in took[:k]:
                    p.put(w, both=False)
                again = p.mend()
                judge(f", and again after {k} writes of mending")
                p.back(again)
                n += 1
            p.back(took)
            if rnd.random() < 0.03:  # and a real start of the player
                took = p.mend("wait:3500")
                judge(", with a real start")
                p.back(took)
        if p.at == len(p.writes):
            break
        p.on()
    return f"{n} cuts, {len(seen)} different results"


# as awkward as can be: hardly any room in front of the tables, and each cluster in another sector of them
AWKWARD = {"fat12": ("fat12", 2, 512, 512, 20), "fat16": ("fat16", 12, 512, 512, 20), "fat32": ("fat32", 36, 512, 512, 2048), "exfat": ("exfat", 7, 512),
           "own": ("fat32", 72, 1024, 1024, 0)}
GAP = {"fat12": 60, "fat16": 160, "fat32": 128, "exfat": 80, "own": 256}
LONG = {"fat12": 14, "fat16": 26, "fat32": 50, "exfat": 26}  # clusters: more than are noted at a time, as far as three of them have room


def awkward(d, kind, what, many, card=None, long=None):
    """Copies, moves or deletes one long file (many = 0), a folder with many short ones (1), or one with both in turn (2)"""
    r = Run(d, lambda p: make(p, *(card or AWKWARD[kind])), lambda p: make(p, *AWKWARD["own"]))
    rnd = random.Random(7)
    item = {"/Long.mp3": rnd.randbytes(30 * 512 if kind == "fat12" else 60 * 512 - 100)}
    if many:
        lengths = [rnd.randrange(1, 700) for _ in range(16 if kind == "fat12" else 60)] if many == 1 else [(long or LONG[kind]) * 512 * (i % 2) + 300 for i in range(4 if kind == "fat12" else 7)]
        item = {"/Album": None, **{f"/Album/{i:02} A song with quite a long name.mp3": rnd.randbytes(n) for i, n in enumerate(lengths)}}
    at, to = what[1], what[2]
    for s in CARD, OWN:
        v, gap = r.v[s], GAP["own" if s else kind]
        v.add("/Other.txt", rnd.randbytes(3000))
        for p, c in item.items() if s == at else ():
            v.add(p, c, scattered=(gap if many < 2 else gap - 9) if len(c or b"") > 5000 else 7)
        if s != at or to == at:
            v.leave(gap)
        v.settle()
    r.check()
    files = r.files()
    job = (what[0], at, next(iter(item)), *([to, "/"] if to is not None else []))
    return r, files, job


for kind in ("fat12", "fat16", "fat32", "exfat"):
    for what in ("copy", CARD, OWN), ("copy", OWN, CARD), ("move", CARD, OWN), ("move", OWN, CARD), ("delete", CARD, None), ("delete", OWN, None):
        for many in 0, 1, 2:
            text = f"{what[0]} {('a long file', 'a folder', 'long and short files')[many]} {'on' if what[2] is None else 'from'} the {('card', 'player')[what[1]]}"

            @check(f"awkward, {kind}: {text}")
            def hard(d, kind=kind, what=what, many=many):
                r, files, job = awkward(d, kind, what, many)
                return cut(r, files, expected(files, *job), job, Pilot(*files).do(*job), every=3 if FULL else 60 if many < 2 else 29)


@check("the longest names on a card in pieces")
def pieces(d):
    """There is room for only 16 old sectors, and one new file with a name of 255 letters in a folder that has to grow can take
    nearly all of it: a healthy card is not called broken, and a cut is undone there as well"""
    text = ""
    for seed in 28, 38, 61, 63, 65, 84, 87:
        rnd = random.Random(seed)
        r = Run(d, lambda p: make(p, "fat16", 12, 512, 512, 19))
        fill(r.v[OWN], {"/Album": None, **{f"/Album/{i:02} {'a' * 247}.mp3": rnd.randbytes(rnd.choice((100, 700, 1500, 9000))) for i in range(12)}})
        r.v[CARD].add("/Other.txt", rnd.randbytes(3000))
        r.v[CARD].leave(160)
        r.v[CARD].settle()
        files, job = r.files(), ("copy", OWN, "/Album", CARD, "/")
        steps = Pilot(*files).do(*job)
        if text and not FULL:
            r.go(TO_FILES + steps)
            r.check(expected(files, *job))
        else:
            text = cut(r, files, expected(files, *job), job, steps, every=3 if FULL else 11)
    return text


for kind in ("fat12", "fat16", "fat32", "exfat"):
    for name, job in JOBS.items():
        @check(f"cut, {kind}: {name}")
        def cuts(d, kind=kind, name=name, job=job):
            r = start(d, kind, name)
            files = r.files()
            return cut(r, files, expected(files, *job), job, Pilot(*files).do(*job), every=1 if FULL else 7)


# ---- what may be in the way

def facts(v, under=""):
    """Attributes and dates, which stay with a copy"""
    return {e.path[len(under):].rstrip("."): (e.attr & 0x37, e.time) for e in fat.Volume(v.card).tree() if e.path.startswith(under)}


@check("what lies in front of the tables")
def in_front(d):
    """The space there is not used further than it was found empty, also not the second time: some devices keep something in it"""
    r, files, job = awkward(d, "fat16", ("copy", OWN, CARD), 2, ("fat16", 12, 512))
    at, theirs = 2048 - 1 - 18, os.urandom(512)
    m = r.v[CARD].card
    m[at * 512:at * 512 + 512] = theirs
    log = Path(d) / "log"
    for i, j in enumerate((job, ("delete", CARD, "/Album"), job)):
        r.go(TO_FILES + Pilot(*files).do(*j), WLOG=str(log))
        files = expected(files, *j)
        r.check(files)
        b = log.read_bytes()
        used = {struct.unpack_from("<I", b, j)[0] for j in range(0, len(b), 516)} & set(range(1, 2048))
        assert m[at * 512:at * 512 + 512] == theirs and used and min(used) > at, (i, sorted(used))


@check("names, dates and attributes")
def names(d):
    """Names of 255 letters, in every script, beginning and ending oddly; hidden and read-only files; dates; 20 folders deep"""
    rnd = random.Random(3)
    deep = "".join(f"/{i}" for i in range(20))
    t = {"/All": None, "/All/" + "L" * 251 + ".mp3": b"long", "/All/" + "\u6f22" * 80 + ".ogg": rnd.randbytes(900), "/All/.hidden": b"1", "/All/two  spaces and a dot.": b"22",
         "/All/\U0001f3b5\U0001f3b6 \u05e9\u05dc\u05d5\u05dd.txt": b"333", "/All/lower.txt": b"4444", "/All/UPPER.TXT": b"55555", "/All/\xc4\xd6\xdc.wav": rnd.randbytes(4096), "/All/x" * 1: None}
    for i in range(20):
        t["/All" + deep[:len("".join(f"/{k}" for k in range(i + 1)))]] = None
    t["/All" + deep + "/at the bottom.txt"] = b"here"
    for kind in "fat16", "fat32", "exfat":
        r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512, "exfat": 4096}.get(kind, 1024)))
        for n, (p, c) in enumerate(t.items()):
            attr = {".hidden": 0x22, "UPPER.TXT": 0x21, "lower.txt": 0x07, "0": 0x12}.get(p.rsplit("/", 1)[1])
            r.v[CARD].add(p, c, attr=attr, time=0x5A216000 + n * 0x210043)
        r.v[CARD].settle()
        fill(r.v[OWN], {"/Here": None})
        old, files = facts(r.v[CARD], "/All"), r.files()
        for job in ("copy", CARD, "/All", OWN, "/Here"), ("copy", OWN, "/Here/All", CARD, "/"), ("move", OWN, "/Here/All", OWN, "/"), ("move", OWN, "/All", CARD, "/"), ("delete", CARD, "/All (2)"):
            name = {"/": "All (2)" if job[0] == "copy" else "All (3)"}.get(job[4]) if job[-2:] == (CARD, "/") else None
            pilot = Pilot(*files)
            files = expected(files, *job, name=name)
            r.go(TO_FILES + pilot.do(*job, taken=name and "Keep both"))
            r.check(files)
            at = {"copy": ("/Here/All", "/All (2)")[job[3] == CARD] if len(job) > 3 else 0, "move": "/All" if job[3:4] == (OWN,) else "/All (3)"}.get(job[0])
            if at:
                assert facts(r.v[job[3]], at) == old, f"{job}: dates or attributes"


@check("names that cannot be written")
def odd_names(d):
    """Signs that no system takes, control characters, nothing but dots: a damaged folder has such names. They are left out, and
    it says so; everything else is copied, and nothing goes on for ever. All of them can be deleted, and moved with their folder"""
    odd = {"/Odd/ab\x01c.mp3": b"2", "/Odd/b*c.mp3": b"3", "/Odd/...": b"4", "/Odd/a\\b.mp3": b"5", "/Odd/d?": None, "/Odd/d?/in it.mp3": b"6", "/Odd/e\x7f.mp3": b"7"}
    t = {"/Odd": None, "/Odd/ab": b"1", **odd, "/Odd/zz.mp3": b"8", "/Other": None, "/Alone": None, "/Alone/x:y.dat": b"9"}
    for kind in "fat32", "exfat":
        r = Run(d, kind)
        fill(r.v[CARD], t)
        fill(r.v[OWN], {"/To": None})
        keep, files, rest = r.keep(), r.files(), {"/To/Odd": None, "/To/Odd/ab": b"1", "/To/Odd/zz.mp3": b"8"}
        for what in "copy", "move":
            steps = before(Pilot(*files).do(what, CARD, "/Odd", OWN, "/To"))
            r.go(TO_FILES + steps + "until:text=Not all files,wait:200,expect:text=6 files with a,play,until:text=2 files copied. 6 left,wait:200" + (",expect:text=out. Nothing is lost$" if what == "move" else ""))
            r.check([files[CARD], {**files[OWN], **rest}])
            r.back(keep)
        for job in ("move", CARD, "/Odd", CARD, "/Other"), ("delete", CARD, "/Odd"), ("delete", CARD, "/Alone/x:y.dat"):
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(expected(files, *job))
            r.back(keep)
        for job in ("copy", CARD, "/Alone/x:y.dat", OWN, "/To"), ("move", CARD, "/Alone/x:y.dat", CARD, "/Other"), ("move", CARD, "/Alone/x:y.dat", OWN, "/To"):
            r.go(TO_FILES + before(Pilot(*files).do(*job)) + "wait:1500,expect:text=Can't do it,back,wait:500,expect:screen=12")
            r.check(files)


@check("names that take more than 255 bytes")
def wide_names(d):
    """86 Chinese or 128 Russian letters are enough. The player shows a short name or "?", but a copy has the whole one, and moved it stays"""
    wide = {"\u6f22" * 200 + ".dat": b"200 letters", "\u0416" * 251 + ".dat": b"255 letters", "\U0001f3b5" * 100 + ".dat": b"200 halves"}
    for kind in "fat16", "fat32", "exfat":
        r = Run(d, kind)
        t = {"/All": None, "/To": None, "/All/In": None}
        for i, (name, c) in enumerate(wide.items()):
            t |= {f"/{i}": None, f"/{i}/{name}": c, f"/All/{name}": c}
        fill(r.v[CARD], t)
        fill(r.v[OWN], {"/Here": None})
        files = r.files()
        for job in [("copy", CARD, "/All", OWN, "/Here"), ("move", CARD, "/All", OWN, "/"), ("copy", OWN, "/All", CARD, "/To")] + [("move", CARD, f"/{i}/{name}", CARD, "/To") for i, name in enumerate(wide)]:
            steps = Pilot(*files).do(*job)
            files = expected(files, *job)
            r.go(TO_FILES + steps)
            r.check(files)


@check("a long file whose name ends in a dot")
def dot(d):
    """Its entry is looked for while it is written, or when Back is pressed: it is there without the dot"""
    rnd = random.Random(4)
    for kind in "fat32", "exfat":
        r = Run(d, lambda p: make(p, *AWKWARD[kind]))
        fill(r.v[OWN], {"/A long one.": rnd.randbytes(60 * 512 - 100)})
        r.v[CARD].leave(GAP[kind])
        r.v[CARD].settle()
        keep, files, job = r.keep(), r.files(), ("copy", OWN, "/A long one.", CARD, "/")
        steps = Pilot(*files).do(*job)
        r.go(TO_FILES + steps)
        r.check(expected(files, *job))
        for wait in 150, 250, 400:
            r.back(keep)
            r.go(TO_FILES + before(steps) + f"wait:{wait},back,until:text=Stopped$,wait:300,expect:text=Nothing copied", WRITE=9000)
            r.check(files)


@check("a move to the other storage that is stopped")
def move_stopped(d):
    """It says what is true: first all the old ones are still there, later some of them are gone, but all are in the new place"""
    r = Run(d, lambda p: make(p, "fat32", 60, 512), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    fill(r.v[OWN], {"/Album": None, **{f"/Album/{i:02}.txt": b"%d" % i for i in range(60)}})
    fill(r.v[CARD], {"/To": None})
    keep, files, job = r.keep(), r.files(), ("move", OWN, "/Album", CARD, "/To")
    steps, want = before(Pilot(*files).do(*job)), expected(files, *job)
    for percent, says in (50, "Nothing is lost"), (96, "All are in their new place"), (98, "All are in their new place"):
        r.back(keep)
        r.go(TO_FILES + steps + f"until:text={percent}%,back,until:text=Stopped$,wait:300,expect:text=that is all", ok=False, FLASHWRITE=200000)
        r.check()
        have, said = r.files(), " ".join(r.out.replace("|", " ").split())
        allowed(have, files, want, "move", OWN, CARD)
        gone = len(files[OWN].keys() - have[OWN].keys())
        assert (0 < gone < 60 and have[CARD] == want[CARD]) if percent > 50 else (not gone and 20 < len(have[CARD]) < 40), (percent, gone, len(have[CARD]))
        assert says in said, said[-400:]


@check("the date of a song is not that of others")
def own_date(d):
    """A copy ends as the card is pulled out, and nothing can be put in order there: what is written later has a date of its own"""
    r = Run(d, lambda p: make(p, "fat16", 12, 512, start=0))
    fill(r.v[OWN], {"/Music": None, **{f"/Music/{i}.txt": bytes(20000) for i in range(5)}})
    steps = before(Pilot(*r.files(), writable=(True, False)).do("copy", OWN, "/Music", CARD, "/"))
    at = steps.rindex("play,")
    r.go(TO_FILES + steps[:at] + "pull:90,play,wait:2500,expect:text=Not finished,cardin,wait:3000," + "back,wait:300," * 6 + "expect:screen=0,"
         + "next,wait:60," * 2 + "play,wait:300,expect:screen=6," + "down,wait:60," * ROW["off"] + "play,wait:300,back,wait:400,back,wait:6000", BUILTIN_WRITE="")
    dates = {e.path: e.time for e in fat.Volume(r.v[CARD].card).tree()}
    assert dates["/Music/0.txt"] == fat.TIME != dates["/A02OS.CFG"], dates


@check("two of a name")
def twins(d):
    """Keep both, or add what is missing; numbers that are taken as well; a name that has no room for one"""
    long = "N" * 251 + ".mp3"
    a = {"/Album": None, "/Album/1.mp3": b"one", "/Album/2.mp3": b"two", "/Album/5.mp3": b"five", "/Album/6.txt": b"", "/Album/7.mp3": b"seven", "/Album/In": None, "/Album/In/3.mp3": b"three", "/one.mp3": b"111", "/noend": b"222", "/" + long: b"333", "/Mix": None, "/Mix/a.mp3": b"aa"}
    b = {"/Album": None, "/Album/1.mp3": b"ONE, another", "/Album/5.mp3": b"", "/Album/6.txt": b"", "/Album/In": None, "/Album/In/4.mp3": b"four", "/one.mp3": b"999", "/one (2).mp3": b"99", "/noend": b"9", "/" + long: b"99", "/Mix": None, "/Mix/b.mp3": b"bb"}
    r = Run(d, "fat32")
    fill(r.v[CARD], a)
    fill(r.v[OWN], b)
    r.v[OWN].add("/Album/7.mp3", b"", attr=fat.ARC | 1)  # that nobody wants to have changed
    r.v[OWN].settle()
    files = r.files()

    def run(what, path, answer, name=None, add=None, end=None):
        nonlocal files
        steps = Pilot(*files).do(what, CARD, path, OWN, "/", taken=answer, end=end, called=end and (name or path[1:])[:127])  # more of it is not kept
        files = expected(files, what, CARD, path, OWN, "/", name=name) if name else files
        for p, c in (add or {}).items():
            files[OWN][p] = c
        r.go(TO_FILES + steps)
        r.check(files)
    run("copy", "/Album", "Not now")
    run("copy", "/Album", "Keep both", "Album (2)", end="Copied$")
    run("copy", "/one.mp3", "Keep both", "one (3).mp3", end="Copied$")
    run("copy", "/noend", "Keep both", "noend (2)", end="Copied$")
    run("copy", "/" + long, "Keep both", "N" * 247 + " (2).mp3", end="Copied$")
    run("copy", "/Album", "Only new ones", add={"/Album/2.mp3": b"two", "/Album/5.mp3": b"five", "/Album/In/3.mp3": b"three"}, end="Copied$")  # an empty one is what is left of a song
    run("copy", "/Album", "Only new ones", end="Copied$")  # nothing is
    run("copy", "/Mix", "Only new ones", add={"/Mix/a.mp3": b"aa"}, end="Copied$")  # all of them are
    run("move", "/one.mp3", "Keep both", "one (4).mp3", end="Moved$")
    # in the same folder: a second one
    r.go(TO_FILES + Pilot(*files).do("copy", CARD, "/Album", CARD, "/", taken="Keep both", end="Copied$"))
    r.check(expected(files, "copy", CARD, "/Album", CARD, "/", name="Album (2)"))


@check("two that differ only in case")
def case_twins(d):
    """A card from another computer: whoever asks for one by its name gets the first. What was chosen is meant all the same."""
    for kind in "fat32", "exfat":
        r = Run(d, kind)
        v = r.v[CARD]
        for p, c in ("/Music", None), ("/Music/song.mp3", b"small"), ("/Music/SONG.mp3", b"CAPITALS"), ("/Music/Dir", None), ("/Music/Dir/x.txt", b"x"), ("/Music/dir", None):
            v.add(p, c, twin=True)
        v.settle()
        fill(r.v[OWN], {"/Here": None})
        assert not v.check()
        files = r.files()
        for what, path in ("copy", "/Music/song.mp3"), ("copy", "/Music/SONG.mp3"), ("copy", "/Music/dir"), ("delete", "/Music/SONG.mp3"), ("delete", "/Music/dir"), ("move", "/Music/song.mp3"):
            subprocess.run(["cp", r.img, f"{d}/keep.img"])
            pilot = Pilot(*files)
            job = (what, CARD, path) + ((OWN, "/Here") if what != "delete" else ())
            r.go(TO_FILES + pilot.do(*job))
            r.check(expected(files, *job))
            os.replace(f"{d}/keep.img", r.img)
            r.v[CARD] = v = fat.Volume(fat.opened(r.img))
            fill_own = make(r.own, *SMALL["own"])
            fill(fill_own, {"/Here": None})
            r.v[OWN] = fill_own
            files = r.files()


RECORDED = {"/REC": None, "/REC/MEMO0001.WAV": b"\1" * 20000, "/REC/MEMO0001.MRK": b"0:00:05 MARK 1\n", "/REC/MEMO0001.txt": b"mine", "/REC/MEMO0002.WAV": b"\2" * 20000,
            "/REC/MEMO0003.wav": b"\3" * 300, "/REC/MEMO0003.mrk": b"0:00:00 MARK 1\n" * 90, "/REC/MEMO0010.MRK": b"0:00:09 MARK 1\n", "/To": None,
            "/REC/Tale.epub": b"PK" * 7000, "/REC/Tale.A02": b"# A Tale\n" * 900, "/REC/Tale.txt": b"mine as well", "/REC/Tale.MRK": b"and this", "/REC/Tale.cvr": b"blue" * 3000, "/REC/Gone.cvr": b"left", "/REC/New.cvr": b"red", "/REC/New.EPUB": b"PK", "/REC/Gone.A02": b"left", "/REC/MEMO0002.A02": b"of a book", "/Song.mp3": b"song", "/Song.MRK": b"another",
            "/REC/Talk.mp3": b"\4" * 9000, "/REC/Talk.MRK": b"0:00:01 MARK 1\n", "/MEMO0004.MP3": b"\5" * 9000, "/MEMO0004.MRK": b"0:00:02 MARK 1\n"}
WAYS = [("copy", CARD, OWN), ("copy", OWN, CARD), ("copy", CARD, CARD), ("move", CARD, OWN), ("move", OWN, CARD), ("move", CARD, CARD), ("move", OWN, OWN), ("delete", CARD), ("delete", OWN)]


def with_marks(files, what, store, path, to=None, folder="/", name=None):
    """What should be there afterwards: they are called like the recording, wherever it is now. And so it is with the text that Books has made of an EPUB, and with the cover of a text"""
    new = expected(files, what, store, path, to, folder, name)
    where, was = path.rsplit("/", 1)
    name = name or was
    if was[-4:].upper() == ".WAV" or was[-4:].upper() == ".MP3" and path != "/Song.mp3":
        along, name = next((p for p in files[store] if p[:-4] == path[:-4] and p[-4:].upper() == ".MRK"), None), name[:-4]
    else:
        along, name = (f"{where}/{was[:-5]}.A02", name[:-5]) if was[-5:].upper() == ".EPUB" else (f"{where}/{was[:-4]}.cvr", name[:-4]) if was.endswith(".txt") else (None, "")
    return expected(new, what, store, along, to, folder, name + along[-4:]) if along in files[store] else new


@check("a song and its lyrics")
def lyrics_along(d):
    """They go wherever the song goes, and nobody is told. They are somebody's own file, though: they stay where they are if another song there needs them
    as well, or if some of that name are there already, if the song gets a number, and if it is deleted"""
    a = "/Music/A"
    songs = {f"{a}/{p}": p.encode() * 900 for p in ("One.mp3", "One.lrc", "One more.lrc", "Two.flac", "Two.LRC", "Three.wav", "Three.lrc", "Both.mp3", "Both.ogg", "Both.lrc",
             "Taken.mp3", "Taken.lrc", "Text.txt", "Text.lrc", "Numbered.mp3", "Numbered.lrc", "Dr. No.mp3", "Dr. No.lrc", "Dr.mp3")}
    along = {"One.mp3": "One.lrc", "Two.flac": "Two.LRC", "Three.wav": "Three.lrc", "Both.mp3": "Both.lrc", "Dr. No.mp3": "Dr. No.lrc"}
    n = 0
    for kind in "fat16", "exfat":
        r = Run(d, kind)
        for v in r.v:
            fill(v, {"/Music": None, a: None, **songs, "/To": None, "/To/Taken.lrc": b"of Taken.flac", "/To/Numbered.mp3": b"another"})
        files, keep = r.files(), r.keep()
        for what, store, *to in WAYS:
            for name in "One.mp3", "Two.flac", "Three.wav", "Both.mp3", "Taken.mp3", "Text.txt", "Numbered.mp3", "Dr. No.mp3", "Dr.mp3", "One.lrc":
                r.back(keep)
                job = (what, store, f"{a}/{name}", *([to[0], "/To"] if to else []))
                number = {"name": "Numbered (2).mp3"} if to and name == "Numbered.mp3" else {}
                r.go(TO_FILES + Pilot(*files).do(*job, taken="Keep both" if number else None) + "expect:notext=2 files")
                want = expected(files, *job, **number)
                if to and name in along and not (what == "move" and name == "Both.mp3"):
                    want = expected(want, what, store, f"{a}/{along[name]}", *job[3:])
                r.check(want)
                n += 1
    for job in ("move", CARD, f"{a}/One.mp3", OWN, "/To"), ("move", CARD, f"{a}/One.mp3", CARD, "/To"), ("copy", OWN, f"{a}/One.mp3", CARD, "/To"):
        r = Run(d, "fat16")
        for v in r.v:
            fill(v, {"/Music": None, a: None, **{p: songs[p] for p in (f"{a}/One.mp3", f"{a}/One.lrc")}, "/To": None})
        files = r.files()
        cuts = cut(r, files, expected(expected(files, *job), job[0], job[1], f"{a}/One.lrc", *job[3:]), job, Pilot(*files).do(*job))
    return f"{n} jobs; the last one: {cuts}"


@check("a recording and its marks, a book and its text, a text and its cover")
def marks(d):
    """Nothing is said about that file, and it goes wherever the recording goes. That of another one stays, whoever is chosen"""
    for kind in "fat16", "fat32", "exfat":
        r = Run(d, kind)
        for v in r.v:
            fill(v, RECORDED)
        files, keep = r.files(), r.keep()
        for what, store, *to in WAYS:
            for path in "/REC/MEMO0001.WAV", "/REC/MEMO0002.WAV", "/REC/MEMO0003.wav", "/REC/MEMO0010.MRK", "/Song.mp3", "/REC/Tale.epub", "/REC/New.EPUB", "/REC/Tale.txt", "/REC/Talk.mp3", "/MEMO0004.MP3":
                r.back(keep)
                job = (what, store, path, *([to[0], "/To"] if to else []))
                r.go(TO_FILES + Pilot(*files).do(*job).replace("until:text=Keep it$,", "until:text=Keep it$,expect:notext=2 files,") + "expect:notext=2 files")
                r.check(with_marks(files, *job))
    # some of that name are there already: with a recording of their own, or left from one that is gone
    for path, there, name in (("/REC/MEMO0001.WAV", ("MEMO0001.WAV", "MEMO0001.MRK"), "MEMO0001 (2).WAV"), ("/REC/MEMO0001.WAV", ("MEMO0001.WAV",), "MEMO0001 (2).WAV"),
                              ("/REC/MEMO0001.WAV", ("MEMO0001.MRK",), None), ("/REC/Tale.epub", ("Tale.epub", "Tale.A02"), "Tale (2).epub"), ("/REC/Tale.epub", ("Tale.A02",), None),
                              ("/REC/Tale.txt", ("Tale.txt", "Tale.cvr"), "Tale (2).txt"), ("/REC/Tale.txt", ("Tale.cvr",), None)):
        for what in "copy", "move":
            for store in CARD, OWN:
                r = Run(d, "fat32")
                fill(r.v[store], RECORDED)
                fill(r.v[1 - store], {"/REC": None, **{f"/REC/{n}": b"0:00:59 MARK 1\n" for n in there}})
                files = r.files()
                job = (what, store, path, 1 - store, "/REC")
                r.go(TO_FILES + Pilot(*files).do(*job, taken=name and "Keep both"))
                r.check(with_marks(files, *job, name=name))
    # one that cannot be read: nothing comes to the other end, and nothing goes here
    for kind in "fat16", "fat32", "exfat":
        for what in "copy", "move":
            r = Run(d, kind)
            for v in r.v:
                fill(v, RECORDED)
            files, v = r.files(), r.v[CARD]
            v.change(next(e for e in v.tree() if e.path == "/REC/MEMO0001.WAV"), start=v.clusters + 9)
            r.go(TO_FILES + Pilot(*files).do(what, CARD, "/REC/MEMO0001.WAV", OWN, "/To", end="Nothing copied"))
            assert r.files((OWN,)) == [files[OWN]] and "/REC/MEMO0001.MRK" in [e.path for e in fat.Volume(v.card).tree()]
    # its size is that of the sound alone
    r, sizes = Run(d, "fat32"), []
    fill(r.v[CARD], RECORDED)
    for path in "/REC/MEMO0001.WAV", "/REC/MEMO0002.WAV":
        p = Pilot(*r.files())
        r.go(TO_FILES + p.into(CARD, path) + p.menu("details") + "until:text=Size$,texts")
        sizes += re.findall(r"^texts .*Size\|+([^|]+)", r.out, re.M)
    assert len(sizes) == 2 and sizes[0] == sizes[1], sizes


for kind in ("fat16", "fat32", "exfat"):
    for what, store, *to in WAYS:
        @check(f"marks, cut, {kind}: {what} {'on' if not to or to[0] == store else 'from'} the {('card', 'player')[store]}")
        def cut_marks(d, kind=kind, what=what, store=store, to=to):
            r = Run(d, kind)
            for v in r.v:
                fill(v, RECORDED)
            files = r.files()
            job = (what, store, "/REC/MEMO0001.WAV", *([to[0], "/To"] if to else []))
            return cut(r, files, with_marks(files, *job), job, Pilot(*files).do(*job), every=1 if FULL else 5)


@check("what it does not do")
def refusals(d):
    r = Run(d, "fat32")
    fill(r.v[CARD], tree())
    fill(r.v[OWN], tree())
    files = r.files()
    pilot = lambda: Pilot(*files)
    for job, text in ((("move", CARD, "/Music/Album", CARD, "/Music"), "It is already"), (("move", CARD, "/Music/Album", CARD, "/Music/Album/Inside"), "A folder can't"),
                      (("copy", CARD, "/Music", CARD, "/Music/Album/Inside"), "A folder can't")):
        r.go(TO_FILES + pilot().do(*job, end=text))
        r.check(files)
    for answer in "play,", "back,":  # the harmless one comes first
        r.go(TO_FILES + (p := pilot()).into(CARD, "/Music") + p.menu("delete") + "expect:text=Are you sure?$,expect:text=Music$,expect:text=5 files,expect:text=You can't get it back$," + answer + "wait:400,expect:screen=12,expect:text=NOTES.TXT")
        r.check(files)


@check("the player's own files")
def own_files(d):
    """It says what they are before they are deleted, on both storages, also when it had to say first that the music stops"""
    r = Run(d, lambda p: make(p, "exfat", 40, 4096), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    own = {"/Radio.txt": "Your radio stations$", "/Style": "Your style$", "/REC": "Your memos$", "/Music/Favorites.m3u8": "Your favorite songs$"}
    other = {"/A02 songs": None, "/A02 songs/Radio.txt": b"1", "/A02 songs/REC": None}
    t = {"/Music": None, "/Music/Favorites.m3u8": b"no songs", "/Radio.txt": b"no stations", "/Style": None, "/Style/wall.jpg": b"1", "/REC": None, "/REC/1.wav": b"1" * 5000, "/REC/2.wav": b"2", **other}
    fill(r.v[CARD], {**t, "/Music/song.mp3": song(d, "mp3")})
    fill(r.v[OWN], t)
    keep, files = r.keep(), r.files()
    for path, text in [*own.items(), *((p, "") for p in other)]:
        words = (f"expect:text={text}," if text else "expect:notext=Your,expect:notext=The player,") + "expect:text=Keep it$,"
        for at in CARD, OWN:
            r.back(keep)
            p = Pilot(*files)
            steps = p.into(at, path) + p.menu("delete") + "until:text=Keep it$,"
            r.go(TO_FILES + steps + words + "expect:notext=The music,play,wait:300,expect:screen=12", BUILTIN_WRITE="0")
            differ(r.files(), files)
        r.back(keep)
        p = Pilot(*files)
        r.go(calmly(PLAYING + GO_ON + p.into(OWN, path) + p.menu("delete") + "until:text=The music stops,wait:300,play,until:text=Keep it$,") + words + "down,play,until:text=Deleted$,wait:1500")
        r.check()
        assert path not in r.files()[OWN], "it is still there"


@check("what the system keeps for itself")
def not_shown(d):
    """Nobody sees it in a list, neither on the card nor in the player, and it is not counted. Nor what computers leave everywhere, and the
    maker's system at the top of the player. What only has a similar name is there."""
    own = ["/A02OS.CFG", "/A02OS.CLK", "/A02OS.ALM", "/A02OS.PLC", "/A02OS.VID", "/A02OS.STP", "/A02OS.PUL", "/A02BOOKS.CFG", "/LIBRARY.IDX", "/Music/.queue.m3u8", "/Backup/A02OS.CFG", "/Backup/LIBRARY.IDX", "/._song.mp3", "/Music/._song.txt"]
    folders = ["/System Volume Information", "/$RECYCLE.BIN", "/FOUND.000", "/FOUND.001", "/.Trash-1000", "/.Trashes", "/.Spotlight-V100", "/.fseventsd", "/Backup/System Volume Information", "/Backup/.Trash-1000"]
    left = {p: None for p in folders} | {p + "/x.txt": b"x" for p in folders}
    lists = {f"/{n}.LIB": b"L" * 3000 for n in ("AUDIBLE", "EBOOK", "M3U", "MUSIC", "Photo")}
    t = {"/Music": None, "/Music/song.txt": b"s", "/Backup": None, "/Lists": None, "/Lists/MUSIC.LIB": b"m", "/A02 songs": None, "/A02OS": None, "/A02 My Way.mp3": b"1", "/A02BOOK.txt": b"2", "/My LIBRARY.IDX": b"3", "/queue.m3u8": b"4",
         "/.hidden": b"5", "/Radio.txt": b"6", "/FOUND it.mp3": b"7", "/Trash.txt": b"8", "/LIB.txt": b"9", "/Customize Playlists": None}
    r = Run(d, lambda p: make(p, "exfat", 40, 4096), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    fill(r.v[CARD], {**t, **left, **lists, "/Customize Playlist": None, **{up(p).rstrip("/") + "/" + p.rsplit("/", 1)[1].lower(): b"x" * 700 for p in own}})  # a computer may write them so
    fill(r.v[OWN], {**t, **left, **lists, "/Customize Playlist": None, **{p: b"x" * 700 for p in own}})
    seen = {**t, **lists, "/Customize Playlist": None}, t  # on a card they may be somebody's
    way = lambda store, path: TO_FILES + Pilot(*seen).into(store, path).replace(W, "wait:200,")  # not as if the button was held
    none = "".join(f"expect:notext={n}," for n in ("A02OS.", "a02os.", "A02BOOKS.", "a02books.", "LIBRARY", "library", ".queue", "._", "System", "FOUND.", ".Trash", ".Spot", ".fsev"))
    for store in CARD, OWN:
        for path, c in seen[store].items():  # each is where it should be, and there is no more in between
            r.go(way(store, path) + "wait:300," + none + ("" if path in lists or path.startswith("/Lists/") or store == CARD else "expect:notext=MUSIC.LIB,expect:notext=Customize Playlist$,")
                 + f"next,wait:200,expect:text={path.rsplit('/', 1)[1][:9]}," + ("" if can_open(path, c) else "expect:text=File$"))
        for path, inside in ("/Music", "1 inside$"), ("/Backup", "Empty$"), ("/Lists", "1 inside$"):
            r.go(way(store, path) + f"wait:700,expect:text={inside}," + none)
        r.go(way(store, "/Backup") + "play,wait:300,expect:text=Empty$," + none + "back,wait:200,"
             + in_menu("details") + "wait:900,expect:text=Files$,expect:text=4$")  # there they are counted
    # where to: no place for anything either
    r.go(way(CARD, "/Music/song.txt") + "next,wait:200,down,wait:60,play,wait:300,play,wait:300,back,wait:300,expect:text=Built-in$,expect:text=Built-in: ,expect:text=Music$," + (none + "expect:notext=Customize Playlist$,down," + W) * 9)
    r.check()
    # with something in it, it is somebody's
    r.v[OWN].add("/Customize Playlist/a.m3u8", b"#")
    r.v[OWN].settle()
    r.go(TO_FILES + Pilot(t, {**t, "/Customize Playlist": None, "/Customize Playlist/a.m3u8": b"#"}).into(OWN, "/Customize Playlist") + "wait:700,expect:text=1 inside$,expect:text=Customize Playlist$,expect:notext=MUSIC.LIB,next,wait:200,expect:text=Open$,expect:text=Customize Playl")


@check("a card with a name")
def named(d):
    """It is called SD card all the same. Its name is below that, on its page, and before it is formatted. The player's own storage is Built-in, however the maker has called it."""
    for kind, cluster, name in ("fat32", 512, "MUSIC"), ("fat16", 2048, "M\u00dcSLI 2"), ("fat32", 512, "W" * 11), ("exfat", 4096, "Lied \u00f6\u00df"), ("exfat", 4096, "\u6b4c"):
        r = Run(d, lambda p: make(p, kind, 64, cluster, name=name.replace("\u00dc", "U")), lambda p: make(p, "fat32", 72, 1024, 1024, 0, name="AGP-A02T"))
        fill(r.v[CARD], tree())
        fill(r.v[OWN], tree())
        if kind == "fat16":  # in the letters of the first PCs, as Windows writes it
            v = r.v[CARD]
            at = v.root_at * v.ss + v.get(v.root_at * v.ss, 16384).index(b"MUSLI 2")
            v.put(at + 1, b"\x9a")
        first = f"wait:600,expect:text=SD card$,expect:text={name}$,expect:text=Built-in$,expect:notext=AGP,"
        inside = f"wait:600,expect:text=SD card$,expect:notext={name}$,"
        r.go(TO_FILES + first + "play," + inside + "back,wait:300," + first + "next," + f"wait:600,expect:text=SD card$,expect:text={r.v[CARD].kind}$,expect:text={name}$,down,wait:60,down,wait:60,play,"
             + f"wait:600,expect:text=Are you sure?$,expect:text={name}$,expect:notext=SD card,back,wait:600,expect:text=SD card$")
        built_in = "wait:600,expect:text=Built-in$,expect:notext=AGP,"
        r.go(TO_FILES + "down," + first + "play," + built_in + "back,wait:300,next," + built_in + "expect:text=FAT32$")
        n = []
        for ms in 2500, 9500:  # one that is too long runs through its line
            r.go(TO_FILES + f"wait:{ms}")
            n.append(int(re.search(r"(\d+) blits", r.out)[1]))
        assert (n[0] != n[1]) == (name[0] == "W"), n


def says(*lines):
    """Lines that are to be seen. A comma separates steps: what is behind it is not looked at"""
    return "wait:600," + "".join(f"expect:text={x.split(',')[0]}{'$' * (',' not in x)}," for x in lines)


@check("below a short list")
def short_lists(d):
    """What there is to know about the row chosen: the first names in a folder, the kind and the date of a file, what would come there. And not
    what nobody is to see."""
    r = Run(d)
    kinds = {"a.mp3": "Song", "b.m3u8": "Playlist", "c.jpg": "Photo", "d.avi": "Video", "e.txt": "Book", "f.xyz": "Can't be opened"}
    t = {"/A": None, "/A/In": None, **{f"/A/In/{n} of them.txt": b"1" for n in ("One", "Two", "Three", "Four", "Five", "Six")}, "/A/In/.Trash-1000": None, "/A/In/A02OS.CFG": b"1",
         "/B": None, "/B/None": None, "/B/None/._x": b"1", "/B/Some": None, "/B/Some/Song.mp3": b"1", "/B/Some/More": None, "/C": None, **{f"/C/{k[0]}": None for k in kinds}, **{f"/C/{k[0]}/{k}": b"1" for k in kinds}}
    fill(r.v[CARD], t)
    fill(r.v[OWN], {"/Music": None, "/Music/1.mp3": b"1"})
    files = r.files()
    way = lambda path: TO_FILES + Pilot(*files).into(CARD, path)
    first, nobody = [f"{n} of them.txt" for n in ("One", "Two", "Three", "Four")], "expect:notext=Six,expect:notext=A02OS,expect:notext=.Trash"
    r.go(way("/A/In") + says("New folder", *first, "6 inside") + "expect:notext=Five," + nobody)
    locked = "readonly:2,cardout,wait:2000,cardin,"  # there is one row less then
    r.go(locked + way("/A/In") + says(*first, "Five of them.txt", "6 inside") + "expect:notext=New folder," + nobody)
    r.go(locked + way("/B/None") + says("Nothing in here", "Empty") + "down," + says("Song.mp3", "More", "2 inside") + "expect:notext=Nothing,m," + says("Nothing in here") + "expect:notext=Song.mp3")
    for name, kind in kinds.items():
        r.go(way(f"/C/{name[0]}/{name}") + says(name, kind, "Sep 1, 2025", "1 B"))
    r.go(way("/C") + "play,wait:600,expect:text=1 inside$,expect:notext=a.mp3")  # the list is long
    copy = Pilot(*files)
    r.go(TO_FILES + copy.into(CARD, "/B/Some") + copy.menu("copy") + "play," + says("Copy here", "+ Some") + "down," + says("Music", "1.mp3") + "expect:notext=+ Some")
    v = r.v[CARD]
    v.change(next(e for e in v.tree() if e.path == "/A/In"), start=0xFFFFF0)  # far behind the end
    r.go(way("/A/In") + says("Can't be read") + "expect:notext=inside,play," + says("Can't be read", "Check the card."))
    r.go(TO_FILES + "down,play,wait:300,play,wait:300,back,wait:300,back,wait:300,play,wait:300,play,wait:300,back,wait:300,expect:text=Music$")
    # nothing in it
    r.v = [small(r.img, "fat32"), small(r.own, "own")]
    r.go(TO_FILES + "play," + says("Empty") + "expect:text=SD card: ,back,wait:300,down,play," + says("Empty"))
    r.go(TO_FILES + "down,play," + says("Empty", "Only a computer can") + "expect:text=Built-in: ", BUILTIN_WRITE="")


@check("the pages of the storages")
def store_pages(d):
    """How large, how much is free, what is wrong, and what can be done about it"""
    r = Run(d, lambda p: make(p, "fat32", 64, 512, name="MUSIC"), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    fill(r.v[CARD], {"/Music": None, "/Music/1.mp3": b"1"})
    whole, own = (room(v).split(" of ")[1].replace(" free$", "") for v in r.v)
    left, card = room(r.v[CARD]).split(" of ")[0] + " MB free", "SD card"
    r.go(TO_FILES + "next," + says(card, whole, "FAT32", "MUSIC", left, "Open", "Check card", "Format card") + "back,wait:300,down,next," + says("Built-in", own, "Add files: Settings,", "Storage, Copy files", "Open") + "expect:notext=Check card,expect:notext=MUSIC$")
    r.go("readonly:2,cardout,wait:2000,cardin," + TO_FILES + "next," + says(card, whole, "MUSIC", "Can't be changed") + "expect:notext=" + left)
    r.go(TO_FILES + "next,wait:600,cardout,wait:4200," + says(card, "No card", "Insert a card to see", "its files") + "play,wait:200,down,wait:200,play,wait:300,cardin,wait:3000," + says(whole, left, "Open"))
    # it goes while a folder on it is seen, and comes back
    r.go(TO_FILES + "play,wait:300,play,wait:300,expect:text=1.mp3$,cardout,wait:4200," + says(card, "No card", "Insert a card to see") + "cardin,wait:3000," + says(whole, "Open") + "play,wait:300,expect:text=Music$,back,wait:300,back,wait:300,expect:screen=11")
    rubbish(r.img, 200000)
    size = Path(r.img).stat().st_size
    r.go(TO_FILES + "m,wait:200,next," + says(card, "Can't be read", "Format it to use its", f"{size / 1e6:.0f} MB here", "Check card", "Format card") + "expect:notext=Open$")


@check("how much is free")
def room_left(d):
    """In the unit of the whole, or in its own"""
    def amount(n):
        for unit in "B", "KB", "MB", "GB":
            if n < 1000 or unit == "GB":
                return (f"{n:.1f}" if n < 10 and .05 <= n % 1 < .95 else f"{n:.0f}") + " " + unit
            n /= 1000
    r = Run(d, lambda p: make(p, "exfat", 3200, 32768), None)
    keep, seen = r.keep(), set()
    for used in 0, 1900 << 20, 2560 << 20, 3190 << 20:
        r.back(keep)
        v = r.v[CARD]
        if used:
            v.add("/big.avi", b"", size=used)
            v.settle()
        v = fat.Volume(v.card)
        v.check()
        left, whole = (amount(n * v.size) for n in (v.free, v.clusters))
        says = f"{left.split()[0]} of {whole} free$" if left.split()[1] == whole.split()[1] else f"{left} free$"
        r.go(TO_FILES + f"wait:900,expect:text={says},next,wait:900,expect:text={whole}$,expect:text={left} free$")
        seen.add(left.split()[1])
    assert seen == {"GB", "MB"}, seen


@check("it says that it is done")
def told(d):
    """For two seconds, as there are up to four lines to be read; any button closes it at once"""
    r = Run(d)
    fill(r.v[CARD], {"/A": None, "/A/1.txt": b"1", "/B": None})
    fill(r.v[OWN], {"/C": None})
    files, keep, n = r.files(), r.keep(), 0
    for job in ("copy", CARD, "/A/1.txt", CARD, "/B"), ("move", CARD, "/A", OWN, "/C"), ("delete", CARD, "/A"):
        steps = TO_FILES + before(Pilot(*files).do(*job)) + f"until:text={ENDS[job[0]]},"
        for then in "wait:1500,expect:notext=Menu$,wait:1200,", *(f"wait:200,{k},wait:700," for k in ("play", "back", "next", "prev", "m", "down")):
            r.go(steps + then + "expect:text=Menu$,expect:screen=12")
            r.check(expected(files, *job))
            r.back(keep)
            n += 1
    return f"{n} times"


def ink(path, x0, y0, x1, y1, far=.45):
    """Of a picture: the points in there that differ from what is behind them"""
    b = Path(path).read_bytes().split(b"\n", 3)
    w = int(b[1].split()[0])
    light = {(x, y): max(b[3][(y * w + x) * 3:][:3]) for y in range(y0, y1) for x in range(x0, x1)}
    back = sorted(light.values())[len(light) // 4]
    most = max(abs(v - back) for v in light.values())
    return {p for p, v in light.items() if abs(v - back) > most * far}


@check("what stands in the rings")
def rings(d):
    """It is in the middle: the storage's sign in the small ones, how full it is in the large ones, how far it is in the others. And under "Copy to"
    and "Move to" the same name stands behind another sign."""
    r = Run(d, lambda p: make(p, "exfat", 40, 4096))
    for s in CARD, OWN:
        fill(r.v[s], {"/A": None, "/Short.txt": b"1" * 9000000})
    files, shot = r.files(), lambda name: f"wait:900,shot:{d}/{name}.ppm,"
    r.go(TO_FILES + shot("own-small") + "next," + shot("card") + "back,wait:300,down," + shot("card-small") + "next," + shot("own"))
    for what, s in ("copy", OWN), ("move", CARD):  # either way it is the card that is proposed
        pilot = Pilot(*files)
        r.go(TO_FILES + pilot.into(s, "/Short.txt") + pilot.menu(what) + shot(what))
    r.go(TO_FILES + before(Pilot(*files).do("copy", CARD, "/Short.txt", CARD, "/A")) + "until:text=5%,"  + shot("far"), WRITE=9000)
    for name, x, y, size in ("card-small", 101, 42, 10), ("own-small", 101, 102, 10), ("card", 30, 43, 15), ("own", 30, 47, 15), ("far", 63, 58, 22):
        there = {(i, k) for i, k in ink(f"{d}/{name}.ppm", x - size, y - size, x + size + 1, y + size + 1) if (i - x) ** 2 + (k - y) ** 2 <= size * size}
        middle = [(min(p[i] for p in there) + max(p[i] for p in there)) / 2 for i in (0, 1)]
        assert abs(middle[0] - x) <= 1.5 and abs(middle[1] - y) <= .5, f"{name}: in the middle of {x}, {y}: {middle}"
    copy, move = (ink(f"{d}/{what}.ppm", 0, 142, 128, 158) for what in ("copy", "move"))
    left = min(x for x, _ in copy)
    assert copy != move and {p for p in copy if p[0] > left + 12} == {p for p in move if p[0] > left + 12} and len({x for x, _ in copy}) > 40, "the sign before the name"


@check("counting how much is free")
def free_room(d):
    """That takes some seconds with a large card that does not know it. Every page that shows it says so, and then has it without a button. Nor does
    it say how full the card is before."""
    r = Run(d, lambda p: make(p, "fat32", 900, 1024), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    fill(r.v[CARD], {"/Empty": None, "/Music": None, "/Music/1.mp3": b"1"})
    r.v[CARD].add("/Much.bin", b"", size=300 << 20)
    r.v[CARD].settle()
    pilot, all_of_it = Pilot(*r.files()), room(r.v[CARD])
    left = all_of_it.split(" of ")[0] + " MB free"
    r.v[CARD].put(r.v[CARD].ss + 488, b"\xff" * 4)
    here = pilot.into(CARD, "/Music/1.mp3") + pilot.menu("copy")
    for way, now, then in (("", "Counting$", all_of_it), ("next,wait:200,", "Counting$", left), ("play,wait:200,play,wait:200,", "SD card: Counting$", f"SD card: {left}$"),
                           (here, "Counting$", all_of_it), (here + "down,wait:200,play,wait:200,", "SD card: Counting$", f"SD card: {left}$")):
        before, after = {"": ("expect:notext=FAT,expect:notext=3,", ",expect:notext=full"), "next,wait:200,": ("expect:notext=full$,", ",expect:text=34%$,expect:text=full$")}.get(way, ("", ""))
        r.go(TO_FILES + way + f"expect:text={now},{before}wait:20000,expect:light,expect:text={then}{after}", SECTOR=12000)  # "until" would wake it, and all would be drawn anew


@check("how full it is when that cannot be read")
def not_counted(d):
    """A bad contact just then, or a damaged table: no number is right then, and there is none. Not in the ring, not below a folder, and least of all where
    all on the card is about to be deleted"""
    bad, none = "expect:text=Parts can't be read$,", "expect:notext=%,expect:notext= free,expect:notext=Counting,"
    last = "play,wait:300,expect:screen=12,"
    for kind, mb, cluster in ("fat12", 100, 32768), ("fat16", 100, 4096), ("fat32", 100, 1024), ("exfat", 100, 32768), ("fat32", 900, 1024):
        r = Run(d, lambda p: make(p, kind, mb, cluster), None)
        fill(r.v[CARD], {"/Empty": None, "/Music": None, "/Music/1.mp3": b"1"})
        if kind == "fat32":
            r.v[CARD].put(r.v[CARD].ss + 488, b"\xff" * 4)  # it does not say itself how much is free
        r.go(TO_FILES.removesuffix(last) + ("err:1," + last if mb < 900 else last + "expect:text=Counting$,wait:1500,err:1,") + "wait:4000," + bad  # of the large one some has been counted
             + "down,wait:200,m,wait:400," + bad + none + "next,wait:400," + bad + none + "back,wait:300,err:0,play,wait:300,play,wait:900,expect:text=New folder$,expect:text=SD card$," + none
             + "back,wait:300,back,wait:300,next,wait:300," + "down,wait:60," * 2 + "play,wait:300,expect:text=Are you sure?$," + bad + "expect:notext=Almost empty,expect:notext=of files,back", SECTOR=12000)


@check("the bar beside a list")
def beside(d):
    """It leaves the highlight alone, with its round corners, as it does beside the songs"""
    r = Run(d)
    fill(r.v[CARD], {"/Music": None, **{f"/Music/Song {i}.mp3": b"m" for i in range(9)}, **{f"/Folder {i}": None for i in range(8)}})
    in_files, songs = TO_FILES + "play,wait:300,", "wait:3500,play,wait:600,play,wait:900,expect:text=Song 0$,"
    for steps, n in (in_files, 0), (in_files, 1), (in_files, 5), (in_files, 8), (songs, 0), (songs, 3):
        r.go(steps + ("down," + W) * n + f"wait:300,shot:{d}/bar.ppm", NOART="1")  # the waves of the artwork are not the same on both sides
        b = Path(f"{d}/bar.ppm").read_bytes()[-128 * 160 * 3:]
        at = lambda x, y: b[(y * 128 + x) * 3:][:3]
        near = lambda p, q: all(abs(i - j) < 24 for i, j in zip(p, q))
        most = max(sum(at(9, y)) for y in range(21, 136))
        row = [y for y in range(21, 136) if sum(at(9, y)) > most * .6]  # where the highlight is; its glow is weaker
        assert 19 <= len(row) <= 21, f"{n}: no highlight: {row}"
        for y in row:
            left, right = [at(x, y) for x in range(2, 10)], [at(127 - x, y) for x in range(2, 10)]
            assert all(map(near, left, right)), f"{'songs' if steps == songs else 'Files'}, {n} down, row {y}: {[tuple(p) for p in left]} on the left, {[tuple(p) for p in right]} on the right"
        assert not all(near(at(127, y), at(1, y)) for y in range(21, 134)), "there is no bar"


@check("an idle page")
def idle(d):
    """Nothing is drawn while nothing happens: that would only empty the battery. And nothing is said of a folder that cannot be read."""
    r = Run(d)
    fill(r.v[CARD], {"/Songs": None, "/Songs/1.txt": b"1", "/a.txt": b"2"})
    fill(r.v[OWN], {"/Songs": None})
    pages = {"both": "", "the card": "next,", "a folder": "play,", "a file": "play,down,", "a menu": "play,next,", "where to": "play,next,down,play,", "where to, there": "play,next,down,play,wait:200,play,",
             "a question": "play," + in_menu("delete"), "details": "play," + in_menu("details")}  # the page for a name has a cursor that blinks
    for name, steps in pages.items():
        drawn = []
        for ms in 2500, 9500:
            r.go(TO_FILES + steps.replace(",", ",wait:200,") + f"wait:{ms}")
            drawn.append(int(re.search(r"(\d+) blits", r.out)[1]))
        assert drawn[0] == drawn[1], f"{name}: {drawn[1] - drawn[0]} times in seven seconds"
    v = r.v[CARD]
    v.change(next(e for e in v.tree() if e.path == "/Songs"), start=0xFFFFF0)  # far behind the end
    r.go(TO_FILES + "play,wait:900,expect:text=Songs$,expect:notext=Empty,expect:notext=0 inside")


def room(v):
    """What Files says of a storage on the first page"""
    v = fat.Volume(v.card)
    v.check()
    left, whole = (n * v.size / 1e6 for n in (v.free, v.clusters))
    return f"{left:.0f} of {whole:.0f} MB free$"


@check("where to")
def where_to(d):
    """A copy asks for the storage first, with the free room of both, and proposes the other one; there it is in the folder of the same
    name. A storage that cannot be written says why."""
    r = Run(d, lambda p: make(p, "fat32", 200, 1024), lambda p: make(p, "fat32", 100, 1024, 1024, 0))
    rnd, deep = random.Random(4), "/" + "/".join(["d" * 50] * 4 + ["e" * 49])  # 254 letters: with "1:" in front it is too long
    fill(r.v[CARD], {"/Music": None, "/Music/Album": None, "/Music/Album/1.txt": rnd.randbytes(9000), "/Music/Album/2.txt": b"2", "/Only here": None, "/Only here/In it": None, "/Only here/In it/a.txt": b"a",
                     **{"/".join(deep.split("/")[:i]): None for i in range(2, 7)}, deep + "/a.txt": b"deep"})
    fill(r.v[OWN], {"/Music": None, "/Music/Others": None, "/Photos": None})
    files, keep = r.files(), r.keep()

    def asked(store, path, what="copy", **how):
        p = Pilot(*files, **how)
        return TO_FILES + "wait:300," + p.into(store, path) + p.menu(what) + f"wait:300,expect:text={what.capitalize()} to$,"

    album, both = asked(CARD, "/Music/Album"), f"expect:text=SD card$,expect:text={room(r.v[CARD])},expect:text=Built-in$,expect:text={room(r.v[OWN])},expect:notext=Settings,"
    # Play all the way: it goes to the other one
    r.go(album + both + "play,wait:300,expect:text=Music$,expect:text=Copy here$,expect:text=Others$,expect:text=Built-in: ,play,until:text=Copied$," + SEEN + "expect:screen=12")
    r.check(expected(files, "copy", CARD, "/Music/Album", OWN, "/Music"))
    r.back(keep)
    r.go(asked(OWN, "/Music/Others") + "play,wait:300,expect:text=Music$,expect:text=Album$,expect:text=SD card: ,play,until:text=Copied$," + SEEN + "expect:screen=12")
    r.check(expected(files, "copy", OWN, "/Music/Others", CARD, "/Music"))
    r.back(keep)
    # the same one, and to move something it is the same one from the start
    r.go(album + "down,wait:300,play,wait:300,expect:text=Album$,expect:text=SD card: ,play,until:text=There is a")
    r.go(asked(CARD, "/Music/Album", "move") + both + "play,wait:300,expect:text=Move here$,expect:text=Album$,expect:text=SD card: ")
    # back, one step after the other
    r.go(album + "play,wait:300,back,wait:300,expect:text=Built-in$,expect:text=Copy here$,expect:text=Photos$,back,wait:500,expect:text=Copy to$," + both
         + "back,wait:700,expect:text=Music$,expect:text=Album$,expect:text=2 inside$,expect:notext=Copy here$,back,wait:300,expect:text=SD card$,back,wait:300,expect:text=Files$,back,wait:300,expect:screen=11")
    # a folder that there is only here: the next one above it
    for path in "/Only here/In it/a.txt", deep + "/a.txt":
        r.go(asked(CARD, path) + "play,wait:300,expect:text=Built-in$,expect:text=Copy here$,expect:text=Music$,expect:text=Photos$")
    # only the card can be written
    why = "expect:text=Only a computer$,expect:text=can copy to it$,expect:text=Settings,"  # Settings, Copy files
    only = {"writable": (True, False)}
    r.go(asked(CARD, "/Music/Album", **only) + why + "down,wait:300,play,wait:300,expect:text=Can't be changed$,wait:2500,down,wait:300,expect:text=Copy to$," + why + "play,wait:300,expect:text=SD card: ", BUILTIN_WRITE="")
    r.go(asked(OWN, "/Music/Others", **only) + why + "play,wait:300,expect:text=SD card: ,expect:text=Album$", BUILTIN_WRITE="")
    # only the player can
    why, only = "expect:text=It is locked and$,expect:text=can't be changed$,expect:notext=Settings,", {"writable": (False, True)}
    r.go("readonly:2,cardout,wait:2000,cardin," + asked(CARD, "/Music/Album", **only) + why + "down,wait:300,play,wait:300,expect:text=Can't be changed$,down,wait:300,play,wait:300,expect:text=Built-in: ")
    # no card, one that comes, and one that goes: with what was to be copied, or without
    others = asked(OWN, "/Music/Others")
    r.go(others + "cardout,wait:4200,expect:text=Copy to$,expect:text=No card$,expect:text=Put one in$,play,wait:300,expect:text=Insert a card$,wait:2500,cardin,wait:3000,"
         + f"expect:text=Copy to$,expect:text={room(r.v[CARD])},play,wait:300,expect:text=SD card: ,expect:text=Album$")
    r.go(others + "play,wait:300,expect:text=SD card: ,cardout,wait:4200,expect:text=Copy to$,expect:text=No card$,cardin,wait:3000,play,wait:300,expect:text=Album$,m,wait:100,down,wait:100,play,until:text=Copied$," + SEEN)
    r.check(expected(files, "copy", OWN, "/Music/Others", CARD, "/Music"))
    r.back(keep)
    r.go(album + "cardout,wait:4200,expect:text=Files$,expect:text=No card$,back,wait:300,expect:screen=11")
    r.go(album + "play,wait:300,cardout,wait:4200,expect:text=Files$,expect:text=No card$,back,wait:300,expect:screen=11")
    r.check(files)
    rubbish(r.img, 200000)
    r.go(others.replace(TO_FILES + "wait:300,down,", TO_FILES + "wait:300,") + "expect:text=Can't be read$,m,wait:300,play,wait:300,expect:text=Can't be read$")


@check("the date of what is new")
def dates(d):
    """That of the clock if it is set. A copy has the date of the first one."""
    made = lambda v, p: next(e.time for e in fat.Volume(v.card).tree() if e.path == p)
    for clock, want in ("clock:2027-03-05 21:04:06,", (47 << 9 | 3 << 5 | 5) << 16 | 21 << 11 | 4 << 5), ("", (45 << 9 | 1 << 5 | 1) << 16):
        for kind, cluster in ("fat32", 1024), ("exfat", 4096):
            r = Run(d, lambda p: make(p, kind, 100, cluster))
            fill(r.v[CARD], {"/A": None, "/A/one.txt": b"1", "/B": None}, time=0x5A216000)
            fill(r.v[OWN], {"/C": None}, time=0x5A216000)
            files, job = r.files(), ("copy", CARD, "/A", OWN, "/C")
            r.go(TO_FILES.replace("wait:3000,", "wait:3000," + clock, 1) + Pilot(*files).do(*job))
            r.check(expected(files, *job))
            assert made(r.v[OWN], "/C/A") == made(r.v[OWN], "/C/A/one.txt") == 0x5A216000
            r.go(to_format(True).replace("wait:3000,", "wait:3000," + clock, 1) + FORMAT + "until:text=Ready$,wait:900,back,wait:300", **FAST)
            r.v[CARD] = fat.Volume(fat.opened(r.img))
            for p in "/Music", "/Photos", "/Videos", "/Books":
                is_now = made(r.v[CARD], p)
                assert is_now == want if not clock else 0 <= is_now - want < 32 * 10, f"{p}: {is_now:08x} instead of {want:08x}"


@check("what a file opens")
def opens(d):
    """The player or the program that belongs to it. Back from there leads to the same place, or to the file that was on show last."""
    r = Run(d, lambda p: make(p, "exfat", 40, 4096), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    picture = f"{d}/a.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120", "-frames:v", "1", picture], check=True)
    picture = Path(picture).read_bytes()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25", "-f", "lavfi", "-i", "sine=440", "-t", "9", f"{d}/film.mkv"], check=True)
    subprocess.run([sys.executable, SIM.parent.parent / "tools/video.py", f"{d}/film.mkv", "-o", d], check=True, capture_output=True)
    film = Path(f"{d}/film.avi").read_bytes()
    s = song(d, "short")
    t = {"/Mix": None, "/Mix/1 Song.mp3": s, "/Mix/2 Other.mp3": s, "/Mix/a.jpg": picture, "/Mix/b.jpg": picture, "/Mix/c.txt": b"Once upon a time there was a player. " * 90, "/Mix/d.avi": film, "/Mix/dd.avi": b"RIFF", "/Mix/e.pdf": b"%PDF", "/Mix/f.jpg": b"no picture",
         "/REC": None, "/REC/MEMO0001.WAV": song(d, "wav")}
    for v in r.v:
        fill(v, t)
    files, keep, home = r.files(), r.keep(), "back,wait:400," * 2 + "expect:text=Files$,back,wait:400,expect:screen=11,"
    at = lambda name: f"expect:screen=12,expect:text=Mix$,next,wait:300,expect:text={name}$,back,wait:300,"

    def go(steps):  # from the beginning: after a song Home has another tile in front
        r.back(keep)
        r.go(steps)
        differ(r.files(), files)

    for store in CARD, OWN:
        to = lambda name: TO_FILES + Pilot(*files).into(store, "/Mix/" + name)
        go(to("1 Song.mp3") + "play,wait:1500,expect:screen=100,expect:text=1 Song$,back,wait:400," + at("1 Song.mp3") + "play,wait:300,expect:text=It is playing,wait:1800,gaps:0," + home)
        # its options: the equalizer needs the memory, and so does Music
        song_menu = to("1 Song.mp3") + "play,wait:1500,expect:screen=100,m,wait:300,expect:screen=8," + "down,wait:100," * IN_SONG["tone"]
        go(song_menu + "next,wait:500,expect:screen=12,expect:text=Equalizer$,back,wait:400,expect:screen=8,back,wait:400,expect:screen=100,back,wait:400,expect:screen=11,play,wait:400,expect:screen=12,expect:text=Files$,gaps:0")
        go(song_menu + "down,wait:100," * (IN_SONG["folder"] - IN_SONG["tone"]) + "expect:text=Show in folder$,play,wait:600,expect:screen=1,expect:text=Mix$,expect:text=1 Song$,back,wait:300,back,wait:300,expect:screen=0,gaps:0")
        # the next one, by itself, while Files is on show
        go(to("1 Song.mp3") + "play,wait:1500,back,wait:400,expect:playing=1,wait:24000,expect:playing=1,state," + at("1 Song.mp3") + "gaps:0")
        assert 0 < playing(r) < 9, "the next song does not play"
        go(TO_FILES + Pilot(*files).into(store, "/REC/MEMO0001.WAV") + "play,wait:1500,expect:screen=100,expect:text=Memo 1$,gaps:0,back,wait:400,expect:text=REC$,next,wait:300,expect:text=MEMO0001.WAV$,back,wait:300," + home)
        go(to("a.jpg") + "play,wait:1500,expect:screen=12,expect:notext=Mix$,back,wait:500," + at("a.jpg") + home)
        go(to("a.jpg") + "play,wait:1500,next,wait:1500,back,wait:500," + at("b.jpg") + home)
        go(to("f.jpg") + "play,wait:2500,back,wait:500,until:text=Mix$,next,wait:300,expect:text=Details$,back,wait:300," + home)
        go(to("c.txt") + "play,wait:1500,expect:text=\u034fOnce upon,back,wait:500," + at("c.txt") + home)
        go(to("d.avi") + "play,wait:1500,expect:screen=12,expect:notext=Mix$,expect:text=0:09$,expect:speaker,back,wait:500,expect:quiet," + at("d.avi") + home)
        go(to("dd.avi") + "play,wait:900,expect:screen=12,expect:text=Can't play this$,back,wait:500," + at("dd.avi") + home)
        go(to("dd.avi") + "play,wait:900,prev,wait:900,next,wait:900,expect:quiet,back,wait:500," + at("dd.avi") + home)  # it is not left for another one
        go(to("e.pdf") + "play,wait:300,expect:text=File$,expect:text=Copy to...$,expect:notext=Open$,back,wait:300," + home)  # nothing opens it: its menu comes
        go(to("1 Song.mp3") + "play,wait:1500,back,wait:400," + "down," + W + "down," + W + "down," + W + "down," + W + "down," + W
             + "play,wait:1500,expect:text=0:09$,expect:speaker,back,wait:500,expect:notext=Continue your song?," + at("d.avi") + "back,wait:400,back,wait:400,expect:screen=12,back,wait:400,expect:screen=11,expect:notext=Continue your song?,back,wait:400,expect:screen=0,expect:text=Continue your song?")


@check("the longest names")
def longest(d):
    """255 letters in folders whose own path is long as well: everything opens or says that it can't, in Files and in Music, and a film can be deleted"""
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x128:r=10", "-f", "lavfi", "-i", "sine=440:r=22050", "-t", "9", "-c:v", "mjpeg", "-huffman", "default", "-pix_fmt", "yuvj420p",
                    "-c:a", "pcm_s16le", f"{d}/film.avi"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120", "-frames:v", "1", f"{d}/a.jpg"], check=True)
    whole = lambda c, end: c * (255 - len(end)) + end
    s, film, photo = song(d, "short"), Path(f"{d}/film.avi").read_bytes(), Path(f"{d}/a.jpg").read_bytes()
    for kind in "fat32", "exfat":
        r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512}.get(kind, 4096)), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
        f = "/Music/" + "D" * 90 + "/" + "E" * 90
        t = {"/Music": None, "/Music/" + "D" * 90: None, f: None, f"{f}/{whole('a', '.m3u')}": b"1.mp3\n", f"{f}/{whole('b', '.mp3')}": s, f"{f}/{whole('c', '.jpg')}": photo,
             f"{f}/{whole('d', '.txt')}": b"Once upon a time there was a player. " * 90, f"{f}/{whole('e', '.avi')}": film, f"{f}/{whole('f', '.pdf')}": b"nothing opens it", f"{f}/1.mp3": s}
        for v in r.v:
            fill(v, t)
        for store in CARD, OWN:
            files = r.files()
            at = lambda c: TO_FILES + Pilot(*files).into(store, next(p for p in t if p.startswith(f"{f}/{c * 9}")))
            keep = r.keep()
            for c, seen in ("a", "Name too long$"), ("b", "bbbb"), ("c", None), ("d", "\u034fOnce upon"), ("e", "0:09$"), ("f", "Details$"):
                r.back(keep)
                r.go(at(c) + "play,wait:1500," + (f"expect:text={seen}," if seen else "expect:notext=EEEE,") + "back,wait:900," + "back,wait:400," * 5)
                differ(r.files(), files)
            r.back(keep)
            r.go(at("e") + "play,wait:1500,m,wait:300,down,down,down,wait:200,expect:text=Delete$,play,wait:300,expect:text=Are you sure?$,down,play,wait:2500,expect:notext=Can't,back,wait:900,back,wait:900")
            files[store].pop(next(p for p in t if p.startswith(f"{f}/eeee")))
            differ(r.files(), files)
        r.back(r.keep())
        r.go("wait:3000,play,wait:900,play,wait:900,play,wait:900," + "down,down,wait:300,play,wait:300,expect:text=Name too long$,wait:3000,m,wait:200,play,wait:900,expect:playing=1," + "back,wait:900," * 5)
        r.check()


@check("Back at any moment")
def stops(d):
    rnd = random.Random(1)
    t = {"/A": None, **{f"/A/{i}.mp3": rnd.randbytes(rnd.randrange(60000)) for i in range(12)}, "/A/Long.wav": rnd.randbytes(700000)}
    results = set()
    for kind, what, at, to in ("fat32", "copy", CARD, OWN), ("exfat", "copy", OWN, CARD), ("fat16", "move", CARD, OWN), ("exfat", "delete", CARD, None), ("fat32", "copy", CARD, CARD):
        r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512, "exfat": 4096}.get(kind, 1024)))
        fill(r.v[at], {**t, "/B": None, "/B/other.txt": b"other"})
        if to not in (at, None):
            fill(r.v[to], {"/B": None, "/B/other.txt": b"another"})
        keep = r.keep()
        files = r.files()
        job = (what, at, "/A") + ((to, "/B") if to is not None else ())
        for wait in 1, 90, 400, 1000, 1700, 2600, 4000, 5500, 9000:
            r.back(keep)
            steps = Pilot(*files).do(*job)
            r.go(TO_FILES + steps[:steps.rindex("until:")] + f"wait:{wait},back,wait:2500,back,wait:600")
            r.check()
            have, want = r.files(), expected(files, *job)
            allowed(have, files, want, what, at, to)
            results.add((job[0], sum(len(h) for h in have)))
    return f"{len(results)} different results"


@check("no room")
def no_room(d):
    """It says so before it begins; and if the storage was wrong about that, no half file stays"""
    rnd = random.Random(2)
    for kind in "fat16", "fat32", "exfat":
        r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512, "exfat": 4096}.get(kind, 1024)))
        fill(r.v[OWN], {"/A": None, **{f"/A/{i}.mp3": rnd.randbytes(150000) for i in range(8)}})
        r.v[CARD].leave(1 if kind == "exfat" else 64)
        v = r.v[CARD]
        if kind == "exfat":
            v.add("/fills.bin", b"", size=(v.clusters - 160) * v.size)
        v.settle()
        files, job = r.files(), ("copy", OWN, "/A", CARD, "/")
        r.go(TO_FILES + Pilot(*files).do(*job, end="It needs"))
        r.check(files)
        if kind != "fat32":  # it says itself how much is free there, and that may be wrong
            continue
        v.put(v.ss + 488, struct.pack("<I", 70000))
        r.go(TO_FILES + Pilot(*files).do(*job, end="Stopped$"))
        r.check()
        have, want = r.files(), expected(files, *job)
        allowed(have, files, want, *job[:2], CARD)
        assert 2 < len(have[CARD]) < len(want[CARD]), len(have[CARD])
    # a device that does not care about that number leaves one that is too small, after somebody has deleted songs there
    for says in 0, 5:
        r = Run(d, "fat32")
        fill(r.v[OWN], {"/A": None, **{f"/A/{i}.mp3": rnd.randbytes(150000) for i in range(3)}})
        v = r.v[CARD]
        v.settle()
        v.put(v.ss + 488, struct.pack("<I", says))
        files = r.files()
        r.go(TO_FILES + Pilot(*files).do(*job, end="Copied$"))
        r.check(expected(files, *job))


@check("a card that says it is full")
def says_full(d):
    """It was, then a computer deleted songs on it and was never told to let go of it. What such a card says about itself counts for nothing"""
    more = TO_FILES[:TO_FILES.index("expect:screen=11,") + 17]
    look = "next,wait:60," * ENTRY["files"] + "play,wait:4000,expect:text=103 of 103 MB free,back,wait:300," + "prev,wait:60," * ENTRY["files"]
    record = "next,wait:60," * ENTRY["recorder"] + "play,wait:1500,expect:notext=The card is full,play,wait:4000,back,wait:2500"
    for says in 0, 40:
        for first in "", look:
            r = Run(d, lambda p: make(p, "fat32", 100, 1024), None)
            fill(r.v[CARD], {"/Music": None, "/Music/1.mp3": song(d, "short")})
            v = r.v[CARD]
            v.settle()
            v.put(v.ss + 488, struct.pack("<I", says))
            r.go(more + first + record)
            r.go(setting("off", 1) + "wait:3000")
            v = fat.Volume(v.card)
            there = v.files()
            assert len(there["/A02OS.CFG"]) >= 1024 and len(there["/REC/MEMO0001.MP3"]) > 40000, {p: c and len(c) for p, c in there.items()}
            assert not v.check(), v.check()


@check("empty storages")
def empty(d):
    """How much is free is there as soon as it is counted, though the ring does not move then"""
    for kind, says in ("exfat", "65 of 65 MB"), ("fat16", "67 of 67 MB"), ("fat32", "66 of 66 MB"):
        r = Run(d, lambda p: make(p, kind, 64, 2048 if kind == "fat16" else 512), lambda p: make(p, kind, 64, 2048 if kind == "fat16" else 512, 512, 0))
        r.v[CARD].put(r.v[CARD].ss + 488, bytes(4)) if kind == "fat32" else None
        r.go(TO_FILES + f"wait:4000,expect:text={says} free")


@check("the last cluster")
def last_cluster(d):
    """A new folder takes one before its own folder turns out to have no room for its entry: it is given back"""
    n = 0
    for kind in "exfat", "fat32", "fat16":
        for where in "0", "0.5":
            path = f"{d}/card"
            v = make(path, kind, 40, {"exfat": 4096, "fat16": 1024}.get(kind, 512))
            entries = v.size // 32 - 12  # what is left is not enough for a long name
            fill(v, {"/A.bin": bytes(range(256)) * 900, "/To": None, **{f"/To/{i:03} is here": b"x" for i in range(entries // (3 if v.ex else 2))}, "/B.bin": bytes(range(256)) * 900})
            one = next(c for c in range(2 + v.clusters // 3, v.clusters) if not (v.bit(c) if v.ex else v.fat(c)))
            v.leave(v.clusters + 9)  # none
            v.fat_set(one, 0)
            if v.ex:
                v.bit(one, 0)
            v.settle()
            assert not v.check(), v.check()
            files = v.files()
            Path(f"{d}/new").write_bytes(b"new")
            name = "/To/" + "A folder" * 25 + "/new"
            r = subprocess.run([SIM, path, "put", f"{d}/new", name], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "AT": where})
            v = fat.Volume(v.card)
            assert f"open {name}: 5" in r.stdout and not v.check() and v.files() == files, (kind, r.stdout, v.check())
            n += 1
    return f"{n} times"


@check("a damaged beginning")
def damaged_beginning(d):
    """A size that wraps around looks right, and all would lie elsewhere. Nothing is written to such a card"""
    r = Run(d, lambda p: make(p, "fat32", 40, 512))
    fill(r.v[CARD], {"/Music": None, "/Music/1.mp3": song(d, "short")})
    v = r.v[CARD]
    v.put(36, struct.pack("<I", v.fat_len | 1 << 31))
    before = bytes(v.card[0:len(v.card)]) if len(v.card) < 1 << 28 else None
    r.go("wait:3500,volup,wait:9000," + TO_FILES + "expect:text=Can't be read,wait:900", BUILTIN_WRITE="")
    assert "0 card writes" in r.out and bytes(v.card[0:len(v.card)]) == before, r.out[-300:]


@check("the card is pulled out")
def pulled(d):
    """At any write; and put in again, at once or after the player was switched off"""
    n_all = 0
    for kind, what, at, to in ("fat32", "copy", OWN, CARD), ("exfat", "copy", OWN, CARD), ("fat16", "copy", CARD, CARD), ("exfat", "move", CARD, OWN), ("fat32", "delete", CARD, None), ("fat32", "copy", CARD, OWN):
        r = Run(d, kind)
        top, t = largest(what, tree())
        fill(r.v[at], t)
        if to != at:
            fill(r.v[not at], {"/Zebra.txt": b"already", "/Empty": None})
        keep = r.keep()
        files = r.files()
        job = (what, at, top) + ((to, "/Photos" if to == at else "/Empty") if to is not None else ())
        steps = Pilot(*files).do(*job)
        steps = steps[:steps.rindex("until:")]
        steps = steps[:steps.rindex("play,")]
        for n in 1, 2, 3, 5, 8, 13, 20, 28, 39, 50, 66:
            for after in "cardin,wait:3500,", "back,wait:500,cardin,wait:3500,", "":
                r.back(keep)
                r.go(TO_FILES + steps + f"pull:{n},play,wait:4500," + after + "wait:100")
                if not after:
                    r.go("wait:3000")
                r.check()
                allowed(r.files(), files, expected(files, *job), what, at, to)
                n_all += 1
    # nothing is written to a card that is only read from: there it is a matter of time
    r = Run(d, lambda p: make(p, "exfat", 40, 4096), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    rnd = random.Random(1)
    fill(r.v[CARD], {"/Album": None, **{f"/Album/{i} Song.mp3": rnd.randbytes(500000) for i in range(8)}})
    fill(r.v[OWN], {"/Other": None})
    keep, files = r.keep(), r.files()
    for what in "copy", "move":
        job = (what, CARD, "/Album", OWN, "/Other")
        steps = before(Pilot(*files).do(*job))
        for ms in 60, 300, 700, 1200, 1900, 2800, 4000:
            r.back(keep)
            r.go(TO_FILES + steps + f"wait:{ms},cardout,until:text=You took the card$,wait:300,cardin,wait:3500,back,wait:500,expect:screen=12")
            r.check()
            have = r.files()
            allowed(have, files, expected(files, *job), what, CARD, OWN)
            assert have[CARD] == files[CARD], "something is gone from the card"
            n_all += 1
    return f"{n_all} times"


@check("the card is pulled out at the last moment")
def pulled_late(d):
    """What is said is true: after "Copied", "Moved" or "Deleted" all of it is so, whatever became of the last writes; and nothing is lost"""
    n_all = 0
    for kind, what, at, to in ("fat32", "move", OWN, CARD), ("exfat", "move", OWN, CARD), ("fat16", "move", OWN, CARD), ("exfat", "copy", OWN, CARD), ("fat32", "delete", CARD, None), ("exfat", "move", CARD, OWN):
        r = Run(d, kind)
        top, t = largest(what, tree())
        fill(r.v[at], t)
        fill(r.v[not at], {"/Empty": None})
        keep, files = r.keep(), r.files()
        job = (what, at, top) + ((to, "/Empty") if to is not None else ())
        steps = Pilot(*files).do(*job)
        last = steps.rindex("play,", 0, steps.rindex("until:"))
        r.go(TO_FILES + steps[:last] + "pull:1000000," + steps[last:])
        there = int(re.search(r"(\d+) card writes", r.out)[1])
        want = expected(files, *job)
        for n in range(max(1, there - 9), there + 1):
            r.back(keep)
            said = r.go(TO_FILES + steps[:last] + f"pull:{n}," + steps[last:steps.rindex("until:")] + f"wait:9000,expect:text={ENDS[what]}", ok=False) == 0
            r.go("wait:3500")  # it is back
            r.check()
            have = r.files()
            allowed(have, files, want, what, at, to)
            assert have == want or not said, f"{kind}, {what}: it says {ENDS[what]} but it is not (write {n} of {there})"
            n_all += 1
    return f"{n_all} times"


@check("a bad contact, and music")
def contact(d):
    """The song reads on while the card is started again in the middle of the work, or starts it itself. All is put in order at once"""
    for at in OWN, CARD:
        r = with_music(d, "mp3", at, "fat32")
        files, keep = r.files(), r.keep()
        for what in "copy", "move":
            job = what, CARD, "/Work", CARD, "/To"
            steps = calmly(PLAYING + GO_ON + before(Pilot(*files).do(*job)))
            last = steps.rindex("play,")
            for t in 60, 130, 250, 470, 730:
                r.back(keep)
                run = steps[:last] + f"wait:900,play,wait:{t},cardout,wait:5,cardin,wait:12000,"
                r.go(run + "expect:playing=1", WRITE=4000)
                r.check()
                allowed(r.files(), files, expected(files, *job), what, CARD, CARD)


@check("a card takes nothing any more, and music")
def worn(d):
    """It can still be read: the song goes on, and it is not said that the card was taken out. To put it back in would help nobody"""
    r = with_music(d, "mp3", CARD, "fat32")
    files, keep = r.files(), r.keep()
    for what, moments in ("copy", (0, 60, 130, 250, 470, 730)), ("move", (0, 60, 130, 250)):
        steps = calmly(PLAYING + GO_ON + before(Pilot(*files).do(what, CARD, "/Work", CARD, "/To")))
        last = steps.rindex("play,")
        for t in moments:
            r.back(keep)
            r.go(steps[:last] + f"play,wait:{t},readonly:1,until:text=Not finished$,wait:300,expect:notext=You took the card,wait:3000,expect:playing=1", WRITE=4000)


@check("a jolt moves the card")
def jolt(d):
    """The contact is lost for a moment while a song plays from the card: it goes on. If the card stays out, that is said"""
    for fs in "fat32", "exfat":
        r = with_music(d, "mp3", CARD, fs)
        keep = r.keep()
        for out in 5, 60, 250, 450:
            for t in 700, 1013, 1377:
                r.back(keep)
                r.go(PLAYING + f"wait:{t},cardout,wait:{out},cardin,wait:2500,expect:playing=1")
        r.go(PLAYING + "wait:700,cardout,until:text=Card removed$,expect:playing=0")


@check("the card is put in again while a program is open")
def pulled_and_used(d):
    """Files cannot put it in order then. So nobody writes to it before the program is left: what is undone would take that along"""
    n_all = 0
    for kind, what, at, to in ("fat32", "copy", OWN, CARD), ("exfat", "copy", OWN, CARD), ("fat16", "move", CARD, CARD), ("fat32", "move", CARD, CARD), ("exfat", "delete", CARD, None), ("fat32", "delete", CARD, None):
        r = Run(d, kind)
        rnd = random.Random(9)
        top, t = largest(what, {"/Music": None, "/Photos": None, **{f"/Music/{i}.mp3": song(d, "short")[:20000 + 997 * i] for i in range(5)}})
        fill(r.v[at], t)
        if to != at:
            fill(r.v[not at], {"/Zebra.txt": b"already", "/Empty": None})
        keep, files = r.keep(), r.files()
        job = (what, at, top) + ((to, "/Photos" if to == at else "/Empty") if to is not None else ())
        steps = before(Pilot(*files, writable=(True, False)).do(*job))
        steps, go = steps[:steps.rindex("play,")], "play,wait:3500,"
        r.go(TO_FILES + steps + "pull:1000000," + go, BUILTIN_WRITE="")
        there = int(re.search(r"(\d+) card writes", r.out)[1])
        for n in range(1, there + 1) if FULL else rnd.sample(range(1, there + 1), 9):
            for program in "library", "clock":  # one writes its list to the card, the other the settings
                far = ENTRY[program] - ENTRY["files"]
                r.back(keep)
                log = Path(d) / "log"
                log.unlink(missing_ok=True)
                r.go(TO_FILES + steps + f"pull:{n}," + go + "back,wait:300," * 5 + "expect:screen=0,play,wait:300,expect:screen=11," + ("next," if far > 0 else "prev,") * abs(far) + "wait:60,play,wait:900,cardin,wait:7000,back,wait:400,back,wait:4000", BUILTIN_WRITE="", WLOG=str(log))
                try:
                    v = fat.Volume(r.v[CARD].card)
                    wrong = [w for w in v.check() if "in use" not in w]  # FatFs leaves that as it is while it does not know how much is free
                    assert not wrong and not busy(r.v[CARD]), wrong
                    allowed(r.files(), files, expected(files, *job), what, at, to)
                except AssertionError as e:
                    raise AssertionError(f"{kind}, {what}, out at write {n}, then {program}: {e}") from e
                n_all += 1
    return f"{n_all} times"


@check("a locked card")
def locked(d):
    """Nobody even tries to write to it: each time it would have to be started anew, under the song that plays from it"""
    r = Run(d, lambda p: make(p, "fat32", 100, 1024))
    fill(r.v[CARD], {"/Music": None, "/Music/1.mp3": song(d, "mp3")})
    files = r.files()
    lock = "wait:3000,readonly:2,cardout,wait:2500,cardin,wait:3000,"
    r.go(lock + "play,wait:400,play,wait:600,play,wait:2500,expect:speaker,wait:21000,volup,wait:3000,play,wait:12000,play,wait:3000,expect:speaker,gaps:0", BUILTIN_WRITE="")
    assert "0 card writes" in r.out, r.out[-200:]
    r.go(lock + "next,wait:60," * 3 + "play,wait:300,expect:screen=11," + "next,wait:60," * ENTRY["recorder"] + "play,wait:300,expect:screen=12,expect:text=Card is locked$,play,wait:300,expect:screen=12,expect:text=Try another card$,wait:500", BUILTIN_WRITE="")
    r.check(files)


@check("a bad contact, and the song starts the card")
def contact_song(d):
    """Then nobody else notices that it was away, and what was cut short is to be put in order all the same"""
    for card in "fat32", "exfat":
        r = with_music(d, "mp3", CARD, card)
        files, keep = r.files(), r.keep()
        job = "copy", CARD, "/Work", CARD, "/To"
        steps = calmly(PLAYING + GO_ON + before(Pilot(*files).do(*job)))
        last = steps.rindex("play,")
        for t in range(420, 1300, 80):
            r.back(keep)
            r.go(steps[:last] + f"wait:900,play,wait:{t},cardout,wait:5,cardin,wait:20000", WRITE=9000)
            r.check()
            allowed(r.files(), files, expected(files, *job), "copy", CARD, CARD)


@check("storages that fail")
def failing(d):
    """One transfer fails, or the built-in storage takes no more writes: nothing is left half done. That one is not called the end of the storage"""
    said = 0
    for kind, what, at, to in ("fat32", "copy", OWN, CARD), ("exfat", "copy", CARD, CARD), ("exfat", "move", CARD, OWN), ("fat32", "delete", CARD, None), ("fat32", "copy", CARD, OWN):
        r = Run(d, kind)
        top, t = largest(what, tree())
        fill(r.v[at], t)
        if to != at:
            fill(r.v[not at], {"/Zebra.txt": b"already", "/Empty": None})
        keep = r.keep()
        files = r.files()
        job = (what, at, top) + ((to, "/Photos" if to == at else "/Empty") if to is not None else ())
        steps = Pilot(*files).do(*job)
        steps = steps[:steps.rindex("until:")]
        steps, end = steps[:steps.rindex("play,")], "play,wait:5000,texts,back,wait:2500,back,wait:300"
        tries = [(f"once:{n},", {}) for n in (1, 3, 7, 15, 30, 45, 60, 75, 90, 105)] + [("", {"BUILTIN_WRITE": n}) for n in (1, 2, 5, 11, 20, 33, 60)]
        for how, env in tries:
            r.back(keep)
            r.go(TO_FILES + steps + how + end, **env)
            words = " ".join(r.out.replace("|", " ").split())
            assert env or "Keep a copy" not in words, words[-600:]
            said += "It stopped halfway. Not everything was done" in words
            if env:  # it was closed: what is left to do there comes with the next start
                r.go("wait:3000")
            r.check()
            allowed(r.files(), files, expected(files, *job), what, at, to)
    assert said > 3, f"said only {said} times that it was interrupted"  # in the other cases the second try worked


def each_transfer(d, kind, what):
    """Whichever transfer fails, once: all of it is there, or nothing, and the storage is in order. There is one before anything is noted"""
    r = Run(d, kind)
    fill(r.v[CARD], {"/A": None, "/A/1.mp3": b"1" * 9000, "/A/2.mp3": b"2" * 700, "/B": None, "/Other.txt": b"3" * 3000})
    was, files, ends = r.keep(), r.files(), set()
    job = (what, CARD, "/A") + ((CARD, "/B") if what != "delete" else ())
    steps = before(Pilot(*files).do(*job))
    at, nth = steps.rindex("play,"), 1 + int(os.environ.get("SEED", 1)) % 2
    while True:
        r.back(was)
        r.go(TO_FILES + steps[:at] + f"once:{nth},play,wait:6000,texts,back,wait:2500,back,wait:300,state")
        r.check()
        allowed(r.files(), files, expected(files, *job), what, CARD, CARD if what != "delete" else None)
        said = " ".join(r.out.replace("|", " ").split())
        ends |= {e for e in (ENDS[what].strip("$"), "It stopped halfway", "Keep a copy") if e in said}
        if "still to fail" in r.out:
            break
        nth += 2
    assert len(ends) == 2 and "Keep a copy" not in ends, ends
    return f"{nth} transfers"


for kind in "fat16", "fat32", "exfat":
    for what in ENDS:
        check(f"each transfer fails once, {kind}, {what}")(lambda d, kind=kind, what=what: each_transfer(d, kind, what))


@check("a storage that fails again")
def failing_again(d):
    """Once may be a bad contact. If the next job fails, too, the storage is not to be trusted; one that works in between makes that good"""
    for kind in "fat32", "exfat":
        r = Run(d, kind)
        fill(r.v[CARD], {**tree(), "/Empty": None})
        was, so_far = r.keep(), TO_FILES
        for to, fails, words in (("/Photos", 1, "It stopped halfway. Not everything was done"), ("/Photos", 1, "Nothing can be saved there. Keep a copy of your files"),
                                 ("/Photos", 0, "Copied"), ("/Empty", 1, "It stopped halfway")):
            steps = before(Pilot(*r.files()).do("copy", CARD, "/Music", CARD, to))
            at = steps.rindex("play,")
            for nth in range(40, 200, 7) if fails else (0,):  # many of them only look for something, and are tried again
                r.back(was)
                job = steps[:at] + "forget," + (f"once:{nth}," if nth else "") + "play,wait:9000,texts,back,wait:2500," + "back,wait:800," * 3
                r.go(so_far + job + "expect:screen=0")
                r.check()
                said = " ".join(r.out.rsplit("texts ", 1)[1].replace("|", " ").split())
                if "Not finished" in said:
                    break
            assert words in said, (kind, to, words, said)
            so_far += job + "play,wait:300,expect:screen=11,play,wait:300,expect:screen=12,"


@check("another card is put in")
def exchanged(d):
    """It has a folder and a file of the same names at the same places, as cards have that were formatted here. Nothing on it may
    change: while something is asked, while the target is chosen, while a move looks at its copies, while songs are read from it"""
    rnd, n = random.Random(2), 0
    for kind in "fat32", "exfat":
        cluster = {"fat32": 512, "exfat": 4096}[kind]
        r = Run(d, lambda p: make(p, kind, 64, cluster), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
        fill(r.v[CARD], {"/A": None, "/A/song.mp3": song(d, "mp3"), "/To": None, "/Track 1.mp3": rnd.randbytes(300000)})
        fill(r.v[OWN], {"/Work": None, **{f"/Work/Folder {i:03}": None for i in range(200)}})
        other = f"{d}/other.img"
        theirs = {"/A": None, "/A/song.mp3": b"theirs", **{f"/A/{i} the only copy.mp3": rnd.randbytes(5000) for i in range(40)}, "/To": None, "/Track 1.mp3": rnd.randbytes(5000), "/To/Work": None}
        fill(make(other, kind, 80, 2 * cluster, start=2016), theirs)
        subprocess.run(["cp", "--sparse=always", other, other + ".was"], check=True)
        files, keep = r.files(), r.keep()

        def exchange(steps, at, wait, then="wait:30000", **env):
            """steps with the other card from there on, and what it looks like then"""
            nonlocal n
            r.back(keep)
            subprocess.run(["cp", "--sparse=always", other + ".was", other], check=True)
            r.go(steps[:at] + f"card:{other},wait:{wait}," + steps[at:] + then, ok=False, **env)
            v = fat.Volume(fat.opened(other))
            wrong = v.check()
            assert not wrong, f"{kind}, {steps[at:][:40]}: {wrong[:4]}"
            differ([{p: c for p, c in v.files().items() if p not in OURS}], [theirs])
            n += 1

        for job in ("delete", CARD, "/A"), ("move", CARD, "/A", OWN, "/Work"), ("move", CARD, "/A", CARD, "/To"):
            steps = TO_FILES + before(Pilot(*files).do(*job))
            for wait in 200, 3000:  # it has been noticed by then
                exchange(steps, steps.rindex("down," if job[0] == "delete" else "play,"), wait)
        steps = TO_FILES + before(Pilot(*files).do("move", CARD, "/Track 1.mp3", OWN, "/Work"))
        for wait in 8500, 9000, 9500, 10000, 10500:
            exchange(steps + f"wait:{wait},", len(steps) + len(f"wait:{wait},"), 100, "wait:60000", NAND=20000)
        steps = calmly(PLAYING.replace("wait:800,", "wait:2500,", 2) + GO_ON + before(Pilot(*files).do("copy", OWN, "/Work", CARD, "/To")))
        for wait in 880, 1070, 1270, 1560, 2140, 2820:
            exchange(steps + f"wait:{wait},", len(steps) + len(f"wait:{wait},"), 100, "wait:5000")
    return f"{n} times"


@check("a computer in between")
def computer(d):
    """The power was lost, and before the next start a computer put something on the card. Nothing of that may suffer, and a song
    that is only half there goes all the same: nobody could tell it from a whole one"""
    n = half = 0
    for kind, long in ("fat32", 0), ("exfat", 0), ("fat16", 0), ("fat32", 1), ("exfat", 1), ("fat16", 1):
        if long:
            r, files, job = awkward(d, kind, ("copy", OWN, CARD), 2)
        else:
            r, job = start(d, kind, "copy to the card"), JOBS["copy to the card"]
            files = r.files()
        whole = expected(files, *job)[CARD]
        old = [f"{d}/old0", f"{d}/old1"]
        for s, name in (CARD, r.img), (OWN, r.own):
            shutil.copy(name, old[s])
        r.go(TO_FILES + Pilot(*files).do(*job), BOTHLOG=f"{d}/log")
        b = Path(f"{d}/log").read_bytes()
        log = [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]
        for cut_at in range(1, len(log), len(log) // 60 if long and not FULL else 3):
            for s, name in (CARD, r.img), (OWN, r.own):
                shutil.copy(old[s], name)
            r.v = [fat.Volume(fat.opened(p)) for p in (r.img, r.own)]
            for at, c in log[:cut_at]:
                m = r.v[at >> 31].card
                m[(at & 0x7FFFFFFF) * 512:(at & 0x7FFFFFFF) * 512 + 512] = c
            v = fat.Volume(r.v[CARD].card)
            new = {("/" if long else "/Photos/") + "new from a computer.jpg": random.Random(1).randbytes(5000), "/new.txt": b"new"}
            try:
                for p, c in new.items():
                    v.add(p, c)
            except (KeyError, ValueError, AssertionError):
                continue
            v.settle()
            r.go("mend")
            v = fat.Volume(v.card)
            have = v.files()
            for p, c in {**files[CARD], **new}.items():
                assert p in have and have[p] == c, f"{kind}, cut after {cut_at}: {p}"
            v.strict = False
            wrong = [w for w in v.check() if "belong to nothing" not in w and "/Album" not in w]
            assert not wrong, f"{kind}, cut after {cut_at}: {wrong}"
            assert not busy(v)
            half += any(c and c != whole[p] for p, c in have.items() if p.startswith("/Album"))
            n += 1
    assert half <= n // 40, f"{half} of {n} times with half a file"  # only between two writes: its folder has its length, and the note not yet
    return f"{n} cuts"


@check("a camera in between")
def camera(d):
    """The card was pulled out in the middle of a copy, and a camera formatted it: quickly, so that all the folders are still there to
    be read by whoever knows where they were, and the card has the number it had. A film lies there now where a song was to be deleted."""
    n = 0
    for kind in "fat32", "fat16", "exfat":
        r, files, job = awkward(d, kind, ("copy", OWN, CARD), 2, *((("exfat", 16, 512), 70) if kind == "exfat" else ()))
        old, v = f"{d}/old", r.v[CARD]
        shutil.copy(r.img, old)
        r.go(TO_FILES + Pilot(*files).do(*job), WLOG=f"{d}/log")
        b = Path(f"{d}/log").read_bytes()
        log = [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]
        at = v.base // 512 + (v.fat_at if kind != "fat16" else 0) - 1
        half = [i for i, (a, c) in enumerate(log) if a == at and c[:4] == b"BUSY" and c[49] == 1 and fat.u32(c, 36) > 2]
        assert half, kind
        for i in half[:1] + half[1::max(1, len(half) // 3)]:
            shutil.copy(old, r.img)
            r.v[CARD] = v = fat.Volume(fat.opened(r.img))
            for a, c in log[:i + 1]:
                v.card[a * 512:a * 512 + 512] = c
            folder, start = fat.u32(log[i][1], 24), fat.u32(log[i][1], 36)
            assert v.get(v.at(folder), 32).strip(b"\0")
            keep = {c: 0x0FFFFFFF for c in (v.root,)} if not v.ex else {c: v.fat(c) for first in (v.root, v.bitmap[0], v.upcase[0]) for c in v.chain(first)}
            for copy in range(v.fats):
                o = (v.fat_at + copy * v.fat_len) * v.ss
                v.put(o, v.get(o, 8 if kind != "fat16" else 4).ljust(v.fat_len * v.ss, b"\0"))
            if v.ex:
                v.put(v.at(v.bitmap[0]), bytes(v.bitmap[1]))
            for c, to in keep.items() if kind != "fat16" else ():
                v.fat_set(c, to)
                if v.ex:
                    v.bit(c, 1)
            root = b"".join(x for x in v.raw_dir(v.root, None) if v.ex and x[0] in (0x81, 0x82, 0x83))
            v.put(v.at(v.root) if v.root else v.root_at * v.ss, root.ljust(v.size if v.root else v.root_n * 32, b"\0"))
            v = fat.Volume(v.card)
            v.bit(folder, 1) if v.ex else v.fat_set(folder, 0x0FFFFFFF)
            film = random.Random(i).randbytes((start + 9) * v.size)
            v.add("/DCIM")
            v.add("/DCIM/Film.avi", film)
            v.bit(folder, 0) if v.ex else v.fat_set(folder, 0)
            v.settle()
            assert not v.check(), v.check()
            r.go("mend")
            r.check()
            assert fat.Volume(v.card).files() == {"/DCIM": None, "/DCIM/Film.avi": film}
            n += 1
    assert n > 9
    return f"{n} times"


# ---- while music plays

SONGS = {"short": "anoisesrc=seed=1:d=22:a=0.2:r=44100 -b:a 128k -f mp3", "mp3": "anoisesrc=seed=1:d=100:a=0.4:r=48000 -ac 2 -b:a 320k", "wav": "anoisesrc=seed=1:d=100:a=0.4:r=44100 -ac 2", "m4a": "anoisesrc=seed=1:d=100:a=0.4:r=48000 -ac 2 -c:a aac -b:a 320k",
         "flac": "anoisesrc=seed=1:d=100:a=0.004:r=96000:c=white -ac 2 -sample_fmt s32 -bits_per_raw_sample 24"}
HOLDS = {"mp3": 150, "m4a": 150, "wav": 60, "flac": 40}  # ms that a card may do nothing: what the player has read ahead lasts longer
PLAYING = "wait:3500,play,wait:800,play,wait:800,play,wait:1500,expect:screen=100," + "back,wait:800," * 3 + "expect:screen=0,"
GO_ON = TO_FILES.removeprefix("wait:3000,")


def calmly(steps):
    """The player has more to do than usual: a key is pressed when what the last one did can be seen."""
    return re.sub(r"wait:(\d+)", lambda m: f"wait:{max(int(m[1]), 800)}", steps)


def song(d, kind):
    """Each is made once for all checks"""
    path, new = Path(d).parent / f"song.{kind}", f"{d}/song.{kind}"
    if not path.exists():
        first, *more = SONGS[kind].split()
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", first, *more, new], check=True)
        os.replace(new, path)
    return path.read_bytes()


def with_music(d, kind, at, card="exfat", folder="/Music"):
    """The only song there is, on one of the storages, and a folder to copy on both"""
    r = Run(d, lambda p: make(p, card, 64, 4096 if card == "exfat" else 512), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    rnd = random.Random(4)
    for s in CARD, OWN:
        t = {"/Work": None, "/Work/a.txt": rnd.randbytes(90000), "/Work/b.txt": rnd.randbytes(300), "/Work/In": None, "/Work/In/c.txt": rnd.randbytes(200000), "/To": None}
        if s == at:
            t = {folder: None, f"{folder}/song.{kind}": song(d, kind), **t}
        fill(r.v[s], t)
    return r


def playing(r):
    """The second the song is at, or None"""
    m = re.findall(r"(\d+) of \d+ s, card \w+, (\w+)", r.out)
    return int(m[-1][0]) if m and m[-1][1] == "playing" else None


for kind in HOLDS:
    @check(f"music goes on: {kind}")
    def goes_on(d, kind=kind):
        """No gap while files are copied, moved and deleted on the card, wherever the song is"""
        n = 0
        for at, card in (CARD, "exfat"), (CARD, "fat32"), (OWN, "fat32"):
            r = with_music(d, kind, at, card)
            files, keep = r.files(), r.keep()
            for i, job in enumerate((("copy", CARD, "/Work", CARD, "/To"), ("copy", OWN, "/Work", CARD, "/To"), ("move", CARD, "/Work", CARD, "/To"), ("delete", CARD, "/Work"))):
                speeds = [{}, {"SECTOR": 3000}, {"DRAW": 14000}, {"WRITE": 200, "STALL": HOLDS[kind]}]
                for env in speeds if FULL else [speeds[3 - i] if at == CARD else speeds[i]]:
                    r.back(keep)
                    r.go(calmly(PLAYING + GO_ON + Pilot(*files).do(*job)) + "gaps:0,state", **env)
                    r.check(expected(files, *job))
                    assert playing(r), "the music has ended"
                    n += 1
        return f"{n} times"


SPEEDS = {}, {"SECTOR": 3000}, {"WRITE": 20, "SECTOR": 1000}  # as usual; a card that takes long to find something; one that is quick
BESIDE = {"fat16, small clusters": ("fat16", 62, 1024), "fat16, usual clusters": ("fat16", 1000, 32768), "fat32, small clusters": ("fat32", 64, 512),
          "fat32, usual clusters": ("fat32", 2300, 32768), "exfat, small clusters": ("exfat", 64, 4096), "exfat, usual clusters": ("exfat", 1024, 131072), "exfat, a very large card": ("exfat", 4000, 524288)}
for shape, how in BESIDE.items():
    @check(f"a song from the same card: {shape}")
    def beside_it(d, how=how):
        """It lies in many pieces, so it needs the tables all the time, while these are changed. Whatever the player says of the work: the files
        and folders are what they should be, to the last byte, and the computer's own program finds nothing wrong."""
        kind, mb, cluster = how
        rnd, n = random.Random(4), 0
        work = {"/Work": None, "/To": None, "/Work/In": None, **{f"/Work/{i:02} a.txt": rnd.randbytes(rnd.choice((0, 700, 5000, 33000, 90000))) for i in range(24)}, **{f"/Work/In/{i}.txt": rnd.randbytes(9000) for i in range(6)}}
        for music in "mp3", "wav":
            r = Run(d, lambda p: make(p, kind, mb, cluster), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
            fill(r.v[CARD], work)
            fill(r.v[CARD], {"/Music": None, f"/Music/song.{music}": song(d, music)}, scattered=3)
            r.v[CARD].remains()
            fill(r.v[OWN], work)
            files, keep = r.files(), r.keep()
            for i, job in enumerate((("copy", CARD, "/Work", CARD, "/To"), ("copy", OWN, "/Work", CARD, "/To"), ("move", CARD, "/Work", CARD, "/To"), ("delete", CARD, "/Work"))):
                for env in SPEEDS if FULL else SPEEDS[:2] if i < 2 else SPEEDS[(i + (music == "wav")) % 3:][:1]:
                    r.back(keep)
                    r.go(calmly(PLAYING + GO_ON + Pilot(*files).do(*job)) + "state", **env)
                    r.check(expected(files, *job))
                    fsck(r.img, kind == "exfat", 2048, (mb << 11) - 2048)
                    assert " 0 gaps" in r.out and playing(r) or "100 of 100 s" in r.out, "the music has not gone on: " + r.out[-300:]
                    n += 1
        return f"{n} times"


@check("a folder grows while others are made in it")
def grows(d):
    """With large clusters, which are wiped in pieces, and at that moment there are two. Both have to be blank to their end before a cut
    can leave them there; where there is no room to note anything, before they are linked. The names are long, so that a cluster is soon full."""
    files = {"/Work": None, "/To": None, **{f"/Work/{i:02}{' of many folders' * 14}": None for i in range(60)}, "/Work/a.txt": b"a" * 3000}
    job, n = ("copy", CARD, "/Work", CARD, "/To"), []
    for kind, mb, start, music in ("fat16", 1000, 2048, 0), ("fat32", 2300, 2048, 1), ("exfat", 1024, 2048, 1), ("exfat", 1024, 2048, 0), ("fat16", 1000, 0, 0):
        r = Run(d, lambda p: make(p, kind, mb, 32768, start=start), None)
        fill(r.v[CARD], {**files, "/A": None, "/A/song.mp3": song(d, "mp3")} if music else files)
        r.v[CARD].remains()
        have = r.files()
        want, steps = expected(have, *job), Pilot(*have).do(*job)
        at = steps.rindex("until:")
        steps = steps[:at] + "wait:10000,down," + steps[at:]  # it takes almost half a minute, and then the light would be off
        if music:
            r.go(calmly(PLAYING + GO_ON + steps) + "gaps:0,state")
            r.check(want)
            assert playing(r), "the music has ended"
        elif start:
            n.append(cut(r, have, want, job, steps, every=1 if FULL else 233))
        else:  # after every write that may link something, and some more
            p, v, at_once = replay(r, want, steps), r.v[CARD], 0
            first = v.base // 512 + v.fat_at
            while p.at < len(p.writes):
                p.on()
                if first <= p.writes[p.at - 1][0] < first + v.fat_len or p.at % 40 == 0 or FULL:
                    wrong = [w for w in fat.Volume(v.card).check() if "behind" in w]
                    assert not wrong, f"cut after write {p.at} of {len(p.writes)}: {wrong[:3]}"
                    at_once += 1
            n.append(f"{at_once} cuts")
    return "; ".join(n)


@check("a folder is blank where it grows")
def blank_first(d):
    """What lay in its new cluster is gone before anything leads there, whoever writes: here nothing is noted that could undo it. After every write
    the folder holds what it held, or one file more, for the checker, and for the player, which follows a folder on exFAT to the end of its table."""
    n = 0
    Path(f"{d}/new").write_bytes(b"new")
    base, names = {"/Full", "/Full/a.txt"}, [f"/Full/{i:02}{' of many names' * 14}.txt" for i in range(12)]
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
    for kind, mb, cluster in ("fat12", 6, 2048), ("fat16", 40, 2048), ("fat32", 40, 512), ("exfat", 40, 2048):
        img, log = f"{d}/{kind}.img", f"{d}/{kind}.log"
        v = make(img, kind, mb, cluster)
        fill(v, {"/Full": None, "/Full/a.txt": b"a"})
        v.remains()
        subprocess.run(["cp", "--sparse=always", img, img + ".old"], check=True)
        r = subprocess.run([SIM, img, "put", *(x for name in names for x in (f"{d}/new", name))], capture_output=True, text=True, env={**env, "BOTHLOG": log})
        v = fat.Volume(fat.opened(img))
        assert not r.returncode and not [w for w in v.check() if "free" not in w] and set(v.files()) == base | set(names), (kind, r.stdout[-300:], v.check()[:3])
        assert length(v, "/Full") >= 3, f"{kind}: it has not grown twice"
        subprocess.run(["cp", "--sparse=always", img + ".old", img], check=True)
        card, b = fat.opened(img), Path(log).read_bytes()
        first = v.base // 512 + v.fat_at
        for i in range(0, len(b), 516):
            s, wrong = struct.unpack_from("<I", b, i)[0], []
            card[s * 512:s * 512 + 512] = b[i + 4:i + 516]
            have = {e.path for e in fat.Volume(card).tree(wrong)}
            assert have == base | set(names[:len(have) - 2]) and not [w for w in wrong if "behind" in w], f"{kind}, cut after write {i // 516 + 1} of {len(b) // 516}: {sorted(have)[:4]} {wrong[:3]}"
            if first <= s < first + v.fat_len:
                seen = subprocess.run([SIM, img, "ls"], capture_output=True, text=True, env=env).stdout
                seen = {x.rstrip("/").rsplit(" ", 2)[0] if x[-1] != "/" else x[:-1] for x in seen.splitlines()}
                assert seen == have, f"{kind}, cut after write {i // 516 + 1} of {len(b) // 516}: the player finds {sorted(seen - have)[:3]}, but not {sorted(have - seen)[:3]}"
            n += 1
    return f"{n} cuts"


@check("moved into a folder that is just full")
def full_folder(d):
    """Its entry begins in one cluster and ends in the next, which is new and large. A song plays from the same card."""
    long, job = " of many names" * 13, ("move", CARD, "/New" + " of many names" * 13, CARD, "/Full")
    for kind, mb, names, more in ("fat16", 1000, 62, 13), ("fat32", 2300, 62, 13), ("exfat", 1024, 67, 4):  # so many leave less room than it needs
        r = Run(d, lambda p: make(p, kind, mb, 32768), None)
        fill(r.v[CARD], {"/Full": None, **{f"/Full/{i:02}{long}.txt": b"" for i in range(names)}, **{f"/Full/{i}.t": b"" for i in range(more)}, job[2]: None, job[2] + "/a.txt": b"1" * 700,
                         "/A": None, "/A/song.mp3": song(d, "mp3")})
        r.v[CARD].remains()
        files, was = r.files(), length(r.v[CARD], "/Full")
        r.go(calmly(PLAYING + GO_ON + Pilot(*files).do(*job)) + "gaps:0,state")
        r.check(expected(files, *job))
        assert playing(r), "the music has ended"
        assert (was, length(fat.Volume(r.v[CARD].card), "/Full")) == (1, 2), "it has not grown"
        fsck(r.img, kind == "exfat", 2048, (mb << 11) - 2048)


def length(v, path):
    """The clusters of a folder"""
    return next(len(v.chain(e.start, e.whole, e.size)) for e in v.tree() if e.path == path)


PAUSED = PLAYING.replace("expect:screen=100,", "wait:3000,expect:screen=100,play,wait:800,")
HOME = "back,wait:800," * 3 + "expect:screen=0,"


@check("the song that plays stays")
def stays(d):
    """It is neither deleted nor moved, nor is a folder with it. Another folder may go, and a song that is only paused."""
    for at, card in (CARD, "exfat"), (OWN, "fat32"):
        r = with_music(d, "mp3", at, card, "/Songs")
        files, keep = r.files(), r.keep()
        for job in ("delete", at, "/Songs/song.mp3"), ("delete", at, "/Songs"), ("move", at, "/Songs/song.mp3", at, "/To"), ("move", at, "/Songs", at, "/To"), ("move", at, "/Songs", 1 - at, "/To"):
            r.back(keep)
            steps = before(Pilot(*files).do(*job)).replace("until:text=Keep it$,wait:100,down," + W + "play,", "")
            r.go(calmly(PLAYING + GO_ON + steps + "until:text=It is playing,play,wait:1000,") + "gaps:0,state,back,wait:500,expect:screen=12")
            r.check(files, note=False)
            assert playing(r), "the music has ended"
            # paused: it is closed first. What is moved goes on from the same place.
            r.back(keep)
            steps, ask = Pilot(*files).do(*job), "until:text=The music stops,wait:200,play,"
            if job[0] == "move":
                steps = before(steps) + ask + steps[steps.rindex("until:"):]
            else:
                steps = "expect:notext=music stops,".join(["", steps])
            if at not in job[3:]:  # that takes long: when it is over, the volume may stand where it says so, as `until` wakes the display with it
                steps = steps.replace("until:text=Moved$", "until:text=Menu$")
            out = HOME if job[2] == "/Songs" else "back,wait:800," + HOME
            r.go(calmly(PAUSED + "state," + GO_ON + steps + out) + ("expect:text=Choose a song" if job[0] == "delete" else "expect:playing=0,play,wait:3000,state,gaps:0"))
            r.check(expected(files, *job))
            if job[0] == "move":
                m = [int(x) for x in re.findall(r"(\d+) of \d+ s, card", r.out)]
                assert playing(r) and m[0] <= m[1] <= m[0] + 5, f"it goes on at {m[1]} s instead of {m[0]}"


@check("a song that a list knows in other letters")
def other_letters(d):
    """A list may have its path in capitals, and the storages do not care. It is the same song all the same: neither deleted nor moved while it plays."""
    r = Run(d, lambda p: make(p, "exfat", 64, 4096))
    fill(r.v[CARD], {"/Music": None, "/Music/Abba": None, "/Music/Abba/Song.mp3": song(d, "mp3"), "/Lists": None, "/Lists/a.m3u": b"/MUSIC/ABBA/SONG.MP3\n", "/To": None})
    files, keep = r.files(), r.keep()
    plays = TO_FILES + Pilot(*files).into(CARD, "/Lists/a.m3u") + "play,wait:3000,expect:playing=1," + "back,wait:800," * 4 + "expect:screen=11,play,wait:800,expect:screen=12,"
    for job in ("delete", CARD, "/Music/Abba/Song.mp3"), ("delete", CARD, "/Music"), ("move", CARD, "/Music/Abba", CARD, "/To"):
        r.back(keep)
        steps = before(Pilot(*files).do(*job)).replace("until:text=Keep it$,wait:100,down," + W + "play,", "")
        r.go(calmly(plays + steps) + "until:text=It is playing,play,wait:800,gaps:0,expect:playing=1")
        r.check(files, note=False)


@check("the longest folder, twice")
def longest_twice(d):
    """A folder whose path just fits is copied or moved to where there is one of that name: with its number it has to fit as well, or what is in it
    would go somewhere else, and nobody could open it"""
    top, name = "/" + "D" * 150, "L" * 103
    for kind in "fat32", "exfat":
        r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512}.get(kind, 4096)))
        fill(r.v[CARD], {top: None, f"{top}/{name}": None, f"{top}/{name}/a.txt": b"a" * 700, "/To": None, "/To/" + top[1:]: None, f"/To/{name}": None})
        files, keep = r.files(), r.keep()
        new = f"{top}/{name[:99]} (2)"
        r.go(TO_FILES + Pilot(*files).do("copy", CARD, f"{top}/{name}", CARD, top, taken="Keep both"))
        r.check([{**files[CARD], new: None, new + "/a.txt": b"a" * 700}, files[OWN]])
        r.back(keep)
        r.go(TO_FILES + Pilot(*files).do("move", CARD, f"/To/{name}", CARD, top, taken="Keep both"))
        want = {**files[CARD], new: None}
        del want[f"/To/{name}"]
        r.check([want, files[OWN]])
        for what, to, taken in ("copy", "/Deep/" + "E" * 200, None), ("move", "/Deep/" + "E" * 200, None), ("copy", "/" + "G" * 245, "Keep both"):
            r = Run(d, lambda p: make(p, kind, 40, {"fat32": 512}.get(kind, 4096)))  # no room for it, not even with fewer letters: that is said before anything is done
            at = f"/{'L' * 60}" if not taken else "/abcde"
            fill(r.v[CARD], {"/Deep": None, to: None, at: None, at + "/a.txt": b"a", **({to + "/abcde": None} if taken else {})})
            files = r.files()
            r.go(TO_FILES + before(Pilot(*files).do(what, CARD, at, CARD, to)) + "until:text=Too many folders$,wait:300,play,wait:900,expect:screen=12")
            r.check(files)


@check("the music stops for the built-in storage")
def quiet(d):
    """A write there may take two seconds. It is said before, and the song goes on afterwards."""
    for at in CARD, OWN:
        r = with_music(d, "mp3", at)
        files, keep = r.files(), r.keep()
        for job in ("copy", CARD, "/Work", OWN, "/To"), ("copy", OWN, "/Work", OWN, "/To"), ("move", CARD, "/Work", OWN, "/To"), ("move", OWN, "/Work", CARD, "/To"), ("delete", OWN, "/Work"):
            for answer in "play,", "down,wait:200,play,":  # Go on, Not now
                r.back(keep)
                steps = Pilot(*files).do(*job)
                go, then = answer == "play,", steps.rindex("until:text=Keep it$" if job[0] == "delete" else "until:")
                steps = steps[:then] + "until:text=The music stops,wait:300,state," + answer + (steps[then:] if go else "wait:1000,expect:screen=12,")
                r.go(calmly(PLAYING + "state," + GO_ON + steps + ("back,wait:800," * 3 + "expect:screen=0,expect:playing=0,play,wait:3000," if go else "")) + "state,gaps:0")
                r.check(expected(files, *job) if go else files, note=go)
                assert playing(r), "the music has ended"


# ---- much of everything

@check("Music knows of it")
def music_knows(d):
    """Its lists, and the song that comes after the one that plays"""
    s = song(d, "short")
    r = Run(d, "exfat", lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    fill(r.v[CARD], {"/Music": None, **{f"/Music/{x}.mp3": s for x in ("Abba", "Blur", "Cher")}, "/New": None, "/New/Bach.mp3": s, "/To": None})
    fill(r.v[OWN], {"/Own.mp3": s})
    files, keep = r.files(), r.keep()
    others = "wait:3000,play,wait:500,expect:text=New$,expect:text=Others$,next,wait:300,play,wait:500,expect:text=Abba$,expect:text=Blur$,"
    home, again = "back,wait:500," * 2 + "expect:screen=0,", "expect:screen=0," + "prev,wait:60," * 3 + "play,wait:500,expect:screen=1,"
    # the lists: they were on show before, and are read again
    for job, seen in ((("delete", CARD, "/New"), "expect:text=All songs$,expect:notext=New,"),
                      (("copy", CARD, "/New", OWN, "/"), "next,wait:300,play,wait:500,expect:text=New$,expect:text=Bach$,"),
                      (("copy", CARD, "/Music/Blur.mp3", CARD, "/New"), "expect:text=New$,play,wait:500,expect:text=Bach$,expect:text=Blur$,"),
                      (("delete", CARD, "/Music/Blur.mp3"), "next,wait:300,play,wait:500,expect:text=Abba$,expect:notext=Blur,expect:text=Cher$,"),
                      (("move", CARD, "/New/Bach.mp3", CARD, "/Music"), "expect:notext=New,play,wait:500,expect:text=Abba$,expect:text=Bach$,expect:text=Blur$,")):
        r.back(keep)
        r.go(others + home + GO_ON + Pilot(*files).do(*job) + "back,wait:800," * (2 + job[2].count("/")) + again + seen + "wait:200")
        r.check(expected(files, *job))
    # the song after this one
    play = others + "play,wait:600,expect:screen=100,expect:text=Abba$," + "back,wait:300," * 3 + "expect:screen=0,"
    for job, after in ((("delete", CARD, "/Music/Blur.mp3"), "Cher"), (("move", CARD, "/Music/Blur.mp3", CARD, "/To"), "Cher"),
                       (("copy", CARD, "/New/Bach.mp3", CARD, "/Music"), "Bach"), (("delete", CARD, "/New"), "Blur")):
        r.back(keep)
        r.go(play + GO_ON + Pilot(*files).do(*job) + "back,wait:800," * (2 + job[2].count("/")) + f"expect:screen=0,expect:text=Abba$,until:text={after}$,wait:500,state,gaps:0")
        r.check(expected(files, *job))
        assert playing(r) is not None, "the music has ended"


@check("thousands of files")
def many(d):
    """A folder of which only a part fits into memory: its order, around both ends, a held key, and it stays quick"""
    n, out = 3000, []
    names = [f"{i:04} - A rather long song title.mp3" for i in range(n)]
    mixed = random.Random(3).sample(names, n)
    for kind, mb, cluster in ("exfat", 40, 4096), ("fat32", 280, 4096):
        r = Run(d, lambda p: make(p, kind, mb, cluster))
        fill(r.v[CARD], {"/Many": None, **{f"/Many/{x}": x.encode() for x in mixed}, "/To": None})
        at, steps, times = 0, "", 0
        its_row = "wait:300,expect:text=New folder$,expect:text=SD card: ,"  # behind the last file, and one Back leads to it from its page
        look = lambda: "wait:200," + (f"wait:300,next,wait:300,expect:text={names[at][:6]},back,wait:300," if at < n else its_row + "next,wait:300,expect:notext=SD card,back," + its_row)

        def press(k, count):
            nonlocal at, steps, times
            for i in range(count):
                times = i
                to = at + (1 if k == "down" else -1) * (6 if times > 12 else 1)
                if times > 12 and not 0 <= to <= n and at not in (0, n):
                    to = 0 if to < 0 else n
                at = 0 if to > n else n if to < 0 else to
                steps += f"{k},wait:20,"
            steps += look()

        for k, count in ("m", 1), ("down", 1), ("down", 40), ("m", 70), ("down", 3), ("down", 600), ("m", 200), ("down", 9):
            press(k, count)
        r.go(TO_FILES + "play,wait:300,state,play,until:text=0000 -,state," + steps + in_menu("delete") + "until:text=Keep it$,down,wait:60,play,until:text=Deleted$,wait:3000,next,wait:300,"
             + f"expect:text={names[at + 1][:6]}")
        t = [int(x) for x in re.findall(r"(\d+) ms: +\d+ of", r.out)]
        assert t[1] - t[0] < 1500, f"opened in {t[1] - t[0]} ms"
        r.check()
        assert set(r.files()[CARD]) == {"/Many", "/To"} | {f"/Many/{x}" for x in names if x != names[at]}
        out.append(f"{kind} opened in {t[1] - t[0]} ms")
    return ", ".join(out)


@check("files over 4 GB")
def giants(d):
    """Their size, that FAT32 cannot have them, and moving and deleting them, whether in one piece or in thousands"""
    G = 1 << 30
    r = Run(d, lambda p: make(p, "exfat", 14 << 10, 131072))
    v = r.v[CARD]
    small = b"small" * 100
    for p, c in {"/Films": None, "/Films/a.avi": 5 * G + 7, "/Films/b.avi": 4 * G, "/Films/c.txt": small, "/To": None}.items():
        v.add(p, b"begins", size=c, scattered=1 + (p == "/Films/b.avi")) if isinstance(c, int) else v.add(p, c)
    v.settle()

    def there():
        v = fat.Volume(r.v[CARD].card)
        assert not v.check(), v.check()
        return {e.path: (e.size, e.attr & fat.DIR or v.read(e, 500)) for e in v.tree()}

    own = lambda: r.files([OWN])[0]
    was, mine, keep = there(), own(), r.keep()
    to = lambda path: Pilot({p: None if e.endswith("/") else b"" for p, e in {"/Films": "/", "/Films/a.avi": "", "/Films/b.avi": "", "/Films/c.txt": "", "/To": "/"}.items()}, mine).into(CARD, path)
    menu = lambda n: "next,wait:200," + "down,wait:60," * n + "play,"
    r.go(TO_FILES + to("/Films/a.avi") + menu(5) + "wait:800,expect:text=5.4 GB$")
    r.go(TO_FILES + to("/Films/a.avi") + menu(1) + "wait:400,play,wait:300,play,wait:1500,expect:text=Can't do it,back,wait:500,expect:screen=12")
    assert there() == was and own() == mine
    r.go(TO_FILES + to("/Films") + menu(1) + "wait:400,play,wait:300,play,wait:1500,expect:text=Not all files,play,until:text=1 file copied. 2,wait:300,back,wait:300")
    assert there() == was and own() == {**mine, "/Films": None, "/Films/c.txt": small}
    r.back(keep)
    # moved: Films to To
    r.go(TO_FILES + to("/Films") + menu(2) + "wait:400,play,wait:300,down,wait:60,down,wait:60,play,wait:300,play,until:text=Moved$," + SEEN)
    assert there() == {p.replace("/Films", "/To/Films"): e for p, e in was.items()}
    r.back(keep)
    r.go(TO_FILES + to("/Films") + menu(4) + "until:text=Keep it$,down,wait:60,play,until:text=Deleted$," + SEEN)
    assert there() == {"/To": was["/To"]}


@check("a copy of 4.6 GB")
def giant_copy(d):
    """With contents here and there, on both sides of 4 GB. The rest is empty, and takes no room on this computer."""
    if not FULL:
        return "only with FULL=1"
    size = (4 << 30) + (600 << 20) + 12345
    r = Run(d, lambda p: make(p, "exfat", 14 << 10, 32768), None)
    v = r.v[CARD]
    v.add("/Film.avi", b"", size=size)
    v.add("/To")
    v.settle()

    def part(v, path, at, data=None):
        """3000 bytes of a file, read or written"""
        e = [e for e in v.tree() if e.path == path][0]
        out, chain = b"", v.chain(e.start, e.whole, e.size)
        assert e.size == size
        for o in at:
            n = min(3000, size - o)
            while n:
                k = min(n, v.size - o % v.size)
                place = v.at(chain[o // v.size]) + o % v.size
                if data:
                    v.put(place, data[:k])
                    data = data[k:]
                out += bytes(v.get(place, k))
                o, n = o + k, n - k
        return out

    rnd = random.Random(1)
    at = [0, 32768 - 700, (4 << 30) - 1500, size - 3000] + [rnd.randrange(size - 3000) // 4096 * 4096 for _ in range(300)]
    data = part(v, "/Film.avi", at, rnd.randbytes(3000 * len(at)))
    steps = before(Pilot({"/Film.avi": b"", "/To": None}, None).do("copy", CARD, "/Film.avi", CARD, "/To"))
    r.go(TO_FILES + steps + "".join(f"until:text={p}%," for p in range(19, 100, 19)) + "until:text=Copied$,wait:1500", WRITE=20, SECTOR=100)
    r.check()
    v = fat.Volume(r.v[CARD].card)
    assert part(v, "/Film.avi", at) == data and part(v, "/To/Film.avi", at) == data


@check("the rest of a giant")
def giant_cut(d):
    """The battery goes empty near the end of a copy of 3 GB. The start takes no more than a few seconds for that, and Files does the
    rest, also if something else was written meanwhile, by the player or by a computer"""
    r = Run(d, lambda p: make(p, "fat32", 8 << 10, 32768), None)
    v = r.v[CARD]
    v.add("/Film.avi", b"begins", size=3 << 30)
    v.add("/To")
    v.settle()
    was = {e.path: (e.size, e.start) for e in v.tree()}
    steps = before(Pilot({"/Film.avi": b"", "/To": None}, None).do("copy", CARD, "/Film.avi", CARD, "/To"))
    fast = {"WRITE": 20, "SECTOR": 100}
    r.go(TO_FILES + steps + "".join(f"until:text={p}%," for p in range(19, 100, 19)), **fast)

    def there():
        v = fat.Volume(r.v[CARD].card)
        return v, {e.path: (e.size, e.start) for e in v.tree()}

    v, now = there()
    assert now["/To/Film.avi"][0] >= 2 << 30, now
    sizes = []
    for i in range(3):  # the start alone
        r.go("wait:3500,state")
        v, now = there()
        assert not v.check() and busy(v), v.check()
        sizes.append(now["/To/Film.avi"][0])
        assert int(re.findall(r"(\d+) ms: ", r.out)[-1]) < 12000, r.out[-200:]
        if i < 2:  # the settings are saved
            r.go("wait:6000," + "volup,wait:300," * (i + 1) + "power,wait:300,play,wait:5000", ok=False)
            v, now = there()
            assert not v.check() and busy(v) and "/A02OS.CFG" in now, (v.check(), now)
            was["/A02OS.CFG"] = now["/A02OS.CFG"]
    assert 3 << 30 > sizes[0] > sizes[1] > sizes[2] > 0, sizes
    r.go(TO_FILES.replace("play,wait:300,expect:screen=12,", "play,until:text=One moment,until:text=Files$,wait:500"))
    v, now = there()
    assert not v.check() and not busy(v) and now == was, (v.check(), now)
    return "3 GB, then " + ", ".join(f"{x / (1 << 30):.1f}" for x in sizes) + ", 0"


@check("a recording cut short")
def longer(d):
    """The recorder takes clusters in advance (chain.h), and if the power goes away they stay with the file. When it is deleted they are free, too."""
    r = Run(d, "fat32")
    sound, results = random.Random(8).randbytes(100000), []
    fill(r.v[CARD], tree())
    fill(r.v[OWN], {**tree(random.Random(6)), "/REC": None})
    r.v[OWN].add("/REC/MEMO0001.WAV", sound, size=6 << 20)
    e = [e for e in r.v[OWN].tree() if e.path == "/REC/MEMO0001.WAV"][0]
    r.v[OWN].change(e, size=len(sound))
    r.v[OWN].settle()
    files, keep = r.files(), r.keep()
    assert r.v[OWN].check() == ["/REC/MEMO0001.WAV: 6144 clusters instead of 98"]
    try:
        fat.Volume.longer = True
        for job in ("copy", OWN, "/REC/MEMO0001.WAV", CARD, "/"), ("move", OWN, "/REC/MEMO0001.WAV", OWN, "/Music"), ("move", OWN, "/REC/MEMO0001.WAV", CARD, "/"), ("delete", OWN, "/REC/MEMO0001.WAV"):
            r.back(keep)
            want = expected(files, *job)
            results.append(cut(r, files, want, job, Pilot(*files).do(*job), every=1 if FULL else 29))
            r.back(keep)
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(want)
            wrong = [fat.Volume(v.card) for v in r.v]
            for v in wrong:
                v.longer = False
            wrong = [w for v in wrong for w in v.check()]
            assert len(wrong) == (job[0] == "copy" or job[1:] == (OWN, "/REC/MEMO0001.WAV", OWN, "/Music")), f"{job}: {wrong}"
    finally:
        fat.Volume.longer = False
    return ", ".join(results)


@check("rows of Settings")
def settings(d):
    """SD card and Built-in open their pages, and Back leads to the same row again"""
    r = Run(d)
    for row, card, text in ("card", True, "Check card"), ("own", True, "Built-in"), ("card", False, "No card"), ("own", False, "Built-in"):
        s = TO_SETTINGS + "down,wait:60," * ROW[row] + f"expect:sel={ROW[row]},play,wait:600,expect:screen=12,expect:text={text},"
        s += "back,wait:400,expect:screen=6," + f"expect:sel={ROW[row]},play,wait:400,"
        if row == "own":  # its files, up again, and out
            s += "play,wait:300,expect:notext=Copy files,back,wait:300,expect:text=Files,back,wait:300,"
        else:
            s += "back,wait:400,"
        r.go(("" if card else "cardout,") + s + f"expect:screen=6,expect:sel={ROW[row]},back,wait:400,expect:screen=6,expect:sel={ROW[row].tile},back,wait:400,expect:screen=0", REDRAW=1)


@check("random keys")
def random_keys(d):
    """With cards pulled out and transfers that fail. Whatever is there in the end, both storages are in order, and nothing is changed or half."""
    n = 0
    for seed in range(int(os.environ.get("SEED", 1)), int(os.environ.get("SEED", 1)) + int(os.environ.get("RUNS", 40 if FULL else 4))):
        r = Run(d, ("fat32", "exfat", "fat16")[seed % 3])
        t = tree()
        fill(r.v[CARD], t)
        fill(r.v[OWN], tree(random.Random(6)))
        ok = {c for v in r.files() for c in v.values()}
        pieces = {c[i:i + 64] for c in ok if c for i in range(0, len(c), 512)}
        for part in range(3):
            env = {} if part % 2 else {"CARD": 0}
            for v in r.v:  # the settings anew: Home begins with Music
                for e in v.tree():
                    for c in v.chain(e.start, e.whole, e.size) if e.path in OURS else ():
                        v.put(v.at(c), bytes(v.size))
            try:
                r.go(TO_FILES + "rand:250,wait:200", SEED=seed * 10 + part, KEYS="6,6,6,6,4,4,4,1,1,3,5,2", REDRAW=1, **env)
                subprocess.run([SIM, r.img, "mend"], check=True, capture_output=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "BUILTIN": r.own, "BUILTIN_WRITE": "0"})
                r.check(taped=pieces)  # they find the recorder, too
                for i, v in enumerate(r.files()):
                    bad = [p for p, c in v.items() if c not in ok and not p.startswith("/REC/") and not p.endswith(".MRK") and not re.search(r"/(A02OS|A02BOOKS|LIBRARY|\.queue|Radio)( .\d+.)*\.(CFG|CLK|PIC|PLC|PUL|STP|VID|IDX|m3u8|txt)$", p)]  # the marks of a recording can be moved like any file
                    assert not bad, f"{('card', 'built-in')[i]}: {bad[:3]}"
            except AssertionError as e:
                raise AssertionError(f"SEED={seed * 10 + part}: {e}")
            n += 1
    return f"{n} times"


# ---- what happens to the player meanwhile

def setting(row, presses):
    """Settings, that row, so many presses; then Files"""
    return (TO_SETTINGS + "down,wait:60," * ROW[row] + "play,wait:300," * presses + "back,wait:400,back,wait:400,expect:screen=0,"
            + "prev,wait:60," * 2 + GO_ON.removeprefix("next,wait:60," * 3))


def one_file(d, size, to=OWN, what="copy"):
    """A file of that size on the card, and the way to have it copied or moved. The built-in storage has clusters as large as the real one's."""
    r = Run(d, lambda p: make(p, "exfat", 40, 4096), lambda p: make(p, "fat32", 1100, 16384, 1024, 0))
    fill(r.v[CARD], {"/big.txt": random.Random(8).randbytes(size), "/To": None})
    fill(r.v[OWN], {"/To": None})
    files, job = r.files(), (what, CARD, "/big.txt", to, "/To")
    return r, files, job, before(Pilot(*files).do(*job))


def whole_or_none(r, files, job):
    """As it was, or as it was meant to be"""
    r.check()
    have = r.files()
    assert have in (files, expected(files, *job)), "half of it: " + str(next(iter(set(have[job[3]]) - set(files[job[3]])), ""))
    return have != files


@check("writes of two seconds")
def slow_writes(d):
    """As the built-in storage may do them: the picture goes on, and a short press of Back in the middle of one is not lost."""
    r, files, job, steps = one_file(d, 300000)
    keep = r.keep()
    r.go(TO_FILES + steps + "".join(f"wait:3000,shot:{d}/{i}.ppm," for i in range(4)) + "until:text=Copied$,wait:3000", FLASHWRITE=2000000)
    r.check(expected(files, *job))
    assert len({Path(f"{d}/{i}.ppm").read_bytes() for i in range(4)}) == 4, "the picture stands still"
    stopped = 0
    for after in 700, 2500, 5300, 9100, 14200, 19900, 26000:
        r.back(keep)
        r.go(TO_FILES + steps + f"tap:{after},wait:{after},until:text=Stopped$,wait:300,back,wait:3000,expect:screen=12", FLASHWRITE=2000000)
        stopped += not whole_or_none(r, files, job)
    assert stopped > 4, "Back is not seen"
    return f"stopped {stopped} times"


@check("in the dark")
def in_the_dark(d):
    """It goes on for longer than an idle player stays on, says so when the light is on again, and only then the time begins"""
    idle = setting("idle", 3)  # ten minutes
    for what, to, says in ("move", OWN, "Moved$"), ("copy", CARD, "Copied$"):
        r, files, job, steps = one_file(d, 6000000, to, what)
        keep = r.keep()
        r.go(idle + steps + f"wait:120000,expect:dark,until:light,wait:60,expect:text={says},wait:20000,expect:light,wait:300000,expect:dark,m,wait:300,expect:text={says},wait:3000,"
             "expect:screen=12,expect:text=SD card$,wait:500000,expect:dark,wait:200000", WRITE=60000, FLASHWRITE=1200000)
        assert "POWER OFF" in r.out, "it stays on"
        r.check(expected(files, *job))
    r.back(keep)
    r.go(setting("sleep", 1) + steps + "wait:1000000", WRITE=90000)
    assert "POWER OFF" in r.out, "the sleep timer does nothing"
    assert not whole_or_none(r, files, job)
    # counting takes long, and the light goes off before it is over: the work begins all the same, and nothing turns the light on
    r = Run(d, lambda p: make(p, "fat32", 40, 512), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    fill(r.v[CARD], {"/A": None, **{f"/A/{i} is a file with a rather long name so that it takes more room in its folder.txt": b"%d" % i for i in range(150)}, "/To": None})
    files, job = r.files(), ("copy", CARD, "/A", OWN, "/")
    steps = before(Pilot(*files).do(*job))
    r.go(TO_FILES + steps + "wait:30000,expect:text=A$,expect:text=0 B,until:dark,wait:900000,expect:dark,power,wait:300,back,wait:400,expect:text=Copied$,wait:400,expect:text=Copied$," + SEEN + "expect:screen=12,expect:text=SD card", SECTOR=300000)
    r.check(expected(files, *job))


@check("while it counts")
def counting(d):
    """Play, pressed once too often, does not call it off, but Back does. In the details, which stay on show, both close them."""
    r = Run(d, lambda p: make(p, "fat32", 40, 512), None)
    fill(r.v[CARD], {"/A": None, **{f"/A/{i}{' of these files' * 13}.txt": b"%d" % i for i in range(60)}, "/To": None})
    files, keep, slow = r.files(), r.keep(), {"SECTOR": 30000}
    for job in ("copy", CARD, "/A", CARD, "/To"), ("delete", CARD, "/A"):
        r.back(keep)
        steps = Pilot(*files).do(*job)
        at = steps.index("until:")
        steps = steps[:at] + "expect:text=Size$,expect:text=Stop$,play,wait:300,play,wait:300,expect:text=Size$," + steps[at:]
        r.go(TO_FILES + steps, **slow)
        r.check(expected(files, *job))
        r.back(keep)
        r.go(TO_FILES + steps[:at] + "expect:text=Size$,expect:text=Stop$,back,wait:900,expect:text=SD card$,expect:text=A$,expect:text=To$,wait:9000,expect:text=SD card$", **slow)
        r.check(files)
    for k in "play", "back":
        r.go(TO_FILES + Pilot(*files).into(CARD, "/A") + "next,wait:300,expect:text=Details$," + "m,wait:60,play,wait:300,expect:text=Size$,expect:text=OK$,expect:notext=Stop$," + k + ",wait:900,expect:text=SD card$,expect:text=To$", **slow)


@check("the built-in storage closes meanwhile")
def storage_closes(d):
    """Something could not be saved, shortly before the work begins or in the middle of it. The player starts anew because of that, but not before all
    is done and it lies in the dark, and not as long as a song waits to go on. Four songs: for up to three the player looks for a cover, and writes down what it has found."""
    r = Run(d, lambda p: make(p, "exfat", 60, 4096), lambda p: make(p, "fat32", 72, 1024, 1024, 0))
    songs = {f"/Music/{n}.mp3": song(d, "short") for n in "abcd"}
    fill(r.v[CARD], {"/Music": None, **songs, "/big.txt": random.Random(8).randbytes(1500000), "/To": None})
    files, keep, job = r.files(), r.keep(), ("copy", CARD, "/big.txt", CARD, "/To")
    steps = before(Pilot(*files).do(*job))
    last = steps.rindex("play,")
    for name, begin, go in (("before", "shut,wait:400,", ""), ("in the middle", "", "shut,")):
        for music in "", "with music":
            r.back(keep)
            begun, still = Path(f"{d}/begun.ppm"), Path(f"{d}/still.ppm")
            begun.unlink(missing_ok=True), still.unlink(missing_ok=True)
            r.go((PLAYING + GO_ON if music else TO_FILES) + steps[:last] + f"battery:650,until:text=Battery low,{begin}battery:800,{steps[last:]}wait:500,shot:{begun}," + go +
                 "until:text=Copied$," + (f"wait:9000,expect:playing=1,shot:{still}," + "back,wait:300," * 9 + "expect:screen=0," + "prev,wait:60," * 3 + "play,wait:800," * 3 + "expect:screen=100,play," if music else "wait:500," + "back,wait:300," * 9 + "expect:screen=0,") +
                 "wait:60000", BUILTIN_WRITE=0, WRITE=1500)
            assert begun.exists(), f"{name} {music}: the player did not wait for the message"
            assert r.files([CARD]) == expected(files, *job)[:1], f"{name} {music}: it was cut short"
            assert still.exists() or not music, f"{name}: it did not wait for the end of the music"
            assert ("for the storage, in the dark" in r.out) != bool(music), f"{name} {music}: when is the new start?"


@check("something is to be saved while a new card is filled")
def saved_meanwhile(d):
    """The day ends, or the battery is low, and none of the player's own files is on this card yet. In the note there is no room for
    them, so they wait until all is done."""
    r, files, job = awkward(d, "fat32", ("copy", OWN, CARD), 1)
    new, keep, steps = r.img, r.keep(), Pilot(*files, writable=(True, False)).do(*job)
    last = steps.rindex("play,")
    make(f"{d}/old.img", "fat32", 36)
    for why, begins in ("clock:2026-12-30 23:59:58,", range(0, 1600, 400)), ("battery:650,", range(8600, 10200, 400)):
        for t in begins:
            r.back(keep)
            r.img = f"{d}/old.img"
            r.go(f"wait:3000,walk:110,card:{new},wait:3000," + TO_FILES + steps[:last] + why + f"wait:{t}," + steps[last:] + "wait:2000", BUILTIN_WRITE="", WALK=1, CLOCK="2026-12-30 12:00:00")
            r.img = new
            r.check(expected(files, *job))
            assert {"/A02OS.CFG", "/A02OS.STP"} <= fat.Volume(r.v[CARD].card).files().keys(), "nothing was saved"


@check("the power menu")
def power_menu(d):
    """In the middle: switched off, and gone on with"""
    n = 0
    for what, at, to in ("copy", CARD, OWN), ("copy", OWN, CARD), ("move", CARD, OWN), ("move", CARD, CARD), ("delete", CARD, None), ("delete", OWN, None):
        r = Run(d)
        top, t = largest(what, tree())
        fill(r.v[at], t)
        if to not in (at, None):
            fill(r.v[to], {"/Empty": None})
        files, keep = r.files(), r.keep()
        job = (what, at, top) + ((to, "/Photos" if to == at else "/Empty") if to is not None else ())
        steps = Pilot(*files).do(*job)
        for wait in 1, 300, 700, 1200, 2000, 3100, 4500, 6000:
            r.back(keep)
            r.go(TO_FILES + before(steps) + f"wait:{wait},power,wait:300,play,wait:9000")
            assert "POWER OFF" in r.out
            r.check()
            allowed(r.files(), files, expected(files, *job), what, at, to)
            n += 1
        if what == "move" and at == to:  # done before anybody can press a key
            continue
        r.back(keep)
        r.go(TO_FILES + before(steps) + "wait:300,power,wait:300,down,wait:100,down,wait:2000,play," + steps[steps.rindex("until:"):])
        r.check(expected(files, *job))
        r.back(keep)
        r.go(TO_FILES + before(steps) + "wait:300,battery:650," + steps[steps.rindex("until:"):])
        r.check(expected(files, *job))
    return f"{n} times"


# ---- formatting

FORMAT = "play,wait:200,expect:text=Are you sure?$,expect:text=Delete all$,down,wait:60,play,"
FAST = {"WRITE": 60, "SECTOR": 300}  # a good card


def to_format(readable):
    return TO_FILES + "next,wait:200," + "down,wait:60," * (2 if readable else 1)


def wanted_layout(n):
    """Where the SD Association's formatter puts things on a card of n sectors: start, reserved, length of a table, first cluster, sectors in one, clusters"""
    if n > 64 << 20:
        unit = 32768 if n <= 1 << 28 else 65536 if n <= 1 << 30 else 131072
        per = unit // 128
        clusters = (n - 2 * unit) // per
        return unit, unit // 2, (clusters + 2 + 127) // 128, unit, per, clusters
    per = 64
    while True:
        data = 2 * 8192
        while True:
            clusters = (n - data) // per
            table = -(-(clusters + 2) // 128)
            if data >= 8192 + 64 + 2 * table:  # the formatter: 9
                break
            data += 8192
        if clusters > 65600:
            return 8192, data - 8192 - 2 * table, table, data - 8192, per, clusters
        per //= 2


def formatted(path):
    """Is it as it should be, down to the last sector? For our checker, for the system's, for the player"""
    n = os.path.getsize(path) // 512
    card = fat.Sparse(path)
    b = card[0:512]
    start, reserved, table, data, per, clusters = wanted_layout(n)
    ex = n > 64 << 20
    size = data + per * clusters
    assert b[510:] == b"\x55\xaa" and not any(b[462:510]) and not any(b[:440]), "list of partitions"
    kind = 7 if ex else 0x0B if start + size <= 16450560 else 0x0C
    assert (b[446], b[450], *struct.unpack("<II", b[454:462])) == (0, kind, start, size), f"partition {b[446:462].hex()}"

    def old(at):
        c = at // (255 * 63)
        return b"\xfe\xff\xff" if c > 1023 else bytes([at // 63 % 255, at % 63 + 1 | c >> 2 & 0xC0, c & 255])
    assert b[447:450] == old(start) and b[451:454] == old(start + size - 1), "the old kind of address"
    v = fat.Volume(card)
    have = (v.base // 512, v.fat_at, v.fat_len, v.data_at, v.spc, v.clusters)
    assert have == (start, reserved, table, data, per, clusters) and v.sectors == size, f"{have} instead of {start, reserved, table, data, per, clusters}"
    wrong = v.check()
    assert not wrong, wrong
    assert v.files() == {f"/{x}": None for x in ("Music", "Photos", "Videos", "Books")}, v.files()
    assert v.free == clusters - (7 if ex else 5) and not any(card[512:34 * 512]) and not any(card[(n - 33) * 512:n * 512]), "leftovers"
    assert not any(v.get((reserved - 46) * 512, 46 * 512)), "the place for the note"
    if not ex:
        assert v.get(0, 1024) == v.get(6 * 512, 1024), "the copy of the first sector"
    fsck(path, ex, start, size)
    r = subprocess.run([str(SIM), path, "ls"], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    assert sorted(r.stdout.split()) == ["/Books/", "/Music/", "/Photos/", "/Videos/"], r.stdout


def rubbish(path, sectors, length=40 << 20):
    """A card that was used for something else"""
    with open(path, "wb") as f:
        f.truncate(sectors * 512)
        f.write((b"\xf7\xff\xff\x0f OLD" * 16384 * 8)[:1 << 20] * (min(length, sectors * 512) >> 20))
        f.seek((sectors - 40) * 512)
        f.write(b"EFI PART" * 64 * 40)
        if not length:
            f.truncate(0)
            f.truncate(sectors * 512)
    return None


SIZES = {"64 MB": 125440, "128 MB": 249856, "256 MB": 501760, "1 GB": 1984000, "2 GB": 3862528, "4 GB": 7774208, "8 GB": 15523840, "16 GB": 31116288, "17 GB, where the tables come close to the beginning": 33440416, "32 GB": 62333952,
         "the largest FAT32": 64 << 20, "the smallest exFAT": (64 << 20) + 1024, "64 GB": 124735488, "128 GB": 249737216, "the last small unit": 1 << 28, "200 GB": 390070272,
         "512 GB": 1000215216 // 1024 * 1024, "1 TB": 2000409264 // 1024 * 1024, "2 TB": 3907029168 // 1024 * 1024, "the largest of all": 4294705152}
for name, sectors in SIZES.items():
    @check(f"format, {name}")
    def size(d, sectors=sectors):
        r = Run(d, None, None)
        rubbish(r.img, sectors)
        r.v[CARD] = True
        r.go(to_format(False) + FORMAT + "until:text=Ready,wait:300,play,wait:300,expect:text=Open,play,wait:300,expect:text=Music", **FAST)
        formatted(r.img)
        return re.search(r"done: (\d+)", r.out)[1] + " ms with the way there"


def plain(d, kind="fat32", own=None, files=None):
    """A card with files"""
    r = Run(d, lambda p: make(p, kind, 80 if kind == "fat32" else 64, 1024 if kind == "fat32" else 4096), own)
    for s in CARD, OWN:
        if r.v[s]:
            fill(r.v[s], files or tree())
    return r


@check("format, a cut at any time")
def format_cuts(d):
    r = plain(d)
    before = Path(r.img).read_bytes()
    r.go(to_format(True) + FORMAT + "until:text=Ready,wait:300", BOTHLOG=f"{d}/log", **FAST)
    formatted(r.img)
    b = Path(f"{d}/log").read_bytes()
    log = [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]
    state, n = bytearray(before), 0
    assert log[0][0] == 0 and log[-1][0] == 0 and sum(at == 0 for at, _ in log) == 2, "sector 0 is written first and last"
    for i, (at, c) in enumerate(log):
        state[at * 512:at * 512 + 512] = c
        if i < len(log) - 1:
            assert fat.boot_at(state) is None, f"after {i} writes there seems to be something"
        n += 1
    assert bytes(state) == Path(r.img).read_bytes()
    for i in 1, 40, len(log) // 2, len(log) - 1:  # the player finds it empty then, and formats it again
        state = bytearray(before)
        for at, c in log[:i]:
            state[at * 512:at * 512 + 512] = c
        Path(r.img).write_bytes(state)
        r.go(to_format(False) + FORMAT + "until:text=Ready,wait:300", **FAST)
        formatted(r.img)
    return f"{n} cuts"


@check("format, the sleep timer waits for it")
def format_asleep(d):
    """With a card so slow that it is still at work when the time is up"""
    r = Run(d, None, None)
    rubbish(r.img, SIZES["32 GB"])
    r.v[CARD] = True
    r.go(setting("sleep", 1) + "next,wait:200,down,wait:60,wait:872000,m,wait:300," + FORMAT + "wait:300000", WRITE=2500)
    assert "POWER OFF" in r.out, "the sleep timer does nothing"
    v = r.v[CARD] = fat.Volume(fat.opened(r.img))  # with the settings on it by now
    assert not v.check() and r.files([CARD]) == [{f"/{x}": None for x in ("Books", "Music", "Photos", "Videos")}], "half formatted"


@check("format, nothing without the answer")
def format_asks(d):
    r = plain(d, own="own")
    r.go(to_format(True) + "play,wait:300,expect:text=Are you sure?$,expect:text=SD card$", **FAST)  # this one has no name of its own
    old = [Path(p).read_bytes() for p in (r.img, r.own)]
    page = to_format(True)
    for steps in ("play,wait:200,play,wait:300,expect:text=Check card", "play,wait:200,back,wait:300,expect:text=Check card", "play,wait:200,down,wait:60,back,wait:300,expect:text=Check card",
                  "play,wait:200,down,wait:60,next,wait:60,next,wait:300,expect:screen=9,expect:sel=1", "play,wait:200,m,wait:60,m,wait:60,play,wait:400,expect:text=Check card",
                  "play,wait:300,cardout,wait:3000,expect:text=No card", "play,wait:200,down,wait:60,cardout,wait:3000,expect:text=No card,play,wait:200,play,wait:200"):
        r.go(page + steps, **FAST)
        assert old == [Path(p).read_bytes() for p in (r.img, r.own)], steps


@check("format, the card is pulled out")
def format_pulled(d):
    r = plain(d)
    before = Path(r.img).read_bytes()
    for n in 1, 2, 3, 100, 200, 255:
        Path(r.img).write_bytes(before)
        r.go(to_format(True) + f"pull:{n}," + FORMAT + "until:text=No card,wait:300,expect:text=You took it out.,cardin,wait:3000,"
             + "play,wait:400," + ("down,wait:60,down,wait:60," if n == 1 else "down,wait:60,") + FORMAT + "until:text=Ready,wait:300", **FAST)
        formatted(r.img)


@check("format, another card meanwhile")
def format_swapped(d):
    r = plain(d)
    other = f"{d}/other.img"
    v = make(other, "exfat", 32)
    fill(v, tree())
    old = Path(other).read_bytes()
    before = Path(r.img).read_bytes()
    for n in 1, 2, 60, 250:
        Path(r.img).write_bytes(before)
        r.go(to_format(True) + f"swap:{n}={other}," + FORMAT + "until:text=Another card,wait:300,play,wait:2500,expect:text=Check card,back,wait:200", **FAST)
        assert Path(other).read_bytes() == old, f"the other card was written to (at {n})"


@check("format, cards that lie or are worn out")
def format_bad(d):
    r = plain(d)
    before = Path(r.img).read_bytes()
    for steps, text in ("lost:0,", "Broken card"), ("lost:12000,", "Fake card"), ("lost:8192,", "Fake card"), ("once:120,", "Damaged"), ("readonly:1,", "Damaged"):
        Path(r.img).write_bytes(before)
        r.go(to_format(True) + steps + FORMAT + f"until:text={text},wait:300,shot:{d}/x.ppm,play,wait:400", **FAST)
        if steps in ("lost:0,", "readonly:1,"):
            assert Path(r.img).read_bytes() == before
    r.go("readonly:2,cardout,wait:2000,cardin," + to_format(True) + "play,wait:200,expect:text=Locked,play,wait:300,expect:text=Check card", **FAST)
    r = Run(f"{d}", None, None)
    rubbish(r.img, 60000)
    r.v[CARD] = True
    old = Path(r.img).read_bytes()
    r.go(to_format(False) + "play,wait:200,expect:text=Too small,play,wait:300,expect:text=Check card", **FAST)
    assert Path(r.img).read_bytes() == old


# ---- checking a card

CHECK = TO_FILES + "next,wait:200,down,wait:60,play,"


@check("check, every kind of card")
def check_card(d):
    for kind in "fat12", "fat16", "fat32", "exfat":
        r = Run(d, kind, None)
        fill(r.v[CARD], tree(), scattered=3)
        files = r.files()
        free = r.v[CARD].check() or r.v[CARD].free
        r.go(CHECK + "until:text=The card is fine,wait:300,expect:text=Fast enough,expect:text=Writes,play,wait:300,expect:text=Check card", BOTHLOG=f"{d}/log", **FAST)
        r.check(files)
        v = fat.Volume(fat.opened(r.img))
        v.check()
        b = Path(f"{d}/log").read_bytes()
        at = {struct.unpack_from("<I", b, i)[0] for i in range(0, len(b), 516)}
        assert len(at) > 200 and v.free == free, len(at)
        for x in at:  # only where nothing is
            c = (x - v.base // 512 - v.data_at) // v.spc + 2
            assert c >= 2 and not (v.bit(c) if v.ex else v.fat(c)), f"sector {x}"
        spread = (max(at) - min(at)) / v.spc / v.clusters
        assert spread > .85, f"only {spread:.2f} of the card"


def tested(d, r, before):
    """What a test wrote to the card, from its log: single sectors have what they had before, and everything else is where no file is. Returns
    how many of both there were. The card may be shorter than it says: the log has the places where it really came to"""
    b = Path(f"{d}/log").read_bytes()
    at = {struct.unpack_from("<I", b, i)[0] for i in range(0, len(b), 516)}
    v = fat.Volume(fat.opened(r.img))
    single, free = 0, lambda c: c >= 2 and not (v.bit(c) if v.ex else v.fat(c))
    with open(r.img, "rb") as now, open(before, "rb") as then:
        for x in at:
            if x - 1 not in at and x + 1 not in at:
                now.seek(x * 512), then.seek(x * 512)
                assert now.read(512) == then.read(512), f"sector {x} is not what it was"
                single += 1
            else:
                assert free((x - v.base // 512 - v.data_at) // v.spc + 2), f"sector {x}"
    return single, len(at) - single


REAL = {"WRITE": 60, "SECTOR": 285, "SECTORS": 44, "EACH": 500, "CPU": 140, "STARE": 1}  # the times of a real card, at the slower of its two clocks
SAID = r"\|It holds only about\|\|([\d.]+)[^\d.]*(MB|GB|TB)"


@check("check, cards that hold less than they say")
def check_fake(d):
    # (which, its size and that of a cluster, what it really has; begins anew after, loses behind (sectors); how much it still has in its memory)
    for kind, mb, cluster, anew, lost, env in (("exfat", 100000, 131072, 1 << 26, 0, {}), ("exfat", 100000, 131072, 0, 58593750, {"KEEP": 2048}), ("exfat", 100000, 131072, 1 << 26, 40000000, {"KEEP": 2048}),
                                               ("exfat", 100000, 131072, 1 << 26, 0, {"HIDE": 1}), ("exfat", 2000000, 262144, 0, 250000000, {}), ("exfat", 2000000, 262144, 0, 3000000000, {}), ("exfat", 2000000, 262144, 1 << 28, 0, {}),
                                               ("fat32", 7800, 4096, 0, 1950000, {}), ("fat32", 7800, 32768, 1 << 20, 0, {"HIDE": 1}), ("fat16", 512, 16384, 1 << 17, 0, {}), ("fat16", 512, 16384, 0, 200000, {})):
        r = Run(d, lambda p: make(p, kind, mb, cluster), None)
        fill(r.v[CARD], tree())
        files, before = r.files(), r.keep()[0][1]
        r.go(CHECK.removesuffix("play,") + (f"fake:{anew}," if anew else "") + (f"lost:{lost}," if lost else "") + "forget,play,until:text=Fake card,took:it,wait:300,texts,play,wait:300,expect:text=Check card", BOTHLOG=f"{d}/log", **REAL, **env)
        has, t = lost or anew, int(re.findall(r"^it: (\d+) ms", r.out, re.M)[-1])
        is_ = re.search(SAID, r.out)
        n = float(is_[1]) * {"MB": 1e6, "GB": 1e9, "TB": 1e12}[is_[2]] / 512
        assert .85 < n / has < 1.04 and t < 60000, f"{kind}, {mb} MB, {anew}, {lost}, {env}: {is_[0]} after {t} ms"
        r.check(files)
        single, others = tested(d, r, before)
        assert others < 80000, others
    # one that has what it says, almost to its end
    r = Run(d, lambda p: make(p, "exfat", 2000000, 131072), None)
    fill(r.v[CARD], tree())
    files, before = r.files(), r.keep()[0][1]
    r.go(CHECK + "until:text=The card is fine,wait:300", BOTHLOG=f"{d}/log", **REAL)
    r.check(files)
    single, others = tested(d, r, before)
    assert single >= 12 and others > 40000, (single, others)  # nothing comes where its own tables are
    # one with FAT32 that is almost full: only few places are free, and all of them near its end
    r = Run(d, lambda p: make(p, "fat32", 500000, 65536), None)
    fill(r.v[CARD], tree())
    files, v = r.files(), r.v[CARD]
    with open(r.img, "r+b") as f:
        b = os.pread(f.fileno(), 512, v.base)
        reserved, copies, length = *struct.unpack_from("<HB", b, 14), struct.unpack_from("<I", b, 36)[0]
        for i in range(copies):
            at = v.base + (reserved + i * length) * 512
            old = os.pread(f.fileno(), length * 512, at)
            words = array("I", old)
            for c in range(len(words) - 700):
                words[c] = words[c] or 0x0fffffff
            os.pwrite(f.fileno(), words.tobytes(), at)
    r.go(CHECK + "forget,until:text=The card is fine,took:it,wait:300", BOTHLOG=f"{d}/log", **REAL)
    assert int(re.findall(r"^it: (\d+) ms", r.out, re.M)[-1]) < 60000, r.out[-300:]
    assert r.files() == files
    r = Run(d, lambda p: make(p, "exfat", 2000000, 131072), None)
    fill(r.v[CARD], tree())
    files, before = r.files(), r.keep()[0][1]
    # it is stopped at any time
    for t in 1000, 1100, 1200, 3000, 9000, 13000, 14000:
        r.back([(r.img, before)])
        r.go(CHECK + f"wait:{t},back,wait:300,expect:text=Check card", BOTHLOG=f"{d}/log", **REAL)
        r.check(files)
        tested(d, r, before)


@check("format, cards that hold less than they say")
def format_fake(d):
    for mb, anew, lost, env in (100000, 1 << 26, 0, {}), (100000, 0, 58593750, {"KEEP": 2048}), (2000000, 0, 250000000, {}), (4000, 1 << 21, 1500000, {"HIDE": 1}):
        r = Run(d, lambda p: make(p, "exfat", mb, 131072), None)
        fill(r.v[CARD], tree())
        r.go(to_format(True) + (f"fake:{anew}," if anew else "") + (f"lost:{lost}," if lost else "") + "forget," + FORMAT + "until:text=Fake card,took:it,wait:300,texts", **REAL, **env)
        is_, t = re.search(SAID, r.out), int(re.findall(r"^it: (\d+) ms", r.out, re.M)[-1])
        n = float(is_[1]) * {"MB": 1e6, "GB": 1e9, "TB": 1e12}[is_[2]] / 512
        assert .85 < n / (lost or anew) < 1.04 and t < 60000, f"{mb} MB, {anew}, {lost}, {env}: {is_[0]} after {t} ms"


@check("check, bad and slow cards")
def check_bad(d):
    r = plain(d)
    files = r.files()
    back = ",wait:300,play,wait:400,expect:text=Check card"
    size = os.path.getsize(r.img) // 512
    for steps, text, env in (("", "The card is fine", {}), ("lost:100000,", "Fake card", {}), (f"lost:{size - 3000},", "Fake card", {}), ("fake:65536,", "Fake card", {}), ("err:90,", "Damaged", {}), ("readonly:1,", "Damaged", {}),
                             ("", "Slow$", {"SECTOR": 20000}), ("", "Slow to write", {"WRITE": 5000})):
        s = CHECK.removesuffix("play,") + steps + f"play,until:text={text}" + (back if steps != "err:90," else ",err:0,wait:3000,play,wait:2500")
        if steps.startswith("fake"):  # only what is in its first part can be on it
            continue
        try:
            r.go(s, **{**FAST, **env})
        except AssertionError as e:
            raise AssertionError(f"{steps} {env}: {e}")
        r.check(files)
    r.go(CHECK + "wait:300,cardout,until:text=No card,wait:200,cardin,wait:3000,play,wait:300,expect:text=Check card", **FAST)
    r.go(CHECK + "wait:300,back,wait:300,expect:text=Check card,back,wait:200", **FAST)
    r.go("readonly:2,cardout,wait:2000,cardin," + CHECK + "until:text=The card is fine,wait:200,expect:text=Fast enough", **FAST)
    r.check(files)
    other = f"{d}/other.img"
    subprocess.run(["cp", r.img, other])
    r.go(CHECK.removesuffix("play,") + f"play,wait:200,card:{other},until:text=Another card,wait:300", **FAST)
    r.check(files)
    small = Run(d, lambda p: make(p, "fat16", 32, 2048), None)
    fill(small.v[CARD], {"/a.txt": b"x"})
    r.go(CHECK.removesuffix("play,") + "fake:32768,play,until:text=Fake card,wait:300", **FAST)
    full = Run(d, lambda p: make(p, "fat16", 32, 2048), None)
    full.v[CARD].leave(10 ** 9)
    full.v[CARD].settle()
    full.go(CHECK + "until:text=The card is fine,wait:300,expect:text=It is full,expect:notext=Writes", **FAST)
    full.check()
    none = Run(d, None, None)
    rubbish(none.img, 300000)
    none.v[CARD] = True
    none.go(TO_FILES + "next,wait:200,play,until:text=The card is fine,wait:300,expect:text=It can be read.", **FAST)


# ---- what it looks like

def tour(d, style, shot):
    """Through all pages; shot(name) is where there is one to be seen"""
    sizes = {"/Summer in Sweden.mp3": 4300000, "/Beach.jpg": 2400000, "/Film.mp4": 24000000, "/Moby Dick.epub": 1250000, "/Letter.pdf": 88000, "/notes.txt": 812}
    folders = ["/Books", "/Music", "/Music/Nina Simone", "/Music/Miles Davis - Kind of Blue", "/Photos", "/Videos"]
    r = Run(d, lambda p: make(p, "exfat", 256, 32768), lambda p: make(p, "fat32", 128, 1024, 1024, 0))
    card = {**{f: None for f in folders}, **{p: s for p, s in sizes.items()}, "/Music/Nina Simone/Sinnerman.flac": 9000000, "/Music/Nina Simone/Feeling Good.mp3": 3000000, "/.hidden": 5}
    for p, s in card.items():
        r.v[CARD].add(p, None if s is None else b"x", size=s)
    r.v[CARD].settle()
    fill(r.v[OWN], {"/Music": None, "/Music/Demo.mp3": b"m" * 400000, "/Beach.jpg": b"", "/Empty": None})
    files = r.files()
    down = "down," + W

    def go(steps, **env):
        r.go(TO_FILES + "wait:900," + steps, REDRAW=1, **env)

    def to(store, path, what=""):
        """to where that is highlighted, and on to what its menu has of this name"""
        pilot = Pilot(*files)
        return pilot.into(store, path) + "wait:400," + (pilot.menu(what) if what else "")

    for write in "0", "":  # without writing to the player itself it is noted on the card
        r.go(TO_SETTINGS + down * ROW["style"] + "play,wait:300,expect:screen=5," + down * style + "play,wait:900,back,wait:300,back,wait:300,back,wait:3000,expect:screen=0", BUILTIN_WRITE=write)
    go(shot("first") + "down,wait:400," + shot("first-own") + "next,wait:900," + shot("own") + "back,wait:300,m,wait:300,next,wait:900," + shot("card") + "down,wait:300,down,wait:300," + shot("card-format"))
    go("play,wait:900," + shot("list") + (down * 7 + "wait:400,") + shot("list-files") + "next,wait:400," + shot("menu") + "back,wait:300," + "m,wait:60," * 5 + "next,wait:400," + shot("menu-folder"))
    go(to(OWN, "/Empty") + "wait:500,expect:text=Empty$," + shot("folder-empty-chosen") + "down,wait:300," + shot("short-folder") + "down,wait:300," + shot("short-file") + "m,wait:200,m,wait:300,play,wait:400," + shot("empty"))
    go(to(CARD, "/Summer in Sweden.mp3", "details") + "wait:900," + shot("details"))
    go(to(CARD, "/Music", "details") + "wait:900," + shot("details-folder"))
    go(to(CARD, "/Music", "copy") + "wait:500," + shot("where") + "play,wait:500," + shot("where-there"))
    go(to(CARD, "/Music", "copy") + "wait:500," + shot("where-one") + "down,wait:300," + shot("where-one-other"), BUILTIN_WRITE="")
    go(to(CARD, "/Music", "copy") + "wait:400,play,wait:300,play,until:text=There is a,wait:900," + shot("twin") + "play,wait:2500," + shot("copying") + "wait:3000,back,wait:300," + shot("stopping") + "until:text=Stopped$,wait:300," + shot("stopped") + "back,wait:900,expect:screen=12")
    go(to(CARD, "/Letter.pdf", "copy") + "wait:400,play,wait:300,play,until:text=Copied$,wait:200," + shot("copied-soon") + "wait:600," + shot("copied"))
    go(to(CARD, "/Music", "delete") + "until:text=Keep it$,wait:900," + shot("delete") + down + "wait:400," + shot("delete-second") + "play,until:text=Deleted$,wait:800," + shot("deleted"))
    go(before(Pilot(*files).do("move", OWN, "/Music/Demo.mp3", OWN, "/Empty")) + "until:text=Moved$,wait:900," + shot("moved"))
    go("cardout,wait:3000," + shot("no-card") + "next,wait:600," + shot("no-card-page"))
    go("next,wait:300,down," + W + "play,wait:1000," + shot("checking") + "until:text=The card is fine$,wait:900," + shot("checked"), **FAST)
    ask = "next,wait:300," + down * 2 + "play,wait:900," + shot("format")
    go(ask + down + "wait:300,play,wait:900," + shot("formatting") + "until:text=Ready$,wait:900," + shot("formatted"), **{**FAST, "WRITE": 200})
    rubbish(r.img, 200000)
    go(shot("unreadable") + "m,wait:300,next,wait:600," + shot("unreadable-page"))
    r.v[CARD] = None


STYLES = re.findall(r'^\t\{ "(\w+)", RGB', (Path(__file__).resolve().parent.parent / "os/src/ui.c").read_text(), re.M)

for number, style in enumerate(STYLES):
    @check(f"every page, {style}")
    def pages(d, number=number, style=style):
        """What is drawn in parts is what is drawn as a whole, and no sentence is cut off. PICTURES: a folder for pictures of them"""
        seen, to = [], os.environ.get("PICTURES")

        def shot(name):
            seen.append(f"{to}/{style}-{len(seen):02}-{name}.ppm")
            return f"shot:{seen[-1]}," if to else "wait:10,"

        tour(d, number, shot)
        return f"{len(seen)} pages"


def one(name, top):
    fat.Volume.longer = False
    with tempfile.TemporaryDirectory(dir=top) as d:
        t = sum(os.times()[:4])
        OURS.update(KEPT)  # one that has failed may have left it changed
        try:
            text = CHECKS[name](d) or ""
            return name, True, f"{text}{', ' * bool(text)}{sum(os.times()[:4]) - t:.0f} s"
        except AssertionError as e:
            return name, False, str(e) or traceback.format_exc()[-1200:]
        except Exception:
            return name, False, traceback.format_exc()[-2000:]


def main(words, short="files."):
    wanted = [n for n in CHECKS if not words or any(a in n for a in words)]
    bad = 0
    with tempfile.TemporaryDirectory(prefix=short) as top, ProcessPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        for name, ok, text in pool.map(one, wanted, [top] * len(wanted)):
            bad += not ok
            print(f"{'ok   ' if ok else 'FAIL '} {name:42} {text}" if ok else f"FAIL  {name}\n      {text}", flush=True)
    print(f"{len(wanted)} checks, {bad} failed")
    sys.exit(bad > 0 or not wanted)


if __name__ == "__main__":
    main(sys.argv[1:])
