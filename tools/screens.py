#!/usr/bin/env python3
"""Draws the pictures for the documentation with the simulator. All that is on them is made up here: songs, covers, photos, a
film, books, stations, devices and a year of steps. Needs Pillow, numpy, Noto Sans, ffmpeg and mkfs.fat.

  tools/screens.py [-o DIRECTORY] [NAME]...

hero.png in docs/, or in another directory, is the row at the top of the README. Each screen of SINGLE becomes screens/NAME.png there,
and those of a row in STRIPS become one picture side by side; themes.png has all colors but the first, with their names. Names choose
some of all these. What is around the screens has the color of the first theme, too.
A program that has nothing to show yet is left out. That, and what could not be made, is named at the end."""
import argparse
import datetime
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SIM = ROOT / "sim/sim"
FONT = "/usr/share/fonts/noto/NotoSans-Bold.ttf"
sys.path.insert(0, str(ROOT / "sim"))
import cover as bookcover  # noqa: E402
import days  # noqa: E402
import image  # noqa: E402
import kept  # noqa: E402
import mklang  # noqa: E402
import screen  # noqa: E402
import video  # noqa: E402
from rows import ENTRY, IN_SONG, ROW  # noqa: E402
from wakes import ORBIT, WEEKDAYS, alm, wake  # noqa: E402
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)

SONGS = {  # folder: kind of music, songs, and who made them: all of them, or each one
    "Neon": ("Electronic", ["Neon Harbor", "Afterglow", "Slow Motion City", "Last Exit", "Ultraviolet", "Home by Dawn"], ["Lumen Parade"]),
    "Drift": ("Ambient", ["Event Horizon", "Slow Gravity", "Signal Lost"], ["Lumen Parade"]),
    "Rain": ("Jazz", ["Window Seat", "Paper Boats"], ["Tin Lighthouse", "Mira Fallow"]),
    "Focus": ("Piano", ["One Thing", "Quiet Engine"], ["Mira Fallow", "Paper Comet"]),
}
INSIDE = "Drift", "Rain"  # in the player's own storage, the others on the card
FEW = {  # storages with only so many folders, and how many songs are in each
    "alone": {"Night Swim": 12},
    "two": {"The Long Way Home": 9, "Paper Lanterns": 11},
    "goeson": {},  # the chapters of an audiobook instead
}
LONG = "Event Horizon"  # the one that is played
LISTS = {  # beside the folders, as a computer writes them
    "Favorites": ["Drift/Event Horizon", "Neon/Afterglow", "Rain/Paper Boats", "Focus/Quiet Engine", "Neon/Home by Dawn"],
    "Sunday": ["Neon/Slow Motion City", "Drift/Signal Lost", "Rain/Window Seat", "Neon/Last Exit", "Drift/Slow Gravity", "Focus/One Thing"],
}
SUNG = "Rain/Paper Boats", """[00:01.00]Fold the night in two
[00:05.00]Paper boats at sea
[00:09.00]Bring the morning home
[00:13.00]Light the way for me
"""
STATIONS = """* 88.3 +++ WAVE 88
* 101.9 ++++ NIGHT FM
90.2 ++ HARBOR
93.7 ++++ LANTERN
96.8 + TIDE
99.4 +++ RIVER FM
104.6 ++ CINEMA
"""
RECORDED = {  # what the Recorder has already: when that was, its name, seconds, and marks in it
    "2026-11-03 09:15:00": ("MEMO0001", 134, [31, 77, 102]),
    "2026-12-30 18:07:00": ("MEMO0002", 48, []),
    "2026-12-31 07:52:00": ("WAVE 88", 215, []),
}
WAKES = alm(wake("5:30", on=0), wake("6:45", WEEKDAYS, song=1, rise=1), wake("8:30", 96, tune=ORBIT), wake("22:45", on=0), songs=[("/Music/Neon", "Home by Dawn.mp3")])  # the alarms
PHOTOS = {"Lakes": [("First light", 3, .30), ("Noon", 8, .62), ("After sunset", 5, .12)], "Hills": [("Blue hour", 11, .14), ("The pass", 14, .45)], "Nights": [("Far town", 21, .0), ("Stars", 24, .04)],
          "Summer": [(f"IMG_{i + 1:04}", 30 + i, sun) for i, sun in enumerate((.12, .42, .02, .8, .2, .28, .06, .55, .14, .35, .0, .7))]}  # these know their day
WIDE = "The pass"  # the others are tall
FILMS = {"Last ferry": (320, 180, 33, .05, .4), "Snow in April": (320, 180, 14, .5, .1), "Sunrise": (216, 270, 5, .05, .45)}  # the last one is tall, as from a telephone
BOOKS = {"The Sea Road": ("Edda Fallow", 33, .05), "Winter Letters": ("Ines Calder", 14, .2), "A Year of Rain": ("Odo Marten", 8, .12)}  # who wrote them, and what is on their covers
BOOK = """# The Sea Road
#### Edda Fallow

# Chapter 1
### The Lamp

The last bus had gone, so Mara walked. The road kept close to the water, and the water kept close to the dark. Somewhere behind the dunes a bell was ringing, slowly, as if it had all night.

She did not mind the dark. In her pocket was the small player that her brother had given her, and on it was every song they had ever argued about.

At the bend by the old mill she saw the lamp. It stood on the wall, lit, with nobody near it, and under it lay a letter with her name.

# Chapter 2
### The Letter

"Come before the tide does," it said, and nothing more. She turned it over twice. The paper was dry, though it had rained until nine.
"""

NEXT, DOWN, BACK, OPEN = "next,wait:120,", "down,wait:120,", "back,wait:200,", "play,wait:400,"
PLAYING = "play,wait:300,play,wait:300,play,"
LATER = PLAYING + "wait:2000," + "fwd,wait:250," * 14  # a good minute of it is over
MUSIC = "play,wait:3000," + NEXT * 4  # to the first tile behind the folders
THIRD = OPEN + DOWN * 2 + OPEN  # song of a list: SUNG
SETTINGS = NEXT * 5 + OPEN
RADIO = "ladder:700," + NEXT * 4 + "play,wait:15000,"  # with headphones in, until it has found a station and its name
LAP = "m,wait:120,"
CONNECTED = "next,play,wait:4000,play,wait:4000,"
READ = "wait:2500,"  # Find music, until it knows all songs
FIND = DOWN + NEXT * 6 + OPEN + OPEN  # P, and A as the only letter that can follow
FASTER = PLAYING + "wait:5000,m,wait:300," + DOWN * IN_SONG["speed"] + "play,wait:300,play,wait:900,"
PART = LATER + "m,wait:300," + DOWN * IN_SONG["part"] + "play,wait:19000,m,wait:300,play,wait:6000,"  # a part of the song repeats
ASKED = "pc:in,until:text=Just charge$,"
DRIVES = ASKED + "play,until:text=Connected$,"

CABLE = [min(43, round(23 + i / 6 + 6 * math.sin(i / 9 + 4) + 2 * math.sin(i / 4))) for i in range(100)]  # the cable of the headphones is moved until it hangs well: the strength
SCREENS = {  # name: steps from Home on
    "boot": "",
    "home": LATER + "wait:1000," + BACK * 3 + "wait:700,",
    "folders": "play,wait:4000,",
    "songs": "play,wait:3000," + NEXT * 2 + "play,wait:900,",
    "playing": LATER + "wait:4600,",
    "view": LATER + "down,wait:4600,",
    "song": PLAYING + "wait:5000,m,wait:900,",
    "heart": MUSIC + "wait:600,",
    "favorites": MUSIC + THIRD + "wait:3000,back,wait:900,",
    "marked": MUSIC + THIRD + "wait:3000,m,wait:300," + DOWN * IN_SONG["favourite"] + "wait:900,",
    "lyrics": MUSIC + THIRD + "wait:4700,",  # a line that has room
    "btfind": "next,play,wait:3000,",
    "btok": CONNECTED,
    "lost": CONNECTED + BACK + "prev,wait:120," + PLAYING + "wait:3000,btaway:1,wait:700,play,wait:500,",
    "radio": RADIO + "wait:6000,back,wait:300,play,wait:13500,",  # for 6 seconds it says what the buttons do; later its text is at the beginning again
    "stations": RADIO + "down,wait:600,",
    "radiomenu": RADIO + "m,wait:600,",
    "reception": RADIO + "m,wait:200,m,wait:200,play," + "".join(f"fm:{n},wait:150," for n in CABLE),
    "more": NEXT * 3 + OPEN,
    "settings": SETTINGS,
    "tiles": SETTINGS + NEXT * 4,
    "style": SETTINGS + DOWN * ROW["style"] + OPEN,
    "alone": "play,wait:4000,",
    "two": "play,wait:4000,",
    "cover": "play,wait:3000," + NEXT + OPEN + "play,wait:3000,m,wait:900,",
    "speed": FASTER,
    "fast": FASTER + "back,wait:3000,",
    "part": PART,
    "clip": PART + "m,wait:300," + DOWN + "play,wait:2900,",
    "goeson": "play,wait:3000," + OPEN + "play,wait:600," + "fwd,wait:60," * 148 + "wait:1000,next,wait:900,back,wait:300,m,wait:200,play,wait:900,",
    "asked": ASKED + "wait:600,",
    "drives": DRIVES + "wait:1200,",
    "coming": DRIVES + "pc:card={new},until:text=Copying$,wait:4000,",
    "unplug": DRIVES + "pc:card={new},until:text=Eject the player on,wait:500,pc:eject,until:text=Unplug now$,wait:600,",
    "off": "power,wait:600,",
    **{name: f"hold:0,usb:1,battery:{raw},next,wait:{ms}," for name, raw, ms in (("low", 690, 17600), ("half", 765, 16400), ("full", 835, 14700), ("rests", 835, 27400))},  # while it charges
}
NEW_NAME = OPEN + DOWN + OPEN + "next,wait:300," + DOWN * 3 + OPEN  # for the first folder in Music
NIGHT = DOWN * 2 + NEXT + "play,wait:120,m,wait:120," + NEXT + "play,wait:120," + "prev,wait:120," * 2 + "play,wait:120," + NEXT + "play,wait:120," + DOWN * 2 + "play,wait:120,"
VOICE = DOWN * 2 + "next,wait:300,play,wait:2400,"  # the newest memo in another voice
PROGRAMS = {  # those of More: what is pressed in them until there is something to see, and more pictures of the same
    "photos": {"photos": "wait:3000,", "grid": DOWN + NEXT + "play,wait:6000," + NEXT + DOWN + "wait:3000,", "photo": "play,wait:600,play,wait:4000,", "named": "play,wait:600,play,wait:4000,m,wait:600,back,wait:900,", "photomenu": "play,wait:600,play,wait:1500,m,wait:600,",
               "wide": "play,wait:600," + DOWN + "play,wait:4000,", "turned": "play,wait:600," + DOWN + "play,wait:4000,down,wait:4000,"},
    "videos": {"videos": "wait:600,", "hold": "play,wait:1000,", "follows": "play,until:text=Next$,wait:2800,", "film": "play,wait:3400,", "filmmenu": "play,wait:5200,m,wait:900,", "video": DOWN * 2 + "play,wait:6500,play,wait:400,play,wait:900,"},
    "books": {"books": DOWN + "play,wait:2500," + "down,wait:900," * 3 + "back,wait:2500,", "title": DOWN + "play,wait:2500,", "book": DOWN + "play,wait:2500,down,wait:900,", "bookmenu": DOWN + "play,wait:2500,down,wait:900,play,wait:900,"},
    "library": {"library": READ, "artists": READ + OPEN, "artist": READ + OPEN * 2, "letters": READ + "m,wait:120," + OPEN + "wait:900,",
                "search": READ + "m,wait:120," + OPEN + FIND, "albums": READ + DOWN + OPEN},
    "recorder": {"ready": "wait:3000,", "how": "next,wait:600," + DOWN * 2 + "play,wait:1500,", "recorder": "play,wait:84100,voldn,wait:200," + LAP + "wait:1740,", "saved": "play,wait:84100,voldn,wait:200," + LAP + "wait:22700,back,wait:3000,",
                 "deep": VOICE, "robot": VOICE + DOWN * 3 + "wait:2400,", "keeps": VOICE + DOWN * 3 + "play,wait:34000,"},  # voldn: only lights the screen
    "clock": {"clock": "wait:600,", "hands": "m,wait:600,", "bell": NEXT + "wait:600,",
              "stopwatch": NEXT * 2 + "play,wait:25410," + LAP + "wait:24870," + LAP + "wait:26020," + LAP + "wait:12340,",
              "timer": NEXT * 3 + "m,wait:120," * 3 + "play,wait:250000,", "calendar": NEXT * 4 + "wait:600,"},
    "alarms": {"alarms": "wait:600,", "alarm": NEXT + "wait:600,", "wakesong": NEXT + DOWN * 2 + OPEN * 2 + "wait:3500,", "loudness": NEXT + DOWN * 4 + "play,wait:900,"},
    "files": {"files": "wait:600,", "filemenu": OPEN + DOWN + OPEN + "next,wait:600,",
              "copying": DOWN + OPEN * 2 + "next,wait:600," + DOWN + OPEN + "play,wait:1700,",
              "checked": "next,wait:600," + DOWN + "play,wait:15000,", "oldname": NEW_NAME + "wait:600,", "newname": NEW_NAME + NIGHT + "wait:600,", "newfolder": OPEN + DOWN + OPEN + "m,wait:600,"},
    "steps": {"steps": "prev,wait:1700,", "month": "prev,wait:200,m,wait:200,play,wait:900,", "walk": "walk:112,play,wait:4300,", "walked": "m,wait:4300,"},  # it opens at the walk
    "liquid": {"pours": "", "calm": "wait:7000,", "tilted": "wait:5000,hold:32,wait:1500,", "splashes": "wait:5000,shake:700,wait:350,"},
    "pulse": {"pulse": "wait:5416,", "pattern": NEXT * 6 + "wait:4240,", "corners": NEXT * 2 + "m,wait:120," * 3 + NEXT * 2 + "wait:3900,", "voices": NEXT * 2 + "m,wait:120," * 2 + DOWN * 3 + "wait:900,"},
}
SONG_AND = PLAYING + "wait:2000," + BACK * 3 + "wait:300,"  # Home, while a song plays
for entry in ENTRY:
    for name, steps in PROGRAMS.get(entry, {}).items():
        SCREENS[name] = "hold:0," * (entry == "liquid") + NEXT * 3 + OPEN + NEXT * ENTRY[entry] + "play,wait:600," + steps
SCREENS["equalizer"] = SONG_AND + NEXT * 3 + OPEN + NEXT * ENTRY["tone"] + "play,wait:600," + DOWN * 2 + "wait:4700,"
SCREENS["handles"] = SCREENS["equalizer"] + NEXT * 2 + "m,wait:120," * 2 + "wait:2300,"
for i, name in enumerate(("sound", "screen", "power", "storage", "system")):  # the tiles of Settings
    SCREENS[name] = SETTINGS + NEXT * i + OPEN
SCREENS["ring"] = "until:clock=06:45,wait:3000,"
HOOD = SETTINGS + DOWN * ROW["about"] + "play,wait:2500,"  # This player
SCREENS.update({"opens": SETTINGS + DOWN * ROW["about"] + "wait:1300,", "charge": HOOD, "room": HOOD + DOWN + "wait:1500,", "busy": SONG_AND + HOOD + DOWN * 3 + "wait:3000,"})
FOREIGN = "th"  # this way is shown in a language that few can read: from Home to the list of languages, and up to English
ABROAD = {"gear": NEXT * 5, "wrench": SETTINGS + NEXT * 4, "globe": SETTINGS + NEXT * 4 + OPEN,
          "english": SETTINGS + NEXT * 4 + OPEN * 2 + "m,wait:120," * ([*mklang.NAMES].index(FOREIGN) - [*mklang.NAMES].index("en"))}
SCREENS.update((name, steps + "wait:900,") for name, steps in ABROAD.items())
COLORS = []  # name and accent of each theme, from os/src/ui.c: name, bg, surface, text, dim, accent
for name, colors in re.findall(r'^\t\{ "(\w+)", (RGB.*)', re.search(r"themes\[NTHEMES\] = .*?^\};", (ROOT / "os/src/ui.c").read_text(), re.M | re.S)[0], re.M):
    COLORS.append((name, np.array([int(c, 0) for c in re.findall(r"RGB\((\w+), (\w+), (\w+)\)", colors)[4]], float)))
THEMES = [f"theme{n}" for n in range(1, len(COLORS))]  # all others show the first
for n, name in enumerate(THEMES, 1):
    SCREENS[name] = LATER + BACK * 3 + "wait:300," + SETTINGS + DOWN * ROW["style"] + OPEN + DOWN * n + OPEN + BACK * 2 + "wait:100,back,wait:200," + NEXT * 2 + "wait:3000,"
ALWAYS = {"CLOCK": "2026-12-31 22:08:24", "BTNAMES": "My headphones|Kitchen speaker|A phone", "MIC": "2", "DRAW": "300", "WALK": "1", "BUILTIN_WRITE": "0"}
BESIDE = {"boot": {"CLOCK": ""}, "coming": {"WRITE": "200"}, "ring": {"CLOCK": "2026-12-31 06:44:50"}, "copying": {"WRITE": "120"}, "checked": {"WRITE": "120"}}  # what else the simulator is told
SIDEWAYS = "film", "filmmenu", "follows"  # the player is held with its buttons to the right
USED = {"card.img": .62, "own.img": .38}  # so much of the storages looks used in Files

SINGLE = ["installing"]
EARLY = {"boot": 300}  # ms after the start; for all others Home is there first
STRIPS = {
    "music": ["folders", "songs", "playing", "view", "song"],
    "covers": ["alone", "two", "cover"],
    "cable": ["asked", "drives", "coming", "unplug"],
    "charging": ["low", "half", "full", "rests"],
    "chosen": ["heart", "favorites", "marked", "lyrics"],
    "speeds": ["speed", "fast", "part", "goeson"],
    "bluetooth": ["btfind", "btok", "lost"],
    "tones": ["equalizer", "handles"],
    "fm": ["radio", "radiomenu", "stations", "reception"],
    "time": ["clock", "hands", "bell"],
    "waking": ["alarms", "alarm", "wakesong", "loudness", "ring"],
    "watches": ["stopwatch", "timer", "calendar"],
    "walking": ["steps", "month", "walk", "walked"],
    "pulsing": ["pulse", "pattern", "corners", "voices"],
    "splashing": ["pours", "calm", "tilted", "splashes"],
    "reading": ["books", "title", "book", "bookmenu"],
    "memos": ["ready", "how", "recorder", "saved"],
    "speaking": ["deep", "robot", "keeps", "clip"],
    "finding": ["library", "artist", "letters", "search"],
    "looking": ["grid", "named", "photomenu", "wide", "turned"],
    "watching": ["videos", "hold", "film", "follows"],
    "filing": ["files", "filemenu", "copying", "checked"],
    "naming": ["oldname", "newname", "newfolder"],
    "lists": ["tiles", "sound", "screen", "power", "storage", "system"],
    "hood": ["opens", "charge", "room", "busy"],
    "menus": ["home", "more", "settings"],
    "language": [*ABROAD],
    "themes": THEMES,
}
ACROSS = {"lists": 3}  # so many in a row; all of them where nothing else is said
ALARMED = {name for strip in ("charging", "time", "waking") for name in STRIPS[strip]}  # with alarms. In all others no bell stands at the top
HERO = {"home": "Home", "folders": "Music", "playing": "A song", "radio": "Radio", "clock": "Clock", "steps": "Steps"}  # and what stands below them


def cover(i, path):
    rng, n = np.random.default_rng(i), 384
    y, x = np.mgrid[0:n, 0:n] / n
    g = np.zeros((n, n))
    for _ in range(5):
        a, f, p = rng.uniform(0, math.pi), rng.uniform(1, 3.5), rng.uniform(0, 6)
        g += np.sin(2 * math.pi * f * (x * math.cos(a) + y * math.sin(a)) + p + 1.5 * np.sin(4 * x + p))
    g = np.clip((np.abs(np.sin(g * 1.3)) ** 6) * 0.9 + 0.12 * (1 - y), 0, 1)[..., None]
    hi = np.array([[255, 116, 186], [108, 146, 255], [112, 226, 164], [255, 188, 104]][i % 4])
    lo = hi * .06 + [5, 5, 10]
    im = Image.fromarray((lo + (hi - lo) * g).astype("u1"))
    d = ImageDraw.Draw(im)
    r, c = 74, (n // 2, n // 2 - 10)
    d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=tuple(int(v) for v in lo * .7), outline=tuple(int(v) for v in hi), width=7)
    im.filter(ImageFilter.GaussianBlur(1)).resize((96, 96), Image.LANCZOS).save(path)


def photo(path, *how, day):
    ex = Image.Exif()
    if day:
        ex.get_ifd(0x8769)[0x9003] = f"2026:07:{day:02} 12:00:00"
    landscape(*how).save(path, quality=88, exif=ex)


def landscape(w, h, seed, sun):
    """hills behind a lake. sun: how high it stands, 0 = night, 1 = noon. It shows itself once no hill is in front of it any more: half of it would be a crescent"""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(float) / h
    hours = np.array([0, .1, .25, .45, 1])
    top = [np.interp(sun, hours, c) for c in ((5, 22, 58, 70, 52), (6, 18, 52, 116, 118), (26, 60, 112, 190, 214))]
    low = [np.interp(sun, hours, c) for c in ((30, 148, 255, 246, 190), (26, 62, 158, 214, 222), (72, 116, 108, 176, 246))]
    shore = .66
    pic = np.stack([a + (b - a) * np.clip(y / shore, 0, 1) ** 1.5 for a, b in zip(top, low)], -1)
    stars = rng.random((h, w)) > .9985
    pic += (stars * rng.uniform(60, 230, (h, w)) * max(0, 1 - sun * 7) * (y < shore))[..., None]
    at, high = w / h * rng.uniform(.3, .7), shore - .1 - sun * .55
    away = np.hypot(x - at, y - high)
    disc, hidden = np.clip((.045 - away) * h / 2, 0, 1) * (sun > .08), 0  # by night there is only a glow behind the hills
    light = np.array([255, 236, 214])
    pic += (np.exp(-away * 9) * (.75 if sun > .08 else .3))[..., None] * (light - pic) * .8
    for k in range(5):  # from the farthest hill to the nearest
        up = sum(np.sin(x[0] * f * 6.3 + rng.uniform(0, 6)) / f ** .9 for f in rng.uniform(.6, 9, 9)) * (.034 - .004 * k)
        line = shore - .16 + .036 * k - up
        if k == 4:  # with firs on it
            tip = (x[0] * 34 + rng.uniform(0, 1)) % 1
            line = shore - .012 - .5 * up - (.5 - np.abs(tip - .5)) * rng.uniform(.02, .11, 80)[(x[0] * 34).astype(int)]
        haze = np.array(low) * (1 - k / 4) * .62 + np.array([10, 9, 24]) * (k / 4 + .25)
        hill = np.clip((y - line) * h, 0, 1)
        hidden += (hill * disc).sum()
        pic += hill[..., None] * (haze - pic)
    pic += (disc * (not hidden))[..., None] * (light - pic)
    first = int(shore * h)
    for row in range(first, h):  # the lake shows all that upside down, darker towards us
        deep = (row - first) / (h - first)
        mirror = np.roll(pic[max(0, int(first - 1 - (row - first) * 1.4 - 3 * math.sin(row * .9)))], int(6 * math.sin(row * .35) * deep * w / 400), axis=0)
        pic[row] = mirror * (.8 - .42 * deep) + np.array([8, 6, 22]) * deep * .5
    return Image.fromarray(np.clip(pic, 0, 255).astype("u1"))


def jacket(path, title, writer, *how):
    """the cover of a book, as tools/book.py lays it beside that: a landscape, and in its sky what is told of the book"""
    im = landscape(512, 720, *how)
    d = ImageDraw.Draw(im)
    for i, (words, size, at) in enumerate(((title, 74, 122), (writer, 40, 210))):
        d.text((256, at), words, font=ImageFont.truetype(FONT, size if d.textlength(words, ImageFont.truetype(FONT, size)) < 470 else size * 4 // 5), fill=(255, 244, 230), anchor="mm")
    im.save(path.with_suffix(".png"))
    path.write_bytes(bookcover.beside(bookcover.blocks(bookcover.pixels(path.with_suffix(".png").read_bytes()))))


def film(path, w, h, seed, sun, rises):
    """the sun goes its way for twelve seconds; tools/video.py makes a film for the player of that"""
    raw = path.with_suffix(".mkv")
    frames = b"".join(landscape(w, h, seed, sun + i / 180 * rises).tobytes() for i in range(180))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "15", "-i", "-", "-f", "lavfi", "-i", "sine=f=220:d=12:r=44100", "-shortest",
                    "-c:v", "ffv1", "-c:a", "pcm_s16le", str(raw)], input=frames, check=True)
    video.convert(raw, path.parent).replace(path)


def song(path, title, i, **tags):
    hz, secs = 44100, 227 if title == LONG else 20
    t = np.arange(hz * secs) / hz
    beat, root = t * 2 % 1, 55 * 2 ** ((i * 5 % 12) / 12)
    s = 0.5 * np.sin(2 * math.pi * 52 * t + 5 * np.exp(-beat * 18)) * np.exp(-beat * 7)
    for k, st in enumerate((0, 7, 12, 15, 19, 24, 31, 36, 43)):
        f = root * 2 ** (st / 12)
        s += 0.11 * np.sin(2 * math.pi * f * t + k) * (0.55 + 0.45 * np.sin(2 * math.pi * t / (1.7 + k * 0.6) + k))
    s += 0.10 * np.random.default_rng(i).normal(size=t.size) * np.exp(-((t * 4 + 0.5) % 1) * 14)
    pcm = (np.clip(s / 1.7, -1, 1) * 30000).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(hz), "-ac", "1", "-i", "-", "-ac", "2", "-b:a", "192k",
                    *[x for name, what in tags.items() for x in ("-metadata", f"{name}={what}")], "-metadata", f"title={title}", str(path)], input=pcm, check=True)


def chapter(path, long):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", str(long), "-t", "960", "-map_metadata", "-1", "-ac", "1", "-c:a", "aac", "-b:a", "48k", "-vn", "-f", "mp4", str(path)], check=True)


def memo(path, secs):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=r=24000:a=.05:d={secs}", "-ac", "1", "-c:a", "pcm_s16le", str(path)], check=True)


def steps(path):
    """a year of them, some walks, and one of three quarters of an hour that is held"""
    today = datetime.date(2026, 12, 31)
    walks = [(days.walk_place(n, 0), days.walk(n, days.number(today - datetime.timedelta(8 - 2 * n)) * 86400 + 61200, secs + 90, steps, secs, steps * 7 // 10))
             for n, (secs, steps) in enumerate(((960, 1700), (1810, 3300), (1390, 2600)), 1)]
    path.write_bytes(days.made(*days.year(today, 6, 3400, 11800)[1], *walks, (days.place(today, 0), days.day(today, 6845)),
                               (days.WISHES, days.wish(5, bits=8, held=2537, steps=4730, secs=2520))))


def files(t, pool):
    """everything for the card, for the player's own storage, for the card as a computer makes it, and for those of FEW: (file here, path there)"""
    jobs, card, own, new, few = [], [], [], [], {name: [] for name in FEW}

    def make(name, there, what, *args, to=card, **more):
        jobs.append(pool.submit(what, *[t / name if a is make else a for a in args], **more))
        to.append((t / name, there))
    for i, (folder, (genre, songs, by)) in enumerate(SONGS.items()):
        to = own if folder in INSIDE else card
        make(f"c{i}.bmp", f"/Music/{folder}/cover.bmp", cover, i, make, to=to)
        for k, name in enumerate(songs):
            make(f"{i}{k}.mp3", f"/Music/{folder}/{name}.mp3", song, make, name, i * 7 + k, to=to, artist=by[k % len(by)], album=folder, genre=genre, track=k + 1)
    for name, songs in LISTS.items():
        make(f"{name}.m3u8", f"/Music/{name}.m3u8", lambda path, songs: path.write_text("#EXTM3U\n" + "".join(f"{s}.mp3\n" for s in songs)), make, songs)
    make("sung.lrc", f"/Music/{SUNG[0]}.lrc", lambda path: path.write_text(SUNG[1]), make, to=own)
    for folder, photos in PHOTOS.items():
        for name, *how in photos:
            size = (1280, 960) if name == WIDE else (800, 1000)
            make(f"{name}.jpg", f"/Photos/{folder}/{name}.jpg", photo, make, *size, *how, day=how[0] - 25 if folder == "Summer" else 0)
    for name, how in FILMS.items():
        make(f"{name}.avi", f"/Videos/{name}.avi", film, make, *how)
    for name, (writer, *how) in BOOKS.items():
        make(f"{name}.txt", f"/Books/{name}.txt", lambda path, name, writer: path.write_text(BOOK.replace("The Sea Road", name).replace("Edda Fallow", writer)), make, name, writer)
        make(f"{name}.cvr", f"/Books/{name}.cvr", jacket, make, name, writer, *how)
    make("A02OS.STP", "/A02OS.STP", steps, make)
    for name, secs, marks in RECORDED.values():
        jobs.append(pool.submit(memo, t / f"{name}.wav", secs))
        (t / f"{name}.mrk").write_text("".join(f"0:{s // 60:02}:{s % 60:02} MARK {i}\n" for i, s in enumerate(marks, 1)))
    for i, (name, puts) in enumerate(few.items()):
        for k, (folder, n) in enumerate(FEW[name].items()):
            make(f"{name}{k}.bmp", f"/Music/{folder}/cover.bmp", cover, i * 2 + k + 5, make, to=puts)
            puts += [(t / "10.mp3", f"/Music/{folder}/{s + 1:02} Song.mp3") for s in range(n)]
    make("long.mp3", "/Music/Slow Tides/1 Low Water.mp3", song, make, LONG, 3, to=new)
    new += [(t / "long.mp3", f"/Music/Slow Tides/{name}.mp3") for name in ("2 Undertow", "3 Salt", "4 High Water")]
    for j in jobs:
        j.result()
    make("chapter.m4b", "/Music/The Sea Road/1 The Lamp.m4b", chapter, make, t / "long.mp3", to=few["goeson"])
    jobs[-1].result()
    few["goeson"].append((t / "chapter.m4b", "/Music/The Sea Road/2 The Letter.m4b"))
    return card, own, new, few


def storage(img, size, puts, env):
    """an empty one of this size takes hardly any room itself"""
    with open(img, "wb") as f:
        f.truncate(size)
    subprocess.run(["mkfs.fat", "-F", "32", img], check=True, stdout=subprocess.DEVNULL)
    if puts:
        put(img, puts, env)


def look_used(img, part):
    """writes into the list of what is free that there is less, and marks nothing"""
    with open(img, "r+b") as f:
        head = f.read(512)
        size, cluster, before, tables = struct.unpack_from("<HBHB", head, 11)
        whole, table = struct.unpack_from("<II", head, 32)
        f.seek(struct.unpack_from("<H", head, 48)[0] * size + 488)
        f.write(struct.pack("<I", int((whole - before - tables * table) // cluster * (1 - part))))


def put(img, puts, env):
    subprocess.run([SIM, img, "put", *[str(x) for pair in puts for x in pair]], check=True, env=env, stdout=subprocess.DEVNULL)


def rounded(size, r, fill, line=None, width=0):
    """a box with smooth corners"""
    big = Image.new("RGBA", (size[0] * 4, size[1] * 4), (fill or (0, 0, 0))[:3] + (0,))
    ImageDraw.Draw(big).rounded_rectangle([0, 0, size[0] * 4 - 1, size[1] * 4 - 1], r * 4, fill, line, width * 4)
    return big.resize(size, Image.LANCZOS)


def shade(color, light):
    """a deeper one of the same kind, as bright as this"""
    deep = color ** 1.6
    return deep * light / (deep @ [.2126, .7152, .0722])


def framed(im, k=2, edge=10, color=COLORS[0][1]):
    """the display k times as large, its pixels still sharp, behind dark glass like that of the player"""
    w, h = im.width * k, im.height * k
    glass, rim = [(*(int(c) for c in shade(color, light)), 255) for light in (7, 42)]
    out = rounded((w + 2 * edge, h + 2 * edge), 9 * k, glass, rim, max(1, k // 2))
    out.paste(im.resize((w, h), Image.NEAREST), (edge, edge), rounded((w, h), 4 * k, (255, 255, 255, 255)).getchannel("A"))
    return out


def ground(w, h, color=COLORS[0][1]):
    """what the pictures of several screens stand on: night, with some light behind the middle. A regular pattern hides the steps between
    two colors: noise would do that, too, but take most of the file"""
    y, x = np.mgrid[0:h, 0:w]
    far = np.hypot((x - w / 2) / w, (y - h / 2) / h * .8)
    glow = np.exp(-(far * 3.1) ** 2)[..., None]
    steps = np.zeros((1, 1))
    for _ in range(3):
        steps = np.block([[4 * steps, 4 * steps + 2], [4 * steps + 3, 4 * steps + 1]])
    pic = shade(color, 6) + np.floor(glow * 40 + (steps[y % 8, x % 8, None] + .5) / 64) / 40 * shade(color, 40)
    im = Image.fromarray(pic.astype("u1")).convert("RGBA")
    im.putalpha(rounded((w, h), 28, (255, 255, 255, 255)).getchannel("A"))
    return im


def display(v):
    """pixels of the display, 16 bits each"""
    v = v.astype(int)
    return Image.fromarray(np.stack([(v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63, (v & 31) * 255 // 31], -1).astype("u1"))


def startup(n):
    """the picture at the start in the colors of a theme, as the player has it (os/src/startup.h)"""
    raw = (ROOT / "os/art/startup.pic").read_bytes()
    if raw[:4] != b"ART2":  # there is only one
        return None
    return display(np.frombuffer(raw, "<u2", 256, 512 * (1 + n))[np.frombuffer(raw, "u1", 160 * 128, 512 * 10).reshape(160, 128)])


def installing(scene, part):
    """what the installer draws on the player: with its own code, and a piece of memory in place of the player"""
    size = screen.W * screen.H * 2
    there, place = bytearray(size), {}

    class Player:
        def write(self, address, data):
            place[address] = data

        def ask(self, *_):
            x, y, w, h = struct.unpack("<4H", place[screen.JOB][4:12])
            for row in range(h):
                at = 2 * ((y + row) * screen.W + x)
                there[at:at + 2 * w] = place[screen.PIXELS][2 * w * row:2 * w * (row + 1)]

    d = object.__new__(screen.Screen)
    d.s, d.art, d.what, d.scene, d.number, d.bar = Player(), screen.load(), screen.DRAW, None, None, None
    d.draw(0, 0, screen.W, screen.H, d.art[0])
    d.show(scene, part)
    return display(np.frombuffer(there, ">u2").reshape(screen.H, screen.W))


def strip(shots, across, gap=18, edge=20):
    """one beside the other, so many in a row"""
    small = [framed(s) for s in shots]
    rows, h = [small[i:i + across] for i in range(0, len(small), across)], max(s.height for s in small) + gap
    im = ground(max(sum(s.width + gap for s in row) for row in rows) + gap + 2 * edge, len(rows) * h + gap + 2 * edge)
    for i, row in enumerate(rows):
        x = gap + edge
        for s in row:
            im.alpha_composite(s, (x, gap + edge + i * h + (h - gap - s.height) // 2))
            x += s.width + gap
    return im


def named(columns, gap=18, edge=20):
    """columns side by side: the name of each below its screens, both in its color. columns: [(name, color, screens)]"""
    w, h = framed(columns[0][2][0]).size
    rows, letters = max(len(c[2]) for c in columns), ImageFont.truetype(FONT, 38)
    im = ground(len(columns) * (w + gap) + gap + 2 * edge, rows * (h + gap) + 58 + gap + edge)
    for i, (name, color, column) in enumerate(columns):
        x = gap + edge + i * (w + gap)
        for k, s in enumerate(column):
            im.alpha_composite(framed(s, color=color), (x, gap + edge + k * (h + gap)))
        ImageDraw.Draw(im).text((x + w // 2, gap + edge + rows * (h + gap) + 18), name, tuple(int(c) for c in color), letters, "mm")
    return im


def empty(shot):
    """nothing but the title line and the ground below it"""
    return np.asarray(shot.convert("L"))[20:].max() < 70


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("-o", metavar="DIRECTORY", type=Path, default=ROOT / "docs")
    p.add_argument("name", nargs="*", help=" ".join(["hero", *SINGLE, *SCREENS, *STRIPS]))
    args = p.parse_args()
    wanted = args.name or ["hero", *SINGLE, *STRIPS]
    if unknown := set(wanted) - {"hero", *SINGLE, *SCREENS, *STRIPS}:
        p.error("there is no " + ", ".join(sorted(unknown)))
    needed = dict.fromkeys(n for w in wanted for n in (HERO if w == "hero" else STRIPS.get(w, [w])))
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", **ALWAYS}
    missing = {}
    out = args.o / "screens"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(6) as pool:
        t = Path(t)
        card, own, new, few = files(t, pool)
        (t / "stations.txt").write_text(STATIONS)
        (t / "A02OS.ALM").write_bytes(WAKES)
        storage(t / "card.img", 32_000_000_000, card, env)
        storage(t / "own.img", 67_000_000_000, own, env)
        for name, puts in few.items():
            storage(t / f"{name}.img", 8_000_000_000, puts, env)
        storage(t / "small.img", 100_000_000, [], env)  # what a computer has as a drive is kept in memory by the simulator
        shutil.copy(t / "small.img", t / "new.img")
        put(t / "new.img", new, env)
        for img, part in USED.items():
            look_used(t / img, part)
        if not {"system", "opens", *ABROAD}.isdisjoint(needed):
            (t / "texts").write_bytes(mklang.small_image({"NOCLANG BIN": mklang.make(mklang.Texts())[0], "NOCLETTRART": (ROOT / "os/art/letters.art").read_bytes()}))
            (t / "foreign").write_bytes(struct.pack("<4I", *kept.pack({"vol": 12, "look": kept.LEVELS - 1, "language": image.LANGUAGES.index(FOREIGN)}, kept.NEWEST)))
            BESIDE.update(dict.fromkeys(ABROAD, {"SYSTEM": str(t / "texts"), "KEPT": str(t / "foreign")}))
            BESIDE["system"] = BESIDE["opens"] = {"SYSTEM": str(t / "texts")}  # the row Language has Greek and Cyrillic letters

        def shoot(name):
            if name == "installing":
                return installing("write", .45)
            mine, ppm = t / name, t / f"{name}.ppm"
            mine.mkdir()
            small = name in FEW or name in STRIPS["cable"]
            for there, what in {"card.img": "small.img" if small else "card.img", "own.img": f"{name}.img" if name in FEW else "small.img" if small else "own.img"}.items():
                subprocess.run(["cp", "--sparse=always", t / what, mine / there], check=True)
            if name in STRIPS["fm"]:
                put(mine / "card.img", [(t / "stations.txt", "/Radio.txt")], env)
            if name in ALARMED:
                put(mine / "own.img", [(t / "A02OS.ALM", "/A02OS.ALM")], env)
            if name in STRIPS["memos"] + STRIPS["speaking"]:
                for when, (memo, _, marks) in RECORDED.items():
                    some = [(t / f"{memo}.wav", f"/REC/{memo}.WAV")] + ([(t / f"{memo}.mrk", f"/REC/{memo}.MRK")] if marks else [])
                    put(mine / "card.img", some, {**env, "CLOCK": when})
            r = subprocess.run([SIM, mine / "card.img", f"wait:{EARLY.get(name, 3500)},{SCREENS[name].replace('{new}', str(t / 'new.img'))}until:whole,shot:{ppm}"],
                               env={**env, "BUILTIN": str(mine / "own.img"), **({"CARDS": "none"} if name in FEW else {}), **BESIDE.get(name, {})}, capture_output=True, text=True)
            shutil.rmtree(mine)
            if not ppm.exists():
                missing[name] = (r.stdout + r.stderr).strip()[-300:]
                return None
            shot = Image.open(ppm).convert("RGB")
            if empty(shot):
                missing[name] = "nothing to see"
                return None
            return shot.rotate(90, expand=True) if name in SIDEWAYS else shot

        shots = {n: s for n, s in zip(needed, pool.map(shoot, needed)) if s}
    done = {}
    for name in wanted:
        some = [shots[n] for n in STRIPS.get(name, [name]) if n in shots]
        if name == "hero":
            done[args.o / "hero.png"] = named([(below, COLORS[0][1], [shots[n]]) for n, below in HERO.items() if n in shots])
        elif name == "themes":
            done[out / "themes.png"] = named([(*COLORS[n], [s for s in (shots[name], startup(n)) if s]) for n, name in enumerate(THEMES, 1) if name in shots])
        elif some:
            done[out / f"{name}.png"] = strip(some, ACROSS.get(name, len(some))) if name in STRIPS else framed(some[0], 3, 14)
    for path, im in done.items():
        im.save(path, optimize=True)
    print(f"{len(done)} pictures in {args.o}")
    if missing:
        sys.exit("left out:\n" + "\n".join(f"  {n}: {why}" for n, why in missing.items()))


if __name__ == "__main__":
    main()
