#!/usr/bin/env python3
"""One handwriting on every screen (docs/dev/design.md): the question before anything is lost, messages, and the sentences that explain a page.
looks_test.py [name of a test]..."""
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

import fat
import id3
from rows import APP, APPS, ENTRY, IN_SONG, ROW, SEL, SRC, names
from wakes import chip

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import kept  # noqa: E402

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
FAST = {"DRAW": "1500"}
number = count()
LONG = "A name that goes on and on, and does not fit into any line"
WHO = ("Low Tide", "Mira Sol"), ("High Tide", ""), ("The Sea and the Road", "The Harbour Band")  # the last title and its artist are too long


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, stdout=subprocess.DEVNULL, env=ENV)


def wav(name, secs):
    n = 22050 * 2 * secs
    (D / name).write_bytes(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
    return D / name


def storages():
    """something of every kind, on a card and in the player"""
    long, short = wav("long.wav", 60), wav("short.wav", 12)
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x128:r=10:d=20", "-f", "lavfi", "-i", "sine=d=20:r=22050", "-c:v", "mjpeg", "-q:v", "5", "-c:a", "pcm_s16le", "-ac", "1", D / "film.avi")
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1", "-frames:v", "1", D / "photo.jpg")
    (D / "book.txt").write_text("Chapter 1\n\n" + "It was a bright day, and nobody had anything to do. " * 200)
    (D / "broken.avi").write_bytes(b"no film" * 100)
    files = [(short, "Music/A/One.wav"), (long, "Music/A/Two.wav"), (short, "Music/B/Three.wav"), (D / "photo.jpg", "Photos/1 Lake.jpg"), (D / "photo.jpg", f"Photos/2 {LONG}.jpg"),
             (D / "book.txt", "Books/1 Sea.txt"), (D / "book.txt", f"Books/2 {LONG}.txt"), (D / "film.avi", "Videos/1 Ferry.avi"), (D / "broken.avi", "Videos/2 Broken.avi")]
    for img, sector in (D / "card.img", 512), (D / "own.img", 1024):
        sh("truncate", "-s", "100M", img)
        sh("mkfs.fat", "-F", "32", "-S", sector, "-s", "1", img)
        sh("mmd", "-i", img, *("::" + x for x in ("Music", "Music/A", "Music/B", "Photos", "Books", "Videos")))
        for src, dst in files:
            sh("mcopy", "-i", img, src, "::" + dst)
    sh("cp", D / "card.img", D / "many.img")
    for i in range(20):
        sh("mcopy", "-i", D / "many.img", wav("a.wav", 1), f"::Music/A/a{i:02}.wav")
    sh("mmd", "-i", D / "many.img", "::Pictures")  # with a second folder they are in a list
    sh("mcopy", "-i", D / "many.img", D / "photo.jpg", "::Pictures/3 Shore.jpg")
    for name in "bare", "raw", "who", "new":
        sh("truncate", "-s", "100M", D / f"{name}.img")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "new.img")
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=40:r=44100", "-write_xing", "0", "-id3v2_version", "0", D / "plain.mp3")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "who.img")
    sh("mmd", "-i", D / "who.img", "::Music", "::Music/Who")
    for i, (title, artist) in enumerate(WHO):
        (D / "who.mp3").write_bytes(id3.tag(3, "TIT2", id3.utf16(title), "TPE1", id3.utf16(artist)) + (D / "plain.mp3").read_bytes())
        sh("mcopy", "-i", D / "who.img", D / "who.mp3", f"::Music/Who/{i}.mp3")
    sh("mcopy", "-i", D / "who.img", D / "photo.jpg", "::Music/Who/cover.jpg")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "bare.img")
    sh("mmd", "-i", D / "bare.img", "::Music", "::Music/Empty", "::Music/Full")
    sh("mcopy", "-i", D / "bare.img", short, "::Music/Full/One.wav")
    sh("truncate", "-s", "100M", D / "wide.img")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "wide.img")
    sh("mmd", "-i", D / "wide.img", "::Music")
    sh("mcopy", "-i", D / "wide.img", short, "::Music/Home by Dawn.wav")  # in bold as wide as the display is between its edges


def files_on(img):
    try:
        return {k for k, v in fat.Volume(fat.opened(img)).files().items() if v is not None and not k.startswith("/A02")}
    except ValueError:  # it has no file system
        return set()


class Run:
    """The simulator on a copy of the storages: what it printed, the pictures it took, and what is there afterwards. {A sentence} among the
    steps has to be on the display then, over however many lines"""

    def __init__(self, steps, card="card", own=None, ok=True, **env):
        d = D / str(next(number))
        d.mkdir()
        there = {}
        for name, img in ("card", card), ("own", own):
            if img:
                there[name] = d / f"{name}.img"
                sh("cp", "--sparse=always", D / f"{img}.img", there[name])
        sentences = re.findall(r"\{(.*?)\}", steps)
        steps = re.sub(r"\{.*?\}", "texts", re.sub(r"film:(\w+)", rf"film:{d}/\1", re.sub(r"shot:(\w+)", rf"shot:{d}/\1.ppm", steps)))
        env = {**ENV, "REDRAW": "1", **FAST, **{k: str(v) for k, v in env.items()}, **({"BUILTIN": str(there["own"])} if own else {})}
        p = subprocess.run([SIM, there.get("card", "none"), "wait:3500," + steps.rstrip(",")], capture_output=True, text=True, env=env)
        self.out = p.stdout + p.stderr
        assert not ok or not p.returncode, self.out[-500:]
        for sentence, seen in zip(sentences, re.findall(r"^texts (.*)", self.out, re.M), strict=True):
            assert f"|{sentence}|" in seen, f'"{sentence}" is not there, but {seen}'
        self.pics = {f.stem: f.read_bytes()[-128 * 160 * 3:] for f in d.glob("*.ppm")}
        self.files = {name: files_on(img) for name, img in there.items()}
        sh("rm", "-rf", d)


def rows(pic, y, h, x=0, w=128):
    return [pic[(v * 128 + x) * 3:][:w * 3] for v in range(y, y + h)]


NEXT, DOWN, UP, BACK, OPEN = "next,wait:120,", "down,wait:200,", "m,wait:200,", "back,wait:400,", "play,wait:500,"
MORE, SETTINGS = NEXT * 3 + OPEN + "expect:screen=11,", NEXT * 5 + OPEN + "expect:screen=6,"

# ---------- the question ----------

MUSIC = "play,wait:500,play,wait:500,play,wait:900,expect:screen=100," + "back,wait:300," * 3 + "expect:screen=0,"
LINE = "You can't get it back"
SURE, KEEP = "expect:screen=9,expect:sel=0,expect:text=Are you sure?$,", ("Keep it", "Delete it")


def entry(name):
    return MORE + NEXT * ENTRY[name] + "play,wait:900,"


# the steps to where Play asks (behind a |: those from where one is again afterwards); what the question tells, down to its two answers; and what is gone then
ASKS = {
    "a photo": (entry("photos") + "play,wait:2500,m,wait:300,m,wait:200,", ("1 Lake", LINE, *KEEP), "/Photos/1 Lake.jpg"),
    "a long name": (entry("photos") + "down,wait:200,play,wait:2500,m,wait:300,m,wait:200,", ("2 " + LONG.split(",")[0], LINE, *KEEP), f"/Photos/2 {LONG}.jpg"),
    "a film": (entry("videos") + "play,wait:2500,m,wait:400," + DOWN * 3, ("1 Ferry", LINE, *KEEP), "/Videos/1 Ferry.avi"),
    "a book": (entry("books") + "play,wait:900,play,wait:300," + UP, ("1 Sea", LINE, *KEEP), "/Books/1 Sea.txt"),
    "a dark book": (entry("books") + "play,wait:900,play,wait:300," + UP * 4 + "expect:text=Colors$,play,wait:300,expect:text=Night$," + DOWN * 3, ("1 Sea", LINE, *KEEP), "/Books/1 Sea.txt"),
    "a bookmark": (entry("books") + "play,wait:900,play,wait:300," + DOWN * 2 + OPEN * 4, ("Bookmark", LINE, *KEEP), None),
    "a file": (entry("files") + OPEN + DOWN + OPEN + DOWN + OPEN + "|next,wait:300," + DOWN * 4, ("Three.wav", "529 KB", LINE, *KEEP), "/Music/B/Three.wav"),
    "a card": (SETTINGS + DOWN * ROW["card"] + "play,wait:900,|" + DOWN * 2, ("SD card", "5.6 MB of files", LINE, "Keep it", "Delete all"), None),
    "a song": (OPEN * 2 + DOWN + "play,wait:900,expect:screen=100,m,wait:300," + UP, ("Two", LINE, *KEEP), "/Music/A/Two.wav"),
    "the settings": (SETTINGS + DOWN * ROW["reset"], ("All settings", "Your songs and", "other files stay", "Keep them", "Reset them"), None),
    "headphones": ("next,wait:200,play,wait:4500,expect:bt=5,next,wait:400," + DOWN, ("WH-1000XM5", "To use it later", "connect it again", "Keep it", "Remove it"), None),
}
BT = {"BTPAIRED": "1"}


def to(name):
    return ASKS[name][0].replace("|", "") + OPEN + SURE


def asks(name):
    """It tells all that matters, begins with the harmless answer, and only Play on the other one does it. Whoever keeps it, is back where it was"""
    steps, texts, gone = ASKS[name]
    way, again = steps.split("|") if "|" in steps else (steps, "")
    again += OPEN + SURE
    a = Run(f"{way}wait:900,shot:before,{again}{''.join(f'expect:text={t.split(chr(44))[0]},' for t in texts)}shot:one,next,wait:300,{SURE}{DOWN}expect:sel=1,shot:two,next,wait:300,expect:screen=9,expect:sel=1,"
            + f"{UP}{SURE}play,wait:900,shot:kept,expect:notext=Are you sure?,{again}{BACK}wait:500,shot:back,{again}{DOWN}prev,wait:900,shot:prev,{again}{DOWN * 2}play,wait:900,shot:around", **BT)
    for how in "kept", "back", "prev", "around":
        assert a.pics[how] == a.pics["before"], f"{how}: something else is on show than before"
    assert len(a.files["card"]) == 9 and a.pics["one"] != a.pics["two"], a.files
    lit = [y for y in range(19, 106) if max(b"".join(rows(a.pics["one"], y, 1))) > 120]  # the sign, the name and one or two lines: in the middle of the room that there is
    above, below = lit[0] - 14, 107 - lit[-1]  # from the words in the title line, and to the glow of the first answer
    assert abs(above - below) < 8, f"{above} rows above, {below} below"
    b = Run(f"{to(name)}{DOWN}play,wait:3000,{'until:text=Ready$,' if name == 'a card' else ''}wait:900,expect:notext=Are you sure?", **BT)
    assert len(b.files["card"]) == (0 if name == "a card" else 8 if gone else 9) and gone not in b.files["card"], b.files


def alike():
    """Everywhere the same page: the title, the place of the sign, the answers"""
    pics = {name: Run(f"{to(name)}wait:300,shot:a,{DOWN}shot:b", **BT).pics for name in ASKS}
    for name, p in pics.items():
        first = pics["a song" if name in ("the settings", "headphones") else "a photo" if name != "a song" else name]  # the artwork lies behind it, but not in programs
        for which in "ab":
            assert rows(p[which], 0, 17, 0, 90) == rows(first[which], 0, 17, 0, 90), f"{name}: another title"  # a tall sign shines into the last row
            assert rows(p[which], 113, 47, 0, 25) == rows(first[which], 113, 47, 0, 25), f"{name}: other signs"
            assert ASKS[name][1][-2:] != KEEP or rows(p[which], 113, 47) == rows(first[which], 113, 47), f"{name}: other answers"


def for_a_film_that_cannot_be_shown():
    steps = entry("videos") + "down,wait:200,play,wait:900,expect:text=Can't play this,m,wait:400," + SURE
    assert len(Run(steps + "play,wait:500,expect:text=Can't play this," + f"back,wait:500,expect:app={APP['shelf']}").files["card"]) == 9
    assert "/Videos/2 Broken.avi" not in Run(steps + "down,wait:100,play,wait:900").files["card"]


def in_the_player(name):
    """The same in the built-in storage, if it can be written. Otherwise there is nothing to ask"""
    a = Run(f"{to(name)}{DOWN}play,wait:9000,expect:notext=Are you sure?", card=None, own="own", BUILTIN_WRITE=0)
    assert len(a.files["own"]) == 8 and ASKS[name][2] not in a.files["own"], a.files


MEANWHILE = {  # what may happen while it waits, and in what screens that ends (else in the one it came from)
    "the song ends, another begins": (MUSIC, "wait:15000,{sure}expect:speaker,{keep}expect:speaker,gaps:0,", {}, {}),
    "it gets dark": ("", "wait:40000,expect:dark,down,wait:200,expect:light,{sure}down,wait:100,expect:sel=1,m,wait:200,{keep}", {}, {}),
    "the power menu": ("", "power,wait:300,expect:text=Power off$,back,wait:400,{sure}{keep}", {}, {}),
    "the power menu, by its last row": ("", "power,wait:300,m,wait:100,expect:text=Stay on$,play,wait:400,{sure}{keep}", {}, {}),
    "the volume": (MUSIC, "volup,wait:200,volup,wait:2500,{sure}{keep}gaps:0,", {}, {}),
    "a player without volume buttons": ("", DOWN + "expect:sel=1,m,wait:200,{sure}{keep}", {"NOVOL": 1}, {}),
    "the alarm": ("", "clock:2026-12-29 06:59:59" + chip("2026-12-29 07:00", 0) + ",until:rings=1,wait:900,ladder:560,wait:1300,ladder:837,until:rings=0,wait:2500,", {}, {"the settings": 0}),
    "the card is pulled out": ("", "cardout,wait:4000,", {}, {"a photo": 1, "a book": 11, "a film": 11}),
    "nearly empty": ("", "battery:650,wait:12000,{sure}{keep}", {}, {}),
}
NOT = {("the card is pulled out", "the settings"), ("a player without volume buttons", "a film")} | {(k, name) for k in MEANWHILE if MEANWHILE[k][0] for name in ("a film", "a card")}  # there M is no menu, or no music


def meanwhile(what, name):
    """All goes on while it waits for an answer, and nothing is lost by it"""
    before, then, env, ends = MEANWHILE[what]
    end = f"expect:screen={ends.get(name, 6 if name == 'the settings' else 12)},wait:600,play,wait:300,play,wait:300"
    a = Run(before + to(name) + then.format(sure=SURE, keep="play,wait:900,") + end, **{**BT, **env})
    assert len(a.files["card"]) == 9, a.files


def a_card_that_cannot_be_read():
    """is looked at again and again, as somebody may put it in anew. The question waits all the same"""
    a = Run(SETTINGS + DOWN * ROW["card"] + "play,wait:900," + DOWN + OPEN + SURE + "expect:text=Can't be read here,wait:9000," + DOWN + "expect:screen=9,play,until:text=Ready$,wait:900", card="raw")
    assert not a.files["card"], a.files


def the_music_stops_first():
    """Formatting takes the memory of the music: that is said before, and nothing stops until all has been answered"""
    a = Run(MUSIC + ASKS["a card"][0].replace("|", "") + OPEN + "expect:text=The music stops,down,wait:200,play,wait:400,expect:screen=12,expect:speaker," + DOWN * 2 + OPEN + OPEN + SURE + "expect:speaker,play,wait:400,expect:speaker,"
            + DOWN * 2 + OPEN * 2 + SURE + DOWN + "play,wait:900,expect:text=Formatting$,expect:quiet,until:text=Ready$,wait:900")
    assert not a.files["card"], a.files


# ---------- messages ----------

ON_AIR = NEXT + "play,wait:4500,expect:bt=5,"
LISTS = {  # where the first row lies in light, right below the title line
    "folders": OPEN, "songs": OPEN * 2, "settings": SETTINGS + OPEN, "Bluetooth": ON_AIR, "photos": entry("photos") + "wait:7000,", "the menu of a book": entry("books") + "play,wait:900,play,wait:600,",
    "files": entry("files") + OPEN, "storages": entry("files"), "the Library": entry("library") + "until:done,wait:300,", "stations": NEXT * 4 + "play,wait:4000,m,wait:600,",
}


def told(where):
    """The volume stands in the title line, and nothing else changes: no plate, and the first row goes on shining"""
    a = Run(LISTS[where] + "wait:600,shot:before,volup,wait:300,shot:volume,wait:2500,shot:after", **BT).pics
    assert a["after"] == a["before"] and rows(a["volume"], 0, 12) != rows(a["before"], 0, 12)
    assert rows(a["volume"], 18, 142) == rows(a["before"], 18, 142), "something below the title line is different"
    assert rows(a["volume"], 13, 5, 70, 14) == rows(a["before"], 13, 5, 70, 14), "the shine of the first row is cut off"


def veil():
    """The menu of a song has the cover at the top. A message there lies on a veil that ends softly: it does not cut off a piece of the picture"""
    a = Run(OPEN * 2 + "play,wait:900,m,wait:2500,shot:before,volup,wait:300,shot:volume,wait:2500,shot:after", card="who").pics
    assert a["before"] == a["after"]
    light = [[sum(sum(r) for r in rows(a[k], y, 1, 6, 42)) for y in range(24)] for k in ("volume", "before")]
    left = [round(x / y, 2) for x, y in zip(*light)]  # how much of the cover is left, row by row
    assert left[14:19] == sorted(set(left[14:19])) and max(b - a for a, b in zip(left[14:], left[15:])) < .3 and left[14] < .2 and set(left[19:]) == {1}, left


def lost():
    """So does the message that headphones are gone, and that they are looked for. In the Clock it takes the place of the next alarm"""
    a = Run(ON_AIR + BACK + "prev,wait:300," + OPEN * 3 + "wait:900,expect:headphones," + BACK + "btaway:1,btdrop,wait:300,expect:text=Connection lost$,shot:lost,wait:2600,expect:text=Connecting$,shot:waits", **BT).pics
    assert rows(a["lost"], 0, 18) != rows(a["waits"], 0, 18) and rows(a["lost"], 18, 142) == rows(a["waits"], 18, 142)
    Run(ON_AIR + BACK + "btaway:1,btdrop,wait:3000," + NEXT * 2 + OPEN + NEXT * ENTRY["clock"] + "play,wait:900,expect:screen=12,expect:text=Connecting$,expect:notext=20:08",
        CLOCK="2026-12-29 11:00:00" + chip("2026-12-30 20:08"), **BT)


def elsewhere():
    """The power menu keeps its name whatever was told before, and so does the recorder"""
    a = Run(OPEN + "power,wait:400,shot:first,back,wait:300,volup,wait:200,power,wait:400,expect:text=Power$,shot:menu", **BT).pics
    assert a["first"] == a["menu"]
    Run(ON_AIR + BACK + "btaway:1,btdrop,wait:3000,expect:text=Connecting$,power,wait:400,expect:text=Power$,back,wait:900," + NEXT * 2 + OPEN + NEXT * ENTRY["recorder"] + "play,wait:3000,expect:text=Recorder$", **BT)


def a_long_name_runs():
    """..also that of what the sound waits for"""
    a = Run("next,wait:200,play,wait:5000,down,wait:200,play,wait:3000,expect:bt=5,back,wait:300,prev,wait:200," + OPEN * 3
            + "wait:900,expect:headphones,btaway:1,wait:900,play,wait:300,expect:screen=7,expect:text=JBL Flip 6 Kitchen Speaker$,shot:rests,wait:2500,shot:runs", BTPAIRED="2").pics
    assert rows(a["rests"], 113, 18) != rows(a["runs"], 113, 18) and rows(a["rests"], 131, 29) == rows(a["runs"], 131, 29)


def passed_by(seed):
    """A name below its tile on Home may be wider than that. It stays whole while the light goes past it, also where the next button comes on its way (REDRAW)"""
    Run(ON_AIR + BACK + "expect:screen=0,rand:400,wait:2500,expect:screen=0", card=None, SEED=seed, KEYS="3,4,3,4,1,2", BTPAIRED="1")


def said_once():
    """A station whose name is only its frequency has that once in the list, and while one is looked for nothing is told but that"""
    a = Run("ladder:700," + NEXT * 4 + "play,wait:300,expect:text=Searching$,expect:notext=Menu,expect:notext=List,wait:4000,expect:text=Menu,expect:text=List,down,wait:400,play,wait:36000,expect:text=NIGHT FM$,shot:list").pics
    dark = [max(b"".join(rows(a[name], y, h, x, w))) < 70 for name, y, h, x, w in (("list", 90, 21, 58, 60), ("list", 67, 21, 58, 60))]
    assert dark == [True, False], dark


def lit(pic, y=0, h=160):
    """The rows from y on in which there is more than the artwork"""
    return [v for v, row in enumerate(rows(pic, y, h), y) if max(row) > 120]


def at_the_cable():
    """What there is to do with the cable: a sign, a sentence and the button that says no, over the whole display; and how long there is to say it"""
    a = Run(SETTINGS + DOWN * ROW["usb"] + "play,wait:900,{Plug it in},{Connect the player to the computer},{Not now},shot:plug,back,wait:300,expect:screen=6").pics["plug"]
    b = Run("pc:go,wait:400,{The computer does the rest},{Not now},shot:asked,wait:2500,shot:later,back,wait:500,expect:screen=0", USB=1, PC=1, ASK=10).pics
    for pic in a, b["asked"]:
        assert lit(pic)[0] < 30 and lit(pic)[-1] > 154, lit(pic)
    long, short = (sum(max(row[i:i + 3]) > 120 for i in range(0, 384, 3)) for row in (rows(b[n], 119, 1)[0] for n in ("asked", "later")))
    assert long > 80 > short > 10, (long, short)


# ---------- the liquid while it charges ----------

IN = "usb:1,battery:765,next,wait:120,next,wait:500,expect:sel=2,"  # the cable; and Now playing is highlighted on Home
LIQUID, NONE = "forget,wait:100,expect:screen=12,expect:text=48$,", "expect:screen=0,"
FM = NEXT * 4 + "play,wait:4500,expect:screen=10,expect:air=3,"
HELD = {"WALK": "1"}  # there is a motion sensor
CHARGES = names(APPS, "APP").index("CHARGE")  # the number of its program
ALWAYS = {"scr_off": 0, "vol": 12}  # the light stays on


def kept_as(**values):
    f = D / f"kept{next(number)}"
    f.write_bytes(struct.pack("<4I", *kept.pack({"vol": 12, "look": 8, **values})))
    return f


def surface(pic):
    """how far up the liquid reaches in each column of the display, in pixels"""
    blue = [[pic[(v * 128 + x) * 3 + 2] > 45 for v in range(160)] for x in range(128)]
    return [160 - next((v for v in range(154) if all(column[v:v + 10])), 160) for column in blue]


def level(pic):
    """on an average, but for where the figures stand"""
    return sum(sorted(surface(pic))[20:-40]) / 68


def height(per_cent):
    """how high it is then, as surface_at() in chargeapp.c has it: a puddle at 0, and at 100 there is room for its waves"""
    return 8 + 1.33 * per_cent


def slope(pic):
    """how much higher it is at the right edge than at the left"""
    up = surface(pic)
    return sum(up[-16:]) / 16 - sum(up[:16]) / 16


def liquid_comes(key):
    """Ten seconds after the last button on Home, with the cable in, there is the liquid. Any button leads back to where one was, and does nothing else"""
    a = Run(IN + f"shot:before,wait:9000,{NONE}wait:3500,{LIQUID}{key},wait:400,{NONE}expect:sel=2,shot:after,wait:2500,shot:later,wait:4000,{NONE}wait:4000,expect:screen=12").pics
    assert a["before"] == a["after"] == a["later"]


# lists over which it comes after half a minute: the way there, and which screen that is
LISTS_BELOW = {"More": (MORE + NEXT * 5, 11), "the tiles of Settings": (SETTINGS + NEXT * 2, 6), "a row of Settings": (SETTINGS + DOWN * ROW["off"], 6), "songs": (OPEN * 2 + DOWN * 11, 1), "folders": (OPEN + DOWN, 1),
               "photos": (entry("photos"), 1), "an empty list": (entry("videos"), 1)}


def liquid_over(name):
    """The list is there again afterwards, with the same row highlighted. When the light would go out before that, it comes then"""
    way, screen = LISTS_BELOW[name]
    card = "bare" if name == "an empty list" else "many"
    there = f"expect:screen={screen},"
    for off, early in ((0, 27000), (1, 12500)):
        a = Run(f"usb:1,battery:765,{way}wait:1500,shot:before,{there}wait:{early - 1500},{there}wait:6500,{LIQUID}expect:light,next,wait:500,{there}shot:after,wait:{early - 500},{there}wait:6500,{LIQUID}play,wait:400,{there}shot:again",
                card=card, KEPT=kept_as(scr_off=off)).pics
        assert a["before"] == a["after"] == a["again"], off


# what is on show stays there, however long the cable is in
STAYS = {
    "Home without a cable": IN + "usb:0,wait:30000," + NONE,
    "a program": "usb:1," + MORE + NEXT * ENTRY["clock"] + "play,wait:35000,expect:screen=12,expect:text=Clock$,",
    "a question": "usb:1," + SETTINGS + DOWN * ROW["reset"] + "play,wait:35000,expect:screen=9,expect:text=Are you sure?$,",
    "the power menu": IN + "power,wait:4000,expect:text=Power off$,",
    "a song": "usb:1," + OPEN * 2 + DOWN + "play,wait:35000,expect:screen=100,",
    "a song that rests": "usb:1," + OPEN * 2 + DOWN + "play,wait:2000,play,wait:35000,expect:screen=100,expect:quiet,",
    "Home while a song plays": "usb:1," + OPEN * 2 + DOWN + "play,wait:1000," + BACK * 3 + NONE + "wait:35000," + NONE + "expect:text=Two$,",
    "a list while a song plays": "usb:1," + OPEN * 2 + DOWN + "play,wait:1000," + BACK + "expect:screen=1,wait:35000,expect:screen=1,",
    "Home while the radio plays": "ladder:700,usb:1," + FM + BACK + NONE + "wait:35000," + NONE + "expect:air=3,",
    "a recording": "usb:1," + MORE + NEXT * ENTRY["recorder"] + "play,wait:900,play,wait:35000,expect:screen=4,",
    "copying": "usb:1," + SETTINGS + DOWN * ROW["copy"] + "play,wait:35000,expect:screen=12,expect:notext=48,",
    "Bluetooth": "usb:1," + NEXT + "play,wait:35000,expect:screen=2,",
    "dark, as it was chosen": SETTINGS + DOWN * ROW["charge"] + "expect:text=Liquid$,play,wait:300,expect:text=Dark$," + BACK * 2 + "prev,wait:120," * 3 + IN.replace("next,wait:120,next,", "") + "wait:35000," + NONE,
}


def liquid_stays_away(where):
    """It never comes over a program, a question, a recording, music, the radio or the copying of files, nor where somebody has chosen the dark"""
    Run(STAYS[where] + "expect:notext=48$,", BUILTIN="none", KEPT=kept_as(**ALWAYS))


def liquid_over_a_song_that_rests():
    """On Home it may: the song goes on afterwards where it was. When music begins with the headphones, the liquid goes"""
    song = "usb:1,battery:765," + OPEN * 2 + DOWN + "play,wait:2000,play,wait:300," + BACK * 3 + NONE + NEXT * 2 + "wait:300,expect:text=Two$,shot:before,wait:12500," + LIQUID
    a = Run(song + f"play,wait:400,{NONE}expect:quiet,shot:after,wait:200,play,wait:800,expect:screen=100,expect:text=Two$,expect:quiet,play,wait:800,expect:speaker").pics
    assert a["before"] == a["after"]


def liquid_at_a_computer():
    """Whoever chooses "Just charge" has it at once, also over a list, and whoever says nothing when the question is over"""
    asks, W = "pc:in,until:text=Just charge$,wait:300,", "wait:200,"
    for answer in "down,wait:200,play,wait:3300,", "back,wait:3300,", "usb:0,wait:300,expect:screen=0,usb:1,until:text=Just charge$,wait:16000,":
        Run(IN.replace("usb:1,", "") + asks + answer + LIQUID + f"next,{W}wait:200,{NONE}expect:sel=2,wait:9000,{NONE}wait:4500," + LIQUID, PC=1)
    a = Run(SETTINGS + DOWN + "battery:765,wait:3000,shot:before," + asks + f"down,{W}play,wait:3300,{LIQUID}play,wait:400,expect:screen=6,shot:after", PC=1).pics
    assert rows(a["before"], 18, 142) == rows(a["after"], 18, 142)
    Run(IN + f"wait:12500,{LIQUID}pc:in,until:text=Just charge$,down,{W}play,wait:3000,{LIQUID}play,wait:400,{NONE}")  # it was there before the computer


def liquid_in_the_light():
    """The light stays on as long as the cable is in, after a minute as a third of what was chosen; whoever moves the player or presses a button has all of it. When the cable goes out
    the liquid runs out, and what was there before stays for the usual time"""
    a = Run(IN + f"wait:12500,{LIQUID}wait:40000,expect:glow>6,wait:40000,{LIQUID}expect:glow<4,expect:light,wait:200000,{LIQUID}expect:light,hold:40,wait:1200,expect:glow>6,wait:75000,expect:glow<4,"
            + f"next,wait:300,{NONE}expect:glow>6,hold:0,wait:16000,{LIQUID}shot:full,usb:0,wait:350,expect:screen=12,shot:less,wait:1200,{NONE}expect:sel=2,expect:light,wait:20000,expect:light,wait:20000,expect:dark", **HELD).pics
    assert abs(level(a["full"]) - height(48)) < 7 and sum(surface(a["less"])) < sum(surface(a["full"])) * .75, (level(a["full"]), level(a["less"]))


def liquid_at_night():
    """From ten in the evening until seven its light goes down as far as that of the clock by the bed. Whoever moves the player has all of it, and in the morning it is as by day"""
    still = f"wait:12500,{LIQUID}wait:75000,"
    Run(IN + still + "expect:glow<5,expect:glow>1,wait:60000,expect:glow<2,expect:light,hold:40,wait:1200,expect:glow>6,wait:75000,expect:glow<2," + LIQUID.strip(",") + f",next,wait:300,{NONE}expect:glow>6",
        CLOCK="2026-12-29 21:58:00", **HELD)
    Run(IN + still + "expect:glow<2,wait:60000,expect:glow<5,expect:glow>1", CLOCK="2026-12-29 06:58:00", **HELD)
    Run(IN + still + "expect:glow<5,expect:glow>1", **HELD)  # a clock that is not set knows no night


def liquid_and_the_next_alarm():
    """One that rings within a day stands below the figures with its bell: in turns with the time while it charges, and alone below the large time when it is full"""
    def page(raw, when, more):
        Run(IN.replace("765", str(raw)) + "wait:12500,expect:screen=12," + more, CLOCK="2026-12-29 23:05:00" + (chip(when) if when else ""), **HELD)
    both, large = "wait:3000,forget,wait:9000,expect:text=11:05 pm$,expect:", "expect:text=11:05 pm$,expect:text=pm$,"  # the large one has it small, at the foot of its figures
    page(765, "2026-12-30 06:30", both + "text=6:30 am$")
    page(830, "2026-12-30 06:30", f"wait:12000,forget,wait:300,{large}expect:text=6:30 am$,expect:notext=100")
    page(830, "2026-12-30 06:30", "wait:12000,forget,wait:40000,expect:text=11:06 pm$,expect:text=6:30 am$,expect:notext=6:29")  # over the turn of a minute
    page(765, "2026-12-30 23:04", both + "text=11:04 pm$")  # a minute less than a day
    page(765, "2026-12-30 23:06", both + "notext=11:06")  # a minute more
    page(765, "2026-12-31 06:30", both + "notext=6:30")  # two nights on
    page(765, "", both + "notext=6:30")
    page(830, "", f"wait:12000,forget,wait:300,{large}expect:notext=6:30")


def half_of_the_day():
    """With 12 hours am or pm stands behind every time of the day, and with 24 nowhere. In two places it is left out on purpose: on Home while the sleep timer runs, as beside its minutes all
    the signs have to have room, and above a timer, which is two hours away at most"""
    sleeps = SETTINGS + DOWN * ROW["sleep"] + "play,wait:300,back,wait:300,back,wait:600,expect:screen=0," + "next,wait:120," * 2 + "wait:300,expect:sel=0,expect:text=15m$,"
    at, morning, there = "2026-12-29 19:05:00", chip("2026-12-30 06:30"), TO_BT + "wait:4500,expect:bt=5," + BACK + "prev,wait:200,"
    for clock, hours, text in (at, None, "7:05 pm"), ("2026-12-29 00:30:00", None, "12:30 am"), (at, "24", "19:05"), ("2026-12-29 00:30:00", "24", "0:30"):
        Run(f"expect:text={text}$," + sleeps + f"expect:text={text.split()[0]}$" + (f",expect:notext={text}" if not hours else ""), CLOCK=clock + morning, **({"HOURS": hours} if hours else {}))
    signs = [rows(Run(on + sleeps + "shot:a", CLOCK=at + alarm, **BT).pics["a"], 0, 17) for on, alarm in ((there, morning), (there, ""), ("", morning))]
    assert signs[0] not in signs[1:], "the bell or the sign of Bluetooth has no room"
    Run(entry("clock") + "next,wait:400," * 3 + "expect:text=Timer$,play,wait:900,expect:text=Until 7:10$", CLOCK=at)


def liquid_is_as_full(raw):
    """It is as high as the per cent say, and these are what the title line and Settings show, between two of their steps"""
    per_cent, step = BATTERY[raw]
    a = Run(f"usb:1,battery:{raw},next,wait:18000,expect:screen=12,expect:text={per_cent}$,shot:it,next,wait:300,{NONE}back,wait:100," + NEXT * 4
            + f"play,wait:300,next,wait:120,next,wait:120,play,wait:300,expect:text={step}$").pics["it"]
    assert abs(level(a) - height(per_cent)) < 7, (level(a), height(per_cent))


# what battery_raw() says, and what that is: the per cent, and the value in Settings
BATTERY = {600: (0, "0%"), 690: (12, "0%"), 706: (20, "20%"), 740: (32, "20%"), 765: (48, "40%"), 768: (60, "60%"), 779: (65, "60%"), 800: (85, "80%"), 820: (95, "80%"), 830: (100, "Full")}


def liquid_bends_the_figures():
    """It is leaned to and fro, and the flow pushes the figures as far aside as that goes. What lies beside the picture of them is left alone: the memory checker ends this otherwise"""
    Run("hold:0,usb:1,battery:767,wait:16000,expect:screen=12,expect:text=50$," + "hold:60,wait:1100,hold:300,wait:1100," * 5 + "expect:screen=12", **HELD)


def liquid_rises():
    """As the battery fills up, never back. Once it is full the page is a clock; whoever moves the player sees the per cent for three seconds"""
    up = "".join(f"battery:{v},wait:4000," + f"shot:{v}," * (v % 8 == 0) for v in range(766, 830))
    now, clock, percent = "forget,wait:200,", "expect:text=7:0,expect:notext=100$,", "expect:text=100$,expect:notext=7:0,"
    more = f"{now}{percent}wait:9000,shot:clock,{now}{clock}hold:30,wait:1500,{now}{percent}wait:6000,{now}{clock}battery:765,wait:9000,{now}{clock}expect:notext=48$"
    a = Run(IN + "hold:0,wait:12000," + up + more, KEPT=kept_as(**ALWAYS), CLOCK="2026-12-29 07:00:00", **HELD).pics
    high = [level(a[k]) for k in sorted(a) if k != "clock"]
    assert all(b > a - 4 for a, b in zip(high, high[1:])) and len(high) == 8 and high[0] < 90 < 120 < high[-1] < 150 and level(a["clock"]) > 130, high
    Run(IN + "battery:835,wait:40000,expect:text=100$")  # the clock was never set


def liquid_as_it_is_held():
    """Its surface is level with the room, however the player is held; nearly straight, it is quite level. Lying flat, it is at the lower edge, and sways a little. Each time
    it is looked at three times, and the one in the middle counts: now and then a wave goes over it"""
    def looks(name): return ",wait:1300,".join(f"shot:{name}_{i}" for i in range(3)) + ","
    def usual(name, what=slope): return sorted(what(a[f"{name}_{i}"]) for i in range(3))[1]
    turns = 0, 3, -3, 35, -35, 90, -90, 180
    a = Run(IN + "hold:0,wait:18000," + "".join(f"hold:{t},wait:4400,{looks(t % 360)}" for t in turns) + f"hold:flat,wait:5400,{looks('flat')}walk:gone,wait:5400,{looks('alone')}",
            CLOCK="2026-12-29 07:00:00", **HELD).pics
    lean = {t: usual(t % 360) for t in turns}
    assert all(abs(lean[t]) < 7 for t in (0, 3, -3)) and lean[35] > 55 and lean[-35] < -55, lean
    flat, alone = usual("flat", level), usual("alone", level)
    assert abs(usual("flat")) < 20 and abs(flat - height(48)) < 7 and abs(alone - height(48)) < 7, (usual("flat"), flat, alone)
    wet = {t: [sum(a[f"{t % 360}_2"][(v * 128 + x) * 3 + 2] > 45 for v in range(4, 156)) > 110 for x in (8, 119)] for t in (90, -90)}
    assert wet == {90: [False, True], -90: [True, False]}, wet
    assert level(a["180_2"]) == 160 and sum(rows(a["180_2"], 150, 1)[0][2::3]) < 128 * 45, "upside down, it is at the upper edge"


def liquid_never_leaves(page):
    """Whatever the sensor says, each drop stays between the edges, and none gets lost (sim_drops() in liquid.h looks after every step): noise as strong as it can be, jumps from one end to
    the other, nothing at all, the same for ever; and a sensor that comes and goes"""
    dice = random.Random(int(os.environ.get("SEED", 1)))
    kinds = (lambda i: [dice.randint(-32768, 32767) for _ in "xyz"], lambda i: [32767 * (-1) ** (i // 9)] * 3, lambda i: [0, 0, 0], lambda i: [-32768, 32767, -32768], lambda i: [32767 if i % 2 else -32768, 0, 0],
             lambda i: [dice.randint(-900, 900), 4096 + dice.randint(-900, 900), dice.randint(-900, 900)], lambda i: [int(30000 * math.sin(i / 5)), int(30000 * math.cos(i / 7)), 0])
    data = b"".join(struct.pack("<3h", *kinds[i // 300 % len(kinds)](i)) for i in range(60 * 300))
    (D / "wild").write_bytes(data)
    lacks = "walk:gone,wait:3000,walk:back,wait:20000,walk:held,wait:3000,walk:back,wait:60000,expect:screen=12"
    if page == "charging":
        Run(IN + "wait:12500," + LIQUID + "wait:60000,battery:835,wait:60000," + lacks, WALK=D / "wild")
    else:
        Run(entry("liquid") + "".join(f"{k},wait:{dice.randint(100, 9000)}," for k in dice.choices(("m", "down"), k=40)) + lacks, WALK=D / "wild", KEPT=kept_as(**ALWAYS))


# ---------- the program Liquid ----------

def pool_as_it_is_held():
    """It pours in, and comes to rest: level with the room, however the player is held. A shaken one splashes up to the top, and nothing of it is lost"""
    a = Run("hold:0," + entry("liquid").replace("wait:900", "wait:300") + "expect:screen=12,shot:first,wait:7600," + "".join(f"hold:{t},wait:6000,shot:t{t}," for t in (0, 35, 90, 180)) + "hold:0,shake:900,wait:500,shot:shaken,wait:9000,shot:rests,"
            + "hold:flat,wait:7000,shot:flat,back,wait:400,expect:screen=11,expect:sel=" + str(SEL["liquid"]), KEPT=kept_as(**ALWAYS), **HELD).pics
    half = level(a["t0"])
    # lying flat it sways a little by itself
    assert 60 < half < 100 and all(abs(level(a[k]) - half) < 7 and abs(slope(a[k])) < sways for k, sways in (("rests", 8), ("flat", 35))), {k: (level(v), slope(v)) for k, v in a.items()}
    assert sum(surface(a["first"])) < sum(surface(a["t0"])) * .5 and slope(a["t35"]) > 55 and max(surface(a["shaken"])) > 150, (slope(a["t35"]), max(surface(a["shaken"])))
    wet = [sum(a["t90"][(v * 128 + x) * 3 + 2] > 45 for v in range(4, 156)) for x in (8, 119)]
    assert wet[0] < 20 and wet[1] > 110 and level(a["t180"]) == 160 and sum(rows(a["t180"], 150, 1)[0][2::3]) < 128 * 45, wet


def pool_more_or_less():
    """M lets more of it in, and VOL lets some out, up to the last step; and that is told once"""
    says = "Tilt or shake it"
    a = Run("hold:0," + entry("liquid") + f"until:text={says},wait:1200,until:text=\ue004\u25b4  \ue005\u25be,wait:5000,shot:a2,m,wait:5000,shot:a3,m,wait:5000,shot:a4,m,wait:3000,shot:same,"
            + "".join(f"down,wait:5000,shot:b{n}," for n in (3, 2, 1, 0)) + f"down,wait:2000,back,wait:300,forget,play,wait:6000,expect:screen=12,expect:notext={says}", KEPT=kept_as(**ALWAYS), **HELD).pics
    high = {k: level(v) for k, v in a.items()}
    assert high["b0"] < high["b1"] < high["b2"] < high["b3"] < high["a4"] - 10 and all(abs(high[x] - high[y]) < 7 for x, y in (("a2", "b2"), ("a3", "b3"), ("a4", "same"))), high
    assert high["b0"] > 12 and high["a4"] < 146, high


def pool_and_the_music(viz):
    """All other buttons are for what sounds, as on Now playing, and the liquid stays on show. Without a sound Play begins the song that was the last one. Now playing may have either picture"""
    there, on = "expect:screen=12,", "expect:playing=1,"
    Run(OPEN * 2 + "play,wait:1500," + on + BACK * 3 + NONE + entry("liquid") + there + on
        + f"play,wait:600,expect:quiet,{there}play,wait:900,{on}{there}next,wait:1500,{on}{there}volup,wait:200,expect:text=13$,{there}play,wait:600,expect:quiet,back,wait:400,back,wait:400,{NONE}expect:text=Two$", KEPT=kept_as(viz=viz, **ALWAYS))
    a = Run("hold:0," + OPEN * 2 + "play,wait:1500,play,wait:400," + BACK * 3 + NONE + entry("liquid") + f"{there}expect:quiet,play,wait:1500,{on}{there}play,wait:9000,expect:quiet,shot:before,"
            + f"playflag:900,wait:1500,expect:screen=100,m,wait:600,expect:screen=8,back,wait:600,back,wait:900,{there}shot:after,"
            + f"playflag:900,wait:900,expect:screen=100,play,wait:4000,{on}back,wait:900,{there}{on}wait:3000,gaps:0,shot:later,wait:1000,down,wait:200,{there}wait:3000,back,wait:400,expect:screen=11",
            KEPT=kept_as(viz=viz, **ALWAYS), **HELD).pics
    assert abs(level(a["before"]) - level(a["after"])) < 5 and abs(level(a["before"]) - level(a["later"])) < 9, "Now playing was open meanwhile: it is the same liquid"


def pool_without_a_sensor():
    """Nobody can tilt it, and nobody is told to. It leans to the right by itself all the same, splashes, leans to the left, and goes right round"""
    says = "Tilt or shake it"
    a = Run(entry("liquid").replace("wait:900", "wait:300") + f"expect:screen=12,wait:1000,until:text=\ue004\u25b4  \ue005\u25be,expect:notext={says},wait:1500,shot:first,wait:2300,shot:right,wait:5000,"
            + "".join(f"wait:200,shot:s{i}," for i in range(9)) + "wait:4400,shot:rests,wait:3400,shot:left,wait:8200,shot:over,wait:4600,shot:last", KEPT=kept_as(**ALWAYS)).pics
    lean, top = {k: slope(a[k]) for k in ("first", "right", "rests", "left", "last")}, sum(v > 45 for r in rows(a["over"], 2, 30) for v in r[2::3])
    assert lean["right"] > 55 and lean["left"] < -55 and all(abs(lean[k]) < 25 for k in ("first", "rests", "last")), lean
    assert max(max(surface(a[f"s{i}"])) for i in range(9)) > 150 and top > 2000, ([max(surface(a[f"s{i}"])) for i in range(9)], top)


def pool_in_the_dark():
    """The light stays on while somebody moves the player, and goes out in the usual time when nobody does. It is as it was when the light comes back"""
    tilts = "".join(f"hold:{t},wait:3000," for t in (0, 25) * 12)
    a = Run(entry("liquid") + "hold:0,wait:9000,shot:before," + tilts + "expect:light,expect:screen=12,hold:0,wait:27000,expect:light,wait:8000,expect:dark,wait:60000,next,wait:300,expect:light,shot:after,expect:screen=12", **HELD).pics
    assert abs(level(a["before"]) - level(a["after"])) < 7, (level(a["before"]), level(a["after"]))


def liquid_and_an_alarm(cable):
    """An alarm rings over it as over Home. Afterwards it is there again, or Home if the cable is out by then"""
    Run(IN + "wait:12500," + LIQUID + "wait:23500,expect:rings=1,expect:text=Any button: later$," + ("" if cable else "usb:0,") + "ladder:560,wait:1300,ladder:837,wait:3500,expect:rings=0,"
        + (f"wait:13000,{LIQUID}next,wait:300," if cable else "wait:13000,") + NONE + "expect:sel=2", CLOCK="2026-12-29 06:59:20" + chip("2026-12-29 07:00"))


def liquid_and_the_card():
    """A card that goes or comes is told where the liquid was, and then that comes again. The songs are there afterwards"""
    Run(IN + f"wait:12500,{LIQUID}cardout,until:text=Card removed$,expect:light,{NONE}wait:14000,{LIQUID}cardin,until:text=Card ready$,{NONE}wait:14000,{LIQUID}next,wait:300,{NONE}"
        + "prev,wait:120,prev,wait:120," + OPEN * 2 + "expect:text=Two$")


def liquid_and_the_power_menu():
    """Back held opens that over the liquid, too, and "Stay on" leads back to it"""
    Run(IN + "wait:12500," + LIQUID + f"power,wait:600,expect:text=Power off$,back,wait:1300,{LIQUID}next,wait:300,{NONE}expect:sel=2")


def liquid_cannot_be_read(what):
    """Then Home stays, without a word, whether the page is missing or only what draws it"""
    Run(IN + f"wait:15000,{NONE}expect:sel=2,expect:notext=Can't,wait:5000,next,wait:300,{NONE}expect:sel=3,expect:notext=Can't", **what)


def runs(pics):
    """How far the light on the cable has come from the first of these pictures to the last: to the right is to the computer"""
    line = [[sum(p) for p in zip(*[iter(rows(pic, 46, 1, 35, 38)[0])] * 3)] for pic in pics]
    return sum(min(range(-6, 7), key=lambda d: sum(abs(a[x] - b[x + d]) for x in range(6, 32))) for a, b in zip(line, line[1:]))


def copying():
    """The pages while a computer copies: the headline stays in its place, the computer shines when it is there, on its display is what comes
    next, and light runs along the cable the way that the files go"""
    sh("cp", "--sparse=always", D / "card.img", D / "card.new")
    (D / "new.wav").write_bytes((D / "long.wav").read_bytes()[:44] + bytes(range(256)) * 10336)
    sh("mcopy", "-i", D / "card.new", D / "new.wav", "::Music/B/New.wav")  # as the computer leaves it
    way, four = SETTINGS + DOWN * ROW["copy"] + "play,wait:900,", ",wait:50,".join("shot:%s" % i for i in range(4))
    a = Run(way + f"expect:text=Plug it in$,shot:out,usb:1,until:text=Connected$,wait:600,shot:ready,pc:card={D}/card.new,until:text=Copying$,wait:600,shot:takes,{four},"
            "until:text=then unplug it$,wait:600,shot:eject,pc:eject,until:text=Unplug now$,wait:600,shot:unplug,usb:0,wait:3000", PC=1, WRITE=60, SECTOR=300).pics
    b = Run(way + f"until:text=Connected$,pc:read=card,until:text=Reading$,wait:600,shot:gives,{four}", USB=1, PC=1, SECTOR=300).pics
    c = Run(way + "until:text=No computer$,wait:300,shot:nobody", USB=1).pics
    assert runs([a[str(i)] for i in range(4)]) < -6 and runs([b[str(i)] for i in range(4)]) > 6, "the light"
    shows, shine = {}, {}
    for name, pic in {**a, **b, **c}.items():
        if name.isdigit():
            continue
        shows[name] = b"".join(rows(pic, 29, 26, 76, 36))
        shine[name] = sum(rows(pic, 27, 1, 80, 28)[0]) // 28
        head = [y for y in range(72, 95) if sum(min(p) > 190 for p in zip(*[iter(rows(pic, y, 1, 20, 88)[0])] * 3)) > 3]
        assert 76 <= head[0] <= 81 and head[-1] >= 86, (name, head)
    assert shows["ready"] == shows["takes"] == shows["gives"] and len(set(shows.values())) == 5, "what is on the computer's display"
    assert max(shine["out"], shine["nobody"]) * 1.4 < min(shine[k] for k in ("ready", "takes", "gives", "eject", "unplug")), shine


def goodbye():
    """Only the word, in the middle"""
    on = lit(Run("power,wait:600,play,wait:150,expect:text=Goodbye$,shot:a").pics["a"])
    assert 70 < on[0] < on[-1] < 92, on


def light_goes_out(theme):
    """Then the whole picture draws together to the line that lies across it, and that to a point: never larger again, and black where it has been. Its
    brightness makes no step, and it is dark half a second after the word has come"""
    (D / f"kept{theme}").write_bytes(struct.pack("<4I", *kept.pack({"look": theme * kept.LEVELS + 8, "vol": 12, "jack_guard": 1, "alone": 1})))
    a = Run("power,wait:600,play,film:f:10:90,wait:1500", KEPT=D / f"kept{theme}", DRAW=1500, LIGHTS=1)
    film = [a.pics[f] for f in sorted(a.pics)]
    word = max(film, key=film.count)
    film = film[film.index(word):]
    moves = next(i for i, p in enumerate(film) if p != word)
    assert 18 <= moves <= 26, f"the word stands for {moves * 10} ms"
    box = [([v for v, row in enumerate(rows(p, 0, 160)) if any(row)], [x for x in range(128) if any(any(p[(v * 128 + x) * 3:][:3]) for v in range(70, 95))]) for p in film]
    high, wide = [(b[0], b[-1]) for b, _ in box if b], [(b[0], b[-1]) for _, b in box if b]
    assert all(a[0] <= b[0] and a[1] >= b[1] for way in (high, wide) for a, b in zip(way, way[1:])), f"it grows again: {high} {wide}"
    assert high[-1] in ((75, 88), (76, 87)) and 50 < wide[-1][0] < wide[-1][1] < 78, f"it ends as {high[-1]}, {wide[-1]}"
    light = [sum(p) for p in film if any(p)]
    assert max(light) < 1.4 * light[0] and all(b > .6 * a for a, b in zip(light, light[1:]) if a > .3 * light[0]), f"brightness: {[round(v / light[0], 2) for v in light]}"
    dark = [int(line.split()[3]) for line in a.out.splitlines() if line.startswith("light 0 at")][-1]
    began = max(int(line.split()[3]) for line in a.out.splitlines() if line.startswith("light 8 at"))
    assert len(light) * 10 <= 580 and dark - began > 500, f"dark after {len(light) * 10} ms"


def light_goes_down():
    """Where the code for that cannot be read, the light behind the picture goes down in steps instead"""
    a = Run(OPEN * 3 + "wait:1500,expect:playing=1,power,wait:600,play,film:f:10:140,wait:2000", NOPART="LIGHT", LIGHTS=1)
    levels = [int(line.split()[1]) for line in a.out.splitlines() if line.startswith("light ")]
    assert levels[-8:] == [7, 6, 5, 4, 3, 2, 1, 0], levels
    film = [a.pics[f] for f in sorted(a.pics)]
    assert "POWER OFF" in a.out and len(set(film[10:])) == 1, "the picture changes"


def battery():
    """It is filled with light up to a front as bright as words, further from level to level. When little is left it is red, with a mark in it when
    nothing is. With the cable in a lightning lies on it, and nothing is red; when it is full, a check mark. Settings has it in figures"""
    levels = {650: "0%", 720: "20%", 760: "40%", 778: "60%", 790: "80%", 830: "Full"}
    pics = []
    for cable in "", "usb:1,":
        a = Run(cable + SETTINGS + DOWN * ROW["battery"] + "".join(f"battery:{v},wait:2300,expect:text={word}$,shot:l{v}," for v, word in levels.items())
                + f"forget,battery:760,wait:2300,expect:text={'Charging' if cable else 'Battery'}$")
        pics.append([[p[i:i + 3] for p in rows(a.pics[f"l{v}"], 4, 10, 102, 22) for i in range(0, 66, 3)] for v in levels])
    red, white, teal = ([[sum(is_so(*c) for c in p) for p in pic] for pic in pics] for is_so in
                        (lambda r, g, b: r > 150 > 120 > g, lambda r, g, b: min(r, g, b) > 150, lambda r, g, b: r < 100 < 150 < min(g, b)))
    front = [[i % 22 for i, c in enumerate(pic) if min(c) > 150] for pic in pics[0][1:]]
    assert min(red[0][:2]) > 50 and not any(red[0][2:] + red[1]), red
    assert not white[0][0] and min(white[0][1:]) > 4 and min(white[1][:5]) > 15 and not white[1][5], white
    assert all(sum(b) / len(b) - sum(a) / len(a) > 1.5 for a, b in zip(front, front[1:])), front
    assert not teal[1][0] and min(b - a for a, b in zip(teal[1], teal[1][1:])) > 3, teal  # the lightning does not hide how full it is
    Run("battery:720,wait:12000,expect:text=Battery low$,expect:notext=Charge it now,battery:650,wait:9000,expect:notext=Charge it now,wait:5000,expect:text=Charge it now$,forget,wait:60000,expect:notext=Battery low,expect:notext=Charge it now")


def menu_told():
    """The first time after switching on, Now playing says what M and VOL are for: when the number of the song has been seen, and before it tells who
    plays it, also if the page was not open until then. Not after M was pressed, and not on a player without volume buttons, where M does not"""
    song, says, told = OPEN * 2 + "play,wait:600,", "until:text=\ue004 Menu  \ue005 View$,", "expect:notext=\ue004 Menu,"
    a = Run(song + "expect:text=1 / 3$," + told + "wait:1600,film:f:45:40,wait:4000,expect:text=Mira Sol$,shot:after,next,wait:5500,expect:text=Mira Sol$," + told, card="who").pics
    b = Run(song + "back,wait:5000,play,film:f:45:20,wait:3400,expect:text=Mira Sol$,shot:after", card="who").pics
    for pics, most in (a, "number, menu"), (b, "menu"):
        seen = {b"".join(rows(pics[k], 0, 17, 36, 64)) for k in pics if k[0] == "f"}
        assert len(seen) == len(most.split()) and b"".join(rows(pics["after"], 0, 17, 36, 64)) not in seen, (most, len(seen))
    Run(song + "wait:3000,expect:text=Mira Sol$," + told, card="who", NOVOL=1)
    Run(song + "m,wait:600,back,wait:5000,expect:text=Mira Sol$," + told, card="who")  # who has been there knows the way
    for key, there in ("next", "2 / 3$"), ("m", "Favorite$"):  # what a key does is on show at once
        b = Run(song + says + f"{key},wait:400,expect:text={there},shot:now,wait:1900,shot:later", card="who").pics
        assert rows(b["now"], 0, 17) == rows(b["later"], 0, 17), key


def ways_told():
    """The first list after switching on tells which buttons lead up and down, and so does the first value between arrows: two seconds, without a
    word, and no longer than until a key is pressed. Not over a message, a question or tiles; and in lists not to those who have gone down on Home"""
    hint = "text=\ue004\u25b4  \ue005\u25be$,"
    there, gone, clock = f"expect:{hint}", f"expect:no{hint}", MORE + NEXT * ENTRY["clock"] + "play,wait:700,expect:screen=12,"
    a = Run(OPEN + gone + "play,wait:300," + there + "shot:hint,wait:1000,shot:still,wait:1200,shot:over,back,wait:400,play,wait:900," + gone, card="who", WAYS=1).pics
    title = {k: rows(a[k], 0, 17) for k in a}
    assert title["hint"] == title["still"] != title["over"] and rows(a["hint"], 21, 60) == rows(a["over"], 21, 60)
    for key in "down", "next":  # what a key does is on show at once
        b = Run(OPEN + f"play,wait:300,{there}{key},wait:200,shot:now,wait:2500,shot:later,", card="who", WAYS=1).pics
        assert rows(b["now"], 0, 17) == rows(b["later"], 0, 17) != title["hint"], key
    Run(DOWN + UP + OPEN * 2 + gone, card="who", WAYS=1)
    Run(OPEN + "battery:720,until:text=Battery low$,play,wait:900," + gone + "wait:1800," + there, card="who", WAYS=1)
    Run(clock + gone + "next,wait:300," + gone + "play,wait:900," + there + "wait:2000,forget,next,wait:300," + gone + "play,wait:200," + there + "wait:2000,forget,m,wait:200," + gone, WAYS=1, CLOCK="2026-12-29 19:05:10" + chip("2026-12-30 07:00"))
    Run(DOWN + UP + MORE + NEXT * ENTRY["tone"] + "play,wait:400,expect:text=Equalizer$," + there, WAYS=1)


def who_plays():
    """Now playing tells for 3 seconds which song it is, and then who plays it, beside the signs for the order, which stay. What is too long runs
    through, but never the title and the name at once"""
    number, menu = "expect:text=1 / 3$,expect:notext=Mira Sol,", "m,wait:400," + DOWN * IN_SONG["sleep"] + "play,wait:300,back,wait:4000,expect:text=15m$,"
    a = Run(OPEN * 2 + "play,wait:2500," + number + "shot:number,wait:3200,expect:text=Mira Sol$,shot:name,prev,wait:900,shot:again,"
            + "next,wait:5000,expect:text=High Tide$,expect:text=2 / 3$,prev,wait:300,prev,wait:300,expect:text=Low Tide$," + menu + number, card="who").pics
    b = Run(OPEN * 2 + DOWN * 2 + "play,wait:5600,film:f:100:170,wait:17200,play,wait:300,shot:rests,wait:4000,shot:still", card="who").pics
    f = [b[k] for k in sorted(b) if k[0] == "f"]
    name, title, signs = [[b"".join(rows(p, *box)) for p in f] for box in ((0, 17, 36, 64), (132, 10, 0, 128), (0, 17, 0, 34))]
    above, below = [[x != y for x, y in zip(v, v[1:])] for v in (name, title)]
    assert len(f) == 170 and sum(above) > 45 and sum(below) > 60 and not any(x and y for x, y in zip(above, below)), (len(f), sum(above), sum(below))
    assert len(set(signs)) == 1 and rows(a["number"], 0, 17, 0, 34) == rows(a["name"], 0, 17, 0, 34) and all(max(b"".join(rows(f[0], 0, 17, x, 13))) > 120 for x in (5, 19))
    assert rows(a["again"], 0, 17) == rows(a["number"], 0, 17) != rows(a["name"], 0, 17)
    assert all(rows(b["rests"], *part) == rows(b["still"], *part) for part in ((0, 17), (132, 10)))


def planet():
    """All of the planet is there, also where its orbit is highest and lowest: when a song begins, and in the middle of it"""
    song = OPEN * 2 + "play,"
    for name, y, steps in ("begins", 17, song + "wait:600,"), ("middle", 125, song + "until:text=0:06$,wait:200,"):
        bright = [sum(min(p[i:i + 3]) > 150 for i in range(0, 36, 3)) for p in rows(Run(steps + "shot:a").pics["a"], y, 5, 58, 12)]
        assert bright == [2, 4, 4, 4, 2], (name, bright)


def louder():
    """On the page of a song the volume stands in the picture of the music: a scale of 30 steps in line with the rays, up to the limit, and the
    number in the middle. The title line stays as it is, and the music goes on behind it. A second after the last press all is as before, in a
    pause, too. The second look has the volume in the title line, like all other pages, and a page that opens or closes meanwhile is right at once"""
    def steps(pic):
        a = [math.radians(7.5 * n - 116.25) for n in range(1, 31)]
        return [max(pic[3 * (128 * round(73 - 48.5 * math.cos(v)) + round(63.5 + 48.5 * math.sin(v))):][:3]) for v in a]

    def scale(pic, lit, end):  # the line of the wave runs through the second step, and through the last but one
        return all(170 < v if n <= lit else 60 < v < 170 if n <= end else v < 60 for n, v in enumerate(steps(pic), 1) if n not in (2, 29))
    song = OPEN * 2 + "play,wait:5000,"
    p = Run(song + "film:a:50:18,wait:950,volup,wait:90,volup,wait:90,volup,wait:50,expect:text=15$,film:b:50:18,wait:1300,shot:c", card="who").pics
    a, b = [[b"".join(rows(p[k], 26, 98)) for k in sorted(p) if k[0] == name and len(k) > 1] for name in "ab"]
    light = [sum(map(sum, film)) / len(film) for film in (a, b)]
    assert light[1] > light[0] * 2 / 3 and len(set(b)) > 9 and max(steps(p["c"])[4:26]) < 60, (light, len(set(a)), len(set(b)), steps(p["c"]))
    p = Run(song + "play,wait:3500,shot:d,volup,wait:50,expect:text=13$,shot:e,wait:1050,shot:f,voldn,wait:50,expect:text=12$,m,wait:1500,back,wait:300,shot:g").pics
    assert scale(p["e"], 13, 30), steps(p["e"])
    assert p["d"] == p["f"] == p["g"] and rows(p["d"], 0, 16) == rows(p["e"], 0, 16) and rows(p["d"], 131, 29) == rows(p["e"], 131, 29)
    for vol, key, one in (29, "volup", -1), (1, "voldn", 1):  # to the ends of the scale: a second press draws only its rows, but all of them
        whole, part = [Run(song + "play,wait:3500," + f"{key},wait:90," * n + "shot:a", KEPT=kept_as(vol=vol + one * (n - 1))).pics["a"] for n in (1, 2)]
        assert whole == part, (key, [y for y in range(160) if rows(whole, y, 1) != rows(part, y, 1)])
    p = Run(song + "play,wait:3500," + "volup,wait:90," * 15 + "expect:text=25$,shot:a,wait:1500,down,wait:3000,shot:b,voldn,wait:90,expect:text=24$,shot:c", KEPT=kept_as(limit=1)).pics
    assert scale(p["a"], 25, 25), steps(p["a"])
    assert rows(p["b"], 0, 17) != rows(p["c"], 0, 17) and rows(p["b"], 20, 100) == rows(p["c"], 20, 100), "the second look"
    home = "back,wait:300," * 3 + "expect:screen=0,next,wait:120,next,wait:500,expect:sel=2,shot:home,"
    p = Run(song + "play,wait:500," + home + "play,wait:900,shot:page,back,wait:300,volup,wait:50,expect:text=13$,play,wait:250,expect:text=13$,shot:opened,wait:1200,shot:then,"
            + "volup,wait:50,back,wait:150,expect:text=14$,shot:left,wait:1700,shot:last").pics
    assert scale(p["opened"], 13, 30) and rows(p["opened"], 0, 16) == rows(p["page"], 0, 16) and p["then"] == p["page"], "the page opens while the volume is in the title line"
    assert rows(p["left"], 0, 18) != rows(p["home"], 0, 18) and rows(p["left"], 18, 142) == rows(p["home"], 18, 142) and p["last"] == p["home"], "the page closes while it is in the picture"


def band():
    """The radio's own screen: one stands in the middle of the band, on a beam. The floor has lines on both sides, but none beyond the end of the
    band. It runs by on the way to another station, and stands still when that is reached; in a pause the horizon is flat, and nothing moves"""
    radio = "ladder:700," + NEXT * 4 + "play,wait:4000,expect:khz=88300,wait:7000,"
    p = Run(radio + "shot:a,wait:200,shot:b,next,wait:700,shot:c,wait:4000,expect:khz=91500,wait:300,prev,wait:9000,expect:khz=88300," + "rwd,wait:300," * 8 +
            "expect:khz=87500,wait:7000,shot:d,play,wait:900,shot:e,wait:400,shot:f").pics
    light = {k: [sum(px) for r in rows(v, 134, 1) for px in zip(*[iter(r)] * 3)] for k, v in p.items()}  # one row of the floor
    horizon = {k: rows(v, 98, 26) for k, v in p.items()}
    assert max(light["a"]) == max(light["a"][62:66]) > 400, light["a"][56:72]
    ground = light["d"][0:8]
    assert max(light["a"][:56]) > 150 < max(light["a"][72:]) and light["a"] == light["b"] != light["c"], light["a"]
    assert max(light["d"][72:]) > 150 and max(light["d"][:56]) - min(ground) < 70, light["d"][:60]
    assert horizon["a"] != horizon["b"] and horizon["e"] == horizon["f"] and p["e"] == p["f"], "what moves"
    assert all(len({r[i:i + 3] for i in range(0, 60, 3)}) < 4 for r in horizon["e"][11:14]), "flat in a pause"


def signal():
    """The ground below the curve of the radio's reception fades away evenly, without stripes: from row to row by little. Above it stands a word, and no number that says nothing to anybody"""
    a = Run("ladder:700," + NEXT * 4 + "play,wait:4000,m,wait:300,m,wait:150,play,wait:3000,expect:text=Good$,expect:text=Fine-tune$,shot:a").pics["a"]
    light = [sum(r) / 18 for r in rows(a, 60, 42, 106, 18)]  # at the right is what was measured last
    assert max(a - b for a, b in zip(light, light[1:])) < 25 and light[0] > 2 * light[-1], [round(x) for x in light]
    beside = [max(px) for r in rows(a, 20, 16, 70, 58) for px in zip(*[iter(r)] * 3)]
    assert max(beside) < min(beside) + 40, "there is something behind the word"


def figures():
    """The large figures of the clock, the alarm and the timer stand in the middle, a 1 at the front too, and keep away from the edges, so that
    there is room for their light"""
    timer = "next,wait:400," * 3 + "expect:text=Timer$,"
    for name, at, page, y in (("clock", "20:08", "", 78), ("a one", "11:00", "", 78), ("alarm", "20:08", "next,wait:400,", 78), ("timer", "20:08", timer + UP * 14, 78), ("short", "20:08", timer, 78)):
        pic = Run(entry("clock") + page + "wait:600,shot:a", CLOCK=f"2026-12-29 {at}:00" + chip("2026-12-30 20:08")).pics["a"]
        there = [max(p[x * 3 + i] for p in rows(pic, y, 34) for i in range(3)) for x in range(128)]
        lit = [x for x, v in enumerate(there) if v > 150]
        assert max(there[:2] + there[-2:]) < 40 and abs(lit[0] + lit[-1] - 127) <= 2 and len(lit) > 40, (name, lit[0], lit[-1], there[:12], there[-12:])


def a_name_that_fits():
    """A name for which there is room between the edges stands still on the page for the volume of its alarm"""
    a = Run(OPEN * 2 + "play,wait:900,expect:screen=100,m,wait:300," + DOWN * IN_SONG["alarm"] + "expect:text=Use as alarm$,play,wait:900,expect:screen=12," + DOWN * 4 + "play,wait:1500,expect:text=Volume$,expect:text=Home by Dawn$,shot:a,wait:2500,shot:b",
            card="wide").pics
    assert rows(a["a"], 117, 20) == rows(a["b"], 117, 20), "it moves"


def a_part():
    """A part that repeats stands in the title line with its two ends, and behind them the sign of repeating. That gives way to the signs beside the battery, and these to the two ends"""
    part = OPEN * 2 + DOWN + "play,wait:2500,m,wait:300," + DOWN * IN_SONG["part"] + "expect:text=Repeat part$,play,wait:700,expect:screen=100,wait:1300,m,wait:300,expect:text=Repeat to here$,play,wait:1500,expect:text=0:02-0:08$,shot:a"
    sleeps = SETTINGS + DOWN * ROW["sleep"] + "play,wait:300,back,wait:300,back,wait:600," + "next,wait:120," * 2 + "expect:sel=0,"
    alone, among = [Run(way + part, CLOCK="2026-12-29 19:05:00" + bell).pics["a"] for way, bell in (("", ""), (sleeps, chip("2026-12-30 06:30")))]
    assert rows(alone, 0, 17, 0, 58) == rows(among, 0, 17, 0, 58), "one of its ends is cut off"
    sign = [sum(max(px) > 120 for r in rows(alone, 2, 14, x, 16) for px in zip(*[iter(r)] * 3)) for x in (60, 80)]
    assert sign[0] > 20 and not sign[1], sign


def today():
    """In the calendar only today lies in light"""
    for style in 0, 8:
        lit = []
        for day in 29, 24, 9:
            pic = Run((SETTINGS + DOWN * ROW["style"] + OPEN + DOWN * style + OPEN + BACK * 3 + "prev,wait:120," * 5 if style else "") + entry("clock") + "next,wait:400," * 4 + "expect:text=December 2026$,shot:a",
                      CLOCK=f"2026-12-{day:02} 12:00:00").pics["a"]
            disc = {n: b"".join(rows(pic, 50 + (n + 1) // 7 * 15 + y, 2, 7 + (n + 1) % 7 * 18, 7)[i] for y in (0, 12) for i in (0, 1)) for n in (29, 24, 9, 23)}  # above and below the number; the 1st is a Tuesday
            bright = {n: sum(p) / len(p) for n, p in disc.items()}
            lit.append(disc[day])
            assert all(bright[day] > 2 * b for n, b in bright.items() if n != day), (style, day, bright)
        assert lit[0] == lit[1] == lit[2], style
    last = Run(entry("clock") + "next,wait:400," * 4 + "expect:text=December 2026$,shot:a", CLOCK="2026-12-31 12:00:00").pics["a"]  # right above the sign of VOL
    down = [max(rows(last, y, 1, 83, 1)[0]) for y in range(118, 127)]
    assert down[0] > 180 < down[-1] and min(down) < 100, f"the light on a day of the fifth week touches the sign of a button: {down}"


def sizes():
    """A small card has a size, too: never 0 GB"""
    for mb, size in (64, "0.1"), (200, "0.2"), (900, "0.9"), (990, "1"), (1400, "1"), (1600, "2"):
        sh("truncate", "-s", f"{mb}M", D / f"{mb}.img")
        sh("mkfs.fat", "-F", "32", D / f"{mb}.img")
        Run(SETTINGS + DOWN * ROW["card"] + f"expect:text={size} GB$", str(mb))


def position():
    """Where one is in a long list while scrolling fast: in the title line, and all rows stay in sight"""
    a = Run(OPEN * 2 + "down,wait:40," * 18 + "wait:300,shot:fast,wait:1500,shot:after", card="many").pics
    assert rows(a["fast"], 0, 18) != rows(a["after"], 0, 18) and rows(a["fast"], 18, 142) == rows(a["after"], 18, 142)


# ---------- the sentences ----------

HELP = (SRC / "shell/help.c").read_text()
SAYS = {k.lower(): v for k, v in re.findall(r'\[SET_(\w+)\] = "([^"]*)"', HELP)} | dict(re.findall(r'\[SAY_(BT_\w+)\] = "([^"]*)"', HELP))
EXPLAINED = [*sorted({ROW[n].tile for n in ROW} - {0}), "leave"]  # the tiles of Settings whose rows have a picture, all but Sound, and the list behind a row of System
SPOKEN = [n for n in ROW if n in SAYS]  # the rows that need words besides


def in_words(name):
    """The way from a row to its words. Sleep only has them while the player is going to switch off: of a timer that does not run there is nothing to say"""
    return (f"expect:on=Off$,expect:notext={SAYS[name].split()[0]},play,wait:300," if name == "sleep" else "") + says(SAYS[name])


def listed(where):
    """the names of the rows there, and the way to the first one"""
    if where == "leave":
        return [n for n in ROW if ROW[n].behind is not None], SETTINGS + DOWN * ROW["stay"]
    return [n for n in ROW if ROW[n].tile == where and ROW[n].behind is None], SETTINGS + NEXT * where + OPEN


def says(sentence):
    return f"{{{sentence}}},"


ROOM = {3: (90, 126), 4: (113, 158), 5: (131, 142)}  # between a list of so many rows and a sentence of two lines; four have none, and five no room for more
TURNING = "language", "about", "leave", "stay"  # the pictures of these rows turn, while nothing sounds
DOWN_TO = {"stay": 158}  # this one has no sentence either, and all the room there is


def between(pic, n, name=""):
    """The dots between such a list and the sentence that are brighter than the ground. A sign of a button reaches a little out of its line"""
    top, low = ROOM[n][0], DOWN_TO.get(name, ROOM[n][1])
    return [(x, y) for y, row in enumerate(rows(pic, top + 2, low - top - 3), top + 2) for x in range(128) if max(row[3 * x:][:3]) > 50]


def pictures_below(tile):
    """Between a short list and its sentence, if it has one, stands a picture of the chosen row: in the middle, away from both, at the same height for all
    of them, and another one for each. Below five rows there is none: there it would have ten pixels"""
    names, way = listed(tile) if tile else (["power off", "lock", "no"], "power,wait:600,")
    a = Run(way + "".join(f"shot:{i},{DOWN}wait:300," for i in range(len(names))), NOART=1).pics
    n, seen = len(names), []
    if n > max(ROOM):  # five rows leave no room for one
        low = 21 + 23 * n
        assert not any(max(b"".join(rows(a[str(i)], low, 142 - low))) > 50 for i in range(n - 1)), "something is between the list and the sentence"  # the light of the last row shines there
        return
    for i, name in enumerate(names):
        on = between(a[str(i)], n, name)
        if n == 5:
            assert not on or i == n - 1, f"{name}: there is no room for a picture"  # around the last row there is its light
            continue
        xs, ys = [x for x, _ in on], [y for _, y in on]
        assert len(on) > 60, f"{name}: nothing there"
        top, low = ROOM[n][0], DOWN_TO.get(name, ROOM[n][1])
        # one that turns is now higher, now lower
        assert min(ys) >= top + 2 and max(ys) <= low - 2 and abs(min(ys) + max(ys) - top - low) <= (10 if name in DOWN_TO else 5), f"{name}: rows {min(ys)} to {max(ys)}"
        assert abs(min(xs) + max(xs) - 127) <= 12, f"{name}: columns {min(xs)} to {max(xs)}"
        seen.append(tuple(on))
    assert len(set(seen)) == len(seen), "the same for two rows"


def read_when_needed():
    """What draws these pictures is read when one is needed, and once more after a file was read: a song that plays changes nothing. Where it cannot be
    read all is there but the picture"""
    screen = [name for name in ROW if ROW[name].tile == ROW["light"].tile]
    n = len(screen)
    top, low = ROOM[n]
    steps = SETTINGS + NEXT * ROW["light"].tile + OPEN + "".join(f"shot:{name},{DOWN}wait:300," for name in screen)
    quiet, loud, without = Run(steps, NOART=1).pics, Run(MUSIC + steps + "expect:speaker,gaps:0,", NOART=1).pics, Run(steps, NOART=1, NOPART="FIGUR").pics
    for name in screen:
        assert between(quiet[name], n) == between(loud[name], n), f"{name}: another picture while a song plays"
        assert between(quiet[name], n) and not between(without[name], n), f"{name}: there is a picture"
        for y, h in (0, top), (low, 160 - low):
            assert rows(quiet[name], y, h) == rows(without[name], y, h), f"{name}: something else is missing, too"


def sun():
    """The one at Brightness shines the more the higher that is"""
    a = Run(SETTINGS + DOWN * ROW["light"] + "prev,wait:200," * 8 + "".join(f"shot:l{i},next,wait:200," for i in range(2, 11)), NOART=1).pics
    light = [sum(sum(row) for row in rows(a[f"l{i}"], ROOM[4][0], 45)) for i in range(2, 11)]
    assert light == sorted(set(light)) and light[-1] > 2 * light[0], light


def colors(chosen):
    """At Style there are lights in all colors, and the chosen one is the largest"""
    (D / f"kept.{chosen}").write_bytes(struct.pack("<4I", *kept.pack({"look": chosen * kept.LEVELS + 8, "vol": 12, "jack_guard": 1, "alone": 1})))
    pic = Run(SETTINGS + DOWN * ROW["style"] + "shot:a", KEPT=D / f"kept.{chosen}", NOART=1).pics["a"]
    row = [pic[(sum(ROOM[4]) // 2 * 128 + x) * 3:][:3] for x in range(128)]
    lights = [row[16 + 12 * i] for i in range(9)]
    assert len(set(lights)) == 9 and all(max(c) > 180 for c in lights), lights
    wide = [sum(max(row[x]) > 100 for x in range(10 + 12 * i, 22 + 12 * i)) for i in range(9)]
    assert max(wide) == wide[chosen] > 10 and sorted(wide)[-2] < 9, wide


def full(part, known=True):
    """The ring at Built-in and SD card shows how much is in use, and the words below it how much is free, as soon as that is known; until then there
    are their signs, and no words. Files counts it"""
    names = {name: f"full{part}{known}{name}" for name in ("card", "own")}
    for name, sector in ("card", 512), ("own", 1024):
        img = D / f"{names[name]}.img"
        sh("truncate", "-s", "4G" if known else "120M", img)
        sh("mkfs.fat", "-F", "32", "-S", sector, "-s", "8" if known else "1", img)
        if not known:
            sh("truncate", "-s", str(int(part * 1.24e6)), D / f"{names[name]}.bin")
            sh("mcopy", "-i", img, D / f"{names[name]}.bin", "::/big.bin")
        with open(img, "r+b") as f:  # what it says about itself, right or not
            f.seek(sector + 488)
            f.write(struct.pack("<I", int((4 << 30) / sector / 8 * (1 - part / 100)) if known else 0xffffffff))
    tenths = int((4 << 30) * (1 - part / 100) / 1e8 + .5)
    left = f"{tenths // 10}.{tenths % 10}" if tenths % 10 else tenths // 10
    own, on_card = [says(f"{left} of 4 GB free")] * 2 if known else ["expect:notext=free,"] * 2
    a = Run(SETTINGS + DOWN * ROW["own"] + own + "shot:own," + DOWN + on_card + "shot:card," + ("" if known else "play,wait:3000,back,wait:600,shot:counted"),
            card=names["card"], own=names["own"], NOART=1).pics

    def lit_part(pic):
        ring = [pic[(round(108 - 13 * math.cos(2 * math.pi * i / 64)) * 128 + round(64 + 13 * math.sin(2 * math.pi * i / 64))) * 3:][:3] for i in range(64)]
        bright = [max(c) > 150 for c in ring]
        assert all(max(c) > 25 for c in ring) and bright == sorted(bright, reverse=True), f"no ring: {bright}"
        return sum(bright) / 64, sum(c[0] > c[1] for c in ring)

    for name in ("own", "card") if known else ("counted",):
        is_, red = lit_part(a[name])
        assert abs(is_ - part / 100) < .035 and (red > 20) == (part > 95), f"{name}: {is_:.2f} of it, and {part} % are full; {red} red"
    if not known:
        try:
            lit_part(a["card"])
        except AssertionError:
            return
        raise AssertionError("it says something that nobody has counted")


def explained(tile):
    """Each row of Settings has something below the list: its picture, and words where there is more to say. Nothing else changes there when the highlight moves"""
    names, way = listed(tile)
    words = {n: in_words(n) if n in SPOKEN else "".join(f"expect:notext={SAYS[k].split(',')[0]}," for k in SPOKEN) for n in names}
    words["sleep"] = words.get("sleep", "") + "play,wait:250," * 3 + "expect:on=Off$,"  # as it was
    a = Run(way + "".join(f"{words[n]}shot:{n},forget,{DOWN}wait:300," for n in names) + f"expect:sel=0,{words[names[0]]}shot:again")
    end = 19 + 23 * len(names) + 6  # with the shine of the last row
    low = {n: rows(a.pics[n], end, 160 - end) for n in names}
    from_, to = (ROOM[len(names)][0], 158) if names[0] in TURNING else (0, 0)
    assert len({tuple(v) for v in low.values()}) == len(names), "the same below two rows"
    assert all(rows(a.pics["again"], y, h) == rows(a.pics[names[0]], y, h) for y, h in ((0, from_), (to, 160 - to))), "another picture the second time"
    assert all(rows(a.pics[n], 158, 2) == rows(a.pics[names[0]], 158, 2) for n in names), "something in the last two lines"


def explained_again():
    """The sentences lie where Music has its list, and programs their variables: they come back after these, and so does the list"""
    there = says(SAYS["sleep"])
    a = Run("play,wait:600,shot:music,back,wait:300," + SETTINGS + DOWN * ROW["sleep"] + in_words("sleep") + "shot:one,"
            + BACK + NEXT + OPEN + "down,wait:120," * 2 + "play,wait:900,expect:screen=12,back,wait:900,expect:screen=6," + BACK + "prev,wait:120," + OPEN + there + "shot:program,power,wait:300,back,wait:400,shot:menu,"
            + "cardout,wait:4500,shot:out,cardin,wait:4500,shot:in," + BACK * 2 + "prev,wait:120," * 5 + "expect:sel=0,play,wait:600,shot:list")
    for name in "program", "menu", "in":
        assert a.pics[name] == a.pics["one"], f"another picture after: {name}"
    low = ROOM[3][1]
    assert rows(a.pics["out"], low, 158 - low) == rows(a.pics["one"], low, 158 - low), "another sentence without the card"
    assert rows(a.pics["list"], 18, 142) == rows(a.pics["music"], 18, 142)  # the minutes of the timer stand in the title line now


def explained_while_it_plays(on):
    """..and neither a song in the player's own storage nor the radio stops for them"""
    start, plays = (MUSIC, "expect:speaker,gaps:0") if on == "a song" else (NEXT * 4 + "play,wait:6000,back,wait:300,expect:screen=0,expect:sel=2," + "prev,wait:120," * 2, "expect:air=3")
    Run(start + SETTINGS + "".join(NEXT + "play,wait:300," + (in_words(n) if n in SPOKEN else "") + BACK for tile in EXPLAINED[:-1] for n in listed(tile)[0][:1]) + plays, card=None, own="own")


def no_room_for_words():
    """The rows of Sound fill the page. What "Auto pause" is about is said when it changes"""
    on, off = "expect:text=Unplug: it pauses$,expect:text=On$,", "expect:text=Unplug: it plays on$,expect:text=Off$,"
    a = Run(SETTINGS + OPEN + "wait:300,shot:list," + DOWN * 5 + "expect:sel=5," + DOWN + "expect:sel=0," + DOWN * int(ROW["guard"]) + "forget,play,wait:200," + off + "forget,play,wait:200," + on + "wait:2500," + "back,wait:300,play,wait:600,shot:again")
    assert a.pics["list"] == a.pics["again"] and not {n for n in ROW if ROW[n].tile == 0} & SAYS.keys()


def nothing_there():
    """An empty list says why, and what to do: Play leads there, and Back to the list again. Without any card a computer has nothing to copy to"""
    none = re.findall(r'"([^"]*)"', re.search(r"\[SAY_NONE \+ MUSIC\] = (.*)", HELP)[1])
    for name, first in zip(("music", "photos", "videos", "books", "a bad card"), none, strict=True):
        bad = name == "a bad card"
        for card in ["raw"] if bad else ["new", None]:
            does, there = ("SD card$", "Format card$") if bad else ("Copy files$", "Copy files$")
            a = Run(("play,wait:900," if bad or name == "music" else entry(name)) + f"expect:screen=1,expect:nent=0,{says(first)}expect:{'notext' if card else 'text'}=Insert an SD card,expect:text={does},"
                    f"shot:before,play,wait:900,expect:screen=12,expect:text={there},{BACK}wait:900,expect:screen=1,shot:after", card=card)
            assert a.pics["before"] == a.pics["after"], (name, card)
    a = Run("play,wait:900,expect:nent=2,shot:before," + OPEN + "expect:nent=0," + "".join(map(says, re.search(r'SAY_INSIDE \+ 2 \* MUSIC\] = "([^"]*)", "([^"]*)"', HELP).groups())) + BACK + "expect:nent=2,shot:after", card="bare")
    assert a.pics["before"] == a.pics["after"]


# The Bluetooth page leads from "off" to the music: what the simulated headphones do, the steps, what it says then, or nothing. "-": among more rows
# there is no room for the first sentence of it. PLAY is what the button does then, where the row does not say it
TO_BT, KNOWN = NEXT + "play,", {**BT}
NOT_BEFORE = "expect:notext=Nothing found,"  # not for a single picture since the button
LEADS = {
    "it is off": (KNOWN, TO_BT + "wait:4500,m,wait:200,play,wait:500,expect:bt=0,", "OFF"),
    "it does not answer": ({"BTDEAD": "1"}, TO_BT + "wait:7000,expect:bt=6,", "ERROR"),
    "it searches": ({}, TO_BT + "wait:900,expect:bt=3,expect:sel=1," + NOT_BEFORE, "SEARCH"),
    "it searches once more": ({}, "btaway:1," + TO_BT + "wait:25000,expect:bt=2," + BACK + "play,wait:300,expect:bt=3,expect:sel=1," + NOT_BEFORE, "SEARCH"),
    "nothing is found": ({}, "btaway:1," + TO_BT + "wait:25000,expect:bt=2,expect:sel=1,", "NOTHING"),
    "a new one is found": ({}, TO_BT + "wait:4500,expect:devices=2,expect:sel=1,", "CHOSEN"),
    "a new one is tried": ({}, TO_BT + "wait:4500,play,wait:600,expect:bt=4,", ""),
    "a new one fails": ({"BTFAIL": "1"}, TO_BT + "wait:4500,play,wait:9000,expect:bt=2,", "-FAILED"),
    "one of two known": ({"BTPAIRED": "2"}, TO_BT + "wait:4500,expect:bt=2,", "CHOSEN"),
    "a known one does not come by itself": ({**KNOWN, "BTFAIL": "1"}, TO_BT + "wait:9000,expect:bt=2,", "AWAY"),
    "a known one fails": ({**KNOWN, "BTFAIL": "1"}, TO_BT + "wait:9000,play,wait:9000,expect:bt=2,", "AWAY"),
    "they are there": (KNOWN, TO_BT + "wait:4500,expect:bt=5,expect:text=Music$,expect:text=Menu$,", "THERE"),
    "a song plays there": (KNOWN, ON_AIR + BACK + "prev,wait:200," + OPEN * 3 + "expect:headphones," + BACK * 3 + NEXT + "expect:sel=1," + OPEN + "expect:screen=2,", "THERE"),
    "the radio plays there": (KNOWN, ON_AIR + BACK + NEXT * 3 + "play,wait:12000,fwd,wait:900,expect:headphones," + BACK * 3 + "expect:sel=2,prev,wait:200,expect:sel=1," + OPEN + "expect:screen=2,", "THERE, RADIO"),
    "the switch": (KNOWN, TO_BT + "wait:4500,m,wait:200,expect:sel=0,", ""),
    "more of them": (KNOWN, TO_BT + "wait:4500,down,wait:200,expect:sel=2,", "MORE"),
    "more of them, below two": ({"BTPAIRED": "2"}, TO_BT + "wait:4500,down,wait:200,down,wait:200,expect:sel=3,", "-MORE"),
}


PLAY = {"OFF": "Switch on", "ERROR": "Try again", "CHOSEN": "Connect", "AWAY": "Try again", "THERE": "Music", "THERE, RADIO": "Radio"}


def leads(state):
    env, steps, key = LEADS[state]
    whole = SAYS.get("BT_" + key.strip("-").split(",")[0], "")
    first, *then = re.split(r"(?<=[.?]) ", whole)
    words = "".join(f"expect:{'text' if w == PLAY.get(key) else 'notext'}={w}$," for w in sorted({*PLAY.values()}))
    others = "".join(f"expect:notext={w}," for w in sorted({v for k, v in SAYS.items() if k.startswith("BT_")} - {whole}) if w not in whole)
    Run(steps + (f"expect:notext={first},{says(then[0])}" if key[:1] == "-" else says(whole) if whole else "") + "power,wait:200,forget,back,wait:250," + words + others * (key[:1] != "-"), **env)


def star(where):
    """It runs round the sign of the headphones while Bluetooth starts, while the player looks for some, or a song waits for them: over a whole turn, to both
    sides of the sign, and behind it. Nothing else on the page moves but the dots, no other sign is there, and this one looks as it does without the star.
    When there is nothing to look for any more it is gone"""
    env, steps, over = {"starts": ({"BTDEAD": "1"}, TO_BT + "wait:300,expect:bt=1,expect:text=One moment$,", "until:text=No answer$,expect:bt=6,"),
                        "searches": ({}, "btaway:1," + TO_BT + "wait:900,expect:text=Searching$,", "wait:22000,expect:bt=2,expect:text=Nothing found,"),
                        "waits": (KNOWN, ON_AIR + BACK + "back,wait:300," + "prev,wait:200," + OPEN * 3 + "btaway:1,btdrop,wait:4500,play,wait:600,expect:text=Keep waiting$,expect:text=The music waits$,expect:screen=7,", BACK)}[where]
    made = "".join(f"sent:{y}," for y in (68, 87, 88, 107))
    a = Run(steps + made + "".join(f"wait:260,shot:{i}," for i in range(10)) + made + over + "wait:300,shot:x,wait:150,shot:y,wait:150,shot:z", **env)

    def part(*what):
        return b"".join(rows(*what))

    n = [int(n) for n in re.findall(r"row \d+ was sent (\d+) times", a.out)]
    often = [y - x for x, y in zip(n[:4], n[4:], strict=True)]
    assert max(often) < min(often) + 3, f"some of its rows are left out: {often}"
    ways, last = [a.pics[str(i)] for i in range(10)], [a.pics[n] for n in "xyz"]
    assert len({part(p, 68, 40) for p in ways}) == 10 and len({part(p, 68, 40) for p in last}) == 1, "it stands still, or runs for ever"
    assert len({part(p, 108, 52) for p in ways}) == 1, "what is below it moves, too"
    at = []
    for p in ways:
        spots = [(sum(r[3 * x:3 * x + 3]), x) for r in rows(p, 68, 40) for x in (*range(4, 52), *range(76, 124))]
        at += [max(spots)[1]] if max(spots)[0] > 600 else []
    assert len(at) > 5 and min(at) < 40 and max(at) > 88, f"it does not run round the sign: {at}"
    *around, still = [[r[3 * x:3 * x + 3] for r in rows(p, 72, 32) for x in range(46, 82)] for p in (*ways, last[0])]
    color = Counter(c for c in around[0] if sum(c) > 300).most_common(1)[0][0]
    sign = [i for i in range(len(around[0])) if sum(p[i] == color for p in around) > 5]
    assert len(sign) > 70 and all(p[i] == color for p in around for i in sign), f"it runs over the sign, and not behind it: {len(sign)}"
    if where == "searches":  # then the same sign is still there
        strong = [i for i, c in enumerate(still) if sum(c) > 400]
        assert len(strong) > 90 and all(p[i] == still[i] for p in around for i in strong), "with the star the sign looks different"
    between = max(sum(r[3 * x:3 * x + 3]) for p in ways for r in rows(p, 86, 12) for x in range(61, 67))
    assert between < 300, f"between both sides of the headphones there is something, too: {between}"


def star_goes_on():
    """From when Bluetooth starts until it searches it never goes out, not even while the player asks whom it knows"""
    p = Run(TO_BT + "wait:100,expect:text=One moment$,film:f:20:60,wait:1300,expect:text=Searching$").pics
    lit = [sum(sum(r[3 * x:3 * x + 3]) > 200 for r in rows(p[k], 68, 40) for x in (*range(20, 44), *range(84, 108))) for k in sorted(p)]
    assert len(lit) == 60 and min(lit) > 20, f"it goes out: {lit}"


def star_of_the_clock(page):
    """The Clock draws only the rows in which something moves. That is just what the whole page would show then, wherever the star is on its way round: for
    a minute and a bit, with figures, with hands, and while a timer runs in the title line (REDRAW=2: sim_settled())"""
    ways = {"figures": "", "hands": DOWN, "a timer": "next,wait:200," * 3 + "play,wait:200," + "prev,wait:200," * 3}
    a = Run(entry("clock") + ways[page] + "wait:900,shot:before,wait:62000,shot:after", CLOCK="2026-12-29 20:08:00 10:30 0", REDRAW=2)
    assert rows(a.pics["before"], 19, 125) != rows(a.pics["after"], 19, 125), "it stands still"


ON_THE_CLOCK = {  # the steps to what moves there, and a row in which it does
    "figures": ("", 47), "hands": (DOWN, 82), "setting": ("play,wait:200,", 47), "the stopwatch": (NEXT * 2 + "play,wait:200,", 94), "two laps": (NEXT * 2 + "play,wait:200," + UP * 2, 50),
    "a timer": (NEXT * 3 + "play,wait:200,", 47)}


def the_clock_is_smooth(page):
    """Whatever moves in the Clock is drawn some thirty times a second. Beside a song that takes most of the time it is less often, but never a gap in that"""
    steps, row = ON_THE_CLOCK[page]
    count = f"sent:{row},wait:3000,sent:{row},"

    def pictures(before, **env):
        x, y = (int(n) for n in re.findall(r"was sent (\d+) times", Run(before + entry("clock") + steps + "wait:900," + count, CLOCK="2026-12-29 10:08:05", DRAW=2200, **env).out))
        return (y - x) / 3
    alone = pictures("")
    assert 25 <= alone <= 33, f"{alone:.0f} a second"
    for decode, least, most in (3000, 20, 40), (19000, 20, 40):
        beside = pictures(MUSIC + "gaps:0,gaps:new,", card="who", DECODE=decode)
        Run(MUSIC + entry("clock") + steps + "wait:900,gaps:new,wait:6000,expect:playing=1,gaps:0", card="who", CLOCK="2026-12-29 10:08:05", DRAW=2200, DECODE=decode)
        assert least <= beside <= most, f"{beside:.0f} a second beside a song whose pieces take {decode} us"


TURNS = {  # the same for what turns elsewhere
    "the star round the headphones": ("btaway:1," + TO_BT + "wait:2000,expect:bt=3,", 80, ""),
    "a row of System": (SETTINGS + DOWN * ROW["about"] + "wait:900,", 130, ""),
    "what rings": ("until:rings=1,wait:1500,expect:text=First light$,", 91, "2026-12-29 06:59:40" + chip("2026-12-29 07:00"))}


def what_turns_is_smooth(what):
    """So does everything else that turns by itself"""
    steps, row, clock = TURNS[what]
    x, y = (int(n) for n in re.findall(r"was sent (\d+) times", Run(steps + f"sent:{row},wait:3000,sent:{row},", DRAW=1500, **({"CLOCK": clock} if clock else {})).out))
    assert 28 <= (y - x) / 3 <= 36, f"{(y - x) / 3:.0f} a second"  # the page of Bluetooth is also drawn as a whole three times a second


def the_clock_goes_by_the_time(page):
    """..and it moves by the time, not with the number of pictures: with few of them everything is where it is with many"""
    steps, top, high = {"figures": ("", 19, 60), "hands": (DOWN, 19, 126), "the stopwatch": (NEXT * 2 + "until:clock=10:08:15,play,wait:200,", 69, 50)}[page]
    shots = "".join(f"until:clock=10:08:{s},shot:{s}," for s in (20, 23))
    many, few = (Run(entry("clock") + steps + shots, CLOCK="2026-12-29 10:08:05", DRAW=us).pics for us in (1500, 14000))

    def apart(p, q):
        return sum(abs(x - y) for a, b in zip(rows(p, top, high), rows(q, top, high)) for x, y in zip(a, b))
    way = apart(many["20"], many["23"])
    for s in "20", "23":
        assert apart(many[s], few[s]) * 3 < way, f"at {s} s it is {apart(many[s], few[s])} off, and it comes only {way} far in three seconds"


def a_zero_is_round(theme):
    """The large figures, and the small ones behind the point: each 0 is the same to the left and to the right of its middle, and so are two of them side by side"""
    a = Run(entry("clock") + "wait:900,shot:time," + NEXT * 2 + "wait:300,shot:watch", CLOCK="2026-12-29 10:00:05", KEPT=kept_as(look=theme * kept.LEVELS + 8)).pics
    for pic, top, first, zeros in (a["time"], 79, 1, 3), (a["watch"], 22, 0, 4):
        back = Counter(p[3 * x:3 * x + 3] for p in rows(pic, top, 44) for x in range(128)).most_common(1)[0][0]
        full = [sum(sum(abs(i - j) for i, j in zip(r[3 * x:3 * x + 3], back)) > 380 for r in rows(pic, top, 44)) for x in range(128)]  # of each column: pixels that are all in the figure
        found = [(m.start(), m.end()) for m in re.finditer("#{9,}", "".join(" #"[n > 0] for n in full))][first:][:zeros]
        assert len(found) == zeros, f"only {found}"
        for b, e in found:
            left, right = sum(full[b:(b + e) // 2]), sum(full[(b + e + 1) // 2:e])
            assert abs(left - right) <= (left + right) * .2, f"the one at {b} to {e}: {left} to the left, {right} to the right"


def lost_ones_are_looked_for():
    """One sentence for as long as it takes, not another one with each try"""
    Run(ON_AIR + BACK + "btaway:1,btdrop,wait:900,play,wait:600,expect:screen=2,expect:sel=1," + "".join(f"{says(SAYS['BT_LOST'])}wait:{ms}," for ms in (700, 3000, 5000, 9000, 14000)) + says(SAYS["BT_LOST"]), **BT)


def on_the_way_out():
    """What the power menu says about each of its rows: how the player comes back"""
    on, unlock = "expect:text=Hold \ue002 to,", "expect:text=Hold \ue001 to unlock,"
    Run(f"power,wait:300,{on}down,wait:200,{unlock}down,wait:200,forget,wait:200,down,wait:200,{on}back,wait:300,expect:screen=0")


tests = [(told, k) for k in LISTS] + [(pictures_below, t) for t in (0, *EXPLAINED)] + [(read_when_needed,), (veil,), (lost,), (elsewhere,), (a_long_name_runs,), (passed_by, 2), (passed_by, 6), (said_once,), (position,), (a_name_that_fits,), (battery,), (sizes,), (light_goes_out, 0), (light_goes_out, 5), (light_goes_down,), (sun,), (colors, 0), (colors, 6), (full, 20), (full, 50), (full, 80), (full, 98), (full, 40, False), (ways_told,), (menu_told,), (who_plays,), (planet,), (louder,), (band,), (signal,), (figures,), (today,)] + [(explained, tile) for tile in EXPLAINED] + [(no_room_for_words,)] + [(explained_again,), (explained_while_it_plays, "a song"), (explained_while_it_plays, "the radio"), (nothing_there,), (on_the_way_out,), (at_the_cable,), (copying,), (goodbye,)]
tests += [(leads, k) for k in LEADS] + [(a_part,), (lost_ones_are_looked_for,), (star, "starts"), (star, "searches"), (star, "waits"), (star_goes_on,), *((star_of_the_clock, k) for k in ("figures", "hands", "a timer"))]
tests += [(what_turns_is_smooth, what) for what in TURNS] + [(the_clock_is_smooth, page) for page in ON_THE_CLOCK] + [(the_clock_goes_by_the_time, page) for page in ("figures", "hands", "the stopwatch")] + [(a_zero_is_round, 0), (a_zero_is_round, 5)]
tests += [(liquid_comes, k) for k in ("m", "down", "next", "prev", "play", "back", "volup", "voldn")] + [(liquid_over, k) for k in LISTS_BELOW] + [(liquid_stays_away, k) for k in STAYS]
tests += [(liquid_is_as_full, v) for v in BATTERY] + [(liquid_and_an_alarm, 1), (liquid_and_an_alarm, 0), (liquid_cannot_be_read, {"NOPROGRAM": 10 + CHARGES}), (liquid_cannot_be_read, {"NOPART": "CHARDCOD"})]
tests += [(f,) for f in (liquid_over_a_song_that_rests, liquid_at_a_computer, liquid_in_the_light, liquid_at_night, liquid_and_the_next_alarm, half_of_the_day, liquid_bends_the_figures, liquid_rises, liquid_as_it_is_held, liquid_and_the_card, liquid_and_the_power_menu)]
tests += [(liquid_never_leaves, page) for page in ("charging", "program")] + [(f,) for f in (pool_as_it_is_held, pool_more_or_less, pool_without_a_sensor, pool_in_the_dark)] + [(pool_and_the_music, 0), (pool_and_the_music, 1)]
tests += [(asks, k) for k in ASKS] + [(alike,), (for_a_film_that_cannot_be_shown,), (a_card_that_cannot_be_read,), (the_music_stops_first,)] + [(in_the_player, k) for k in ("a photo", "a film", "a book", "a file")]
tests += [(meanwhile, k, name) for k in MEANWHILE for name in ("a photo", "a book", "a file", "the settings", "a film", "a card") if (k, name) not in NOT]


def one(t):
    try:
        t[0](*t[1:])
    except Exception as e:  # noqa: BLE001
        return t, f"{type(e).__name__} {str(e)[-420:]}"
    return t, ""


if __name__ == "__main__":
    bad = 0
    storages()
    some = [t for t in tests if len(sys.argv) < 2 or t[0].__name__.startswith(tuple(sys.argv[1:]))]  # those whose names begin like this
    if not some:
        sys.exit("no test begins like that")
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as ex:
        for t, e in ex.map(one, some):
            bad += bool(e)
            print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e, flush=True)
    sys.exit(bad > 0)
