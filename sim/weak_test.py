#!/usr/bin/env python3
"""What somebody has chosen is there at every start, also when the player's own storage takes nothing then, as with a weak battery. Each thing that is
kept: the settings, the alarms, favorites, what plays, the places in recordings, books and films, stations, patterns, how recordings are made, the goal of the
steps, the Library's file. It is set;
then the battery was empty, so that the clock's registers know nothing, and the player starts with a closed storage: without a card, with one, and with one
that comes and goes. Then everything is as it should be again. What was changed meanwhile is there if the registers have room for it, and nothing
has been written anywhere. And a storage that is closed for good: a card takes its place, and what the player knew before counts there, too.
weak_test.py [part of a name]..."""
import subprocess
import sys
from pathlib import Path

import files_test as F
import space_test as S
from files_test import CARD, OWN, Run, check, fill
from rename_test import tones
from space_test import BACK, DOWN, M, NEXT, OPEN, PREV, UP, setting, tile

F.CHECKS.clear()  # only those from here on
F.OURS.clear()  # all that the player keeps is to be looked at, too
SHORT = "Built-in: see Settings$"
HOME = "wait:3500,prev,wait:120,prev,wait:120,expect:sel=0,"  # after a start the song has the light, if one is known
PLAY = "play,wait:300,"
NOW, GOOD = {"SHUT": "1"}, {"SHUT": "-2"}  # closed for now, and for good
OFF = "power,wait:300,play,wait:9000,"  # the last wait never ends
BOOK = b"A page has room for ten lines, and this book has many more.\n\n" * 200


def film(d):
    """20 seconds, small"""
    f = Path(d) / "film.avi"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x80:r=4:d=40", "-f", "lavfi", "-i", "sine=f=220:d=40:r=8000", "-c:v", "mjpeg", "-q:v", "20", "-pix_fmt", "yuvj420p",
                    "-c:a", "pcm_s16le", "-ac", "1", f], check=True)
    return f.read_bytes()


class Kept:
    """All of these from the first tile on Home and back to it. set: how it is chosen; look: that it is there; more: something else of the kind, which can't be
    saved while the storage is closed: what is said then; or if the registers have room for it, new: that it is there after that; seen: what is to be
    seen if it could be saved; reads: what the run has to say; always: variables for each run, the others are only for `set`"""

    def __init__(self, set, look, more="", new="", seen="", reads="", always=None, **env):
        self.set, self.look, self.more, self.new, self.seen, self.reads, self.always, self.env = set, look, more, new, seen or look + new, reads, always or {}, env


def home(steps, backs, tile):
    """..and from there back to Home, which has this tile in the light then, and to the first one"""
    return steps + "wait:300," + "back,wait:300," * backs + f"expect:screen=0,expect:sel={tile}," + NEXT * (7 - tile) * (tile > 0) + "expect:sel=0,"


def in_settings(name, steps): return home(setting(name) + steps, 2, 5)
def in_program(name, steps, more=0): return home(tile(name) + steps, 2 + more, 3)
def at_page(n): return OPEN + "wait:1200," + PLAY * 2 + f"wait:3000,expect:text=Page {n} of ," + BACK * 2  # a book on the shelf: "Go to" tells the page. And back
def once_more(name, steps, more=0): return home(S.MORE + "play,wait:1200," + steps, 2 + more, 3)  # More begins with the one that was open last


SAYS, SAID = f"expect:text={SHORT},", f"expect:notext={SHORT},"
HEART = M + DOWN * S.IN_SONG["favourite"] + "wait:300,"
# Music begins with what played last: that is always One in the folder Harbour, but for a while Talk in the next one, Podcasts. Behind them is the list Evening, which begins with Two
SONG, OTHER, EVENING = ("play,wait:900," + NEXT * n + "play,wait:900,play,wait:900," for n in range(3))
RETURN = home(SONG.replace(",play", "," + PREV + "play", 1), 3, 0)  # to One
GOAL = (NEXT + "wait:600,") * 2
ALARM = "expect:alarm=06:59,expect:armed=1,"
KINDS = {
    "how it records": Kept(in_program("recorder", NEXT + PLAY + "expect:text=Best$,", 1), in_program("recorder", NEXT + "expect:text=Best$,", 1),
                           once_more("recorder", NEXT + PLAY + "expect:text=Small$," + SAYS + "wait:5000,forget," + PLAY * 2 + "expect:text=Best$," + PLAY + "expect:text=Small$," + SAID, 1),
                           seen=in_program("recorder", NEXT + "expect:text=Small$,", 1)),
    "a setting": Kept(in_settings("repeat", PLAY * 2 + "expect:text=One$,"), in_settings("repeat", "expect:text=One$,"), in_settings("tone", PLAY * 3 + "expect:text=Pop$,"), in_settings("tone", "expect:text=Pop$,")),
    "an alarm": Kept(in_program("alarms", PLAY + "wait:1500,", 1) + ALARM, in_program("clock", "expect:text=What time is it?$," + PLAY * 3 + ALARM),  # the clock has only the next one
                     home(S.MORE + NEXT * (S.ENTRY["alarms"] - S.ENTRY["clock"]) + "play,wait:1200,expect:text=7:00$," + PLAY + "wait:1500,expect:text=Off$,expect:armed=0," + SAYS + "wait:5000,forget," + PLAY + "wait:1500," + ALARM + PLAY + "wait:1500," + SAID, 2, 3),
                     seen=in_program("alarms", "expect:text=7:00$,expect:armed=0,"), CLOCK="2026-12-29 19:05:10"),
    "a favorite": Kept(home(SONG + HEART + OPEN + "expect:text=Yes$,", 4, 0), home(SONG + HEART + "expect:text=Yes$,", 4, 0), home(OTHER + HEART + "expect:text=No$," + OPEN + SAYS, 4, 0) + RETURN,
                       seen=home(OTHER + HEART + "expect:text=Yes$,", 4, 0) + RETURN),  # a card that has a list of its own: that one counts
    "what plays": Kept(home(EVENING + "wait:20000,", 3, 0), home(NEXT * 2 + "expect:text=Two$,", 0, 2),
                       new=home(NEXT * 2 + "play,wait:1500,expect:text=0:2," + NEXT + "wait:1500,expect:text=One$,", 1, 2)),
    "a place in a recording": Kept(home(OTHER + "fwd,wait:60," * 12, 3, 0) + RETURN, home(OTHER + "expect:text=From 1:,", 3, 0) + RETURN),
    "a page of a book": Kept(in_program("books", OPEN + "wait:1200," + NEXT * 3 + "wait:2500,", 1), in_program("books", at_page(4)),
                             once_more("books", OPEN + "wait:1200," + NEXT * 2 + "wait:2500," + SAYS + "wait:9000,forget," + NEXT + "wait:2500," + SAID, 1),
                             seen=in_program("books", at_page(7))),
    "a place in a film": Kept(in_program("videos", OPEN + "wait:15000,", 1), in_program("videos", "wait:1500,expect:text=0:1," + OPEN + "wait:900,expect:text=Start over$,", 1)),
    "a station": Kept(home(S.RADIO + M + DOWN * 2 + PLAY + "expect:text=Yes$,", 2, 2), home(S.RADIO + M + "expect:text=Yes$,", 2, 2)),
    "a pattern": Kept(in_program("pulse", NEXT + UP * 4 + NEXT * 2 + "wait:3000,expect:text=Rigel$,"), in_program("pulse", "expect:text=Rigel$,"),
                      once_more("pulse", PREV + "wait:3000," + SAYS + "wait:5000,forget," + PREV + "wait:3000," + SAID),
                      seen=in_program("pulse", "expect:text=Rigel$,expect:text=7$,")),
    "the goal of the steps": Kept(in_program("steps", GOAL + PLAY + UP * 2 + PLAY + "expect:text=9\u202f000$,"), in_program("steps", GOAL + "expect:text=9\u202f000$,"),
                                  new=once_more("steps", GOAL + PLAY + UP + PLAY + "expect:text=9\u202f500$,"), always=S.WALKS),
    "the Library": Kept(home(S.LIBRARY, 2, 3), home(S.LIBRARY, 2, 3), reads=", 0 read"),
}


class Player(Run):
    def __init__(self, d):
        super().__init__(d, "fat32", "own")
        fill(self.v[OWN], {"/Books": None, "/Books/The Sea.txt": BOOK, "/Music": None, "/Music/Harbour": None, "/Music/Podcasts": None, "/Videos": None, "/Videos/Kites.avi": film(d),
                           **tones(60, "/Music/Harbour/One.wav", "/Music/Harbour/Two.wav"), **tones(150, "/Music/Podcasts/Talk.wav"), "/Music/Evening.m3u8": b"Harbour/Two.wav\nHarbour/One.wav\n"})
        fill(self.v[CARD], {"/Books": None, "/Photos": None})
        self.card, self.kept = self.v[CARD], Path(f"{self.d}/kept")

    def on(self, steps, card=False, empty=True, **env):
        """empty: the battery was, before this start"""
        if empty:
            self.kept.unlink(missing_ok=True)
        self.v[CARD] = self.card if card else None
        try:
            self.go(steps + OFF, KEPT=self.kept, **env)
        finally:
            self.v[CARD] = self.card


def one(name):
    def do(d):
        k = KINDS[name]
        r = Player(d)
        r.on("wait:3500," + home(SONG, 3, 0), **k.always)
        r.on(HOME + k.set, **k.always, **k.env)
        was, keep = r.files(), r.keep()
        r.on(HOME + k.look, **k.always)
        assert k.reads in r.out, r.out[-300:]
        r.back(keep)
        for how, card, before in ("no card", 0, ""), ("a card", 1, ""), ("a card comes", 0, f"card:{r.img},wait:3500,expect:stores=3,"), ("a card goes", 1, "cardout,wait:3500,expect:stores=2,"):
            for steps, empty, more, now in (k.look + k.more, 1, NOW, "closed for now"), (k.look + k.new, 0, {}, "and then as it should be"):
                try:
                    r.on(HOME + (before + steps if empty else steps), card, empty, **more, **k.always)
                    assert k.reads in r.out, r.out[-300:]
                    if empty:
                        assert r.files() == was, "something was written"
                except AssertionError as e:
                    raise AssertionError(f"{how}, {now}: {str(e)[-500:]}") from None
            r.back(keep)
        for how, card, steps in ("no card", 0, k.look + k.more), ("a card", 1, k.look + k.more.replace(SAYS, SAID)), ("again", 1, k.seen):
            try:
                r.on(HOME + steps, card, **GOOD, **k.always)
            except AssertionError as e:
                raise AssertionError(f"{how}, closed for good: {str(e)[-500:]}") from None
            assert r.files()[OWN] == was[OWN] and (card or r.files() == was), "closed for good: something was written"
    return do


@check("the defaults")
def defaults(d):
    """The registers know nothing, and the storage can't even be read at this start: then nobody knows better than the defaults, and what is chosen now stays as
    long as that is so. But it does not count more than what is found later. And the card has settings from an earlier version: nobody asks for them then"""
    r = Player(d)
    r.on("wait:3500,expect:sel=0," + in_settings("tone", PLAY + "expect:text=Bass$,"), True, BUILTIN_WRITE="")
    r.on("wait:3500,expect:sel=0," + home(SONG, 3, 0))
    r.on(HOME + KINDS["a setting"].set)
    keep = r.keep()
    new = in_settings("tone", PLAY * 3 + "expect:text=Pop$,")
    for how, card, before in ("no card", 0, ""), ("a card", 1, ""), ("a card comes", 0, f"card:{r.img},wait:3500,expect:stores=1,"), ("a card goes", 1, "cardout,wait:3500,expect:stores=0,"):
        for n, (steps, empty, more) in enumerate((("wait:3500,expect:sel=0," + before + in_settings("repeat", "expect:notext=One$,") + in_settings("tone", "expect:text=Off$,") + new, 1, {"SHUT": "3"}),
                                                  ("wait:3500,expect:sel=0," + in_settings("tone", "expect:text=Pop$,"), 0, {"SHUT": "3"}),
                                                  (HOME + in_settings("repeat", "expect:text=One$,") + in_settings("tone", "expect:text=Off$,"), 0, {}))):
            try:
                r.on(steps, card, empty, **more)
            except AssertionError as e:
                raise AssertionError(f"{how}, start {n + 1}: {str(e)[-500:]}") from None
        r.back(keep)


@check("a card from an earlier version")
def earlier(d):
    """Up to 0.9.0 everything was kept on the card. Then books are read without it, by a version that writes to the player. When the card is back, the book that
    only the card knows opens where it was left, too, and of the other one the player knows more"""
    r = Player(d)
    fill(r.v[OWN], {"/Books/The Wind.txt": BOOK})
    read = lambda n: OPEN + "wait:1200," + NEXT * n + "wait:2500,"
    r.on("wait:3500,expect:sel=0," + in_program("books", read(3) + BACK + "wait:900," + DOWN + read(1), 1), True, BUILTIN_WRITE="")
    r.on("wait:3500,expect:sel=0," + in_program("books", DOWN + "wait:900,expect:notext= left$," + read(5), 1))
    r.on("wait:3500,expect:sel=0," + in_program("books", at_page(6) + UP + at_page(4) + read(1), 1), True)  # the shelf begins with the last one
    for card in True, False:
        r.on("wait:3500,expect:sel=0," + in_program("books", at_page(5) + DOWN + at_page(6)), card)


@check("a card that comes later knows how it records")
def later(d):
    """The clock's registers have no room for that. A version that only reads the player's storage has it on the card alone: started without it, nobody has chosen
    anything yet, and what the card says counts. It is not lost either when something else is changed then"""
    r = Player(d)
    best = in_program("recorder", NEXT + "expect:text=Best$,", 1)
    start, only_reads = "wait:3500,expect:sel=0,", {"BUILTIN_WRITE": ""}
    r.on(start + in_program("recorder", NEXT + PLAY + "expect:text=Best$,", 1), True, **only_reads)
    r.on(start + f"card:{r.img},wait:3500," + best + KINDS["a setting"].set, False, False, **only_reads)
    r.on(start + best, True, False, **only_reads)


@check("a card that comes later, and only the noise filter was chosen before")
def filtered(d):
    """Then this counts more than what the card says, like every choice since the start, although nobody has touched the quality"""
    r = Player(d)
    start, only_reads, on = "wait:3500,expect:sel=0,", {"BUILTIN_WRITE": ""}, NEXT + DOWN * 2 + "expect:text=Noise filter$,expect:text=On$,"
    r.on(start + in_program("recorder", NEXT + PLAY + "expect:text=Best$,", 1), True, **only_reads)
    r.on(start + in_program("recorder", on.replace("expect", PLAY + "expect", 1), 1) + f"card:{r.img},wait:3500," + once_more("recorder", on, 1), False, False, **only_reads)


for name in KINDS:
    check(name)(one(name))
if __name__ == "__main__":
    F.main(sys.argv[1:], "weak.")
