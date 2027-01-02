#!/usr/bin/env python3
"""Every way through the menus is short and does what one expects: where songs are found and how many presses away the search is, what the
player does with the headphones of the day before, and what each button does.
ways_test.py. ONLY=text: just the tests with that in their name, JOBS=N: so many at a time"""
import re

from cards import D, card, every, own, read, run, sh, song
from memos_test import wav
from rows import APP, ENTRY, IN_SONG, ROW, SEL
from wakes import alm, chip, wake

NEXT, DOWN, UP, BACK, OPEN = "next,wait:120,", "down,wait:120,", "m,wait:120,", "back,wait:300,", "play,wait:600,"
MORE = NEXT * 3 + OPEN + "expect:screen=11,"


def go(where, steps, **env):
    """where: a card, or, as a pair with None, a built-in storage that can be written"""
    if isinstance(where, tuple):
        where, env = "none", {"BUILTIN": where[1], "BUILTIN_WRITE": 0, **env}
    return run(where, "wait:3500," + steps.strip(","), **env)


def film(path):
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=20:s=128x160:r=12", "-f", "lavfi", "-i", "sine=d=20:r=22050", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-c:a", "pcm_s16le", path)
    return path.read_bytes()


def photo(path):
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240", "-frames:v", "1", path)
    return path.read_bytes()


def tile(name):
    return MORE + NEXT * ENTRY[name] + OPEN


def shows(*names, more=0):
    """these entries are on show, and so many out of sight"""
    return f"expect:nent={len(names) + more}," + "".join(f"expect:text={n}$," for n in names)


# ---------- what is found where ----------

FILMS = ["Videos/4 Phone.mp4", "DCIM/Camera/VID_2019.mp4", "Movies/Holiday.MOV", "Pictures/Clip.m4v", "Android/media/x.mp4", "Top.mp4", "Holiday/Beach.mp4", "Mixtapes/Film.mp4", "Music/Clips/Concert.mp4"]
OTHERS = ["Mixtapes/Eins.mp3", "Mixtapes/Zwei.m4a", "music/Queen/Song.mp3", "Android/x/ping.mp3", "Books/Audio.mp3", "Photos/Voice.wav", "Books/Letters.txt", "Android/readme.txt", "LOST.DIR/1.txt",
          "Notes/List.txt", "DCIM/.thumbnails/1.jpg", "DCIM/Camera/a.jpg", "Pictures/b.jpg", "Android/media/c.jpg", "Style/boot.bmp"]


def phone(place):
    """The card of a phone: films are no music, except where music lies; its own folders are in no list; songs beside Music are found"""
    files = {"/" + f: song(1) if f.endswith("mp3") else b"x" for f in FILMS + OTHERS}
    where = card(D / "card.img", files) if place == "card" else (None, own(D / "own.img", files))
    go(where, "play,wait:2500,expect:screen=1," + shows("Clips", "Mixtapes", "Queen") + NEXT + OPEN + shows("Eins", "Zwei"))
    go(where, tile("photos") + shows("DCIM", "Pictures") + BACK + NEXT + OPEN + "".join(f"until:text={n}$," + DOWN for n in ("DCIM", "Holiday", "Mixtapes", "Movies", "Pictures", "4 Phone", "Top", "DCIM"))
       + BACK + NEXT + OPEN + "until:text=Notes$,wait:900,expect:text=1 book$," + DOWN + "until:text=Letters$,wait:900,forget," + DOWN + "until:text=Notes$,")  # one after the other
    out = go(where, tile("library") + "until:done," + DOWN * 2 + OPEN + "until:done,wait:600,", LISTS=1)
    assert re.findall(r"ROW 3\t([^\t]+)", out) == ["1", "1", "Concert", "Zwei"], out[-600:]  # Eins and Song have a title of their own
    go(where, tile("files") + OPEN + UP * 2 + "expect:text=Top.mp4$," + OPEN + "wait:900,expect:screen=12,expect:text=Can't play this$,expect:text=Make it ready on$,")


# ---------- the headphones of the last time ----------

SONG = "play,wait:600,play,wait:600,play,wait:900,expect:screen=100,"  # from Home, with Music highlighted
HOME = "back,wait:200," * 3 + "expect:screen=0,"
BT = "expect:screen=0,expect:sel=2,prev,wait:120,play,wait:400,expect:screen=2,"  # from Home, with the wide tile highlighted
EVENING = "next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200," + SONG + "expect:headphones,"  # connected, and a song plays


def night(then="", wait=4000):
    """switched off, and on again on the next day, where first this happens"""
    return f"power,wait:700,play,wait:6000,off:50000,{then}wait:{wait},"


LEFT = night("btaway:1,")  # they are out of reach on the next day
CONTINUE = "expect:screen=0,expect:sel=2,expect:quiet,play,wait:600,"
ASKS = "expect:screen=7,expect:quiet,"
SPEAKER = DOWN + "play,wait:900,expect:screen=100,expect:speaker,expect:away=0,"
OFF = night() + "expect:bt=0,expect:text=Bluetooth$,"
LONG = "wait:700000,expect:dark,expect:quiet,"  # longer than they are looked for
LIGHT = "voldn,volup,wait:3000,"
THERE = "expect:bt=5,expect:away=0,expect:with=WH,"

HEADPHONES = {
    "they connect by themselves": EVENING + night("", 3000) + "expect:text=Waiting$,until:bt=5," + CONTINUE + "expect:screen=100,expect:headphones",
    "Continue before they are there": EVENING + night("", 3000) + CONTINUE + ASKS + "expect:text=Keep waiting$,wait:4000,expect:screen=100,expect:headphones",
    "twice, in a hurry": EVENING + night("", 3000) + "play,wait:120,play,wait:120,expect:screen=100,expect:quiet,expect:away=1,until:bt=5,wait:700,expect:headphones",
    "back from the question": EVENING + LEFT + CONTINUE + ASKS + "back,wait:300,expect:screen=100,expect:quiet,wait:20000,expect:quiet,play,wait:300," + ASKS + "back,btaway:0,until:bt=5,wait:700,expect:headphones",
    "keep waiting": EVENING + LEFT + "expect:away=3,expect:text=Waiting$," + CONTINUE + ASKS + "play,wait:400,expect:screen=100,expect:quiet,expect:away=1,wait:9000,expect:quiet,btaway:0,until:bt=5,wait:700,expect:headphones",
    "keep waiting, next song": EVENING + LEFT + CONTINUE + "play,wait:400,next,wait:600,expect:screen=100,expect:quiet,btaway:0,until:bt=5,wait:700,expect:headphones",
    "the speaker, and so the next day": EVENING + LEFT + CONTINUE + ASKS + SPEAKER + "wait:9000,expect:speaker," + HOME + OFF,
    "another song asks, too": EVENING + LEFT + UP + SONG.replace("expect:screen=100", "expect:screen=7") + ASKS + SPEAKER,
    "the radio asks, too": EVENING + LEFT + NEXT * 2 + "expect:sel=4,play,wait:2500," + ASKS + DOWN + "play,wait:12000,expect:screen=10,expect:air=3,fwd,wait:1000,expect:speaker",
    "a film asks, too": EVENING + LEFT + NEXT + OPEN + "expect:screen=11," + NEXT * ENTRY["videos"] + OPEN + "play,wait:2500," + ASKS + "btaway:0,until:bt=5,wait:900,expect:screen=12,expect:headphones",
    "given up": EVENING + LEFT + LONG + "expect:away=3,expect:retry=0,voldn,wait:100,expect:text=Bluetooth$," + LIGHT + CONTINUE + ASKS + "expect:text=Reconnect$,btaway:0,play,until:bt=5,wait:700,expect:headphones",
    "given up, then the speaker": EVENING + LEFT + LONG + LIGHT + CONTINUE + ASKS + SPEAKER,
    "given up, and the next day": EVENING + LEFT + LONG + LIGHT + night("btaway:0,", 6500) + THERE,
    "given up while a song waits": EVENING + LEFT + CONTINUE + "play,wait:400," + LONG.replace("expect:dark,", "") + ASKS,
    "they were switched off first": EVENING + "play,wait:300," + HOME + "btaway:1,wait:3000," + night("btaway:0,", 6500) + THERE,
    "they were switched off long before": EVENING + "play,wait:300," + HOME + "btaway:1," + LONG + "expect:retry=0," + LIGHT + night("btaway:0,", 6500) + THERE,
    "lost while it paused, and played long after": EVENING + "play,wait:300," + HOME + "btaway:1," + LONG + LIGHT + "expect:away=1," + DOWN + "play,wait:300,expect:screen=100,play,wait:300," + ASKS,
    "disconnected by hand": EVENING + HOME + "next,play,wait:400,expect:sel=1,next,wait:300,expect:screen=3,play,wait:900,expect:bt=2,expect:quiet,expect:text=Connect$,back,wait:300,play,wait:300,expect:text=Connect$,expect:notext=No answer,back,wait:300," + OFF,
    "switched off by hand": EVENING + HOME + "next,play,wait:400,m,wait:200,play,wait:600,expect:bt=0,back,wait:300," + OFF,
    "forgotten": EVENING + HOME + "next,play,wait:400,next,wait:300,expect:screen=3,down,wait:200,play,wait:300,expect:text=Remove it$,down,wait:200,play,wait:900,expect:screen=2,back,wait:300," + OFF,
    "never used": SONG + "expect:speaker," + OFF,
    "switched on for nothing": "btblank,btaway:1,next,play,wait:14000,expect:bt=2,expect:devices=0,back,wait:300," + OFF,
    "in the wire": EVENING + night("btaway:1,ladder:700,") + CONTINUE + "wait:900,expect:screen=100,expect:wired,expect:away=0," + OFF,
    "looked around in vain": EVENING + LEFT + BT + "expect:retry=1," + DOWN + "expect:sel=2,play,wait:2500,expect:bt=3,back,wait:400,expect:screen=0,expect:retry=1,btaway:0,until:bt=5,expect:with=WH",
    "chosen by hand": EVENING + LEFT + BT + "expect:sel=1,play,wait:7000,expect:bt=2,expect:retry=0,expect:text=Is it switched on?$,btaway:0,play,wait:3500,expect:bt=5,back,wait:300,expect:with=WH",
    "the module has forgotten them": EVENING + night("btblank,") + "expect:devices=0,expect:retry=0,expect:text=Waiting$,expect:text=Bluetooth$," + CONTINUE + ASKS + SPEAKER,
    "after a fault": EVENING + "reset,wait:6500," + THERE + CONTINUE + "expect:headphones",
    "the alarm rings all the same": EVENING + night("btaway:1,", 63000) + "expect:rings=1,expect:amp=1,expect:away=3",
    "the alarm with a song": EVENING + night("btaway:1,", 63000) + "expect:rings=1,expect:speaker,ladder:560,wait:1300,ladder:837,wait:4000,expect:rings=0,expect:quiet,expect:away=3",
    "all settings as new": EVENING + HOME + NEXT * 5 + OPEN + DOWN * ROW["reset"] + OPEN + DOWN + OPEN + BACK * 2 + night("", 6500) + THERE,
    "no module at all": EVENING + night("btmute:1,", 9000) + "expect:bt=6,expect:text=No answer$," + CONTINUE + ASKS + SPEAKER,
}


def headphones(name, place="card"):
    """Whoever listened with Bluetooth headphones does so on the next day without doing anything, and never from the speaker unasked"""
    files = {f"/Music/Night/{i}.mp3": song(i, 400) for i in (1, 2)}
    if "film" in name:
        files["/Videos/Film.avi"] = film(D / "film.avi")
    if "alarm with" in name:
        files["/A02OS.ALM"] = alm(wake("7:00", song=1), songs=[(("" if place == "card" else "1:") + "/Music/Night", "1.mp3")])
    where = card(D / "card.img", files) if place == "card" else own(D / "own.img", files)
    more = {"CLOCK": "2026-12-29 22:00:00" + chip("2026-12-30 07:00", 0)} if "alarm" in name else {}
    if place == "card":
        go(where, HEADPHONES[name], BTPAIRED=1, **more)
    else:  # nothing can be saved but in the registers of the clock
        go("none", HEADPHONES[name], BTPAIRED=1, BUILTIN=where)


def the_last_of_two():
    """only those used last are looked for, not the others that the player knows"""
    where = card(D / "card.img", {"/Music/Night/1.mp3": song(1, 400)})
    go(where, "next,play,wait:1500,expect:sel=1,down,wait:200,play,wait:4000,expect:bt=5,back,wait:300," + night("", 6500) + "expect:bt=5,expect:with=JBL," + night("btaway:1,")
       + "next,play,wait:400,expect:screen=2,expect:sel=2,back,wait:300," + night("btaway:0,", 6500) + "expect:bt=5,expect:with=JBL", BTPAIRED=2)


# ---------- Play held ----------

HOLD, LONGER = "playflag:900,wait:1500,", "playflag:2400,wait:2600,"
OFF_HINT = "expect:text=Hold \ue001 to switch off$,"
NO_HINT = OFF_HINT.replace("text", "notext")
NOW, SETTINGS = "expect:screen=100,", NEXT * 5 + OPEN + "expect:screen=6,"
AWAY = SONG + HOME  # a song plays, Home is on show, Music highlighted
RADIO = "ladder:700," + NEXT * 4 + OPEN + "expect:screen=10,wait:12000,expect:air=3,"
AGAIN = "power,wait:700,play,wait:6000,off:60,wait:4000,expect:screen=0,expect:sel=2,"  # Home, with a song to continue
PLAYS = "wait:300,expect:speaker,"

HELD = {
    "Home": AWAY + NEXT * 3 + HOLD + NOW + PLAYS + BACK + "expect:screen=0,expect:sel=3",
    "a list": SONG + BACK * 2 + "expect:screen=1," + HOLD + NOW + BACK + "expect:screen=1",
    "settings": AWAY + SETTINGS + NEXT + OPEN + DOWN * 2 + "expect:sel=2," + HOLD + NOW + PLAYS + BACK + "expect:screen=6,expect:sel=2,expect:text=Screen$",
    "the Bluetooth page": AWAY + NEXT + OPEN + "expect:screen=2,wait:1000," + HOLD + NOW + BACK + "expect:screen=2",
    "a paused song": SONG + "play,wait:300,expect:quiet," + BACK + HOLD + NOW + "expect:quiet",
    "the options of the song": SONG + "m,wait:300,expect:screen=8," + DOWN * 2 + HOLD + NOW + PLAYS + BACK + "expect:screen=1",
    "the equalizer, from there": SONG + "m,wait:300,expect:screen=8," + DOWN * IN_SONG["tone"] + "next,wait:600,expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=1",
    "the equalizer, from the settings": AWAY + SETTINGS + OPEN + DOWN * (ROW["tone"]) + "next,wait:600,expect:screen=12," + HOLD + NOW + BACK + "expect:screen=6,expect:text=Equalizer$",
    "a book": AWAY + tile("books") + OPEN + "expect:screen=12,down,wait:300,down,wait:300," + HOLD + NOW + PLAYS + BACK + f"wait:900,expect:app={APP['bookshelf']},expect:text=Tale$,play,wait:900,expect:screen=12,expect:app={APP['books']}",
    "a book, from Files": AWAY + tile("files") + OPEN * 3 + f"wait:900,expect:app={APP['books']}," + HOLD + NOW + PLAYS + BACK + f"wait:900,expect:screen=12,expect:app={APP['files']},expect:text=Tale.txt$",
    "a photo": AWAY + tile("photos") + OPEN * 2 + "wait:1500,expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=1,expect:sel=0,play,wait:900,expect:screen=12",
    "photos beside each other": AWAY + tile("photos") + OPEN + NEXT + "expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=1,expect:sel=0",
    "a photo beside the folders": AWAY + tile("photos") + NEXT + OPEN + "wait:900,expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=1,expect:sel=1",
    "the only photo": AWAY + tile("photos") + "wait:900,expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=11,expect:sel=%d" % SEL["photos"],
    "the clock": AWAY + tile("clock") + "expect:screen=12," + HOLD + NOW + BACK + "expect:screen=11,expect:sel=%d" % SEL["clock"],
    "the library": AWAY + tile("library") + "until:done," + DOWN + OPEN + "expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=12",
    "files": AWAY + tile("files") + OPEN + "expect:screen=12," + HOLD + NOW + BACK + "expect:screen=12",
    "the liquid": AWAY + tile("liquid") + "expect:screen=12," + HOLD + NOW + PLAYS + BACK + "expect:screen=12",
    "a recording in its list": AWAY + tile("recorder") + "wait:900,play,wait:2500,expect:screen=4,back,wait:900,expect:screen=12,expect:text=Memo 1$,expect:quiet," + HOLD + NOW + PLAYS + BACK + "expect:screen=12",
    "the recorder, its card locked": AWAY + tile("recorder") + "wait:900,readonly:2,cardout,wait:1500,cardin,wait:2500,expect:text=Card is locked$," + HOLD + NOW + PLAYS + BACK + "expect:screen=12",
    "with the radio on": RADIO + BACK + "expect:sel=2," + NEXT * 3 + OPEN + "expect:screen=6," + HOLD + "expect:screen=10,expect:air=3,expect:wired," + BACK + "expect:screen=0,expect:sel=2",
    "out of the radio's lists": RADIO + "m,wait:300,expect:screen=12," + DOWN * 4 + OPEN + "expect:text=Region$," + HOLD + "expect:screen=10,expect:air=3,expect:wired",
    "the radio, from a program": RADIO + BACK + NEXT + OPEN + NEXT * ENTRY["clock"] + OPEN + "expect:screen=12," + HOLD + "expect:screen=10,expect:air=3,expect:wired",
    "while the radio is recorded": RADIO + "m,wait:300," + DOWN + OPEN + "wait:3000,expect:screen=10," + BACK + NEXT * 3 + OPEN + "expect:screen=6," + HOLD + "expect:screen=10,expect:air=3,expect:wired,m,wait:300,expect:text=Stop$",
    "the last song": AWAY + AGAIN + NEXT * 3 + OPEN + "expect:screen=6," + HOLD + NOW + PLAYS + BACK + "expect:screen=6",
    "the last song, from a program": AWAY + AGAIN + NEXT + OPEN + NEXT * ENTRY["clock"] + OPEN + HOLD + NOW + PLAYS + BACK + "expect:screen=11",
    "the last song, its card out": AWAY + AGAIN + NEXT + OPEN + NEXT * ENTRY["clock"] + OPEN + "expect:screen=12,cardout,wait:2500," + LONGER + OFF_HINT + "expect:screen=12,expect:quiet",
    "with headphones away": EVENING + LEFT + NEXT * 3 + OPEN + "expect:screen=6," + HOLD + "expect:screen=7,expect:quiet," + BACK + NOW + BACK + "expect:screen=6",
    # where it is a press as any other, and nothing to be left
    "there already": SONG + HOLD + NOW + "expect:quiet," + HOLD + NOW + "expect:speaker",
    "there already, for long": SONG + "playflag:2400,wait:2200," + OFF_HINT + "wait:900," + NOW + "expect:speaker",
    "on the radio, for long": RADIO + LONGER + OFF_HINT + "expect:screen=10,expect:air=3",
    "from Home, for long": AWAY + LONGER + NOW + OFF_HINT + PLAYS,
    "nothing to hear": NEXT * 5 + HOLD + "expect:screen=6,expect:sel=0",
    "nothing to hear, for long": NEXT * 5 + LONGER + OFF_HINT + "expect:screen=0,expect:sel=5,expect:quiet",
    "a question": AWAY + SETTINGS + DOWN * ROW["reset"] + OPEN + "expect:screen=9," + LONGER + OFF_HINT + "expect:screen=9," + HOLD + "expect:screen=6",
    "the choice where to play": EVENING + LEFT + CONTINUE + "expect:screen=7," + LONGER + "expect:screen=7,expect:quiet," + HOLD + NOW + "expect:quiet,expect:away=1",
    "a recording": tile("recorder") + "wait:900,expect:screen=12,play,wait:3000,expect:screen=4," + LONGER + OFF_HINT + "wait:900,expect:screen=4,expect:text=Memo 1$," + HOLD + "expect:screen=4,expect:text=Paused$",
    "the recorder's button": AWAY + tile("recorder") + "wait:900,expect:screen=12," + HOLD + "expect:screen=4,expect:text=Memo 1$,wait:900,back,wait:900,expect:screen=12,expect:quiet," + UP + "wait:300,playflag:1900,wait:2500,expect:screen=4,expect:text=Memo 2$",
    "a film": NEXT * 3 + OPEN + NEXT * ENTRY["videos"] + OPEN + "play,wait:2500,expect:speaker," + HOLD + "expect:screen=12,expect:quiet,play,wait:600," + LONGER + OFF_HINT + "expect:screen=12,expect:speaker",
    "while the card copies": AWAY + tile("files") + OPEN + DOWN + "next,wait:400," + DOWN + OPEN * 3 + "play,wait:1500,expect:text=Copying$," + HOLD + "expect:text=Copying$," + LONGER + OFF_HINT + "wait:900,expect:text=Copying$,until:text=Copied$,"
        + "expect:speaker," + HOLD + "expect:screen=12," + HOLD + NOW + PLAYS,
    "the power menu": AWAY + "power,wait:600,expect:text=Power off$," + LONGER + HOLD + "wait:5000,off:60,wait:4000,expect:screen=0",
    "in the dark": AWAY + "wait:62000,expect:dark," + HOLD + "expect:light,expect:screen=0," + HOLD + NOW + PLAYS,
    "in the dark, there already": SONG + "wait:62000,expect:dark," + LONGER + "expect:light," + OFF_HINT + "expect:speaker",
    "in the dark, nothing sounds": AWAY + AGAIN + "wait:62000,expect:dark," + HOLD + "expect:light,expect:screen=0,expect:quiet",
    "it has switched the player on": AWAY + "power,wait:700,play,wait:6000,off:60,playflag:7000,wait:8000,expect:screen=0,expect:sel=2,expect:quiet," + NO_HINT + "play,wait:900," + NOW,
    "locked": AWAY + "power,wait:600," + DOWN + OPEN + "wait:2500," + LONGER + "expect:text=Hold \ue001 to unlock$,expect:screen=0,expect:speaker",
    "the alarm": AWAY + "wait:20000,expect:rings=1,playflag:3000,wait:7500,expect:rings=0,expect:screen=100,expect:speaker," + NO_HINT[:-1],
    "a short one": AWAY + NEXT * 3 + "playflag:500,wait:900,expect:screen=11",
}


def held(name, place="card"):
    """Play held leads to what sounds, or sounded last, and Back from there to where it was held"""
    files = {f"/Music/Night/{i}.mp3": song(i, 400) for i in (1, 2)}
    files |= {"/Books/Tale.txt": b"Once upon a time there was a player. " * 2000, "/Photos/a.jpg": photo(D / "a.jpg")}
    if name == "a film":
        files["/Videos/Film.avi"] = film(D / "film.avi")
    if name != "the only photo":
        files |= {f"/Photos/Lakes/{n}.jpg": files["/Photos/a.jpg"] for n in "bc"}
    where = card(D / "card.img", files, mb=300) if place == "card" else (None, own(D / "own.img", files))
    go(where, HELD[name], BTPAIRED=1, REDRAW=1, **({"CLOCK": "2026-12-29 06:59:40" + chip("2026-12-29 07:00", 0)} if name == "the alarm" else {}))


# ---------- the bar below the folders ----------

MUSIC = "play,wait:900,expect:screen=1,"
FIND = "expect:text=Find music$,"
PAGE = "expect:screen=12,expect:text=Find music$,expect:text=Artists$,"  # the first one of the Library
NO_BAR = "expect:notext=Find music$,"


def names(n):
    return [f"Folder {i:03}" for i in range(n)]


def folders(n):
    """The buttons go through any number of folders and the bar as they lie on the screen, and never to the gap before the bar"""
    where = card(D / "card.img", {f"/Music/{f}/1.mp3": song(1) for f in names(n)})
    two, bar = 1 + (n > 2), n + (n > 2 and n % 2)
    rows = [[*range(i, min(i + two, n))] for i in range(0, n, two)] + [[bar]]
    s = MUSIC + f"expect:nent={n},"
    for start in rows[0]:
        s += NEXT * start + f"expect:sel={start},"
        row, col = 0, start
        for key, d in ((DOWN, 1), (UP, -1)):  # once around, and back: the bar and a wide tile are below both columns, and lead to the left one
            for _ in rows:
                row = (row + d) % len(rows)
                col = min(col, len(rows[row]) - 1)
                s += key + f"expect:sel={rows[row][col]},"
    order = [i for row in rows for i in row]
    if n > 1:
        s += "".join(NEXT + f"expect:sel={i}," for i in order[1:] + order[:1]) + UP + "".join(f"prev,wait:120,expect:sel={i}," for i in order[-2::-1])
    go(where, s + "prev,wait:300,expect:screen=0", REDRAW=1)
    go(where, MUSIC + UP + f"expect:sel={bar}," + FIND + OPEN + PAGE + BACK + f"expect:screen=1,expect:sel={bar}," + FIND + BACK + "expect:screen=0", REDRAW=1)
    if n == 1:  # beside the only one there is nothing: Next opens it, as in lists
        go(where, MUSIC + NEXT + "wait:600,expect:screen=1,expect:nent=1,expect:text=Folder 000$," + NO_BAR + BACK + DOWN + NEXT + "wait:600," + PAGE + "back,wait:300,prev,wait:300,expect:screen=0")


def many():
    """600 folders are read in pieces: the bar is behind the last of them, and one press away from the first"""
    where = card(D / "card.img", {f"/Music/{f}/1.mp3": song(1) for f in names(600)}, mb=300)
    go(where, "play,wait:6000,expect:screen=1,expect:text=Folder 000$," + UP + "wait:3000," + FIND + "expect:text=Folder 599$," + OPEN + "wait:3000," + PAGE + BACK + "wait:3000," + FIND + DOWN + "wait:3000,expect:sel=0,expect:text=Folder 000$")


BANDS = ["2Pac", "10cc", "311", "Abba", "adele", "Air", "Bach", "Beck", "Björk", "Cake", "Édith Piaf", "Eels", "Elvis", "Feist", "Ghost", "Haim", "Iggy", "Jay", "Kings", "Lamb", "Zaz"]
PLAIN = [n[0].upper().replace("É", "E") for n in BANDS]
FIRST = [i for i, c in enumerate(PLAIN) if not i or c != PLAIN[i - 1]]  # where a letter begins
PREV = "prev,wait:120,"


def band(i):
    return f"expect:sel={i}," + (f"expect:text={BANDS[i]}$," if i < len(BANDS) else "")


LETTERS = {  # what lies below Music, and with how many of these folders in it
    "from letter to letter": ("/Music/ /Music/x.mp3", 21, MUSIC + "expect:nent=22," + "".join(NEXT + band(i) for i in FIRST[1:] + [21]) + NEXT + FIND + NEXT + band(0)
        + PREV + FIND + PREV + band(21) + "".join(PREV + band(i) for i in FIRST[::-1])),
    "one by one, and to where a letter begins": ("/Music/", 21, MUSIC + "".join(DOWN + band(i) for i in range(1, 13)) + PREV + band(10) + DOWN + PREV + band(10) + PREV + band(9) + UP + band(8) + NEXT + band(9)),
    "in and out": ("/Music/", 21, MUSIC + NEXT * 4 + band(6) + DOWN + OPEN + "expect:nent=1,expect:text=1$," + BACK + band(7) + BACK + "expect:screen=0"),
    "the hint, while VOL is held": ("/Music/", 21, MUSIC + "down,wait:300," * 14 + "expect:notext=\ue003 Next letter$," + "down,wait:20," * 20 + "expect:text=\ue003 Next letter$"),
    "the bar": ("/Music/", 21, MUSIC + UP + "expect:sel=21," + FIND + "expect:text=Zaz$," + OPEN + PAGE + BACK + "expect:sel=21," + FIND + DOWN + band(0)),
    "twenty are tiles": ("/Music/", 20, MUSIC + NEXT + "expect:sel=1," + DOWN + "expect:sel=3," + PREV + "expect:sel=2"),
    "photos": ("/Photos/ /Photos/x.jpg", 21, tile("photos") + "expect:nent=22," + NEXT * 3 + band(3) + NEXT + band(6) + OPEN + "wait:900,expect:screen=12," + BACK + "wait:900,expect:screen=1," + band(6)
        + PREV * 5 + "expect:text=Others$," + band(21) + OPEN + "wait:900,expect:screen=12," + BACK + "wait:900,expect:screen=1," + band(21) + PREV + band(20) + BACK + "expect:screen=11"),
    "folders between songs": ("/Music/A/ /Music/A/x.mp3", 21, MUSIC + OPEN + "expect:nent=22," + NEXT + "wait:600,expect:nent=1,expect:text=1$," + BACK + band(0) + PREV + "wait:300,expect:text=A$,expect:nent=1"),
}


def letters(name):
    """More than twenty folders are a list, in which Next and Previous go from letter to letter"""
    (place, *more), n, steps = (LETTERS[name][0].split(), *LETTERS[name][1:])
    end = "a.jpg" if "Photos" in place else "1.mp3"
    one = song(1) if end == "1.mp3" else photo(D / "a.jpg")
    go(card(D / "card.img", dict.fromkeys([f"{place}{b}/{end}" for b in BANDS[:n]] + more, one)), steps, REDRAW=1)


SEARCH = {
    "a song from there, and back": ("/Music/A/1.mp3", MUSIC + UP + OPEN + PAGE + "until:done," + DOWN * 3 + OPEN + "until:done,wait:600," + OPEN + DOWN + OPEN + "wait:900,expect:screen=100,"
        + BACK + "expect:screen=12," + BACK * 4 + "expect:screen=1," + FIND + BACK + "expect:screen=0"),
    "only songs beside the folders": ("/Music/1.mp3", MUSIC + "expect:nent=1,expect:text=All songs$," + UP + FIND + OPEN + PAGE),
    "only recordings": ("/REC/MEMO0001.WAV", MUSIC + "expect:nent=1,expect:text=Memos$," + NO_BAR + UP + "expect:sel=0"),
    "nothing at all": ("/Books/A.txt", MUSIC + "expect:nent=0,expect:text=No music yet$," + NO_BAR),
    "not inside a folder": ("/Music/A/B/1.mp3 /Music/A/C/1.mp3", MUSIC + FIND + OPEN + "expect:text=B$," + UP + "expect:sel=1," + NO_BAR[:-1]),
    "not under Photos": ("/Photos/A/a.jpg /Photos/B/a.jpg", tile("photos") + "expect:nent=2," + UP + "expect:sel=1"),
    "in More it is the first": ("/Music/A/1.mp3", MORE + "expect:text=Find music$,expect:notext=Artists," + OPEN + PAGE + BACK + "expect:screen=11,expect:sel=0"),
    "the card goes": ("/Music/A/1.mp3", MUSIC + UP + OPEN + PAGE + "cardout,wait:3000,expect:screen=1,expect:text=No music yet$," + BACK + "expect:screen=0," + MORE + NEXT * ENTRY["clock"]
        + OPEN + BACK + f"expect:screen=11,expect:sel={SEL['clock']}"),
}


def search(name):
    """What the bar leads to, where it is, and where not"""
    files, steps = SEARCH[name]
    go(card(D / "card.img", {f: song(1) if f.endswith("mp3") else b"x" for f in files.split()}), steps, REDRAW=1)


# ---------- what Next and Previous do with a value ----------

VALUES = {  # what its row says, upwards, and which of these it is at first; of Auto pause the title line says what it means
    "shuffle": (["Off", "On"], 0), "repeat": (["Off", "All", "One"], 0), "guard": (["Unplug: it plays on", "Unplug: it pauses"], 1),
    "limit": (["15", "20", "25", "Off"], 3), "sleep": (["Off", "15 min", "30 min", "60 min"], 0),
    "off": (["15 s", "30 s", "60 s", "No"], 1), "idle": (["10 min", "30 min", "60 min", "No"], 1), "light": ([str(i) for i in range(2, 11)], 5)}


def value(name):
    """Next raises it and Previous lowers it, round and round; but the brightness stops at its ends, and only Play begins anew"""
    words, at = VALUES[name]
    steps = SETTINGS + DOWN * ROW[name]
    for key, d in (NEXT, 1), (PREV, -1), (OPEN, -1 if name == "limit" else 1):
        for _ in range(len(words) + 1):
            at += d
            at = min(max(at, 0), len(words) - 1) if name == "light" and key != OPEN else at % len(words)
            steps += "forget," + key + ("expect:text=" if name == "guard" else "expect:on=") + words[at] + "$,"
    go("none", steps + "wait:2500," + BACK + f"expect:screen=6,expect:text=Settings$,expect:sel={ROW[name].tile}," + BACK + "expect:screen=0", REDRAW=1)


def rows_without():
    """In a row without a value, or with a page of its own, Previous leads back"""
    steps = ""
    for name in "tone", "style", "battery", "own", "card", "copy", "about", "reset", "leave":
        steps += SETTINGS + DOWN * ROW[name] + "forget," + PREV + f"wait:200,expect:screen=6,expect:text=Settings$,expect:sel={ROW[name].tile}," + BACK + "expect:screen=0," + PREV * 5
    go("none", steps)


IN_PROGRAMS = {  # the way to its menu, and there
    "song": ("/Music/A/1.mp3", "play,wait:900," + OPEN * 2 + "m,wait:300,expect:screen=8," + DOWN * IN_SONG["favourite"] + NEXT + "expect:text=Yes$,forget," + NEXT + "expect:text=No$,forget," + PREV
        + "expect:text=Yes$,forget," + PREV + "expect:text=No$," + DOWN + NEXT + "expect:text=1.25x$," + PREV * 2 + "expect:text=0.75x$," + NEXT + "expect:text=1x$," + DOWN + PREV + "expect:screen=100"),
    "book": ("/Books/A.txt", tile("books") + OPEN + "wait:900," + OPEN + "expect:text=Go to$," + DOWN * 4 + NEXT + "expect:text=Large$," + PREV + "expect:text=Medium$," + PREV + "expect:text=Small$," + PREV
        + "expect:text=Large$," + DOWN * 3 + NEXT + "expect:text=8$," + PREV * 2 + "expect:text=6$," + DOWN * 2 + "forget," + PREV + "wait:300,expect:notext=Go to"),
    "film": ("/Videos/A.avi", tile("videos") + OPEN + "wait:900,m,wait:300,expect:text=Turn$," + DOWN + NEXT + "expect:text=8$," + PREV * 2 + "expect:text=6$," + UP + "forget," + PREV + "wait:300,expect:notext=Turn"),
    "photo": ("/Photos/A.jpg", tile("photos") + OPEN + "wait:900,m,wait:300,expect:text=Zoom in$," + DOWN * 3 + PREV + "expect:text=3 s$," + NEXT * 2 + "expect:text=10 s$," + DOWN + PREV + "expect:text=Shuffle$," + NEXT
        + "expect:text=Repeat$," + DOWN + "forget," + PREV + "wait:300,expect:screen=12,expect:notext=Zoom in"),
    "radio": ("/Music/A.mp3", "ladder:700," + NEXT * 4 + "play,wait:4000,expect:screen=10,m,wait:200,expect:screen=12," + DOWN * 3 + "forget," + NEXT + "expect:on=15 min$," + PREV + "expect:on=Off$," + PREV
        + "expect:on=60 min$," + UP + "forget," + PREV + "expect:text=Yes$,forget," + NEXT + "expect:text=No$," + UP + PREV + "expect:screen=10"),
}


def program(name):
    """The same in the menus of programs"""
    path, steps = IN_PROGRAMS[name]
    go(card(D / "card.img", {path: {"mp3": lambda: song(1), "avi": lambda: film(D / "a.avi"), "jpg": lambda: photo(D / "a.jpg"), "txt": lambda: b"One line after the other.\n" * 400}[path[-3:]]()}), steps)


# ---------- what the names of all songs begin with ----------

PIAF = "Édith Piaf - "
PARTS = ["Symphony No. 5 - I. Allegro", "Symphony No. 5 - II. Andante", "Symphony No. 7 - I. Vivace"]
ROWS = {  # the files of a folder, and what their rows say; nothing: the whole names
    "the artist": ([PIAF + "Blue Heart", PIAF + "Broken Letter (Live)", PIAF + "Ocean"], ["Blue Heart", "Broken Letter (Live)", "Ocean"]),
    "a number and the artist": (["01 - " + PIAF + "Ocean", "002 " + PIAF + "Blue Heart", "10 - " + PIAF + "Shadow"], ["Ocean", "Blue Heart", "Shadow"]),
    "the artist, the album and a number": ([PIAF + "Live - 01 - Ocean", PIAF + "Live - 02 - Blue Heart"], ["Ocean", "Blue Heart"]),
    "one title begins like another": ([PIAF + "Blue", PIAF + "Blue Heart"], ["Blue", "Blue Heart"]), "titles with numbers": ([PIAF + "7 Years", PIAF + "99 Red Balloons"], ["7 Years", "99 Red Balloons"]),
    "other letters": (["天地 - 一", "天地 - 乙"], ["一", "乙"]), "a long name": (["x" * 200 + " - Ocean", "x" * 200 + " - Shadow"], ["Ocean", "Shadow"]),
    "not with another one among them": ([PIAF + "Ocean", "Intro"], None), "not if the artist goes on": ([PIAF + "Ocean", "Édith Piaf & Co - Blue"], None), "not of a song alone": ([PIAF + "Ocean"], None),
    "not if only numbers are left": (["Moby - 01", "Moby - 02"], None), "not without a dash": (["The Ocean", "The Shadow"], None),
    # they would all read the same up to the end of the row: from the last word on that they share
    "parts": ([f"Holiday in the sun part {n}" for n in (1, 2, 10)], ["...part 1", "...part 2", "...part 10"]),
    "parts of a book": ([f"The lamp by the old mill - {n}" for n in ("01", "02")], ["...mill - 01", "...mill - 02"]),
    "one goes on where the other ends": (["I want to hold your hand", "I want to hold your hand (live)"], ["...hand", "...hand (live)"]),
    "the last word alone": (["The best of the summer Intro", "The best of the summer Waves"], ["...Intro", "...Waves"]),
    "an artist, and parts": ([PIAF + f"Concert in the old town ({n})" for n in ("early", "late")], ["...(early)", "...(late)"]),
    "not if they differ in sight": (["Holiday at sea 1", "Holiday at sea 2"], None), "the numbers stay if nothing else differs": ([f"0{n} - The lamp by the old mill" for n in (1, 2)], None),
    "behind the author, too": ([PIAF + f"0{n} - Tale" for n in (1, 2, 3)], ["01 - Tale", "02 - Tale", "03 - Tale"]), "and in front of him": ([f"0{n} - {PIAF}Tale" for n in (1, 2)], ["01 - Tale", "02 - Tale"]),
    "also if the end is out of sight": ([f"0{n} - {PIAF}{t}" for n, t in enumerate(PARTS, 1)], [f"0{n} - {t}" for n, t in enumerate(PARTS, 1)]),
    "after many words": ([f"Holiday in the sun 0{n} - One" for n in (1, 2)], ["...01 - One", "...02 - One"]), "numbers twice": ([f"2001 - 0{n} - {t}" for n, t in enumerate(("Ocean", "Shadow"), 1)], ["Ocean", "Shadow"]),
    "not for a number at the end": (["01 - Track 1", "02 - Track 2"], ["Track 1", "Track 2"]),
    "also with others among them": (["01 - Intro", "02 - Chapter", "03 - Chapter", "04 - End"], None)}


def in_front(name):
    """What all songs of a folder have in front, up to a dash, is not in the rows, nor what would hide the only difference between them"""
    files, rows = ROWS[name]
    says = "".join(f"expect:text={row}$," for row in rows or files) + ("wait:10" if "- " in "".join(rows or files) else "expect:notext=- ")
    go(card(D / "card.img", {f"/Music/A/{f}.mp3": song(1) for f in files} | {"/Music/A/B/1.mp3": song(1)}), "play,wait:900," + OPEN + "wait:300,forget," + DOWN + "wait:900," + says, REDRAW=1)


def recorded_twice():
    """Both storages have a first recording: that is no number to be kept"""
    memo = {"/REC/MEMO0001.WAV": song(1)}
    go(card(D / "card.img", memo), "play,wait:900," + OPEN + "expect:nent=2,expect:text=Memo 1$,expect:notext=MEMO", BUILTIN=own(D / "own.img", memo), BUILTIN_WRITE=0, REDRAW=1)


# ---------- nothing to show ----------

COPY = "expect:text=Copy files$,expect:notext=It opens,expect:notext=It shows,"
EMPTY = {  # the files, the way there, and what the empty list says
    "books it cannot open": ("/Books/Tale.pdf", tile("books"), "No books here$,expect:text=It opens TXT and EPUB$,"),
    "in a folder of one's own": ("/Library/Old/Tale.pdf", tile("books"), "No books here$,"),
    "photos of a telephone": ("/DCIM/100APPLE/IMG_1.HEIC", tile("photos"), "No photos here$,expect:text=It shows JPEG,"),
    "videos": ("/Videos/Film.ts /Videos/Film.srt", tile("videos"), "No videos here$,expect:text=It shows AMV,"),
    "songs": ("/Music/A.mid", MUSIC, "No songs here$,expect:text=It plays MP3,"),
    "only a file at the top": ("/Tale.pdf", tile("books"), "No books yet$," + COPY),
    "only hidden ones": ("/Books/.Tale.epub /Books/.a/Tale.epub", tile("books"), "No books yet$," + COPY),
    "nothing": ("/Music/A/1.mp3", tile("books"), "No books yet$," + COPY),
}


def empty(name):
    """An empty list says which files it can open, if there are others"""
    files, way, says = EMPTY[name]
    go(card(D / "card.img", {f: song(1) for f in files.split()}), way + "expect:screen=1,expect:nent=0,expect:text=" + says + "expect:text=Copy files$," + OPEN + "expect:screen=12", REDRAW=1)


def empty_stays():
    """The music goes on to a folder with a text in it. That is no reason for Photos to say something else"""
    c = card(D / "card.img", {"/Music/A/1.mp3": song(1, 6), "/Music/B/2.mp3": song(2), "/Music/B/a.txt": b"x"})
    go(c, "play,wait:900," + OPEN * 2 + "wait:300,expect:screen=100," + HOME + tile("photos") + "expect:text=No photos yet$,wait:7000,forget,power,wait:300,back,wait:600,expect:text=No photos yet$," + COPY + "back,wait:300," * 2
       + "expect:text=2$", REDRAW=1)


# ---------- a player without buttons for the volume ----------

def paused(buttons):
    """There M is louder, and VOL quieter; but while a song is paused M opens its menu, and VOL shows the other picture, as on all others"""
    hint, louder = "expect:%s," % ("notext=\ue004 Menu" if buttons else "text=\ue004 Menu  \ue005 View$"), "" if buttons else "m,wait:200,expect:screen=100,expect:text=%d$,"
    steps = "play,wait:900," + OPEN * 2 + (louder and louder % 13) + "wait:2000,forget,play,wait:300,expect:quiet," + hint + "m,wait:300,expect:screen=8,expect:text=Favorite$," + BACK + "expect:screen=100,"
    if not buttons:
        steps += "down,wait:200,expect:screen=100,expect:notext=12$,play,wait:300,expect:speaker,down,wait:200,expect:text=12$," + louder % 13
    go(card(D / "card.img", {"/Music/A/1.mp3": song(30)}), steps, REDRAW=1, **({} if buttons else {"NOVOL": 1}))


# ---------- the card is pulled out while something of it is open ----------

def pulled(what):
    """It ends and says so, and the light stays on for as long as after a button"""
    files = {"/Books/A/a.txt": b"Once upon a time there was a player. " * 900, "/Photos/A/a.jpg": photo(D / "a.jpg"), "/Music/A/1.mp3": song(30)}
    go(card(D / "card.img", files), tile(what) + OPEN * 2 + "wait:900,expect:screen=12,cardout,until:text=Card removed$,wait:1200,expect:light,wait:20000,expect:light,wait:20000,expect:dark", REDRAW=1)


def comes(what):
    """Without a card there was nothing to show. One is put in: now it looks as if it had been there, and Back leads to where one came from"""
    files = {"/Books/Tale.txt": b"Once upon a time there was a player. " * 900, "/Videos/Film.avi": film(D / "film.avi")}
    there = f"expect:app={APP['bookshelf' if what == 'books' else 'shelf']},expect:text={'Tale' if what == 'books' else 'Film'}$,"
    go(card(D / "card.img", files), "cardout,wait:2500," + tile(what) + "expect:screen=1,expect:nent=0,expect:text=Insert an SD card$,cardin,until:text=Card ready$,wait:2500," + there
       + BACK + "expect:screen=11," + OPEN + "wait:1500," + there, REDRAW=1)


# ---------- a page that comes by itself while a button is down ----------

VOICE = tile("recorder") + "wait:900," + DOWN + NEXT + "expect:text=Change voice$," + OPEN + "wait:900,expect:text=Deep$,"
RECORDER, SONGS = f"expect:screen=12,expect:app={APP['recorder']},", "expect:screen=1,expect:quiet,"
UNDER = {  # Play or Back goes down, and the page comes before it is let go. Play would record there, copy, take the speaker, begin anew
    "the card goes, and the Recorder comes": VOICE + "cardout,playflag:1700,wait:1500," + RECORDER + "wait:1500," + RECORDER + "play,wait:900,expect:screen=4",
    "the card goes, and Back is held on": VOICE + "cardout,ladder:560,wait:1500," + RECORDER + "wait:2500,expect:text=Power off$,ladder:837,wait:900,expect:text=Power off$",
    "the cable goes in": SONG + "pc:in,playflag:1600,wait:1400,expect:text=Just charge$,wait:900,expect:text=Just charge$,expect:speaker,back,wait:600," + NOW + "expect:speaker",
    "headphones are given up": EVENING + LEFT + CONTINUE + "play,wait:400,wait:556500,playflag:1900,wait:1700," + ASKS + "wait:900," + ASKS[:-1],
    "an alarm rings": SONG + "until:clock=06:59,second:59,playflag:1900,wait:1700,expect:rings=1,wait:900,expect:text=First light$,wait:3000,play,wait:900,expect:text=Rings again$",
    "a film is over": tile("videos") + "play,wait:600,expect:app=%d,wait:18700,playflag:1900,wait:1700,expect:app=%d,wait:1500,expect:app=%d" % (APP["videos"], *[APP["shelf"]] * 2),
    "a recording is over": tile("recorder") + "wait:900," + DOWN + "play,wait:5300," + NOW + "playflag:1900,wait:1700," + RECORDER + "expect:quiet,wait:900," + RECORDER + "expect:quiet",
    "the last song is over": "play,wait:600,play,wait:600,play,wait:300," + NOW + "wait:5000,playflag:1900,wait:1700," + SONGS + "wait:900," + SONGS + "play,wait:900," + NOW[:-1],
    "a message is no page": SONG + "battery:745,wait:9000,playflag:1600,wait:1400,expect:text=Battery low$,expect:speaker,wait:900," + NOW + "expect:quiet",
}


def onward(wire, ms=720): return f"ladder:{wire},wait:{ms},ladder:837,wait:200,"  # M and VOL come once more after 450 ms, and then every 90
ON_NEXT, ON_PREV, ON_UP = (onward(wire) for wire in (12, 150, 290))
PAUSED, FILM = SONG + "play,wait:300,expect:quiet,", tile("videos") + "play,wait:5000,play,wait:300,expect:quiet,"
PHOTO = tile("photos") + "wait:900,play,wait:2500,expect:app=%d," % APP["photos"]
UNDER |= {  # a button leads to another page, and is held on there: that was all
    "M, to the menu of the song": PAUSED + ON_UP + "expect:screen=8,expect:on=Shuffle$",
    "Next, out of the question where to play": EVENING + LEFT + CONTINUE + ASKS + ON_NEXT + NOW + "expect:quiet,wait:900,expect:text=0:01$,expect:notext=0:11$,expect:notext=0:21$",
    "Prev, out of the menu of the song": SONG + "wait:14000,play,wait:300,m,wait:300,m,wait:200,expect:on=Delete song$," + ON_PREV + NOW + "expect:secs>12",
    "Prev, out of the power menu": SONG + "wait:14000,power,wait:600,expect:text=Power off$," + ON_PREV + NOW + "expect:secs>12",
    "M, to the menu of the radio": RADIO + "play,wait:300," + ON_UP + "expect:screen=12,expect:on=Find stations$",
    "Prev, out of the menu of the radio": RADIO + "expect:khz=88300,play,wait:300,m,wait:300,expect:screen=12," + ON_PREV + "expect:screen=10,expect:khz=88300",
    "M, to the menu of a film": FILM + onward(290, 500) + DOWN * 3 + "play,wait:300,expect:text=Are you sure?$",  # it began with its first row
    "M, to the menu of a photo": PHOTO + ON_UP + "expect:on=Zoom in$",
    "Prev, out of the menu of a photo": PHOTO + "m,wait:500,expect:on=Zoom in$," + ON_PREV + "m,wait:500,expect:text=1$,expect:on=Zoom in$",
    "VOL, in a list": SONG + "back,wait:300,expect:on=1$,ladder:400,until:on=4$,ladder:837",
}


def under(name):
    """A button that is down while another page comes went down for the one before. Letting it go is no press for the new one, nothing comes of it once more, and
    only what it means after two seconds is the same everywhere"""
    files = {f"/Music/Night/{i}.mp3": song(i, 400) for i in range(1, 9 if "VOL" in name else 3)}
    if "last song" in name:
        files = {"/Music/Night/1.mp3": song(1, 6)}
    elif "photo" in name:
        files = {f"/Photos/{i}.jpg": photo(D / "a.jpg") for i in range(1, 6)}
    elif "film" in name:
        files = {"/Videos/Film.avi": film(D / "film.avi")}
    elif "card" in name or "recording" in name:
        files = {"/REC/MEMO0001.WAV": wav(6)}
    more = {"BTPAIRED": 1} if "headphones" in name or "where to play" in name else {"PC": 1} if "cable" in name else {"CLOCK": "2026-12-29 06:59:40" + chip("2026-12-29 07:00", 0)} if "alarm" in name else {}
    go(card(D / "card.img", files), UNDER[name], BUILTIN=own(D / "own.img", {}), BUILTIN_WRITE=0, REDRAW=1, **more)


# ---------- two buttons at once, and one after the other while nobody looks ----------

def both(vol, play):
    """from when to when each of them is down. They begin a little later than the steps: the next one of these waits for what a button has done"""
    return f"ladder:400:{vol[1] - vol[0]}@{vol[0] + 30},playflag:{play[1] - play[0]}@{play[0] + 30},wait:900,"


ASKED = PAUSED + "m,wait:300,m,wait:200,expect:on=Delete song$,play,wait:900,expect:text=Are you sure?$,expect:on=Keep it$,"
IN_FILES = SONG + HOME + tile("files") + OPEN + DOWN + "expect:text=Tale.txt$," + NEXT + DOWN * 4 + "play,wait:2500,expect:text=Keep it$,"  # the song goes on, so the player has more to do
TWO = {  # what is pressed at the question, and whether it is deleted then. One thumb on the edge between VOL and Play would go down to Delete it, and say yes
    **{f"VOL, and Play {ms} ms later": (ASKED + both((0, 150), (ms, ms + 150)) + "expect:on=Delete it$", 0) for ms in (0, 10, 20, 40, 60, 80)},
    "Play, and VOL 10 ms later": (ASKED + both((10, 160), (0, 150)) + "expect:notext=Deleted$", 0),  # the player may see both at once: then it is either of them
    **{f"Play, and VOL {ms} ms later": (ASKED + both((ms, ms + 150), (0, 150)) + "expect:on=Delete song$", 0) for ms in (20, 40, 60, 80)},
    **{f"VOL goes while its line is drawn, and Play came after {ms} ms": (ASKED + both((0, ms + 30), (ms, ms + 200)) + "expect:on=Delete it$", 0) for ms in (5, 15, 25)},
    **{f"Play is let go after {ms} ms, and then VOL, while a song plays": (IN_FILES + both((ms + 10, ms + 160), (0, ms)) + "expect:notext=Deleted$", 0) for ms in range(100, 130, 6)},
    "Play, and a button from afar before that is let go": (ASKED + "playflag:300,wait:60,down,wait:900,expect:notext=Deleted$", 0),
    "two thumbs: Play on Keep it, and VOL before that is up": (ASKED + both((200, 350), (0, 400)) + "expect:on=Delete song$,wait:900,expect:on=Delete song$", 0),  # it was for the page before
    "two thumbs: VOL, and Play before that is up": (ASKED + both((0, 260), (200, 350)) + "expect:text=Deleted$", 1),
    "VOL, and then Play": (ASKED + both((0, 100), (200, 300)) + "expect:text=Deleted$", 1),
}


def two(name):
    """At a question one press too many cannot be undone"""
    steps, goes = TWO[name]
    c = card(D / "card.img", {**{f"/Music/Night/{i}.mp3": song(i, 400) for i in (1, 2)}, "/Tale.txt": b"Once upon a time"})
    go(c, steps, BUILTIN=own(D / "own.img", {}), BUILTIN_WRITE=0, REDRAW=1)
    there = [read(c, f) is not None for f in ("/Music/Night/1.mp3", "/Music/Night/2.mp3", "/Tale.txt")]
    assert there == [not goes, True, True], there


def gripped(later):
    """Play, and then Back, are held together, as in a pocket. When Play is let go over the menu for switching off, nothing is chosen there. It was one press before
    that, and the song rests; or both went down together, and then it has only said that it is held"""
    c = card(D / "card.img", {f"/Music/Night/{i}.mp3": song(i, 400) for i in (1, 2)})
    go(c, SONG + f"ladder:560:2500@{30 + later},playflag:2500@30,wait:2450,expect:text=Power off$,wait:1500,expect:text=Power off$,back,wait:900,"
       + NOW + f"expect:{'quiet' if later > 150 else 'speaker'}", REDRAW=1)


def back_held():
    """Back is held to switch off, and another thumb comes to M: together they read as Prev. The menu comes all the same, and nobody has pressed Prev"""
    c = card(D / "card.img", {f"/Music/Night/{i}.mp3": song(i, 400) for i in (1, 2)})
    go(c, SONG + "ladder:560,wait:500,ladder:240,wait:300,ladder:560,wait:1000,expect:screen=100,expect:text=1$,wait:500,expect:text=Power off$,ladder:837,wait:500,expect:text=Power off$", REDRAW=1)


TESTS = [(phone, "card"), (phone, "built-in"), (the_last_of_two,)] + [(headphones, n) for n in HEADPHONES]
TESTS += [(folders, n) for n in (1, 2, 3, 4, 5, 6, 7)] + [(many,)] + [(search, n) for n in SEARCH] + [(letters, n) for n in LETTERS]
TESTS += [(in_front, n) for n in ROWS] + [(empty, n) for n in EMPTY] + [(empty_stays,)] + [(recorded_twice,), (paused, 0), (paused, 1)]
TESTS += [(pulled, n) for n in ("books", "photos", "files")] + [(comes, n) for n in ("books", "videos")]
TESTS += [(value, n) for n in VALUES] + [(rows_without,)] + [(program, n) for n in IN_PROGRAMS]
TESTS += [(headphones, n, "registers") for n in ("they connect by themselves", "the speaker, and so the next day", "given up, and the next day", "disconnected by hand", "never used")]
# While the built-in storage is written to, a button may go unseen for as long as it is held here
TESTS += [(under, n) for n in UNDER] + [(two, n) for n in TWO] + [(back_held,)] + [(gripped, later) for later in (50, 300)]
TESTS += [(held, n) for n in HELD] + [(held, n, "built-in") for n in HELD if not re.search("card|record", n)]

if __name__ == "__main__":
    every(TESTS)
