#!/usr/bin/env python3
"""Playlists and favourites in the simulator, with a card and without one: thousands of lists against a reader written here from the
description, damaged ones, the order in which they play, lists that change or vanish, power lost at every sector written, slow cards.
lists_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import random
import re
import struct
import subprocess
import unicodedata
from urllib.parse import quote, unquote

from cards import BYTE, D, DELETE, ENV, SEED, SIM, Broken, card, coded, every, hard, heard, own, put, read, run, settings, sh, song, spoiled, titles
from files_test import TO_FILES, Pilot
from rows import ENTRY, IN_SONG, SRC

FAV = "Music/Favorites.m3u8"

# ---------- what a list says ----------


def up(folder):
    return folder.rsplit("/", 1)[0] or "/"


def join(folder, path):
    return re.sub("/+", "/", folder + "/" + path)


def meant(entry, where, there, last=""):
    """The song an entry of the list `where` stands for, and what was left out in front to find it. there: every song, its path in small letters -> as
    it is written. Paths on the built-in storage begin with 1:/, others are on the card. last: what was left out for the last song that was found"""
    e = entry.replace("\\", "/")
    drive = "1:" * where.startswith("1:")
    places = [drive + "/", drive + "/Music"] + (["/", "/Music"] if drive else ["1:/", "1:/Music"])
    # if it begins as that one did, the same end is the first guess. Else the longest counts, first as it is, then with the letters for "%20" and the like
    for cut in [len(last)] * e.lower().startswith(last.lower()) + [0] + [m.end() for m in re.finditer("/", e)]:
        letters = re.sub(b"%([2-9a-fA-F][0-9a-fA-F])", lambda m: bytes([int(m[1], 16)]), e[cut:].encode())
        for tail in e[cut:], letters.decode(errors="surrogateescape"):
            folder, whole = where.rsplit("/", 1)[0], tail if tail[:1] == "/" or tail[1:2] == ":" else None
            while tail.startswith("../"):
                tail, folder = tail[3:], up(folder)
            for p in [whole or join(folder, tail)] + [join(x, tail) for x in places]:
                if re.sub("/+", "/", p).lower() in there:
                    return there[re.sub("/+", "/", p).lower()], e[:cut]
    return None, last


LETTERS = "aaabcdeeefghiiklmnoooprsttuuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789     ''-_&!%(),;=+@~[]{}$^`"
ODD = "äöüßéèêëàáâçñøåæœšžÿÄÖÜÉÈÇÑØÅŠŽ’“”–—…€™•"  # in Windows-1252, too
FAR = "жяйЖЯДабвгдλογοςΩ日本語中文한국어ąęłńćś"


def word(r, alphabet, most=14):
    return "".join(r.choice(alphabet) for _ in range(r.randint(1, most))).strip(" .") or "x"


def library(r):
    """folders and songs on both storages, as path -> contents"""
    files = {}
    for drive in ("", "1:"):
        folders = [drive + "/Music", drive or "/", drive + "/Music"]
        like_pls = lambda often: r.choice(["File1=", "File12=", "File=", "Files = ", "File "]) if r.random() < often else ""  # what each path begins with in the other kind of list
        for _ in range(r.randint(3, 9)):
            folders.append(join(r.choice(folders), like_pls(.2) + word(r, LETTERS + r.choice(["", ODD * 2, FAR * 2]))))
        for _ in range(r.randint(15, 40)):
            name = like_pls(.1) + word(r, LETTERS + r.choice(["", "", ODD * 2, FAR * 2]), r.choice([14, 14, 40, 100]))
            if r.random() < .1:  # as it was in the web
                name = name.replace(" ", "%20")
            if r.random() < .1:  # and with what only looks so; sometimes with the one that it would be then
                name = r.choice(["%41", "100%25 ", "%2f", "%c3%a4", "50% "]) + name
                meant = unquote(name, errors="replace")
                if r.random() < .5 and not re.search(r'[\0-\x1f"*/:<>?\\|\x7f]', meant):  # a name like any other, as "%2a" may be in it by chance
                    files[join(r.choice(folders), meant + ".mp3")] = b"x"
            files[join(r.choice(folders), name + r.choice([".mp3", ".MP3", ".flac", ".wav", ".m4a"]))] = b"x"
        some = [f for f in files if f.startswith("1:") == bool(drive)]
        for f in r.sample(some, 4):  # the same name elsewhere
            files[join(r.choice(folders), f.rsplit("/", 1)[1])] = b"x"
    seen = {}
    for f in files:
        seen.setdefault(f.lower(), f)
    folders = {x.lower() for f in seen.values() for x in (up(f), up(up(f)), up(up(up(f))))}
    return {f: b"x" for f in seen.values() if f.lower() not in folders}


def entry(r, song_, where):
    """one of the many ways to write it"""
    drive, path = ("1:", song_[2:]) if song_.startswith("1:") else ("", song_)
    how = r.randrange(9)
    if how == 0 and drive == "1:" * where.startswith("1:"):  # relative, up as far as need be
        a, b = [x for x in up(where.removeprefix("1:")).split("/") if x], path.split("/")[1:]
        while a and len(b) > 1 and a[0].lower() == b[0].lower():
            a, b = a[1:], b[1:]
        e = "../" * len(a) + "/".join(b)
    elif how in (0, 1):
        e = path
    elif how == 2:
        e = song_
    elif how == 3:
        e = r.choice("CDEFZ") + ":" + path
    elif how == 4:
        e = r.choice(["C:/Users/Me/", "/home/me/", "//server/share/", "/Volumes/My disk/", "file:///", "./", "D:/a/b/c/d/e/f/g/"]) + path[1:]
    elif how == 5:
        e = r.choice(["/storage/emulated/0/", "E:/"]) + path.removeprefix("/Music/").removeprefix("/")
    elif how == 6:
        e = "../" * r.randint(1, 4) + path[1:]
    elif how == 7:
        e = path.rsplit("/", 1)[1]
    else:
        e = r.choice(["C:/not/", "", "/Music/"]) + "nowhere " + path.rsplit("/", 1)[1]
    if r.random() < .2:
        e = quote(e, safe="/:" + r.choice(["", "!'()&,"]))
        return re.sub("%..", lambda m: m[0].lower(), e) if r.random() < .3 else e
    if r.random() < .15:
        e = e.upper() if e.upper().lower() == e.lower() and len(e.upper()) == len(e) else e.swapcase() if e.isascii() else e
    if r.random() < .4:
        e = e.replace("/", "\\")
    return e


def as_file(r, lines, pls=False):
    """the same in one of the usual codes and line ends, among other lines"""
    text = ["[playlist]"] * pls
    other = ["Title1=A - B", "Length1=123", "", "NumberOfEntries=7", "Version=2"] if pls else ["#EXTM3U", "#EXTINF:123,A - B.mp3", "", "# a comment", "#EXTINF:-1,Ä.mp3", "  ", "cover.jpg", "stream.pls", "http://host/"]
    for i, x in enumerate(lines):
        while r.random() < .3:
            text.append(r.choice(other))
        text.append(f"File{i + 1}={x}" if pls else x)
    return coded(r, text)


def bulk(img, builtin, folder):
    """each list in the folder -> what is found for its entries"""
    p = subprocess.run(["nice", SIM, img, "lists", folder], capture_output=True, env={**ENV, "BUILTIN": str(builtin), "BUILTIN_WRITE": "0"})
    out = p.stdout.decode(errors="replace")
    if p.returncode:
        raise Broken(out[-500:] + p.stderr.decode(errors="replace")[-1500:])
    got = {}
    for line in out.split("\n")[:-1]:  # splitlines() knows more ends of a line than a list does
        if line.startswith("list "):
            now = got[line[5:]] = []
        else:
            now.append(line)
    return got


def reading(seed, n=400):
    r = random.Random(seed)
    files = library(r)
    there = {f.lower(): f for f in files}
    songs, want, lists = list(files), {}, {}
    at = r.choice(["/Lists", "/Music", "/Music/Some lists", "1:/Music", "1:/Lists"])
    for i in range(n):
        name = f"{i:04}.{r.choice(['m3u', 'm3u8', 'M3U', 'pls'])}"
        lines = [entry(r, r.choice(songs), f"{at}/{name}") for _ in range(r.choice([1, 3, 10, 30]))]
        lists[f"{at}/{name}"] = as_file(r, lines, name.endswith("pls"))
        want[name], last = [], ""
        for x in lines:
            if not x.startswith("#"):
                song_, last = meant(x, f"{at}/{name}", there, last)
                want[name].append(song_)
    both = {**files, **lists}
    c = card(D / f"r{seed}.img", {f: b for f, b in both.items() if f[1] != ":"})
    b = own(D / f"r{seed}.own", {f[2:]: b for f, b in both.items() if f[1] == ":"})
    got = bulk(c, b, at)
    n = 0
    for name, w in want.items():
        g = [None if x.startswith("- ") else x.replace("//", "/") for x in got[name]]  # file:///Music: its last two
        assert [x and x.lower() for x in g] == [x and x.lower() for x in w], (at, name, lists[f"{at}/{name}"][:400], [(x, y) for x, y in zip(g, w) if (x or "").lower() != (y or "").lower()][:3], len(g), len(w))
        n += len(w)
    c.unlink(), b.unlink()
    return f"({n} entries, {sum(x is None for w in want.values() for x in w)} of them nowhere)"


def plain(path):
    """as good as the same for the file system: capitals and dots at the end of a folder do not count, nor accents in a short name"""
    path = re.sub("[. ]*/+", "/", path).lower()
    return "".join(c for c in unicodedata.normalize("NFD", path) if not unicodedata.combining(c))


def damaged(seed, n=1250):
    """whatever is in them: they come to an end, and only songs that are there are found"""
    r = random.Random(seed)
    files = library(r)
    songs, there, lists, at = list(files), {plain(f) for f in files}, {}, "/Damaged lists"  # no folder with songs has that name
    for i in range(n):
        lists[f"{at}/{i:04}.m3u"] = spoiled(r, as_file(r, [entry(r, r.choice(songs), f"{at}/x.m3u") for _ in range(r.randint(1, 12))]))
    lists[f"{at}/a0.m3u"], lists[f"{at}/a1.m3u"] = b"", r.randbytes(3 << 20)
    lists[f"{at}/a2.m3u"], lists[f"{at}/a3.m3u"] = b"/" * (5 << 20), b"x" * 507 + "é".encode() * 2000 + b".mp3\n" + songs[0].encode()
    c = card(D / f"d{seed}.img", {**{f: b for f, b in files.items() if f[1] != ":"}, **lists}, mb=60)
    b = own(D / f"d{seed}.own", {f[2:]: b for f, b in files.items() if f[1] == ":"})
    got = bulk(c, b, at)
    found = [plain(x) for g in got.values() for x in g if not x.startswith("- ")]
    assert len(got) == len(lists) and len(found) > n and not set(found) - there, (len(got), len(found), list(set(found) - there)[:3])
    c.unlink(), b.unlink()
    return f"({len(lists)} lists, {len(found)} songs found)"


# ---------- how a list plays ----------

# Songs 1 to 9 on the card and 11 to 19 in the player. Music on both has folders, and there are songs beside Music
CARD = {f"/{'Music/' * (n < 8)}{['A', 'B/Deep', 'C'][n % 3]}/Song {n}.mp3": n for n in range(1, 10)}
OWN = {f"1:/{'Music/' * (n < 18)}{['A', 'D/E', 'F'][n % 3]}/Song {n}.mp3": n for n in range(11, 20)}
PATHS = {n: p for p, n in {**CARD, **OWN}.items()}
KINDS = [(where, card_in) for where in ("/Music/My list.m3u", "1:/Music/D/Own list.m3u8", "/B/other.pls") for card_in in (1, 0) if card_in or where[0] == "1"]


def storages(name, lists, secs, card_in=1, cfg=None, fs="fat32"):
    """a card and a built-in storage with these lists (path -> song numbers, 0 = one that is not there), and what they are for run()"""
    c, b = D / f"{name}.img", D / f"{name}.own"
    files = {p: song(n, secs) for p, n in {**CARD, **OWN}.items()}
    for path, songs in lists.items():
        rows = [PATHS.get(n, "Nowhere/x.mp3") for n in songs]
        files[path] = "\n".join([f"File{i + 1}={p}" for i, p in enumerate(rows)] if path.endswith("pls") else rows).encode()
    if cfg:
        files["1:/A02OS.CFG"] = cfg
    if card_in:
        card(c, {p: d for p, d in files.items() if p[1] != ":"}, fs)
    own(b, {p: d for p, d in files.items() if p[1] == ":"})
    return c if card_in else "none", {"BUILTIN": b, "BUILTIN_WRITE": 0}


def follow(at, songs, shuffle, start, got, step):
    """the places of these songs in the list, by the numbers shown, and that they are right"""
    assert all(1 <= n <= len(songs) and all_ == len(songs) and songs[n - 1] == s for s, n, all_ in got), (at, got)
    places, there = [n - 1 for _, n, _ in got], [i for i, s in enumerate(songs) if s]
    assert places[0] == start, (at, got)
    if not shuffle:
        assert places == [there[(there.index(start) + step * i) % len(there)] for i in range(len(places))], (at, got)
    return places, there


def order(where, card_in, shuffle, repeat):
    """forwards through all of it and further, then back again"""
    r = random.Random(f"{where}{card_in}{shuffle}{repeat}{SEED}")
    songs = [r.choice([0, *(OWN.values() if not card_in or r.random() < .5 else CARD.values())]) for _ in range(11)]
    start, name = r.randrange(11), f"o{abs(hash((where, card_in, shuffle, repeat)))}"
    songs[start] = r.choice([11, 15, 19])
    there = [i for i, s in enumerate(songs) if s]
    n = len(there)
    c, env = storages(name, {where: songs}, 20, card_in, settings(BYTE[shuffle, repeat], PATHS[songs[start]], where, start))
    out = run(c, "wait:3500,play,wait:900,texts" + ",next,wait:900,texts" * (n + 3) + ",prev,wait:900,texts" * (n + 3) + ",gaps:0", **env)
    got = heard(out)
    on, _ = follow((where, songs), songs, shuffle, start, got[:n + 4], 1)
    assert sorted(on[:n]) == there, (songs, got)
    back = [x[1] - 1 for x in got[n + 3:]]
    assert back[:n + 4] == on[::-1] or shuffle and back[:4] == on[::-1][:4], (songs, on, back)
    follow((where, songs), songs, shuffle, back[0], got[n + 3:], -1)
    return f"({n} songs, {len(got)} numbers)"


def ends(where, card_in, shuffle, repeat):
    """left alone: it plays to the end, or goes round"""
    songs = [12, 0, 13, 13, 11, 0, 0, 17] if not card_in else [12, 0, 3, 3, 11, 0, 0, 7]
    c, env = storages(f"e{abs(hash((where, card_in, shuffle, repeat)))}", {where: songs}, .3, card_in, settings(BYTE[shuffle, repeat], PATHS[songs[2]], where, 2))
    got, there = titles(run(c, "wait:3500,play,wait:16000" + ",expect:quiet" * (repeat == "off"), **env)), [s for s in songs if s]
    if repeat == "one":
        assert len(got) > 5 and set(got) == {songs[2]}, got
    elif repeat == "off":
        assert sorted(got) == sorted(there) if shuffle else got == there[1:], got
    else:
        assert len(got) > 12 and (sorted(got[:5]) == sorted(got[5:10]) == sorted(there) if shuffle else got == [there[(i + 1) % 5] for i in range(len(got))]), got
    return f"({len(got)} songs)"


def opened(where, card_in):
    """by keys: the list is where the song that plays is highlighted, shows what is there, and plays from the chosen row on"""
    songs = [12, 0, 13, 13, 11, 0, 0, 17, 14, 15, 16, 18]
    way = {"/Music": "play,wait:600,play", "1:/Music/D": "play,wait:600,play,wait:600,next,wait:300,play", "/B": "play,wait:600,play,wait:600,play"}[up(where)]
    name = pretty(where)
    c, env = storages(f"w{abs(hash((where, card_in)))}", {where: songs}, 20, card_in, settings(0, PATHS[13], where, 2))
    out = run(c, f"wait:3500,play,wait:900,back,wait:300,m,wait:300,{way},wait:800,expect:screen=1,expect:nent=9,expect:sel=1,expect:text={name}$,texts,"
              "play,wait:300,expect:screen=100,back,wait:300,expect:sel=1,down,wait:100,down,wait:100,down,wait:100,play,wait:900,expect:screen=100,texts,"
              "back,wait:400,expect:screen=1,expect:sel=4,m,wait:100,m,wait:100,play,wait:900,texts,m,wait:300," + "down,wait:100," * IN_SONG["folder"] + "play,wait:600,"
              f"expect:screen=1,expect:text=Song 13$,expect:text=Song 16$,expect:notext=Song 12,back,wait:400,back,wait:400,back,wait:300,{way},wait:800,expect:sel=2,gaps:0", **env)
    assert re.findall(r"\|(Song \d+)\|", out.splitlines()[1].replace("|", "||")) == ["Song 12", "Song 13", "Song 11", "Song 17", "Song 14"], out  # each text once
    assert titles(out) == [13, 17, 13] and heard(out)[1:] == [(17, 8, 12), (13, 4, 12)], out


def pretty(path):
    return path.rsplit("/", 1)[1].rsplit(".", 1)[0]


def resumed(where, card_in, shuffle):
    """switched off without warning, in the middle of a list and of a song"""
    songs = [12, 0, 13, 13, 11, 0, 0, 17, 14, 15, 16, 18]
    c, env = storages(f"r{abs(hash((where, card_in, shuffle)))}", {where: songs}, 30, card_in, settings(BYTE[shuffle, "all"], PATHS[13], where, 3))
    a = run(c, "wait:3500,play,wait:900,next,wait:11000,next,wait:900,texts", **env)
    b = run(c, "wait:3500,play,wait:900,texts,wait:3000,play,wait:300,state", **env)  # stopped by hand: at this very place
    e = run(c, "wait:3500,play,wait:300,state,wait:600,texts,next,wait:900,texts", **env)
    assert heard(a)[-1] == heard(b)[0] == heard(e)[0], (heard(a), heard(b), heard(e))
    at = [int(re.search(r"ms: \d+ (\d+) of", x)[1]) for x in (b, e)]
    assert 3 <= at[0] <= at[1] <= at[0] + 1, at
    follow(where, songs, shuffle, heard(e)[0][1] - 1, heard(e), 1)


def forgotten():
    """without a place to write, only the song is remembered, and not its list: it goes on in its folder"""
    where, kept = "1:/Music/D/Own list.m3u8", D / "kept"
    c, env = storages("forgotten", {where: [12, 14, 13, 11, 17]}, 20, 0)
    env = {"BUILTIN": env["BUILTIN"], "KEPT": kept}
    a = run(c, "wait:3500,play,wait:600,down,wait:200,play,wait:600,next,wait:300,play,wait:600,down,wait:200,down,wait:200,play,wait:900,texts,play,wait:500", **env)
    b = run(c, "wait:3500,play,wait:900,texts,next,wait:900,texts", **env)
    assert heard(a) == [(13, 3, 5)] and heard(b) == [(13, 1, 2), (16, 2, 2)], (a, b)


def too_long(n):
    """the settings have only so much room for the folder of a song and its playlist: a longer one is forgotten, and nothing else"""
    where = "/Music/" + "x" * (n - 12) + ".m3u8"
    songs = {"/Music/B/b.mp3": 7, f"/Music/A/{'y' * 200}.mp3": 5, "/Music/A/z.mp3": 6}
    c = card(D / f"too_long{n}.img", {**{p: song(k, 20) for p, k in songs.items()}, where: "\n".join(songs).encode()})
    a = run(c, "wait:3500,play,wait:900,down,wait:900,play,wait:900,down,wait:300,play,wait:900,texts,power,wait:900,play,wait:3000")
    b = run(c, "wait:3500,play,wait:900,texts,next,wait:900,texts")
    assert heard(a) == [(5, 2, 3)] and heard(b) == ([(5, 2, 3), (6, 3, 3)] if n <= 244 else [(5, 1, 2), (6, 2, 2)]), (heard(a), heard(b))


def changed(how, shuffle):
    """the list on the card changes while a song of the built-in storage plays"""
    songs, where = [12, 13, 14, 15, 16, 17, 18, 19], "/Music/My list.m3u"
    new = {"out": None, "gone": None, "empty": [], "nowhere": [0, 0, 0], "one": [11], "shorter": [18, 11], "without": [11, 12, 13, 14, 16, 17, 18, 19],
           "moved": [11, 0, 0, 12, 13, 14, 15, 16, 17, 18, 19], "turned": songs[::-1], "larger": [11, 12, 13, 14, 15, 16, 17, 18, 19] * 30}[how]
    c, env = storages(f"c{how}{shuffle}", {where: songs}, 20, 1, settings(BYTE[shuffle, "all"], PATHS[15], where, 3))
    to = "cardout"
    if how != "out":  # the same card, changed on a computer
        other, _ = storages(f"c{how}{shuffle}x", {where: new} if new is not None else {}, 20, 1)
        other.rename(f"{c}#x")
        to = f"card:{c}#x"
    got = heard(run(c, f"wait:3500,play,wait:900,texts,{to},wait:2500" + ",next,wait:1200,texts" * 7 + ",prev,wait:1200,texts" * 3 + ",gaps:0", **env))
    assert got[0] == (15, 4, 8), got
    if how == "nowhere":  # nothing left that could play. What was being drawn when Next was pressed may still say the number
        assert got[1][0] == 15 and got[2:] == [(15, 0, 0)] * 9, got
    elif new:
        left = [i for i, s in enumerate(new) if s]
        for s, n, all_ in got[1:]:
            assert all_ == len(new) and new[n - 1] == s, (how, got)
        if not shuffle and 15 in new and how != "turned":  # right behind it, unless the file is as long as it was
            at = [i for i in left if new[i] == 15]
            assert got[1][1] - 1 in [left[(left.index(i) + 1) % len(left)] for i in at], (how, got)
        if how == "without" and not shuffle:  # behind the place where it was
            assert got[1][:2] == (16, 5), got
    else:  # on in the song's folder: Music/A has 12, 15 and 18? They are where PATHS says
        folder = sorted(n for p, n in OWN.items() if p.rsplit("/", 1)[0] == PATHS[15].rsplit("/", 1)[0])
        assert all(s in folder and all_ == len(folder) and folder[n - 1] == s for s, n, all_ in got[1:]), (how, folder, got)
    return f"{[g[0] for g in got]}"


# ---------- favourites ----------

AT_HEART = "m,wait:400," + "down,wait:100," * IN_SONG["favourite"]  # the menu of the song that plays, down to its row
HEART = AT_HEART + "play,wait:900,"


def favs(img, drive=""):
    """the songs in the favourites as a computer reads them; None = no list"""
    b = read(img, f"{drive}/{FAV}")
    return None if b is None else [int(re.search(r"Song (\d+)", x)[1]) for x in b.decode("utf-8-sig").splitlines() if x and x[0] != "#"]


def favourites(where):
    """put in, taken out, shown; with the player's own list, or one on the card if the player cannot be written"""
    card_in, fs = where != "alone", where if where in ("exfat", "fat16") else "fat32"
    first = 11 if where == "alone" else 3
    c, env = storages(f"f{where}", {}, 20, card_in, settings(0, PATHS[first]), fs)
    if where in ("exfat", "fat16", "card"):
        del env["BUILTIN_WRITE"]
        put(c, {"/A02OS.CFG": settings(0, PATHS[first])})
    on = [first] + ([14, 17] if where == "alone" else [6])
    out = run(c, "wait:3500,play,wait:900," + "back,wait:300,next,wait:900,".join([HEART + "expect:text=Yes$,"] * len(on)) + f"back,wait:300,prev,wait:900,{AT_HEART}expect:text=Yes$,"
              "play,wait:900,expect:text=No$,play,wait:900,expect:text=Yes$,play,wait:900,expect:text=No$,back,wait:300,back,wait:300,m,wait:300,"
              "play,wait:900,expect:screen=1," + "m,wait:600," * card_in + "expect:text=Favorites$,gaps:0", **env)
    img, drive = (c, "") if where in ("exfat", "fat16", "card") else (env["BUILTIN"], "1:")
    gone = on[-2]
    assert titles(out) == on + [gone] and favs(img, drive) == [n for n in on if n != gone], (titles(out), favs(img, drive), out)
    rows = read(img, f"{drive}/{FAV}").decode().splitlines()
    assert [x for x in rows if x and x[0] != "#"] == [PATHS[n] for n in on if n != gone], rows
    if drive and card_in:
        assert read(c, "/" + FAV) is None


def lost_letters(fs):
    """names with the sign for a letter that was lost, as programs leave them behind that took a name for another code: they are found like any other, in lists and
    among the favourites. What only has some of the bytes of that sign, in a list that is not UTF-8, is still read as it is meant"""
    lost = ["M\ufffdtley Cr\ufffde.mp3", "\ufffd.mp3", "\ufffd\ufffd\ufffd 01.mp3", "Caf\ufffd/one \ufffd.mp3"]
    near = ["na\u00efve.mp3", "\u00ef\u00bd one.mp3", "\u00ef\u00bf two.mp3", "\u00efx\u00bd three.mp3"]
    lists, want, both = {}, {}, lost + near
    for end in "\n", "\r\n", "\r":
        text = end.join(both)
        for names, data in (both, text.encode()), (both, text.encode("utf-8-sig")), (both, text.encode("utf-16")), (both, ("\ufeff" + text).encode("utf-16-be")), \
                (both, end.join(map(quote, both)).encode()), (near, end.join(near).encode("cp1252")):
            name = f"{len(lists):02}.m3u"
            lists["/Music/" + name], want[name] = data, ["/Music/" + x for x in names]
    c = card(D / f"lost{fs}.img", {"/Music/" + x: song(i + 1, 30) for i, x in enumerate(both)} | lists, fs)
    b = own(D / f"lost{fs}.own", {"/x.txt": b"x"})
    found = bulk(c, b, "/Music")
    got = {k: [x.replace("//", "/") for x in found[k]] for k in want}
    assert got == want, [(k, lists["/Music/" + k][:40], got[k]) for k in want if got[k] != want[k]][:3]
    put(c, {"/A02OS.CFG": settings(0, "/Music/" + lost[0], "/Music/00.m3u", 0)})
    out = run(c, f"wait:3500,play,wait:900,{HEART}expect:text=Yes$,back,wait:300,next,wait:900,prev,wait:900,{AT_HEART}expect:text=Yes$,play,wait:900,expect:text=No$,play,wait:900,"
              "expect:text=Yes$,back,wait:300,gaps:0")
    assert titles(out) == [1, 2, 1], titles(out)
    assert [x for x in read(c, "/" + FAV).decode().splitlines() if x and x[0] != "#"] == ["/Music/" + lost[0]], read(c, "/" + FAV)
    return f"({len(lists)} lists)"


def web(how):
    """a list that has its paths like web addresses (VLC does that), or not; one song really has "%20" in its name"""
    songs = {f"/Music/A b/{name}.mp3": n for name, n in (("#3 Hit, 100%", 3), ("02%20Track", 2), ("Группа крови на рукаве, мой порядковый №", 1), ("50%25 more", 4))}
    rows = [p.removeprefix("/Music/") for p in songs]
    rows = [quote(x, safe="/!,") for x in rows] if how == "vlc" else [f"file:///home/me{quote(p)}" for p in songs] if how == "whole" else ["./" + x for x in rows]
    at = "/Music/L.m3u"
    c = card(D / f"web{how}.img", {**{p: song(n, 30) for p, n in songs.items()}, at: "\n".join(rows).encode()})
    put(c, {"/A02OS.CFG": settings(0, list(songs)[1], at, 0)})  # it was the first when the player was switched off
    out = run(c, "wait:3500,play,wait:900,texts," + "next,wait:900,texts," * 4 + HEART + f"expect:text=Yes$,back,wait:300,next,wait:900,prev,wait:900,{AT_HEART}expect:text=Yes$,back,wait:300,"
              "wait:11000,gaps:0")
    assert heard(out) == [(2, 2, 4), (1, 3, 4), (4, 4, 4), (3, 1, 4), (2, 2, 4)], heard(out)
    assert read(c, "/" + FAV).decode().split() == ["/Music/A", "b/02%20Track.mp3"], read(c, "/" + FAV)
    out = run(c, f"wait:3500,play,wait:900,texts,{AT_HEART}expect:text=Yes$,play,wait:900,expect:text=No$,back,wait:300,next,wait:900,texts,gaps:0")
    assert heard(out) == [(2, 2, 4), (1, 3, 4)] and read(c, "/" + FAV) == b"\n#Music/A b/02%20Track.mp3", (heard(out), read(c, "/" + FAV))


def on_the_card():
    """a list that a computer has put on the card counts, and stays there; what else is in it stays, too"""
    c, env = storages("over", {}, 20, 1, settings(0, PATHS[3]))
    put(c, {"/" + FAV: "\ufeff#EXTM3U\r\n#EXTINF:20,x - y\r\nA\\Song 6.mp3\r\nB\\Deep\\Song 1.mp3".encode()})
    run(c, f"wait:3500,play,wait:900,{AT_HEART}expect:text=No$,play,wait:900,expect:text=Yes$,back,wait:300,next,wait:900,{AT_HEART}expect:text=Yes$,play,wait:900,expect:text=No$,gaps:0", **env)
    assert read(c, "/" + FAV) == b"\xef\xbb\xbf#EXTM3U\r\n#EXTINF:20,x - y\r\n#\\Song 6.mp3\r\nB\\Deep\\Song 1.mp3\n/Music/A/Song 3.mp3", read(c, "/" + FAV)
    assert favs(env["BUILTIN"], "1:") is None and bulk(c, env["BUILTIN"], "/Music") == {"Favorites.m3u8": [PATHS[1], PATHS[3]]}


def refused(how):
    """what cannot be written is said, nothing is lost, and the music goes on"""
    old = "\n".join(PATHS[n] for n in (14, 17)).encode()
    old = b"#" * ((1 << 16) - 1 - len(old)) + b"\n" + old  # there is no room for more in its last cluster
    c, env = storages(f"no{how}", {}, 20, how != "nowhere", settings(0, PATHS[11]))
    b, drive, start, say = env["BUILTIN"], "1:", "", "Can't save: is it full?$"
    if how == "nowhere":
        env = {"BUILTIN": b, "KEPT": D / "keptno"}
        run("none", "wait:3500,play,wait:600,down,wait:200,down,wait:200,play,wait:800,play,wait:900,play,wait:500", **env)  # 11, in Music/F
        say = "Insert an SD card$"
    elif how == "readonly":
        put(c, {"/A02OS.CFG": settings(0, PATHS[11]), "/" + FAV: old})
        del env["BUILTIN_WRITE"]
        drive, start = "", "readonly:1,"
    else:
        put(b, {f"1:/{FAV}": old}, True)
        room = sh("mdir", "-i", b, "::").decode().splitlines()[-2]
        put(b, {"1:/filler": bytes(int(re.sub(r"\D", "", room.split("bytes")[0])))}, True)
    out = run(c, f"{start}wait:3500,play,wait:900,{AT_HEART}expect:text=No$,play,wait:900,expect:text={say},wait:4000,m,wait:200,down,wait:300,expect:text=No$,expect:speaker,back,wait:300,next,wait:900,state", **env)
    assert titles(out)[0] == 11 and len(titles(out)) > 1, out
    assert favs(c if not drive else b, drive) == (None if how == "nowhere" else [14, 17]), favs(c if not drive else b, drive)


def refused_later():
    """A song that needs much of its file: what was chosen waits, until the headphones are pulled out. Then it cannot be saved, and the row says so, too"""
    c, env = storages("nolater", {}, 20, 0)
    put(env["BUILTIN"], {PATHS[12].replace("mp3", "flac"): hard("flac", 20)}, True)
    del env["BUILTIN_WRITE"]
    to_it = "ladder:700,wait:3500,play,wait:900,play,wait:900,play,wait:900,expect:screen=100,"  # the only folder there, and its first song
    run(c, f"{to_it}{AT_HEART}expect:text=No$,play,wait:900,expect:text=Yes$,ladder:837,until:text=Insert an SD card$,wait:3000,expect:screen=8", REDRAW=1, **env)


def while_it_plays():
    """the song is taken out of the list that plays, twice in it as it is: the next one follows, with the right numbers"""
    where, songs = f"1:/{FAV}", [11, 14, 17, 14, 14, 14, 12, 14, 15]
    c, env = storages("itself", {where: songs}, 20, 0, settings(0, PATHS[14], where, 1))
    out = run(c, f"wait:3500,play,wait:900,texts,{HEART}expect:text=No$,back,wait:400,texts,next,wait:900,texts,next,wait:900,texts,prev,wait:900,prev,wait:900,texts,gaps:0", **env)
    got = heard(out)
    assert favs(env["BUILTIN"], "1:") == [11, 17, 12, 15] and got[0] == (14, 2, 9) and got[2:] == [(17, 2, 4), (12, 3, 4), (11, 1, 4)], (got, favs(env["BUILTIN"], "1:"))


LATER = {"next": ("back,wait:300,next,wait:2500,", [11]), "ends": ("back,wait:20000,", [11]), "paused": ("back,wait:300,play,wait:30000,", None),
         "alone": ("back,wait:300,play,wait:66000,", [11]), "dark": ("back,wait:300,play,wait:16500,expect:dark,wait:5500,", [11]),
         "off": ("back,wait:300,power,wait:900,play,wait:4000,", [11]), "another": ("back,wait:300,back,wait:300,m,wait:300,play,wait:900,play,wait:900,expect:screen=1,down,wait:300,play,wait:3500,expect:screen=100,", [11]),
         "again": ("play,wait:300,expect:text=No$,back,wait:300,next,wait:2500,", None), "thrice": ("play,wait:300,play,wait:300,back,wait:300,next,wait:2500,", [11]),
         "looked": ("back,wait:300,m,wait:300,expect:text=Yes$,back,wait:300,next,wait:2500,", [11]), "deleted": (None, [11])}


def later(when, much=0):
    """The storage has to put something in order first, which takes long, or the song needs much of its file: the change waits until nobody
    hears that."""
    steps, want = LATER[when]
    if much and when == "paused":
        want = [11]  # here only the song was in the way
    loud = PATHS[11].replace("mp3", "flac")
    c, env = storages(f"later{when}{much}", {}, 20, 0, settings(0, loud if much else PATHS[11], light=when == "dark"))
    if much:
        put(env["BUILTIN"], {loud: hard("flac", 20)}, True)
    else:
        env |= {"DUE": 1500}
    heart = HEART.replace("wait:900", "wait:200") + "expect:text=Yes$,"
    run(c, f"wait:3500,play,wait:900,{heart}wait:3000,gaps:0", **env)
    assert favs(env["BUILTIN"], "1:") is None, "written while it plays"
    if when != "off":  # there the simulator ends with the player
        steps = (steps or "back,wait:300," + DELETE + "wait:2000,") + "gaps:0"
    run(c, f"wait:3500,play,wait:900,{heart}{steps}", **env)
    assert favs(env["BUILTIN"], "1:") == want, favs(env["BUILTIN"], "1:")


def out_of_it(how, due, shuffle):
    """The song that plays goes out of the list that plays, the favourites, at once or only at its end. From then on it goes on as if the one
    before it had played: the one behind is next, going back leads to the one before that, and a new shuffled round has all but that one."""
    songs, where = [11, 12, 14, 15, 17, 18], f"1:/{FAV}"
    c, env = storages(f"out{how}{due}{shuffle}", {where: songs}, 20, 0, settings(BYTE[shuffle, "all"], PATHS[14], where, 2))
    if due:
        env["DUE"] = 1500
    end = {"next": "next,wait:2500,", "ends": "wait:19000,", "prev": "prev,wait:2500,"}[how]
    out = run(c, f"wait:3500,play,wait:900,texts,{HEART.replace('wait:900', 'wait:200')}expect:text=No$,back,wait:600,texts,{end}texts" + ",next,wait:1500,texts" * 4 + ",gaps:0", **env)
    left = [n for n in songs if n != 14]
    assert favs(env["BUILTIN"], "1:") == left, favs(env["BUILTIN"], "1:")
    got = heard(out)
    assert got[0] == (14, 3, 6) and (due or got[1][0::2] == (14, 5)) and all(x == (left[x[1] - 1], x[1], 5) for x in got[2:]), got
    if shuffle:
        assert {x[0] for x in got[2:]} | {12} == set(left), got
    else:
        at = left.index(11 if how == "prev" else 15)
        assert [x[0] for x in got[2:]] == [left[(at + i) % 5] for i in range(5)], got
    return f"{[x[0] for x in got]}"


def writes(log):
    b = log.read_bytes() if log.exists() else b""
    log.unlink(missing_ok=True)
    return [(struct.unpack_from("<I", b, i)[0], b[i + 4:i + 516]) for i in range(0, len(b), 516)]


def cuts(img, name, log, look):
    """the storage as it is if the power goes away after each of the sectors written; img: before the first of them"""
    now, copy = D / f"{name}.now", D / f"{name}.cut"
    sh("cp", "--sparse=always", img, now)
    for k in range(len(log) + 1):
        if k:
            with open(now, "r+b") as f:
                f.seek(log[k - 1][0] * 512)
                f.write(log[k - 1][1])
        sh("cp", "--sparse=always", now, copy)
        look(k, copy)
    now.unlink(), copy.unlink()


def power_lost(kind, what, shift=0):
    """At every sector written while the favourites are changed: they are as before or as wanted, or it is out of some of the places where it was.
    One exception: with exFAT the entry of a file has a check sum in its first 32 bytes and the length in the next. If just there a sector
    ends, as after 2 other files here, one of 16 places, and the power goes away between these two, the file is unreadable."""
    drive, name = "1:" * (kind == "own"), f"p{kind}{what}{shift}"
    song_, other = (18, 19) if drive else (3, 6)
    old = {"first": [], "add": [other] * 48, "remove": [other] * 3 + [song_, other, song_] + [other] * 40}[what]
    new = old + [song_] if what != "remove" else [n for n in old if n != song_]
    files = {p: song(n, 3) for p, n in (OWN if drive else CARD).items() if not drive or n > 17}  # there: one without a folder for music
    files |= {f"{drive}/Music/x{i}.txt": b"x" for i in range(shift)}
    if old:
        files[f"{drive}/{FAV}"] = "\n".join(PATHS[n] for n in old).encode()
    files[f"{drive}/A02OS.CFG"] = settings(0, PATHS[song_])
    img = own(D / f"{name}.img", files) if drive else card(D / f"{name}.img", files, kind)
    log, last = D / f"{name}.log", D / f"{name}.last"
    env = {"BUILTIN": last, "BUILTIN_WRITE": 0} if drive else {}
    sh("cp", "--sparse=always", img, last)
    run("none" if drive else last, f"wait:3500,play,wait:600,{HEART}wait:300", **{"NANDLOG" if drive else "WLOG": log}, **env)
    done, seen = writes(log), []
    between = [new, old] if what != "remove" else [new, [n for i, n in enumerate(old) if i != 3], old]
    if (kind, what, shift) == ("exfat", "add", 2):
        between.insert(1, [])

    def look(k, i):
        got = bulk("none" if drive else i, i if drive else "", drive + "/Music").get("Favorites.m3u8", [])
        want = [[PATHS[n] for n in x] for x in between]
        assert got in want, (k, len(done), got)
        seen.append(want.index(got))

    cuts(img, name, done, look)
    assert seen == sorted(seen, reverse=True) and not seen[-1] and seen[0], seen
    img.unlink(), last.unlink()
    return f"({len(done)} sectors)"


# ---------- large and slow ----------


def huge(kind, slow):
    """ten thousand entries, and long ones: opened, leafed through, played from, and one added to, while a song plays that needs all there is"""
    r = random.Random(f"{kind}{SEED}")
    at = {f"/Music/A/{i} A rather long song title no {i}.{kind}": hard(kind) for i in range(1, 5)}
    there = [p for p in at]
    deep = lambda n: "/".join(["D:\\Users\\Somebody\\Music".replace("\\", "/")] + ["A folder with a name as long as they come " + "x" * 40] * n)  # noqa: E731
    many = [there[i % 4] if i % 3 else f"/Music/B/Nothing there {r.randrange(9999)}.mp3" for i in range(10000)]
    long_ = [deep(5) + there[i % 4] if i % 3 else deep(5) + f"/None {i}.mp3" for i in range(400)]
    assert 480 < len(long_[1]) < 1000, len(long_[1])
    files = {**at, f"/{FAV}": "\n".join(many[:300]).encode(), "/Music/Huge.m3u8": "\n".join(many).encode(), "/Music/Long.m3u8": "\n".join(long_).encode()}
    c = card(D / f"huge{kind}{slow}.img", files, "exfat", 200 if kind == "flac" else 40)
    # that kind of FLAC has 12 ms in a piece: with six of them in the queue it cannot wait 60 ms for each sector written
    env = {"SECTOR": 4000, "WRITE": 60000 if kind == "mp3" else 15000} if slow == "card" else {"DRAW": 14000} if slow == "drawing" else {}
    w = "wait:9000," if slow == "card" else "wait:4000,"
    end = "play,wait:12000," if kind == "flac" else ""  # while such a song plays nothing is written, but when it stands still
    # its pages: from the first to the last and back; quickly through many
    leaf = "expect:screen=1,expect:text=2 A rather long song title no 2$,m," + w + "expect:text=3 A rather long song title no 3$," + "m,wait:900," * 3 + "down," + w + "down," + w + "down,wait:200," * 60 + w
    # Home, Music, A, its first song; then Huge and Long, two of the lists beside A
    out = run(c, "wait:3500,play,wait:900,play,wait:900,play,wait:3000,expect:screen=100,back,wait:900,back," + w + "expect:nent=4,expect:sel=0,"
              f"down,wait:900,expect:sel=2,play,{w}{leaf}back,{w}expect:sel=2,next,wait:900,expect:sel=3,play,{w}{leaf}back,{w}expect:sel=3,"
              f"prev,wait:900,expect:sel=2,play,{w}down,wait:300,down,wait:300,play,{w}expect:screen=100,texts,next,{w}texts,{HEART}wait:12000,back,wait:900,{end}gaps:0", **env)
    got = [x[1:] for x in heard(out)]
    assert got == [(5, 10000), (6, 10000)], out
    text = read(c, "/" + FAV)
    assert len(text) == len(files["/" + FAV]) and text.count(b"#") == many[:300].count(there[1]) == 50 and text.replace(b"#", b"/") == files["/" + FAV], text[:300]


def slow_heart(before, mb, fs="fat32", behind=False):
    """on a card that takes 60 ms for each write the song goes on without a gap, whether the list is a new one or grows into a new sector.
    behind: or into a new cluster that lies behind the song, so that two sectors of the table change, each with its copy"""
    plays, there = {"/Music/A/1.m4a": hard("m4a")}, {"/" + FAV: b"#" * before} if before else {}
    c = card(D / f"slow{before}{mb}{fs}.img", there | plays if behind else plays | there, fs, mb)
    start = "wait:3500,play,wait:900,play,wait:900,play,wait:2000,expect:screen=100,"
    for _ in range(2):  # their file has two copies of the settings, and would grow at the same time
        run(c, start + "power,wait:300,play,wait:9000")
    run(c, start + (HEART + "wait:9000,back,wait:900,") * 3 + "gaps:0", SECTOR=4000, WRITE=60000, DRAW=14000)
    text = read(c, "/" + FAV)
    assert text == b"#" * before + b"\n#Music/A/1.m4a\n/Music/A/1.m4a", text[before:]


def times(out):
    """the clock at each step `state`"""
    return [int(m[1]) for m in re.finditer(r"^(\d+) ms: ", out, re.M)]


def hostile(slow):
    """lists that nobody has: lines of 500 folders, thousands of songs of the same name that are not there, no songs at all in
    megabytes. None may keep the keys waiting"""
    deep, same = "q/" * 500 + "Song 1.mp3", "\n".join(f"/Nowhere {i}/Song 1.mp3" for i in range(9000))
    r = random.Random(SEED)
    lists = {f"/Music/Deep {i:02}.m3u": "\n".join([deep] * 20).encode() for i in range(20)}
    lists |= {f"/Junk {i}.m3u": bytes(r.randrange(256) for _ in range(5000)) * 900 for i in range(3)}
    lists |= {"/Music/One line.m3u": b"x" * 3000000, "/Music/Nothing.pls": b"\n" * 3000000, "/Music/Remarks.m3u8": b"# nothing\r\n" * 300000}
    said = []
    for favourites_ in (same, "\n".join([deep] * 200)):
        c = card(D / f"hostile{slow}{len(said)}.img", {f"/Music/A/Song {i}.mp3": song(i, 90) for i in (1, 2)} | lists | {"/" + FAV: favourites_.encode()}, "exfat", 60)
        # Music; A, its first song; the menu and back; Favorites
        out = run(c, "wait:3500,state,play,state,wait:300,expect:screen=1,play,wait:500,play,wait:1500,expect:screen=100,m,wait:6000,expect:screen=8,"
                  + "down,wait:300," * IN_SONG["favourite"] + "expect:text=No$,play,wait:20000,expect:text=Yes$,play,wait:20000,back,wait:900,back,wait:900,expect:screen=1,back,wait:9000,"
                  "expect:screen=1,expect:sel=0,next,wait:300,play,wait:4000,expect:screen=1,back,wait:9000,expect:sel=1,gaps:0", SECTOR=slow)
        t = times(out)
        assert t[1] - t[0] < 9000, t
        said.append(t[1] - t[0])
    return f"(Music after {said} ms)"


# ---------- all the rest ----------


def long_names():
    """names of up to 255 letters, which may be three times as many bytes: what a folder can play plays, and nothing breaks"""
    said = []
    for name in ("a" * 251, "\u0436" * 125, "\u0436" * 126, "\u0436" * 251, "\u65e5" * 83, "\u65e5" * 84, "\u65e5" * 251, "\U0001f600" * 62, "\U0001f600" * 125):
        for fs in ("fat32", "exfat"):
            deep = "/Music/" + "/".join(["\u00e9" * 60] * 2)  # 250 bytes, just what a folder may have
            c = card(D / f"long{len(said)}.img", {f"/Music/{name}.mp3": song(7, 9), f"{deep}/x.mp3": song(8, 9), "/Music/L.m3u8": f"{name}.mp3\n{deep}/x.mp3\n{deep}/{name}.mp3\n/None/{name * 3}.mp3".encode()}, fs)
            fits = len(name.encode()) + 4 < 256
            out = run(c, "wait:3500,play,wait:900,next,wait:300,play,wait:900,texts,play,wait:1500,texts,next,wait:900,texts," + HEART + "back,wait:500,play,wait:300,play,wait:500,back,wait:300,back,wait:300,back,gaps:0")
            got = heard(out)
            assert got[1:] == ([(7, 1, 3), (8, 2, 3)] if fits else [(8, 1, 1), (8, 1, 1)]), (len(name), len(name.encode()), fs, got)
            said.append(len(name.encode()))
    return f"({sorted(set(said))} bytes)"


def queue(card_in, writable=1):
    """songs from anywhere, one after another, as a program asks for them; also after switching off, and never on show"""
    songs = [15, 12, 19, 11, 12] if not card_in else [3, 15, 9, 1, 12]
    c, env = storages(f"q{card_in}{writable}", {}, 30, card_in)
    if not writable:
        del env["BUILTIN_WRITE"]
    ask = f"queue:%d={'|'.join(PATHS[n] for n in songs)}"
    say = lambda x: "queue: plays" in x  # noqa: E731
    out = run(c, f"wait:3500,play,wait:900,{ask % 1},wait:900,texts" + ",next,wait:900,texts" * 5 + ",prev,wait:900,texts,gaps:0", **env)
    if not card_in and not writable:
        assert "not there" in out and not titles(out), out
        return "(nowhere to write it: says no)"
    want = [(songs[i % 5], i % 5 + 1, 5) for i in (1, 2, 3, 4, 5, 6, 5)]
    assert say(out) and heard(out) == want, (heard(out), want)
    # another one while it plays; one that is not there; and what is on show
    out = run(c, f"wait:3500,play,wait:900,texts,{ask % 3},wait:5000,{ask % 0},wait:900,{ask % 7},wait:900,queue:0=/Nothing.mp3|x,wait:900,state,back,wait:400,back,wait:900,texts,gaps:0", **env)
    assert out.count("queue: plays") == 2 and out.count("not there") == 2 and titles(out)[1:] == [songs[3], songs[0]], out
    assert re.search(rf"^\d+ ms: {songs[0]} \d of 30 s, .*playing", out, re.M) and "queue" not in "".join(x for x in out.splitlines() if x.startswith("texts")), out
    out = run(c, f"wait:3500,play,wait:300,{ask % 2},wait:12000,next,wait:3000", **env)
    out = run(c, "wait:3500,play,wait:900,texts,next,wait:900,texts", **env)
    assert heard(out) == [(songs[3], 4, 5), (songs[4], 5, 5)], out




def there(img, own_):
    """the songs that are left"""
    return [n for n, p in PATHS.items() if (img != "none" or p[1] == ":") and read(own_ if p[1] == ":" else img, p) is not None]


def deleted(where):
    """the song that plays goes, and the next one comes"""
    name, start = f"d{where}", {"card": 3, "own": 11, "list": 14, "favourite": 14, "paused": 12, "last": 11, "only": 11, "readonly": 3}[where]
    lists, cfg = {}, settings(0, PATHS[start])
    if where in ("list", "favourite"):
        at = "/Music/My list.m3u" if where == "list" else f"1:/{FAV}"
        lists, cfg = {at: [11, 14, 17, 14, 15]}, settings(0, PATHS[14], at, 1)
    if where == "only":
        lists, cfg = {"/Music/My list.m3u": [0, 11, 0, 11]}, settings(0, PATHS[11], "/Music/My list.m3u", 1)
    c, env = storages(name, lists, 20, where not in ("own", "paused", "last"), cfg)
    all_, wait = there(c, env["BUILTIN"]), "wait:3500,play,wait:900,"
    if where == "readonly":
        del env["BUILTIN_WRITE"]
        put(c, {"/A02OS.CFG": cfg})
        wait = "readonly:1," + wait
    if where in ("last", "only"):  # all songs of the folder, one after another; or the only one of the list that is there
        out = run(c, wait + DELETE * (3 if where == "last" else 1) + "expect:text=Deleted$,wait:500,expect:screen=0,expect:quiet,play,wait:900,expect:screen=1,play,wait:900,state,gaps:0", **env)
        gone = [11, 14, 17] if where == "last" else [11]
    else:
        say = "Can't delete it" if where == "readonly" else "Deleted"
        out = run(c, wait + "play,wait:500," * (where == "paused") + DELETE + f"expect:text={say}$,expect:screen=100,wait:2500,texts,wait:500,expect:speaker,state,next,wait:900,gaps:0", **env)
        gone = [] if where == "readonly" else [start]
    left = there(c, env["BUILTIN"])
    assert left == [n for n in all_ if n not in gone], (gone, left, out)
    got = titles(out)
    if where in ("list", "favourite"):
        assert got[:3] == [14, 17, 15] and heard(out)[0] == (17, 3, 5), (got, heard(out))
    elif where not in ("last", "only"):
        assert got[0] == start and got[1] != start, got
        assert heard(out)[0] == {"card": (6, 1, 1), "own": (14, 1, 2), "paused": (15, 1, 1), "readonly": (6, 2, 2)}[where], heard(out)
    return f"{got}"


def deleted_in(shuffle, start):
    """..and then all the others have their turn: the numbers are right, and a shuffled order leaves none of them out"""
    c, env = storages(f"din{shuffle}{start}", {}, 8, 0, settings(BYTE[shuffle, "off"], PATHS[start]))
    out = run(c, "wait:3500,play,wait:900," + DELETE + "wait:2600,texts,wait:8000,texts,wait:16000,expect:quiet,gaps:0", **env)
    left, got = [n for n in (11, 14, 17) if n != start], titles(out)[1:]
    assert sorted(got) == left if shuffle else got == {11: [14, 17], 14: [17], 17: [11, 14]}[start], got  # from the last one Next leads to the first
    assert heard(out)[:len(got)] == [(n, left.index(n) + 1, 2) for n in got], heard(out)


def pulled(listed):
    """the card is pulled out, and Next pressed at once: when it is back, all goes on"""
    at = "/Music/My list.m3u" if listed else ""
    c, env = storages(f"pulled{listed}", {"/Music/My list.m3u": [3, 9, 5, 9]}, 20, 1, settings(0, PATHS[5], at, 2))
    out = run(c, "wait:3500,play,wait:3000,texts,cardout,next,wait:2500,expect:quiet,cardin,wait:2500,expect:screen=0,play,wait:900,"
              "texts,next,wait:900,texts,gaps:0", **env)
    assert heard(out) == ([(5, 3, 4), (5, 3, 4), (9, 4, 4)] if listed else [(5, 2, 2), (5, 2, 2), (8, 1, 1)]), heard(out)  # the last of its folder: the next folder


def out_of_sight(what):
    """the card goes while Music shows it, or a list or folder of it, and comes back: on show is what is there"""
    c, env = storages(f"sight{what}", {"/Music/My list.m3u": [13, 3, 5], "1:/Music/Own list.m3u": [11, 3]}, 20, 1, settings(0, PATHS[3], "/Music/My list.m3u" if what == "list" else "", 1))
    way = "m,wait:150,play,wait:900," + {"top": "", "list": "play,wait:900,expect:nent=3,", "folder": "play,wait:900,expect:nent=2,"}[what]
    run(c, f"wait:3500,{way}cardout,wait:2500,expect:screen=1,expect:nent=NOW,back,wait:400,play,wait:900,expect:screen=1,expect:nent=NOW,"
           "cardin,wait:2500,expect:nent=ALL,back,wait:400,play,wait:900,expect:screen=1,expect:nent=ALL".replace("NOW", "6").replace("ALL", "12"), **env)


def in_step():
    """the card goes and comes back while a song's menu lies over a list of it, scrolled by an odd number of rows: there are folders then, whose tiles begin with a whole row"""
    c, env = storages("step", {"/Music/My list.m3u": [11, 12, 13, 14, 15, 16, 17, 18, 19] * 3}, 20, 1, settings(0, PATHS[15], "/Music/My list.m3u", 4))
    run(c, "wait:3500,play,wait:900,expect:screen=100,back,wait:400,m,wait:150,play,wait:900,expect:screen=1,expect:sel=10,play,wait:900,expect:nent=27,expect:sel=4," + "down,wait:150," * 8 +
           "playflag:900,wait:1200,expect:screen=100,m,wait:300,expect:screen=8,cardout,wait:2500,cardin,wait:2500,expect:screen=8,back,wait:500,"
           "expect:screen=100,back,wait:500,expect:screen=1,expect:sel=10,wait:900", **env)


def question():
    """the question belongs to the song that plays: with the next one it is gone. Back and Keep it leave everything as it was"""
    c, env = storages("question", {}, 8, 0, settings(BYTE[0, "all"], PATHS[11]))
    ask = "m,wait:300,m,wait:200,play,wait:300,expect:screen=9,expect:text=You can't get it back$,"
    before = IN_SONG["alarm"]  # these songs have no lyrics: behind it comes the last row
    out = run(c, f"wait:3500,play,wait:300,{ask}back,wait:300,expect:screen=8,back,wait:300,{ask}play,wait:300,expect:screen=8,back,wait:600,expect:screen=100,"
              f"next,wait:900,{ask}wait:8000,expect:screen=8,expect:sel={before + 1},down,wait:200,expect:sel=0,back,wait:300,expect:screen=100,gaps:0", **env)
    assert there(c, env["BUILTIN"]) == sorted(OWN.values()), out
    # the next one is in the player itself, where nothing can be deleted: its menu has no such row, and the one before it is highlighted
    c, env = storages("question2", {"/Music/My list.m3u": [3, 11]}, 9)
    put(c, {"/A02OS.CFG": settings(0, PATHS[3], "/Music/My list.m3u", 0)})
    del env["BUILTIN_WRITE"]
    out += run(c, f"wait:3500,play,wait:300,{ask}wait:9000,expect:screen=8,expect:sel={before},expect:text=Use as alarm$,down,wait:200,expect:sel=0,gaps:0", REDRAW=1, **env)
    return f"{titles(out)}"


def rows(sel):
    """The menu stays open while songs follow each other that have more rows or fewer: with lyrics, and where they can be deleted. What is
    highlighted stays so, or if it is not there the row before it."""
    where = "/Music/My list.m3u"  # 6, 14 and 5 have lyrics, 3, 6 and 5 can be deleted
    last = IN_SONG["alarm"]  # of the rows that every song has
    songs, want = {"Favorite": ([3, 11, 6, 14, 5], [IN_SONG["favourite"]] * 5), "Show in folder": ([3, 11, 6, 14, 5], [IN_SONG["folder"]] * 5),
                   "Use as alarm": ([3, 11, 6, 14, 5], [last] * 5), "Lyrics": ([6, 14, 5, 3, 6], [last + 1, last + 1, last + 1, last, last]),
                   "Delete song": ([3, 5, 14, 6, 11], [last + 1, last + 2, last + 1, last + 1, last])}[sel]
    up = last + 2 + (songs[0] == 6) - want[0]  # from the first row, over the end of the list
    c, env = storages(f"rows{sel}", {where: songs}, 6, 1, settings(0, PATHS[songs[0]], where, 0))
    put(c, {"/A02OS.CFG": settings(0, PATHS[songs[0]], where, 0), **{PATHS[n].replace("mp3", "lrc"): b"[00:01]La\n[00:02]" for n in (6, 5)}})
    put(env["BUILTIN"], {PATHS[14].replace("mp3", "lrc"): b"[00:01]La\n[00:02]"}, True)
    del env["BUILTIN_WRITE"]
    out = run(c, "wait:3500,play,wait:600,m,wait:300," + "m,wait:200," * up + "wait:1000," + ",wait:6000,".join(f"expect:sel={n}" for n in want) + ",gaps:0", **env)
    assert titles(out) == songs, out


def in_sight():
    """whether it is a favourite is in sight as soon as the menu opens, and right, whatever the song before was"""
    c, env = storages("sight", {"/Music/Favorites.m3u8": [14]}, 60)
    put(c, {"/A02OS.CFG": settings(0, PATHS[11])})
    del env["BUILTIN_WRITE"]
    look = "m,wait:300,expect:screen=8,expect:text=Favorite$,expect:text=%s$,wait:2500,back,wait:400,"
    out = run(c, f"wait:3500,play,wait:900,{look % 'No'}next,wait:900,{look % 'Yes'}{look % 'Yes'}prev,wait:300,prev,wait:900,{look % 'No'}gaps:0", REDRAW=1, **env)
    assert titles(out) == [11, 14, 14, 11], out


def one_name():
    """The list is known by its name, in several programs, and that is seen: it is spelled in one way only"""
    other = [f"{f.name}: {text}" for f in sorted(SRC.rglob("*.[ch]")) for text in re.findall(r'"[^"\n]*avourite[^"\n]*"', f.read_text())]
    assert not other, other


def in_the_library(n):
    """A song that was chosen in the Library is deleted there: the numbers of those behind it change, and still each row plays its own song"""
    c, env = storages(f"library{n}", {}, 20)
    songs, gone = sorted(there(c, env["BUILTIN"])), 3
    left = [x for x in songs if x != gone]
    to = lambda n, songs: "down,wait:200," * (2 + songs.index(n)) + "play,wait:900,expect:screen=100,until:done,texts,"  # noqa: E731
    out = run(c, "wait:3500," + "next,wait:200," * 3 + "play,wait:300,expect:screen=11," + "next,wait:200," * ENTRY["library"] + "play,wait:300,expect:screen=12,until:done,"
              + "down,wait:200," * 2 + "play,wait:300,until:done," + to(gone, songs) + DELETE + "expect:text=Deleted$,expect:screen=100,wait:2600,texts,"
              "back,wait:300,expect:screen=12,until:done,back,wait:300,until:done,play,wait:300,until:done," + to(n, left) +
              "m,wait:400," + "down,wait:200," * IN_SONG["folder"] + f"play,wait:900,expect:screen=1,expect:text=Song {n}$,gaps:0", **env)
    assert there(c, env["BUILTIN"]) == left, out
    assert heard(out) == [(gone, 1, len(songs)), (songs[songs.index(gone) + 1], 2, len(songs)), (n, 1, len(left))], out


def in_files(where, first):
    """A list is opened in Files: it plays from the first song on that is there. A song that is chosen there is not one of the list"""
    songs, other = [0] * first + [14, 11, 17] * (first < 16), "/Music/A/Song 3.mp3"
    c, env = storages(f"files{first}", {where: songs}, 20)
    paths = {where, *PATHS.values()}
    folders = {"/".join(p.split("/")[:i]) for p in paths for i in range(2, p.count("/") + 1)}
    to = lambda path: Pilot(*({p.removeprefix("1:"): None if p in folders else b"" for p in {*paths, *folders} if p.startswith("1:") == own_} for own_ in (0, 1))).into(path[1] == ":", path.removeprefix("1:"))  # noqa: E731
    out = run(c, TO_FILES + to(where) + "play," + ("until:text=Songs not found$,expect:playing=0,wait:2000," if first >= 16 else "wait:1200,expect:screen=100,texts,next,wait:900,texts,back,wait:400,") +
              "expect:screen=12," + "back,wait:300," * 3 + "expect:screen=11,play,wait:300,expect:screen=12," + to(other) + "play,wait:1200,expect:screen=100,texts,gaps:0", **env)
    assert heard(out) == [(14, first + 1, len(songs)), (11, first + 2, len(songs))][:2 * (first < 16)] + [(3, 1, 2)], out


def after_radio(what):
    """the radio plays, then a song from a list, or a program asks for some; closing the radio writes the settings"""
    where, songs = "1:/Music/Own list.m3u8", [11, 14, 17]
    c, env = storages(f"radio{what}", {where: songs}, 20, 0)
    then = {"list": "prev,wait:200," * 2 + "play,wait:900,expect:screen=1,m,wait:300,prev,wait:300,play,wait:900,expect:text=Own list$,down,wait:300,play,",
            "queue": f"queue:1={'|'.join(PATHS[n] for n in songs)},"}[what]
    out = run(c, "wait:3500,ladder:700," + "next,wait:200," * 4 + f"play,wait:300,expect:screen=10,wait:6000,expect:air=3,back,wait:300,{then}"
              "wait:1500,expect:air=0,expect:screen=100,texts,next,wait:1500,texts,gaps:0", **env)
    assert heard(out) == [(14, 2, 3), (17, 3, 3)], out


def anything(seed):
    """random keys, cards that come and go, Bluetooth, the radio, switching off: with lists, favourites, lyrics and deleting"""
    r = random.Random(seed)
    lists = {"/Music/My list.m3u": r.choices([0, *PATHS], k=40), "/Two.pls": r.choices([*PATHS], k=3), "/Music/A/Three.m3u8": [0, 0], "1:/Music/Own list.m3u8": r.choices([0, *PATHS], k=70),
             f"1:/{FAV}": r.choices([*PATHS], k=9), f"/{FAV}": [3]}
    c, env = storages(f"any{seed}", lists, r.choice([2, 20]), seed % 3 > 0)
    files = {p[:-3] + "lrc": f"[ti:x]\n[00:00.5]One\n[00:01.10][00:03]Two, a line that is much too long for this screen\n[00:0{seed % 9}]Three".encode() for p in PATHS.values()}
    for n, p in r.sample([*PATHS.items()], 6):  # some songs are damaged
        files[p] = r.choice([bytes(r.choice([70000, 900000])) + song(n, 20), r.randbytes(70000) + song(n, 20), r.randbytes(90000), b""])
    put(env["BUILTIN"], {p: b for p, b in files.items() if p[1] == ":"}, True)
    if c != "none":
        put(c, {p: b for p, b in files.items() if p[1] != ":"})
    if seed % 4 == 3:
        env["BUILTIN_WRITE"] = r.randrange(5, 60)
    menu = {"KEYS": "4,3,3,3,6,6,6,6,5,1,2,4,3,3,8"} if seed % 2 else {}
    if seed % 3 == 0:  # Bluetooth, the battery, held buttons: that often ends in switching off
        menu["EVENTS"] = "1"
    p = subprocess.run(["nice", SIM, str(c), f"wait:3500,rand:{500 if seed % 3 == 0 else 1200},wait:3000"], capture_output=True, text=True, env={**ENV, "REDRAW": "1", "SEED": str(seed), "KEPT": str(D / f"any{seed}.kept"), "BTPAIRED": str(seed % 3), **menu, **{k: str(v) for k, v in env.items()}})
    said = (p.stdout + p.stderr).strip().splitlines()
    assert p.returncode == 0 or re.search(r"\[(POWER OFF|REBOOT|USB)", said[-1]), "\n".join(said[-12:])
    return said[-1][:60]


MODES = [(s, r) for s in (0, 1) for r in ("off", "all", "one")]
tests = [(reading, s) for s in range(SEED * 100, SEED * 100 + 5)] + [(damaged, s) for s in range(SEED * 100, SEED * 100 + 2)]
tests += [(f, *k, *m) for f in (order, ends) for k in KINDS for m in MODES]
tests += [(opened, *k) for k in KINDS] + [(resumed, *k, s) for k in KINDS for s in (0, 1)] + [(forgotten,), (too_long, 244), (too_long, 245), (too_long, 255)]
tests += [(changed, how, s) for how in ("out", "gone", "empty", "nowhere", "one", "shorter", "without", "moved", "turned", "larger") for s in (0, 1)]
tests += [(favourites, w) for w in ("alone", "both", "card", "exfat", "fat16")] + [(on_the_card,), (web, "vlc"), (web, "whole"), (web, "no"), (lost_letters, "fat32"), (lost_letters, "exfat"), (while_it_plays,), (refused_later,)] + [(later, w) for w in LATER] + [(later, w, 1) for w in ("next", "ends", "paused", "off", "again", "deleted")] + [(out_of_it, h, d, s) for h in ("next", "ends", "prev") for d in (0, 1) for s in (0, 1)] + [(refused, w) for w in ("full", "readonly", "nowhere")]
tests += [(power_lost, k, w) for k in ("own", "fat32", "fat16", "exfat") for w in ("first", "add", "remove")] + [(power_lost, "exfat", w, n) for n in {2, *random.Random(SEED).sample(range(1, 16), 4)} for w in ("add", "remove")]
tests += [(slow_heart, n, mb) for n, mb in ((0, 40), (0, 300), (505, 300))] + [(slow_heart, n, mb, fs, True) for n, mb, fs in ((507, 40, "fat32"), (4091, 300, "fat32"), (2043, 100, "fat16"), (4091, 300, "exfat"))] + [(hostile, s) for s in (1000, 4000)] + [(huge, k, s) for k in ("mp3", "flac") for s in ("", "card", "drawing")]
tests += [(long_names,), (queue, 1), (queue, 0), (queue, 0, 0), (question,), (after_radio, "list"), (after_radio, "queue")] + [(in_the_library, n) for n in (6, 12, 19)] + [(in_files, w, n) for w in ("/Music/My list.m3u", "1:/Music/Own list.pls") for n in (0, 3, 16)] + [(rows, r) for r in ("Favorite", "Show in folder", "Use as alarm", "Lyrics", "Delete song")] + [(in_sight,), (one_name,)]
tests += [(deleted, w) for w in ("card", "own", "list", "favourite", "paused", "last", "only", "readonly")] + [(deleted_in, s, n) for s in (0, 1) for n in (11, 14, 17)] + [(pulled, 0), (pulled, 1)] + [(in_step,)] + [(out_of_sight, w) for w in ("top", "list", "folder")] + [(anything, s) for s in range(SEED * 100, SEED * 100 + 8)]

if __name__ == "__main__":
    every(tests)
