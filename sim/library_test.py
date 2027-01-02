#!/usr/bin/env python3
"""The Library: what it finds, in which order, what it plays and what it remembers; with a card, with the player's own storage, and with
both. library_test.py [text]: only what has this in its name; SEED= other damage; LONG=1 more of what takes long"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations, count, groupby
from pathlib import Path
from threading import Lock

import fat
from fat import copy as onto_card
from rows import ENTRY, IN_SONG
from tagged import flac, id3v1, id3v2, m4a, ogg, wav, wma

SIM = Path(__file__).resolve().parent / "sim"
sys.path.insert(1, str(SIM.parent.parent / "tools"))
from storage import LEVELS, legal, legal_folders  # noqa: E402
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
SEED = int(os.environ.get("SEED", "1"))
LONG_RUN = "LONG" in os.environ
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
FRAMES = (b"\xff\xfb\x90\x64" + bytes(413)) * 6
SECOND = (b"\xff\xfb\x90\x64" + bytes(413)) * 39
KINDS = "artists albums genres songs".split()
LONG = "".join(chr(97 + i % 26) for i in range(200))
LARGE = os.environ.get("LARGE") == "0"  # large_test.py: the program for collections that do not fit into memory, for these small ones as well
SMALL = {} if LARGE else dict(LARGE=100000)  # and here the other one, with whatever number of songs

# From Home: More, and there the Library
OPEN = "next,wait:120," * 3 + "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["library"] + "play,wait:300,expect:screen=12,"
READY = "wait:200," * 5
DOWN, UP, PLAY, BACK, NEXT, PREV = (k + ",wait:250," for k in ("down", "m", "play", "back", "next", "prev"))
ARTISTS, ALBUMS, GENRES, TITLES, SEARCH = (DOWN * i + PLAY for i in range(5))
NO_GENRES = GENRES  # if there are not two of them, "Songs" is in this place
LAST = UP + PLAY  # Search, also while it is not known yet whether there are genres
DONE = "until:done,"
WAKE = "voldn,volup,wait:600,"
LEAVE = WAKE + "back,wait:300," * 5 + "wait:100"


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, stdout=subprocess.DEVNULL, env=ENV, stdin=subprocess.DEVNULL)


# ---------- songs ----------

def words(s):
    """the order of names, for those made of ASCII letters"""
    s = re.sub(r"[^A-Z0-9]+", " ", s.upper().replace("'", "")).strip()
    s = s[4:] if s.startswith("THE ") and s[4:] else s
    return [(0, int(w), "") if w.isdigit() else (1, 0, w) for w in re.findall(r"\d+|[A-Z]+", s)]


class Songs:
    """A collection: {path below Music: (its file, title, artist, album, genre, track)}"""

    def __init__(self):
        self.all = {}

    def add(self, path, title="", artist="", album="", genre="", track=0, band="", make=None, sound=FRAMES):
        said = {k: v for k, v in dict(title=title, artist=artist, band=band, album=album, genre=genre, track=str(track or "")).items() if v}
        data = make(said) if make else id3v2(said, 3, sound=sound) if said else sound
        folder, name = path.rsplit("/", 1) if "/" in path else ("", path)
        stem = re.sub(r"^(\d+ - |0\d\d )", "", name.rsplit(".", 1)[0])
        stem = re.sub(r"^0[^A-Za-z]*", "", stem) or stem
        self.all[path] = (data, title or stem, band or artist or "Unknown", album or (folder.rsplit("/", 1)[-1] if folder else "Unknown"), genre or "Unknown", track)
        return self

    def write(self, d):
        for path, (data, *_) in self.all.items():
            f = d / "Music" / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        (d / "Music").mkdir(parents=True, exist_ok=True)

    def names(self, *others):
        """what the lists have to show: {kind: {name: how many songs}}"""
        out = {k: {} for k in KINDS}
        for s in (self, *others):
            whose = {}  # another artist's album of this name is another one, but not beside it in the same folder
            for path, (data, title, artist, album, genre, track) in s.all.items():
                maker = whose.setdefault((path.rpartition("/")[0], album), artist)
                for kind, name in zip(KINDS, (artist, (album, maker), genre, title)):
                    out[kind][name] = out[kind].get(name, 0) + 1
        return {k: {(n[0] if isinstance(n, tuple) else n, *(n[1:] if isinstance(n, tuple) else ())): c for n, c in v.items()} for k, v in out.items()}


WORDS = """Love Night Day Blue Fire Rain Heart Time Road Dream Light Dark Sun Cloud River Ocean Mountain Sky Star Wind Summer Winter Dance Song Life World Girl Boy
Baby Angel Devil Gold Silver Stone Glass City Street Train Car Home House Door Window Mirror Shadow Smoke Water Snow Flower Rose""".split()
KINDS_OF_MUSIC = "Rock Pop Jazz Classical Electronic Metal Folk Country".split()


def many(n, per=12, seed=1):
    """n songs, per in each folder; 0 = all in one. An artist has made two albums"""
    r = random.Random(seed)
    s, album, known = Songs(), 0, {}
    while len(s.all) < n:
        if not album % 2:
            artist = f"{r.choice(('', '', 'The '))}{r.choice(WORDS)} {r.choice(WORDS)} {r.choice(('Band', 'Trio', 'Orchestra', 'Project', '7', '12'))}"
            artist = known.setdefault(artist.removeprefix("The "), artist)  # with and without it they are the same: order_of_names()
        name, genre = f"{r.choice(WORDS)} {r.choice(('of', 'and', 'in the', 'without'))} {r.choice(WORDS)} {album}", r.choice(KINDS_OF_MUSIC)
        for t in range(1, (per or 12) + 1):
            title = " ".join(r.choice(WORDS) for _ in range(r.randint(1, 3)))
            if len(s.all) < n:
                s.add(f"{name}/{t:02} {title}.mp3" if per else f"{title} {len(s.all)}.mp3", title, artist, name, genre, t)
        album += 1
    return s


# ---------- storages ----------

def image(path, *songs, sector=512, fat=32, size="4G", cluster=32768, extra=None, jumbled=None):
    """`jumbled`: random numbers for the order in which the files are written into their folders"""
    d = Path(tempfile.mkdtemp(dir=D))
    for s in songs:
        s.write(d)
    if extra:
        extra(d)
    path.unlink(missing_ok=True)
    sh("truncate", "-s", size, path)
    if fat == "ex":
        sh("mkfs.exfat", "-c", cluster, path)
        files = [str(x) for f in sorted(d.rglob("*")) if f.is_file() for x in (f, "/" + str(f.relative_to(d)))]
        for i in range(0, len(files), 400):
            sh(SIM, path, "put", *files[i:i + 400])
    else:
        sh("mkfs.fat", "-F", fat, "-S", sector, "-s", cluster // sector, path)
        if jumbled:
            for folder in sorted(x for x in d.rglob("*") if x.is_dir()):
                sh("mmd", "-i", path, f"::{folder.relative_to(d)}")
                if files := [x for x in folder.iterdir() if x.is_file()]:
                    sh("mcopy", "-i", path, *jumbled.sample(sorted(files), len(files)), f"::{folder.relative_to(d)}")
        else:
            onto_card(d, path)
    shutil.rmtree(d)
    return path


class Player:
    """A player: its own storage, and a card or none. way: "card" = the songs lie there, and its own storage cannot be used at all,
    as after a failure; "own" = no card; "both" = the songs are divided between them"""

    later = count(2)

    def __init__(self, name, way, *songs, **k):
        self.name, self.way = name, way
        self.base = Path(tempfile.mkdtemp(dir=D)) / "p"
        self.card, self.own = "none", None
        if way == "card":
            self.card = image(Path(f"{self.base}.card"), *songs, **k)
        elif way == "own":
            self.own = image(Path(f"{self.base}.own"), *songs, **{"sector": 1024, **k})
        else:
            self.own = image(Path(f"{self.base}.own"), *songs[:1], **{"sector": 1024, **k})
            self.card = image(Path(f"{self.base}.card"), *songs[1:], **k)
        self.out = ""

    def __enter__(self): return self

    def __exit__(self, *a):
        shutil.rmtree(self.base.parent)

    def on(self, steps, fails=False, before="", known=False, **env):
        """switched on, with the settings of a new player, so that Home is as it always is; known: with those it had"""
        for img in {self.card, self.own} - {None, "none"} if not known else ():
            subprocess.run(["mdel", "-i", img, "::A02OS.CFG"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dump = Path(f"{self.base}.dump")
        dump.unlink(missing_ok=True)
        e = {**ENV, "LIBDUMP": str(dump), "BUILTIN_WRITE": "0", **({"BUILTIN": str(self.own)} if self.own else {}), **{k: str(v) for k, v in env.items()}}
        if e["BUILTIN_WRITE"] == "no":
            del e["BUILTIN_WRITE"]
        p = subprocess.run(["nice", SIM, self.card, before + "wait:3500," + steps], capture_output=True, text=True, env=e, errors="replace")
        self.out, self.last = p.stdout + p.stderr, p.stdout.rstrip().split("\n")[-1]
        assert fails or not p.returncode, self.out.split("Shadow bytes")[0][-1500:]
        assert not re.search(r"os/(src/(lib|fs|tags)|lib/fatfs)\S*: runtime error", p.stderr), p.stderr[:600]
        self.lists = {k: [] for k in KINDS}
        if dump.exists():
            for line in dump.read_text(errors="replace").split("\n")[:-1]:
                kind, name, count, folder, song = line.split("\t")
                self.lists[KINDS[int(kind)]].append((name, int(count), folder))
        return self.out

    def said(self):
        """the last line about the Library: songs, folders and so on"""
        m = re.findall(r"LIBRARY: (\d+) songs, (\d+) folders.*?, (\d+) read(.*)", self.out)
        assert m, self.out[-600:]
        return int(m[-1][0]), int(m[-1][1]), int(m[-1][2]), "from the file" in m[-1][3], "not complete" not in m[-1][3]

    def file(self, path, store=None):
        img = store or (self.own if self.own else self.card)
        p = subprocess.run(["mcopy", "-n", "-i", img, "::" + path, "-"], capture_output=True, env=ENV)
        if p.returncode and img == self.card:  # it may be exFAT
            p = subprocess.run([SIM, img, "get", path], capture_output=True, env=ENV)
        return None if p.returncode else p.stdout

    def put(self, path, data, store=None):
        """a file, or another one in its place. Only the date tells the player that it is another one if its name and its size are the same, and a date has
        steps of two seconds: so each one is later than all before it, however fast this computer is"""
        img = store or (self.own if self.own else self.card)
        f, t = Path(f"{self.base}.put"), time.time() + 2 * next(self.later)
        f.write_bytes(data)
        os.utime(f, (t, t))
        sh("mcopy", "-m", "-o", "-i", img, f, "::" + path)

    def queue(self):
        """what is to be played: paths of a list that a program has written"""
        data = self.file("/.queue.m3u8")
        assert data is not None, "no list"
        return [x for x in data.decode().replace("\0", "").split("\n") if x]


def compare(p, *songs, order=True, what=""):
    """Are all songs in the lists, with the right counts, and in order?"""
    want = songs[0].names(*songs[1:])
    for kind in KINDS:
        have = p.lists[kind]
        need = [(n[0], 1 if kind == "songs" else c) for n, c in want[kind].items() for _ in range(c if kind == "songs" else 1)]
        if kind == "songs" and 400 < len(have) < len(need):  # the first ones; every_song() and many_titles() look at the others
            need = sorted(need, key=lambda x: words(x[0]))[:len(have)]
        need, got = sorted(need), sorted((n, c) for n, c, _ in have)
        assert got == need, f"{what} {kind}: {len(got)} instead of {len(need)}; missing {[x for x in need if x not in got][:5]}, too many {[x for x in got if x not in need][:5]}"
        if order:
            keys = [words(n) for n, *_ in have]
            wrong = [i for i in range(1, len(keys)) if keys[i] < keys[i - 1]]
            assert not wrong, f"{what} {kind} out of order: {have[wrong[0] - 1:wrong[0] + 2]}"


checks = []


def check(ways="card own"):
    def add(f):
        for way in ways.split():
            checks.append((f, way))
        return f
    return add


# ---------- what is found, and its order ----------

IN_ORDER = """!!!|2Pac|10cc|50 Cent|1000 Robota|ABBA|AC/DC|...And You Will Know Us|Ärzte ohne Grenzen|The Beatles|Björk|Blümchen|Die Ärzte|Édith Piaf|Işın Karaca|Łona|'N Sync|Øystein Sunde
|Sigur Rós|Sigur Rós 2|Sigur Rós 10|The The|The Who|Zaz|Μίκης Θεοδωράκης|Χάρις Αλεξίου|Алла Пугачёва|Кино|Ленинград|שלום חנוך|فيروز|คาราบาว|久石譲|坂本龍一|아이유""".replace("\n", "").split("|")


@check()
def order_of_names(way):
    """names of many scripts, numbers by their value, The left out; with and without it, in capitals and with accents it is the same artist"""
    s = Songs()
    for i, a in enumerate(random.Random(3).sample(IN_ORDER, len(IN_ORDER))):
        s.add(f"{i % 5}/{i}.mp3", a, a, a, a, 1)
    with Player("order", way, s) as p:
        for again in range(2):
            p.on(OPEN + "wait:3000,back,wait:300")
            for kind in KINDS:
                assert [n for n, *_ in p.lists[kind]] == IN_ORDER, (kind, p.lists[kind])
            assert p.said()[2:] == ((0, True, True) if again else (len(IN_ORDER), False, True)), p.said()
    s = Songs()
    for i, a in enumerate(("The Flowers", "Flowers", "FLOWERS", "the flówers")):
        s.add(f"{i}/{i}.mp3", f"Song {i}", a, "Greatest Hits", "Pop", i + 1)
    with Player("one artist", way, s) as p:
        p.on(OPEN + DONE + LEAVE)
        assert [(n, c) for n, c, _ in p.lists["artists"] + p.lists["albums"]] == [("The Flowers", 4), ("Greatest Hits", 4)], p.lists


@check()
def tags_and_files(way):
    """each kind of file, and songs without any names"""
    s = Songs()
    for i, (end, make) in enumerate(dict(mp3=lambda x: id3v2(x, 4), flac=flac, ogg=ogg, m4a=m4a, wav=lambda x: wav(x), wma=wma).items()):
        s.add(f"Kinds/{end}.{end}", f"Title {end}", "One Artist", "One Album", "Jazz", i + 1, make=make)
    s.add("Some Folder/03 - Without names.mp3")
    s.add("Some Folder/04. Another one.mp3")
    s.add("Some Folder/99 Balloons.mp3")
    s.add("Some Folder/07.mp3")
    s.add("Loose one.mp3")
    s.all["Other Folder/05 The Artist - The Title.mp3"] = (FRAMES, "The Title", "The Artist", "Other Folder", "Unknown", 5)
    s.all["old.mp3"] = (FRAMES + id3v1("Old title", "Old artist", "Old album", 3, 17), "Old title", "Old artist", "Old album", "Rock", 3)
    with Player("tags", way, s) as p:
        p.on(OPEN + "wait:2500,back,wait:300")
        compare(p, s)


@check()
def albums(way):
    """two albums of the same name are two; one with many artists is one, and so is one that lies in several folders, or between others"""
    s = Songs()
    for a in ("Alpha", "Beta"):
        for t in (1, 2, 3):
            s.add(f"{a}/{t}.mp3", f"{a} {t}", a, "Greatest Hits", "Pop", t)
    for i in range(12):
        s.add(f"Party/{i}.mp3", f"Party {i}", f"Guest {i}", "Party", "Pop", i + 1, make=lambda x: id3v2({**x, "band": "Various Artists"}))
        s.add(f"Mix/{i}.mp3", f"Mix {i}", f"Guest {i}", "Mix", "Pop", i + 1)
        s.add(f"Band/{i}.mp3", f"Band {i}", "The Band", "Songs with friends", "Rock", i + 1, make=lambda x: id3v2({**x, "artist": f"The Band feat. Friend {i}", "band": "The Band"}))
    for cd, t in ((2, 1), (1, 2), (1, 1), (2, 2)):
        s.add(f"Opera {cd}/{t}.mp3", f"Act {cd}, {t}", "Choir", "Opera", "Rock", t, make=lambda x, cd=cd: id3v2({**x, "disc": f"{cd}/2"}))
    for i in range(1, 7):
        s.add(f"Disc {(i + 2) // 3}/{i}.mp3", f"Double {i}", "Gamma", "Two Discs", "Pop", i)
        for a in ("Delta", "Epsilon"):
            s.add(f"Mixed/{i} {a}.mp3", f"{a} {i}", a, f"Album of {a}", "Pop", i)
    with Player("albums", way, s) as p:
        p.on(OPEN + DONE + WAKE + ALBUMS + UP * 4 + PLAY + DONE + LEAVE, LISTS=1)
        assert [(n, c) for n, c, _ in p.lists["albums"]] == [("Album of Delta", 6), ("Album of Epsilon", 6), ("Greatest Hits", 3), ("Greatest Hits", 3), ("Mix", 12), ("Opera", 4), ("Party", 12), ("Songs with friends", 12), ("Two Discs", 6)], p.lists["albums"]
        assert [(n, c) for n, c, _ in p.lists["artists"]] == [("Alpha", 3), ("The Band", 12), ("Beta", 3), ("Choir", 4), ("Delta", 6), ("Epsilon", 6), ("Gamma", 6)] + [(f"Guest {i}", 2) for i in range(12)], p.lists["artists"]
        opera = [[r[1] for r in rows[2:]] for title, _, rows in shown(p.out) if title == "Opera"]
        assert opera == [["Act 1, 1", "Act 1, 2", "Act 2, 1", "Act 2, 2"]], opera
    if way == "own":  # one on both storages
        both = [Songs().add(f"Folder/{t}.mp3", str(t), "Somebody", "Album", "Pop") for t in ("12", "34")]
        with Player("album on both", "both", *both) as p:
            p.on(OPEN + DONE + LEAVE)
            compare(p, *both)


# ---------- how many, and how fast ----------

COSTS = dict(SECTOR=1000, NAND=1000, DRAW=1500, WRITE=300)  # microseconds


def reading(p, steps="", **k):
    """opens the Library, waits until all is done, and says how long it took: the first song, the last, all in order"""
    p.on(OPEN + steps + "until:done," + WAKE + "back,wait:300", **{**COSTS, **k})
    return [int(x) / 1000 for x in re.findall(r"READING: \D*(\d+)\D*(\d+)\D*(\d+)", p.out)[-1]]


def sizes(n, per, **k):
    @check()
    def f(way):
        s = many(n, per)
        with Player(f"{n} songs in {'folders' if per else 'one folder'}", way, s, **k) as p:
            t = reading(p)
            songs, folders, read, known, whole = p.said()
            assert (songs, read, known, whole) == (n, n, False, True), p.said()
            if n <= 1000:
                compare(p, s)
            again = reading(p)
            songs, folders, read, known, whole = p.said()
            assert (songs, read, known, whole) == (n, 0, True, True), p.said()
            if n <= 1000:
                compare(p, s, what="from the file:")
            return f"first after {t[0]:.2f} s, last {t[1]:.1f}, in order {t[2]:.1f}; again first {again[0]:.2f}, compared {again[1]:.1f}; {len(p.file('/LIBRARY.IDX')) // 1024} KB"
    f.__name__ = f"{n} songs in {'folders' if per else 'one folder'}{' ' + str(k['fat']) if 'fat' in k else ''}"


for n, per in ((1, 1), (185, 12), (1000, 12), (1000, 0), (8000, 11)):
    sizes(n, per)


@check()
def pictures(way):
    """most programs write a song's picture behind its names: then it costs nothing, however large it is"""
    took = []
    for cover in (0, 90000):
        s = many(120, 10, 5)
        for path, (_, title, artist, album, genre, track) in s.all.items():
            s.all[path] = (id3v2(dict(title=title, artist=artist, album=album, genre=genre, track=str(track)), sound=FRAMES, cover=cover, last=True), title, artist, album, genre, track)
        with Player("pictures", way, s) as p:
            took.append(reading(p)[1])
            compare(p, s)
    assert took[1] < took[0] * 1.2, took
    return "{:.2f} s without, {:.2f} with".format(*took)


@check("own")
def too_many(way):
    """about a thousand artists and albums have room without a card, and it says so when there are more; what is there is right"""
    s = Songs()
    for i in range(1100):
        s.add(f"{i // 50}/{i:04}.mp3", f"Title {i}", f"Artist {i}", f"Album {i}", "Pop")
    with Player("too many", way, s) as p:
        for again in range(2):
            by = p.lists["albums"][1][0].replace("Album", "Artist") if again else ""
            p.on(OPEN + DONE + WAKE + DOWN + "expect:text=Too many to show," + PLAY + DOWN + f"expect:text={by}," + UP * 2 + "expect:text=Too many to show," + BACK + DOWN * 2 + PLAY + BACK * 2 + "wait:100")
            assert p.said()[3:] == (bool(again), True) and p.said()[2] == (0 if again else p.said()[0]), p.said()
            for kind in ("artists", "albums"):
                have = [int(n.split()[-1]) for n, *_ in p.lists[kind]]
                assert len(have) > 980 and have == sorted(set(have)), (kind, len(have))


@check()
def many_titles(way):
    """more songs than titles have room: all of them are there nevertheless, and in order"""
    s = many(3000, 12, 21)
    want = sorted(words(x[1]) for x in s.all.values())
    with Player("many titles", way, s) as p:
        p.on(OPEN + DOWN + PLAY + DOWN * 2 + PLAY + DONE + LEAVE, LISTS=1, **COSTS, **SMALL)  # a list on show does not keep it from reading on
        assert p.said()[0] == 3000
        p.on(OPEN + TITLES + DONE + WAKE + BACK * 2 + "wait:100", LISTS=1, **SMALL)
        rows = [words(r[1]) for r in next(rows for name, _, rows in shown(p.out) if name == "Songs")[2:]]
        assert rows == want, (len(rows), next((i, *x) for i, x in enumerate(zip(rows, want)) if x[0] != x[1]))


@check()
def every_song(way):
    """2,400 songs, more than there is room for at once. As soon as all are known the rows on show are in order, though the others are not yet;
    letters, the last row and a held button lead to every song, and a genre with nearly all of them has them all"""
    s, r = Songs(), random.Random(SEED)
    for i in range(2400):
        s.add(f"{i // 12}/{i}.mp3", f"{r.choice(WORDS)} {r.choice(WORDS)} {i}", f"Artist {i // 60}", f"{WORDS[i // 12 * 7 % len(WORDS)]} {i // 12}", "Pop" if i > 5 else "Rock", i % 12 + 1)
    names = [x[1] for x in sorted(s.all.values(), key=lambda x: words(x[1]))]
    letters = [next(n for n in names if n[0] == c) for c in sorted({n[0] for n in names})]
    on, costs = "wait:400,expect:on={}$,".format, {**COSTS, **SMALL}
    with Player("every song", way, s) as p:
        ready = int(reading(p, **SMALL)[1] * 1000) + 1000
        forget(p)
        if not LARGE:
            p.on(OPEN + TITLES + f"wait:{ready}," + WAKE + DOWN + "".join("down," + on(n) for n in names[:6]) + "back,wait:100", **costs)
        there = "wait:100," + DONE + on("{}")
        p.on(OPEN + DONE + WAKE + TITLES + DOWN + "down," + on(names[0]) + "".join("next," + there.format(n) for n in letters[1:]) + "next," + there.format(names[-1])
             + "".join("prev," + there.format(n) for n in letters[::-1]) + BACK + PLAY + UP + there.format(names[-1]) + "down," + on("Play all") + "wait:100", **costs)
        p.on(OPEN + DONE + WAKE + TITLES + "ladder:400,wait:10000,ladder:837,wait:300," + DONE + "expect:on=nowhere", fails=True, **costs)
        far = names.index(re.search(r"on is (.*?), FAILED", p.out)[1])
        assert far > 300, far
        if LARGE:  # all of its pages are there at once
            return f"a button held for 10 s leads to song {far}"
        # a page that takes long: the one before says so and stays whole until then, with the light on its row though Play came while it moved
        p.on(OPEN + DONE + WAKE + GENRES + PLAY + DOWN + "down,wait:60,play,wait:900,expect:text=Still finding songs$,expect:text=Artist 0$,expect:on=Songs$," + DONE
             + "expect:text=Shuffle$,wait:100", LISTS=1, REDRAW=1, SECTOR=5000, NAND=5000, DRAW=5000, **SMALL)
        title, _, rows = shown(p.out)[-1]
        want = [x[1] for x in sorted((x for x in s.all.values() if x[4] == "Pop"), key=lambda x: (words(x[3]), x[5]))]
        assert title == "Pop" and [x[1] for x in rows[2:]] == want, (title, len(rows), next((i, *x) for i, x in enumerate(zip((x[1] for x in rows[2:]), want)) if x[0] != x[1]))
    return f"a button held for 10 s leads to song {far}"


@check()
def no_detours(way):
    """what leads to a list with only one entry leads on to what is in that; Genres is there if there are two, also if the second one is found late"""
    s = Songs()
    for folder, who, names in (("Animals", "Farm Friends", "Cow Dog Hen Pig"), ("Weather", "Cloud Nine", "Rain Snow"), ("Weather 2", "Cloud Nine", "Sun")):
        for n in names.split():
            s.add(f"{folder}/{who} - {n}.mp3")
    own = [(-1, "Play all", 0), (-1, "Shuffle", 0)]
    with Player("no detours", way, s) as p:
        p.on(OPEN + DONE + PLAY + DONE + PLAY + DONE + BACK + DOWN + PLAY + DONE + "wait:100", LISTS=1)
        have = [(t, [x[:3] for x in rows]) for t, _, rows in shown(p.out)]
        assert have == [("Find music", [(-1, "Artists", 2), (-1, "Albums", 3), (-1, "Songs", 7), (-1, "Search", 0)]),
                        ("Artists", [(0, "Cloud Nine", 3), (0, "Farm Friends", 4)]),
                        ("Cloud Nine", own + [(-1, "Songs", 3), (1, "Weather", 2), (1, "Weather 2", 1)]),
                        ("Artists", [(0, "Cloud Nine", 3), (0, "Farm Friends", 4)]),
                        ("Farm Friends", own + [(3, n, 0) for n in ("Cow", "Dog", "Hen", "Pig")])], have
    s = Songs()
    for i in range(900):
        s.add(f"{i // 12}/{i}.mp3", f"Title {i}", "Somebody", f"Album {i // 12}", "Pop" if i // 12 != 9 else "Rock")  # the last folder by name
    with Player("late genre", way, s) as p:
        p.on(OPEN + DOWN * 2 + "expect:notext=Genres,expect:on=Songs$," + DONE + "expect:text=Genres,expect:on=Songs$," + PLAY + "expect:text=Play all,wait:100", **COSTS)


# ---------- what plays ----------

def forget(p):
    for name in ("LIBRARY.IDX", *(f"A02OS.{x}" for x in "SNG WK1 WK2 LS1 LS2 LS3".split() if LARGE)):
        subprocess.run(["mdel", "-i", p.own or p.card, "::" + name], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def played(out):
    return re.findall(r"^song (.*)$", out, re.M)


def listed(p, *songs):
    """the titles of the list that plays"""
    title = {"/Music/" + path: x[1] for s in songs for path, x in s.all.items()}
    q = p.queue()
    unknown = [x for x in q if x.removeprefix("1:") not in title]
    assert not unknown, f"songs that are not there: {unknown[:3]}"
    return [title[x.removeprefix("1:")] for x in q]


def three_folders(large=LARGE):
    """songs, and all ways to a list of them: [(keys, their order, the first one)]"""
    s = Songs()
    for name, disc, track in (("c", 1, 1), ("b", 1, 2), ("d", 2, 1), ("a", 2, 10), ("e", 2, 9)):
        s.add(f"x/{name}.mp3", f"Beta {disc}-{track}", "Alpha", "Beta", "Rock", track, make=lambda x, d=disc: id3v2({**x, "disc": f"{d}/2"}, sound=SECOND))
    for name, track in (("3", 1), ("1", 2), ("2", 3)):
        s.add(f"y/{name}.mp3", f"Zeta {track}", "Alpha", "Zeta", "Pop", track, sound=SECOND)
    for name, title in (("1", "Aber"), ("2", "aber 2"), ("3", "Aber 10")):
        s.add(f"z/{name}.mp3", title, "Gamma", "Aber", "Rock", sound=SECOND)
    beta, zeta, aber = ["Beta 1-1", "Beta 1-2", "Beta 2-1", "Beta 2-9", "Beta 2-10"], ["Zeta 1", "Zeta 2", "Zeta 3"], ["Aber", "aber 2", "Aber 10"]
    every = aber + sorted(beta, key=words) + zeta
    rock = beta + aber if large else aber + beta  # there a genre has one artist after the other
    return s, [
        (ARTISTS + PLAY + PLAY, beta + zeta, 0),                          # Alpha: all
        (ARTISTS + PLAY + DOWN * 3 + PLAY + DOWN * 3 + PLAY, beta, 1),    # Alpha, Beta: its second song
        (ARTISTS + PLAY + DOWN * 2 + PLAY + DOWN * 7 + PLAY, beta + zeta, 5),  # Alpha, all songs: the first of Zeta
        (ALBUMS + DOWN * 2 + PLAY + DOWN * 4 + PLAY, zeta, 2),
        (GENRES + DOWN + PLAY + PLAY, rock, 0),                           # Rock
        (GENRES + DOWN + PLAY + DOWN * 4 + PLAY + PLAY, aber, 0),         # Rock, Gamma
        (TITLES + PLAY, every, 0),
        (TITLES + DOWN * 9 + PLAY, every[7:] + every[:7], 0)]


@check()
def what_plays(way):
    """lists in their order, from the song that was chosen on"""
    s, cases = three_folders()
    with Player("plays", way, s) as p:
        for steps, want, first in cases:
            p.on(OPEN + DONE + steps + "wait:200,expect:screen=100," + DONE + "wait:4000,gaps:0", SONGS=1)
            assert listed(p, s) == want, (steps, listed(p, s), want)
            assert played(p.out) == want[first:][:len(played(p.out))] and len(played(p.out)) >= min(4, len(want) - first), (steps, played(p.out), want[first:])


@check()
def behind_the_song(way):
    """whoever comes back from the song finds the list it is from, also if all of an artist or of a genre plays from the page with their albums, and goes on
    from there"""
    s, cases = three_folders()
    with Player("behind", way, s) as p:
        for steps, want, first in cases:
            whole = steps.endswith(PLAY + PLAY)
            on, after = "Play all" if whole else want[first], (want + ["Play all"])[1 if whole else first + 1]
            p.on(OPEN + DONE + steps + "wait:200,expect:screen=100," + BACK + f"wait:600,expect:screen=12,expect:on={on}$," + DOWN * (3 if whole else 1) + f"wait:300,expect:on={after}$", LISTS=1)
            have = [r[1] for r in shown(p.out)[-1][2] if r[0] == 3]
            at = have.index(want[0]) if want[0] in have else 0
            assert have[at:] + have[:at] == want, (steps, have, want)


def on_both(s):
    """the same songs, every other folder on the other storage"""
    parts, folders = (Songs(), Songs()), list(dict.fromkeys(path.split("/")[0] for path in s.all))
    for path, song in s.all.items():
        parts[folders.index(path.split("/")[0]) % 2].all[path] = song
    return parts


NOWHERE = {"card": dict(before="readonly:1,"), "own": dict(BUILTIN_WRITE="no"), "both": dict(before="readonly:1,", BUILTIN_WRITE="no")}


@check("card own both")
def nowhere_to_write(way):
    """nothing can be written, as in a player whose own storage can only be read, or on a card that is protected, and what was to play the
    last time still lies there: each list plays all the same, whole, in its order, wherever its songs are"""
    s, cases = three_folders(large=False)  # that one needs files
    old = b"/Music/x/a.mp3\n1:/Music/x/a.mp3\n"
    with Player("nowhere", way, *on_both(s) if way == "both" else [s]) as p:
        for img in {p.own, p.card} - {None, "none"}:
            p.put("/.queue.m3u8", old, img)
        for steps, want, first in cases:
            p.on(OPEN + DONE + steps + "wait:200,expect:screen=100," + DONE + f"wait:{len(want) * 1500},expect:quiet,gaps:0", SONGS=1, **NOWHERE[way])
            assert played(p.out) == want[first:], (steps, played(p.out), want[first:])
        p.on(OPEN + DONE + TITLES + DOWN + PLAY + "wait:20000,expect:quiet,gaps:0", SONGS=1, **NOWHERE[way])
        assert sorted(played(p.out)) == sorted(cases[-1][1]), played(p.out)
        assert p.file("/.queue.m3u8") == old


@check("card own both")
def numbers(way):
    """each song has its number in the list, and Next and Previous go through all of them and around, whether the list is a file or not"""
    s, cases = three_folders()
    for path, (data, *said) in s.all.items():
        s.all[path] = (data + SECOND * 20, *said)
    with Player("numbers", way, *on_both(s) if way == "both" else [s]) as p:
        for nowhere in ({}, NOWHERE[way]):
            for steps, want, first in cases:
                n = len(want)
                p.on(OPEN + DONE + steps + "wait:700,texts," + "next,wait:700,texts," * n + "prev,wait:700,texts," * n + "gaps:0", SONGS=1, **nowhere)
                at = [(first + i) % n for i in (*range(n + 1), *range(n - 1, -1, -1))]
                got = [tuple(map(int, re.findall(r"\|(\d+) / (\d+)\|", x)[-1])) for x in re.findall("^texts (.*)$", p.out, re.M)]
                assert played(p.out) == [want[i] for i in at], (steps, played(p.out), want, first)
                assert got == [(i + 1, n) for i in at], (steps, got, n)


@check("card own both")
def deepest(way):
    """as many folders in each other as a computer makes when it adds songs, with names as long as it makes them (tools/storage.py): the list of these songs
    plays, also where nothing can be written and each one is looked for when it is its turn"""
    s, want = Songs(), [f"Title {n}" for n in range(1, LEVELS + 1)]
    for n, title in enumerate(want, 1):
        folders = legal_folders([f"{n}.{i} " + "folder " * 30 for i in range(n)])
        s.add("/".join((*folders, legal("a long name " * 20 + title))) + ".mp3", title, "Somebody", "Album", "Pop", n, sound=SECOND)
    assert max(path.count("/") for path in s.all) == LEVELS and max(map(len, s.all)) > 255, "they are not as deep and long as can be"
    with Player("deepest", way, *on_both(s) if way == "both" else [s]) as p:
        for where in {}, NOWHERE[way]:
            p.on(OPEN + DONE + NO_GENRES + DONE + PLAY + "wait:200,expect:screen=100," + DONE + f"wait:{len(want) * 1500},expect:quiet,gaps:0", SONGS=1, **where)
            assert played(p.out) == want, (where, played(p.out))


@check("own both")
def many_in_memory(way):
    """thousands of songs and nowhere to write: as many as it can keep, each once, from everywhere, or the first ones of a list"""
    s, title = Songs(), [chr(65 + i // 676) + chr(65 + i // 26 % 26) + chr(65 + i % 26) + f" {i}" for i in range(3300)]
    for i, name in enumerate(title):
        s.add(f"{i // 11:03}/{i % 11:02}.mp3", name, f"Artist {i // 110}", f"Album {i // 11:03}", "Pop", i % 11 + 1, sound=SECOND * 9)
    with Player("many in memory", way, *on_both(s) if way == "both" else [s]) as p:
        for page, row in ((NO_GENRES, 1), (NO_GENRES, 0)):
            p.on(OPEN + DONE + page + DONE + DOWN * row + PLAY + DONE + "wait:900,expect:screen=100," + "next,wait:500," * 260 + "texts,gaps:0", SONGS=1, **NOWHERE[way])
            got, total = played(p.out), int(re.findall(r"\|\d+ / (\d+)\|", p.out)[-1])
            assert total == (253 if row else 256) and len(got) > 260 and len(set(got[:total])) == total, (total, len(set(got)), len(got))
            if row:  # shuffled, and the next round is, too
                assert len({int(x[4:]) // 11 for x in got}) > 200, got
            else:
                assert got == [title[i % 256] for i in range(len(got))], got


@check("own")
def one_long_list(way):
    """Nearly all songs are of one genre, more than there is room for, and the files lie in their folders in any order. All the same each
    album plays from its first song to its last at once, before the list on show has been sorted; as many of them as are in memory."""
    s, album = Songs(), {}
    for path, (data, title, artist, name, _, track) in many(1500).all.items():
        s.add(path, title, artist, name, "", track, make=(lambda x: FRAMES) if track % 5 == 4 else None)  # some without any tag
        album["/Music/" + path] = (s.all[path][3], track)
    s.add("zz/1.mp3", "Last", "Last", "Last", "Zydeco")
    with Player("one long list", way, s, jumbled=random.Random(SEED)) as p:
        p.on(OPEN + DONE + GENRES + PLAY + DONE + PLAY + "wait:900,expect:screen=100," + DONE + "wait:100", SONGS=1)
        q = [album[x.removeprefix("1:")] for x in p.queue()]
        assert 250 < len(q) <= 1000, len(q)
        wrong = [i for i in range(1, len(q)) if q[i - 1][0] == q[i][0] and q[i - 1][1] >= q[i][1]]
        assert not wrong, (len(wrong), q[wrong[0] - 2:wrong[0] + 3])
        assert len({x[0] for x in q}) == sum(a[0] != b[0] for a, b in zip(q, q[1:])) + 1, "an album in two parts"


@check()
def no_songs(way):
    """without a song it leads to Music, which says what to do then, but not before everything has been looked at; and nothing plays by itself"""
    to_music = OPEN.replace("expect:screen=12", "wait:900,expect:screen=1")
    page = "expect:text=No music yet$,expect:text=Copy files$,"
    with Player("no songs", way, Songs()) as p:
        p.on(to_music + page + "play,wait:900,expect:screen=12,expect:text=Copy files$,back,wait:900,expect:screen=1," + page + "back,wait:300,expect:screen=0", SONGS=1)
        assert not played(p.out), p.out

    def others(d):
        for i in range(30):
            (d / f"Folder {i}").mkdir()
    with Player("only folders", way, Songs(), extra=others) as p:
        p.on(OPEN + "expect:text=Find music$,expect:text=Artists$,expect:text=Still finding songs$," + PLAY + DONE + "wait:900,expect:screen=1," + page + "wait:100", **{**COSTS, "SECTOR": 20000, "NAND": 20000})
    s = many(60, 6)
    with Player("all are gone", way, s) as p:
        known(p, 60, [s], "new")
        sh("mdeltree", "-i", p.own or p.card, "::/Music")
        for again in range(2):
            p.on(to_music + page + "wait:100")

    def memo(d):
        (d / "REC").mkdir()
        (d / "REC/MEMO0001.WAV").write_bytes(wav({}))
    with Player("only a memo", way, Songs(), extra=memo) as p:
        p.on(to_music + "expect:text=Memos$,expect:notext=No music yet,wait:900,expect:screen=1", SONGS=1)
        assert not played(p.out), p.out


@check()
def shuffled(way):
    """every song of a list once"""
    s = many(400, 8)
    with Player("shuffled", way, s) as p:
        p.on(OPEN + DONE + GENRES + PLAY + DOWN + PLAY + "wait:200,expect:screen=100," + DONE + "wait:9000,gaps:0", SONGS=1)
        first = min(s.names()["genres"])[0]
        want = sorted(x[1] for x in s.all.values() if x[4] == first)
        assert sorted(listed(p, s)) == want, (len(listed(p, s)), len(want))
        assert len(played(p.out)) > 9 and played(p.out) != listed(p, s)[:len(played(p.out))], played(p.out)


@check("own")
def shuffled_many(way):
    """a thousand of them at most, and none twice, wherever it begins"""
    s = many(3300, 11)
    with Player("shuffled many", way, s) as p:
        for wait in (0, 1234, 2345, 3456):
            p.on(OPEN + DONE + WAKE + f"wait:{wait}," + ARTISTS + BACK + TITLES + DOWN + PLAY + "wait:200,expect:screen=100," + DONE + "wait:100")
            q = p.queue()
            assert len(q) == len(set(q)) == 825, (len(q), len(set(q)))
    with Player("shuffled whole", way, many(1000, 11)) as p:
        p.on(OPEN + DONE + TITLES + DOWN + PLAY + "wait:200,expect:screen=100," + DONE + "wait:100")
        assert len(set(p.queue())) == 1000, len(p.queue())


@check()
def second_thoughts(way):
    """all is to be played, but the list takes a moment, and meanwhile something else is chosen: then that counts"""
    s = Songs()
    for i in range(3000):
        s.add(f"{i // 12}/{i}.mp3", f"{WORDS[i * 7 % len(WORDS)]} {i}", f"Artist {i // 60}", f"Album {i // 12}", "Pop" if i else "Rock", i % 12 + 1)
    with Player("second thoughts", way, s) as p:
        reading(p, **SMALL)
        steps = OPEN + DONE + WAKE + GENRES + PLAY + "play,wait:300,back,wait:300,"
        p.on(steps + DONE + "expect:screen=12,wait:100", SONGS=1, SECTOR=8000, NAND=8000, **SMALL)
        assert not played(p.out) and "QUEUE" not in p.out, p.out[-500:]
        p.on(steps + DOWN * 3 + PLAY + DONE + DOWN * 3 + PLAY + DONE + DOWN * 2 + PLAY + "wait:300,expect:screen=100," + DONE + "wait:100", SONGS=1, SECTOR=8000, NAND=8000, **SMALL)
        assert played(p.out) and p.out.count("QUEUE:") < 2 and len(p.queue()) < 100, p.out[-500:]


@check()
def chosen_early(way):
    """a list grows while it is on show, and rows come in between, before the last one all the time: what plays, or opens, is still what was
    highlighted"""
    s, r = Songs(), random.Random(SEED)
    who = [f"{r.choice(WORDS)} {i}" for i in range(15)]
    for i in range(900):
        s.add(f"{i // 30}/{i}.mp3", f"{r.choice(WORDS)} {r.choice(WORDS)} {i}", who[i // 60], f"Album {i // 30}", "Pop" if 0 < i % 30 < 29 else "Rock", i % 30 + 1, sound=SECOND)
    rows = (TITLES + DOWN * 2, "down"), (TITLES + UP, "m"), (GENRES + PLAY + DOWN * 2 + PLAY + DOWN * 2, "down"), (ARTISTS + UP, "m"), (ARTISTS + DOWN, "down")
    with Player("chosen early", way, s) as p:
        for i in range(60 if LONG_RUN else 10):
            start, on = rows[i % 5]
            steps = OPEN + start + f"{on},wait:90," * (i % 7) + f"wait:{r.randrange(300)},"
            forget(p)
            p.on(steps + "expect:on=nowhere", fails=True, SECTOR=3000, NAND=3000, DRAW=1500)
            name = re.search("on is (.*?), FAILED", p.out)[1]
            forget(p)
            p.on(steps + PLAY + ("wait:300,expect:screen=100" if i % 5 < 3 else DONE + "wait:100"), SONGS=1, LISTS=1, SECTOR=3000, NAND=3000, DRAW=1500)
            what = played(p.out)[0] if i % 5 < 3 else shown(p.out)[-1][0]
            assert what == name, f"{what!r} instead of {name!r}: {steps}"


# ---------- what is on show ----------

def shown(out):
    """the lists that were on show, once they were complete: [(title, letters to choose from, [(kind, name, count, the line below)])]"""
    lists = []
    for line in out.split("\n"):
        what, _, rest = line.partition(" ")
        if what == "LIST":
            lists.append((rest, [], []))
        elif what == "LETTERS":
            lists[-1][1].extend(rest)
        elif what == "ROW":
            kind, name, count, more = rest.split("\t")
            lists[-1][2].append((int(kind), name, int(count), more))
    return lists


@check()
def lists(way):
    """what each list shows: names, counts, the number of a song, and who made it, or if the title says that, what else there is"""
    s = Songs()
    for t in (2, 1, 11):
        s.add(f"a/{t}.mp3", f"Song {t}", "Alpha", "Same", "Pop", t).add(f"b/{t}.mp3", f"Song {t}", "Beta", "Same", "Pop", t)
    for i in (1, 2):
        s.add(f"c/{i}.mp3", f"Guest {i}", f"Friend {i}", "Party", "Rock", i, make=lambda x: id3v2({**x, "band": "Various Artists"}))
        s.add(f"d/{i}.mp3", f"With {i}", f"Band and {i}", "Together", "Rock", i, band="Band", make=lambda x: id3v2({**x, "band": "Band"}))
    s.add("e/1.mp3", "Extra", "Alpha", "Extra", "Pop", 1)
    own = [(-1, "Play all", 0, ""), (-1, "Shuffle", 0, "")]
    far = Songs().add("x.mp3", "Zz" + LONG[:150], "Yy" + LONG[:100], "Zz" + LONG[:77], "Pop")
    with Player("long names", way, far) as p:
        p.on(OPEN + DONE + ALBUMS + DONE + PLAY + DONE + "wait:100", LISTS=1)
        assert [t for t, *_ in shown(p.out)] == ["Find music", "Albums", "Zz" + LONG[:77]], shown(p.out)
        assert shown(p.out)[1][2] == [(1, "Zz" + LONG[:77], 1, ("Yy" + LONG)[:39])] and shown(p.out)[2][2][2][1] == "Zz" + LONG[:77], shown(p.out)
    with Player("lists", way, s) as p:
        p.on(OPEN + DONE + PLAY + DONE + PLAY + DONE + DOWN * 4 + PLAY + DONE + BACK * 3 + DOWN + PLAY + DONE + DOWN * 2 + PLAY + DONE + BACK * 2 + DOWN + PLAY + DONE + DOWN + PLAY + DONE
             + DOWN * 3 + PLAY + DONE + BACK * 3 + DOWN + PLAY + DONE + "wait:100", LISTS=1)
        def even(rows): return [r for _, same in groupby(rows, lambda r: r[:2]) for r in sorted(same)]  # those of the same name come in any order
        have = [(t, even(rows)) for t, letters, rows in shown(p.out)]
        want = [("Find music", [(-1, "Artists", 5, ""), (-1, "Albums", 5, ""), (-1, "Genres", 2, ""), (-1, "Songs", 11, ""), (-1, "Search", 0, "")]),
                ("Artists", [(0, n, c, "") for n, c in (("Alpha", 4), ("Band", 2), ("Beta", 3), ("Friend 1", 1), ("Friend 2", 1))]),
                ("Alpha", own + [(-1, "Songs", 4, ""), (1, "Extra", 1, "Pop"), (1, "Same", 3, "Pop")]),
                ("Same", own + [(3, "Song 1", 1, "Alpha"), (3, "Song 2", 2, "Alpha"), (3, "Song 11", 11, "Alpha")]),
                ("Albums", [(1, "Extra", 1, "Alpha"), (1, "Party", 2, "Various Artists"), (1, "Same", 3, "Alpha"), (1, "Same", 3, "Beta"), (1, "Together", 2, "Band")]),
                ("Genres", [(2, "Pop", 7, ""), (2, "Rock", 4, "")]),
                ("Rock", own + [(-1, "Songs", 4, ""), (0, "Band", 2, ""), (0, "Friend 1", 1, ""), (0, "Friend 2", 1, "")]),
                ("Band", own + [(3, "With 1", 1, "Band and 1"), (3, "With 2", 2, "Band and 2")])]  # the only album
        for w in want:  # in this order, and between them those that Back led to
            while have and have[0] != w:
                last = have.pop(0)
            assert have, f"{last}\ninstead of\n{w}"
        assert have[-1][0] == "Songs" and [(r[1], r[3]) for r in have[-1][1][2:]] == [("Extra", "Alpha"), ("Guest 1", "Friend 1"), ("Guest 2", "Friend 2"), ("Song 1", "Alpha"), ("Song 1", "Beta"), ("Song 2", "Alpha"), ("Song 2", "Beta"),
                ("Song 11", "Alpha"), ("Song 11", "Beta"), ("With 1", "Band and 1"), ("With 2", "Band and 2")], have[-1]


def tails(name):
    """what Search compares with the letters that were typed: a name from each of its words on"""
    n = re.sub("^THE ", "", name.upper())
    return [re.sub(" ", "", n[m.start():]) for m in re.finditer(r"\w+", n)]


def found(s, typed):
    """what Search has to offer after these letters: the next ones, and the names, of which a word begins with them. They are in the order of names; those of
    a large collection come by the word that was found, as its table has it"""
    letters, rows = set(), []
    for kind, names in enumerate(s.names().values()):
        for (name, *_), songs in names.items():
            hits = [t for t in tails(name) if t.startswith(typed)]
            letters |= {t[len(typed)] for t in hits if t[len(typed):]}
            if typed and hits:
                rows += [(kind, name, 0)] * songs if kind == 3 else [(kind, name, songs)]
    return sorted(letters), sorted(rows, key=lambda r: (r[0], word_found(r[1], typed) if LARGE else words(r[1])))


def typed_in(title):
    """the letters in the title line of Search"""
    return title[:-1] if title.endswith("_") else ""


def word_found(name, typed):
    """the first word that begins like this, and what follows it: as many letters as the tables of a large collection have of it (WORD in bigapp.c)"""
    return next((t for t in tails(name) if t.startswith(typed)), "")[:11]


def same_words(rows, typed):
    """in a large collection names with the same letters from there on come in the order in which they were read"""
    return [r for _, like in groupby(rows, lambda r: (r[0], word_found(r[1], typed))) for r in sorted(like)] if LARGE else rows


def as_it_should(s, typed, letters, rows):
    """do these letters and names stand there?"""
    may, all_ = found(s, typed)
    have, want = (same_words(x, typed) for x in ([r[:3] for r in rows], all_))
    assert letters == may, (typed, letters, may)
    assert have == want, (typed, len(have), len(want), "missing", [x for x in want if x not in have], "too many", [x for x in have if x not in want])


def typing(s, letters):
    """the keys that enter these letters: each time from the first one on, as the highlight stays where it is while others come before it"""
    keys = ""
    for i, c in enumerate(letters):
        offered = found(s, letters[:i])[0]
        keys += "prev,wait:80," * (len(offered) - 1) + "next,wait:80," * offered.index(c) + PLAY + DONE
    return keys


@check()
def letters_to_take(way):
    """there is always a letter that Play can take, at first and after each one, also where the letters of a name that are in memory end with the
    beginning of a number"""
    for names in ["Summer 1969"], [f"{'ABCDEFGH'[:n]} 1969" for n in range(1, 8 if LARGE else 9)]:
        s = Songs()
        for n in names:
            s.add(f"A/{n}.mp3")
        with Player("letters to take", way, s) as p:
            word = names[-1].replace(" ", "").upper()
            p.on(OPEN + DONE + SEARCH[len(DOWN):] + DONE + typing(s, word) + "wait:100", LISTS=1)
            at = re.findall("^AT (.*)$", p.out, re.M)
            assert len(at) == len(word) + 1 and all(at[:-1]), (word, at)
            p.on(OPEN + DONE + SEARCH[len(DOWN):] + DONE + PLAY + DONE + "wait:100", LISTS=1)
            at = re.findall("^AT (.*)$", p.out, re.M)
            assert at[0] and [t for t, *_ in shown(p.out)][1:] == ["Search", at[0] + "_"], (at, shown(p.out))


@check()
def page_of_letters(way):
    """seven letters in a row as long as nothing is typed, then eight: Down and M lead to the one below and above, above a shorter row to its last one,
    and from the last row down to what was found. The light of the first and the last one in a row has as much room at the edge as that of a list"""
    s = Songs()
    for c in map(chr, range(ord("A"), ord("Z") + 1)):
        s.add(f"A/{c}{c}.mp3").add(f"A/Q{c}.mp3")
    with Player("page of letters", way, s) as p:
        search, first = OPEN + DONE + SEARCH[len(DOWN):] + DONE, "prev,wait:80," * 26
        for typed, keys, to in (("", DOWN, "H"), ("", DOWN * 3, "V"), ("", DOWN * 4, "V"), ("", NEXT * 6 + DOWN * 3, "Z"), ("", NEXT * 6 + DOWN * 3 + UP, "S"), ("", UP, "A"),
                                ("", DOWN + PREV, "G"), ("Q", DOWN, "I"), ("Q", NEXT * 7 + DOWN * 3, "Z"), ("Q", DOWN * 2 + UP, "I")):
            p.on(search + typing(s, typed) + first + keys + PLAY + DONE + "wait:100", LISTS=1)
            assert shown(p.out)[-1][0] == f"{typed}{to}_", (typed, keys, to, shown(p.out)[-1][0])
        p.on(search + typing(s, "Q") + first + DOWN * 4 + "expect:on=QA$," + UP + PLAY + DONE + "wait:100", LISTS=1)
        assert shown(p.out)[-1][0] == "QY_", shown(p.out)[-1][0]
        p.on(search + typing(s, "Q") + first + f"wait:900,shot:{p.base}.first," + NEXT * 7 + f"wait:900,shot:{p.base}.last,wait:100", NOART=1)
        first, last = ([x for x, c in enumerate(picture(p, name)[36]) if max(c) - min(c) > 100] for name in ("first", "last"))
        assert first[0] == 127 - last[-1] >= 3 and len(first) == len(last), (first, last)


@check()
def searching(way):
    """only letters that lead to something, and all that begins like this, also while it is still reading"""
    s = many(500, 10)
    with Player("search", way, s) as p:
        r = random.Random(SEED)
        for early in (True, False, False):
            word = "".join(r.choice([x for x in s.all.values()])[r.randint(1, 4)].upper().removeprefix("THE ").split())[:r.randint(1, 5)]
            p.on(OPEN + ("" if early else DONE) + LAST + DONE + typing(s, word) + PLAY + DONE + "wait:100", LISTS=1, **(COSTS if early else {}))
            lists, at = shown(p.out), re.findall("^AT (.*)$", p.out, re.M)
            title, letters, rows = lists.pop(-2 if found(s, word)[0] else -1)
            assert title == word + "_", (word, title)
            as_it_should(s, word, letters, rows)
            assert not letters or (at[-2] in letters and lists[-1][0] == word + at[-2] + "_"), (word, at, lists[-1][0])  # Play takes the one that is highlighted
        # typed while there is little yet
        p.on(OPEN + "wait:200," + LAST + "wait:300," + PLAY + "wait:300," + PLAY + DONE + "wait:100", LISTS=1, SECTOR=4000, NAND=4000)
        title, letters, rows = shown(p.out)[-1]
        assert len(title) == (2 if LARGE else 3), title  # a large one has all letters at once, and behind the first, a 0 at the end of names, there is none
        as_it_should(s, typed_in(title), letters, rows)


def picture(p, name):
    """rows of pixels, each (red, green, blue)"""
    data = Path(f"{p.base}.{name}").read_bytes()[len(b"P6\n128 160\n255\n"):]
    return [[tuple(data[(y * 128 + x) * 3:][:3]) for x in range(128)] for y in range(160)]


@check("card")
def light_below_the_title(way):
    """The title line is drawn by itself now and then, also while the light below it moves: nothing of the light may stay there. In Search it comes from
    the letters down to what was found, at any speed and with Back in the middle of it, and six rows of letters begin close below the title"""
    many_letters, few, seen = Songs(), Songs(), "wait:2300,"
    search = OPEN + DONE + SEARCH[len(DOWN):] + DONE
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
        many_letters.add(f"A/{c}{c}.mp3")
    for c in "ABCDEFGH":
        few.add(f"A/A{c}.mp3")
    with Player("six rows of letters", way, many_letters) as p:
        p.on(search + seen + DOWN + seen + UP + seen + "wait:100", REDRAW=1)
    with Player("from the letters down", way, few) as p:
        for wait in (5, 30, 60, 100, 250):
            for then in ("", "down,", "back,", "m,"):
                p.on(search + f"play,wait:{wait},down,wait:{wait},{then}{seen}wait:100", REDRAW=1)


@check("own")
def what_a_row_is(way):
    """the last line names what the chosen row does not say itself: whose a song or an album is, and the order of an artist's songs. Nothing repeats a row"""
    s = Songs()
    who = "The Very Long Name of an Orchestra"
    for i in range(6):
        s.add(f"{i // 2}/{i}.mp3", f"Title {i}", "Alpha" if i < 4 else who, f"Album {i // 2}", "Pop", i)
    with Player("what a row is", way, s) as p:
        p.on(OPEN + DONE + DOWN + UP + DOWN.join(["texts,"] * 4) + "wait:100")
        have = re.findall("^texts .*", p.out, re.M)
        assert len(have) == 4 and len(set(have)) == 1, have
        p.on(OPEN + DONE + NO_GENRES + "expect:on=Play all$,expect:notext=songs," + DOWN + "expect:on=Shuffle$," + DOWN + "expect:text=Alpha$," + BACK * 2
             + "wait:100")
        p.on(OPEN + DONE + PLAY * 2 + "expect:on=Play all$,expect:notext=songs," + DOWN * 2 + "expect:text=Album by album$," + DOWN + "expect:text=Album 0$,wait:100")
        shot = "wait:{},shot:" + f"{p.base}." + "{},"
        p.on(OPEN + DONE + ALBUMS + shot.format(2500, "a") + shot.format(900, "b") + UP + shot.format(2500, "c") + shot.format(900, "d") + "wait:100", NOART=1)
        a, b, c, d = (picture(p, x)[141:158] for x in "abcd")
        assert a == b and c != d, "only a name that is too long runs"
        bright = [x for x in range(120) if any(sum(row[x]) > sum(row[2]) + 60 for row in a)]  # at 120 begins what tells the place in a long list
        assert abs(bright[0] + bright[-1] - 127) < 3, f"the line stands from {bright[0]} to {bright[-1]}, not in the middle"
    s.add("3/6.mp3", "Title 6", "Beta", "Album 3", "Rock", 1)
    with Player("what a row is, with genres", way, s) as p:
        p.on(OPEN + DONE + DOWN + UP + DOWN.join(["texts,"] * 5) + "wait:100")
        have = re.findall("^texts .*", p.out, re.M)
        assert len(have) == 5 and len(set(have)) == 1, have


@check()
def impatient(way):
    """Buttons are faster than slow storages. What they lead to is to be seen all the time, although it takes seconds until songs that begin alike are in
    their order; one that comes before the page waits for it, and Back does not"""
    s, slow = Songs(), dict(SECTOR=5000, NAND=5000, DRAW=5000)
    for i in range(70):
        s.add(f"{i % 7}/{i}.mp3", f"All of them begin alike {i * 37 % 70}", "One Artist", f"Album {i % 7}", "Pop", i // 7 + 1)
    with Player("impatient", way, s) as p:
        for moves in ("down,wait:280," * 14, "next,wait:200," * 20):
            p.on(OPEN + DOWN * 2 + "until:text=70$," + "play,wait:100," + moves + BACK + "wait:100", REDRAW=1, **slow)
        early = OPEN + DONE + PLAY * 2 + DOWN * 2 + "play,wait:30,play,wait:30,"  # all songs of the only artist, whose names have to be read, and "Play all"
        p.on(early + "wait:3000,expect:screen=100," + BACK + "expect:text=All of them begin alike,wait:100", SONGS=1, **slow)
        assert played(p.out), p.out
        p.on(early + "back,wait:3000,expect:screen=12,expect:text=Album 0$,wait:100", SONGS=1, **slow)
        assert not played(p.out), p.out
        p.on(OPEN + "down,wait:30,prev,wait:900,expect:screen=11,wait:100", **slow)  # in the first screen Previous is Back


@check("own")
def a_record(way):
    """a record has the room that a few rows leave, down to the last line if the list has one, and as much of it whichever row is chosen: with five rows there is none"""
    s = Songs().add("A/1.mp3", "One", "Alpha", "Album", "Pop").add("B/2.mp3", "Two", "Beta", "Other", "Rock").add("B/3.mp3", "Three", "Beta", "Other", "Rock")
    with Player("a record", way, s) as p:
        shot = "wait:900,shot:" + f"{p.base}." + "{},"
        p.on(OPEN + DONE + shot.format("five") + ARTISTS + shot.format("two") + PLAY + DONE + shot.format("three") + DOWN * 2 + "expect:on=One$," + shot.format("song") + BACK + DOWN + PLAY + DONE + shot.format("four") + "wait:100", NOART=1)
        # the last line does not say again what the title says: an artist's song has its album there
        p.on(OPEN + DONE + ARTISTS + PLAY + DONE + DOWN * 2 + "expect:on=One$,expect:text=Album$,wait:100")
        def wide(name, y):  # so many pixels are brighter than the ground beside them
            row = picture(p, name)[y]
            return sum(max(abs(a - b) for a, b in zip(x, row[2])) > 15 for x in row[3:124])
        have = [wide("five", 139), wide("two", 127), wide("three", 127), wide("four", 127)]
        assert wide("song", 127) == have[2], "the record jumps with the chosen row"
        assert have[0] == 0 and have[1] > 80 > 45 > have[2] > 35 > 27 > have[3] > 20, have


def alike(rows):
    """rows of the same name one after the other come in any order"""
    return [r for _, same in groupby(rows, lambda r: r[:2]) for r in sorted(same)]


NO_MUSIC = "REC Videos Photos Books Style DCIM Movies Pictures Android LOST.DIR".split()  # at the top of a storage: see belongs() in library.c


def songs_now(p, s, img, *others):
    """The songs of s after random keys: some may be deleted, or moved or copied with Files, also from another storage. In a new place a song is known by
    what is in the file (one that is only half there goes at the next start), and one without a tag is called after the file and its folder"""
    now, made = Songs(), [x for of in (s, *others) for x in of.all.values()]
    for path in subprocess.run(["mdir", "-/", "-b", "-i", img, "::/"], capture_output=True, text=True, env=ENV).stdout.split("\n"):
        path = path.removeprefix("::/")
        folder, _, name = path.rpartition("/")
        if not name.endswith((".mp3", ".flac")) or path.split("/")[0] in NO_MUSIC:
            continue
        x = s.all.get(path.removeprefix("Music/")) if path.startswith("Music/") else None
        if not x:
            data = p.file("/" + path, img)
            x = next((x for x in made if x[0] == data), None)
            if not x:
                continue
            if x[2] == "Unknown":
                x = (data, name.rpartition(".")[0], "Unknown", "Unknown" if folder in ("", "Music") else folder.rpartition("/")[2], "Unknown", x[5])
        now.all[path.removeprefix("Music/") if path.startswith("Music/") else "/" + path] = x
    return now


def without(s, gone):
    rest = Songs()
    rest.all = {path: x for path, x in s.all.items() if path not in gone}
    return rest


def belongs(s, kind, of, title):
    """what has to be on show: names of this kind, or songs, of all songs that have these names. For the last line there is who made a song or an
    album; if the title or the name itself says that already, the album or the genre"""
    def beside(name, x): return next((n for n in x[1:4] if n not in (title, name, "Unknown")), "")
    songs = [x[1:] for x in s.all.values() if all(x[2 + t] == name for t, name in of.items())]
    own = [(-1, "Play all", 0, ""), (-1, "Shuffle", 0, "")]
    if kind == 4:
        return found(s, typed_in(title))[1]
    if kind == 3:
        by_artist = LARGE and 2 in of  # a large collection has the songs of a genre one artist after the other
        order = (lambda x: (by_artist and words(x[1]), words(x[2]), x[4], words(x[0]))) if of else (lambda x: words(x[0]))
        return own + [(3, x[0], x[4] if 1 in of else 0, beside(x[0], x)) for x in sorted(songs, key=order)]
    names = {}
    for x in songs:
        names.setdefault(x[1 + kind], []).append(x)
    return (own + [(-1, "Songs", len(songs), "")] if of else []) + [(kind, n, len(names[n]), beside(n, names[n][0]) if kind == 1 else "") for n in sorted(names, key=words)]


@check()
def anywhere(way):
    """random ways through the lists, also while it is still reading: what is on show in the end is all that belongs there, and in order. The
    buttons may also lead to "Delete song", or to Files: then it is the list from before that, or from after it"""
    s, n = many(400, 8, 3), 0
    with Player("anywhere", way, s) as p:
        for i in range(100 if LONG_RUN else 5):
            if i % 3 == 0:
                forget(p)
            p.on(OPEN + f"rand:{40 + i % 3 * 40},wait:9000", fails=True, LISTS=1, CARD=0, SEED=SEED * 1000 + i, KEYS="1,2,3,4,4,4,6,6,6,5", **COSTS)
            now = songs_now(p, s, p.own or p.card)
            gone = sorted(set(s.all) - set(now.all))
            if len(gone) > 9:  # "Delete all" in Settings: the storage is filled anew
                s = many(400, 8, 3)
                image(p.own or p.card, s, sector=1024 if p.own else 512)
                continue
            left = [without(s, some) for k in range(len(gone) + 1) for some in combinations(gone, k)] + [now]
            s = now
            for text in re.findall(r"^LIST .*\n(?:(?:KIND|OF|LETTERS|AT|ROW) .*\n)*", p.out, re.M):
                title, letters, rows = shown(text)[0]
                kind, of = int(re.search("KIND (.*)", text)[1]), {int(t): name for t, name in re.findall(r"^OF (\d)\t(.*)$", text, re.M)}
                if kind == 5:
                    continue
                def ordered(rows, typed=typed_in(title)): return same_words([r[:3] for r in rows], typed) if kind == 4 else alike(rows)
                have, n, wants = ordered(rows), n + 1, [ordered(belongs(x, kind, of, title)) for x in left]
                assert have in wants, (f"seed {SEED * 1000 + i}", title, kind, of, len(have), len(wants[0]), gone, [x for x in zip(have, wants[0]) if x[0] != x[1]][:3])
    return f"{n} lists"


# ---------- what it remembers ----------


def known(p, read, songs, what, steps=DONE):
    """opens it: are the lists right, and how many songs had to be read?"""
    p.on(OPEN + steps + LEAVE, **COSTS)
    compare(p, *songs, what=what)
    n = p.said()[2]
    assert n == read, f"{what}: {n} songs read instead of {read}"


@check("both card")
def other_cards(way):
    """a card that comes back is known, and so is what lies in the player itself"""
    own, one, two = many(60, 6, 1), many(80, 8, 2), many(50, 5, 3)
    with Player("other cards", way, *([own, one] if way == "both" else [one])) as p:
        cards = {"one": p.card, "two": image(Path(f"{p.base}.two.card"), two), "none": "none"}
        have = {"one": [one], "two": [two], "none": []}
        first = {"one": 140, "two": 50, "none": 0} if way == "both" else {"one": 80, "two": 50}
        for card in ("one", "two", "one", "none", "two", "two", "one") if way == "both" else ("one", "two", "two", "one"):
            p.card = cards[card]
            known(p, first.pop(card, 0), ([own] if way == "both" else []) + have[card], f"card {card}")


@check("both card")
def exchanged(way):
    """while it reads, while a list is on show, and while somebody searches. Without a card and without a song it leads to Music"""
    own, one, two = many(60, 6, 1), many(200, 8, 2), many(150, 5, 3)
    noticed = "wait:2500,"  # the player looks for a card every 1.5 s, and half a second later after one that it had to start
    gone, back = "cardout," + noticed, "cardin," + noticed
    if way == "card":
        gone += "expect:screen=1,expect:text=No music yet$,"
        back += "expect:text=Card ready$," + BACK + "expect:screen=0,play,wait:300,expect:screen=11,play,wait:300,expect:screen=12,"
    with Player("exchanged", way, *([own, one] if way == "both" else [one])) as p:
        first, second = p.card, image(Path(f"{p.base}.two.card"), two)
        mine = [own] if way == "both" else []
        for i, (steps, songs) in enumerate((
                (f"wait:300,card:{second},wait:1500,", [two]),
                (f"wait:200,{gone}card:{second},{back}", [two]),
                (f"{ARTISTS}wait:500,card:{second},wait:1500,down,wait:100,play,wait:300,", [two]),
                (f"{SEARCH}{PLAY}wait:100,card:{second},wait:900,{PLAY}back,wait:100,", [two]),
                (f"{DONE}card:{second},wait:1500,card:{first},wait:1500,", [one]),
                (f"{TITLES}{DOWN * 3}{gone}", []),
                (f"{ALBUMS}{PLAY}{DOWN * 3}{gone}", []),
                (f"{ALBUMS}{PLAY}{DOWN * 3}{gone}{back}", [one]))):
            p.card = first
            for img in (p.own, first, second):
                if img and i < 4:
                    subprocess.run(["mdel", "-i", img, "::LIBRARY.IDX"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p.on(OPEN + steps + noticed + DONE + LEAVE, **COSTS)
            assert mine or songs or not p.lists["songs"]
            if mine or songs:
                compare(p, *mine, *songs, what=f"case {i}")


@check("both")
def loose(way):
    """while all is put in order the card has no contact for a moment, or another one is in, too shortly for the player to notice: a few songs may
    be in a wrong place then, but not the next time"""
    own, one, two = many(60, 6, 1), many(200, 8, 2), many(150, 5, 3)
    with Player("loose", way, own, one) as p:
        second = image(Path(f"{p.base}.two.card"), two)
        for i in range(4):
            forget(p)
            away = f"card:{second},wait:300,card:{p.card}," if i % 2 else "cardout,wait:300,cardin,"
            p.on(OPEN + f"wait:{550 + i // 2 * 200},{away}wait:3000," + DONE + LEAVE, **COSTS)
            p.on(OPEN + DONE + LEAVE, **COSTS)
            compare(p, own, one, what=f"case {i}")


@check("own card")
def changed(way):
    """songs that are new, gone, renamed, or have other names now: only those are read"""
    s = many(100, 10, 4)
    with Player("changed", way, s) as p:
        img = p.own or p.card
        known(p, 100, [s], "new")
        paths = list(s.all)
        for path in paths[3:5]:  # gone
            sh("mdel", "-i", img, f"::/Music/{path}")
            del s.all[path]
        known(p, 0, [s], "two are gone")
        s.add("Quite new/1.mp3", "Quite new", "Somebody", "New", "Pop", 1).add("Quite new/2.mp3", "Quite new, too", "Somebody", "New", "Pop", 2)
        sh("mmd", "-i", img, "::/Music/Quite new")
        for i in (1, 2):
            p.put(f"/Music/Quite new/{i}.mp3", s.all[f"Quite new/{i}.mp3"][0], img)
        known(p, 2, [s], "two are new")
        path = paths[20]
        s.add(path, "Another title", "Another artist", "Another album", "Another genre", 7)
        p.put(f"/Music/{path}", s.all[path][0], img)
        known(p, 1, [s], "one has other names")
        old, new = paths[30].rsplit("/", 1)[0], "Renamed folder"
        sh("mren", "-i", img, f"::/Music/{old}", new)
        s.all = {path.replace(old + "/", new + "/"): x for path, x in s.all.items()}
        known(p, 10, [s], "a folder has another name")
        known(p, 0, [s], "nothing has changed")


# ---------- trouble ----------

IDX = "/LIBRARY.IDX"


@check("own card")
def damaged(way):
    """whatever stands in its file: the lists are right, and the file is good again"""
    r, s, other = random.Random(SEED), many(90, 9, 5), many(90, 9, 6)
    with Player("damaged", way, s) as p, Player("damaged other", way, other) as q:
        for x in (p, q):
            x.on(OPEN + DONE + LEAVE)
        good = p.file(IDX)
        def flipped(n, start=0):
            d = bytearray(good)
            for _ in range(n):
                d[r.randrange(start, len(d))] ^= 1 << r.randrange(8)
            return bytes(d)
        files = {f"the first {n} bytes": good[:n] for n in (0, 1, 500, 12287, 12289, len(good) - 700)}
        files |= {f"{n} bits, {i}": flipped(n, start) for i, (n, start) in enumerate(((1, 0), (30, 0), (1, 12288), (30, 12288), (3000, 0)))}
        files |= {"nothing but zeros": bytes(len(good)), "noise": r.randbytes(len(good)), "far too long": r.randbytes(3300000), "that of other songs": q.file(IDX), "a text": b"Hello\r\n" * 3000}
        for what, data in files.items():
            p.put(IDX, data)
            p.on(OPEN + DONE + LEAVE)
            compare(p, s, what=what)
            known(p, 0, [s], what + ", then again")
            assert len(p.file(IDX)) < 3 << 20, what
        sh("mdel", "-i", p.own or p.card, "::LIBRARY.IDX")
        sh("mmd", "-i", p.own or p.card, "::LIBRARY.IDX")
        known(p, 90, [s], "a folder of this name")
        known(p, 90, [s], "a folder of this name, again")


@check("own card")
def power_lost(way):
    """at any moment while it writes: next time all is right, and the storage as well"""
    s = many(60, 6, 7)
    with Player("power", way, s) as p:
        img = p.own or p.card
        keep, blank = Path(f"{p.base}.keep"), image(Path(f"{p.base}.blank"))
        sh("cp", "--sparse=always", img, keep)
        steps = OPEN + DONE + TITLES + DOWN * 4 + PLAY + DONE + "wait:200"
        for n in (*range(1, 12), *range(12, 40, 3)):
            sh("cp", "--sparse=always", keep, img)
            if way == "own":
                p.on(steps, fails=True, BUILTIN_WRITE=n)
            else:
                p.on(f"swap:{n}={blank}," + steps, fails=True)
            check_disk(img, f"write {n}")
            p.on(OPEN + DONE + LEAVE)
            compare(p, s, what=f"write {n}")
            known(p, 0, [s], f"write {n}, again")


def fill(img, left):
    """leaves so many clusters free"""
    free = re.search(r"(\d+)/(\d+) clusters", subprocess.run(["fsck.fat", "-n", img], capture_output=True, text=True, env=ENV).stdout)
    f = Path(f"{img}.fill")
    f.write_bytes(bytes((int(free[2]) - int(free[1]) - left) * 2048))
    sh("mcopy", "-i", img, f, "::/FULL.BIN")
    f.unlink()


@check("own card")
def no_room(way):
    """a storage that is full, or nearly: everything works, but nothing is remembered; and the list plays from memory"""
    s = Songs()
    for i in range(40):
        s.add(f"{i % 4}/{i:02}.mp3", f"Title {39 - i}", f"Artist {i % 4}", f"Album {i % 4}", "Pop" if i else "Rock", i + 1, sound=SECOND)
    for left in (0, 3, 6, 9, 30):
        with Player(f"full {left}", way, s, size="24M", fat=16, cluster=2048) as p:
            fill(p.own or p.card, left)
            for again in range(2):
                p.on(OPEN + DONE + TITLES + DOWN * 3 + PLAY + "wait:2500," + WAKE + "back,wait:300," * 5 + "wait:100", SONGS=1)
                compare(p, s, what=f"{left} left")
                known = left > 6 and again
                assert p.said()[2] == (0 if known else 40), (left, again, p.said())
                got = played(p.out)
                assert len(got) > 2 and got == [f"Title {i + 1}" for i in range(len(got))], (left, got)
                assert left or p.file(IDX) is None and p.file("/.queue.m3u8") in (None, b""), "it takes the last bytes"
            check_disk(p.own or p.card, f"{left} left")


@check("own both")
def read_only(way):
    """the player's own storage cannot be written: a card is as good, and without one everything is read each time"""
    own, one = many(60, 6, 1), many(80, 8, 2)
    with Player("read only", way, own, *[one] * (way == "both")) as p:
        songs = [own] + [one] * (way == "both")
        for again in range(2):
            p.on(OPEN + DONE + LEAVE, BUILTIN_WRITE="no")
            compare(p, *songs)
            assert p.said()[2] == (0 if again and way == "both" else 140 if way == "both" else 60), p.said()
        p.on(OPEN + DONE + TITLES + DOWN * 3 + PLAY + "wait:1500,gaps:0", SONGS=1, BUILTIN_WRITE="no")
        titles = [x[1] for x in sorted(((words(t), t) for one in songs for _, t, *_ in one.all.values()))]
        assert played(p.out)[:3] == titles[1:4], (played(p.out)[:3], titles[:5])


@check("card own")
def storages(way):
    """each kind of file system; names of any length and in any script, in folders of any size and depth"""
    r, s = random.Random(SEED), many(120, 10, 8)
    for i in range(150):  # their entries take from 2 to 21 places in a folder: some lie across two clusters
        s.add(f"Big folder/{i} {LONG[:r.randrange(240)]}.mp3", f"Long {i}", "Big Band", "Big", "Pop", i + 1)
    for i, a in enumerate(IN_ORDER):
        s.add(f"Scripts/{a.replace('/', '_').strip('.')} {i}/{i} {a.replace('/', '_')}.mp3", a, a, a, a, 1)
    deep = "a/b/c/d/e/f/g/h"
    s.add(deep + "/deep.mp3", "Deep", "Deep", "Deep", "Pop").add("empty.mp3", "", sound=b"").add("Nothing/none.mp3", "", sound=b"")
    out_of_reach = Songs().add("/".join("deeper" + str(i) for i in range(14)) + "/14.mp3").add("/".join(LONG[:90] for i in range(3)) + "/far.mp3")
    kinds = [dict(fat=16, size="64M", cluster=2048), dict(fat=32, size="300M", cluster=1024), dict(fat="ex", size="200M", cluster=4096)] if way == "card" else \
        [dict(fat=16, size="128M", cluster=4096), dict(fat=32, size="600M", cluster=1024), dict(fat="ex", size="200M", cluster=32768)]
    for k in kinds:
        with Player(f"storage {k['fat']}", way, s, extra=out_of_reach.write, **k) as p:
            for again in range(2):
                p.on(OPEN + DONE + LEAVE, **COSTS)
                compare(p, s, order=False, what=str(k))
                assert p.said()[2] == (0 if again else len(s.all)), (k, p.said())


@check("card both")
def places_nobody_can_read(way):
    """a song with such a place where it says what it is called, or three: they go by the names of their files. And two folders with one: what is behind it is
    not to be had. All else is there as always, and the next time nobody looks at those songs again"""
    s, r = many(300, 15, SEED + 8), random.Random(f"{SEED} {way}")
    with Player("nobody can read", way, *on_both(s) if way == "both" else [s]) as p:
        v = fat.Volume(fat.Sparse(p.card))
        tree = [e for e in v.tree() if e.path.startswith("/Music/")]
        songs = sorted((v.at(e.start), e.path) for e in tree if e.path.endswith(".mp3"))
        folders, n = [v.at(c) for e in tree if e.attr & fat.DIR for c in v.chain(e.start)], r.choice((1, 3))
        k = r.choice([k for k in range(len(songs) - 3) if not any(songs[k][0] < at < songs[k + n - 1][0] for at in folders)])  # else a folder is gone with them
        holes = [(songs[k][0], (songs[k + n - 1][0] - songs[k][0]) // 512 + 1)]
        for _, path in songs[k:k + n]:
            s.add(path.removeprefix("/Music/"))
        for folder in r.sample([e for e in tree if e.attr & fat.DIR], 2):
            holes.append((v.at(folder.start) + 512, 1))
            for e in tree:
                size = 32 * (1 + (len(Path(e.path).name) + 12) // 13)  # of its name, and of what else the folder says about it
                if e.parent[0] == folder.start and e.place + size > 512:
                    del s.all[e.path.removeprefix("/Music/")]
        for what in "first", "again":
            p.on(OPEN + DONE + LEAVE, HOLE=" ".join(f"{(v.base + at) // 512}+{sectors}" for at, sectors in holes), **COSTS)
            assert what == "first" or p.said()[2:4] == (0, True), p.said()
            compare(p, s, what=what)
    return f"{n} of them"


def check_disk(img, what, cut=False):
    """clusters nobody owns are left when the power goes; nothing else may be wrong. cut: just now, so a file may have more of them than it needs"""
    if subprocess.run(["fsck.exfat", "-n", img], capture_output=True, env=ENV).returncode == 0: # it is one, and in order
        return
    out = subprocess.run(["fsck.fat", "-n", img], capture_output=True, text=True, env=ENV).stdout
    fine = r"files, \d+/|Reclaimed|unused cluster|Leaving|Dirty bit|free cluster|FATs differ|Using first FAT|Auto-correcting" + r"|^/.*$|chain length is >|Truncating file" * cut
    wrong = [x for x in out.split("\n")[1:] if x and not re.search(fine, x, re.I)]
    assert not wrong, f"{what}: {wrong[:6]}"


# ---------- beside music ----------

NOISE = f"anoisesrc=seed={SEED}:d=200:a=0.4:r=48000"
SOUNDS = dict(flac=(NOISE.replace("48000", "96000").replace("0.4", "0.004"), "-ac 2 -sample_fmt s32 -bits_per_raw_sample 24"), mp3=(NOISE, "-ac 2 -b:a 320k"),
              m4a=(NOISE, "-ac 2 -c:a aac -aac_pns 0 -aac_ms 0 -aac_tns 0 -b:a 320k"), wav=(NOISE, "-ac 2"))


def sound(kind, lock=Lock()):
    """a song of 200 seconds that has as much to read and to work out as there can be"""
    f = D / f"sound.{kind}"
    with lock:
        if not f.exists():
            sh("ffmpeg", "-v", "error", "-f", "lavfi", "-i", SOUNDS[kind][0], *SOUNDS[kind][1].split(), f)
    return f.read_bytes()


# Every kind of list, moving about in it quickly, searching, choosing nothing, and back to where it began. How long a page takes may differ, and how many
# songs are known by then. So what opens one waits until the last one is to be seen: of three buttons one after the other the third may be lost. Search is
# the last row, above the first, and its first letter has something at once: 0, the folder that is read first
SEEN = "until:seen,"
INTO = SEEN + PLAY + SEEN
ABOUT = (INTO + "down,wait:90," * 30 + "next,wait:300," * 3 + INTO + (DOWN + SEEN) * 3 + INTO + DOWN * 4 + BACK * 3 + DOWN + INTO + "down,wait:90," * 40 + "prev,wait:300," * 3 + BACK
         + SEEN + (UP + SEEN) * 2 + INTO + "next,wait:120," * 6 + "prev,wait:120," * 9 + INTO + DOWN * 9 + BACK * 3 + DOWN + "expect:screen=12,wait:2000,")
FIRST = "play,wait:600,play,wait:600,play,wait:2000,expect:screen=100," + "back,wait:400," * 3
PLAYING = FIRST + OPEN.replace("wait:120", "wait:400").replace("wait:300", "wait:1800")


def beside(kind, way, start="", **cost):
    s = many(240, 10, 9)
    s.all = {f"{i // 10:03} {path}": x for i, (path, x) in enumerate(s.all.items())}  # both albums of an artist come one after the other
    s.add(f"000/1.{kind}", "1", "", "000", make=lambda x: sound(kind))
    s.all[f"000/1.{kind}"] = (sound(kind), "1", "Unknown", "000", "Unknown", 1)
    s.add("001/One.mp3")  # so everybody has made two albums, as ABOUT needs it
    with Player(f"beside {kind}", way, s) as p:
        p.on(start + PLAYING + (DONE if LARGE else "") + ABOUT + "gaps:0," + "back,wait:400," * 5 + "wait:100", **cost)  # left while it may still read
        p.on(start + PLAYING + ABOUT + DONE + "gaps:0," + "back,wait:400," * 5 + "wait:100", **cost)
        compare(p, s)


@check("card both")
def beside_a_song_with_places_nobody_can_read(way):
    """after each of them the card is started anew, and then no file is open any more, whose ever it is: so what was just read about another song may be nothing
    at all. Both: the library's own file is in the player, and written meanwhile"""
    s, r = Songs(), random.Random(f"{SEED} {way}")
    for per in 2, 15:  # to find a folder takes as long as what is in a small one
        s.all.update({f"{per:02}-{i // per:03} {path}": x for i, (path, x) in enumerate(many(150, per, SEED + per).all.items())})
    s.add("000/1.mp3", make=lambda _: sound("mp3"))
    with Player("breaks off", way, *([Songs(), s] if way == "both" else [s])) as p:
        v = fat.Volume(fat.Sparse(p.card))
        e = next(e for e in v.tree() if e.path == "/Music/000/1.mp3")
        holes = range(r.randrange(60, 500), e.size // 512, r.randrange(20, 150))
        p.on(PLAYING + DONE + LEAVE, HOLE=" ".join(f"{(v.base + v.at(e.start)) // 512 + at}+1" for at in holes), **{**COSTS, "SECTOR": 3000})
        compare(p, s, what="first")
        p.on(OPEN + DONE + LEAVE, **COSTS)
        compare(p, s, what="again")


def on_disk(p):
    """{path: size and sum} of all files, as the player reads them"""
    out = subprocess.run([SIM, p.card, "ls"], capture_output=True, text=True, env={**ENV, **({"BUILTIN": str(p.own)} if p.own else {})}, errors="replace").stdout
    return dict(re.findall(r"^(.*/.*) (\d+ [0-9a-f]{8})$", out, re.M))


def same_storage(fat, cluster, size, ways):
    @check(ways)
    def f(way):
        s = many(300, 10, 9)
        s.add("000/1.mp3", "0 the first one", "Somebody", "000", "Pop", make=lambda x: id3v2(x, sound=sound("mp3")))
        title = {f"/Music/{path}": x[1] for path, x in s.all.items()}
        with Player("same", way, s, fat=fat, cluster=cluster, size=size) as p:
            before = on_disk(p)
            assert len(before) == 301, len(before)
            for again in range(2):
                if fat == "ex" and again:  # as on() does it elsewhere
                    sh(SIM, p.card, "put", "/dev/null", "/A02OS.CFG")
                p.on(PLAYING + DONE + WAKE + TITLES + DOWN * 2 + "expect:on=0 the first one$," + PLAY + "wait:300,expect:screen=100," + DONE + "wait:3000,gaps:0," + LEAVE, SONGS=1, SECTOR=1000, NAND=1000, DRAW=14000)
                assert played(p.out) == ["0 the first one"] * 2, played(p.out)
                after = on_disk(p)
                assert {path: x for path, x in after.items() if path in before} == before, "songs are not as they were"
                check_disk(p.own or p.card, f"{fat} {cluster}")
                have = [title[x.removeprefix("1:")] for x in p.queue()]
                want = sorted(have, key=words)
                assert have == want and len(have) == 301, (len(have), [x for x in zip(have, want) if x[0] != x[1]][:3])
    f.__name__ = f"same storage, FAT{fat} with {cluster} bytes"
    f.__doc__ = "a list of all songs is written while the first of them plays from the same storage: nothing else changes there"


for how in ((16, 512, "31M", "card"), (16, 32768, "1G", "card"), (32, 512, "64M", "card"), (32, 32768, "4G", "card own"), ("ex", 512, "64M", "card"), ("ex", 32768, "4G", "card")):
    same_storage(*how)


for kind in SOUNDS if LONG_RUN else ("flac", "mp3"):
    @check()
    def f(way, kind=kind):
        beside(kind, way, SECTOR=3000, NAND=2000, DRAW=14000)
        if LONG_RUN:
            beside(kind, way, NAND=1000)
    f.__name__ = f"beside {kind}"


# "Play all" starts with the first song, and beside it the list of the others is written on for a while
SLOW = dict(SECTOR=4000, WRITE=60000, DRAW=14000)
ALL = OPEN + DONE + WAKE + TITLES + "expect:text=Play all$,"
SOUNDS_NOW = PLAY + "wait:300,expect:screen=100,"


def long_list():
    """a demanding song and 279 short ones with long names, and the titles in their order"""
    s = Songs()
    for i in range(279):
        s.add(f"{i % 3}/{LONG[:90]}{i:03}.mp3", f"Title {i:03}", "Somebody", f"Album {i % 3}", "Pop", sound=SECOND)
    s.add("000/First.m4a", make=lambda x: sound("m4a"))
    return s, ["First"] + [f"Title {i:03}" for i in range(279)]


def slow_card(cluster, gaps):
    @check("card")
    def f(way):
        s, right = long_list()
        with Player("slow card", way, s, cluster=cluster, size={512: "64M", 4096: "1G"}.get(cluster, "4G")) as p:
            p.on(OPEN + DONE + LEAVE)
            p.on(ALL + SOUNDS_NOW + DONE + f"gaps:{gaps},expect:playing=1,expect:text=First$,wait:100", **SLOW)
            assert listed(p, s) == right, len(listed(p, s))
            check_disk(p.card, f"{cluster}")
    f.__name__ = f"slow card, {cluster} bytes"
    f.__doc__ = "one that takes 60 ms for each write: the first song goes on without a gap, and the list has all of them, in order"


for how in ((512, 6), (4096, 0), (32768, 0)):  # the smallest: one now and then, where the table goes on in its next sector
    slow_card(*how)


QUICK = dict(SECTOR=1000, NAND=1000, WRITE=3000)


@check("card own")
def keys_meanwhile(way):
    """Next, Back and Shuffle while the list is written beside its first song: what plays is always the right one, and in the end the list is whole"""
    s, right = long_list()
    shuffle = "m,wait:300,expect:screen=8," + "down,wait:90," * IN_SONG["shuffle"] + "play,wait:300,back,wait:300,expect:screen=100,"
    with Player("keys meanwhile", way, s, cluster=4096, size="1G") as p:
        p.on(OPEN + DONE + LEAVE)
        for name, keys in (("next", "next,wait:150," * 5 + "prev,wait:150," * 2), ("shuffle", shuffle + "next,wait:300," * 6), ("back", BACK + "expect:screen=12," + DOWN * 3 + PLAY + BACK), ("away", BACK * 4 + "expect:screen=0,")):
            p.on(ALL + SOUNDS_NOW + keys + (DONE if name != "away" else "") + "wait:100", SONGS=1, **{**QUICK, "WRITE": 15000 if way == "card" else 3000})
            have, heard = listed(p, s), [x or "First" for x in played(p.out)]
            want = right[1:] + right[:1] if name == "back" else right  # the song chosen then is the first of a new one
            assert have == (want if name != "away" else want[:max(len(have), 100)]), (name, len(have))  # nobody waits long for the rest
            at = [right.index(x) for x in heard]
            assert at[0] == 0 and (name == "shuffle" and len(set(at)) > 5 or all(abs(b - a) == 1 for a, b in zip(at, at[1:]))), (name, heard)
            assert name != "next" or len(at) > 7, heard


@check("card")
def list_cut_short(way):
    """the power goes, the card is pulled out, or a write fails, while the list is written beside its first song: what the card has of it is right, and
    the player goes on with it"""
    s, right = long_list()
    r, longest = random.Random(SEED), 0
    with Player("cut short", way, s, cluster=4096, size="1G") as p:
        blank, keep = image(Path(f"{p.base}.blank")), Path(f"{p.base}.keep")
        p.on(OPEN + DONE + LEAVE)
        sh("cp", "--sparse=always", p.card, keep)
        for what in (f"swap:{{}}={blank}", "pull:{}", "badwrite:{}"):
            for n in sorted(r.sample(range(1, 60), 60 if LONG_RUN else 6)):
                sh("cp", "--sparse=always", keep, p.card)
                p.on(ALL + "wait:9000," + what.format(n) + "," + PLAY + "wait:9000", fails=True, SONGS=1, **QUICK)
                assert p.last.startswith("done:"), (what, n, p.out[-600:])
                check_disk(p.card, f"{what} {n}", cut=True)
                have = listed(p, s) if p.file("/.queue.m3u8") else []
                assert have == right[:len(have)], (what, n, len(have))
                if len(have) > 1 and p.file("/A02OS.CFG"):  # it knows which list it was
                    p.on("play,wait:2000,next,wait:500,next,wait:500,wait:100", known=True, SONGS=1, **QUICK)
                    assert played(p.out)[:3] == ["", *right[1:3]], (what, n, played(p.out))
                    longest = max(longest, len(have))
    assert longest > 9, longest
    return f"{longest} of {len(right)} songs"


@check()
def short_turns(way):
    """a song that ends does not wait for it: not while a long list is read of which the albums change places, nor for folders full of other things.
    The longest turn: 30 ms of its work, and then the whole page drawn"""
    s = Songs()
    for i in range(240):
        s.add(f"all/{i}.mp3", f"{WORDS[i * 7 % len(WORDS)]} {i}", "One Artist", f"The same letters {WORDS[i // 8 * 31 % len(WORDS)]} {i // 8}", "Pop" if i else "Rock", i % 8 + 1, sound=SECOND)
    s.add("000/1.mp3", "1", "", "000", make=lambda x: sound("mp3"))
    s.all["000/1.mp3"] = (sound("mp3"), "1", "Unknown", "000", "Unknown", 1)
    def pictures(d):
        for folder in ("Music/0 Pictures", "Music/zz Pictures"):
            (d / folder).mkdir(parents=True)
            for i in range(2000):
                (d / folder / f"IMG{i:05}.JPG").touch()
    away = f"away:{200 if LARGE else 150},"  # the files of the large one are opened again when there are new tables
    about = ARTISTS + PLAY + DOWN * 2 + PLAY + away + "down,wait:90," * 40 + "next,wait:200," * 4 + away + BACK * 3 + DOWN * 3 + PLAY + DOWN * 9 + BACK + UP * 3 + "expect:screen=12," + away
    with Player("short turns", way, s, extra=pictures) as p:
        p.on(PLAYING + "away:1000," + about + about + "gaps:0," + DONE + "gaps:0," + away + "back,wait:400," * 5 + "wait:100")
        compare(p, s)
        p.on(OPEN + DONE + TITLES + DOWN * 3 + PLAY + "wait:300,expect:screen=100,away:1000," + BACK * 2 + UP * 3 + about * 2 + DONE + away + "gaps:0,wait:100", SONGS=1, DRAW=4500)
        assert len(played(p.out)) > 9, played(p.out)


@check()
def beside_bluetooth(way):
    beside("mp3", way, "next,wait:100,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:100,", BTPAIRED=1, NAND=1000)


@check("own")
def beside_a_busy_storage(way):
    """a write would take two seconds: it has to wait for the end of the song"""
    beside("mp3", way, NAND=1000, DUE=2000)


@check()
def beside_the_radio(way):
    """it plays on while somebody looks around, and ends with the first song"""
    s = many(200, 10, 9).add("000/One.mp3")
    with Player("beside the radio", way, s) as p:
        p.on("ladder:700," + "next,wait:120," * 4 + "play,wait:300,expect:screen=10,wait:4000,expect:air=3,back,wait:400,next,wait:120,play,wait:400,expect:screen=11," + "next,wait:120," * ENTRY["library"]
             + "play,wait:400,expect:screen=12," + DONE * LARGE + ABOUT + "expect:air=3," + ABOUT + DONE + "expect:air=3," + PLAY + PLAY + PLAY + "wait:500,expect:screen=100,expect:air=0," + DONE + "wait:100", SONGS=1, NAND=1000)
        assert played(p.out)


@check()
def the_equalizer(way):
    """from the options of a song that was chosen here: only one of the two has room; and then back"""
    s = many(40, 10, 9)
    s.add("000/1.mp3", "1", "", "000", make=lambda x: sound("mp3"))
    with Player("equalizer", way, s) as p:
        p.on(OPEN + DONE + TITLES + PLAY + "wait:300,expect:screen=100,m,wait:300,expect:screen=8," + "down,wait:90," * IN_SONG["tone"] + "next,wait:600,expect:text=Equalizer,expect:screen=12,"
             + BACK + "expect:screen=8," + BACK + "expect:screen=100," + BACK + "expect:screen=11,play,wait:600,expect:screen=12,down,wait:100,expect:text=Genres," + DONE + "gaps:0,wait:100")


@check()
def headphones_go(way):
    """pulled out between Play and the first sound, which a slow storage keeps waiting: the song opens, and nothing is heard until Play is pressed again"""
    real = dict(SYSREAD=6000, SECTOR=1000, WRITE=1500, NANDPAGE=6000)
    with Player("headphones go", way, many(150, 10, 1)) as p:
        for t in (1, 40, 80, 120, 160, 200, 300):
            p.on("ladder:700,wait:300," + OPEN + DONE + "play,wait:1500,down,wait:600,play,wait:1500,expect:text=Play all,play," + f"wait:{t},ladder:837,wait:2500,expect:screen=100,expect:quiet,play,wait:1500,expect:speaker", **real)


# ---------- anything at any time ----------

def songs_in(img):
    """their paths below Music: random keys may delete some"""
    out = subprocess.run(["mdir", "-/", "-b", "-i", img, "::/Music"], capture_output=True, text=True, env=ENV).stdout
    return {x.removeprefix("::/Music/") for x in out.split("\n")}


def anything(p, keys, seed, start="", **env):
    """random keys, and with EVENTS also a card that comes and goes, headphones, Bluetooth, an empty battery"""
    p.on((start or OPEN) + f"rand:{keys},wait:100", fails=True, SEED=seed, **env)
    assert re.match(r"done:|\[?(POWER OFF|REBOOT|USB)", p.last), f"seed {seed}: " + p.out.split("Shadow bytes")[0][-1500:]


@check("card own both")
def any_keys(way):
    """whatever is pressed, and whatever else happens: what is drawn in parts is right as a whole, and in the end all songs that are there are found"""
    own, one = many(150, 10, 1), many(150, 8, 2)
    for x in (own, one):
        x.add("00/1.mp3", "Long", "", "00", make=lambda _: sound("mp3")).add("00/2.flac", "Long, too", "", "00", make=lambda _: sound("flac"))
        x.all["00/1.mp3"], x.all["00/2.flac"] = (sound("mp3"), "1", "Unknown", "00", "Unknown", 1), (sound("flac"), "2", "Unknown", "00", "Unknown", 2)
    songs = [own, one] if way == "both" else [own]
    with Player("any keys", way, *songs) as p:
        images = (p.own, p.card) if way == "both" else (p.own or p.card,)
        for i in range(30 if LONG_RUN else 4):
            seed = SEED * 1000 + i
            there = all(songs_in(img) >= {"00/1.mp3", "00/2.flac"} for img in images)
            anything(p, 250, seed, PLAYING if i % 2 and there else "", REDRAW=1, KEYS="1,2,3,4,4,3,6,6,6,5,4,3,1,2,8,9,10,11,7" if i % 3 else "1,2,3,4,6,5,6", **(dict(EVENTS=1, STALL=300, BTPAIRED=i % 4 // 2) if i > 1 else dict(CARD=0)))
            for s, img in zip(songs, images):
                check_disk(img, f"seed {seed}", cut=True)
                if len(songs_now(p, s, img, *songs).all) < 100:  # "Delete all" in Settings, or all of Music in Files: the storage is filled anew
                    image(img, s, sector=1024 if img == p.own else 512)
        p.on(OPEN + DONE + LEAVE)
        compare(p, *(songs_now(p, s, img, *songs) for s, img in zip(songs, images)), what="afterwards")


@check("card own")
def lies(way):
    """a file with right sums and wrong contents: names may be wrong then, but nothing else"""
    s, n = many(150, 10, 1), 0
    with Player("lies", way, s) as p:
        for i in range(30 if LONG_RUN else 4):
            anything(p, 600, SEED * 1000 + i, CARD=0, KEYS="1,2,3,4,6,6,5,4,5", LIBSPOIL=i % 3 + 1, WILD=1)  # such a name may be wider than its place
            n += sum(int(x) for x in re.findall(r"SPOILT: (\d+)", p.out))
    return f"{n} lies"


# ---------- running ----------

def run(job):
    f, way = job
    t0 = time.time()
    try:
        note = f(way)
        return True, f"ok    {f.__name__.replace('_', ' ')}, {way}{': ' + note if note else ''} ({time.time() - t0:.1f} s)"
    except AssertionError as e:
        return False, f"FAIL  {f.__name__.replace('_', ' ')}, {way}: line {traceback.extract_tb(e.__traceback__)[1].lineno if len(traceback.extract_tb(e.__traceback__)) > 1 else 0}\n{str(e)[:1800]}"
    except Exception:
        return False, f"FAIL  {f.__name__.replace('_', ' ')}, {way}\n{traceback.format_exc()[-1500:]}"


if __name__ == "__main__":
    only = " ".join(sys.argv[1:])
    jobs = [c for c in checks if only in f"{c[0].__name__.replace('_', ' ')} {c[1]}"]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "6"))) as ex:
        ok = True
        for good, text in ex.map(run, jobs):
            print(text, flush=True)
            ok &= good
    sys.exit(not ok or not jobs)
