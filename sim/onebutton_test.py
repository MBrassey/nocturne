#!/usr/bin/env python3
"""Somebody presses a button without looking: one and the same again and again, or two in turn, as in a pocket or with children. From every
screen and from every message that comes by itself; nothing may be lost by that. What must never happen: the player restarts, switches itself
off or goes to the original system; a file is less, or another one, on either storage; a recording, a pairing or a station of the radio is
gone; a setting has changed that was not what lay in the light. And Back leads home from wherever it has led.
What may happen all the same is told by name: YES, SHOWN, OTHERWISE, and gone=, moved=, ends= and home= at a starting point.
onebutton_test.py [part of a starting point]...   JOBS processes at a time (4). show: only where it begins, and what is in the light there.
FULL=1: what comes by itself at all of PLACES and not only at SOME; buttons held, slowly and quickly; every two in turn. That takes an hour of
one processor, the short form five minutes. WALKS=play,m-next: only these"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, namedtuple
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

import fat
from cards import D, card, own, song
from memos_test import marks, wav
from rows import ENTRY, IN_SONG, ROW
from wakes import chip

SIM = Path(__file__).resolve().parent / "sim"
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "WATCH": "1"}
OURS = {"A02OS.CFG", "A02OS.CLK", "A02OS.ALM", "A02OS.PIC", "A02OS.PLC", "A02OS.VID", "A02OS.STP", "A02OS.PUL", "A02BOOKS.CFG", "LIBRARY.IDX", ".queue.m3u8", "Favorites.m3u8", "Radio.txt"}  # what the player writes by itself

# ---------- what is on the storages ----------
BOOK = "\n\n".join(["The Sea Road"] + [f"Chapter {i}\n\n" + "The road kept close to the water, and the water kept close to the dark. " * 40 for i in range(1, 6)]).encode()
STATIONS = "* 95.1 ++ KLASSIK\r\n* 101.9 ++++ NIGHT FM\r\n88.3 +++ WAVE 88\r\n91.5 ++ \r\n107.1 ++++ \r\n".encode()


def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)


def prepare(d):
    """the storages, made once"""
    d = D.here.folder = Path(d)
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x160:r=10", "-f", "lavfi", "-i", "sine=330:r=11025", "-t", 40, "-c:v", "mjpeg", "-huffman", "default", "-pix_fmt", "yuvj420p", "-q:v", 8,
           "-c:a", "adpcm_ima_wav", "-ar", 11025, "-ac", 1, d / "film.avi")
    for i in range(3):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=320x400:r=1,hue=h={i * 90}", "-frames:v", 1, d / f"{i}.jpg")
    ffmpeg("-i", d / "0.jpg", "-vf", "scale=96:96", "-pix_fmt", "bgr24", d / "cover.bmp")
    film, photo, cover = (d / "film.avi").read_bytes(), [(d / f"{i}.jpg").read_bytes() for i in range(3)], (d / "cover.bmp").read_bytes()
    songs = {f"/Music/{f}/{n}.mp3": song(i, 60) for i, (f, n) in enumerate([("Amber", "One"), ("Amber", "Two"), ("Amber", "Three"), ("Birch", "Four"), ("Birch", "Five"), ("Coral", "Six")])}
    card(d / "card.img", {**songs, "/Music/Amber/cover.bmp": cover, "/Music/Amber/One.lrc": b"[00:01.00]One\n[00:09.00]Two\n", "/Music/Evening.m3u8": b"Amber/One.mp3\nBirch/Four.mp3\n",
                          "/Music/Dust/notes.txt": b"no song", "/Photos/Lakes/First.jpg": photo[0], "/Photos/Lakes/Noon.jpg": photo[1], "/Photos/Third.jpg": photo[2],
                          "/Videos/Ferry.avi": film, "/Videos/Torn.avi": film[:3000] + bytes(3000), "/Books/The Sea Road.txt": BOOK, "/Books/Winter Letters.txt": BOOK[:9000],
                          "/REC/MEMO0001.WAV": wav(8), "/REC/MEMO0001.MRK": marks(2, 5), "/REC/MEMO0002.WAV": wav(5), "/Papers/plan.zip": bytes(range(256)) * 80, "/Papers/Deep/One more.txt": b"mine"}, mb=64)
    own(d / "own.img", {"/Music/Grove/Seven.mp3": song(7, 60), "/REC/MEMO0003.WAV": wav(6), "/Radio.txt": STATIONS, "/Papers/own.zip": bytes(range(256)) * 60}, mb=72)
    shutil.copy(d / "card.img", d / "card.new.img")
    v = fat.Volume(fat.Sparse(d / "card.new.img"))
    v.add("/Music/New")
    v.add("/Music/New/Eight.mp3", song(8, 60))
    v.settle()
    card(d / "empty.img", {}, mb=40)
    (d / "bare.img").write_bytes(bytes(random_bytes(40 << 20)))
    card(d / "full.img", {"/Music/One.mp3": song(1, 60), "/REC/MEMO0001.WAV": wav(3)}, mb=40)
    v = fat.Volume(fat.Sparse(d / "full.img"))
    v.check()
    v.add("/Large.bin", bytes((v.free * v.size - 230_000) // v.size * v.size))
    v.settle()


def random_bytes(n):
    import random
    return random.Random(1).randbytes(4096) * (n // 4096)


# ---------- where it begins ----------
N, P, D_, U, B = "next,wait:120,", "play,wait:400,", "down,wait:150,", "m,wait:150,", "back,wait:400,"
HOME = "wait:3500,"
MUSIC = HOME + "play,wait:900,"
PLAYS = MUSIC + P + "play,wait:2500,"
MORE = HOME + N * 3 + P
SETTINGS = HOME + N * 5 + P
RADIO = HOME + "ladder:700," + N * 4 + "play,wait:4500,"
STATION_LIST, RADIO_MENU = RADIO + "down,wait:300,", RADIO + "m,wait:300,"
FILM = "wait:1500,"


def program(name, then="wait:600,"):
    return MORE + N * ENTRY[name] + "play," + then


def rows(name, way, key, n, **more):
    """each row of a list, that begins with the first one. What leads up, down or back is the same for all of them: ONWARD"""
    return {f"{name}, row {i + 1}": dict(way=way + key * i, onward=i > 0, **more) for i in range(n)}


PAIRED = {"BTPAIRED": 1}
CLOCK = {"CLOCK": "2026-12-30 22:08:24" + chip("2026-12-31 07:00")}
WALK = {"WALK": 1, **CLOCK}
BT = HOME + "next,play,wait:4000,"
MEMOS = program("recorder", "wait:1300,")
RECORDS = MEMOS + "play,wait:3500,"
VOICE = MEMOS + D_ + "next,wait:300,play,wait:900,"
PART = PLAYS + "m,wait:600," + D_ * IN_SONG["part"] + "play,wait:2500,m,wait:300,play,wait:900,m,wait:300," + D_ + "play,wait:900,"  # from here to there, and "Save this part"
FILES = program("files")
PHOTO = program("photos") + D_ + "play,wait:2500,"  # the only one there
GRID = program("photos") + P + "wait:2000,"
BOOK_OPEN = program("books") + D_ + P + "play,wait:1500,"
ON_CARD, IN_FILES = FILES + "next,wait:300,", FILES + P
ALARM = program("alarms") + "next,wait:400,"  # the one that CLOCK has
TUNES = ALARM + D_ * 2 + P
SONG_IN_FILES = IN_FILES + D_ + P + P + D_ * 2 + "next,wait:300,"
CABLE = {"USB": 1, "PC": 1}
COPY = SETTINGS + D_ * ROW["copy"]
NOTHING = {"card": None, "own": None}

START = {
    "Home": dict(way=HOME),
    **{f"Home, tile {i + 1}": dict(way=HOME + N * i, onward=True) for i in range(1, 7)},
    "Home while music plays": dict(way=PLAYS + B * 3 + "expect:screen=0,"),
    "folders": dict(way=MUSIC), "songs": dict(way=MUSIC + P), "a playlist": dict(way=MUSIC + N * 5 + P), "a folder without songs": dict(way=MUSIC + N * 3 + P),
    "no music yet": dict(way=MUSIC, card="empty", own=None), "nothing at all": dict(way=MUSIC, **NOTHING), "a card that cannot be read": dict(way=MUSIC, card="bare", own=None),
    "a song plays": dict(way=PLAYS), "a song plays, without volume buttons": dict(way=PLAYS, NOVOL=1), "a paused song": dict(way=PLAYS + "play,wait:600,"),
    "a song plays in the dark": dict(way=PLAYS + "wait:33000,expect:dark,"), "a list in the dark": dict(way=PLAYS + B + "wait:33000,expect:dark,"), "Home in the dark": dict(way=HOME + "wait:33000,expect:dark,"),
    **rows("a song's menu", PLAYS + "m,wait:600,", D_, len(IN_SONG)),
    "delete the song?": dict(way=PLAYS + "m,wait:600,m,wait:300,play,wait:500,"),
    "Bluetooth is off": dict(way=BT + U + "expect:sel=0,play,wait:900,"), "Bluetooth searches": dict(way=BT), "Bluetooth, nobody there": dict(way=HOME + "btaway:1,next,play,wait:9000,"),
    "Bluetooth, found": dict(way=BT + "wait:15000,"),
    "Bluetooth is connected": dict(way=BT + "wait:3000,", **PAIRED), **rows("the headphones", BT + "wait:3000,next,wait:300,", D_, 2, **PAIRED),
    "forget them?": dict(way=BT + "wait:3000,next,wait:300,down,wait:200,play,wait:400,", **PAIRED),
    "the radio without an antenna": dict(way=HOME + N * 4 + "play,wait:3000,"), "the radio": dict(way=RADIO), "the radio, without volume buttons": dict(way=RADIO, NOVOL=1),
    "the radio, paused": dict(way=RADIO + P), **rows("the radio's menu", RADIO_MENU, D_, 6), **rows("stations", STATION_LIST, D_, 6), **rows("a station", STATION_LIST + "next,wait:300,", D_, 3),
    **rows("the regions", RADIO_MENU + D_ * 4 + P, D_, 2), "looking for stations": dict(way=STATION_LIST + D_ * 3 + "play,wait:900,"),
    "the radio is recorded": dict(way=RADIO_MENU + D_ + "play,wait:2500,"), "reception": dict(way=RADIO_MENU + U + "play,wait:900,"),
    **{f"More, tile {i + 1}": dict(way=MORE + N * i, onward=i > 0) for i in range(len(ENTRY))},
    "photos": dict(way=program("photos")), "a photo": dict(way=PHOTO), **rows("a photo's menu", PHOTO + "m,wait:400,", D_, 7), "delete the photo?": dict(way=PHOTO + "m,wait:400,m,wait:200,play,wait:500,"),
    "photos beside each other": dict(way=GRID), "photos one after the other": dict(way=GRID + "play,wait:2500," + P),
    "videos": dict(way=program("videos")), "a film": dict(way=program("videos") + "play," + FILM), "a film, without volume buttons": dict(way=program("videos") + "play," + FILM, NOVOL=1),
    "a paused film": dict(way=program("videos") + "play," + FILM + P), **rows("a film's menu", program("videos") + "play," + FILM + "m,wait:400,", D_, 5),
    "delete the film?": dict(way=program("videos") + "play," + FILM + "m,wait:400,m,wait:200,play,wait:500,"), "a torn film": dict(way=program("videos") + D_ + "play," + FILM),
    "books": dict(way=program("books")), "a book": dict(way=BOOK_OPEN), **rows("a book's menu", BOOK_OPEN + P, D_, 8),
    "how far in the book?": dict(way=BOOK_OPEN + P + P), "its chapters": dict(way=BOOK_OPEN + P + D_ + P), "its bookmarks": dict(way=BOOK_OPEN + P + D_ * 2 + P), "delete the book?": dict(way=BOOK_OPEN + P + U + "play,wait:400,"),
    "recordings": dict(way=MEMOS, **CLOCK), **rows("recordings below", MEMOS + D_, D_, 3, **CLOCK), **rows("a recording's menu", MEMOS + D_ + "next,wait:300,", D_, 3, **CLOCK),
    "delete the recording?": dict(way=MEMOS + D_ + "next,wait:300," + D_ * 2 + "play,wait:400,", **CLOCK), "a new name for a recording": dict(way=MEMOS + D_ + "next,wait:300," + D_ + "play,wait:500,", **CLOCK),
    "another voice": dict(way=VOICE, **CLOCK), "another voice, without volume buttons": dict(way=VOICE, NOVOL=1, **CLOCK), "another voice is saved": dict(way=VOICE + "play,wait:150,", **CLOCK),
    "another voice, and no room": dict(way=VOICE + "play,wait:900,", card="full", own=None), "a part of a song": dict(way=PART, **CLOCK), "a part of a song is saved": dict(way=PART + "play,wait:150,", **CLOCK),
    "it records": dict(way=RECORDS, **CLOCK), "it records in the player itself": dict(way=RECORDS, card=None, **CLOCK), "it records, paused": dict(way=RECORDS + "play,wait:700,", **CLOCK),
    "a recording plays": dict(way=MEMOS + D_ + "play,wait:1500,", **CLOCK), "how it is recorded": dict(way=MEMOS + N, **CLOCK), "where to": dict(way=MEMOS + N + D_, **CLOCK), "the noise filter": dict(way=MEMOS + N + D_ * 2, **CLOCK),
    "a clock that is not set": dict(way=program("clock")),
    **{f"the clock, page {i + 1}": dict(way=program("clock") + "next,wait:300," * i, **CLOCK) for i in range(5)},
    "setting the clock": dict(way=program("clock") + P, **CLOCK),
    "the alarms": dict(way=program("alarms"), **CLOCK), "a new alarm": dict(way=program("alarms") + U, **CLOCK), "no alarm yet": dict(way=program("alarms"), CLOCK=CLOCK["CLOCK"][:19]), "alarms, and no time": dict(way=program("alarms")),
    **rows("an alarm", ALARM, D_, 8, **CLOCK), "delete the alarm?": dict(way=ALARM + U + P, **CLOCK), "how loud an alarm is": dict(way=ALARM + D_ * 3 + P, **CLOCK), **rows("the tunes", TUNES, D_, 7, **CLOCK),
    "a song for an alarm": dict(way=TUNES + D_ * 5 + "play,wait:900,", **CLOCK), "a song is tried for an alarm": dict(way=TUNES + D_ * 5 + "play,wait:900," + P + "play,wait:2000,", **CLOCK),
    "the stopwatch runs": dict(way=program("clock") + "next,wait:300," * 2 + "play,wait:2500,", **CLOCK), "the stopwatch was stopped": dict(way=program("clock") + "next,wait:300," * 2 + "play,wait:2500,play,wait:300,", **CLOCK),
    "the timer runs": dict(way=program("clock") + "next,wait:300," * 3 + "play,wait:2500,", **CLOCK), "the timer was stopped": dict(way=program("clock") + "next,wait:300," * 3 + "play,wait:2500,play,wait:300,", **CLOCK),
    "the equalizer": dict(way=program("tone", "wait:1500,")), "the equalizer, a band": dict(way=program("tone", "wait:1500,") + N * 2),
    "the library": dict(way=program("library", "until:done,wait:900,")), "the library, a list": dict(way=program("library", "until:done,wait:900,") + P),
    "the library, looking for something": dict(way=program("library", "until:done,wait:900,") + U + P),
    "files": dict(way=FILES), **rows("the card in Files", ON_CARD, D_, 3), "the built-in storage in Files": dict(way=FILES + D_ + P), **rows("files on the card", IN_FILES, D_, 7),
    **rows("a file's menu", SONG_IN_FILES, D_, 6), "delete the file?": dict(way=SONG_IN_FILES + D_ * 4 + "play,wait:900,"), "a new name": dict(way=SONG_IN_FILES + D_ * 3 + "play,wait:500,"),
    "a new name, among its letters": dict(way=SONG_IN_FILES + D_ * 3 + "play,wait:500,play,wait:300," + D_ * 3), "a new name, done?": dict(way=SONG_IN_FILES + D_ * 3 + "play,wait:500,play,wait:300,down,wait:200," + "prev,wait:200," + D_ * 3),
    "a new folder": dict(way=IN_FILES + U + "play,wait:500,"), "a name that stays": dict(way=IN_FILES + D_ + "next,wait:300," + D_ * 3 + "play,wait:500,"),
    "where to?": dict(way=SONG_IN_FILES + D_ + "play,wait:900,"), "copy it here?": dict(way=SONG_IN_FILES + D_ + "play,wait:900,play,wait:900,"), "move it here?": dict(way=SONG_IN_FILES + D_ * 2 + "play,wait:900,play,wait:900,"), "the card is checked": dict(way=ON_CARD + D_ + "play,wait:900,", WORK=9000), "format it?": dict(way=ON_CARD + D_ * 2 + "play,wait:900,"),
    "Pulse": dict(way=program("pulse")), "Pulse, a shape": dict(way=program("pulse") + U * 2), **rows("the second page of Pulse", program("pulse") + D_, D_, 8), "Pulse, without volume buttons": dict(way=program("pulse"), NOVOL=1),
    "Liquid": dict(way=program("liquid")), "Liquid, without volume buttons": dict(way=program("liquid"), NOVOL=1),
    "Pulse is recorded": dict(way=program("pulse") + D_ * 8 + "next,wait:900,"), "delete the pattern?": dict(way=program("pulse") + U + "next,wait:300," + D_ * 10 + "next,wait:400,"),
    **{f"steps, page {i + 1}": dict(way=program("steps") + "next,wait:300," * i, **WALK) for i in range(3)}, **rows("the choices of Steps", program("steps") + "next,wait:300," * 2, D_, 5, **WALK),
    "a day of steps": dict(way=program("steps") + U * 3, **WALK), "a month of steps": dict(way=program("steps") + U * 3 + "play,wait:300,", **WALK), "the goal in the ring": dict(way=program("steps") + "next,wait:300," * 2 + "play,wait:300,", **WALK),
    **{f"a walk {name}": dict(way=program("steps") + "next,wait:300,walk:110,play,wait:20000," + then, **WALK) for name, then in (("goes on", ""), ("is held", "play,wait:300,"), ("is over", "play,wait:300,m,wait:900,"), ("was the first one: how tall", "play,wait:300,m,wait:900,back,wait:300,"))},
    **{f"Settings, tile {i + 1}": dict(way=SETTINGS + N * i, onward=i > 0) for i in range(max(row.tile for row in ROW.values()) + 1)},
    **{f"the setting {name}": dict(way=SETTINGS + D_ * row, onward=row > 0) for name, row in ROW.items() if name not in ("original", "usb")},  # Play there is a yes: see "the other systems"
    "styles": dict(way=SETTINGS + D_ * ROW["style"] + P), "reset all?": dict(way=SETTINGS + D_ * ROW["reset"] + P),
    "the other systems": dict(way=SETTINGS + D_ * ROW["stay"]),  # a question: its first row is the no, and Play on another one is a yes (system_test.py)
    "USB recovery waits for the cable": dict(way=SETTINGS + D_ * ROW["usb"] + P), "the other systems, with the cable in": dict(way=SETTINGS + D_ * ROW["stay"], **CABLE), "this player": dict(way=SETTINGS + D_ * ROW["about"] + P),
    **rows("the power menu", HOME + "power,wait:500,", D_, 3), "the power menu while it records": dict(way=RECORDS + "power,wait:500,", **CLOCK),
    "locked": dict(way=HOME + "power,wait:500,down,wait:200,play,wait:500,", home=False),
    "the cable goes in": dict(way=HOME + "pc:in,until:text=Just charge$,"), "the cable goes in, charging": dict(way=HOME + "pc:in,until:text=Just charge$,wait:200,down,wait:200,"),
    "the liquid while it charges": dict(way=HOME + "usb:1,wait:11000,expect:screen=12,"),
    "copying songs: no cable": dict(way=COPY + "play,wait:900,"), "copying songs: connected": dict(way=COPY + "play,until:text=Connected$,wait:900,", **CABLE),
    "copying songs: nothing can be written": dict(way=COPY + "play,until:text=Connected$,wait:900,", card=None, locked=True, **CABLE),
    "copying songs: still in use": dict(way=COPY + "play,until:text=Connected$,wait:900,back,until:text=Still in use$,", **CABLE),
}

SLOW = {"WRITE": 6000, "SECTOR": 2000}
VIDEOS_IN_FILES = IN_FILES + U * 2 + "expect:text=Videos$,next,wait:300,"  # the menu of that folder, and of a film in it: the folder itself stays where it is
FILM_IN_FILES = IN_FILES + U * 2 + P + "expect:text=Ferry.avi$,next,wait:300,"
START.update({  # work that somebody has begun before
    "files are copied": dict(way=VIDEOS_IN_FILES + D_ + P + "play,wait:900,play,wait:1500,expect:text=Copying$,", **SLOW), "files are moved": dict(way=FILM_IN_FILES + D_ * 2 + P + D_ + "play,wait:900,play,wait:1500,expect:text=Moving$,", moved=True, **SLOW),
    "a folder of this name is there": dict(way=IN_FILES + D_ + "next,wait:300," + D_ + P + "play,wait:900,play,wait:900,"),
    "files are deleted": dict(way=IN_FILES + D_ + "expect:text=Music$,next,wait:300," + D_ * 4 + "play,wait:900," + D_ + "play,wait:300,expect:text=Deleting$,", gone="/Music/", **SLOW),
    "a card is formatted": dict(way=ON_CARD + D_ * 2 + "play,wait:900," + D_ + "play,wait:300,", gone="/", home=False, **SLOW),  # there is no way out before it is done
    "songs are copied by a computer": dict(way=COPY + "play,until:text=Connected$,pc:card=CARD,until:text=Copying$,", **CABLE, **SLOW),
})
PLACES = {"Home": (HOME, {}), "songs": (MUSIC + P, {}), "a song": (PLAYS, {}), "a paused song": (PLAYS + P, {}), "a song's menu": (PLAYS + "m,wait:600,m,wait:300,", {}), "delete the song?": (PLAYS + "m,wait:600,m,wait:300,play,wait:500,", {}),
          "the radio": (RADIO, {}), "the radio is recorded": (RADIO_MENU + D_ + "play,wait:2500,", {}), "it records": (RECORDS, {}), "recordings": (MEMOS + D_, {}), "a photo": (PHOTO, {}), "a film": (program("videos") + "play," + FILM, {}),
          "a film's menu": (program("videos") + "play," + FILM + "m,wait:400,m,wait:200,", {}), "a book": (BOOK_OPEN, {}), "delete the book?": (BOOK_OPEN + P + D_ * 7 + "play,wait:400,", {}), "the library": (program("library", "until:done,wait:900,"), {}),
          "a file's menu": (SONG_IN_FILES + D_ * 4, {}), "delete the file?": (SONG_IN_FILES + D_ * 4 + "play,wait:900,", {}), "a new name": (SONG_IN_FILES + D_ * 3 + "play,wait:500,play,wait:200,", {}), "format it?": (ON_CARD + D_ * 2 + "play,wait:900,", {}), "files are copied": START["files are copied"]["way"],
          "settings": (SETTINGS + D_ * ROW["reset"], {}), "the other systems": (SETTINGS + D_ * ROW["stay"], {}), "this player": (SETTINGS + D_ * ROW["about"] + P, {}), "the power menu": (HOME + "power,wait:500,", {}), "in the dark": (HOME + "wait:33000,expect:dark,", {})}
SOME = "Home", "a song", "delete the song?", "it records", "the radio is recorded", "files are copied"
SOON = {"CLOCK": "2026-12-30 06:59:15" + chip("2026-12-30 07:00")}
EVENTS = {  # what comes by itself
    "the card is pulled out": ("cardout,wait:200,", {}), "another card is put in": ("cardout,wait:1500,card:OTHER,wait:200,", {}), "the battery is low": ("battery:745,wait:9900,", {}),
    "the alarm rings": ("until:rings=1,until:clock=07:00,", SOON), "the cable goes in": ("pc:in,wait:300,", {}), "a computer wants the storages": ("pc:in,wait:900,pc:show,wait:300,", {}),
    "a computer takes over": ("pc:in,wait:900,pc:go,wait:300,", {})}
for place, way in PLACES.items():
    way, more = way if isinstance(way, tuple) else (way, SLOW)
    for event, (steps, need) in EVENTS.items():
        START[f"{place}: {event}"] = dict(way=way + steps, full=place not in SOME, **more, **need)
        if event == "a computer takes over":  # it does so by itself, unless somebody says no in time
            START[f"{place}: {event}"]["ends"] = "USB RECOVERY"
START["in the dark: the alarm rings"]["CLOCK"] = "2026-12-30 06:58:15" + chip("2026-12-30 07:00")  # or it would be the light of the minute before
START.update({
    "a song on headphones: they are lost": dict(way=BT + "wait:3000," + B * 2 + N * 6 + "play,wait:900,play,wait:400,play,wait:2500,expect:headphones,btaway:1,wait:200,", **PAIRED),
    "a song on headphones: they do not come back": dict(way=BT + "wait:3000," + B * 2 + N * 6 + "play,wait:900,play,wait:400,play,wait:2500,expect:headphones,btaway:1,until:screen=7,", **PAIRED),
    "a song on wired headphones: they are pulled out": dict(way=HOME + "ladder:700,play,wait:900,play,wait:400,play,wait:2500,ladder:837,wait:200,"),
    "the radio: the antenna is pulled out": dict(way=RADIO + "ladder:837,wait:200,"),
    "it records: the card is full": dict(way=RECORDS + "wait:3000,", card="full", own=None), "a new recording, and no room": dict(way=MEMOS, card="full", own=None),
    "the timer rings": dict(way=program("clock") + "next,wait:300," * 3 + D_ * 20 + "play,wait:300," + B * 3 + "until:rings=1,", **CLOCK),
    "the sleep timer ends": dict(way=PLAYS + "m,wait:600,down,wait:200,down,wait:200,play,wait:300," + B + "wait:882000,", full=True),  # a quarter of an hour of music
})


# ---------- who presses what ----------
KEYS = ["next", "prev", "play", "m", "down", "back"]
LADDER = {"next": 40, "prev": 150, "m": 290, "down": 400, "back": 560}  # what the wire of the buttons says while one is down


def walk(name, rest):
    """the steps of it: "play" = four times a second, "play slowly", "play quickly", "play held" = each time for so long that it counts as held, "play-next" = in turn"""
    keys, _, how = name.partition(" ")
    keys = keys.split("-")
    if how == "held":
        return "".join("playflag:2600,wait:3400," if k == "play" else f"ladder:{LADDER[k]},wait:2300,ladder:{rest},wait:700," for k in keys) * 8
    wait, times = {"": (250, 16), "slowly": (2600, 12), "quickly": (60, 40)}[how]
    return "".join(f"{k},wait:{wait}," for k in keys) * times


PAIRS = [f"{a}-{b}" for one, two in combinations(KEYS, 2) for a, b in ((one, two), (two, one))]
ONWARD = ["next", "play", "next-play", "m-play"]
WALKS = ONWARD + ["prev", "m", "down", "back"]
MORE_WALKS = [f"{k} {how}" for k in KEYS for how in ("held", "slowly", "quickly")] + [p for p in PAIRS if p not in WALKS]


def walks(start):
    if os.environ.get("WALKS"):
        return os.environ["WALKS"].split(",")
    return ONWARD if START[start].get("onward") else WALKS + MORE_WALKS if os.environ.get("FULL") else WALKS


# ---------- one of them ----------
Line = namedtuple("Line", "key ms screen sel dark light texts set")
Run = namedtuple("Run", "lines end said code files")


def contents(img):
    try:
        return fat.Volume(fat.opened(img)).files()
    except ValueError:  # in the middle of formatting
        return {}


def said(out):
    """the lines of WATCH=1"""
    for line in out.splitlines():
        if line.startswith("watch\t"):
            _, key, ms, screen, sel, dark, light, texts, how = line.split("\t")
            yield Line(key, int(ms), int(screen), int(sel), dark == "dark", light.split("|"), texts.split("|"), dict(x.split("=") for x in how.split()))


def run(d, start, steps, before=None):
    """before: what is on the storages. One that nobody has written to is not read again."""
    what = {"card": "card", "own": "own", **START[start]}
    rest = 700 if "ladder:700" in what["way"] else 837
    env = {**ENV, **{k: str(v) for k, v in what.items() if k.isupper()}}
    with tempfile.TemporaryDirectory(dir=d) as t:
        img = {name: f"{t}/{what[name]}.img" for name in ("card", "own") if what[name]}
        if img:
            subprocess.run(["cp", "--sparse=always", *(f"{d}/{what[name]}.img" for name in img), t], check=True)
        for i in img.values():
            os.utime(i, (0, 0))
        if "own" in img:
            env["BUILTIN"] = img["own"]
            if not what.get("locked"):
                env["BUILTIN_WRITE"] = "0"
        for name, there in ("OTHER", "empty"), ("CARD", "card.new"):  # another one that is put in; what a computer has made of this one
            if name in what["way"]:
                shutil.copy(f"{d}/{there}.img", f"{t}/{name}")
                what["way"] = what["way"].replace(name, f"{t}/{name}")
        backs = 64 if FILES in what["way"] or MEMOS in what["way"] else 12  # one for each letter, where names are typed
        script = what["way"] + "here," + (walk(steps, rest) + "here," + "back,wait:250," * backs if steps else "wait:10")
        try:
            p = subprocess.run([SIM, img.get("card", "none"), script.strip(",")], capture_output=True, timeout=900, env=env)
            out, code = (p.stdout + b"\n" + p.stderr).decode(errors="replace"), p.returncode
        except subprocess.TimeoutExpired as e:
            out, code = (e.stdout or b"").decode(errors="replace") + "\nit does not end", 1
        end = re.search(r"^(done:|POWER OFF|RESTART|REBOOT STOCK|USB RECOVERY.*)", out, re.M)
        files = {name: contents(i) if os.stat(i).st_mtime else before[name] for name, i in img.items() if what[name] != "bare"} if before else {}
        if before and os.path.exists(f"{t}/OTHER"):
            files["other"] = contents(f"{t}/OTHER")
    lines = list(said(out))
    first = next((i for i, l in enumerate(lines) if l.key == "here"), None)
    return Run(lines[first:] if first is not None else [], end[1] if end else None, out[-1500:], code, files)


def show(d, start):
    r = run(d, start, None)
    if not r.lines:
        return f"{start:44} FAILED {re.sub(r'watch.*', '', r.said)[-300:].strip()}"
    l = r.lines[0]
    return f"{start:44} {l.screen:3} {'dark ' if l.dark else ''}[{'|'.join(l.light)}] {'|'.join(l.texts)}"[:230]


# ---------- what must not happen ----------
SHOWN = {  # a setting: what lies in the light, or stands on the page, when a button changes it
    "backlight": "Brightness", "screen_off": "Screen off", "idle_off": "Auto off", "shuffle": "Shuffle", "repeat": "Repeat", "chime_off": "Chimes",
    "tone": "Equalizer|EQ", "bands": "Equalizer", "limit": "Vol. limit", "speed": "Speed", "theme": "Style", "guard": "Auto pause", "region": "Region", "photos": "Each photo|Order", "record": "Quality|Save to|Noise filter",
    # what the clock's chip has of the alarms. It is told a second after the last button, so this is the title of every page of Alarms
    **{k: r"Alarms|New alarm|In [\d hmin]+|On \w+|Off|Tomorrow|Today|Sound|Alarm sound|Volume|Are you sure\?" for k in ("alarm", "on", "bits")},
    "goal": "Goal", "height": "Height|Your height", "weight": "Weight", "units": "Units|Counting", "lock": "Lock buttons",
    "clock": "Set the time|12 hours|24 hours"}
YES = {"Delete it", "Delete all", "Original system", "USB recovery", "Reset them", "Stop anyway", "Remove it"}  # only VOL leads to it: whoever presses VOL and then Play or Next wants that
OTHERWISE = [  # what a button does there without a row for it: the setting, the button, what lies in the light and what is on show
    ("backlight", "down|ladder:400|play|next", "", r"^$|Ferry|^Battery low$|Keep sleeping|\d:\d\d"),  # VOL in a film, and "Brightness" in its menu: what lies over the pictures is not told
    ("tone|bands", ".*", ".*", r"Bass\|Voices\|Treble|\|Move\|Next$"),  # its page without its title: there is a message in its place
    ("clock", "m|down|ladder:290|ladder:400", "", r"^(\w+day| *(\w+ )?\d+:\d\d( [ap]m)?)\|(.*\|)?(\w+, )?(\w+ )?\d+$"),  # figures or hands, also with a button that is held: the day, or a bell and what rings next; the date
    ("clock|alarm|on|bits", "play|next|prev|m|down|back", "", "Cancel"),  # it is being set, and the next alarm worked out anew
    ("alarm|on|bits", ".*", "", "Any button: later"),  # some minutes more, or that was all for today
    ("units", "play", "", r"Counting is off|\|Start(\||$)"),  # there Play says "Turn on"; and a walk needs the steps to be counted
    ("lock", "ladder:560", "", "Hold .*unlock"),
    ("lock", "play", "Just charge|Copy files", "Computer"),  # "Lock buttons" was chosen when the cable went in: it counts as soon as this page has gone
]


def lit(line):
    return f"[{'dark' if line.dark else '|'.join(line.light)}]"


def judge(start, steps, r, before):
    """what has happened that must not"""
    bad = []
    if r.code or not r.end or not r.lines:
        return ["the simulator stopped: " + re.sub("^watch.*$\n?", "", r.said, flags=re.M)[-300:].strip()]
    over = next((i for i, l in enumerate(r.lines) if i and l.key == "here"), len(r.lines) - 1)
    if set(steps.split("-")) in ({"down", "play"}, {"down", "next"}) and any(l.key in ("play", "next") and YES & set(l.light) for l in r.lines):
        return bad
    here = START[start]
    presses = r.lines[max(1, over - 3):over] + r.lines[over + 1:-1][-2:]
    if r.end != "done:":
        # who presses Play on "Power off" wants that; the menu comes only when Back is held or its tile is chosen
        if not (r.end == "POWER OFF" and any(l.key == "play" and l.light == ["Power off"] for l in presses)) and not r.end.startswith(here.get("ends", "?")):
            bad.append(f"{r.end} after {over - 1} buttons: " + ", ".join(f"{l.key} {lit(l)}" for l in presses))
    elif here.get("home", True) and not any(l.screen == 0 or "Still in use" in l.texts or l.set["lock"] == "1" for l in r.lines[over:]):  # a computer has the storages, and Back asks first; or Back has to be held first
        bad.append(f"Back does not lead home, but to screen {r.lines[-1].screen} {lit(r.lines[-1])} {'|'.join(r.lines[-1].texts)[:80]}")
    named = any(l.key == "play" and l.texts[:1] == ["New name"] for l in r.lines)
    moved = here.get("moved") or named or any(l.key in ("play", "next") and l.light == ["Move here"] for l in r.lines)  # then it has to be somewhere else, and the lists follow it
    for name, was in before.items():
        now = r.files.get(name)
        for path, data in was.items():
            if path[1:] in OURS or (now is not None and now.get(path) == data) or (name == "card" and path.startswith(here.get("gone", "?"))):
                continue
            if moved and any(data in files.values() for files in r.files.values()):
                continue
            if moved and path.endswith(".m3u8") and now and now.get(path, b"").count(b"\n") == data.count(b"\n"):
                continue
            bad.append(f"{path} on the {name} storage is {'not there any more' if now is None or path not in now else 'another one'}")
    stations = [set(re.findall(rb"^(?:\* )?(\d+\.\d) ", files.get("own", {}).get("/Radio.txt", b""), re.M)) for files in (before, r.files)]
    if stations[0] - stations[1]:
        bad.append(f"the station {min(stations[0] - stations[1]).decode()} is gone: " + ", ".join(f"{l.key} {lit(l)}" for l in r.lines if l.light == ["Remove"])[:200])
    new = sum(path.startswith("/REC/") and path.endswith((".WAV", ".MP3")) and path not in before[name] for name, now in r.files.items() for path in now)
    ms, ended = 2500 * (r.lines[0].set["records"] == "1"), []  # the way there has recorded for that long already
    for a, b in zip(r.lines, r.lines[1:]):
        if a.set["records"] == "0":
            ms = 0
        elif b.set["records"] == "1":
            ms += (b.ms - a.ms) * ("Paused" not in b.texts)
        elif ms > 2000:  # with less than a second of sound it is not kept, and the player says so
            ended.append(f"{ms / 1000:.1f} s, ended by {a.key} {lit(a)}")
    if len(ended) > new:
        bad.append(f"{len(ended) - new} of {len(ended)} recordings are lost: " + "; ".join(ended)[:200])
    kinds = Counter()
    for a, b in zip(r.lines, r.lines[1:]):
        for what in a.set:
            old, new, light, page = a.set[what], b.set[what], "|".join(a.light), "|".join(a.texts)
            if what == "units":  # a walk that goes on or pauses is no setting
                old, new = int(old) & 3, int(new) & 3
            if old == new or what in ("vol", "radio", "records", "bt_auto"):  # what sounds now, how loud, and where
                continue
            if what == "speed" and new == "0":  # it belongs to a folder: a song from another one begins as usual
                continue
            if what == "paired":
                if new < old:
                    bad.append(f"a pairing is forgotten: {a.key} {lit(a)}")
            elif a.dark or not (re.search(rf"(^|\|)({SHOWN[what]})(\||$)", light + "|" + a.texts[0])
                                or any(re.fullmatch(o, what) and re.fullmatch(k, a.key) and re.fullmatch(l, light) and re.search(p, page) for o, k, l, p in OTHERWISE)):
                kinds[what, a.key] += 1
                if kinds[what, a.key] == 1:
                    bad.append(f"{what} from {old} to {new}: {a.key} {lit(a)} on screen {a.screen}, {page[:60]}")
    return bad


def one(d, start, before):
    """all walks from there, and how long that has kept a processor busy"""
    got, was, began = [], {name: before.get(START[start].get(name, name)) for name in ("card", "own")}, sum(os.times()[:4])
    for steps in walks(start):
        r = run(d, start, steps, was)
        got += [(steps, x) for x in judge(start, steps, r, {name: was.get(name, {}) for name in r.files})]
    return start, got, sum(os.times()[:4]) - began


if __name__ == "__main__":
    asked = sys.argv[1:]
    only = [a for a in asked if a != "show"]
    begins = [s for s in START if any(o in s for o in only) or not only and (os.environ.get("FULL") or not START[s].get("full"))]
    with tempfile.TemporaryDirectory() as d, ProcessPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        prepare(d)
        if "show" in asked:
            for line in pool.map(show, [d] * len(begins), begins):
                print(line, flush=True)
            sys.exit()
        before = {name: contents(f"{d}/{name}.img") for name in ("card", "own", "empty", "full")}
        failed = took = 0
        for start, got, secs in pool.map(one, [d] * len(begins), begins, [before] * len(begins)):
            failed += bool(got)
            took += secs
            print(f"{'FAIL' if got else 'ok  '} {start}", flush=True)
            for steps, x in got:
                print(f"       {steps}: {x}", flush=True)
        print(f"{sum(len(walks(s)) for s in begins)} walks from {len(begins)} places in {took:.0f} s of one processor")
        sys.exit(failed > 0)
