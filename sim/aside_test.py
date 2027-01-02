#!/usr/bin/env python3
"""Now playing and the menu of its song look the same wherever the song was opened: in Music, the Library, Files or the Recorder. The last
three make room in memory for that (app_aside() in app.h) and come back afterwards: to the same row of the same page, whatever was done
meanwhile. aside_test.py. ONLY=text: just the tests with that in their name, JOBS=N: so many at a time, SEED=N: other random places"""
import random
import re

import numpy as np
from PIL import Image

import memos_test as memos
import tagged
from cards import SEED, Broken, D, card, every, hard, own, read, run, settings
from memos_test import Rec, marks
from pictures import jpeg, scene
from rows import ENTRY, IN_SONG
from wakes import chip

MORE = "next,wait:120," * 3 + "play,wait:300,expect:screen=11,"
NP, MENU, PROGRAM = "expect:screen=100,", "expect:screen=8,", "expect:screen=12,"
BACK, HOLD = "back,wait:900,", "playflag:900,wait:1500,"
REAL = dict(SYSREAD=6000, SECTOR=1000, WRITE=1500, NANDPAGE=6000)  # microseconds, as they were measured on a player
LISTS = ("library", "files", "recorder")
CLOCK = "2026-12-30 14:32:10"

# ---------- what there is ----------

ALBUMS = {"Night Rivers": "Blue Trio", "Seven Lamps": "Glass Band", "Snow, Smoke": "Zoe Winter"}  # no name so long that it moves


def quiet(secs):
    """an MP3 without a sound: so the picture of Now playing is the same whenever it is looked at"""
    return (b"\xff\xfb\x10\xc4" + bytes(100)) * (secs * 38)


def tagged_song(title, artist, album, track, genre="Pop", secs=200, sound=None):
    return tagged.id3v2(dict(title=title, artist=artist, album=album, track=str(track), genre=genre), 3, sound=sound or quiet(secs))


def music(covers=True, tracks=6):
    """albums of one artist each, with a cover"""
    files = {}
    for n, (album, artist) in enumerate(ALBUMS.items()):
        for t in range(1, tracks + 1):
            files[f"/Music/{album}/{t:02} {'abc'[n]}.mp3"] = tagged_song(f"Song {t}{'abc'[n]}", artist, album, t, ("Pop", "Rock", "Jazz")[n])
        if covers:
            files[f"/Music/{album}/cover.jpg"] = jpeg(scene(300, 300, n + 1))
    return files


def recordings(n, secs=300):
    """the newest one is the last: Memo n"""
    return [Rec(f"MEMO{i:04}.WAV", f"2026-12-{1 + i // 24:02} {i % 24:02}:15", secs, bare=True) for i in range(1, n + 1)]


def both(name, recs=40, files=None, **k):
    """a card with music and recordings"""
    return memos.storage(name, recordings(recs), others=[*(files or music()).items()], **k)


def tile(name):
    return "wait:3500," + MORE + "next,wait:120," * ENTRY[name] + "play,wait:600," + PROGRAM


def down(n): return "down,wait:120," * n


# The third song of the second album, from everywhere; each way begins with the player being switched on
WAY = {
    "music": "wait:3500,play,wait:500,expect:screen=1,until:covers,next,wait:200,play,wait:500," + down(2),
    "library": tile("library") + "until:done,down,wait:200,play,until:seen,down,wait:200,play,until:seen," + down(4) + "wait:300,",
    "files": tile("files") + "play,wait:400,play,wait:400,down,wait:200,play,wait:400," + down(2)}


def picture(name):
    return np.asarray(Image.open(D / f"{name}.ppm")).astype(int)


def same(a, b, rows=slice(None), but=None):
    """two pictures to the pixel; but: a box that may differ"""
    x, y = picture(a), picture(b)
    if but:
        for p in (x, y):
            p[but[1]:but[3], but[0]:but[2]] = 0
    wrong = np.argwhere((x[rows] != y[rows]).any(-1))
    if len(wrong):
        (y0, x0), (y1, x1) = wrong.min(0), wrong.max(0)
        raise Broken(f"{a} and {b} differ in {len(wrong)} pixels, from {x0},{y0 + (rows.start or 0)} to {x1},{y1 + (rows.start or 0)}")


def look(name, late=0):
    """Now playing with a song that has been stopped, its menu, and Now playing once more"""
    return f"play,wait:{3400 + late},{NP}expect:playing=1,play,wait:1900,shot:{D / name}-now.ppm,m,wait:1900,{MENU}shot:{D / name}-menu.ppm,back,wait:900,{NP}shot:{D / name}-again.ppm,back,wait:900,"


# ---------- the same everywhere ----------

def same_picture(theme, where="card"):
    """the third song of an album: every pixel of Now playing and of its menu is as from Music"""
    files = music()
    for name in WAY:
        if where == "card":
            img, env = card(D / "a.img", files | {"/A02OS.CFG": settings(0, theme=theme)}, mb=60), {}
        else:
            img, env = "none", {"BUILTIN": own(D / "a.img", files)}
        run(img, WAY[name] + look(name) + ("expect:screen=1" if name == "music" else PROGRAM.strip(",")), **env)
        same(f"{name}-now", f"{name}-again")
        for shot in "now", "menu":
            same(f"music-{shot}", f"{name}-{shot}")
    assert len(np.unique(picture("music-menu")[4:46, 6:48].reshape(-1, 3), axis=0)) > 90, "there is no cover"


def same_memo(theme):
    """a memo from the Recorder as from Files, or as a song in Music, but for its number: the newest is the first there"""
    files = {f"/{folder}/MEMO{i:04}.WAV": memos.wav(20) for folder in ("REC", "Music/Memos") for i in range(1, 7)} | {"/A02OS.CFG": settings(0, theme=theme)}
    ways = {"recorder": tile("recorder") + "wait:600," + down(4), "files": tile("files") + "play,wait:400,down,wait:200,play,wait:400," + down(2),
            "music": "wait:3500,play,wait:500,play,wait:500," + down(2)}
    for name, way in ways.items():
        for late in 0, 30, -30:  # a few ms at the start of the song decide which picture of the sound is the last one before it stops: maybe it is the next
            run(card(D / "a.img", files, mb=60), way + look(name, late) + ("expect:screen=1" if name == "music" else PROGRAM.strip(",")), CLOCK=CLOCK)
            try:
                same("recorder-now", f"{name}-now", slice(18, None))
                break
            except Broken:
                if late < 0:
                    raise
        same("recorder-menu", f"{name}-menu", but=(4, 2, 53, 51) if name == "music" else None)  # only in its own folder it has a microphone


def moves():
    """the picture of the sound moves as often as from Music, once the way back is ready; nothing is read for it but the song"""
    n = {}
    for name in WAY:
        files = music(tracks=5) | {f"/Music/{album}/03 {'abc'[i]}.mp3": hard("mp3") for i, album in enumerate(ALBUMS)}
        out = run(card(D / "a.img", files, mb=60), WAY[name] + f"play,wait:9000,{NP}reads:9999,sent:80,wait:5000,sent:80,reads:0,gaps:0", DRAW=1900, DECODE=8600, **REAL)
        a, b = (int(t) for t in re.findall(r"row 80 was sent (\d+) times", out))
        n[name] = b - a
    assert min(n.values()) > 20 and max(n.values()) - min(n.values()) <= 1, n
    return f"{n['music']} pictures in 5 s, from everywhere"


# ---------- and back ----------

def place(which, r):
    """the way to a song or memo somewhere"""
    if which == "recorder":
        return tile(which) + "wait:600," + down(r.randrange(2, 38))
    if which == "files":
        return tile(which) + "play,wait:400,play,wait:400," + down(r.randrange(3)) + "play,wait:400," + down(r.randrange(6))
    page = r.randrange(5)  # artists, albums, genres, songs, or by its first letter
    way = tile(which) + "until:done," + down(page) + "play,until:seen,"
    if page < 3:
        return way + down(r.randrange(3)) + "play,until:seen," + down(2 + r.randrange(6))
    if page == 3:
        return way + down(2 + r.randrange(18))
    names = " ".join([*ALBUMS, *ALBUMS.values(), "Pop Rock Jazz Song 1 2 3 4 5 6"]).upper().replace("THE ", "")
    letters = sorted({w[0] for w in names.split()})
    return way + "prev,wait:80," * len(letters) + "next,wait:80," * letters.index("S") + "play,until:seen," + down(3 + r.randrange(12))  # behind two albums


MEANWHILE = {
    "nothing": "wait:900,", "a pause": "play,wait:1500,play,wait:300,", "its menu": "m,wait:1700,back,wait:300,", "twice": "m,wait:300,back,wait:300,m,wait:900,back,wait:300,",
    "Shuffle on and off": "m,wait:300,play,wait:300,play,wait:300,back,wait:2500,", "a favorite": "m,wait:300," + down(IN_SONG["favourite"]) + "play,wait:600,play,wait:600,back,wait:300,",
    "in the dark": "wait:33000,expect:dark,voldn,volup,wait:2500,", "in the menu, in the dark": "m,wait:33000,expect:dark,voldn,volup,wait:2500,back,wait:300,",
    "the next song": "next,wait:900,", "from the start": "wait:3500,prev,wait:900,"}


def same_row(which, seed):
    """from a random place, twice, with other things done meanwhile: the page is as it was, but for the sign of the memo that plays"""
    r = random.Random(SEED * 100 + seed)
    way = place(which, r)
    img = both("a.img")
    what = r.sample([k for k in MEANWHILE if which != "recorder" or k != "the next song"], 3)
    again = HOLD if which == "files" else "play,wait:1200,"  # there Play says that it plays already
    steps = "".join(f"{again if i else 'play,wait:1200,'}{NP}{MEANWHILE[w]}{NP}back,wait:900,{PROGRAM}shot:{D / f'after{i}'}.ppm,texts," for i, w in enumerate(what))
    run(img, way + f"wait:700,shot:{D / 'before'}.ppm," + steps.strip(","), CLOCK=CLOCK, REDRAW=1)
    if which != "recorder":
        same("before", "after0")
    for i in range(1, len(what)):
        same("after0", f"after{i}")
    return ", ".join(what)


# from a song or memo in its list to another page there, or to the row behind all songs
PAGES = {"files, the menu of a song": ("files", "next,wait:400,"), "files, the menu of a folder": ("files", "back,wait:400,next,wait:400,"), "files, New folder": ("files", "m,wait:200," * 3), "recorder, its menu": ("recorder", "next,wait:400,")}


def same_page(name, seed):
    """what is open in the program is there again after Now playing and the song's menu. If the tone is opened from that, the program ends, and it draws nothing then"""
    which, there = PAGES[name]
    what = random.Random(SEED * 100 + seed).choice([k for k in MEANWHILE if k != "the next song"])
    song = f"{HOLD}{NP}{MEANWHILE[what]}{NP}back,wait:900,{PROGRAM}shot:{D / 'after'}.ppm,"
    tone = f"{HOLD}{NP}{in_menu('tone', 'next')}back,wait:900,{MENU}back,wait:900,{NP}back,wait:900,expect:screen=11"
    run(both("a.img", 6), AT[which][0] + f"play,wait:1200,{NP}back,wait:900,{there}wait:900,shot:{D / 'before'}.ppm," + song + tone, CLOCK=CLOCK, REDRAW=1)
    same("before", "after")
    return what


# ---------- what may happen meanwhile ----------

# At a song or a memo, the one before and the one after it in the list. Six recordings are there, the newest one, Memo 6, on top
AT = {"library": (tile("library") + "until:done," + down(3) + "play,until:seen," + down(8) + "m,wait:200," * 2, "Song 2a", "Song 2b", "Song 2c"),
      "files": (tile("files") + "play,wait:400,play,wait:400,down,wait:200,play,wait:400," + down(2), "02 b.mp3", "03 b.mp3", "04 b.mp3"),
      "recorder": (tile("recorder") + "wait:600," + down(3), "Memo 5", "Memo 4", "Memo 3")}


def in_menu(name, key="play"): return "m,wait:300," + down(IN_SONG[name]) + key + ",wait:900,"


DELETE = "m,wait:300,m,wait:200,play,wait:300,expect:screen=9,down,wait:200,play,"


def without(img, way, files, recs, back, then, on="", more=""):
    """the song or memo at the end of this way is deleted: the page is as if there had never been this one, and the light is where it was.
    then: the way to the same page then, by the name of what is gone; or on: the row that is highlighted, if no way leads there.
    more: what comes before Back, such as another one that is deleted"""
    run(img, way + f"wait:700,play,wait:1500,{NP}{DELETE}{more}wait:4000,{back}{PROGRAM}wait:3000,shot:{D / 'after'}.ppm" + (f",expect:on={on}$" if on else ""), CLOCK=CLOCK, REDRAW=1)
    gone = [f for f in files if read(img, f) is None] + [f"/REC/{r.name}" for r in recs if read(img, f"/REC/{r.name}") is None]
    assert len(gone) == 1 + more.count(DELETE), gone
    if on:
        return gone[0]
    left = memos.storage("b.img", [r for r in recs if f"/REC/{r.name}" not in gone], others=[(f, b) for f, b in files.items() if f not in gone])
    run(left, then(gone[0]) + f"wait:3000,shot:{D / 'before'}.ppm", CLOCK=CLOCK)
    same("before", "after")
    return gone[0]


def deleted(which, seed):
    """from its own menu, anywhere"""
    files, recs, way = music(), recordings(40), place(which, random.Random(SEED * 100 + seed))
    page = random.Random(SEED * 100 + seed).randrange(5)

    def then(name):
        """the last one of an album, or of all songs: then the one before it"""
        return way.removesuffix(down(1)) if which == "library" and re.search("/06 .[.]" if page < 3 else "/06 c[.]", name) and page < 4 else way
    return without(memos.storage("a.img", recs, others=[*files.items()]), way, files, recs, "" if which == "recorder" else BACK, then)


def two_deleted(seed):
    """one after the other, from the list of all songs: the second one at once, or when the Library has read everything again"""
    r, files = random.Random(SEED * 1000 + seed), music()
    way = tile("library") + "until:done," + down(3) + "play,until:seen," + down(2 + r.randrange(15))
    pause = (100, 900, 4000)[seed % 3]
    return without(memos.storage("a.img", [], others=[*files.items()]), way, files, [], BACK, lambda _: way, more=f"wait:{pause},{NP}{DELETE}")


# Genres, their artists, the albums of these, and how many songs each has
MANY = {"Jazz": {"Ann": {"Ash": 3, "Birch": 2, "Cedar": 4}, "Ben": {"Dill": 3}}, "Pop": {"Cat": {"Elm": 3, "Fir": 1}, "Dan": {"Gum": 4, "Hazel": 3, "Ivy": 2}}, "Rock": {"Eve": {"Juniper": 5}}}


def deleted_deep(seed):
    """from the page of an album that was reached through its genre, its artist, or both; also its last song"""
    r = random.Random(SEED * 1000 + seed)
    songs = [(g, a, b, n) for g in MANY for a in MANY[g] for b in MANY[g][a] for n in range(1, MANY[g][a][b] + 1)]
    genre, artist, album, n = r.choice(songs)
    files = {f"/Music/{b}/{k}.mp3": tagged_song(f"{b} {k}", a, b, k, g) for g, a, b, k in songs}
    page = r.randrange(3)
    way = [tile("library") + "until:done," + down(page)]  # each step begins with Play
    if page == 0:
        way.append(down([a for g in MANY for a in MANY[g]].index(artist)))
    elif page == 1:
        way.append(down([b for g in MANY for a in MANY[g] for b in MANY[g][a]].index(album)))
    else:
        way.append(down([*MANY].index(genre)))
        if len(MANY[genre]) > 1:
            way.append(down(3 + [*MANY[genre]].index(artist)))
    albums, all_songs = MANY[genre][artist], MANY[genre][artist][album]
    if page != 1 and len(albums) > 1:
        way.append(down(3 + [*albums].index(album)))
    opened = "play,until:seen,"
    then = opened.join(way + [down(1 + n - (n == all_songs))]) if all_songs > 1 else opened.join(way)
    # If nothing is left of an album, nothing follows, and it is the list from which that was opened: also if that has only one album now
    name = without(card(D / "a.img", files), opened.join(way + [down(1 + n)]), files, [], BACK * (all_songs > 1), lambda _: then, "Elm" if all_songs == 1 and page != 1 else "")
    return f"{('artists', 'albums', 'genres')[page]}, {genre}, {artist}, {name}"


def quick(which):
    """with the times of a real player the page is there at once, in one go from top to bottom, whatever the song needs at that moment"""
    first, last = [], []
    for late in range(0, 100, 20):
        run(both("a.img", 6), AT[which][0] + f"wait:700,play,wait:{4000 + late},{NP}film:{D / 'f'}:10:70,back,wait:1200,{PROGRAM}gaps:0", CLOCK=CLOCK, **REAL)
        film = [picture(f"f{i:03}") for i in range(70)]
        there = [[i for i, p in enumerate(film) if (p[y:y + 20] == film[-1][y:y + 20]).all(-1).mean() > .9][0] * 10 for y in range(0, 160, 20)]
        first.append(there[0]), last.append(max(there))
    assert max(first) <= 130 and min(first) <= 120 and max(last) <= 200, (first, last)
    return f"the first rows after {first} ms, all after {last}"


def long_list(kind, pages, slow):
    """while the list of what is to be played is still written, the menu has its cover, and Back leads to the page; and the music never stops"""
    files = {f"/Music/a/00 first.{kind}": hard(kind)} | {f"/Music/{'abcdefgh'[i % 8]}/{i}.mp3": tagged_song(f"Title {i:03}", "Zoe Winter", "Snow", i % 40, secs=9) for i in range(1, 300)}
    files |= {f"/Music/{c}/cover.jpg": jpeg(scene(300, 300, 1)) for c in "abcdefgh"}
    img = both("a.img", 1, files, mb=400)
    first = tile("library") + "until:done," + down(3) + "play,until:seen," + down(2)
    out = run(img, first + f"play,wait:{500 * slow},{NP}m,wait:{2500 * slow},{MENU}shot:{D / 'menu'}.ppm,back,wait:{700 * slow},{NP}back,wait:{900 * slow},{PROGRAM}{HOLD}wait:{500 * slow},{NP}until:done,wait:300,"
              f"play,wait:300,expect:quiet,forget,play,wait:900,expect:text=1 / 300$,m,wait:900,back,wait:900,gaps:0,reads:9999,wait:4000,reads:0,back,wait:900,{PROGRAM}gaps:0", CLOCK=CLOCK, REDRAW=1, **REAL | {"SYSREAD": pages})
    assert len(np.unique(picture("menu")[4:46, 6:48].reshape(-1, 3), axis=0)) > 90, "there is no cover"
    return re.findall(r"QUEUE: .*", out)[-1]


def memo_things():
    """a memo's number and marks, and Next and Prev among memos: the Recorder knows them, and comes back for each"""
    img = memos.storage("a.img", [Rec(f"MEMO{i:04}.WAV", f"2026-12-29 {i:02}:15", 30, bare=True, marks=marks(4, 9) if i == 4 else None) for i in range(1, 7)])
    stop = "wait:2500,play,wait:1900,"  # after three seconds
    run(img, AT["recorder"][0] + f"down,wait:200,play,wait:900,{NP}expect:text=4 / 6$,expect:text=Memo 3$,{stop}shot:{D / 'one'}.ppm,play,wait:300,forget,next,wait:900,{NP}expect:text=5 / 6$,expect:text=Memo 2$,"
        f"prev,wait:900,{NP}expect:text=4 / 6$,expect:text=Memo 3$,{stop}shot:{D / 'two'}.ppm,m,wait:1900,{MENU}back,wait:900,{NP}prev,wait:900,prev,wait:900,{NP}expect:text=Memo 4$,"
        f"next,wait:300,expect:text=Mark 1$,next,wait:300,expect:text=Mark 2$,reads:9999,wait:2000,reads:0,back,wait:900,{PROGRAM}wait:300,play,wait:900,expect:text=Memo 4$", CLOCK=CLOCK, REDRAW=1)
    same("one", "two")


def card_goes(which, other):
    """pulled out while Now playing is on show, or quickly exchanged for another: nothing is left of what was on it"""
    img, second = both("a.img", 6), card(D / "b.img", {"/Music/Other/Somebody else.mp3": tagged_song("Somebody else", "Else", "Other", 1)}, mb=60)
    way = AT[which][0] + f"play,wait:1500,{NP}m,wait:900,back,wait:300,"
    way += f"card:{second},wait:4000,expect:playing=0," if other else f"cardout,wait:3500,expect:playing=0,expect:text=Card removed$,card:{second},wait:4000,"
    way += "back,wait:300," * 5 + "expect:screen=0,play,wait:300,expect:screen=11,"  # More is highlighted
    way += "play,wait:600," + PROGRAM + {"library": "until:done,down,wait:200,down,wait:200,play,until:seen,wait:300,expect:text=Somebody else$",
                                         "files": "play,wait:400,play,wait:400,expect:text=Other$", "recorder": "expect:notext=Memo"}[which]
    run(img, way, CLOCK=CLOCK, REDRAW=1)


def card_comes(which):
    """A card with settings on it is put in while the cover in the menu of the song is being made, or is there: the artwork is behind everything as before"""
    files = music()
    late = card(D / "late.img", {"/Music/Other/a.mp3": tagged_song("Somebody else", "Else", "Other", 1), "/A02OS.CFG": settings(0)}, mb=60)
    for n, ms in enumerate((0, 20, 60, 150, 900, 2500)):
        run("none", WAY[which] + f"play,wait:1500,{NP}m,wait:{ms},card:{late},wait:{1700 + 37 * n},{MENU}back,wait:2500,{NP}m,wait:900,{MENU}back,wait:900,{NP}wait:100", BUILTIN=own(D / "a.img", files), REDRAW=1)


def alarm(which):
    """it rings over Now playing. Afterwards the song goes on, and the program is there"""
    rings = "clock:2026-12-30 06:59:57" + chip("2026-12-30 07:00", 0) + ",wait:4000,expect:rings=1,ladder:560,wait:1300,ladder:837,wait:4500,expect:rings=0,"
    run(both("a.img", 6), AT[which][0] + f"play,wait:1500,{NP}{rings}expect:playing=1,{NP}m,wait:900,{MENU}{rings}expect:playing=1,{NP}back,wait:900,{PROGRAM}down,wait:300,{PROGRAM}wait:100", CLOCK=CLOCK, REDRAW=1)


def reads_in_the_dark():
    """what the Library has not read when a song is opened it reads while the light is out"""
    files = {f"/Music/{i // 20}/{i}.mp3": tagged_song(f"Title {i:03}", f"Artist {i // 40}", f"Album {i // 20}", i % 20, secs=9) for i in range(400)}
    for wait, says in ("wait:900,", "expect:text=Still finding songs$"), ("wait:45000,expect:dark,voldn,voldn,wait:900,", "expect:notext=Still finding songs"):
        run(both("a.img", 1, files), tile("library") + down(2) + f"play,until:seen,{down(3)}until:seen,play,until:seen,wait:900,{NP}{wait}back,wait:900,{PROGRAM}forget,m,wait:300,down,wait:300,{says}", CLOCK=CLOCK, REDRAW=1, SECTOR=3000)


def elsewhere(which):
    """from the menu of the song into its folder, or to the equalizer, for which the program has to go; and switched off"""
    way = AT[which][0] + f"play,wait:1500,{NP}"
    folder = "expect:playing=1,expect:screen=1,back,wait:300,back,wait:300,back,wait:300,back,wait:300,expect:screen=0"
    run(both("a.img", 6), way + in_menu("folder") + folder, CLOCK=CLOCK, REDRAW=1)
    run(both("a.img", 6), way + in_menu("tone", "next") + f"{PROGRAM}back,wait:900,{MENU}back,wait:900,{NP}expect:playing=1,back,wait:900,expect:screen=11,play,wait:900,{PROGRAM}wait:100", CLOCK=CLOCK, REDRAW=1)
    out = run(both("a.img", 6), way + "power,wait:900,play,wait:9000,off:5,wait:4000,expect:screen=0", CLOCK=CLOCK, REDRAW=1)
    assert which != "library" or out.count("LIBRARY: ") == 1, "it was not closed"


def not_there(which):
    """its code cannot be read again: then it is closed, says so, and the music plays on"""
    way, gone, says = AT[which][0] + f"play,wait:1500,{NP}", "set:NOPROGRAM=1,", "expect:screen=11,expect:text=Can't open: try again$,set:NOPROGRAM=,play,wait:900,expect:screen=12,"
    plays = "expect:playing=1,"
    run(both("a.img", 6), way + gone + "back,wait:900," + plays + says + f"{HOLD}{NP}wait:100", CLOCK=CLOCK, REDRAW=1)
    run(both("a.img", 6), way + gone + "wait:33000,expect:dark,voldn,wait:900,m,wait:900,back,wait:900,back,wait:900," + plays + says + "wait:100", CLOCK=CLOCK, REDRAW=1)
    run(both("a.img", 6), way + gone + in_menu("tone", "next") + f"{MENU}{plays}set:NOPROGRAM=,back,wait:900,{NP}back,wait:900,expect:screen=11,wait:100", CLOCK=CLOCK, REDRAW=1)
    run(both("a.img", 6), way + gone + "next,wait:900,next,wait:900,back,wait:900,set:NOPROGRAM=,back,wait:900,wait:100", CLOCK=CLOCK, REDRAW=1)
    for part in range(1, 4 if which == "library" else 3 if which == "files" else 1):  # one of its parts
        run(both("a.img", 6), way + f"set:NOPART={part},back,wait:900,down,wait:300,play,wait:900,back,wait:900,set:NOPART=,back,wait:900,back,wait:900,wait:100", CLOCK=CLOCK, REDRAW=1)


def taken_away():
    """the simulator notices a function that goes on after its code was written over, and lets one wait there that never does (code_goes() in sim.c)"""
    img = both("a.img", 1)
    assert "GONE" in run(img, "wait:3500,goes:0")
    try:
        run(img, "wait:3500,goes:1,wait:100")
    except Broken as e:
        assert "goes on after something else was written over its code" in str(e), e
    else:
        raise Broken("nobody has noticed it")


def anything(which, seed):
    """any buttons, while a card goes and comes, headphones connect, the battery gets low..."""
    way = place(which, random.Random(SEED * 100 + seed))
    run(both("a.img", 12), way + "wait:300,play,wait:900,rand:400,wait:3000", CLOCK=CLOCK, REDRAW=1, EVENTS=1, SEED=SEED * 100 + seed)


if __name__ == "__main__":
    every([(same_picture, 0), (same_picture, 6), (same_picture, 4, "own"), (same_memo, 0), (same_memo, 8), (moves,)] + [(same_row, which, i) for which in LISTS for i in range(2)] + [(same_page, name, i) for i, name in enumerate(PAGES)]
          + [(deleted, which, i) for which in LISTS for i in range(2)] + [(two_deleted, i) for i in range(2)] + [(deleted_deep, i) for i in range(4)] + [(quick, which) for which in LISTS] + [(long_list, "flac", 6000, 1), (long_list, "mp3", 60000, 3), (memo_things,)]
          + [(card_goes, which, other) for which in LISTS for other in (0, 1)] + [(card_comes, which) for which in WAY] + [(alarm, which) for which in LISTS] + [(reads_in_the_dark,), (taken_away,)] + [(elsewhere, which) for which in LISTS]
          + [(not_there, which) for which in LISTS] + [(anything, which, i) for which in LISTS for i in range(2)])
