#!/usr/bin/env python3
"""Find music with collections that do not fit into memory (os/src/bigapp.c): its tables lie in files on the card. The checks of library_test.py hold
for it as well, and here they are made with it, though it is for thousands of songs otherwise (LARGE=0). What it writes has to be what the
computer makes of the same card (tools/findmusic.py), byte for byte.   large_test.py [text]: only what has this in its name; SEED= other damage;
LONG=1 more of what takes long"""
import io
import os
import random
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["LARGE"] = "0"
os.environ.setdefault("WRITE", "60"), os.environ.setdefault("EACH", "500")  # a card as they are now: it writes much
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import findmusic as fm  # noqa: E402
import library_test as lt  # noqa: E402
from library_test import DONE, ENV, LEAVE, LONG_RUN, OPEN, SEED, SIM, TITLES, Player, Songs, compare, image, many, sh  # noqa: E402

fm.FEW = 0
FAST = dict(SECTOR=225, SECTORS=26, WRITE=60, EACH=500, CPU=140)  # a card at 48 MHz, as it was measured, and one that only does 24
SLOW = dict(SECTOR=285, SECTORS=44, WRITE=60, EACH=500, CPU=140)
FILES = "SNG WK1 WK2 LS1 LS2 LS3".split()
SAME = """order of names|tags and files|albums|songs in|pictures|many titles|every song|no detours|what plays|nowhere to write, card|numbers|shuffled, card
|behind the song|nobody can read|lists|searching|letters to take|page of letters|light below the title|anywhere|other cards, card|exchanged|loose|changed
|storages|same storage|beside|slow card|keys meanwhile|list cut short|short turns|the equalizer|headphones go|any keys""".replace("\n", "").split("|")
checks = [c for c in lt.checks if c[1] != "own" and any(x in f"{c[0].__name__.replace('_', ' ')}, {c[1]}" for x in SAME)]


def check(f):
    checks.append((f, "card"))
    return f


class Listed(fm.Folder):
    """A folder of a card: what is in it, and in which order, from there; the songs themselves from `s`"""
    def __init__(self, tree, s, path):
        self.tree, self.s, self.path = tree, s, path

    def look(self):
        songs, folders = [], []
        for name, size, when in self.tree.get(self.path, []):
            if size is None:
                if fm.is_folder(self.path, name):
                    folders.append(Listed(self.tree, self.s, fm.join(self.path, name)))
            elif fm.is_song(self.path, name):
                songs.append((name, size, when))
        return songs, folders

    def open(self, name):
        return io.BytesIO(self.s.all[os.fsdecode(fm.join(self.path, name)).removeprefix("/Music/")][0])


def tree(img):
    """{folder: [(name, size, time), ...]} of a card"""
    out = subprocess.run([SIM, img, "ls"], capture_output=True, env={**ENV, "TIMES": "1"}).stdout
    folders = {}
    for line in out.split(b"\n")[:-1]:
        if line.endswith(b"/"):
            path, name = line[:-1].rsplit(b"/", 1)
            folders.setdefault(path or b"/", []).append((name, None, None))
        else:
            path, size, when = line.rsplit(b" ", 2)
            path, name = path.rsplit(b"/", 1)
            t = int(when[4:], 16)
            folders.setdefault(path or b"/", []).append((name, int(size), (t >> 11) * 3600 + (t >> 5 & 63) * 60 + (t & 31) * 2))
    return folders


def read(p, name):
    q = subprocess.run([SIM, p.card, "get", "/A02OS." + name], capture_output=True, env=ENV)
    return None if q.returncode else q.stdout


def meaning(notes, walk):
    """what the files say about each song and folder, wherever its note lies"""
    out, folder = [], None
    for at in range(8, len(walk), 8):
        ref = int.from_bytes(walk[at + 4:at + 8], "little")
        note = fm.read_note(notes, ref & 0x7fffffff)
        assert note, f"the note of entry {at // 8} is not there"
        if ref >> 31:
            folder = ref & 0x7fffffff
        else:
            assert note[3] == folder, f"entry {at // 8} belongs to another folder"
        out.append((walk[at:at + 4], ref >> 31, *note[:3], *note[4:]))
    return out


def right(p, s, what="", new=False):
    """Its files, and what the computer makes of the same card. new: all of it was read in one go, then every byte has to be the same"""
    have, own = {name: x for name in FILES if (x := read(p, name)) is not None}, fm.Notes()
    # of those that take turns the newest is in use
    lists = max((fm.tables_in(x) for name, x in have.items() if name[:2] == "LS"), key=lambda x: x[8:12][::-1], default=b"")
    walk = max((fm.walk_in(x) for name, x in have.items() if name[:2] == "WK"), key=lambda x: x[4:8][::-1], default=b"")
    notes = have.get("SNG")
    assert notes and walk and lists, (what, {k: len(v) for k, v in have.items()})
    for folder, songs in fm.walk(Listed(tree(p.card), s, b"/")):
        own.enter(folder.path)
        for name, size, when in songs:
            own.add(name, size, when, folder.open(name))
    if new:
        assert notes == own.notes and walk == own.walk, f"{what}: the notes are not those of the computer"
    is_, wanted = meaning(notes, walk), meaning(own.notes, own.walk)
    assert is_ == wanted, (what, len(is_), len(wanted), next((x for x in zip(is_, wanted) if x[0] != x[1]), None))
    assert lists == fm.lists(notes, walk, int.from_bytes(lists[8:12], "little")), f"{what}: the lists are not those of the computer"
    return notes, walk, lists


LETTERS = "ÄÖÜäöüßéèñçøåłşİıαβγДждшщ日本語한국어שלוםعربي"


def odd(n, seed):
    """names of any kind: long ones, empty ones, other scripts, numbers, the same ones again and again"""
    r, s = random.Random(seed), Songs()

    def name(most):
        k = r.randrange(9)
        if k < 3:
            return " ".join(r.choice(lt.WORDS) for _ in range(r.randint(1, 6)))[:most]
        if k < 5:
            return "".join(r.choice(LETTERS + " 'aBc09.-") for _ in range(r.randint(1, 60)))
        if k < 7:
            return f"{r.choice(('The ', '', 'the ', 'THE'))}{r.choice(lt.WORDS)} {r.randrange(200)}"
        return "" if k == 7 else f"{r.randrange(10 ** r.randint(1, 12))} {r.choice(lt.WORDS)}"
    artists, albums, genres = ([name(60) for _ in range(n // k + 2)] for k in (9, 6, 40))
    k = 0
    while len(s.all) < n:
        folder = "/".join(f"{r.choice(lt.WORDS)} {r.randrange(40)}" for _ in range(r.randint(0, 5)))
        for i in range(r.choice((1, 2, 9, 14))):
            one = f"{k:05} {r.choice(('', lt.LONG[:r.randrange(200)], 'The Artist - The Title', '7'))}"
            s.add(f"{folder}/{one}.mp3".lstrip("/"), name(200), r.choice(artists), r.choice(albums), r.choice(genres), r.randrange(300), r.choice(("", "", r.choice(artists))))
            k += 1
    return s


def as_on_a_computer(n, seed, **k):
    @check
    def f(way):
        s = odd(n, seed)
        with Player(f.__name__, way, s, **k) as p:
            p.on(OPEN + DONE + LEAVE, **FAST)
            assert p.said()[0] == len(s.all) == p.said()[2], (p.said(), len(s.all))
            have = right(p, s, new=True)
            p.on(OPEN + DONE + LEAVE, **FAST)
            assert p.said()[2:] == (0, True, True), p.said()
            right(p, s, "again", new=True)
            return f"{len(s.all)} songs, {len(have[0]) // 1024} KB of notes, {len(have[2]) // 1024} KB of lists"
    f.__name__ = f"as on a computer, {n} songs, seed {seed}, {k.get('fat', 32)}"


for i, n in enumerate((1, 2, 3, 7, 40, 63, 64, 65, 130, 400, 1500, *((5000,) if LONG_RUN else ()))):
    as_on_a_computer(n, SEED * 100 + i, **(dict(fat="ex") if i % 3 == 2 else dict(fat=16, size="1G") if i % 3 else {}))


def after(p, s, what, most=None, new=None):
    """opened, all is done, left: then its files have to be right. new: so many songs had to be read; or most: no more than these"""
    p.on(OPEN + DONE + LEAVE, **FAST)
    songs, _, n, _, whole = p.said()
    assert songs == len(s.all) and whole, (what, p.said(), len(s.all))
    assert (new is None or n == new) and (most is None or n <= most), (what, f"{n} songs read", new, most)
    right(p, s, what)
    return n


def onto(p, s, path, *said, **k):
    """another song, or another one in its place"""
    s.add(path, *said, **k)
    folder = ""
    for x in path.split("/")[:-1]:
        folder += "/" + x
        subprocess.run(["mmd", "-D", "s", "-i", p.card, "::/Music" + folder], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.put(f"/Music/{path}", s.all[path][0], p.card)


def changes(way, seed=SEED):
    """songs come and go, folders get other names, a song has other tags: only what is new is read, and all is as the computer would have it"""
    r = random.Random(seed)
    s = many(300, 10, seed)
    took = []
    with Player("changes", way, s) as p:
        after(p, s, "new", new=300)
        for i in range(24 if LONG_RUN else 8):
            k, new, what = i % 8, 0, ""
            paths = list(s.all)
            folder = r.choice(paths).rpartition("/")[0]
            if k in (0, 5):  # an album
                n = r.randint(1, 14)
                for t in range(n):
                    onto(p, s, f"New {i}/{t:02}.mp3", f"New title {r.randrange(99)}", r.choice(("Somebody else", s.all[paths[0]][2])), f"New {i}", "Rock", t + 1)
                new, what = n, f"an album of {n}"
            elif k in (1, 6):  # some are gone, also whole folders
                gone = r.sample(paths, r.randint(1, 9)) + [x for x in paths if k == 6 and x.startswith(folder + "/")]
                for path in dict.fromkeys(gone):
                    sh("mdel", "-i", p.card, f"::/Music/{path}")
                    del s.all[path]
                what = f"{len(set(gone))} are gone"
            elif k == 2:
                sh("mren", "-i", p.card, f"::/Music/{folder}", f"Renamed {i}")
                new = sum(x.startswith(folder + "/") for x in paths)
                s.all = {f"Renamed {i}/{x.rpartition('/')[2]}" if x.startswith(folder + "/") else x: y for x, y in s.all.items()}
                what = f"a folder of {new} has another name"
            elif k == 3:
                for path in r.sample(paths, 5):
                    onto(p, s, path, "Other title", "Another artist", "Another album", r.choice(("Pop", "Other genre")), 7)
                new, what = 5, "5 have other tags"
            elif k == 4:
                what = "nothing"
            else:  # all at once
                for path in r.sample(paths, 3):
                    sh("mdel", "-i", p.card, f"::/Music/{path}")
                    del s.all[path]
                for t in range(3):
                    onto(p, s, f"{folder}/zz {i} {t}.mp3", f"In between {t}", "Somebody", "In between", "Jazz", t)
                new, what = 3, "3 are gone, and 3 new ones are in a folder"
            after(p, s, f"step {i}, {what}", new=new)
            took.append(float(re.findall(r"READING: .*?, in exact order after (\d+)", p.out)[-1]) / 1000)
            after(p, s, f"step {i}, {what}, again", new=0)
    return "in order after " + ", ".join(f"{x:.1f}" for x in took) + " s"


check(changes)
if SEED != 83:  # there the first song of an album goes, and it was by somebody else than the others
    @check
    def changes_83(way):
        return changes(way, 83)


@check
def whose_album(way):
    """Beside each other the songs of an album belong to whoever made the first of them (struct note in bigtabs.h). So if that one goes, or is by
    somebody else now, or another one comes before it, those behind it need other notes, or the album would be there twice. Also if it is left
    meanwhile, and there are more changes before it can go on"""
    r, s, who = random.Random(SEED), many(40, 10, SEED), ("Ann Arbor", "Bob Berry", "Cat Cross", "Dan Dust")
    for folder in "0", "Mixed":  # the first one on the card, and the last one
        for t in range(1, 9):
            s.add(f"{folder}/{t:02}.mp3", f"Track {t}", who[t % 4], "One for all", "Pop", t)
    done, new, left = [], set(), 0

    def change(p, folder, what=""):
        i = len(done)
        there = [f"{folder}/{name.decode()}" for name, *_ in tree(p.card)[b"/Music/" + folder.encode()]]  # as they lie there
        path = there[0] if what or r.random() < .4 else r.choice(there)
        what = what or r.choice(("goes", "another artist", "another artist", "another album", "the album", "a new one"))
        if what == "goes" and len(there) > 2:
            sh("mdel", "-i", p.card, f"::/Music/{path}")
            del s.all[path]
            new.discard(path)
        else:
            if what in ("goes", "a new one"):
                path = f"{folder}/{i + 10}.mp3"
            title = "Track " + "I" * (i + 1)  # a file as long as before, and written in the same moment, would be the same one
            onto(p, s, path, title, r.choice(who), "Another one" if what == "another album" else "One for all", "Pop", i % 20, r.choice(("", "", "Various Artists")))
            new.add(path)
        done.append(f"{path}: {what}")

    with Player("whose album", way, s) as p:
        after(p, s, "new", new=56)
        for i in range(40 if LONG_RUN else 14):
            change(p, r.choice(("0", "Mixed")) if i > 1 else ("0", "Mixed")[i], "" if i > 1 else "goes")
            if i % 3 == 2:
                p.on(OPEN + f"wait:{r.randrange(10, 400)}," + LEAVE, **FAST)
                left += not p.said()[4]
                change(p, r.choice(("0", "Mixed")))
            after(p, s, ", ".join(done), **{"most" if i % 3 == 2 else "new": len(new)})
            new.clear()
            after(p, s, ", ".join(done) + ", again", new=0)
    return f"{len(done)} changes, left {left} times before it was done"


@check
def the_power_goes(way):
    """at any moment while it writes: next time all is right, hardly any song is read again, and the card is in order"""
    s = many(200, 8, SEED + 1)
    r = random.Random(SEED)
    reads = []
    with Player("power", way, s) as p:
        keep, blank = Path(f"{p.base}.keep"), image(Path(f"{p.base}.blank"))
        for first in (True, False):  # while everything is new, and after changes
            sh("cp", "--sparse=always", p.card, keep)
            p.on(OPEN + DONE + LEAVE, **FAST)
            writes = int(re.search(r"(\d+) card writes", p.out)[1])
            last = range(max(1, writes - 14), writes + 1)  # the new files take the place of the old ones
            for n in sorted({*last, *r.sample(range(1, writes + 1), min(writes, 200 if LONG_RUN else 25))}):
                sh("cp", "--sparse=always", keep, p.card)
                p.on(f"swap:{n}={blank}," + OPEN + DONE + "wait:200", fails=True, **FAST)
                lt.check_disk(p.card, f"write {n} of {writes}", cut=True)
                if n % 3 == 0:  # and other songs come before it can go on
                    were = dict(s.all)
                    sh("mdel", "-i", p.card, f"::/Music/{(gone := r.choice(list(s.all)))}")
                    del s.all[gone]
                    onto(p, s, f"Later/{n}.mp3", f"Later {n}", "Someone", "Later", "Pop", 1)
                reads.append(after(p, s, f"write {n} of {writes}, {'new' if first else 'changed'}"))
                after(p, s, f"write {n}, again", new=0)
                if n % 3 == 0:
                    s.all = were
            if first:
                sh("cp", "--sparse=always", keep, p.card)
                after(p, s, "before the changes")
                for path in r.sample(list(s.all), 9):
                    sh("mdel", "-i", p.card, f"::/Music/{path}")
                    del s.all[path]
                for t in range(6):
                    onto(p, s, f"0 New/{t}.mp3", f"New {t}", "Somebody", "New", "Jazz", t)
    return f"{writes} writes for changes; afterwards {', '.join(map(str, reads))} songs were read"


@check
def left_and_gone_on(way):
    """it is left at any moment, again and again, and goes on where it was"""
    s = many(700, 12, SEED + 2)
    r = random.Random(SEED)
    with Player("left", way, s) as p:
        n = reads = 0
        while True:
            p.on(OPEN + f"wait:{r.randrange(100, 1200)}," + LEAVE, OLD_NOTES=0, **FAST)  # what is not in the tables yet is not old
            n, reads = n + 1, reads + p.said()[2]
            if p.said()[4]:
                break
            assert n < 200
        assert reads < 700 + 130 * n, (reads, n)
        after(p, s, "at last", new=0)
    return f"opened {n} times, {reads} songs read"


@check
def come_and_gone(way):
    """songs are exchanged again and again: what is known of those that are gone does not fill the card, and that is no reason to read all others again
    each time"""
    s, songs, sizes = many(60, 6, SEED), [], []
    with Player("exchanged", way, s) as p:
        for i in range(12):
            for path in list(s.all)[:20]:
                sh("mdel", "-i", p.card, f"::/Music/{path}")
                del s.all[path]
            for k in range(20):
                onto(p, s, f"Round {i}/{k}.mp3", f"Song {k} of {i}", f"Artist {i}", f"Album {k // 7} of {i}", "Rock", k % 7 + 1)
            for _ in range(2):
                p.on(OPEN + DONE + LEAVE, OLD_NOTES=0, **FAST)
                songs.append(p.said()[2])
            compare(p, s, what=f"round {i}")
            right(p, s, f"round {i}")
            sizes.append(len(read(p, "SNG")))
        assert max(sizes) < 60 * 200 * 5 and songs.count(0) > 6 and songs.count(20) > 6, (sizes, songs)
    return f"read {', '.join(map(str, songs))}; notes {', '.join(str(x // 1000) for x in sizes)} KB"


@check
def on_show_meanwhile(way):
    """while the songs are read and sorted, what is on show is what a whole redraw gives: the numbers of new tables come at once, and the last line stays until
    it is renewed"""
    cards = [dict(SECTOR=n * r, WRITE=n, EACH=5 * n) for n in (200, 400, 700) for r in (1, 2, 4)]
    with Player("meanwhile", way, many(400, 10, SEED + 3)) as p:
        keep = Path(f"{p.base}.keep")
        sh("cp", "--sparse=always", p.card, keep)
        for cost in cards if LONG_RUN else random.Random(SEED).sample(cards, 4):
            for before in ("", "down,wait:200,", lt.ALBUMS):
                sh("cp", "--sparse=always", keep, p.card)
                p.on(OPEN + before + DONE + "wait:600", REDRAW=1, **cost)


def beside(kind, name, **cost):
    @check
    def f(way):
        s = many(240, 10, 9)
        s.add(f"000/1.{kind}", make=lambda x: lt.sound(kind))
        s.all[f"000/1.{kind}"] = (lt.sound(kind), "1", "Unknown", "000", "Unknown", 1)
        any_key = dict(KEYS="1,3,4,4,3,1,4", SEED=SEED, SONGS=1, CARD=0, **cost)  # none of them chooses another song, or leaves the program; and the card stays in
        look = "rand:120,gaps:0,"
        with Player(f"beside {kind}", way, s) as p:
            p.on(lt.PLAYING + look + DONE + look + DONE + "gaps:0," + "back,wait:400," * 5 + "wait:100", **any_key)
            assert lt.played(p.out) == [""], lt.played(p.out)
            right(p, s, "new")
            for path in list(s.all)[7:12]:
                sh("mdel", "-i", p.card, f"::/Music/{path}")
                del s.all[path]
            for t in range(14):
                onto(p, s, f"New/{t:02}.mp3", f"New title {t}", "Somebody else", "New", "Rock", t + 1)
            p.on(lt.PLAYING + look + DONE + look + "gaps:0," + "back,wait:400," * 5 + "wait:100", **any_key)
            assert lt.played(p.out) == [""] and p.said()[2] == 14, (lt.played(p.out), p.said())
            right(p, s, "changed")
    f.__name__, f.__doc__ = f"beside a song, {name}", """the first reading, the tables of all songs, and later those that have come and gone, while a song
    plays that takes all there is: it has no gap, whatever somebody looks at"""


beside("flac", "as measured", **SLOW)
beside("flac", "a slow card", SECTOR=3000, DRAW=14000, CPU=140)
beside("mp3", "a card slow to write", SECTOR=1000, WRITE=4000, EACH=0, DRAW=14000, CPU=140)
beside("m4a", "a card that needs 60 ms for each write", SECTOR=1000, WRITE=0, EACH=60000, CPU=140)


@check
def a_transfer_fails(way):
    """the card fails once, whenever that is, and is started anew: all is there afterwards, what is on show is right again, and no song is read twice for it"""
    s, r = many(300, 9, SEED + 5), random.Random(SEED)
    here = "wait:1500,forget," + lt.UP + "wait:300,texts,"
    look = lt.ARTISTS + lt.DOWN * 5 + lt.PLAY + lt.DOWN + lt.BACK * 2 + TITLES + lt.NEXT * 4 + here + lt.BACK + lt.ALBUMS + lt.DOWN * 9 + here + lt.PLAY + here

    titles = "|".join(["", *dict.fromkeys(sorted((x[1] for x in s.all.values()), key=lt.words)), ""])  # each once, as in what the simulator prints

    def seen(p):
        return [x.strip("|").split("||") for x in re.findall("^texts (.*)$", p.out, re.M)]
    with Player("fails", way, s) as p:
        keep, reads = Path(f"{p.base}.keep"), []
        sh("cp", "--sparse=always", p.card, keep)
        for n in r.sample(range(1, 700), 200 if LONG_RUN else 25):
            sh("cp", "--sparse=always", keep, p.card)
            p.on(OPEN + f"once:{n}," + DONE + LEAVE, **FAST)
            assert "still to fail" not in p.out, n
            reads.append(p.said()[2])
            compare(p, s, what=f"transfer {n} fails")
            right(p, s, f"transfer {n} fails")
        assert max(reads) < 2 * 300 and sum(reads) < 1.5 * 300 * len(reads), reads
        p.on(OPEN + DONE + "once:9999," + look + LEAVE, **FAST)
        want, most = seen(p), 9999 - int(re.search(r"a transfer is still to fail: (\d+)", p.out)[1])
        for n in r.sample(range(1, most), min(most - 1, 100 if LONG_RUN else 20)):
            p.on(OPEN + DONE + f"once:{n}," + look + "wait:300," + DONE + lt.BACK * 8 + "play,wait:400,play,wait:500,expect:screen=12," + look + LEAVE, STEPS_TOLD=1, **FAST)
            is_ = seen(p)
            assert "still to fail" not in p.out and is_[3:] == want and p.said()[2] == 0 and "MAKES" not in p.out, (n, is_, want, p.said())
            for x, y in zip(is_, want):  # one button may have done nothing, so another letter is on show; but then all of its page
                assert x == y or x[0] != y[0] or (x[0] == "Songs" and "|".join(["", *x[1:-1], ""]) in titles), (n, x, y)  # the last one is the artist of the chosen song
            right(p, s, f"transfer {n} of {most} fails, on a page")
    return f"{', '.join(map(str, reads))} songs read; {most} transfers for the pages"


@check
def nothing_can_be_written(way):
    """a card that has become one to read only, and does not say so: what is known stays on show and plays, and it says why new songs are missing"""
    s = many(300, 9, SEED + 6)
    with Player("only read", way, s) as p:
        after(p, s, "before")
        old = {name: read(p, name) for name in FILES}
        known = [x[1] for x in s.all.values()]
        onto(p, s, "New/1.mp3", "A new one", "Somebody", "New", "Rock")
        p.on("readonly:1," + OPEN + DONE + "wait:600,texts," + TITLES + "wait:300," + lt.PLAY + DONE + "wait:900,texts,expect:screen=100," + lt.NEXT * 3 + "gaps:0", SONGS=1, **FAST)
        first, playing = re.findall("^texts (.*)$", p.out, re.M)
        assert "|Can't write to card|" in first and "|300|" in first and "|1 / " in playing and " / 256|" in playing, (first, playing)
        is_ = lt.played(p.out)
        assert len(is_) >= 4 and is_ == sorted(known, key=lt.words)[:len(is_)], is_
        assert {name: read(p, name) for name in FILES} == old
        after(p, s, "it can be written again", new=1)


def hurt(p, r, name, data, how):
    """that file with a part of it missing, one or many wrong bits, or a wrong or empty piece"""
    d = bytearray(data)
    if how == 0:
        del d[r.randrange(len(d)):]
    elif how < 3:
        for _ in range(1 if how == 1 else 300):
            d[r.randrange(len(d))] ^= 1 << r.randrange(8)
    else:
        k = r.randrange(len(d))
        d[k:k + 512] = r.randbytes(len(d[k:k + 512])) if how == 3 else bytes(len(d[k:k + 512]))
    p.put(f"/A02OS.{name}", bytes(d))


@check
def damaged_files(way):
    """whatever stands in its files: nothing stops, and what is seen to be wrong is made anew"""
    r, s = random.Random(SEED + 4), many(150, 10, SEED + 4)
    with Player("hurt", way, s) as p:
        p.on(OPEN + DONE + LEAVE, **FAST)
        good = {name: x for name in FILES if (x := read(p, name)) is not None}
        for i in range(120 if LONG_RUN else 20):
            for name in FILES:
                subprocess.run(["mdel", "-i", p.card, f"::/A02OS.{name}"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for name, data in good.items():
                p.put(f"/A02OS.{name}", data)
            name = r.choice(list(good))
            hurt(p, r, name, good[name], i % 5)
            for keys in (OPEN, OPEN + DONE):
                lt.anything(p, 120, SEED * 1000 + i, keys, CARD=0, KEYS="1,2,3,4,6,6,5,4,3,6", **FAST)
        for name in FILES:
            subprocess.run(["mdel", "-i", p.card, f"::/A02OS.{name}"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # songs that nobody can find by what stands there: as soon as a page shows one of them all is made anew
        lists = list(good.values())[2]
        for name, data in good.items():
            p.put(f"/A02OS.{name}", data)
        d, (at, n) = bytearray(lists), fm.struct.unpack_from("<II", lists, 68 + 8 * fm.ORDER.index("titles"))
        for i in range(n):
            d[at * 8 + 32 * i + 31] ^= 1
        p.put("/A02OS." + list(good)[2], bytes(d))
        p.on(OPEN + DONE + TITLES + "wait:300," + DONE + LEAVE, **FAST)
        assert p.said()[2] == 0, p.said()
        right(p, s, "titles that are not there")


@check
def damaged_meanwhile(way):
    """the same with files that are half made, for the first time or for songs that have come and gone: it goes on with them, and comes to an end"""
    r, s = random.Random(SEED + 6), many(150, 10, SEED + 4)
    with Player("hurt meanwhile", way, s) as p:
        keep, blank = Path(f"{p.base}.keep"), image(Path(f"{p.base}.blank"))
        for first in (True, False):
            sh("cp", "--sparse=always", p.card, keep)
            p.on(OPEN + DONE + LEAVE, **FAST)
            writes = int(re.search(r"(\d+) card writes", p.out)[1])
            for i in range(100 if LONG_RUN else 15):
                sh("cp", "--sparse=always", keep, p.card)
                p.on(f"swap:{r.randrange(3, writes + 1)}={blank}," + OPEN + DONE + "wait:200", fails=True, **FAST)
                there = {name: x for name in FILES if (x := read(p, name))}
                if there:  # the first time the card may have gone before the first of them was made
                    name = r.choice(list(there))
                    hurt(p, r, name, there[name], i % 5)
                lt.anything(p, 60, SEED * 1000 + i, OPEN + DONE, CARD=0, KEYS="1,2,3,4,6,6,5,4,3,6", **FAST)
            if first:
                sh("cp", "--sparse=always", keep, p.card)
                p.on(OPEN + DONE + LEAVE, **FAST)
                for path in r.sample(list(s.all), 9):
                    sh("mdel", "-i", p.card, f"::/Music/{path}")
                    del s.all[path]
                for t in range(14):
                    onto(p, s, f"0 New/{t}.mp3", f"New {t}", f"Somebody {t % 3}", "New", "Jazz", t)


@check
def some_files_gone(way):
    """a listener deletes some of its files, or all: what is missing is made anew, and what is still there from before is not taken for newer"""
    s = many(150, 10, SEED + 6)
    with Player("gone", way, s) as p:
        after(p, s, "the first time")
        for i, folder in enumerate(("Fresh", next(iter(s.all)).rpartition("/")[0])):  # behind all others, and in between
            onto(p, s, f"{folder}/Fresh {i}.mp3", f"Fresh {i}", "Somebody", "Fresh", "Pop", i + 1)
            after(p, s, "one more", new=1)
        good = {name: x for name in FILES if (x := read(p, name)) is not None}
        assert len(good) == len(FILES), list(good)
        every = range(1, 1 << len(good))
        for which in every if LONG_RUN else {1, 6, 56, *random.Random(SEED).sample(every, 9)}:
            gone = [name for i, name in enumerate(good) if which >> i & 1]
            for name, data in good.items():
                subprocess.run(["mdel", "-i", p.card, f"::/A02OS.{name}"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if name not in gone:
                    p.put(f"/A02OS.{name}", data)
            after(p, s, f"without {', '.join(gone)}", most=0 if not {"SNG", "WK1", "WK2"} & set(gone) else None)


@check
def nearly_full(way):
    """a card without room for its files, or only for some of them: then it shows the songs that it could sort and says why, or the small
    program shows all of them, and nothing is left of what was begun"""
    s, told = many(70, 5, 3), []
    want = s.names()
    for left in (0, 5, 12, 20, 28, 36, 44, 52, 60, 80, 120):
        with Player(f"full {left}", way, s, size="24M", fat=16, cluster=2048) as p:
            lt.fill(p.card, left)
            for again in range(2):
                p.on(OPEN + DONE + "texts," + LEAVE, **{**FAST, "LARGE": 16})
                large = "on the card" in p.out.rsplit("LIBRARY: ", 1)[1]
                if large and p.said()[0] < 70:
                    assert "The card is full" in p.out and p.said()[0] >= 16, (left, p.said(), p.out[-900:])
                    assert {n for n, *_ in p.lists["songs"]} <= {n for n, *_ in want["songs"]}, left
                else:
                    compare(p, s, what=f"{left} left")
                    assert "The card is full" not in p.out
                if large and p.said()[0] == 70:
                    right(p, s, f"{left} left")
                assert large or not [name for name in FILES if read(p, name) is not None], left
                told.append(f"{p.said()[0] if large else 'small'}")
            lt.check_disk(p.card, f"{left} left")
    assert {"small", "70"} < set(told), told
    return ", ".join(told)


@check
def few_and_many(way):
    """the small program hands over when there are more songs than it is for, and gets them back when most of them are gone"""
    s = many(60, 8, 1)
    gone = {path: s.all[path] for path in list(s.all)[15:]}
    with Player("few and many", way, s) as p:
        def look(large, what, new=None):
            p.on(OPEN + DONE + LEAVE, **{**FAST, "LARGE": 50})
            compare(p, s, what=what)
            assert ("on the card" in p.out.rsplit("LIBRARY: ", 1)[1]) == large, (what, p.out[-600:])
            assert new is None or p.said()[2] == new, (what, p.said())
            if large:
                right(p, s, what)
        look(True, "60 songs", 60)
        look(True, "again", 0)
        for path in gone:
            sh("mdel", "-i", p.card, f"::/Music/{path}")
            del s.all[path]
        look(False, "15 songs")
        look(False, "again", 0)
        for path, (_, *names) in list(gone.items())[:30]:
            onto(p, s, path, *names)
        look(False, "45 songs", 30)
        for path, (_, *names) in list(gone.items())[30:]:
            onto(p, s, path, *names)
        look(True, "60 songs once more")
        assert p.file("/LIBRARY.IDX")
        look(True, "again", 0)
        assert float(re.findall(r"READING: the first song after (\d+)", p.out)[-1]) < 400, p.out[-600:]  # the small one does not look first


@check
def handed_over(way):
    """the first time the small program begins, so that a few songs are there at once. Whenever it meets too many the other one goes on, with the light
    on the same row. Not while somebody is in a list with songs: that gets all of them. One that is still empty goes on in the other program"""
    s = many(150, 3 if SEED % 2 else 12, SEED + 7)
    now = OPEN.replace("play,wait:300,expect:screen=12,", "play,")
    rows = {"Artists": "", "Albums": lt.DOWN, "Songs": lt.UP * 2, "Search": lt.UP}
    with Player("handed over", way, s) as p:
        def look(keys, **cost):
            for name in ("LIBRARY.IDX", *(f"A02OS.{x}" for x in FILES)):
                subprocess.run(["mdel", "-i", p.card, "::/" + name], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p.on(now + keys + LEAVE, **{**SLOW, "LARGE": 40, **cost})
            assert "on the card" in p.out.rsplit("LIBRARY: ", 1)[1] and p.said()[0] == 150, (keys, p.said())
        for t in (0, 60, 120, 200, 300, 450, 700, 1100, 1800, 3000)[not LONG_RUN and SEED % 2::1 if LONG_RUN else 2]:
            for name, keys in rows.items():
                quick = keys.replace("wait:250", "wait:40")
                look(f"wait:{t}," + quick + DONE + lt.WAKE + f"expect:on={name},")
                look(f"wait:{t}," + quick + "play," + DONE + ("" if name == "Search" else f"expect:text={name}$,") + lt.WAKE + "back,wait:300," + DONE + lt.WAKE + f"expect:on={name},", LISTS=1)
        right(p, s, "all of it")


@check
def many_names(way):
    """few songs, but each has an artist and an album of its own: that is too much for the memory of the small program, and none is missing"""
    s, usual = Songs(), {**FAST, "LARGE": 2000}
    for i in range(1100):
        s.add(f"{i // 50}/{i:04}.mp3", f"Title {i}", f"Artist {i}", f"Album {i}", "Pop")
    with Player("many names", way, s) as p:
        for again in range(2):
            p.on(OPEN + DONE + "forget,wait:700,texts," + LEAVE, **usual)
            assert "Too many" not in p.out and p.said()[0] == 1100 and "on the card" in p.out.rsplit("LIBRARY: ", 1)[1], p.out[-600:]
            compare(p, s, what="again" if again else "at first")
            right(p, s)
        assert p.said()[2] == 0, p.said()
        for path in list(s.all)[100:]:  # few names: from now on the other one is enough
            sh("mdel", "-i", p.card, f"::/Music/{path}")
            del s.all[path]
        for _ in range(2):
            p.on(OPEN + DONE + LEAVE, **usual)
            compare(p, s, what="100 are left")
        onto(p, s, "0/new.mp3", "A new one", "Artist 7", "Album 7", "Pop")
        p.on(OPEN + DONE + LEAVE, **usual)
        compare(p, s, what="and a new one")
        assert "on the card" not in p.out.rsplit("LIBRARY: ", 1)[1] and not any(read(p, name) for name in FILES), p.out[-600:]


def by_the_computer(name, s, plain):
    @check
    def f(way): computer(s(), plain)
    f.__name__ = f"by the computer, {name}"


def computer(s, plain):
    """what `nocturne lists` writes: the player takes it as it is, reads no song again and writes nothing. And the computer opens only songs that
    are new, whoever wrote the files before, and keeps what they say about the songs in the player itself"""
    mine = many(40, 8, SEED + 5)
    with Player("by the computer", "both", mine, s) as p:
        def files():
            return {f"A02OS.{name}": x for name in FILES if (x := read(p, name)) is not None}

        def computer(new):
            """as the command does it. new: so many songs it has to open"""
            there = files()
            songs, opened, made = fm.make(Listed(tree(p.card), s, b"/"), there)
            assert opened == new, (opened, new)
            for name in there if made else ():
                sh("mdel", "-i", p.card, "::/" + name)
            for name, data in made.items():
                p.put("/" + name, data, p.card)
            return songs, made

        def player(new, what):
            p.on(OPEN + DONE + LEAVE, **FAST)
            assert p.said()[2] == new and p.said()[0] == len(s.all) + len(mine.all), (what, p.said())
            if plain:
                compare(p, mine, s, what=what)
        songs, _ = computer(len(s.all))
        assert songs == len(s.all)
        player(len(mine.all), "the player's own songs come to it")
        assert computer(0)[1] == {}, "the computer has nothing to do after the player"
        for k in range(25):
            onto(p, s, f"Added/{k:02}.mp3", f"Added {k}", "Someone new", "Added", "Rock", k + 1)
        for path in list(s.all)[100:110]:
            sh("mdel", "-i", p.card, f"::/Music/{path}")
            del s.all[path]
        songs, _ = computer(25)
        assert songs == len(s.all) + len(mine.all)
        there = files()
        player(0, "songs came and went, and the computer knows them")
        assert files() == there and computer(0)[1] == {}, "nobody has anything to do"
        for k in range(25, 40):
            onto(p, s, f"Added/{k:02}.mp3", f"Added {k}", "Someone new", "Added", "Rock", k + 1)
        player(15, "more of them, and the player finds them")
        assert computer(0)[1] == {}


by_the_computer("usual names", lambda: many(400, 10, SEED + 6), True)
by_the_computer("odd names", lambda: odd(400, SEED + 6), False)


if __name__ == "__main__":
    only = " ".join(sys.argv[1:])
    jobs = [c for c in checks if only in f"{c[0].__name__.replace('_', ' ')}, {c[1]}"]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "6"))) as ex:
        ok = True
        for good, text in ex.map(lt.run, jobs):
            print(text, flush=True)
            ok &= good
    sys.exit(not ok or not jobs)
