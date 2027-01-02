#!/usr/bin/env python3
"""What plays after the last song of a folder, and before the first: the next folder and the one before, in random trees on a card, in the
player itself, and on both; in order and shuffled, by itself and with the keys; when the card goes away or a folder has nothing to play.
folders_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import random
import re
import sys
from functools import cmp_to_key
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parent.parent / "tools"))
from cards import BYTE, D, DELETE, SEED, card, every, heard, own, put, run, settings, song, titles
from rows import ENTRY
from storage import LEVELS, legal, legal_folders

NAMES = ["a", "A b", "b", "Zoe", "1", "01 x", "2 x", "10 x", "9 x", "x 2", "x 10", "abc", "100", "X y", "Music", "REC", "Style", "Ünïcödé", "Éa", "books", "Photos", "Videos"]


def cmp_names(x, y):
    """as name_cmp() in library.c: numbers by their value, letters without size and accents"""
    def parts(s):
        s = s.translate(str.maketrans("ÜïöéÉ", "UioeE")).replace("ü", "u")
        return [(48, len(p.lstrip("0")), p.lstrip("0")) if p[0].isdigit() else (ord(p.upper()), 0, "") for p in re.findall(r"[0-9]+|.", s, re.A)]
    a, b = (parts(x), x.encode()), (parts(y), y.encode())
    return (a > b) - (a < b)


def by_name(items, name):
    return sorted(items, key=cmp_to_key(lambda p, q: cmp_names(name(p), name(q))))


class Tree:
    """what is at the top of the four places for songs: {path of a folder: {name of a song: its number}}, in the order in which Music shows it"""
    ROOTS = ["/Music", "", "1:/Music", "1:"]  # by their numbers in library.c

    def __init__(self, r, roots, most=40, deep=3):
        self.songs, self.n = {}, 0
        self.r, self.folders = r, []
        for s in roots:
            self.fill(self.ROOTS[s], deep, s)
        self.most = most

    def fill(self, path, deep, root=-1):
        r = self.r
        for name in r.sample(NAMES, r.choice([0, 0, 1, 2, 3] if root < 0 else [0, 0, 1, 2])):
            self.n += 1
            self.songs[f"{path}/{name}.mp3"] = self.n
        if not deep:
            return
        below = {}
        for name in r.sample(NAMES, r.choice([0, 0, 1, 2] if root < 0 else [1, 2, 3])):
            if not (root in (1, 3) and name in ("Music", "REC", "Style")):
                below.setdefault(name.upper(), name)
        for name in below.values():
            self.folders.append(f"{path}/{name}")
            self.fill(f"{path}/{name}", deep - 1)

    def order(self):
        """[(folder or "" for the songs beside the folders, [numbers])]: a folder's own songs, then what is in it"""
        out = []

        def here(paths):
            return [n for _, _, n in sorted(((p.rpartition("/")[2], s, n) for s, d in enumerate(paths) if d is not None for p, n in self.songs.items() if p.rpartition("/")[0] == d),
                                            key=cmp_to_key(lambda a, b: cmp_names(a[0], b[0]) or a[1] - b[1]))]

        def go(path):
            if mine := here([path]):
                out.append((path, mine))
            for f in by_name([f for f in self.folders if f.rpartition("/")[0] == path], lambda f: f.rpartition("/")[2]):
                go(f)

        if mine := here(self.ROOTS):
            out.append(("", mine))
        tops = [(f.rpartition("/")[2], self.ROOTS.index(f.rpartition("/")[0]), f) for f in self.folders if f.rpartition("/")[0] in self.ROOTS
                and f.upper().removeprefix("1:") not in ("/BOOKS", "/PHOTOS", "/VIDEOS")]
        for *_, f in sorted(tops, key=cmp_to_key(lambda a, b: cmp_names(a[0], b[0]) or a[1] - b[1])):
            go(f)
        return out


def storages(name, tree, secs, extra={}):
    """the card and the player's own storage"""
    files = {p: song(n, secs) for p, n in tree.songs.items()} | extra
    files |= {f"{f}/x.txt": b"nothing to hear" for f in tree.folders if not any(p.startswith(f + "/") for p in files)}
    c, b = D / f"{name}.img", D / f"{name}.own"
    on_card = {p: d for p, d in files.items() if p[1] != ":"}
    own(b, {p: d for p, d in files.items() if p[1] == ":"})
    if on_card:
        card(c, on_card, random.Random(name).choice(["fat32", "exfat"]))
    return c if on_card else "none", {"BUILTIN": b, "BUILTIN_WRITE": 0}


def play(tree, first, order, img, env, steps, **more):
    """switched on in this order of play, with song number `first` as the one to go on with: what was played, and all that was said"""
    path = next(p for p, n in tree.songs.items() if n == first)
    root = path.count("/") == 1  # its folder is "/" then, or "1:/"
    put(env["BUILTIN"], {"1:/A02OS.CFG": settings(BYTE[order], path.replace("/", "//") if root else path)}, True)
    out = run(img, f"wait:3500,play,{steps}", **env, **more)
    return titles(out), out


def tree_of(seed, where):
    r = random.Random(f"{where}{seed}")
    while True:
        t = Tree(r, {"card": (0, 1), "own": (2, 3), "both": (0, 1, 2, 3)}[where])
        if 3 < len(t.order()) and 6 < t.n < 40:
            return r, t


def goes_on(seed, where):
    """by itself, from a song somewhere to the very last one, and then it is over"""
    r, t = tree_of(seed, where)
    want = [n for _, songs in t.order() for n in songs]
    first = r.choice(want[:len(want) // 2])
    want = want[want.index(first):]
    c, env = storages(f"on{where}{seed}", t, .3)
    got, _ = play(t, first, (0, "off"), c, env, f"wait:{len(want) * 900 + 6000},expect:quiet")
    assert got == want, (got, want, t.order())
    return f"({len(t.folders)} folders, {len(want)} of {t.n} songs)"


def with_keys(seed, where):
    """Next to the very end, where it stays in the last folder, and all the way back"""
    r, t = tree_of(seed, where)
    folders = [songs for _, songs in t.order()]
    want = [n for songs in folders for n in songs]
    c, env = storages(f"keys{where}{seed}", t, 20)
    number = {n: (n, songs.index(n) + 1, len(songs)) for songs in folders for n in songs}  # as it stands on the screen
    redraw = {"REDRAW": 1} if seed % 2 else {}
    got, out = play(t, want[0], (0, "off"), c, env, "wait:900,texts" + ",next,wait:900,texts" * len(want) + ",gaps:0", **redraw)
    assert got == [*want, folders[-1][0]] and heard(out) == [number[n] for n in got], (got, want, heard(out), t.order())
    got, out = play(t, want[-1], (0, "off"), c, env, "wait:900,texts" + ",prev,wait:900,texts" * len(want) + ",gaps:0", **redraw)
    assert got == [*want[::-1], folders[0][-1]] and heard(out) == [number[n] for n in got], (got, want, heard(out), t.order())


def shuffled(seed, where):
    """each folder's songs in an order of its own, but the folders one after the other"""
    r, t = tree_of(seed, where)
    order = t.order()
    at = r.randrange(len(order) // 2)
    first, want = r.choice(order[at][1]), [songs for _, songs in order[at:]]
    c, env = storages(f"mixed{where}{seed}", t, .3)
    got, _ = play(t, first, (1, "off"), c, env, f"wait:{sum(map(len, want)) * 900 + 6000},expect:quiet")
    assert got[0] == first, (got, want)
    for songs in want:
        assert sorted(got[:len(songs)]) == sorted(songs), (got, songs, want)
        got = got[len(songs):]
    assert not got, got


def shuffled_keys(where):
    """Next, when all songs of a folder had their turn: the next folder. In the last one a new round begins"""
    r, t = tree_of(9, where)
    folders = [songs for _, songs in t.order()]
    c, env = storages(f"mixedkeys{where}", t, 20)
    got, _ = play(t, folders[0][0], (1, "off"), c, env, "wait:900" + ",next,wait:900" * (sum(map(len, folders)) + 2) + ",gaps:0")
    for songs in folders:
        assert sorted(got[:len(songs)]) == sorted(songs), (got, songs, folders)
        got = got[len(songs):]
    assert len(got) == 3 and set(got) <= set(folders[-1]), got


class Folders(Tree):
    """these ones: {path: numbers of its songs}"""

    def __init__(self, folders):
        self.folders = [f for f in folders if f not in self.ROOTS]
        self.songs = {f"{f}/{n:02}.mp3": n for f, songs in folders.items() for n in songs}
        self.n = len(self.songs)


def pulled(ms):
    """the card goes away while the last song of a folder plays, or right behind it: as long as that song is not over nothing of the player's
    own begins, and with the card back it goes on"""
    t = Folders({"/Music/A": [1, 2], "1:/Music/B": [3], "/Music/C": [4]})
    c, env = storages(f"out{ms}", t, 6)
    got, out = play(t, 2, (0, "off"), c, env, f"wait:{ms},state,cardout,wait:9000,expect:quiet,cardin,wait:12000,state")
    over = " 2 6 of 6 s" in out.split("card in")[0]
    assert got in ([2], [2, 2, 3, 4], [2, 2, 3]) or (ms > 5800 and got == [2, 3]), (over, out)


def deleted(only):
    """the last song of a folder is deleted while it plays, or the only one: the next folder goes on, and Back leads there"""
    t = Folders({"/Music/A": [1] if only else [0, 1], "/Music/B": [2, 3]})
    c, env = storages(f"deleted{only}", t, 20)
    got, out = play(t, 1, (0, "off"), c, env, "wait:900," + DELETE + "expect:text=Deleted$,wait:2600,expect:screen=100,texts,gaps:0")
    assert got == [1, 2] and heard(out) == [(2, 1, 2)], out


def damaged():
    """folders with nothing but files that cannot be played are passed; when there are too many of them it is over"""
    t = Folders({"/Music/A": [1], "/Music/B": [], "/Music/C": [2, 3], "/Music/D": [4], "/Music/E": [5], "/Music/F": [6], "/Music/G": [7]})
    bad = {f"/Music/B/{n}.mp3": b"no music" * 500 for n in range(3)}
    c, env = storages("bad", t, 1, bad)
    got, _ = play(t, 1, (0, "off"), c, env, "wait:30000,expect:quiet")
    assert [n for n in got if n] == [1, 2, 3, 4, 5, 6, 7], got
    c, env = storages("bad2", t, 1, bad | {f"/Music/{f}/{n:02}.mp3": b"no music" * 500 for f, n in (("D", 4), ("E", 5), ("F", 6))})
    got, _ = play(t, 1, (0, "off"), c, env, "wait:30000,expect:quiet")
    assert [n for n in got if n] == [1, 2, 3], got


def long_paths(shift):
    """a folder whose path is too long for the player is not entered; the others are"""
    a, b = "a" * 120, "b" * (120 + shift)
    t = Folders({"/Music/1": [1], f"/Music/2/{a}/{b}": [2], f"/Music/2/{a}/c": [3], "/Music/3": [4]})
    c, env = storages(f"long{shift}", t, .5)
    got, _ = play(t, 1, (0, "off"), c, env, "wait:9000,expect:quiet")
    assert got == ([1, 2, 3, 4] if len(f"/Music/2/{a}/{b}") < 256 else [1, 3, 4]), (got, len(f"/Music/2/{a}/{b}"))


def longest(what):
    """names of 255 letters, the most that a card can have, of songs, folders or playlists, more than have room at once: every row can be reached"""
    def name(n, end=""):
        return f"{n:04} ".ljust(255 - len(end), "x") + end
    many = 60
    t = Folders({"/Music/A": [1], **({f"/Music/{name(n)}": [n] for n in range(2, many)} if what == "folders" else {})})
    if what == "songs":
        t.songs |= {f"/Music/A/{name(n, '.mp3')}": n for n in range(2, many)}
    c, env = storages(f"longest{what}", t, 20, {f"/Music/{name(n, '.m3u')}": b"A/01.mp3" for n in range(2, many)} if what == "lists" else {})
    inside = "play,wait:900," if what == "songs" else ""  # there "01" comes first, else the folder A behind all others
    then = "expect:screen=1," if what == "folders" else "play,wait:900,play,wait:900,expect:screen=100,"  # the path would be too long
    out = run(c, f"wait:3500,play,wait:900,expect:screen=1,{inside}texts" + ",down,wait:300,texts" * (many + 2) + ",m,wait:300,texts" * (many + 2)
              + f",play,wait:900,{then}gaps:0", **env)
    seen = {int(n) for n in re.findall(r"\b00(\d\d) x", out)}
    assert seen == set(range(2, many)), (sorted(set(range(2, many)) - seen), out[-1500:])


def deepest(drive):
    """as many folders in each other as a computer makes when it adds songs, with names as long as it makes them (tools/storage.py), and a song in each:
    all have their turn, by themselves, shuffled and with the keys"""
    t, folders = Folders({}), legal_folders([f"{n} " + "folder " * 30 for n in range(LEVELS)])
    t.songs = {"/".join((f"{drive}/Music", *folders[:n + 1], legal(f"{n} " + "a long name " * 20))) + ".mp3": n for n in range(LEVELS)}
    assert max(map(len, t.songs)) > 255
    c, env = storages(f"deepest{drive[:1]}", t, .3)
    for shuffle in 0, 1:
        got, _ = play(t, 0, (shuffle, "off"), c, env, f"wait:{LEVELS * 900 + 6000},expect:quiet")
        assert got == [*range(LEVELS)], (shuffle, got)
    c, env = storages(f"deepkeys{drive[:1]}", t, 20)
    got, _ = play(t, 0, (0, "off"), c, env, "wait:900" + ",next,wait:900" * (LEVELS - 1) + ",prev,wait:900" * (LEVELS - 1) + ",gaps:0")
    assert got == [*range(LEVELS), *range(LEVELS - 1)[::-1]], got


def nothing_more(n):
    """behind the last song there are only folders with other things, many of them: the search for another one ends soon"""
    t = Folders({"/Music/A": [1], "/DCIM": []})
    c, env = storages(f"none{n}", t, 2, {f"/DCIM/Holiday number {i:04}/1.jpg": b"x" for i in range(n)})
    got, out = play(t, 1, (0, "off"), c, env, "wait:1000" + ",wait:100,state" * 120 + ",play,wait:900,state")
    ended = [int(ms) for ms, how in re.findall(r"^(\d+) ms: .*(playing|stopped)$", out, re.M) if how == "stopped"][0]
    began = [int(ms) for ms, sec in re.findall(r"^(\d+) ms: 1 (\d) of", out, re.M) if sec == "1"][0]
    assert got == [1, 1] and ended - began < 6500, (got, ended - began, out[-500:])
    return f"(over {ended - began - 1000} ms after the song)"


def passed_by(n):
    """what somebody has saved from a phone lies between two folders with songs, as hundreds of others: after two seconds in there the
    music goes on behind it, and with Prev in front of it"""
    t = Folders({"/Abba": [1], "/Backup": [], "/Music/Zappa": [2]})
    c, env = storages(f"by{n}", t, 5, {f"/Backup/Holiday number {i:04}/1.jpg": b"x" for i in range(n)})
    got, out = play(t, 1, (0, "off"), c, env, "wait:4500" + ",wait:100,state" * 25)
    at = {n + sec: int(ms) for ms, n, sec in re.findall(r"^(\d+) ms: (\d) (\d) of", out, re.M)[::-1]}  # when each second was there first
    quiet = at["20"] - at["14"] - 1000
    assert got == [1, 2] and quiet < 3000, (got, at)
    back, _ = play(t, 2, (0, "off"), c, env, "wait:900,prev,wait:4000")
    assert back == [2, 1], back
    return f"(quiet for {quiet} ms)"


def own_places(drive):
    """no song leads to those in the folders for books, photos and videos, also while these are on the screen; but what is read aloud goes on"""
    t = Folders({f"{drive}/{f}": [i] for i, f in enumerate(("Abba", "Books/One", "Books/Two", "Photos/x", "Videos/y", "Zappa"))})
    c, env = storages(f"places{drive[:1]}", t, 5, {f"{drive}/{f}/2/1.jpg": b"x" for f in ("Photos", "Videos")})
    for first, want in ((0, [0, 5]), (1, [1, 2, 5])):
        assert (got := play(t, first, (0, "off"), c, env, "wait:18000,expect:quiet")[0]) == want, (got, want)
    for kind in ("photos", "videos", "books"):
        way = "back,wait:300,next,wait:120,play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY[kind]  # Home begins with what plays, beside More
        got, out = play(t, 0, (0, "off"), c, env, f"wait:300,{way}play,wait:5000,texts")
        assert got == [0, 5], (kind, got, out)


def memos():
    """recordings end with the last one; from Home, as in the Recorder, one of them leads to no other"""
    t = Folders({"/REC": [1, 2, 3], "/Music/A": [4], "/Z": [5]})
    c, env = storages("memos", t, 1)
    got = titles(run(c, "wait:3500,play,wait:900,expect:screen=1,expect:nent=3,m,wait:300,m,wait:300,play,wait:900,expect:nent=3,down,wait:200,play,wait:9000,expect:quiet", **env))
    assert got == [2, 3], got
    got, _ = play(t, 2, (0, "off"), c, env, "wait:9000,expect:quiet")
    assert got == [2], got
    got, _ = play(t, 1, (0, "off"), c, env, "wait:200,prev,wait:5000,expect:quiet")
    assert got == [1, 3], got


def memos_tile(where):
    """"Memos" stands beside the folders if there is a recording, in whichever storage. That is seen while the root is read, also behind a thousand other files"""
    rest = {f"/Some other file with a rather long name {i:04}.dat": b"-" for i in range(1000)}
    there = {"/REC/MEMO0001.WAV": song(2, 1)} if where in ("card", "both") else {"/REC/notes.txt": b"-"} if where == "empty" else {}
    c, b = D / f"memos{where}.img", D / f"memos{where}.own"
    card(c, {"/Music/A/1.mp3": song(1, 1)} | rest | there, "fat32", 300)
    own(b, {"1:/Music/B/3.mp3": song(3, 1)} | ({"1:/REC/MEMO0001.WAV": song(4, 1)} if where in ("own", "both") else {}))
    out = run(c, "wait:6000,play,wait:1500,expect:screen=1,expect:text=A$,texts", BUILTIN=b, BUILTIN_WRITE=0)
    assert ("|Memos|" in re.search("^texts (.*)$", out, re.M)[1]) == (where in ("card", "own", "both")), out[-300:]


def back(where):
    """Back leads from the song to the folder where it is now, and to the right page of a long list"""
    drive = "1:" if where == "own" else ""
    t = Folders({f"{drive}/Music/A": [1, 2], f"{drive}/Music/B": list(range(10, 17)), f"{drive}/Music/C": [3]})
    many = "\n".join([f"{drive}/Music/B/{10 + i % 7}.mp3" for i in range(60)]).encode()
    c, env = storages(f"back{where}", t, 20, extra := {f"{drive}/Music/Long.m3u": many})
    start = "wait:3500,play,wait:900,expect:screen=1,expect:nent=4,"
    out = run(c, start + "play,wait:900,expect:nent=2,down,wait:200,play,wait:900,expect:screen=100" + ",next,wait:900" * 3
              + ",back,wait:700,expect:screen=1,expect:nent=7,expect:sel=2,expect:text=12$,back,wait:700,expect:nent=4,expect:sel=1,expect:text=B$,gaps:0", **env)
    assert titles(out) == [2, 10, 11, 12], out
    c, env = storages(f"back{where}", t, 20, extra)  # as new: Music begins with the first folder
    out = run(c, start + "down,wait:200,next,wait:200,play,wait:900,m,wait:900,play,wait:900,expect:screen=100" + ",next,wait:900" * 3
              + ",back,wait:900,expect:screen=1,expect:text=Long$,expect:sel=2,back,wait:900,expect:nent=4,expect:sel=3,gaps:0", **env)
    assert len(titles(out)) == 4, out


def other_tiles(kind):
    """what lies beside the folders has a tile with a name of our own, which has to be there whole: the simulator stops at one that is too
    wide. The card with the only folder is pulled out: then it is alone. Videos and Books have shelves instead (shelf.h): there the films and the books
    themselves stand beside the folders, and what is said of each of them has to fit"""
    ending = {"songs": "mp3", "photos": "jpg", "videos": "avi", "books": "txt"}[kind]
    way = "" if kind == "songs" else "next,wait:120," * 3 + "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY[kind]
    files = {f"/One folder/1.{ending}": song(1, 1), f"1:/2.{ending}": song(2, 1), f"1:/3.{ending}": song(3, 1), "1:/REC/MEMO0001.WAV": song(4, 1)}
    c, b = D / f"tiles{kind}.img", D / f"tiles{kind}.own"
    card(c, {p: d for p, d in files.items() if p[1] != ":"}, "fat32")
    own(b, {p: d for p, d in files.items() if p[1] == ":"})
    if kind in ("videos", "books"):
        says = {"videos": "Can't play this", "books": "New"}[kind]
        two = "".join(f"expect:text={n}$,expect:text={says}$,down,wait:600," for n in (2, 3))
        run(c, f"wait:3500,{way}play,wait:900,expect:screen=12,expect:text=One folder$,expect:text=1 {kind[:-1]}$,down,wait:600,{two}expect:text=One folder$,cardout,wait:2500,"
               f"expect:screen=12,{two}expect:notext=One folder$,expect:text=2$", BUILTIN=b, BUILTIN_WRITE=0)
        return
    out = run(c, f"wait:3500,{way}play,wait:900,expect:screen=1,texts,cardout,wait:2500,expect:screen=1,texts", BUILTIN=b, BUILTIN_WRITE=0)
    for shown, name in zip(re.findall("^texts (.*)$", out, re.M), ("Others", f"All {kind}")):
        assert f"|{name}|" in shown and ("|Memos|" in shown) == (kind == "songs"), (name, shown)


def repeated(shuffle, repeat):
    """with Repeat it stays in the folder, or with the song"""
    r, t = tree_of(7, "both")
    songs = max((songs for _, songs in t.order()[:-1]), key=len)
    c, env = storages(f"again{shuffle}{repeat}", t, .3)
    got, _ = play(t, songs[-1], (shuffle, repeat), c, env, "wait:12000")
    assert len(got) > 8 and set(got) == set(songs if repeat == "all" else songs[-1:]), (got, songs)


tests = [(f, s, w) for f in (goes_on, with_keys, shuffled) for s in range(SEED * 100, SEED * 100 + 4) for w in ("card", "own", "both")]
tests += [(repeated, s, r) for s in (0, 1) for r in ("all", "one")] + [(shuffled_keys, w) for w in ("card", "own", "both")]
tests += [(pulled, ms) for ms in (2000, 4500, 5000, 5300, 5600, 5900, 6000, 6100, 6300)] + [(deleted, 0), (deleted, 1), (damaged,), (memos,)] + [(long_paths, n) for n in (0, 1, 5, 6, 7, 40)] + [(longest, what) for what in ("songs", "folders", "lists")]
tests += [(deepest, ""), (deepest, "1:")]
tests += [(nothing_more, 200), (nothing_more, 3000), (passed_by, 50), (passed_by, 1500), (own_places, ""), (own_places, "1:"), (back, "card"), (back, "own")]
tests += [(memos_tile, where) for where in ("card", "own", "both", "empty", "none")]
tests += [(other_tiles, kind) for kind in ("songs", "photos", "videos", "books")]

if __name__ == "__main__":
    every(tests)
