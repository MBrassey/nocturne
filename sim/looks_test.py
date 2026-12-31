#!/usr/bin/env python3
"""One handwriting on every screen (docs/dev/design.md): the question before anything is lost, messages, and the sentences that explain a page.
looks_test.py [name of a test]..."""
import os
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

import fat
import id3
from rows import ENTRY, IN_SONG, ROW, SRC

SIM = Path(__file__).resolve().parent / "sim"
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
    for name in "bare", "raw", "who":
        sh("truncate", "-s", "100M", D / f"{name}.img")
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
    "a photo": (entry("photos") + "play,wait:2500,m,wait:300," + DOWN * 5, ("1 Lake", LINE, *KEEP), "/Photos/1 Lake.jpg"),
    "a long name": (entry("photos") + "down,wait:200,play,wait:2500,m,wait:300," + DOWN * 5, ("2 " + LONG.split(",")[0], LINE, *KEEP), f"/Photos/2 {LONG}.jpg"),
    "a film": (entry("videos") + "play,wait:2500,m,wait:400," + DOWN * 3, ("1 Ferry", LINE, *KEEP), "/Videos/1 Ferry.avi"),
    "a book": (entry("books") + "play,wait:900,play,wait:300," + DOWN * 7, ("1 Sea", LINE, *KEEP), "/Books/1 Sea.txt"),
    "a light book": (entry("books") + "play,wait:900,play,wait:300," + DOWN * 4 + "play,wait:300," + DOWN * 3, ("1 Sea", LINE, *KEEP), "/Books/1 Sea.txt"),
    "a bookmark": (entry("books") + "play,wait:900,play,wait:300," + DOWN * 2 + OPEN * 4, ("Bookmark", LINE, *KEEP), None),
    "a file": (entry("files") + OPEN + DOWN + OPEN + DOWN + OPEN + "|next,wait:300," + DOWN * 3, ("Three.wav", "529 KB", LINE, *KEEP), "/Music/B/Three.wav"),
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
            assert rows(p[which], 0, 18, 0, 90) == rows(first[which], 0, 18, 0, 90), f"{name}: another title"
            assert rows(p[which], 113, 47, 0, 25) == rows(first[which], 113, 47, 0, 25), f"{name}: other signs"
            assert ASKS[name][1][-2:] != KEEP or rows(p[which], 113, 47) == rows(first[which], 113, 47), f"{name}: other answers"


def for_a_film_that_cannot_be_shown():
    steps = entry("videos") + "down,wait:200,play,wait:900,expect:text=Can't play this,m,wait:400," + SURE
    assert len(Run(steps + "play,wait:500,expect:text=Can't play this," + "back,wait:500,expect:screen=1").files["card"]) == 9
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
    "the alarm": ("", "clock:2026-12-29 06:59:59 07:00 2,until:rings=1,wait:900,ladder:560,wait:1300,ladder:837,until:rings=0,wait:2500,", {}, {"the settings": 0}),
    "the card is pulled out": ("", "cardout,wait:4000,", {}, {"a photo": 1, "a book": 1, "a film": 1}),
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
    """So does the message that headphones are gone, and that they are looked for"""
    a = Run(ON_AIR + BACK + "prev,wait:300," + OPEN * 3 + "wait:900,expect:headphones," + BACK + "btaway:1,btdrop,wait:300,expect:text=Connection lost$,shot:lost,wait:2600,expect:text=Connecting$,shot:waits", **BT).pics
    assert rows(a["lost"], 0, 18) != rows(a["waits"], 0, 18) and rows(a["lost"], 18, 142) == rows(a["waits"], 18, 142)


def elsewhere():
    """The power menu keeps its name whatever was told before, and so does the recorder"""
    a = Run(OPEN + "power,wait:400,shot:first,back,wait:300,volup,wait:200,power,wait:400,expect:text=Power$,shot:menu", **BT).pics
    assert a["first"] == a["menu"]
    Run(ON_AIR + BACK + "btaway:1,btdrop,wait:3000,expect:text=Connecting$,power,wait:400,expect:text=Power$,back,wait:900," + NEXT * 2 + OPEN + NEXT * ENTRY["recorder"] + "play,wait:3000,expect:text=Recorder$", **BT)


def a_long_name_runs():
    """..also that of what the sound waits for"""
    a = Run("next,wait:200,play,wait:5000,down,wait:200,play,wait:3000,expect:bt=5,back,wait:300,prev,wait:200," + OPEN * 3
            + "wait:900,expect:headphones,btaway:1,wait:900,play,wait:300,expect:screen=7,expect:text=JBL Flip 6 Kitchen Speaker$,shot:rests,wait:2500,shot:runs", BTPAIRED="2").pics
    assert rows(a["rests"], 104, 18) != rows(a["runs"], 104, 18) and rows(a["rests"], 122, 38) == rows(a["runs"], 122, 38)


def said_once():
    """A station whose name is only its frequency has that once in the list, and while one is looked for nothing is told but that"""
    a = Run("ladder:700," + NEXT * 4 + "play,wait:300,expect:text=Searching$,shot:searches,wait:4000,shot:found,down,wait:400,play,wait:36000,expect:text=NIGHT FM$,shot:list").pics
    dark = [max(b"".join(rows(a[name], y, h, x, w))) < 70 for name, y, h, x, w in (("list", 90, 21, 58, 60), ("list", 67, 21, 58, 60), ("searches", 142, 16, 0, 128), ("found", 142, 16, 0, 128))]
    assert dark == [True, False, True, False], dark


def lit(pic, y=0, h=160):
    """The rows from y on in which there is more than the artwork"""
    return [v for v, row in enumerate(rows(pic, y, h), y) if max(row) > 120]


def at_the_cable():
    """What there is to do with the cable: a sign, a sentence and the button that says no, over the whole display; and how long there is to say it"""
    a = Run(SETTINGS + DOWN * ROW["usb"] + OPEN + DOWN + "play,wait:900,{Plug it in},{Connect the player to the computer},{Not now},shot:plug,back,wait:300,expect:screen=6").pics["plug"]
    b = Run("pc:go,wait:400,{The computer does the rest},{Not now},shot:asked,wait:2500,shot:later,back,wait:500,expect:screen=0", USB=1, PC=1, ASK=10).pics
    for pic in a, b["asked"]:
        assert lit(pic)[0] < 30 and lit(pic)[-1] > 154, lit(pic)
    long, short = (sum(max(row[i:i + 3]) > 120 for i in range(0, 384, 3)) for row in (rows(b[n], 119, 1)[0] for n in ("asked", "later")))
    assert long > 80 > short > 10, (long, short)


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
    on = lit(Run("power,wait:600,play,wait:250,expect:text=Goodbye$,shot:a").pics["a"])
    assert 70 < on[0] < on[-1] < 92, on


def battery():
    """The emptier, the redder. With the cable in a lightning lies on it, and nothing is red; when it is full, a check mark. Settings has it in words"""
    levels = {650: "0%", 720: "20%", 760: "40%", 778: "60%", 790: "80%", 830: "Full"}
    pics = []
    for cable, charges, charged in ("", "SET_BATTERY", "SET_BATTERY"), ("usb:1,", "SAY_CHARGES", "SAY_CHARGED"):
        said = lambda key: says(re.search(rf'\[{key}\] = "([^"]*)"', HELP)[1])
        a = Run(cable + SETTINGS + DOWN * ROW["battery"] + "".join(f"battery:{v},wait:2300,expect:text={word}$,shot:l{v}," for v, word in levels.items())
                + f"battery:760,wait:2300,{said(charges)}battery:830,wait:2300,{said(charged)}forget,battery:760,wait:2300,expect:text={'Charging' if cable else 'Battery'}$")
        pics.append([[p[i:i + 3] for p in rows(a.pics[f"l{v}"], 4, 10, 102, 22) for i in range(0, 66, 3)] for v in levels])
    red, white, teal = ([[sum(is_so(*c) for c in p) for p in pic] for pic in pics] for is_so in
                        (lambda r, g, b: r > 150 > 120 > g, lambda r, g, b: min(r, g, b) > 150, lambda r, g, b: r < 100 < 150 < min(g, b)))
    assert red[0][0] > 2 * red[0][1] > 20 and not any(red[0][2:] + red[1]), red
    assert white[0][:2] == [0, 0] and white[0][2:] == sorted(set(white[0][2:])) and min(white[1][:5]) > 15 and not white[1][5], white
    assert not any(teal[0]) and not teal[1][0] and min(b - a for a, b in zip(teal[1], teal[1][1:])) > 3, teal  # the lightning does not hide how full it is
    Run("battery:720,wait:12000,expect:text=Battery low$,expect:notext=Charge it now,battery:650,wait:9000,expect:notext=Charge it now,wait:5000,expect:text=Charge it now$,forget,wait:60000,expect:notext=Battery low,expect:notext=Charge it now")


def menu_told():
    """The first time after switching on, Now playing says that M opens a menu: when the number of the song has been seen, and before it tells who
    plays it, also if the page was not open until then. Not after M was pressed, and not on a player without volume buttons, where M does not"""
    song, says, told = OPEN * 2 + "play,wait:600,", "until:text=\ue004 Menu$,", "expect:notext=\ue004 Menu,"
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
    """All of the planet is there, also where its orbit is highest and lowest: when a song begins, in the middle of it, and at the lowest station"""
    song, radio = OPEN * 2 + "play,", "ladder:700," + NEXT * 4 + "play,wait:4000,expect:khz=88300," + "rwd,wait:300," * 8 + "expect:khz=87500,wait:900,"
    for name, y, steps in ("begins", 17, song + "wait:600,"), ("middle", 125, song + "until:text=0:06$,wait:200,"), ("station", 17, radio):
        bright = [sum(min(p[i:i + 3]) > 150 for i in range(0, 36, 3)) for p in rows(Run(steps + "shot:a").pics["a"], y, 5, 58, 12)]
        assert bright == [2, 4, 4, 4, 2], (name, bright)


def signal():
    """The ground below the curve of the radio's reception fades away evenly, without stripes: from row to row by little"""
    a = Run("ladder:700," + NEXT * 4 + "play,wait:4000,m,wait:300,m,wait:150,play,wait:3000,expect:text=Good$,expect:text=Fine-tune$,shot:a").pics["a"]
    light = [sum(r) / 18 for r in rows(a, 60, 42, 106, 18)]  # at the right is what was measured last
    assert max(a - b for a, b in zip(light, light[1:])) < 25 and light[0] > 2 * light[-1], [round(x) for x in light]


def figures():
    """The large figures of the clock, the alarm and the timer stand in the middle, a 1 at the front too, and keep away from the edges, so that
    there is room for their light"""
    timer = "next,wait:400," * 3 + "expect:text=Timer$,"
    for name, at, page, y in (("clock", "20:08", "", 78), ("a one", "11:00", "", 78), ("alarm", "20:08", "next,wait:400,", 24), ("timer", "20:08", timer + UP * 14, 78), ("short", "20:08", timer, 78)):
        pic = Run(entry("clock") + page + "wait:600,shot:a", CLOCK=f"2026-12-29 {at}:00 10:30 0").pics["a"]
        there = [max(p[x * 3 + i] for p in rows(pic, y, 34) for i in range(3)) for x in range(128)]
        lit = [x for x, v in enumerate(there) if v > 150]
        assert max(there[:2] + there[-2:]) < 40 and abs(lit[0] + lit[-1] - 127) <= 2 and len(lit) > 40, (name, lit[0], lit[-1], there[:12], there[-12:])


def today():
    """In the calendar only today lies in light, and just the same if there is a full or a new moon then. The moon is a quiet sign for the others,
    and the title line says what the pale disc is"""
    for style in 0, 8:
        lit = []
        for day in 29, 24, 9:  # full moon on the 24th, new moon on the 9th
            pic = Run((SETTINGS + DOWN * ROW["style"] + OPEN + DOWN * style + OPEN + BACK * 3 + "prev,wait:120," * 5 if style else "") + entry("clock") + "next,wait:400," * 4 + "expect:text=December 2026$,shot:a",
                      CLOCK=f"2026-12-{day:02} 12:00:00 07:00 0").pics["a"]
            disc = {n: b"".join(rows(pic, 52 + n // 7 * 15 + y, 2, 7 + n % 7 * 18, 7)[i] for y in (0, 12) for i in (0, 1)) for n in (29, 24, 9, 23)}  # above and below the number
            bright = {n: sum(p) / len(p) for n, p in disc.items()}
            lit.append(disc[day])
            assert all(bright[day] > 2 * b for n, b in bright.items() if n != day) and (day == 24 or bright[24] > 1.5 * bright[23]), (style, day, bright)
        assert lit[0] == lit[1] == lit[2], style
    Run(entry("clock") + "next,wait:400," * 4 + "expect:text=December 2028$,{Full moon: 2, 31}", CLOCK="2028-12-10 12:00:00 07:00 0")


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

HELP = (SRC / "help.h").read_text()
SAYS = {k.lower(): v for k, v in re.findall(r'\[SET_(\w+)\] = "([^"]*)"', HELP)} | dict(re.findall(r'\[SAY_(BT_\w+)\] = "([^"]*)"', HELP))
EXPLAINED = sorted({ROW[n].tile for n in ROW if n in SAYS})  # the tiles of Settings whose rows have sentences


def says(sentence):
    return f"{{{sentence}}},"


def explained(tile):
    """Each row of Settings says what it does. That stands below the list, and nothing else changes there when the highlight moves"""
    names = [n for n in ROW if ROW[n].tile == tile]
    a = Run(SETTINGS + NEXT * tile + OPEN + "".join(f"{says(SAYS[n])}shot:{n},{DOWN}wait:300," for n in names) + f"expect:sel=0,{says(SAYS[names[0]])}shot:again")
    end = 19 + 23 * len(names) + 6  # with the shine of the last row
    low = {n: rows(a.pics[n], end, 160 - end) for n in names}
    assert len({tuple(v) for v in low.values()}) == len(names) and a.pics["again"] == a.pics[names[0]], "the same below two rows"
    assert all(rows(a.pics[n], 158, 2) == rows(a.pics[names[0]], 158, 2) for n in names), "something in the last two lines"


def explained_again():
    """The sentences lie where Music has its list, and programs their variables: they come back after these, and so does the list"""
    card = "next,wait:120," * 5 + OPEN + DOWN * ROW["card"] + says(SAYS["card"])
    a = Run("play,wait:600,shot:music,back,wait:300," + card + "shot:one,play,wait:900,expect:screen=12,back,wait:900,expect:screen=6," + says(SAYS["card"]) + "shot:program,power,wait:300,back,wait:400,shot:menu,"
            + "cardout,wait:4500,shot:out,cardin,wait:4500,shot:in," + BACK * 2 + "prev,wait:120," * 5 + "expect:sel=0,play,wait:600,shot:list")
    for name in "program", "menu", "in":
        assert a.pics[name] == a.pics["one"], f"another picture after: {name}"
    low = 19 + 23 * 3 + 6
    assert rows(a.pics["out"], low, 158 - low) == rows(a.pics["one"], low, 158 - low), "another sentence without the card"
    assert a.pics["list"] == a.pics["music"]


def explained_while_it_plays(on):
    """..and neither a song in the player's own storage nor the radio stops for them"""
    start, plays = (MUSIC, "expect:speaker,gaps:0") if on == "a song" else (NEXT * 4 + "play,wait:6000,back,wait:300,expect:screen=0,expect:sel=2," + "prev,wait:120," * 2, "expect:air=3")
    Run(start + SETTINGS + "".join(NEXT + "play,wait:300," + says(next(SAYS[n] for n in ROW if ROW[n].tile == tile)) + BACK for tile in EXPLAINED) + plays, card=None, own="own")


def no_room_for_words():
    """The rows of Sound fill the page. What "Auto pause" is about is said when it changes"""
    on, off = "expect:text=Unplug: it pauses$,expect:text=On$,", "expect:text=Unplug: it plays on$,expect:text=Off$,"
    a = Run(SETTINGS + OPEN + "wait:300,shot:list," + DOWN * 5 + "expect:sel=5," + DOWN + "expect:sel=0," + DOWN * int(ROW["guard"]) + "forget,play,wait:200," + off + "forget,play,wait:200," + on + "wait:2500," + "back,wait:300,play,wait:600,shot:again")
    assert a.pics["list"] == a.pics["again"] and not {n for n in ROW if ROW[n].tile == 0} & SAYS.keys()


def nothing_there():
    """An empty list says why, and what to do: Play leads there, and Back to the list again"""
    for name, first, then in re.findall(r'\[SAY_NONE \+ 2 \* (\w+)\] = "([^"]*)", "([^"]*)"', HELP):
        steps = "play,wait:900," if name in ("MUSIC", "KINDS") else entry(name.lower())
        there = "expect:text=Format card$," if name == "KINDS" else "expect:text=Copy files$,"
        a = Run(f"{steps}expect:screen=1,expect:nent=0,{says(first)}{says(then)}expect:text=Show me how$,shot:before,play,wait:900,expect:screen=12,{there}{BACK}wait:900,expect:screen=1,shot:after", card="raw" if name == "KINDS" else None)
        assert a.pics["before"] == a.pics["after"], name
    a = Run("play,wait:900,expect:nent=2,shot:before," + OPEN + "expect:nent=0," + "".join(map(says, re.search(r'SAY_INSIDE \+ 2 \* MUSIC\] = "([^"]*)", "([^"]*)"', HELP).groups())) + BACK + "expect:nent=2,shot:after", card="bare")
    assert a.pics["before"] == a.pics["after"]


# The Bluetooth page leads from "off" to the music: what the simulated headphones do, the steps, what it says then. "-": among more rows
# there is no room for the first sentence of it. PLAY is what the button does then, where the row does not say it
TO_BT, KNOWN = NEXT + "play,", {**BT}
LEADS = {
    "it is off": (KNOWN, TO_BT + "wait:4500,m,wait:200,play,wait:500,expect:bt=0,", "OFF"),
    "it does not answer": ({"BTDEAD": "1"}, TO_BT + "wait:7000,expect:bt=6,", "ERROR"),
    "it searches": ({}, TO_BT + "wait:900,expect:bt=3,expect:sel=1,", "SEARCH"),
    "nothing is found": ({}, "btaway:1," + TO_BT + "wait:25000,expect:bt=2,expect:sel=1,", "NOTHING"),
    "a new one is found": ({}, TO_BT + "wait:4500,expect:devices=2,expect:sel=1,", "NEW"),
    "a new one is tried": ({}, TO_BT + "wait:4500,play,wait:600,expect:bt=4,", "TRIES"),
    "a new one fails": ({"BTFAIL": "1"}, TO_BT + "wait:4500,play,wait:9000,expect:bt=2,", "-FAILED"),
    "one of two known": ({"BTPAIRED": "2"}, TO_BT + "wait:4500,expect:bt=2,", "KNOWN"),
    "a known one does not come by itself": ({**KNOWN, "BTFAIL": "1"}, TO_BT + "wait:9000,expect:bt=2,", "AWAY"),
    "a known one fails": ({**KNOWN, "BTFAIL": "1"}, TO_BT + "wait:9000,play,wait:9000,expect:bt=2,", "AWAY"),
    "they are there": (KNOWN, TO_BT + "wait:4500,expect:bt=5,expect:text=Music$,expect:text=Menu$,", "THERE"),
    "a song plays there": (KNOWN, ON_AIR + BACK + "prev,wait:200," + OPEN * 3 + "expect:headphones," + BACK * 3 + NEXT + "expect:sel=1," + OPEN + "expect:screen=2,", "PLAYS"),
    "the radio plays there": (KNOWN, ON_AIR + BACK + NEXT * 3 + "play,wait:12000,fwd,wait:900,expect:headphones," + BACK * 3 + "expect:sel=2,prev,wait:200,expect:sel=1," + OPEN + "expect:screen=2,", "RADIO"),
    "the switch": (KNOWN, TO_BT + "wait:4500,m,wait:200,expect:sel=0,", "SWITCH"),
    "more of them": (KNOWN, TO_BT + "wait:4500,down,wait:200,expect:sel=2,", "MORE"),
    "more of them, below two": ({"BTPAIRED": "2"}, TO_BT + "wait:4500,down,wait:200,down,wait:200,expect:sel=3,", "-MORE"),
}


PLAY = {"OFF": "Switch on", "ERROR": "Try again", "NEW": "Connect", "KNOWN": "Connect", "AWAY": "Try again", "THERE": "Music", "PLAYS": "Music", "RADIO": "Radio"}


def leads(state):
    env, steps, key = LEADS[state]
    whole = SAYS["BT_" + key.strip("-")]
    first, *then = re.split(r"(?<=[.?]) ", whole)
    words = "".join(f"expect:{'text' if w == PLAY.get(key) else 'notext'}={w}$," for w in sorted({*PLAY.values()}))
    Run(steps + (f"expect:notext={first},{says(then[0])}" if key[0] == "-" else says(whole)) + "power,wait:200,forget,back,wait:250," + words, **env)


def lost_ones_are_looked_for():
    """One sentence for as long as it takes, not another one with each try"""
    Run(ON_AIR + BACK + "btaway:1,btdrop,wait:900,play,wait:600,expect:screen=2,expect:sel=1," + "".join(f"{says(SAYS['BT_LOST'])}wait:{ms}," for ms in (700, 3000, 5000, 9000, 14000)) + says(SAYS["BT_LOST"]) + "expect:notext=This takes", **BT)


def on_the_way_out():
    """What the power menu says about each of its rows"""
    Run("power,wait:300,expect:text=Hold \ue002 to,down,wait:200,expect:text=Good for a pocket,down,wait:200,expect:text=Nothing happens,down,wait:200,expect:text=Hold \ue002 to,back,wait:300,expect:screen=0")


tests = [(told, k) for k in LISTS] + [(veil,), (lost,), (elsewhere,), (a_long_name_runs,), (said_once,), (position,), (battery,), (sizes,), (menu_told,), (who_plays,), (planet,), (signal,), (figures,), (today,)] + [(explained, tile) for tile in EXPLAINED] + [(no_room_for_words,)] + [(explained_again,), (explained_while_it_plays, "a song"), (explained_while_it_plays, "the radio"), (nothing_there,), (on_the_way_out,), (at_the_cable,), (copying,), (goodbye,)]
tests += [(leads, k) for k in LEADS] + [(lost_ones_are_looked_for,)]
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
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as ex:
        for t, e in ex.map(one, [t for t in tests if len(sys.argv) < 2 or t[0].__name__ in sys.argv[1:]]):
            bad += bool(e)
            print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e, flush=True)
    sys.exit(bad > 0)
