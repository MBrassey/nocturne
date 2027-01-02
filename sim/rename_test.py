#!/usr/bin/env python3
"""New names for files and folders, and new folders, through the real screens: the letters are typed with the buttons. Files' own suite
has the storages, the keys to press and the cuts (files_test.py); its FULL=1 and JOBS count here as well.
rename_test.py [part of a name]..."""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path
from urllib.parse import quote, unquote
import fat
import files_test as F
import lists_test as L
from cards import SEED
from files_test import CARD, OWN, TO_FILES, W, Run, check, fill, tree
from rows import RECORDER
from wakes import EVERY, alm, wake

F.CHECKS.clear()  # only those from here on
CELLS = "abcdefghijklmnopqrstuvwxyz1234567890-.,'&()!_+#@%=;[]~$^{}`" + "".join(chr(c) for c in range(0xDF, 0x100) if c != 0xF7)  # in English
COLUMNS, LINES = 6, 6
DELETE, SHIFT, SPACE, DONE = range(4)


class Letters:
    """The page of letters. It finds the shortest way from one key to the next, as the program lets the light move."""

    def __init__(self, shift=1):
        self.at, self.shift = ("letters", 0, 0, 0), shift  # which keys, the letter in the light or beside it, the key beside them, the first line in sight

    @staticmethod
    def move(at, k):
        where, pos, side, top = at
        line, column, lines = pos // COLUMNS, pos % COLUMNS, (len(CELLS) + COLUMNS - 1) // COLUMNS
        if where in ("m", "down"):  # over the name: whoever goes on the same way leaves it as it is, all of it chosen or not
            if k != where:
                return None
            where, pos = "letters", min(((lines - 1) * COLUMNS if k == "m" else 0) + column, len(CELLS) - 1)
        elif k in ("next", "prev"):
            if where == "keys":
                where = "letters"
                pos = ((line + 1) * COLUMNS if line + 1 < lines else 0) if k == "next" else pos
            elif column < COLUMNS - 1 and pos < len(CELLS) - 1 if k == "next" else column:
                pos += 1 if k == "next" else -1
            elif k == "prev" and not pos:  # into the name, to change it
                return None
            else:
                where, pos = "keys", pos - (k == "prev")
        elif where == "keys" and (side != DELETE if k == "m" else side != DONE):
            side += -1 if k == "m" else 1
            pos = min((top + side) * COLUMNS + COLUMNS - 1, len(CELLS) - 1)
        elif where == "letters" and (line if k == "m" else line < lines - 1):
            pos = min(pos + (-COLUMNS if k == "m" else COLUMNS), len(CELLS) - 1)
        else:
            where = k
        line = pos // COLUMNS
        top = line if line < top else line - LINES + 1 if line >= top + LINES else top
        if k in ("next", "prev") and where == "keys":
            side = min(line - top, DONE)
        return where, pos, side, top

    def to(self, goal):
        """goal: (which keys, which of them)"""
        seen, todo = {self.at: ""}, deque([self.at])
        while todo:
            at = todo.popleft()
            if (at[0], at[1] if at[0] == "letters" else at[2]) == goal:
                self.at = at
                return seen[at]
            for k in "next", "down", "prev", "m":
                new = self.move(at, k)
                if new and new not in seen:
                    seen[new] = seen[at] + k + ",wait:40,"
                    todo.append(new)
        raise AssertionError(f"no way to {goal}")

    def key(self, side):
        return self.to(("keys", side)) + "play,wait:40,"

    def type(self, text):
        s = ""
        for c in text:
            if c == " ":
                s += self.key(SPACE)
            else:
                small = c.lower()
                big = small != c or not c.isalpha() and small.upper() == small and self.shift  # figures do not care
                while c.isalpha() and (self.shift > 0) != big:
                    s += self.key(SHIFT)
                    self.shift = (self.shift + 1) % 3
                s += self.to(("letters", CELLS.index(small))) + "play,wait:40,"
            self.shift = 0
        return s

    def done(self):
        return self.key(DONE)


class Pilot(F.Pilot):
    def new_name(self, store, path, new, end="wait:1200,expect:screen=12,"):
        """new: without the ending"""
        page = Letters()
        return self.into(store, path) + self.menu("name") + "expect:text=New name$," + page.type(new) + page.done() + end

    def new_folder(self, store, at, new, end="wait:1200,expect:screen=12,"):
        """A new one, at that place"""
        inside = F.under(self.files[store], at, True) + F.under(self.files[store], at, False)
        page = Letters()
        s = self.into(store, at) + "play,wait:200," if at != "/" else ("" if store == self.store else "down," + W) + "play,wait:200,"
        self.store = store
        return s + ("m," + W if inside else "") + "expect:text=New folder$,play,wait:300,expect:text=New folder$,expect:notext=" + (inside[0] if inside else "Empty") + "$," + page.type(new) + page.done() + end


def renamed(files, store, path, new):
    """new: with its ending"""
    base = F.up(path).rstrip("/") + "/" + new
    want = [dict(f) if f is not None else None for f in files]
    want[store] = {base + p[len(path):] if p == path or p.startswith(path + "/") else p: c for p, c in files[store].items()}
    return want


# ---- each thing once, everywhere

NAMES = {
    "a file": ("/Zebra.txt", "Lion", "Lion.txt"),
    "a longer name": ("/Music/Album/01 One.mp3", "The first one, with a name that is much longer than it was", "The first one, with a name that is much longer than it was.mp3"),
    "a shorter name": ("/Music/Album/02 Two with a name that is quite long.mp3", "2", "2.mp3"),
    "a folder": ("/Music/Album", "Summer in Sweden", "Summer in Sweden"),
    "a folder at the top": ("/Photos", None, None),
    "only capitals": ("/NOTES.TXT", "Notes", "Notes.TXT"),
    "letters of others": ("/Photos/\u00c5 \u6f22\u5b57 \U0001f3b5.jpg", "\u00c4rger & \u00fcbel", "\u00c4rger & \u00fcbel.jpg"),
    "a folder with folders in it": ("/Music/Album/Inside", "x", "x"),
    "a file without anything in it": ("/Music/Album/Empty.txt", "Full", "Full.txt"),
}
NEW = {"a new folder at the top": ("/", "Audiobooks"), "a new folder in a folder": ("/Music", "For the car"), "a new folder where nothing is": ("/Music/Album/Inside/Nothing here", "a")}


def start(d, kind, both=True):
    """both: with the same names on the other storage"""
    r = Run(d, kind if kind != "own" else "fat32" if both else None)
    for v, rnd in zip(r.v, (5, 6)):
        if v and (both or v == r.v[OWN if kind == "own" else CARD]):
            fill(v, tree(random.Random(rnd)))
            v.remains()
    return r


for kind in ("fat12", "fat16", "fat32", "exfat", "own"):
    @check(f"{kind}: a new name")
    def once(d, kind=kind):
        r, at = start(d, kind), OWN if kind == "own" else CARD
        files, keep = r.files(), r.keep()
        for what, (path, new, whole) in NAMES.items():
            if not new:
                continue
            try:
                r.back(keep)
                r.go(TO_FILES + Pilot(*files).new_name(at, path, new) + f"expect:text={whole.replace(chr(44), chr(59))}")
                r.check(renamed(files, at, path, whole))
            except AssertionError as e:
                raise AssertionError(f"{what}: {e}")
        for what, (path, new) in NEW.items():
            try:
                r.back(keep)
                r.go(TO_FILES + Pilot(*files).new_folder(at, path, new) + f"expect:text={new}")
                want = [dict(f) for f in files]
                want[at][path.rstrip("/") + "/" + new] = None
                r.check(want)
            except AssertionError as e:
                raise AssertionError(f"{what}: {e}")
        return f"{len(NAMES) - 1 + len(NEW)} names"


for kind in ("fat12", "fat16", "fat32", "exfat", "own"):
    @check(f"cut, {kind}")
    def cuts(d, kind=kind):
        """The power goes away after any of the writes: the old name or the new one, and nothing in between"""
        r, at = start(d, kind), OWN if kind == "own" else CARD
        files, text = r.files(), []
        for what in ("a longer name", "a folder", "only capitals", "a new folder in a folder", "a new folder where nothing is"):
            if what in NAMES:
                path, new, whole = NAMES[what]
                want, steps = renamed(files, at, path, whole), Pilot(*files).new_name(at, path, new)
            else:
                path, new = NEW[what]
                want, steps = [dict(f) for f in files], Pilot(*files).new_folder(at, path, new)
                want[at][path.rstrip("/") + "/" + new] = None
            text.append(F.cut(r, files, want, ("name", at, path, at), steps).split()[0])
            r.go("mend")  # as it was before: cut() leaves it done
            r = start(d, kind)
        return " + ".join(text) + " cuts"


# ---- rules for names

@check("names that are refused")
def refused(d):
    """It says why, one stays on the page, and nothing has changed"""
    r = start(d, "exfat")
    fill(r.v[CARD], {"/README": b"r" * 40, "/a.b.c": b"", "/Long ending.abcdef": b"", "/Numbers.123": b"", "/.x": b""})
    files, keep, n = r.files(), r.keep(), 0
    taken, windows = "This name is taken", "Windows forbids it"
    for path, new, why in (("/Zebra.txt", "notes", taken), ("/README", "music", taken), ("/README", "zebra.TXT", taken), ("/Zebra.txt", "con", windows), ("/README", "Com7.tar.gz", windows),
                           ("/Music/Album", "nul", windows), ("/README", "a02os.cfg", taken), ("/README", "a02os.new", taken), ("/README", "library.idx", taken)):
        r.go(TO_FILES + Pilot(*files).new_name(CARD, path, new, f"wait:200,expect:text={why}$,wait:2500,expect:text=New name$,"))
        n += 1
        r.check(files)
    for path, new in ("/README", "Compact"), ("/README", "Com0"), ("/README", "nulls"), ("/README", "lpt"):  # these only look like them
        r.back(keep)
        r.go(TO_FILES + Pilot(*files).new_name(CARD, path, new))
        r.check(renamed(files, CARD, path, new))
        n += 1
    for path, typed, new in (("/Zebra.txt", " . Lion. . ", "Lion.txt"), ("/Zebra.txt", "Lion.TXT", "Lion.TXT"), ("/Zebra.txt", "Lion.txt.txt", "Lion.txt.txt"), ("/README", "Lion.txt", "Lion.txt"),
                             ("/a.b.c", "x", "x.c"), ("/Long ending.abcdef", "x", "x"), ("/Numbers.123", "x", "x"), ("/Music/Album", "Live. ", "Live"), ("/README", "Read me. Now.", "Read me. Now")):
        r.back(keep)
        r.go(TO_FILES + Pilot(*files).new_name(CARD, path, typed))
        r.check(renamed(files, CARD, path, new))
        n += 1
    for path in "/Zebra.txt", "/Music/Album":  # it is as it was: nothing is written
        r.back(keep)
        log = Path(d) / "log"
        log.unlink(missing_ok=True)
        page = Letters()
        for steps in Letters().done(), "back,", Letters().type("x") + "back,wait:60,back,", page.type("x") + "back,wait:60," + page.done():
            p = Pilot(*files)
            r.go(TO_FILES + p.into(CARD, path) + p.menu("name") + steps + f"wait:600,expect:screen=12,expect:notext=New name,expect:text={path.rsplit('/', 1)[1]}$", BOTHLOG=log)
            r.check(files)
            assert not log.exists() or not log.stat().st_size, f"{log.stat().st_size // 516} writes for nothing"
            n += 1
    p = Pilot(*files)
    page = Letters()
    r.go(TO_FILES + p.into(CARD, "/README") + p.menu("name") + page.key(DELETE) + page.done() + "wait:200,expect:text=Type a name first$,wait:2500,expect:text=New name$")
    r.check(files)
    return f"{n} names"


@check("the cursor in a name")
def cursor(d):
    """It stands in its new place as soon as the button is pressed, not when it blinks next, and is there as long as the button is held, also
    where it cannot go any further. At the beginning there is nothing to delete, and the key for that is pale"""
    r = start(d, "exfat")
    fill(r.v[CARD], {"/abc.txt": b""})
    held = "m," + "".join(f"wait:{ms},ladder:150,wait:2800,ladder:837," for ms in (900, 750, 1000, 1250))  # once at least it is not there just then
    p, steps, n = Pilot(*r.files()), "m,wait:900,", 6  # into the name, behind its last letter
    r.go(TO_FILES + p.into(CARD, "/abc.txt") + p.menu("name") + held, REDRAW=1)
    for i in range(n):
        steps += f"{'prev' if i < 3 else 'next'},wait:40,shot:{d}/now{i}.ppm,wait:3100,shot:{d}/then{i}.ppm,"
    r.go(TO_FILES + p.into(CARD, "/abc.txt") + p.menu("name") + steps, REDRAW=1)
    rows = {f"{t}{i}": [x[y * 384:][:384] for y in range(160)] for t in ("now", "then") for i in range(n) for x in [Path(f"{d}/{t}{i}.ppm").read_bytes()[-160 * 384:]]}
    for i in range(n):
        wrong = [y for y in range(160) if rows[f"now{i}"][y] != rows[f"then{i}"][y]]
        assert not wrong, f"button {i + 1}: rows {wrong[0]} to {wrong[-1]} are drawn later"
    keys = [b"".join(y[108 * 3:124 * 3] for y in rows[f"then{i}"][42:62]) for i in range(n)]
    assert [k != keys[0] for k in keys] == [False, False, True, False, False, False], "the key that deletes"


@check("what stays in its place")
def stays(d):
    """What the player finds only under its name and in its place is neither moved nor called otherwise: these two rows of its menu only say why, and the menu stays. It can be copied
    and deleted, and Delete is where it always is. What is called like that in other folders is like any other."""
    r = Run(d, "exfat")
    kept = {p: b"" if "." in p else None for p in F.FIXED}
    other = {"/Music/Music": None, "/Music/Radio.txt": b"", "/Style/Books": None, "/Style/radio.txt": b"", "/Style/wallpaper 2.bmp": b"", "/Books/theme.txt": b"", "/Musical": None}
    for v in r.v:
        fill(v, {**kept, **other})
    files, keep = r.files(), r.keep()
    for at in CARD, OWN:
        r.back(keep)
        for path in kept:
            p, why = Pilot(*files), "expect:text=The player needs it$,wait:2500,"
            menu = p.into(at, path) + p.menu("move") + why + "down,wait:100,play,wait:300," + why
            r.go(TO_FILES + menu + f"back,wait:300,expect:screen=12,expect:text={path.rsplit('/', 1)[1]}$")
            r.check(files)
        for job in [("copy", at, path, 1 - at, "/Musical") for path in ("/Style", "/Radio.txt")] + [("delete", at, path) for path in ("/Books", "/Music/Favorites.m3u8")]:
            r.back(keep)
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(F.expected(files, *job))
        for path in other:
            r.back(keep)
            r.go(TO_FILES + Pilot(*files).new_name(at, path, "x"))
            r.check(renamed(files, at, path, "x" + path[-4:] * ("." in path)))
    return f"{2 * len(kept)} that stay, {2 * len(other)} that do not"


# ---- what goes along with it

@check("lyrics, marks, the text of a book, a cover")
def beside(d):
    """They lie beside it under the same name, and go along; what is left of a recording that has gone gives way"""
    r, n = start(d, "exfat"), 0
    text, marks = b"[00:01]La", b"0:00:03 MARK 01\r\n"
    fill(r.v[CARD], {"/REC": None, "/REC/MEMO0001.WAV": b"RIFF" * 99, "/REC/MEMO0001.MRK": marks, "/REC/Talk.mrk": b"old", "/REC/Talk.txt": b"other",
                     "/Books": None, "/Books/Tale.epub": b"PK" * 900, "/Books/Tale.A02": b"# A Tale\n" * 90, "/Books/Saga.a02": b"left", "/Books/Tale.MRK": marks, "/REC/MEMO0001.A02": b"of a book", "/Books/Tale.txt": b"mine", "/Books/Tale.cvr": b"blue" * 99, "/Books/Saga.cvr": b"left", "/Books/Tale.lrc": text,
                     "/Music/Album/01 One.lrc": text, "/Music/Album/01 One.txt": b"no", "/Music/Album/02 Two with a name that is quite long.LRC": text, "/Zebra.lrc": text, "/Zebra.mrk": marks})
    files, keep = r.files(), r.keep()
    for path, new, along in (("/REC/MEMO0001.WAV", "Talk", {"/REC/MEMO0001.MRK": "/REC/Talk.MRK"}), ("/REC/MEMO0001.WAV", "Interview Anna; part 2".replace(";", ","), {"/REC/MEMO0001.MRK": "/REC/Interview Anna, part 2.MRK"}),
                             ("/REC/MEMO0001.WAV", "Memo0001", {"/REC/MEMO0001.MRK": "/REC/Memo0001.MRK"}), ("/Music/Album/01 One.mp3", "1", {"/Music/Album/01 One.lrc": "/Music/Album/1.lrc"}),
                             ("/REC/MEMO0001.WAV", "%41", {"/REC/MEMO0001.MRK": "/REC/%41.MRK"}), ("/Music/Album/01 One.mp3", "100%25", {"/Music/Album/01 One.lrc": "/Music/Album/100%25.lrc"}),
                             ("/Music/Album/02 Two with a name that is quite long.mp3", "Two", {"/Music/Album/02 Two with a name that is quite long.LRC": "/Music/Album/Two.LRC"}), ("/Zebra.txt", "Lion", {}),
                             ("/Books/Tale.epub", "Saga", {"/Books/Tale.A02": "/Books/Saga.A02"}), ("/Books/Tale.epub", "TALE", {"/Books/Tale.A02": "/Books/TALE.A02"}),
                             ("/Books/Tale.txt", "Saga", {"/Books/Tale.cvr": "/Books/Saga.cvr"}), ("/Books/Tale.txt", "Tale 2", {"/Books/Tale.cvr": "/Books/Tale 2.cvr"})):
        r.back(keep)
        want = renamed(files, CARD, path, new + "." + path.rsplit(".", 1)[1])
        for a, b in along.items():
            c = want[CARD].pop(a)
            for x in [x for x in want[CARD] if x.lower() == b.lower()]:
                del want[CARD][x]
            want[CARD][b] = c
        r.go(TO_FILES + Pilot(*files).new_name(CARD, path, new))
        r.check(want)
        n += 1
    return f"{n} names"


# ---- what follows it: lists

SONG = "/Music/Album/01 One.mp3"


def utf16(text, big=False):
    return (b"\xfe\xff" if big else b"\xff\xfe") + text.encode("utf-16-be" if big else "utf-16-le")


def listed(old, new, folder_old, folder_new):
    """Lists with the song in every way that programs write it, before and after"""
    both = lambda text: (text(old, folder_old).encode(), text(new, folder_new).encode())
    many = "".join(f"/Music/Other/{i}.mp3\n" for i in range(400))
    return {
        "/Music/Favorites.m3u8": both(lambda n, f: f"\n/Music/{f}/{n}\n/Music/Other/{old}\n#Music/Album/01 One.mp3"),
        "/Music/Album/here.m3u": both(lambda n, f: f"\ufeff#EXTM3U\r\n#EXTINF:1,{old}\r\n{n}\r\nx.mp3\r\n"),
        "/Music/Album/capitals.M3U": (old.upper().encode(), (new if folder_old == folder_new else old.upper()).encode()),
        "/Music/Other/up.m3u8": both(lambda n, f: f"../{f}/{n}\n../Other/{old}\n{old}\n..\\{f}\\{n}\n"),
        "/Music/Other/from Windows.m3u": both(lambda n, f: f"C:\\Users\\me\\Music\\{f}\\{n}\r\nD:\\Other\\{old}\r\n"),
        "/Music/Other/web.m3u": both(lambda n, f: f"file:///Music/{f if f == folder_old else quote(f)}/{quote(n)}\n"),
        "/Music/Other/a.pls": both(lambda n, f: f"[playlist]\nFile1=/Music/{f}/{n}\nTitle1={old}\nFile2=/Music/Other/{old}\nNumberOfEntries=2\n"),
        "/Music/Other/b.pls": both(lambda n, f: f"[playlist]\nTitle1={old}\nFile1=Music/{f}/{n}\n"),
        "/Music/Album/c.pls": both(lambda n, f: f"File1={n}\nFile2={n}\n"),
        "/Music/wide.m3u": tuple(utf16(f"#EXTM3U\r\n/Music/{f}/{n}\r\n\U0001f3b5.mp3\r\n") for n, f in ((old, folder_old), (new, folder_new))),
        "/Music/wide too.m3u": tuple(utf16(f"{f}\\{n}\n", True) for n, f in ((old, folder_old), (new, folder_new))),
        "/Music/long.m3u8": both(lambda n, f: many + f"/Music/{f}/{n}\n" + many + f"/Music/{f}/{n}"),
        "/Music/none.m3u8": (many.encode(),) * 2,
    }


@check("lists follow it")
def lists(d):
    """Every way to write an entry, on both storages; nothing else in any list changes, not a byte"""
    n = 0
    for at, kind in (CARD, "fat16"), (CARD, "exfat"), (OWN, "own"):
        for path, new, whole in (SONG, "Two & a half", "Two & a half.mp3"), (SONG, "\u00c4rger", "\u00c4rger.mp3"), ("/Music/Album", "Summer 1", "Summer 1"):
            lists = listed("01 One.mp3", whole if path == SONG else "01 One.mp3", "Album", "Album" if path == SONG else whole)
            r = start(d, kind, both=at == CARD)  # those with "/Music" mean the card first
            fill(r.v[at], {"/Music/Other/01 One.mp3": b"x" * 700, "/Music/Other/x.mp3": b"", **{p: a for p, (a, _) in lists.items()}})
            files = r.files()
            want = [f and dict(f) for f in files]
            want[at].update({p: b for p, (_, b) in lists.items()})
            r.go(TO_FILES + Pilot(*files).new_name(at, path, new, "until:text=" + whole + "$,"))
            r.check(renamed(want, at, path, whole))
            n += len(lists)
    return f"{n} lists"


def led_from(list_, store, old, new, at):
    """How a list that had `old` in its own way has it after the move: from the top if it began there, or seen from its folder"""
    there = ("1:" if store == OWN else "") + new
    there = there if old.startswith(("/", "1:/")) or at != store else os.path.relpath(new, F.up(list_))
    return there.replace("Album/", "Album\\") if "\\" in old else there  # what follows the folder that was moved stays as it is


@check("lists follow a move")
def lists_moved(d):
    """..of a song, of its folder, and to the other storage. The favorites are written as the player does it, those of a computer stay as seen from
    their folder; nothing else in any list changes, not a byte"""
    n = 0
    for at, kind in (CARD, "fat16"), (CARD, "exfat"), (OWN, "own"):
        for path, to, folder in (SONG, at, "/Photos"), ("/Music/Album", at, "/Photos"), (SONG, 1 - at, "/"):
            r = start(d, kind)
            new = folder.rstrip("/") + "/" + path.rsplit("/", 1)[1] + SONG[len(path):]
            put = lambda of, old: led_from(of, to, old, new, at)
            home, lists = "1:" * at, {}
            for of, text in {"/Music/Favorites.m3u8": "\n{" + home + SONG + "}\n/Music/Other/a.mp3\n{Album/01 One.mp3}", "/Music/Album 2/up.m3u": "#EXTM3U\r\n{../Album/01 One.mp3}\r\nx.mp3\r\n",
                             "/Music/b.pls": "[playlist]\nTitle1=01 One.mp3\nFile1={Album/01 One.mp3}\nFile2=/Music/Other/01 One.mp3\n",
                             "/Music/Album 2/win.m3u": "{C:\\Users\\me\\Music\\Album\\01 One.mp3}\r\n"}.items():
                lists[of] = [re.sub(r"\{(.*?)\}", lambda m: put(of, m[1]) if which else m[1], text).encode() for which in (0, 1)]
            web = put("/Music/web.m3u", "Album")
            lists["/Music/web.m3u"] = [b"Album/01%20One.mp3\n", quote(web, safe="/.-").encode() + b"\n"]
            fill(r.v[at], {"/Music/Album 2": None, "/Music/Other/01 One.mp3": b"x" * 700, **{p: a for p, (a, _) in lists.items()}})
            r.v[at].remains()
            files = r.files()
            want = [dict(f) for f in files]
            want[at].update({p: b for p, (_, b) in lists.items()})
            r.go(TO_FILES + Pilot(*files).do("move", at, path, to, folder) + "wait:1500")
            r.check(F.expected(want, "move", at, path, to, folder))
            n += len(lists)
    return f"{n} lists"


SONGS = {"/Lists/Songs/a.mp3": b"a" * 900, "/Lists/Songs/b c.mp3": b"b" * 900, "/Lists/100%/d.mp3": b"d" * 900, "/Lists/here.mp3": b"h" * 900, "/Music/Album/01 One.mp3": b"1" * 900,
         "/To/Deep/#1.mp3": b"#" * 900, "/To/Deep/File 2.mp3": b"2" * 900, "/Music/found.mp3": b"f" * 900, "/Music/near.mp3": b"n" * 900, "/To/near.mp3": b"N" * 900, "/Lists/z \u00c4 \u6f22.mp3": b"u" * 900}
# What a list has, and the song that this leads to; None = it stays as it is, wherever the list goes on the same storage
ENTRIES = [("Songs/a.mp3", "/Lists/Songs/a.mp3"), ("Songs\\b c.mp3", "/Lists/Songs/b c.mp3"), ("./here.mp3", "/Lists/here.mp3"), ("100%/d.mp3", "/Lists/100%/d.mp3"), ("../Music/Album/01 One.mp3", "/Music/Album/01 One.mp3"),
           ("C:\\Users\\me\\Songs\\a.mp3", "/Lists/Songs/a.mp3"), ("../To/Deep/#1.mp3", "/To/Deep/#1.mp3"), ("../To/Deep/File 2.mp3", "/To/Deep/File 2.mp3"), ("../To/near.mp3", "/To/near.mp3"), ("z \u00c4 \u6f22.mp3", "/Lists/z \u00c4 \u6f22.mp3"), ("near.mp3", "/Music/near.mp3"),
           ("/Music/Album/01 One.mp3", None), ("Album/01 One.mp3", None), ("found.mp3", None), ("nowhere.mp3", None), ("C:\\nowhere\\near you.mp3", None)]


def seen_from(path, at, folder, to):
    """A song in one storage as a list has it in this folder of the same one or the other"""
    so = os.path.relpath(path, folder) if at == to else "1:" * at + path
    return "./" + so if so.startswith(("#", "File")) else so


@check("a list that moves")
def list_goes(d):
    """It keeps its songs, seen from its new folder, or in the other storage with their whole paths. What it found without its folder, and what leads nowhere, stays"""
    n = 0
    for at, kind in (CARD, "fat16"), (CARD, "exfat"), (OWN, "own"):
        r = Run(d, kind if at == CARD else "fat32", "own")
        home = "1:" * at
        folders = {x: None for f in SONGS for x in (F.up(F.up(f)), F.up(f)) if x != "/"}
        # found through a folder for music: on the other storage that one comes first, so it gets its whole path as well
        through = {"/Music/Album/01 One.mp3": "/Music/Album/01 One.mp3", "Album/01 One.mp3": "/Music/Album/01 One.mp3", "found.mp3": "/Music/found.mp3"}

        def lines(folder, to):
            out = []
            for e, song in ENTRIES:
                if folder == "/Lists":
                    out.append(e)
                elif song is None and to != at and e in through and not (e[0] == "/" and at == CARD):
                    out.append(home + through[e])
                elif song is None or to == at and (os.path.normpath(f"{folder}/{e}") == song or song == "/Music/near.mp3" and folder != "/To"):
                    out.append(e)
                else:
                    out.append(seen_from(song, at, folder, to))
            return out
        forms = {
            "all.m3u8": lambda x: "#EXTM3U\n".encode() + "".join(f"#EXTINF:1,Songs/a.mp3\n{e}\n" for e in x).encode(),
            "marked.m3u": lambda x: "\ufeff".encode() + "\r\n".join(x).encode(),
            "wide.m3u": lambda x: utf16("\r\n".join(x)),
            "wide too.m3u": lambda x: utf16("\n".join(["#EXTM3U", *x, ""]), True),
            "a.pls": lambda x: ("[playlist]\n" + "".join(f"File{i}={e}\nTitle{i}=Songs/a.mp3\n" for i, e in enumerate(x, 1))).encode(),
        }
        fill(r.v[at], {**folders, **SONGS, **{f"/Lists/{name}": form(lines("/Lists", at)) for name, form in forms.items()}})
        if r.v[1 - at]:
            fill(r.v[1 - at], {"/To": None, "/Music": None})
        files, keep = r.files(), r.keep()
        for (name, form), goes in [(x, g) for x in forms.items() for g in ((at, "/To"), (at, "/To/Deep"), (at, "/"), (1 - at, "/To"))]:
            to, folder = goes
            r.back(keep)
            job = "move", at, f"/Lists/{name}", to, folder
            want = F.expected(files, *job)
            want[to][folder.rstrip("/") + "/" + name] = form(lines(folder, to))
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(want)
            n += 1
    return f"{n} moves"


@check("a list with codes that moves")
def coded_list_goes(d):
    """Like web addresses: the codes stay codes, and a "%" in the way there becomes one, too"""
    r = Run(d, "fat32")
    fill(r.v[CARD], {"/100%": None, "/100%/x y.mp3": b"x", "/100%/z.mp3": b"z", "/To": None, "/Plain": None, "/Plain/x y.mp3": b"x",
                     "/100%/web.m3u": b"#EXTM3U\nx%20y.mp3\nz.mp3\n", "/100%/plain.m3u": b"x y.mp3\nz.mp3\n", "/Plain/web.m3u": b"x%20y.mp3\n"})
    files, keep = r.files(), r.keep()
    for path, text in ("/100%/web.m3u", b"#EXTM3U\n../100%25/x%20y.mp3\n../100%25/z.mp3\n"), ("/100%/plain.m3u", b"../100%/x y.mp3\n../100%/z.mp3\n"), ("/Plain/web.m3u", b"../Plain/x%20y.mp3\n"):
        r.back(keep)
        job = "move", CARD, path, CARD, "/To"
        want = F.expected(files, *job)
        want[CARD]["/To/" + path.rsplit("/", 1)[1]] = text
        r.go(TO_FILES + Pilot(*files).do(*job))
        r.check(want)


@check("a slash among the codes")
def coded_slash(d):
    """Hardly any program writes "A%2Fx.mp3", but the player finds the song, so its entry follows, too: a new name, a move, and the list itself"""
    r = Run(d, "fat32", "own")
    fill(r.v[CARD], {"/Music": None, "/Music/A": None, "/Music/A/x y.mp3": b"x", "/Music/web.m3u": b"A%2Fx%20y.mp3\nhttp://host/A%2Fother.mp3\n", "/To": None})
    fill(r.v[OWN], {"/To": None})
    files, keep = r.files(), r.keep()
    for job, now in ((("name", CARD, "/Music/A", "New"), "New/x%20y.mp3"), (("name", CARD, "/Music/A/x y.mp3", "z"), "A/z.mp3"), (("move", CARD, "/Music/A", CARD, "/To"), "../To/A/x%20y.mp3"),
                     (("move", CARD, "/Music/A", OWN, "/To"), "1%3A/To/A/x%20y.mp3"), (("move", CARD, "/Music/web.m3u", CARD, "/To"), "../Music/A/x%20y.mp3")):
        r.back(keep)
        what, at, path, *there = job
        whole = there[0] + ".mp3" * path.endswith("mp3") if what == "name" else 0
        want = renamed(files, at, path, whole) if whole else F.expected(files, *job)
        want[CARD]["/To/web.m3u" if path.endswith("m3u") else "/Music/web.m3u"] = f"{now}\nhttp://host/A%2Fother.mp3\n".encode()
        r.go(TO_FILES + (Pilot(*files).new_name(at, path, there[0]) if whole else Pilot(*files).do(*job)))
        r.check(want)


@check("a folder that moves with a list")
def list_goes_along(d):
    """..and with its songs: nothing in it changes, and it is not even written. Only what leads out of the folder is another way now, or the whole path of what is in it.
    In the folders for music are others that are called like them: nobody takes one of those instead"""
    for at, kind in (CARD, "fat16"), (CARD, "exfat"), (OWN, "own"):
        r = Run(d, kind if at == CARD else "fat32", "own")
        home = "1:" * at
        inside = b"#EXTM3U\na.mp3\nSub/b.mp3\nSub\\b.mp3\n../Mix/a.mp3\nnowhere.mp3\n"
        out = lambda a, b, c="C:": f"a.mp3\n{a}/Music/x.mp3\n{b}/Mix/Sub/b.mp3\n{home}/Music/x.mp3\n{c}/Mix\\a.mp3\n".encode()
        fill(r.v[at], {"/Mix": None, "/Mix/a.mp3": b"a" * 900, "/Mix/Sub": None, "/Mix/Sub/b.mp3": b"b" * 900, "/Mix/inside.m3u8": inside, "/Mix/Sub/up.m3u": b"../a.mp3\nb.mp3\n", "/Mix/out.m3u": out("..", home),
                       "/Music": None, "/Music/x.mp3": b"x" * 900, "/Music/a.mp3": b"another a", "/b.mp3": b"another b", "/To": None, "/To/Deep": None})
        fill(r.v[1 - at], {"/To": None, "/Music": None, "/Music/b.mp3": b"a third b", "/a.mp3": b"a third a"})
        files, keep = r.files(), r.keep()
        began = {e.path: e.start for e in r.v[at].tree()}
        for to, folder in (at, "/To"), (at, "/To/Deep"), (1 - at, "/To"):
            r.back(keep)
            job = "move", at, "/Mix", to, folder
            want = F.expected(files, *job)
            want[to][f"{folder}/Mix/out.m3u"] = out("../" * folder.count("/") + ".." if to == at else home, "1:" * to + folder, "..")
            r.go(TO_FILES + Pilot(*files).do(*job))
            r.check(want)
            if to == at:
                now = {e.path: e.start for e in fat.Volume(r.v[at].card).tree()}
                for name in "inside.m3u8", "Sub/up.m3u":
                    assert now[f"{folder}/Mix/{name}"] == began[f"/Mix/{name}"], f"{name} was written, though nothing in it has changed"


@check("a list that moves, cut")
def list_goes_cut(d):
    """Whenever the power goes away, it is whole: in its old place, or in the new one as it was or as it is to be"""
    for to in CARD, OWN:
        r, job = Run(d, "fat32", "own"), ("move", CARD, "/Lists/l.m3u", to, "/To")
        song = "../Lists/a.mp3" if to == CARD else "/Lists/a.mp3"
        text, new = (("#EXTM3U\n" + "x.mp3\n" * 200 + f"{s}\n" * 100).encode() for s in ("a.mp3", song))
        fill(r.v[CARD], {"/Lists": None, "/Lists/a.mp3": b"a" * 900, "/Lists/l.m3u": text, "/To": None})
        fill(r.v[OWN], {"/To": None})
        files, seen = r.files(), []
        want = F.expected(files, *job)
        want[to]["/To/l.m3u"] = new
        p = F.replay(r, want, Pilot(*files).do(*job))
        while True:
            took = p.mend()
            r.check()
            have = r.files()
            lists = [(s, f, c) for s in (CARD, OWN) for f, c in have[s].items() if f.endswith(".m3u")]
            assert lists in ([(CARD, "/Lists/l.m3u", text)], [(CARD, "/Lists/l.m3u", text), (OWN, "/To/l.m3u", text)], [(to, "/To/l.m3u", text)], [(to, "/To/l.m3u", new)]), f"cut after write {p.at} of {len(p.writes)}: {[(s, f, len(c)) for s, f, c in lists]}"
            seen += [x for x in ["old", "moved", "new"][lists[0][1] != "/Lists/l.m3u":][lists[0][2] == new:][:1] if x not in seen]
            p.back(took)
            if p.at == len(p.writes):
                break
            p.on()
        assert seen == ["old", "moved", "new"], seen


@check("the list that plays moves")
def playing_list_goes(d):
    """The song goes on, and the next one is that of the list, which lies in another folder by then"""
    for to in "/To", "/":
        r = Run(d, lambda p: F.make(p, "exfat", 64, 4096), None)
        fill(r.v[CARD], {"/Lists": None, "/Lists/A": None, "/To": None, **{f"/Lists/A/{n}": c for n, c in tones(60, "1.wav", "2.wav", "3.wav").items()}, "/Lists/A/0.wav": next(iter(tones(50, "0.wav").values())),
                         "/Lists/l.m3u": b"A/3.wav\nA/1.wav\nA/2.wav\n"})
        files, job = r.files(), ("move", CARD, "/Lists/l.m3u", CARD, to)
        r.go(F.calmly(TO_FILES + Pilot(*files).into(CARD, job[2]) + "play,wait:2500,expect:screen=100,state," + "back,wait:800," * 3 + "expect:text=Files$," + Pilot(*files).do(*job)
                      + "state,playflag:900,wait:1800,expect:screen=100,next,wait:2500,state,next,wait:2500,state,gaps:0"))
        want = F.expected(files, *job)
        want[CARD][to.rstrip("/") + "/l.m3u"] = (b"../" * (to != "/") + b"Lists/A/%d.wav\n") * 3 % (3, 1, 2)
        r.check(want)
        said = re.findall(r"(\d+) of (\d+) s, card \w+, (\w+)", r.out)
        assert [x[1:] for x in said] == [(n, "playing") for n in ("62", "62", "60", "61")], said


@check("it has moved when it says so")
def said_last(d):
    """Whoever reads that it is done may switch off in that moment: the lists and the alarms follow before. If an alarm comes then, it is said once more"""
    for to in CARD, OWN:
        r = Run(d, "fat32", "own")
        fill(r.v[CARD], {"/Music": None, "/Music/A": None, "/Music/A/1.mp3": b"m" * 3000, "/Music/all.m3u8": b"/Music/A/1.mp3\n", "/To": None})
        fill(r.v[OWN], {"/Music": None, "/Music/own.m3u8": b"/Music/A/1.mp3\n", "/To": None, "/A02OS.ALM": alm(wake("6:15", EVERY, song=1), songs=[("/Music/A", "1.mp3")])})
        files, job, new = r.files(), ("move", CARD, "/Music/A", to, "/To"), "1:" * to + "/To/A"
        want = F.expected(files, *job)
        want[CARD]["/Music/all.m3u8"] = want[OWN]["/Music/own.m3u8"] = f"{new}/1.mp3\n".encode()
        keep = r.keep()
        for more in "", "wait:500," + F.RINGS + F.SILENT + "until:text=all.m3u8$":
            r.back(keep)
            r.go(TO_FILES + F.before(Pilot(*files).do(*job)) + "until:text=Moved$," + more)
            r.check(want)
            assert fat.Volume(r.v[OWN].card).files()["/A02OS.ALM"][512:] == alm(songs=[(new, "1.mp3")])[512:], "the alarm does not know it yet"


@check("lists after a move that was cut short")
def lists_cut(d):
    """..by Back at any moment: each entry leads to the same song as before, wherever that is by then. This holds for two lists in the folder itself as well, one of
    which goes before the songs and one after them; what has come to the new place has all its songs there, and stays as it was. If the card is pulled out instead,
    its songs cannot be seen, and nobody takes that for gone: no list changes, though some of them are in the new place already"""
    r = Run(d, "fat32", "own")
    songs = {f"/Music/A/{i}.mp3": bytes([i]) * 9000 for i in range(1, 31)}
    first, last, inside = "/Music/A/0.m3u", "/Music/A/z.m3u", b"3.mp3\n8.mp3\n30.mp3\n"
    lists = [(s, p) for s in (CARD, OWN) for p in ("/Music/all.m3u8", "/Music/some.m3u")] + [(CARD, first), (CARD, last)]
    fill(r.v[CARD], {"/Music": None, "/Music/8.mp3": b"another one", "/Music/A": None, first: inside, **songs, last: inside, "/Music/some.m3u": b"A/3.mp3\r\nA/8.mp3\r\n", "/Music/all.m3u8": "".join(p + "\n" for p in songs).encode()})
    left = lambda of: of_songs([(p[9:], 9000, of(p), i * 60, i % 7) for i, p in enumerate(songs)])
    fill(r.v[OWN], {"/Music": None, "/To": None, "/Music/some.m3u": b"/Music/A/8.mp3\n/Music/A/1.mp3\n", "/Music/all.m3u8": "".join(p + "\n" for p in songs).encode(), "/A02OS.PLC": left(lambda p: CARD)})
    files, keep, job = r.files(), r.keep(), ("move", CARD, "/Music/A", OWN, "/To")
    steps, slow, seen = F.before(Pilot(*files).do(*job)), {"WRITE": 4000, "FLASHWRITE": 4000}, set()
    begin = steps.rindex("play,")
    for how, says in ("back,", "Stopped$"), ("cardout,", "Not finished$"):
        for ms in range(150, 60000, 450):
            r.back(keep)
            if r.go(TO_FILES + steps[:begin] + f"{steps[begin:]}wait:{ms},{how}until:text={says},wait:300,play,wait:2500,expect:screen=12", ok=False, **slow):
                assert "text=" + says in r.out, r.out[-900:]
                break
            have = r.files()
            seen.add((how, len(songs.keys() - have[CARD].keys()) if how == "back," else len(have[OWN])))
            places = fat.Volume(r.v[OWN].card).files()["/A02OS.PLC"]
            assert places == left(lambda p: OWN if how == "back," and p not in have[CARD] else CARD), f"{ms}, {how} a long recording does not go on where it was left"
            for p in first, last:
                assert have[OWN].get(p.replace("/Music", "/To"), inside) == inside, f"{ms}, {how} {p} has changed in its new place"
            for s, p in lists:
                if p in (first, last) and p not in have[s]:
                    continue
                if how == "cardout,":
                    assert have[s][p] == files[s][p], f"{ms}: {p} has changed without the card"
                    continue
                was, now = (v[s][p].decode().split() for v in (files, have))
                assert len(was) == len(now), f"{ms}: {p} has lost something"
                for a, b in zip(was, now):
                    path = a if a[0] == "/" else f"{F.up(p)}/{a}"
                    at = (OWN, b[2:]) if b[:2] == "1:" else (CARD, b if b[0] == "/" else f"{F.up(p)}/{b}")
                    assert have[at[0]].get(at[1]) == songs[path], f"{ms}: {a} of {p} became {b}, and that is another one"
                    assert a == b or path not in have[CARD], f"{ms}: {a} of {p} became {b}, though it is still there"
    some, there = (sorted(n for how, n in seen if how == h) for h in ("back,", "cardout,"))
    assert len(some) > 3 < len(there), f"not stopped while they go: {seen}"
    return f"{some[1:]} had gone, and the card was pulled out {len(there)} times"


@check("a move that has moved nothing")
def not_begun(d):
    """Stopped while the songs are copied: all of them are where they were, and Files is there again at once, though there are many folders to look for lists in"""
    r = Run(d, "fat32", "own")
    fill(r.v[CARD], {"/Music": None, "/Music/A": None, **{f"/Music/A/{i}.mp3": b"m" * 30000 for i in range(9)}, **{f"/Music/F{i}": None for i in range(300)}, "/Music/all.m3u8": b"/Music/A/1.mp3\n"})
    fill(r.v[OWN], {"/To": None})
    files, keep = r.files(), r.keep()
    steps = F.before(Pilot(*files).do("move", CARD, "/Music/A", OWN, "/To"))
    for ms in 300, 900:
        r.back(keep)
        r.go(TO_FILES + steps + f"wait:{ms},back,until:text=Nothing is lost,wait:300,play,wait:2000,expect:screen=12,expect:text=Music$,expect:notext=One moment", SECTOR=3000, FLASHWRITE=30000)
        r.check(note=False)
        assert r.files([CARD]) == files[:1]


@check("music while the lists follow a move")
def music_goes_on(d):
    """From the same card, with many folders to look through and a dozen lists to write: no gap in the song, and the page says that it takes a moment"""
    r = F.with_music(d, "mp3", CARD)
    fill(r.v[CARD], {"/Z": None, "/Music/Abba": None, "/Music/Abba/x.mp3": b"m" * 9000, **{f"/Z/F{i}": None for i in range(400)}, **{f"/Z/{i}.m3u8": b"/Music/Abba/x.mp3\n" * 20 for i in range(12)}})
    files, keep, job = r.files(), r.keep(), ("move", CARD, "/Music/Abba", CARD, "/To")
    want = F.expected(files, *job)
    want[CARD].update({f"/Z/{i}.m3u8": b"/To/Abba/x.mp3\n" * 20 for i in range(12)})
    for slow in {}, {"SECTOR": 1500, "WRITE": 3000}:
        r.back(keep)
        r.go(TO_FILES + Pilot(*files).into(CARD, "/Music/song.mp3") + "play,wait:1500,expect:screen=100," + "back,wait:600," * 3 + "expect:text=Files$," + F.before(Pilot(*files).do(*job))
             + "until:text=One moment$,until:text=Moved$,expect:playing=1,wait:3000,expect:playing=1,gaps:0", **slow)
        r.check(want)


@check("names like a line of a list")
def like_a_line(d):
    """What begins like a remark, or like an entry of the other kind of list, is still an entry"""
    for new in "#one", "File1=one", "Files = more":
        r = start(d, "fat32")
        fill(r.v[CARD], {"/Music/Album/here.m3u": b"x.mp3\n01 One.mp3\n", "/Music/Album/c.pls": b"File1=01 One.mp3\n", "/Music/top.m3u": b"Album/01 One.mp3"})
        files = r.files()
        want = [f and dict(f) for f in files]
        want[CARD].update({"/Music/Album/here.m3u": f"x.mp3\n./{new}.mp3\n".encode(), "/Music/Album/c.pls": f"File1=./{new}.mp3\n".encode(), "/Music/top.m3u": f"Album/{new}.mp3".encode()})
        r.go(TO_FILES + Pilot(*files).new_name(CARD, SONG, new))
        r.check(renamed(want, CARD, SONG, new + ".mp3"))
    return "3 names"


for kind in ("fat12", "fat16", "fat32", "exfat", "own"):
    @check(f"cut, lists, {kind}")
    def cut_lists(d, kind=kind):
        """The name comes first, then one list after the other: each is whole at any time, the old one or the new one"""
        at = OWN if kind == "own" else CARD
        r = Run(d, None if at == OWN else kind, None if at == CARD else "own")
        many = "".join(f"/Music/{i} is another one.mp3\n" for i in range(60 if kind == "fat12" else 100))
        lists = {"/Music/A/a.m3u": "1.mp3\n", "/Music/b.pls": "[playlist]\nFile1=A/1.mp3\n", "/Music/long.m3u8": many + "/Music/A/1.mp3\n" + many}
        fill(r.v[at], {"/Music": None, "/Music/A": None, "/Music/A/1.mp3": b"1" * 3000, "/Music/A/1.lrc": b"[00:01]La", **{p: b.encode() for p, b in lists.items()}})
        r.v[at].remains()
        files = r.files()
        want = renamed(files, at, "/Music/A/1.mp3", "A longer name.mp3")
        want[at]["/Music/A/A longer name.lrc"] = want[at].pop("/Music/A/1.lrc")
        want[at].update({p: b.replace("/Music/A/1.mp3", "/Music/A/A longer name.mp3").replace("1.mp3\n" if p != "/Music/long.m3u8" else "\0", "A longer name.mp3\n").encode() for p, b in lists.items()})
        return F.cut(r, files, want, ("name", at, "/Music/A/1.mp3", at), Pilot(*files).new_name(at, "/Music/A/1.mp3", "A longer name", "wait:4000,expect:screen=12,"), seed=SEED)


for kind in ("fat16", "exfat", "own"):
    @check(f"cut, a move and what follows, {kind}")
    def cut_move(d, kind=kind):
        """The song goes first, then the alarm, then one list after the other. Whenever the power goes away, each of them is whole, the old one or the new one"""
        at = OWN if kind == "own" else CARD
        r = Run(d, None if at == OWN else kind, None if at == CARD else "own")
        home, ring = "1:" * at, "/A02OS.ALM"
        lists = {"/Music/a.m3u8": f"{home}/Music/A/1.mp3\n", "/Music/b.pls": "[playlist]\nFile1=A/1.mp3\n"}
        fill(r.v[at], {"/Music": None, "/Music/A": None, "/Music/A/1.mp3": b"1" * 3000, "/To": None, **{p: b.encode() for p, b in lists.items()},
                       ring: (before := alm(wake("6:15", EVERY, song=1), songs=[(home + "/Music/A", "1.mp3")]))})
        r.v[at].remains()
        files, job = r.files(), ("move", at, "/Music/A/1.mp3", at, "/To")
        want, seen = F.expected(files, *job), set()
        want[at].update({"/Music/a.m3u8": f"{home}/To/1.mp3\n".encode(), "/Music/b.pls": b"[playlist]\nFile1=../To/1.mp3\n"})
        after, check_all = alm(wake("6:15", EVERY, song=1), songs=[(home + "/To", "1.mp3")]), r.check

        def look(*args, **how):
            check_all(*args, **how)
            there = fat.Volume(r.v[at].card).files()
            assert there[ring][512:] in (before[512:], after[512:]), "the song of the alarm is neither the old one nor the new one"
            assert there[ring][512:] == before[512:] or "/To/1.mp3" in there, "the alarm was first"
            seen.add(there[ring][512:] == after[512:])
        r.check = look
        text = F.cut(r, files, want, ("name", at, "/Music/A/1.mp3", at), F.before(Pilot(*files).do(*job)) + "until:text=Moved$", seed=SEED)
        assert seen == {False, True}, seen
        return text


@check("a percent sign in it")
def percent(d):
    """In a list "%41" may stand for an A, as in web addresses, and it may be part of a name. Whatever the new one has in it, each entry leads to the same song as before, although there is another one of
    the same name beside the list, and wherever the name would lead if it was taken for codes. Lists with such codes get the new name in them, all others as it is"""
    n = 0
    for new in "%413,pp 61102", "100%25", "%2F", "50%", "%41", "a%20b", "a%2520b", "%25", "%c3%84", "%4", "%%41 B":
        for drive in "", "1:":
            for old, name in ("Old", "/& more.wav"), ("Old.wav", ""):  # a folder, and a song
                music, ending = f"{drive}/Music", old[3:]
                was, now = f"{music}/icVt/{old}{name}", f"{music}/icVt/{new}{ending}{name}"
                files = [was, f"{music}/& more.wav", f"{music}/icVt/& more.wav", f"{music}/icVt/other.wav", f"{music}/{new}.wav"]
                for x in new, unquote(new), unquote(unquote(new)):  # it would lead there
                    files += [re.sub("/+", "/", f"{at}/{x}{end}") for at in (music, f"{music}/icVt") for end in ("/& more.wav", ".wav")]
                there = {f.lower(): f for f in files if f.lower() != now.lower() and "/." not in f}
                files, taken = list(there.values()), {*there, now.lower()}
                plain = {"plain.m3u8": "{}", "whole.m3u": music + "/{}", "from Windows.m3u": "C:\\Users\\me\\Music\\{}", "a.pls": "File1={}"}
                web = {"web.m3u8": "{}", "address.m3u": "file:///home/me/Music/{}"}
                lists, want, about = {}, {}, {}
                for x, way in {**plain, **web}.items():
                    def written(f, text=way, coded=x in web):
                        f = f.removeprefix(music + "/")
                        return text.format(quote(f) if coded else f.replace("/", "\\") if "\\" in text else f) + "\n"
                    # a file that is called just as the address of another one is there instead of it
                    about[x] = [f for f in files if x in plain or quote(f, safe="/:") == f or quote(f, safe="/:").lower() not in taken]
                    lists[f"/Music/{x}"] = "".join(map(written, about[x])).encode()
                    want[f"/Music/{x}"] = "".join(written(now if f == was else f) for f in about[x]).encode()
                L.D.here.folder = Path(d)
                every = {**{f.removeprefix(drive): b"x" for f in files}, **lists}
                c = L.card(Path(d) / "card.img", {"/x.txt": b"x"} if drive else every)
                b = L.own(Path(d) / "own.img", every if drive else {"/x.txt": b"x"})
                before = L.bulk(c, b, music)
                p = subprocess.run([str(F.SIM), str(c), "name", f"{music}/icVt/{old}", new + ending], capture_output=True, text=True, env={**L.ENV, "BUILTIN": str(b), "BUILTIN_WRITE": "0"})
                assert not p.returncode and p.stdout == new + ending + "\n", p.stdout + p.stderr
                after, on_it = L.bulk(c, b, music), fat.Volume(fat.opened(str(b if drive else c))).files()
                for x, fs in about.items():
                    for f, x0, x1 in zip(fs, before[x], after[x], strict=True):
                        assert x0.lower() == f.lower(), f"{x} in {music}: {f} leads to {x0} before"
                        assert x1.lower() == (now if f == was else f).lower(), f"{old} is {new}{ending} now; {x} in {music}: {f} has become {x1}"
                        n += 1
                    assert on_it[f"/Music/{x}"] == want[f"/Music/{x}"], (x, on_it[f"/Music/{x}"], want[f"/Music/{x}"])
    return f"{n} entries"


def at_random(seed):
    """Any library and any lists: afterwards each entry leads to the same song as before"""
    r, n, moved = random.Random(seed), 0, 0
    files = L.library(r)
    songs, folders = list(files), ["/Lists", "/Music", "1:/Music", "1:/Lists", *r.sample(sorted({F.up(f) for f in files} - {"/", "1:"}), 3)]
    while True:
        old = r.choice(songs)
        for _ in range(r.choice([0, 0, 1, 1, 2])):
            old = F.up(old)
        if old not in ("/", "1:", "/Music", "1:/Music"):
            break
    ending = "." + old.rsplit(".", 1)[1] if old in files else ""
    new = r.choice(["", "", "#", "%41", "100% ", "File1="]) + L.word(r, L.LETTERS + r.choice(["", L.ODD * 2, L.FAR * 2]), 30) + f" {seed}" + ending
    near = [f for f in songs if f.startswith(old)]
    lists = {}
    for i in range(40):
        name = f"{r.choice(folders)}/{i:03}.{r.choice(['m3u', 'm3u8', 'M3U', 'pls'])}"
        lists[name] = L.as_file(r, [L.entry(r, r.choice(r.choice([songs, near])), name) for _ in range(r.choice([1, 3, 10, 30]))], name.endswith("pls"))
    both = {**files, **lists}
    with tempfile.TemporaryDirectory() as d:
        L.D.here.folder = Path(d)
        c = L.card(Path(d) / "card.img", {f: b for f, b in both.items() if f[1] != ":"})
        b = L.own(Path(d) / "own.img", {f[2:]: b for f, b in both.items() if f[1] == ":"})
        at = sorted({F.up(f) for f in lists})
        was = [L.bulk(c, b, f) for f in at]
        p = subprocess.run([str(F.SIM), str(c), "name", old, new], capture_output=True, text=True, env={**L.ENV, "BUILTIN": str(b), "BUILTIN_WRITE": "0"})
        assert not p.returncode and p.stdout == new + "\n", p.stdout + p.stderr
        for img, kind in (c, "FAT32"), (b, "FAT32"):
            v = fat.Volume(fat.opened(str(img)))
            assert not v.check() and v.kind == kind, v.check()
        path = lambda x: re.sub("/+", "/", x)
        for f, w in zip(at, was):
            f = F.up(old).rstrip("/") + "/" + new + f[len(old):] if (f + "/").lower().startswith(old.lower() + "/") else f
            have = L.bulk(c, b, f)
            for name, songs_ in w.items():
                if not name.lower().endswith((".m3u", ".m3u8", ".pls")):
                    continue
                for i, (x, y) in enumerate(zip(songs_, have[name], strict=True)):
                    if x.startswith("- "):
                        assert x == y, f"{f}/{name}, entry {i}: {x} is {y} now"
                        continue
                    want, n = path(x), n + 1
                    if (want + "/").lower().startswith(old.lower() + "/"):
                        want, moved = F.up(old).rstrip("/") + "/" + new + want[len(old):], moved + 1
                    assert path(y).lower() == want.lower(), f"{old} is {new} now; {f}/{name}, entry {i}: {x} has become {y} instead of {want}"
    return n, moved


def moved_at_random(seed):
    """..and so after a move, of a song, of a folder, or of the list itself, in one storage or to the other. Only where a list stays and had another song of
    that name, or none, may the one that has come be nearer now."""
    r, n, other = random.Random(seed), 0, 0
    files = L.library(r)
    folders = sorted({x for f in files for x in (F.up(f), F.up(F.up(f)))} - {"/", "1:"})
    lists = {}
    for i in range(40):
        name = f"{r.choice(['/Lists', '1:/Lists', '/Music', *r.sample(folders, min(len(folders), 6))])}/{i:03}.{r.choice(['m3u', 'm3u8', 'M3U', 'pls'])}"
        near = [f for f in files if f.startswith(F.up(name))] or list(files)
        lists[name] = L.as_file(r, [L.entry(r, r.choice(r.choice([list(files), near])), name) for _ in range(r.choice([1, 3, 10, 30]))], name.endswith("pls"))
    both = {**files, **lists}
    while True:
        old, to = r.choice([r.choice(list(lists)), F.up(r.choice(list(lists))), r.choice(folders), r.choice(list(files))]), r.choice([*folders, "/", "1:/"])
        new = to.rstrip("/") + "/" + old.rsplit("/", 1)[1]
        inside = lambda f, top: (f + "/").lower().startswith(top.lower().rstrip("/") + "/")
        if old not in ("/Music", "1:/Music") and not inside(to, old) and F.up(old).rstrip("/").lower() != to.rstrip("/").lower() and not any(inside(f, new) for f in both):
            break
    goes = lambda f: new + f[len(old):] if inside(f, old) else f
    with tempfile.TemporaryDirectory() as d:
        L.D.here.folder = Path(d)
        c = L.card(Path(d) / "card.img", {f: b for f, b in both.items() if f[1] != ":"})
        b = L.own(Path(d) / "own.img", {f[2:]: b for f, b in both.items() if f[1] == ":"})
        was = {f"{at}/{name}": found for at in sorted({F.up(f) for f in lists}) for name, found in L.bulk(c, b, at).items() if f"{at}/{name}" in lists}
        p = subprocess.run([str(F.SIM), str(c), "move", old, to], capture_output=True, text=True, env={**L.ENV, "BUILTIN": str(b), "BUILTIN_WRITE": "0"})
        assert not p.returncode and p.stdout == old.rsplit("/", 1)[1] + "\n", p.stdout + p.stderr
        for img in c, b:
            v = fat.Volume(fat.opened(str(img)))
            assert not v.check() and not [f for f in v.files() if f.endswith(".NEW")], v.check()
        path = lambda x: re.sub("/+", "/", x)
        have = {path(f"{at}/{name}"): found for at in sorted({F.up(goes(f)) for f in lists}) for name, found in L.bulk(c, b, at).items()}
        assert was.keys() == lists.keys()
        for f, songs in was.items():
            for i, (x, y) in enumerate(zip(songs, have[goes(f)], strict=True)):
                want = x if x.startswith("- ") else goes(path(x))
                nearer = not y.startswith("- ") and (inside(path(y), new) if goes(f) == f else x.startswith("- "))
                assert y == want or nearer or not want.startswith("- ") and path(y).lower() == want.lower(), f"{old} is in {to} now; {f}, entry {i}: {x} has become {y} instead of {want}"
                n, other = n + 1, other + (want.lower() != path(y).lower())
    return n, other


for k in range(4):
    @check(f"lists at random after a move, {k}")
    def random_moves(d, k=k):
        got = [moved_at_random(seed) for seed in range(SEED * 1000 + k * 100, SEED * 1000 + k * 100 + (25 if F.FULL else 4))]
        return f"{sum(n for n, _ in got)} entries, {sum(m for _, m in got)} of them find another one nearer now"


for k in range(4):
    @check(f"lists at random, {k}")
    def random_lists(d, k=k):
        got = [at_random(seed) for seed in range(SEED * 1000 + k * 100, SEED * 1000 + k * 100 + (25 if F.FULL else 3))]
        return f"{sum(n for n, _ in got)} entries, {sum(m for _, m in got)} of them have changed"


# ---- the song that plays

def tones(secs, *names, hz=8000):
    """songs of different lengths, so that the state tells which one it is"""
    out = {}
    for i, name in enumerate(names):
        n = (secs + i) * hz * 2
        out[name] = b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, hz, 2 * hz, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)
    return out


def now(r):
    """The second it is at, of how many, and whether it plays"""
    m = re.findall(r"(\d+) of (\d+) s, card \w+, (\w+)", r.out)
    return int(m[-1][0]), int(m[-1][1]), m[-1][2] == "playing"


START = "wait:3500,play,wait:800,play,wait:800,play,wait:1500,expect:screen=100," + "back,wait:800," * 3 + "expect:screen=0,"  # the first song of the first album


@check("the song that plays")
def song(d):
    """It goes on without a gap under its new name, and so does the album; after the next start it is there again"""
    n = 0
    for at, kind in (CARD, "exfat"), (CARD, "fat32"), (OWN, "own"):
        r = Run(d, lambda p: F.make(p, kind, 64, 4096 if kind == "exfat" else 512), None) if at == CARD else Run(d, None, lambda p: F.make(p, "fat32", 128, 1024, 1024, 0))
        fill(r.v[at], {"/Music": None, "/Music/Album": None, **tones(300, "/Music/Album/One.wav", "/Music/Album/Two.wav", "/Music/Album/Zoo.wav"), "/Music/list.m3u": b"Album/One.wav\nAlbum/Two.wav\n"})
        files, keep = r.files(), r.keep()
        for path, new, whole, then in (("/Music/Album/One.wav", "Lion", "Lion.wav", "Two"), ("/Music/Album/One.wav", "Zebra", "Zebra.wav", "Zoo"), ("/Music/Album", "Summer", "Summer", "Two"),
                                       ("/Music/Album/One.wav", "one", "one.wav", "Two")):
            r.back(keep)
            kept = Path(d) / "kept"
            kept.unlink(missing_ok=True)
            go = F.calmly(START + F.GO_ON + Pilot(*files).new_name(at, path, new)) + "gaps:0,"
            name = whole.removesuffix(".wav") if path.endswith("wav") else "One"
            r.go(go + f"state,playflag:900,wait:1800,expect:screen=100,expect:text={name}$,wait:4000,state,next,wait:2000,expect:text={then}$,state,prev,wait:2000,expect:text={name}$,"
                 + "voldn,volup,wait:200,power,wait:900,play,wait:3000", KEPT=kept)
            said = re.findall(r"(\d+) of (\d+) s, card \w+, (\w+)", r.out)
            assert [x[1:] for x in said] == [("300", "playing"), ("300", "playing"), ("301" if then == "Two" else "302", "playing")] and int(said[1][0]) - int(said[0][0]) > 5, said
            want = renamed(files, at, path, whole)
            text = "Album/One.wav" if path.endswith("wav") else "Album"
            want[at]["/Music/list.m3u"] = b"Album/One.wav\nAlbum/Two.wav\n".replace(text.encode(), (F.up(text).lstrip("/") + "/" + whole if "/" in text else whole).encode())
            r.check(want)
            r.go(f"wait:4500,expect:text={name}$,play,wait:1500,expect:screen=100,expect:text={name}$,state", KEPT=kept)  # the next start
            assert now(r)[1:] == (300, True), now(r)
            n += 1
    return f"{n} names"


@check("a percent sign, while it plays")
def percent_plays(d):
    """A song is called "%41" from now on, and beside it lies "A". It goes on, and so does the list that it is from, Favorites or the queue; it has the heart, and A has none; and after the next start it is there"""
    n = 0
    for at in CARD, OWN:
        for how in "Favorites", "the queue":
            r = Run(d, lambda p: F.make(p, "fat32", 64, 512), None) if at == CARD else Run(d, None, lambda p: F.make(p, "fat32", 128, 1024, 1024, 0))
            one, two = (f"{'1:' * at}/Music/Album/{x}.wav" for x in ("One", "Two"))
            fill(r.v[at], {"/Music": None, "/Music/Album": None, **tones(300, "/Music/Album/A.wav", "/Music/Album/One.wav", "/Music/Album/Two.wav"), "/Music/Album/One.lrc": b"[00:01.00]La\n",
                           "/Music/Favorites.m3u8": f"\n{one}\n{two}".encode()})
            files = r.files()
            kept = Path(d) / "kept"
            kept.unlink(missing_ok=True)
            begin = "wait:3500,play,wait:800," + ("down,wait:200,play,wait:800,play,wait:1500,expect:screen=100," + "back,wait:800," * 3 if how == "Favorites" else f"queue:0={one}|{two},wait:1500,back,wait:800,back,wait:800,")
            heart = L.AT_HEART + "expect:text={}$,back,wait:400,"
            r.go(F.calmly(begin + "expect:screen=0," + F.GO_ON + Pilot(*files).new_name(at, "/Music/Album/One.wav", "%41")) + "gaps:0,playflag:900,wait:1800,expect:screen=100,expect:text=%41$,state," + heart.format("Yes")
                 + "next,wait:2000,expect:text=Two$,state,prev,wait:2000,expect:text=%41$,state,voldn,volup,wait:200,power,wait:900,play,wait:3000", KEPT=kept)
            assert re.findall(r"of (\d+) s, card \w+, (\w+)", r.out) == [("301", "playing"), ("302", "playing"), ("301", "playing")], r.out[-900:]
            want = renamed(renamed(files, at, "/Music/Album/One.wav", "%41.wav"), at, "/Music/Album/One.lrc", "%41.lrc")
            want[at]["/Music/Favorites.m3u8"] = files[at]["/Music/Favorites.m3u8"].replace(b"One", b"%41")
            if how == "the queue":
                want[at]["/.queue.m3u8"] = r.files()[at].get("/.queue.m3u8")
                assert b"/%41.wav" in want[at]["/.queue.m3u8"] and b"One" not in want[at]["/.queue.m3u8"], want[at]["/.queue.m3u8"]
            r.check(want)
            r.go("wait:4500,expect:text=%41$,play,wait:1500,expect:screen=100,expect:text=%41$,state,next,wait:2000,expect:text=Two$,state,prev,wait:1500", KEPT=kept)
            assert re.findall(r"of (\d+) s, card \w+, (\w+)", r.out) == [("301", "playing"), ("302", "playing")], r.out[-900:]
            if how == "Favorites":  # in the album A is the second one now
                r.go("wait:4500,play,wait:1500,expect:text=%41$,back,wait:800,expect:screen=0,prev,wait:300,prev,wait:300,play,wait:900,m,wait:300,play,wait:900,expect:text=%41$,expect:text=A$,down,wait:300,play,wait:1500,expect:screen=100,expect:text=A$,"
                     + heart.format("No"), KEPT=kept)
            n += 1
    return f"{n} times"


# ---- recordings

TO_RECORDER = "wait:3500,down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,"
A_NAME = "next,wait:300,expect:text=Delete$,down,wait:150,play,wait:400,expect:text=New name$,"  # the second row of its menu


def recorded(d, at, kind):
    """The list has Memo 3, 2 and 1, and below them Zoo and Aunt. Memo 2 and Aunt have marks"""
    r = Run(d, lambda p: F.make(p, kind, 64, 4096 if kind == "exfat" else 512), None) if at == CARD else Run(d, None, lambda p: F.make(p, "fat32", 128, 1024, 1024, 0))
    marks = b"0:00:05 MARK 1\n0:00:09 MARK 2\n"
    fill(r.v[at], {"/REC": None, **tones(200, *(f"/REC/{n}.WAV" for n in ("MEMO0001", "MEMO0002", "MEMO0003", "Aunt", "Zoo"))), "/REC/MEMO0002.MRK": marks, "/REC/Aunt.MRK": marks[:15]})
    return r


@check("recordings")
def recordings(d):
    """In the Recorder's list: the marks go along, the list comes back to that one, and what plays goes on"""
    n = 0
    for at, kind in (CARD, "fat32"), (CARD, "exfat"), (OWN, "own"):
        r = recorded(d, at, kind)
        files, keep = r.files(), r.keep()
        for row, was, shown, new in (2, "MEMO0002", "Memo 2", "Lion"), (5, "Aunt", "Aunt", "The talk of my aunt about her years in the north, one"), (1, "MEMO0003", "Memo 3", "MEMO0009"), (4, "Zoo", "Zoo", "zoo"):
            for plays in 0, 1:
                r.back(keep)
                new = "My aunt" if plays and was == "Aunt" else new  # it would end before all of that is typed
                want = renamed(files, at, f"/REC/{was}.WAV", new + ".WAV")
                if f"/REC/{was}.MRK" in want[at]:
                    want = renamed(want, at, f"/REC/{was}.MRK", new + ".MRK")
                page, name = Letters(), new.replace(",", ";") if new != "MEMO0009" else "Memo 9"
                does = "expect:text=Show$," if plays else "expect:text=Play$,expect:notext=Show,"
                r.go(F.calmly(TO_RECORDER + "down,wait:200," * row + f"expect:text={shown}$," + "play,wait:2000,expect:screen=100,back,wait:800,state," * plays + A_NAME + f"expect:text={was}$," + page.type(new) + page.done()
                              + f"wait:1500,expect:screen=12,expect:text=Recorder$,expect:text={name}," + does + "wait:900," + ("expect:text=2$," if was == "MEMO0002" and not plays else "")
                              + f"next,wait:400,expect:text=New name$,expect:text={name},back,wait:300," + does + "play,wait:2500,expect:screen=100," + f"expect:text={name},state,gaps:0"))
                r.check(want)
                said = re.findall(r"(\d+) of (\d+) s, card \w+, (\w+)", r.out)
                assert {x[1:] for x in said} == {(str(200 + ("MEMO0001", "MEMO0002", "MEMO0003", "Aunt", "Zoo").index(was)), "playing")} and (not plays or int(said[1][0]) > int(said[0][0]) + 3), said
                n += 1
        r.back(keep)  # it was a moment ago, and stays: Back, and without a change
        for steps in "back,", Letters().done():
            r.go(TO_RECORDER + "down,wait:200," * 5 + A_NAME + steps + "wait:900,expect:text=Recorder$,expect:text=Play$,next,wait:300,expect:text=Aunt$,expect:text=New name$,back,wait:300,expect:text=Recorder$,back,wait:300,expect:screen=11")
            r.check(files)
        page = Letters()  # an alarm comes, and what was typed is there again
        r.go(TO_RECORDER + "down,wait:200," * 5 + A_NAME + page.type("Unc") + F.RINGS + F.SILENT + "expect:text=New name$,expect:text=Unc$," + (page := Letters(0)).type("le") + page.done()
             + "wait:1500,expect:text=Recorder$,next,wait:300,expect:text=Uncle$,back,wait:300")
        r.check(renamed(renamed(files, at, "/REC/Aunt.WAV", "Uncle.WAV"), at, "/REC/Aunt.MRK", "Uncle.MRK"))
        r.back(keep)
        page = Letters()  # a name that is taken: one stays on the page
        r.go(TO_RECORDER + "down,wait:200," * 5 + A_NAME + page.type("zoo") + page.done() + "wait:200,expect:text=This name is taken$,wait:2500,expect:text=New name$,back,wait:200,back,wait:200,back,wait:200,back,wait:200,expect:text=Recorder$")
        r.check(files)
        n += 4
    r = recorded(d, CARD, "fat32")  # another card, or none: the list shows what there is now
    files = r.files()
    page = Letters()
    r.go(TO_RECORDER + "down,wait:200," * 5 + A_NAME + page.type("x") + "cardout,wait:3000," + page.done() + "wait:600,expect:text=Card removed$,wait:3000,expect:screen=12,expect:text=Recorder$,expect:text=Insert an SD card$,"
         "cardin,wait:3000,expect:text=Memo 3$,expect:text=Memo 1$")
    r.check(files)
    return f"{n + 1} times"


# ---- places in what is long

def fnv(b, h=2166136261):
    for x in b:
        h = (h ^ x) * 16777619 & 0xFFFFFFFF
    return h


def words(b, h, more=0):
    for x, in struct.iter_unpack("<I", b):
        h = (h ^ x) * 16777619 + more & 0xFFFFFFFF
    return h


def of_songs(songs):
    """A02OS.PLC as places.c writes it. songs: name, size, storage, second and speed"""
    b = b"".join(struct.pack("<II", (fnv(n.encode()) + size * 2 + own) << 4 & 0xFFFFFFFF | speed, secs) for n, size, own, secs, speed in songs).ljust(504, b"\0")
    return (b + bytes(4) + struct.pack("<I", fnv(b))) * 2


def of_films(films):
    """A02OS.VID as film_head.h does it: name, size and place"""
    out = b""
    for turn in 7, 8:
        b = struct.pack("<II", turn, 0) + b"".join(struct.pack("<4I", (fnv(n.encode()) ^ size) | 1, at, 5, 6) for n, size, at in films).ljust(240, b"\0")
        out += (struct.pack("<I", words(b, 0, 1)) + b).ljust(512, b"\0")
    return out


def of_books(books):
    """A02BOOKS.CFG: a sector for each of the books that was open: name, folder, size and place"""
    out = b""
    for i, (n, folder, size, at) in enumerate(books):
        b = struct.pack("<4I", fnv(n.encode()), fnv(folder.encode()), size, 90 + i).ljust(28, b"\0") + struct.pack("<I", at)
        out += b.ljust(508, b"\0") + struct.pack("<I", words(b.ljust(508, b"\0"), 0x31423241))
    return out.ljust(16 * 512, b"\0")


@check("places in what is long")
def left_at(d):
    """What was left in the middle is known by its name: it goes on there under the new one, and all others where they were left"""
    size, n = 3000, 0
    for at, card, own in (CARD, "fat16", "own"), (CARD, "exfat", None), (OWN, None, "own"):  # the player's own files are in the built-in storage if it can be written
        r = Run(d, card, own)
        files = {"/Books": None, "/Books/Old.txt": b"b" * size, "/Books/Other.txt": b"o" * size, "/Videos": None, "/Videos/Old.avi": b"v" * size, "/Music": None, "/Music/Old.mp3": b"m" * size}
        fill(r.v[at], files)
        songs = lambda name: of_songs([("Other.mp3", size, at, 700, 0), (name + ".mp3", size, at, 1234, 9), (name + ".mp3", size + 1, at, 5, 0), (name + ".mp3", size, not at, 6, 0)])
        films = lambda name: of_films([(name + ".avi", size, 4096), ("Other.avi", size, 512), (name + ".avi", size + 2, 9)])
        books = lambda name: of_books([(name + ".txt", "/Books", size, 1000), ("Other.txt", "/Books", size, 77), (name + ".txt", "/Books", size, 2000), (name + ".txt", "/Books", size + 4, 5)])
        keeps = [s for s in (CARD, OWN) if r.v[s]]  # a card may have such files, too, from an earlier version
        for s in keeps:
            fill(r.v[s], {"/A02OS.PLC": songs("Old"), "/A02OS.VID": films("Old"), "/A02BOOKS.CFG": books("Old")})
        have, keep = r.files(), r.keep()
        r.go("wait:3500")  # does the start itself write any of them?
        for path, new, which in ("/Music/Old.mp3", "New one", 0), ("/Videos/Old.avi", "New one", 1), ("/Books/Old.txt", "New one", 2):
            r.back(keep)
            r.go(TO_FILES + Pilot(*have).new_name(at, path, new))
            r.check(renamed(have, at, path, new + path[-4:]))
            swap = lambda b, i: b(new if i == which else "Old")
            for s, (i, (p, b)) in ((s, x) for s in keeps for x in enumerate((("/A02OS.PLC", songs), ("/A02OS.VID", films), ("/A02BOOKS.CFG", books)))):
                whole = fat.Volume(r.v[s].card).files()
                want = swap(b, i)
                if i == which:  # only the one of this length, on this storage
                    want = {0: lambda: of_songs([("Other.mp3", size, at, 700, 0), ("New one.mp3", size, at, 1234, 9), ("Old.mp3", size + 1, at, 5, 0), ("Old.mp3", size, not at, 6, 0)]),
                            1: lambda: of_films([("New one.avi", size, 4096), ("Other.avi", size, 512), ("Old.avi", size + 2, 9)]),
                            2: lambda: of_books([("New one.txt", "/Books", size, 1000), ("Other.txt", "/Books", size, 77), ("New one.txt", "/Books", size, 2000), ("Old.txt", "/Books", size + 4, 5)])}[i]()
                assert whole[p] == want, f"{('card', 'built-in')[at]}, {path}: {p} in {('the card', 'the player')[s]} differs at byte {next(k for k, (x, y) in enumerate(zip(whole[p], want)) if x != y)}"
            n += 1
    return f"{n} names"


PARTS = {"/Talks": None, "/Talks/Old.mp3": b"m" * 3000, "/Talks/Part 2": None, "/Talks/Part 2/Two.m4b": b"2" * 5000, "/Talks/notes.txt": b"n" * 3000}  # a long recording in some pieces
LEFT = [("Other.mp3", 3000, 0, 700, 0), ("Old.mp3", 3000, 0, 1234, 9), ("Two.m4b", 5000, 0, 60, 3), ("Old.mp3", 3001, 0, 5, 0), ("Old.mp3", 3000, 1, 6, 0), ("notes.txt", 3000, 0, 9, 0)]
GOES = {"/Talks/Old.mp3": [1], "/Talks": [1, 2], "/Talks/notes.txt": []}  # which of these places go with each of them


def places_after(at, goes=()):
    """Where the recordings were left that lie in this storage (LEFT: 0 = there, 1 = in the other one), and these have gone to the other one"""
    return of_songs([(name, size, 1 - at if i in goes else at ^ other, secs, speed) for i, (name, size, other, secs, speed) in enumerate(LEFT)])


@check("places in what has moved")
def left_there(d):
    """A long recording is known by its storage, too. One that goes to the other storage goes on there where it was left, and as fast as before, alone or
    in a folder. All others stay, and if it only goes to another folder, nothing is written."""
    n = 0
    for at, card in (CARD, "fat16"), (OWN, "exfat"):
        r = Run(d, card, "own")
        for s in CARD, OWN:  # a card may have such a file, too, from an earlier version
            fill(r.v[s], {"/Music": None, "/Music/Other.mp3": b"o" * 3000, "/To": None, "/A02OS.PLC": places_after(at), **(PARTS if s == at else {})})
        files, keep = r.files(), r.keep()
        for to in CARD, OWN:
            for path, goes in GOES.items():
                r.back(keep)
                job = "move", at, path, to, "/To"
                r.go(TO_FILES + Pilot(*files).do(*job))
                r.check(F.expected(files, *job))
                for s in CARD, OWN:
                    is_, want = fat.Volume(r.v[s].card).files()["/A02OS.PLC"], places_after(at, goes if to != at else ())
                    assert is_ == want, f"{job}: in {('the card', 'the player')[s]} place {next(i for i, (a, b) in enumerate(zip(is_, want)) if a != b) // 8} is another one"
                n += 1
    return f"{n} moves"


@check("places in what lay deep")
def left_deep(d):
    """A folder comes out of such a depth that no path has room for all letters of some songs: nobody could play these. The others go on"""
    deep, folder = "/" + "D" * 120 + "/" + "E" * 100, "/" + "F" * 60
    r = Run(d, "exfat", "own")
    fill(r.v[CARD], {deep[:121]: None, deep: None, deep + folder: None, **{f"{deep}{folder}/{n}.mp3": b"m" * 3000 for n in ("a", "N" * 240)}})
    fill(r.v[OWN], {"/A02OS.PLC": of_songs([("a.mp3", 3000, CARD, 90, 0), ("a.mp3", 3000, OWN, 95, 1)])})
    files, job = r.files(), ("move", CARD, deep + folder, OWN, "/")
    r.go(TO_FILES + Pilot(*files).do(*job))
    r.check(F.expected(files, *job))
    assert fat.Volume(r.v[OWN].card).files()["/A02OS.PLC"] == of_songs([("a.mp3", 3000, OWN, 90, 0), ("a.mp3", 3000, OWN, 95, 1)])


@check("places in what has moved, cut")
def left_there_cut(d):
    """The power goes away after any of the writes: each of the two tables is whole, as it was or as it is to be, and the one is never new before all has gone"""
    r, job = Run(d, "fat32", "own"), ("move", CARD, "/Talks", OWN, "/To")
    fill(r.v[CARD], {"/A02OS.PLC": places_after(CARD), **PARTS})
    fill(r.v[OWN], {"/A02OS.PLC": places_after(CARD), "/To": None})
    files, before, after, seen = r.files(), places_after(CARD)[:512], places_after(CARD, GOES["/Talks"])[:512], {}
    p = F.replay(r, F.expected(files, *job), Pilot(*files).do(*job))
    while True:
        have = [fat.Volume(v.card).files() for v in r.v]
        tables = "".join("ba?"[0 if t == before else 1 if t == after else 2] for h in have for t in (h["/A02OS.PLC"][:512], h["/A02OS.PLC"][512:]))
        assert "?" not in tables, f"cut after write {p.at} of {len(p.writes)}: {tables}"
        assert "a" not in tables or not [q for q in have[CARD] if q.startswith("/Talks/") and have[CARD][q] is not None], f"cut after write {p.at}: {tables}, and not all has gone"
        seen[tables] = seen.get(tables, 0) + 1
        if p.at == len(p.writes):
            break
        p.on()
    assert list(seen)[0] == "bbbb" and list(seen)[-1] == "aaaa", seen
    return f"{sum(seen.values())} cuts: {' '.join(f'{t} {n}' for t, n in seen.items())}"


@check("it goes on in its new place")
def goes_on_there(d):
    """Left a moment ago, and moved while another one is open: no file knows the place yet"""
    for at, card in (CARD, "exfat"), (OWN, "fat32"):
        r = F.with_music(d, "mp3", at, card, "/Audiobooks")
        fill(r.v[at], {"/Audiobooks/zz.mp3": F.song(d, "mp3")})
        files, job = r.files(), ("move", at, "/Audiobooks/song.mp3", 1 - at, "/To")
        then = F.expected(files, *job)
        first, again = Pilot(*files), Pilot(*then)
        plays = TO_FILES + first.into(at, job[2]) + "play,wait:1500,expect:screen=100," + "fwd,wait:60," * 10 + "wait:2000,state,next,wait:2500,expect:text=2 / 2$," + "back,wait:600," * 3 + "expect:text=Files$,"
        again.store = at
        moves = first.do(*job).replace("until:text=Moved$", "until:text=The music stops,wait:200,play,until:text=Menu$")
        r.go(F.calmly(plays + moves + "back,wait:600," * 2 + "expect:text=Files$," + again.into(1 - at, "/To/song.mp3") + "play,wait:1500,expect:screen=100,expect:text=From 0:5,state"))
        r.check(then)
        left, goes = (int(a) for a in re.findall(r"(\d+) of \d+ s, card", r.out))
        assert 50 <= left <= goes <= left + 4, f"left at {left} s, it goes on at {goes} s"


@check("the song of an alarm")
def of_alarms(d):
    """An alarm that wakes with a song still finds it, whether the song or its folder got the new name. The table before them and all other songs stay."""
    for at, card, own in (CARD, "fat16", "own"), (OWN, None, "own"), (CARD, "exfat", None):
        r = Run(d, card, own)
        fill(r.v[at], {"/Music": None, "/Music/Abba": None, "/Music/Abba/Old.mp3": b"m" * 3000, "/Music/Old.mp3": b"n" * 3000})
        home = "1:" * at
        for s in (s for s in (CARD, OWN) if r.v[s]):
            fill(r.v[s], {"/A02OS.ALM": (before := alm(wake("6:15", EVERY, song=1), wake("7:00", EVERY, song=2), wake("8:00", EVERY),
                songs=[(home + "/Music/Abba", "Old.mp3"), (home + "/Music", "Old.mp3")]))})
        have, keep = r.files(), r.keep()
        for path, new, songs in (("/Music/Abba/Old.mp3", "New", [("/Music/Abba", "New.mp3"), ("/Music", "Old.mp3")]), ("/Music/Abba", "Blur", [("/Music/Blur", "Old.mp3"), ("/Music", "Old.mp3")])):
            r.back(keep)
            r.go(TO_FILES + Pilot(*have).new_name(at, path, new))
            r.check(renamed(have, at, path, new + (".mp3" if path.endswith("3") else "")))
            for s in (s for s in (CARD, OWN) if r.v[s]):
                is_, want = fat.Volume(r.v[s].card).files()["/A02OS.ALM"], alm(songs=[(home + a, b) for a, b in songs])
                assert is_[:512] == before[:512] and is_[512:] == want[512:], f"{path} on {('the card', 'the player')[at]}: {is_[512:530]} and {is_[768:780]}"


@check("the song of an alarm, moved")
def moved_alarms(d):
    """..and so after a move, in one storage or to the other, of the song or of what it is in. Where a number had to come behind the name, and where the
    move was stopped, nothing is changed that is not sure."""
    for card, own in ("fat32", "own"), ("exfat", "own"):
        r = Run(d, card, own)
        fill(r.v[CARD], {"/Songs": None, "/Songs/Abba": None, "/Songs/Abba/Old.mp3": b"m" * 3000, "/To": None, "/Full": None, "/Full/Old.mp3": b"x" * 99})
        fill(r.v[OWN], {"/To": None, "/A02OS.ALM": (before := alm(wake("6:15", EVERY, song=1), wake("8:00", EVERY), songs=[("/Songs/Abba", "Old.mp3")]))})
        have, keep = r.files(), r.keep()
        for job, place, taken in (("/Songs/Abba/Old.mp3", CARD, "/To"), "/To", None), (("/Songs/Abba", CARD, "/To"), "/To/Abba", None), (("/Songs/Abba/Old.mp3", OWN, "/To"), "1:/To", None), \
                (("/Songs", OWN, "/To"), "1:/To/Songs/Abba", None), (("/Songs/Abba/Old.mp3", CARD, "/Full"), "/Songs/Abba", "Keep both"):
            r.back(keep)
            path, to, folder = job
            r.go(TO_FILES + Pilot(*have).do("move", CARD, path, to, folder, taken=taken))
            r.check(F.expected(have, "move", CARD, path, to, folder, name="Old (2).mp3" if taken else None))
            is_ = fat.Volume(r.v[OWN].card).files()["/A02OS.ALM"]
            want = alm(songs=[(place, "Old.mp3")])
            assert is_[:512] == before[:512] and is_[512:] == want[512:], f"{job}: {is_[512:540]}"


@check("a name that is too long already")
def too_long(d):
    """A folder that lies deep, with more letters than the player can open there: some can be taken away"""
    r = Run(d, "exfat")
    deep = "/" + "D" * 120 + "/" + "E" * 100
    fill(r.v[CARD], {deep[:121]: None, deep: None, f"{deep}/{'F' * 60}": None})
    files = r.files()
    page = Letters(0)
    r.go(TO_FILES + Pilot(*files).into(CARD, f"{deep}/{'F' * 60}") + "next,wait:150," + ("down," + W) * 3 + "play,wait:300,expect:text=New name$,m,wait:60,play,wait:60,"
         + page.key(DELETE) + "expect:notext=The name is full," + "play,wait:40," * 3 + page.done() + "wait:1200")
    r.check(renamed(files, CARD, f"{deep}/{'F' * 60}", "F" * 56))


# ---- what may come in between

@check("an alarm in between")
def alarm(d):
    """What was typed so far is there again, and Back takes it back"""
    r = start(d, "exfat")
    files, keep, page, rest = r.files(), r.keep(), Letters(), Letters(0)
    p = Pilot(*files)
    ring = F.RINGS + F.SILENT + "expect:text=New name$,"
    some = page.type("Sum")
    r.go(TO_FILES + p.into(CARD, "/Music/Album") + p.menu("name") + some + ring + "expect:text=Sum$," + rest.type("mer") + rest.done() + "wait:1200,expect:text=Summer$")
    r.check(renamed(files, CARD, "/Music/Album", "Summer"))
    for steps, seen in ("", "Album"), (Letters().type("x"), "X"), ("next,wait:60,", "Album"):
        r.back(keep)
        p = Pilot(*files)
        r.go(TO_FILES + p.into(CARD, "/Music/Album") + p.menu("name") + steps + ring + f"expect:text={'x' if seen == 'X' else seen}$," + ("back,wait:200,expect:text=Album$," if seen == "X" else "")
             + "back,wait:300,expect:text=Music$,expect:text=Album$,expect:notext=New name")
        r.check(files)
    page = Letters()  # a new folder
    r.go(TO_FILES + "play,wait:200,m,wait:60,play,wait:300,expect:text=New folder$," + page.type("Live") + F.RINGS + F.SILENT + "expect:text=New folder$,expect:text=Live$," + Letters().done() + "wait:1200,expect:text=Live$")
    r.check([{**files[CARD], "/Live": None}, files[OWN]])
    r.back(keep)  # it waits until the name is there
    page = Letters()
    r.go(TO_FILES + (p := Pilot(*files)).into(CARD, "/Zebra.txt") + p.menu("name") + page.type("a") + page.done().removesuffix("play,wait:40,") + F.COMES + "play,until:rings=1,wait:1500," + F.SILENT + "wait:900,expect:text=a.txt$", SECTOR=90000)
    r.check(renamed(files, CARD, "/Zebra.txt", "a.txt"))


@check("another card, or none")
def exchanged(d):
    """While somebody types: nothing on that one changes, although it has the same names at the same places"""
    r, other, n = start(d, "exfat"), f"{d}/other.img", 0
    fill(F.make(other, "exfat", 7, 4096, start=2016), {p: c and c + b"theirs" for p, c in tree().items()})
    files, keep = r.files(), r.keep()
    subprocess.run(["cp", other, other + ".was"], check=True)
    theirs = {p: c for p, c in fat.Volume(fat.opened(other)).files().items()}
    for path in "/Zebra.txt", "/Music/Album", None:
        for wait in 0, 3000:
            for change in f"card:{other},", "cardout,":
                page, p = Letters(), Pilot(*files)
                way = p.into(CARD, path) + p.menu("name") if path else "play,wait:200,m,wait:60,play,wait:300,"
                r.back(keep)
                subprocess.run(["cp", other + ".was", other], check=True)
                r.go(TO_FILES + way + page.type("Lion") + change + f"wait:{wait}," + page.done() + f"wait:600,expect:text={'Another card' if wait and 'card:' in change else 'Card removed'}$,wait:3000,expect:screen=12", ok=False)
                assert "FAILED" not in r.out and "rror" not in r.out, r.out[-600:]
                v = fat.Volume(fat.opened(other))
                assert not v.check(), v.check()[:4]
                F.differ([{p: c for p, c in v.files().items() if p not in F.OURS}], [theirs])
                F.differ([{p: c for p, c in fat.Volume(fat.opened(r.img)).files().items() if p not in F.OURS}], [files[CARD]])
                n += 1
    return f"{n} times"


@check("no room")
def no_room(d):
    """A folder needs some, and so may a longer name: it says so, and nothing has changed"""
    for kind in "fat16", "fat32", "exfat":
        r = Run(d, lambda p: F.make(p, kind, 40, {"fat32": 512, "exfat": 4096}.get(kind, 1024)))
        some = {f"/Music/{i:02} a song.mp3": b"" for i in range({"fat32": 5, "exfat": 41}.get(kind, 10))}  # the folder is just full
        fill(r.v[CARD], {"/Music": None, **some})
        v = r.v[CARD]
        v.add("/fills.bin", bytes(sum(not v.fat(c) if not v.ex else not v.bit(c) for c in range(2, v.clusters + 2)) * v.size))
        v.settle()
        files = r.files()
        r.go(TO_FILES + Pilot(*files).new_folder(CARD, "/", "Live", "wait:1500,expect:text=Can't save: is it full?$,wait:2500,expect:screen=12,"))
        r.check(files)
        r.go(TO_FILES + Pilot(*files).new_name(CARD, "/Music/03 a song.mp3", "x" * 60, "wait:1500,texts,wait:2500,expect:screen=12,"))
        r.check()
        assert r.files() in (files, renamed(files, CARD, "/Music/03 a song.mp3", "x" * 60 + ".mp3")), "neither the old name nor the new one"


@check("a storage that cannot be written")
def locked(d):
    """There is no row for it"""
    r = start(d, "exfat")
    files = r.files()
    rows = "expect:notext=New folder,next,wait:300,expect:text=Copy to...$,expect:notext=New name,"
    r.go("readonly:2,cardout,wait:2000,cardin," + TO_FILES + Pilot(*files, writable=(False, True)).into(CARD, "/Music/Album/01 One.mp3") + rows)
    r.go(TO_FILES + Pilot(*files, writable=(True, False)).into(OWN, "/Music/Album/01 One.mp3") + rows, BUILTIN_WRITE="")
    r.check(files)


@check("each transfer fails once")
def failing(d):
    """Whichever it is: the old name or the new one, the storage is in order, and Files goes on"""
    text = []
    for kind in "fat16", "fat32", "exfat":
        at, nth, ends = CARD, 1 if F.FULL else 40 + SEED % 2, set()  # until then something is only looked for, and that is tried again
        r = Run(d, kind)
        fill(r.v[at], {"/Music": None, "/Music/A": None, "/Music/A/1.mp3": b"1" * 9000, "/Music/A/list.m3u": b"1.mp3\n", "/Music/B": None, "/Music/list.m3u": b"A/1.mp3\n"})
        was, files = r.keep(), r.files()
        want = renamed(files, at, "/Music/A/1.mp3", "One.mp3")
        want[at].update({"/Music/A/list.m3u": b"One.mp3\n", "/Music/list.m3u": b"A/One.mp3\n"})
        steps = TO_FILES + Pilot(*files).new_name(at, "/Music/A/1.mp3", "One", "wait:6000,texts,back,wait:2500,back,wait:300,state")
        cut = steps.rindex("play,")
        while True:
            r.back(was)
            r.go(steps[:cut] + f"once:{nth}," + steps[cut:])
            r.check()
            F.allowed(have := r.files(), files, want, "name", at, at)
            ends.add("old" if have == files else "new" if have == want else "a list is behind")
            if "still to fail" in r.out:
                break
            nth += 1 if F.FULL else 2
        assert have == want and len(ends) > 1, ends
        text.append(f"{kind} {nth}")
    return "transfers: " + ", ".join(text)


@check("the music stops for the built-in storage")
def quiet(d):
    """Where a write takes two seconds and the song has less than that in memory, it fades away for that moment and goes on by itself"""
    n = 0
    for song_at in CARD, OWN:
        for hz, secs in (8000, 300), (88200, 90):
            r = Run(d, lambda p: F.make(p, "exfat", 64, 4096), lambda p: F.make(p, "fat32", 128, 1024, 1024, 0))
            for at in CARD, OWN:
                fill(r.v[at], {"/Music": None, "/Work": None, "/Work/a.txt": b"a" * 5000, **(tones(secs, "/Music/song.wav", hz=hz) if at == song_at else {})})
            files, keep = r.files(), r.keep()
            for at in CARD, OWN:
                for due in "", "due:1,", "due:3,":
                    r.back(keep)
                    steps = F.calmly(F.PLAYING + F.GO_ON + Pilot(*files).new_name(at, "/Work/a.txt", "b")) + "wait:9000,state,gaps:0"
                    cut = steps.rindex("play,")
                    r.go(steps[:cut] + due + steps[cut:])
                    r.check(renamed(files, at, "/Work/a.txt", "b.txt"))
                    assert now(r)[2], "the music has ended"
                    n += 1
    return f"{n} times"


if __name__ == "__main__":
    F.main(sys.argv[1:], "rename.")
