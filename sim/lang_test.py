#!/usr/bin/env python3
"""The languages. Opens every screen in each: no text is too wide for its place, drawn over another one or over the edge, and every
translation is found. No word is shown that is neither in the lists of lang/ nor a name (NAMES). In English this shows all texts there are, but
for those in UNSEEN.

  lang_test.py [CODE...]      those of ONE_EACH, and all dates in every language; or these
  lang_test.py all            all of them; then it also looks for places that a longer text would need, but that are not drawn anew
  lang_test.py --part=1/2     one half of all that, or 2/2: the other one
  lang_test.py --rooms        writes lang/rooms.txt, the narrowest place of each text, for tools/mklang.py
  PICTURES=FOLDER             pictures of the most important screens in each language
  THEME=N                     in another colour: 0 (Teal) to 8 (Grey)
  ORIGINAL=                   the player's own firmware: Chinese and Korean letters are only in its font
  JOBS=N                      simulators at a time (4)"""
import datetime, functools, io, os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image
from rows import ENTRY, IN_SONG, ROW
from tagged import id3v2
from wakes import BEEPS, BELLS, EVERY, NOCTURNE, RISING, WEEKDAYS, alm, chip, moment, wake

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import days, fat, files_test, image, kept, mklang, mkupdate, ourletters, pulses, test_book  # noqa: E402

SIM, PATIENCE = HERE / "sim", 1800  # seconds for one way: a busy computer needs more than the ten or so
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ONE_EACH = "de ru el fr fi vi he ar th ja zh ko".split()  # those with the longest texts and words, and one for each kind of letters
ALL = "all" in sys.argv[1:]
# Shown only when something is broken in a way that cannot be brought about here: they stand where this other one stands
UNSEEN = {"Too long": "Card full", "It stopped halfway": "Nothing can be saved there",
          "Can't show this file": "Can't open: try again", "All photos": "All songs", "All videos": "All songs", "All books": "All songs", "Very weak": "Weak",
          "It is gone": "It is already here", "The card is no longer there": "It is already here", "It is full": "Nothing copied", "Nothing deleted": "Nothing copied", "Marks not saved": "Still finding songs", "Restart the player": "The player restarts",
          "Bad contact": "Slow to write", "Begin a new one": "Delete something",
          "Too many": "Card full", "recordings": "Card full", "Delete old ones": "Delete something", "Can't set a mark": "Too short, not kept", "It does not answer. Try it in a computer": "A computer may help: Settings, Storage, Copy files", "Take the card out and put it in again": "Songs may take a moment to start",
          "It saves nothing new. Copy your files to another card": "It loses your files. Use another card",
          "_ TB": "_ GB", "Now playing": "Choose a song", "Too many to show": "Still finding songs",
          "Page _": "Page _ of _", "Almost done": "Unplug now", "Headphones": "Bluetooth device", "The last _ s is lost": "The last _ s are lost"}

# ---------- ways through the player ----------
PLAY, BACK, NEXT, PREV, DOWN, UP = "play,wait:250,", "back,wait:250,", "next,wait:120,", "prev,wait:120,", "down,wait:120,", "m,wait:120,"
START = "wait:3500,"
MORE, RADIO, SETTINGS = NEXT * 3 + PLAY, NEXT * 4 + PLAY, NEXT * 5 + PLAY
SONG = PLAY + PLAY + "play,wait:700,"


def shot(name): return f"shot:{name}.ppm,"
def says(text): return f"until:says={text.split(',')[0]},wait:100,"
BEST = "wait:500,next,wait:300,play,wait:200,back,wait:300,"  # on the Recorder's first page: WAV, which fills a storage four times as fast
def slowly(step, n): return (step + "wait:200,") * n  # so that each row says what it does


# The question about a recording. Its date is a line in there, and in many languages a date has a period in it
DELETE = NEXT + "wait:300," + UP + "wait:300,play," + says("Are you sure?") + "wait:300,"


def setting(name, steps):
    """from the first tile of Settings to a setting, and back there"""
    return DOWN * ROW[name] + steps + BACK * (1 if ROW[name].behind is None else 2) + PREV * ROW[name].tile


def each(tile):
    return NEXT * tile + PLAY + "wait:200,"


VALUES = {"shuffle": 2, "repeat": 3, "sleep": 4, "tone": 12, "limit": 4, "light": 4, "off": 4, "charge": 2, "idle": 4, "guard": 2, "sounds": 2}
ASKS = "copy", "reset"
PROGRAM = {name: START + MORE + NEXT * place + PLAY for name, place in ENTRY.items()}
FOLDERS = [ENTRY[kind] for kind in ("photos", "videos", "books")]  # those with folders of their own, as Music has them
ROWS = [sum(row.tile == t and row.behind is None for row in ROW.values()) for t in range(1 + max(row.tile for row in ROW.values()))]  # in each tile of Settings
HOME, SURE = BACK * 3 + "wait:300,", DOWN + PLAY  # from a song; and the second of two answers: the first one does no harm
VOICE = PROGRAM["recorder"] + "wait:900," + DOWN + "wait:300," + NEXT + "wait:300," + shot("change voice") + PLAY + "wait:900,"  # the newest recording, and another voice for it
KNOWS, FOUND = {"BTPAIRED": "1"}, START + NEXT + "play,wait:4500,"  # it knows these headphones, and has found them
LOCKED = "readonly:2,cardout,wait:2000,cardin,"
ON_AIR, MENU = "ladder:700," + START + RADIO + "wait:4000,", "m,wait:300,"
TODAY, FEET = datetime.date(2026, 12, 30), {"WALK": "1", "CLOCK": "2026-12-30 19:05:10"}  # a motion sensor
WEEKS = lambda steps: [(days.place(d, 0), days.day(d, steps)) for d in (TODAY - datetime.timedelta(i) for i in range(1, 13))]  # nearly two of them
MONTHS = "".join(f"clock:2026-{m:02}-{d:02} {h:02}:30:00,wait:1200," for m, d, h in zip(range(1, 13), range(5, 17), (1, 7, 12, 16, 20, 23, 3, 9, 14, 18, 21, 10)))

THIS_PLAYER, MANY_HOURS = START + SETTINGS + DOWN * ROW["about"] + "wait:200," + PLAY + "wait:1800,", 723480000  # ms: 200 h 58 min
EVERY_DAY = "".join(f"clock:2026-{m:02}-{d} 12:{(m + d) % 2:02}:00,wait:400," for m in range(1, 13) for d in range(20, 27))  # each month with each day of the week. A day never changes without the minute

AT_SEVEN, ONE = {"CLOCK": "2026-12-29 19:05:10"}, PROGRAM["alarms"] + "wait:300," + UP * 2 + NEXT + "wait:300,"  # the list begins at the one that was put off, 8:00; and the second one, 7:00, is open
WALKS = {
    # name: (card, steps, environment)
    "home": ("songs", START + shot("home") + "".join(NEXT + "wait:200," for _ in range(6)) + PREV * 6 + "power,wait:300," + shot("power") + DOWN + "wait:200," + DOWN + "wait:200," + UP + PLAY
             + "wait:300,next,wait:300,wait:2500,power,wait:500,cardout,wait:3500,cardin,wait:3500," + BACK + "playflag:2400,wait:2600", {}),
    "off": ("songs", START + "power,wait:300,play,wait:4000", {}),
    "settings": ("songs", START + SETTINGS + shot("settings") + "".join(each(t) + (shot("sound") if not t else shot("system") if t == 4 else "") + slowly(DOWN, n) + BACK + PREV * t for t, n in enumerate(ROWS))
                 + "".join(setting(n, PLAY * k) for n, k in VALUES.items()), {}),
    "styles": ("songs", START + SETTINGS + DOWN * ROW["style"] + PLAY + shot("styles") + BACK + (PLAY + DOWN + PLAY + BACK + "wait:200,") * 6, {}),
    "languages": ("songs", START + SETTINGS + DOWN * ROW["language"] + "wait:200," + shot("system") + PLAY + shot("languages") + DOWN * 31 + BACK, {}),
    "asks": ("songs", START + SETTINGS + "".join(setting(n, PLAY + shot(n) + BACK) for n in ASKS), {}),
    "reset": ("songs", START + SETTINGS + DOWN * ROW["reset"] + PLAY + DOWN + PLAY + "wait:1000,", {}),
    "other systems": ("songs", START + SETTINGS + DOWN * ROW["leave"] + "wait:200," + PLAY + "wait:200," + shot("other systems") + slowly(DOWN, 2) + shot("usb"), {}),
    "usb": ("songs", START + SETTINGS + DOWN * ROW["usb"] + PLAY + "wait:4000," + shot("plug") + BACK + PLAY + "wait:2000,usb:1,wait:3000", {}),
    "original": ("songs", START + SETTINGS + DOWN * ROW["original"] + "wait:200," + shot("original") + PLAY + "wait:4000", {}),
    "this player": ("songs", THIS_PLAYER + shot("this player") + (DOWN + "wait:900,") * 3 + shot("the processor") + DOWN + "wait:900," + shot("no fault") + "usb:1,wait:1500," + DOWN + "wait:1200," + shot("this player charges"), {"BUILTIN": "own"}),
    "this player, a fault": ("songs", START + PLAY + "err:2," + PLAY + "wait:3000,err:0," + BACK * 2 + THIS_PLAYER[len(START):] + UP + "wait:900," + shot("a fault") + "cardout,wait:2000," + UP * 2 + "wait:900,", {}),
    "this player, for long": ("songs", THIS_PLAYER + UP + "wait:900," + shot("no fault for long"), {"UPTIME": str(MANY_HOURS), "BUILTIN": "own"}),
    "battery": ("songs", START + SETTINGS + DOWN * ROW["battery"] + "battery:830,wait:2300,battery:760,wait:2300,usb:1,wait:2300," + shot("charging") + "battery:830,wait:2300," + shot("charged") + "usb:0,wait:500", {}),
    "a computer": ("songs", START + "usb:1,wait:1500,pc:go," + says("The computer") + shot("computer") + BACK, {"USB": "1", "PC": "1"}),
    "song": ("songs", START + SONG + shot("playing") + "wait:1000,play,wait:300,play,wait:300," + UP + "wait:300," + shot("song") + DOWN * 4 + PLAY + "wait:300," + BACK + BACK + BACK + "wait:300,cardout,wait:4000," + PLAY + "wait:300," + BACK + "next,next,wait:200," + PLAY, {}),
    "speed": ("songs", START + SONG + "wait:1000," + MENU + DOWN * IN_SONG["speed"] + shot("speed") + (PLAY + "wait:200,") * 5 + shot("slower") + BACK + "wait:900," + shot("playing slowly"), {}),
    "speed, too much for it": ("heavy", START + SONG + "wait:1000," + MENU + DOWN * IN_SONG["speed"] + PLAY + says("This song: no faster") + shot("no faster"), {"DECODE": "36000", "STRETCH": "5150"}),
    "a part": ("songs", START + SONG + "wait:3000," + MENU + DOWN * IN_SONG["part"] + shot("a part") + PLAY + says("At its end: \ue004") + shot("it begins") + "wait:4000," + MENU + shot("it ends here") + PLAY + "wait:900," + shot("again and again")
               + MENU + shot("no more") + PLAY + "wait:900,", {}),
    "long recordings": ("talks", START + SONG + "fwd,wait:60," * 880 + "wait:2000," + NEXT + "wait:900," + PREV + "wait:600," + shot("goes on"), {}),
    "song's end": ("lists", START + PLAY + shot("lists") + BACK + SONG + "wait:1000," + UP * 2 + "wait:300," + shot("song end") + PLAY + "wait:900," + UP + PLAY + shot("delete song") + DOWN + PLAY + "wait:900," + BACK * 2, {}),
    "song, its card out": ("songs", START + SONG + HOME + "cardout,wait:9000," + NEXT * 2 + PLAY + "wait:300,", {}),
    "few in it": ("few", START + PLAY + "wait:3000," + shot("few songs") + BACK + MORE + "".join(NEXT * i + PLAY + "wait:3000," + shot(f"few {i}") + (NEXT * 2 + "wait:900," if i == ENTRY["videos"] else "") + BACK + PREV * i for i in FOLDERS), {}),
    "favourites, no writing": ("lists", START + SONG + "wait:1000,readonly:1," + MENU + DOWN * IN_SONG["favourite"] + PLAY + "wait:900,", {}),
    "nothing": ("empty", START + PLAY + shot("nothing") + PLAY + BACK + BACK + MORE + "".join(NEXT * i + PLAY + PLAY + shot(f"copy{i}") + BACK + BACK + PREV * i for i in FOLDERS), {}),
    "no card": ("songs", "cardout," + START + PLAY + BACK + MORE + NEXT * ENTRY["recorder"] + PLAY + "wait:300," + BACK * 2 + NEXT * 2 + PLAY + DOWN * ROW["card"] + "wait:300,", {}),
    "bad card": ("junk", START + PLAY + shot("junk") + BACK + SETTINGS + DOWN * ROW["card"], {}),
    "both": ("songs", START + PLAY + shot("folders") + BACK + SETTINGS + DOWN * ROW["own"] + "wait:300,", {"BUILTIN": "own"}),
    "own": ("songs", "cardout," + START + "wait:300," + PLAY, {"BUILTIN": "own"}),
    "hollow": ("hollow", START + PLAY + PLAY + BACK + BACK + MORE + "".join(NEXT * i + PLAY + PLAY + BACK * (1 + (i != ENTRY["videos"])) + PREV * i for i in FOLDERS), {}),  # nothing opens an empty folder of films
    "loose": ("loose", START + PLAY + PLAY + BACK + BACK + MORE + "".join(NEXT * i + (PLAY + "wait:900," + BACK if i == ENTRY["photos"] else PLAY * 2 + BACK * 2 if i == ENTRY["videos"] else PLAY * 3 + BACK * 3) + PREV * i for i in FOLDERS), {}),
    "beside": ("beside", START + PLAY + BACK + MORE + "".join(NEXT * i + PLAY + BACK + PREV * i for i in FOLDERS), {}),
    "bad song": ("bad", START + PLAY + PLAY + PLAY + "wait:4000", {}),
    "headphones": ("songs", FOUND + shot("bluetooth") + slowly(DOWN, 1) + slowly(UP, 2) + PLAY + shot("btoff") + "wait:400," + PLAY + "wait:4500," + NEXT + "wait:300," + shot("device") + slowly(DOWN, 1) + slowly(UP, 1) + PLAY + "wait:1500,"
                   + NEXT + "wait:300," + shot("connect") + PLAY + "wait:4500," + NEXT + "wait:300," + DOWN + PLAY + shot("forget") + SURE + "wait:1500," + shot("forgotten") + "play,wait:9000,", KNOWS),
    "device menu": ("songs", FOUND + NEXT + "btaway:1,wait:3000,wait:60000", KNOWS),
    "nameless": ("songs", FOUND + NEXT + BACK + BACK, {**KNOWS, "BTNAMES": "||"}),
    "music in headphones": ("songs", FOUND + BACK + PREV + SONG + HOME + NEXT + PLAY + "wait:500," + shot("music there") + BACK + PREV + "btaway:1,wait:2500," + NEXT + PLAY + "wait:500," + shot("lost there"), KNOWS),
    "radio in headphones": ("songs", "ladder:700," + FOUND + BACK + NEXT * 3 + "play,wait:4500," + BACK + PREV + PLAY + "wait:500," + shot("radio there") + slowly(UP, 1) + slowly(DOWN, 1), KNOWS),
    "search": ("songs", START + NEXT + "play,wait:2500," + shot("search") + "wait:9000,", {}),
    "no headphones": ("songs", "btaway:1," + START + NEXT + "play,wait:2500,wait:9000," + shot("none") + PLAY + "wait:9000,", {}),
    "new ones fail": ("songs", START + NEXT + "play,wait:6000," + PLAY + "wait:9000,", {"BTFAIL": "1"}),
    "they fail": ("songs", "btaway:1," + START + NEXT + "play,wait:9000,wait:300,", {"BTPAIRED": "1"}),
    "bluetooth is dead": ("songs", START + NEXT + "play,wait:9000,", {"BTDEAD": "1"}),
    "lost": ("songs", START + NEXT + "play,wait:4500," + BACK + PREV + SONG + "wait:1000,btaway:1,wait:4500," + shot("lost") + "play,wait:3500," + shot("waits") + BACK + "wait:600000," + shot("reconnect") + BACK + "wait:300," + shot("signal") + HOME + NEXT * 4 + PLAY + "wait:2500," + shot("play on"), {"BTPAIRED": "1"}),
    "given up": ("songs", START + NEXT + "play,wait:4500," + BACK + "wait:300,btaway:1,wait:90000", {"BTPAIRED": "1"}),
    "radio lost": ("songs", "ladder:700," + START + NEXT + "play,wait:4500," + BACK + NEXT * 3 + "play,wait:4500,btaway:1,wait:600000," + BACK + "wait:300", {"BTPAIRED": "1"}),
    "empty battery": ("songs", START + "battery:650,wait:14000,battery:600,wait:14000,", {}),
    "sleep": ("songs", START + SETTINGS + DOWN * ROW["sleep"] + PLAY + BACK + BACK + "wait:882000," + shot("sleep") + "volup,wait:1000,wait:3000", {}),
    "theme": ("theme", START + SETTINGS + DOWN * ROW["style"] + PLAY + UP + PLAY + BACK + "wait:300", {}),
    "long names": ("long", START + PLAY * 6, {}),
    "programs": ("songs", START + MORE + shot("more") + NEXT * ENTRY["clock"] + PLAY + "wait:300", {"NOPROGRAM": "1"}),
    # its own storage has closed: what stands below that then
    "closed": ("songs", START + "cardout,wait:900," + SETTINGS + DOWN * ROW["own"] + "".join(f"{state},{DOWN}{UP}wait:300," + shot(name) for name, state in (
        ("switch off and on", "shut"), ("to be charged", "battery:740"), ("worn out", "battery:830,shut:-1"), ("needs a computer", "shut:-2"))), {"BUILTIN": "own"}),
    # ..and wherever it is said that it has
    "closed, recorder": ("none", "cardout,shut:-2," + PROGRAM["recorder"] + "wait:500," + shot("closed recorder") + PLAY + "wait:300," + shot("closed message"), {"BUILTIN": "own"}),
    "closed, steps": ("none", "cardout,shut:-2," + PROGRAM["steps"] + says("Built-in: see Settings") + shot("closed steps"), {**FEET, "BUILTIN": "own"}),
    "closed, book": ("none", "cardout,shut:-2," + PROGRAM["books"] + PLAY + "wait:900," + NEXT + "wait:2500," + shot("closed book"), {"BUILTIN": "own"}),
    "closed, file": ("none", "cardout,shut:-2," + PROGRAM["files"] + "wait:200," + PLAY + PLAY + NEXT + "wait:300," + shot("closed file"), {"BUILTIN": "own"}),
    "closed, copy to": ("songs", "shut:-2," + PROGRAM["files"] + "wait:200," + PLAY + NEXT + "wait:300," + DOWN + PLAY + "wait:300," + DOWN + "wait:200," + shot("closed copy to") + PLAY + "wait:300,", {"BUILTIN": "own"}),
    # programs
    "recorder": ("songs", PROGRAM["recorder"] + "wait:500," + shot("recorder") + "play,wait:2500," + shot("recording") + "m,wait:900,m,wait:900,voldn,wait:300,play,wait:400," + shot("paused") + "power,wait:300," + shot("power while recording")
                 + "back,wait:300,back,wait:1500," + shot("recorded") + "play,wait:700,volup,wait:300," + slowly(NEXT, 1) + slowly(PREV, 2) + "play,wait:300," + BACK + "wait:900," + NEXT + "wait:300," + shot("delete memo") + SURE + "wait:900," + BACK, {"MIC": "1"}),
    "recorder, its menu": ("songs", PROGRAM["recorder"] + "wait:900," + DOWN + "wait:300," + shot("one memo") + "play,wait:300," + BACK + "wait:300," + shot("it plays") + PLAY + MENU + UP + "wait:300," + shot("menu of a memo") + BACK * 2, {"MIC": "1"}),
    "recorder, the radio": ("songs", "ladder:700," + START + RADIO + "wait:4000," + BACK + NEXT + PLAY + NEXT * ENTRY["recorder"] + PLAY + "wait:500,play,wait:2500,back,wait:900," + BACK * 2 + "wait:300," + shot("the radio again"), {"MIC": "1"}),
    "recorder, the radio's tape": ("songs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + NEXT + PLAY + NEXT * ENTRY["recorder"] + PLAY + "wait:900," + shot("taping") + PLAY + shot("stop it there"), {"MIC": "1"}),
    "the radio's tape, a song": ("songs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + "wait:300," + PREV * 2 + shot("on air") + PLAY * 3 + says("It ends") + shot("it ends"), {}),
    "recorder, no microphone": ("songs", PROGRAM["recorder"] + "wait:500,nomic:1,play,wait:900," + says("No microphone") + shot("no microphone") + BACK + "wait:900,nomic:0,play,wait:4000,play,wait:900,nomic:1,play," + says("Paused: try again") + "wait:300,", {"MIC": "1"}),
    "recorder, a song": ("songs", START + SONG + HOME + MORE + NEXT * ENTRY["recorder"] + PLAY + "wait:500,play,wait:2500,back,wait:900," + BACK * 2 + "wait:500,", {"MIC": "1"}),
    "recorder, too short": ("songs", PROGRAM["recorder"] + "wait:500,play,wait:200,back,wait:900,", {"MIC": "1"}),
    "recorder, locked": ("songs", LOCKED + PROGRAM["recorder"] + "wait:900," + PLAY + shot("recorder locked") + DOWN + "next,wait:300,", {"MIC": "1"}),
    "recorder, days": ("memos", PROGRAM["recorder"] + "wait:900," + shot("days") + slowly(DOWN, 5) + shot("more days"), {"MIC": "1", "CLOCK": "2026-12-29 19:05:10"}),
    "recorder, built-in, only read": ("songs", "cardout," + PROGRAM["recorder"] + "wait:900," + DOWN + "wait:300," + shot("in the player") + "next,wait:300,", {"MIC": "1", "BUILTIN": "taped", "BUILTIN_WRITE": None}),
    "recorder, a new name": ("memos", PROGRAM["recorder"] + "wait:900," + DOWN + "wait:300," + shot("above the menu") + NEXT + "wait:300," + shot("menu of a recording") + DOWN + "wait:20," + shot("menu moving") + "wait:300," + DOWN + "wait:300," + shot("menu below") + PLAY + "wait:300," + shot("delete a recording")
                             + BACK + "wait:300," + NEXT + DOWN + "wait:300," + PLAY + "wait:500," + shot("name of a recording") + PLAY + UP + NEXT * 7 + DOWN * 3 + PLAY + "wait:2500," + shot("it has its name"), {"MIC": "1"}),
    "recorder, very many": ("1501", PROGRAM["recorder"] + "wait:3000," + UP + "wait:900," + shot("very many"), {"MIC": "1"}),
    "recorder, dates": ("months", PROGRAM["recorder"] + "wait:900," + slowly(DOWN, 1) + DELETE + BACK + "wait:300," + slowly(DOWN, 23) + DELETE, {"MIC": "1", "CLOCK": "2027-12-30 19:05:10"}),
    "recorder, marks": ("memos", PROGRAM["recorder"] + "wait:900," + slowly(DOWN, 2) + shot("one mark") + UP + PLAY + "wait:4000," + PREV + "wait:300," + shot("the beginning") + "wait:1300," + PREV, {"MIC": "1"}),
    "recorder, card out at once": ("songs", PROGRAM["recorder"] + "wait:500,play,wait:500,cardout,wait:3000," + shot("nothing saved"), {"MIC": "1"}),
    "recorder, card out": ("songs", PROGRAM["recorder"] + BEST + "play,wait:60000,cardout,wait:3000", {"MIC": "1"}),
    "recorder, no writing": ("songs", PROGRAM["recorder"] + "wait:500,play,wait:9000,readonly:1,wait:3000", {"MIC": "1"}),
    **{f"recorder, on to the {other}": ("songs", PROGRAM["recorder"] + first + f"play,wait:9000,{breaks}," + says(f"The {other} has room") + shot(f"the {other} has room") + "wait:800," + BACK + "wait:900," + shot(f"disc of the {other}")
                                        + "play,wait:2500,back," + says(where) + shot(f"on the {other}"), {"MIC": "1", "BUILTIN": "own"})
       for other, first, breaks, where in (("player", "wait:500,", "readonly:1", "Saved in the player"), ("card", "wait:500,next,wait:300,down,wait:120,play,wait:200,back,wait:300,", "shut:1", "Saved on the card"))},
    "recorder, slow card": ("songs", PROGRAM["recorder"] + BEST + "play," + says("Slow card: parts lost") + shot("slow card") + "wait:3000,back," + says("Saving...") + says("Saved") + shot("parts missing"), {"MIC": "1", "WRITE": "20000"}),
    "recorder, slow player": ("songs", "cardout," + PROGRAM["recorder"] + BEST + "play," + says("Parts are missing") + shot("slow player") + "wait:3000,back,wait:3000,", {"MIC": "1", "BUILTIN": "own", "NANDWRITE": "110000"}),
    "recorder, no file": ("songs", PROGRAM["recorder"] + "wait:500,readonly:1,play,wait:3000", {"MIC": "1"}),
    "recorder, no card any more": ("songs", PROGRAM["recorder"] + "wait:500,err:1,play,wait:3000", {"MIC": "1"}),
    "recorder, much room": ("big", PROGRAM["recorder"] + "wait:500,next,wait:300," + PLAY * 2 + BACK + "wait:300,play,wait:900,", {"MIC": "1"}),  # 198 hours in one file
    "recorder, full": ("full", PROGRAM["recorder"] + BEST + "play,wait:80000," + BACK + "wait:900," + UP + PLAY + shot("no room"), {"MIC": "1"}),
    "recorder, quality": ("songs", PROGRAM["recorder"] + "wait:900,next,wait:400," + shot("quality") + PLAY * 3 + DOWN + "wait:300," + shot("save to") + PLAY + "wait:300," + PLAY + "wait:300," + DOWN + "wait:300," + shot("noise filter") + PLAY + "wait:300,", {"MIC": "1", "BUILTIN": "own"}),
    "recorder, not into the player": ("songs", PROGRAM["recorder"] + "wait:900,next,wait:400," + DOWN + PLAY + "wait:300," + shot("not there"), {"MIC": "1", "BUILTIN": "taped", "BUILTIN_WRITE": None}),
    "recorder, not onto a card": ("songs", "cardout," + PROGRAM["recorder"] + "wait:900,next,wait:400," + DOWN + PLAY + "wait:300,", {"MIC": "1", "BUILTIN": "own"}),
    "recorder, nowhere to save": ("songs", "cardout," + PROGRAM["recorder"] + "wait:900,next,wait:400," + DOWN + "wait:300," + says("No card") + shot("nowhere to save") + PLAY + "wait:300," + says("Insert an SD card"), {"MIC": "1"}),
    "recorder, not onto this card": ("songs", LOCKED + PROGRAM["recorder"] + "wait:900,next,wait:400," + DOWN + "wait:300," + says("Can't save there") + PLAY + "wait:300," + says("Card is locked"), {"MIC": "1"}),
    "closed, save to": ("songs", "shut:-2," + PROGRAM["recorder"] + "wait:900,next,wait:400," + DOWN + PLAY + "wait:300," + says("Built-in: see Settings") + shot("closed save to"), {"MIC": "1", "BUILTIN": "own"}),
    "recorder, no room to save": ("full", PROGRAM["recorder"] + "wait:900,next,wait:400," + PLAY + DOWN + "wait:300,", {"MIC": "1"}),
    "recorder, 9999": ("9999", PROGRAM["recorder"] + "wait:500,play,wait:1000", {"MIC": "1"}),
    "recorder, built-in": ("songs", "cardout," + PROGRAM["recorder"] + "wait:500," + shot("getting ready") + "wait:9000,play,wait:2000," + BACK + "wait:900", {"MIC": "1", "BUILTIN": "own", "NANDDUE": "3"}),
    "recorder, built-in, no writing": ("songs", "cardout," + PROGRAM["recorder"] + "wait:500,play,wait:30000", {"MIC": "1", "BUILTIN": "own", "BUILTIN_WRITE": "60"}),
    "recorder, built-in, full": ("songs", "cardout," + PROGRAM["recorder"] + BEST + "play,wait:90000", {"MIC": "1", "BUILTIN": "brim"}),
    # each voice, the last one as it was; stopped, and saved; and the card goes
    "voices": ("memos", VOICE + shot("a voice") + slowly(NEXT, 9) + PLAY + says("Choose a voice first") + shot("no voice") + "wait:2200," + PREV + "wait:200," + PLAY + says("Saving...") + shot("saving a voice")
               + BACK + says("Stopped") + shot("not saved") + "wait:2200," + PLAY + says("Saved in Memos") + shot("a voice is saved") + "wait:2200," + BACK + "wait:900," + shot("it is in the list"), {"MIC": "1"}),
    "voices, no card": ("memos", VOICE + "cardout," + says("Card removed") + shot("the card went"), {"MIC": "1"}),
    "a clip": ("songs", START + SONG + "wait:3000," + MENU + DOWN * IN_SONG["part"] + PLAY + "wait:4000," + MENU + PLAY + "wait:900," + MENU + DOWN + "wait:200," + shot("save a part") + PLAY + "wait:900," + shot("a part as it was")
               + PLAY + says("Saving...") + shot("saving a part") + says("Saved in Memos") + "wait:2200," + BACK + "wait:900,", {}),
    "clock": ("songs", PROGRAM["clock"] + "wait:300," + PLAY + UP + NEXT * 2 + UP + PLAY + UP + NEXT + "".join(UP + "wait:200," for _ in range(12)) + shot("date") + PLAY + shot("clock") + MONTHS, {}),
    "calendar": ("songs", PROGRAM["clock"] + NEXT * 4 + "wait:300," + shot("calendar") + UP * 12, {"CLOCK": "2026-12-29 19:05:10"}),
    "clock, dates": ("songs", PROGRAM["clock"] + "".join(f"clock:2026-{m:02}-{d} 12:{(m + d) % 2:02}:00" + chip(f"2026-{m:02}-{d + 2} 07:00") + ",wait:400," for m in range(1, 13) for d in range(20, 27)) + NEXT * 3 + EVERY_DAY + NEXT + EVERY_DAY, {}),
    "days": ("songs", PROGRAM["clock"] + "".join(f"clock:2026-12-{d} 06:00:00,wait:400," for d in range(20, 28)) + NEXT + "".join(f"clock:2026-12-{d} 06:00:00" + chip(f"2026-12-{d + 2} 07:00") + ",wait:400," for d in range(20, 28))
             + "clock:2026-12-29 06:30:00" + chip("2026-12-29 07:00") + ",wait:400,", {"CLOCK": "2026-12-25 19:00:00" + chip("2026-12-28 07:00")}),
    "alarm": ("songs", PROGRAM["clock"] + NEXT + "wait:300," + shot("alarm") + PLAY + "wait:900," + BACK, {"CLOCK": "2026-12-29 19:05:10" + chip("2026-12-30 07:00")}),
    "no alarm": ("songs", PROGRAM["clock"] + NEXT + "wait:300," + shot("no alarm") + PLAY + "wait:900," + shot("alarms none") + PLAY + "wait:300," + BACK, {"CLOCK": "2026-12-29 19:05:10"}),
    "alarms": ("alarms", PROGRAM["alarms"] + "wait:300," + shot("alarms") + (DOWN + "wait:300,") * 6 + UP * 2 + (PLAY + "wait:900," + PLAY + "wait:2500," + DOWN) * 6, AT_SEVEN),
    "alarms, no clock": ("alarms", PROGRAM["alarms"] + "wait:300," + shot("alarms no clock") + NEXT + "wait:300," + BACK + UP + PLAY + "wait:900", {}),
    "alarms, the most": ("most alarms", PROGRAM["alarms"] + "wait:300," + UP + PLAY + "wait:300", AT_SEVEN),
    "alarms, each sound": ("each sound", PROGRAM["alarms"] + "wait:300," + shot("alarms each sound") + slowly(DOWN, 15), AT_SEVEN),
    "an alarm": ("alarms", ONE + shot("an alarm") + PLAY + UP + NEXT + UP + PLAY + "wait:300," + (PLAY + "wait:300," + NEXT) * 14 + DOWN * 2 + (PLAY + "wait:300,") * 2
                 + DOWN + PLAY + "wait:300," + shot("its volume") + UP * 7 + "wait:300," + PLAY + (DOWN + (PLAY + "wait:300,") * 5) * 2 + DOWN + PLAY + "wait:300," + shot("skip next") + PLAY + DOWN + PLAY + "wait:300," + shot("delete the alarm") + DOWN + PLAY + "wait:300", AT_SEVEN),
    "alarms on all days": ("a week of alarms", PROGRAM["alarms"] + "wait:300," + UP * 2 + (NEXT + "wait:300," + BACK + DOWN) * 7, AT_SEVEN),
    # the sign of a recording takes some of the room of a title
    "alarms, the radio's tape": ("a week of alarms", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + NEXT + PLAY + NEXT * ENTRY["clock"] + PLAY + NEXT + "wait:300," + shot("alarm while it tapes")
                                 + "".join(f"clock:2026-12-{d} 06:00:00" + chip(f"2026-12-{d + 2} 07:00") + ",wait:400," for d in range(20, 27)) + "clock:2026-12-29 06:20:10" + chip("2026-12-29 07:00") + ",wait:400,"
                                 + "clock:2026-12-29 19:05:10" + chip("2026-12-30 08:00") + ",wait:400," + PLAY + "wait:900," + UP * 2 + (NEXT + "wait:300," + shot("one while it tapes") + BACK + DOWN) * 7,
                                 {"CLOCK": "2026-12-29 19:05:10" + chip("2026-12-30 08:00")}),
    "the sound of an alarm": ("alarms", ONE + DOWN * 2 + PLAY + "wait:300," + DOWN + shot("tunes") + DOWN * 6 + PLAY + "wait:1500," + shot("choose a song") + PLAY + "wait:300," + PLAY + "wait:2500," + shot("use it") + BACK + "wait:900," + PLAY + "wait:1500," + PLAY + "wait:900," + BACK, AT_SEVEN),
    "a song as an alarm": ("songs", START + SONG + "m,wait:300," + DOWN * IN_SONG["alarm"] + shot("use as alarm") + PLAY + "wait:1500," + BACK * 3, AT_SEVEN),
    # what it says when it is off depends on the time of the day, and on whether another one comes on that day: after 21:00 none does
    **{f"greetings, {h}": ("greetings", START + f"until:rings=1,until:clock={h:02}:00,wait:2000,{shot('rings') if h == 7 else ''}m,wait:1500,{shot('later') if h == 7 else ''}wait:3000,"
                           f"clock:2026-12-29 {h:02}:07:58,until:rings=1,until:clock={h:02}:08,wait:2000,ladder:560,wait:1500,ladder:837,wait:1500,{shot(f'off at {h}')}wait:3000,", {"CLOCK": f"2026-12-29 {h - 1:02}:59:50"}) for h in (1, 7, 13, 19, 21)},
    "rings with a song": ("alarms", START + "until:rings=1,until:clock=07:00,wait:1500," + shot("rings with a song") + "cardout,wait:2500,m,wait:4000,", {"CLOCK": "2026-12-29 06:59:50"}),
    "rings, slow card": ("alarms", START + "set:SECTOR=100000,until:rings=1,until:clock=07:00,wait:2500," + shot("rings slow card"), {"CLOCK": "2026-12-29 06:59:50"}),
    "missed": ("songs", START + "power,wait:300,play,wait:3000,off:27000,wait:4000," + shot("missed") + PLAY + "wait:300", {"CLOCK": "2026-12-29 23:55:00" + chip("2026-12-30 07:00"), "NOWAKE": "1"}),
    "empty battery before an alarm": ("songs", START + "battery:650,wait:14000,", {"CLOCK": "2026-12-29 19:05:10" + chip("2026-12-30 07:00")}),
    "no time": ("songs", PROGRAM["clock"] + "wait:300," + NEXT + "wait:300," + NEXT * 3 + "wait:300", {}),
    "watch": ("songs", PROGRAM["clock"] + NEXT * 2 + "wait:300," + PLAY + "m,wait:900,m,wait:700,m,wait:300," + shot("watch") + PLAY + UP + "wait:300", {"CLOCK": "2026-12-29 19:05:10"}),
    "timer": ("songs", PROGRAM["clock"] + NEXT * 3 + "wait:300," + UP + PLAY + "wait:1000," + shot("timer") + PLAY + PLAY + "power,wait:300," + DOWN + BACK + BACK + BACK + "wait:300,wait:365000,", {"CLOCK": "2026-12-29 19:05:10"}),
    "equalizer": ("songs", PROGRAM["tone"] + "wait:3000," + shot("tone") + PLAY + "wait:3000," + "".join(DOWN + "wait:200," for _ in range(12)) + DOWN * 2 + PLAY + "wait:5000," + PLAY + "".join(NEXT + "wait:1500," for _ in range(6)) + "wait:3000", {}),
    "equalizer, a song": ("songs", START + SONG + BACK * 3 + "wait:300," + MORE + NEXT * ENTRY["tone"] + PLAY + DOWN + "wait:9000," + PLAY + "wait:3000,", {}),
    "equalizer, radio": ("songs", "ladder:700," + START + RADIO + "wait:4000," + BACK + NEXT + PLAY + NEXT * ENTRY["tone"] + PLAY + DOWN + "wait:9000,", {}),
    "radio": ("songs", ON_AIR + shot("radio") + "wait:3000," + MENU + shot("menu") + DOWN * 2 + PLAY * 2 + DOWN + PLAY * 4 + DOWN + PLAY + "wait:300," + shot("area") + (DOWN + "wait:300,") * 4 + BACK * 2 + "next,wait:200," + MENU + DOWN * 2 + PLAY, {}),
    "radio, reception": ("songs", ON_AIR + MENU + UP + PLAY + "wait:3000," + shot("reception") + "next,wait:3500,next,wait:3500,next,wait:3500," + "m,wait:1500," * 8, {}),
    "radio, stations": ("songs", ON_AIR + "down,wait:300,play,wait:9000," + shot("searching") + "wait:32000," + shot("stations") + NEXT + "wait:300," + shot("station") + DOWN + PLAY * 2 + DOWN + PLAY + "wait:300," + shot("remove station") + SURE + "wait:500," + MENU, {}),
    "radio, Europe": ("songs", "fm:city," + ON_AIR + "down,wait:300,play,wait:45000," + BACK + MENU + "wait:300", {}),
    "radio, America": ("songs", "fm:america," + ON_AIR + "down,wait:300,play,wait:45000," + BACK + MENU + "wait:300", {}),
    "radio, Japan": ("songs", "fm:japan," + ON_AIR + MENU + DOWN * 4 + PLAY + UP + PLAY + BACK + MENU + "wait:300", {}),
    "radio, no station": ("songs", "ladder:700," + START + RADIO + "wait:650,play,wait:300," + shot("no station"), {}),
    "radio, no antenna": ("songs", START + RADIO + "wait:9000,down,wait:300," + shot("no stations") + "ladder:700,wait:500,ladder:837,wait:300," + BACK + "wait:4000", {}),
    "radio, far": ("songs", "ladder:700,fm:far," + START + RADIO + "wait:20000,", {}),
    "radio, gone": ("songs", "ladder:700," + START + RADIO + "wait:4000,fm:gone,wait:6000", {}),
    "radio, tape": ("songs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + "down,wait:300,play,wait:500," + UP + "play,wait:500," + BACK + "power,wait:500,back,wait:300," + UP + "wait:300," + DOWN + PLAY + says("Saved in Memos") + "wait:900,", {"WRITE": "1000"}),
    "radio, slow card": ("songs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "set:WRITE=20000,play," + says("Slow card: parts lost") + shot("slow tape") + "wait:3000,m,wait:700,down,wait:700,play," + says("Saved") + shot("tape with gaps"), {}),
    "radio, built-in, full": ("songs", "ladder:700,cardout," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:190000," + UP + DOWN + "play,wait:900", {"BUILTIN": "brim"}),
    "radio, built-in, no writing": ("songs", "ladder:700,cardout," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:9000", {"BUILTIN": "own", "BUILTIN_WRITE": "12"}),
    "radio, no card": ("songs", "ladder:700,cardout," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:900", {}),
    "radio, only read": ("songs", "ladder:700,cardout," + START + RADIO + "wait:4000," + MENU + DOWN * 2 + "play,wait:200,back,wait:200,down,wait:300,next,wait:200,down,wait:300," + shot("until off") + BACK * 2, {"BUILTIN": "own", "BUILTIN_WRITE": None}),
    "radio, cannot write": ("songs", "ladder:700," + START + RADIO + "wait:7000,readonly:1," + UP + DOWN + "play,wait:1500", {}),
    "radio, cut short": ("songs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:5000,readonly:1,wait:5000,m,wait:300,play,wait:900", {}),
    "radio, full": ("full", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:60000," + UP + DOWN + "play,wait:900", {}),
    "photos": ("photos", PROGRAM["photos"] + "wait:3000," + shot("photo grid") + (NEXT + "wait:1500,") * 4 + shot("in the grid") + NEXT + PLAY + "wait:900," + UP + shot("photo menu") + PLAY + "wait:900," + shot("photo") + BACK + "wait:300," + UP + DOWN * 2 + PLAY + "wait:900," + PLAY
               + UP + DOWN * 3 + PLAY * 3 + DOWN + PLAY * 3 + DOWN + PLAY + says("On") + shot("the wallpaper") + PLAY + "wait:900,readonly:1," + PLAY + says("Can't save") + shot("not the wallpaper")
               + DOWN + PLAY + shot("delete photo") + DOWN + "play,wait:900,wait:2500,readonly:0," + "next,wait:1200," * 4 + shot("rare photo") + UP + DOWN * 5 + PLAY + DOWN + PLAY + "wait:900", {}),
    "photos, broken": ("photos", PROGRAM["photos"] + "play,wait:60,err:1,wait:6000", {"SECTOR": "3000"}),
    "photos, days": ("dated", PROGRAM["photos"] + "wait:2000," + shot("days") + PLAY + ("wait:900," + NEXT) * 12 + shot("a day"), {}),
    "photos, too large": ("wide photos", PROGRAM["photos"] + "wait:1500," + PLAY + says("Save it smaller") + shot("too large"), {}),
    "photos, beside a song": ("wide photos", START + SONG + HOME + MORE + NEXT * ENTRY["photos"] + PLAY + "wait:900," + NEXT + "wait:1500," + shot("no room") + PLAY + says("The song has to wait while you look at it") + shot("the song waits"), {}),
    "photos, beside a recording": ("wide photos", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + NEXT + PLAY + NEXT * ENTRY["photos"] + PLAY + "wait:900," + NEXT + says("No room for it") + shot("no room") + PLAY + says("Not while something is recorded") + shot("not now"), {}),
    "photos, many": ("many", PROGRAM["photos"] + PREV + "wait:300," + PLAY + "wait:900," + shot("many photos") + PLAY + "wait:900", {}),
    "books": ("books", PROGRAM["books"] + PLAY + "wait:900," + PREV + "wait:300," + NEXT * 3 + PLAY + shot("book menu") + PLAY + "wait:300," + shot("go to") + NEXT * 2 + PLAY + "wait:300," + PLAY + DOWN + PLAY + shot("chapters") + DOWN + PLAY
              + PLAY + DOWN + PLAY * 4 + shot("bookmarks") + BACK + DOWN + PLAY * 3 + DOWN + PLAY * 3 + shot("look") + PLAY * 3 + DOWN + PLAY * 8 + DOWN + PLAY + DOWN + PLAY + shot("delete book") + DOWN + "readonly:1,play,wait:900,readonly:0,wait:2500,"
              + PLAY + DOWN + PLAY + "wait:900", {}),
    "books, marks": ("books", PROGRAM["books"] + PLAY + "wait:900," + (PLAY + DOWN * 2 + PLAY + "wait:300,") + shot("no marks") + PLAY + "wait:300," + PLAY * 2 + "wait:300," + shot("marks") + PLAY + "wait:300," + shot("delete mark") + SURE + "wait:500", {}),
    "books, a short list": ("books", PROGRAM["books"] + "wait:1500," + shot("a new book") + PLAY + "wait:900," + NEXT + "wait:6000," + BACK + "wait:1500," + shot("how far") + DOWN * 3 + PLAY + "wait:900," + NEXT * 2 + BACK + "wait:1500,", {}),
    "books, how far": ("books", PROGRAM["books"] + DOWN + PLAY + "wait:900," + NEXT * 12 + BACK + "wait:1500," + shot("read to the end")
                       + DOWN * 3 + PLAY + "wait:900," + NEXT * 3 + BACK + "wait:1500," + shot("hours are left"), {}),
    "books, other letters": ("books", PROGRAM["books"] + PLAY + "wait:900," + NEXT * 3 + BACK + "wait:300," + DOWN + PLAY + "wait:900," + PLAY + DOWN * 3 + PLAY + "wait:300," + PLAY + "wait:300," + shot("larger") + BACK * 2 + "wait:1500," + shot("read in percent"), {}),
    "books, no chapters": ("books", PROGRAM["books"] + DOWN + PLAY + "wait:900," + NEXT * 12 + "wait:300," + PLAY + DOWN + PLAY + "wait:300", {}),
    "books, empty": ("books", PROGRAM["books"] + DOWN * 2 + PLAY + "wait:900", {}),
    "books, a large one": ("books", PROGRAM["books"] + DOWN * 3 + PLAY + PLAY + PLAY + "wait:100," + BACK + PLAY + DOWN + PLAY + "wait:300", {}),
    "books, no writing": ("books", PROGRAM["books"] + PLAY + "wait:900,readonly:1," + NEXT + "wait:3000," + PLAY + DOWN * 2 + (PLAY + PLAY + NEXT + PLAY) * 7 + "wait:300", {}),
    "books, no card": ("none", "cardout," + PROGRAM["books"] + PLAY + "wait:900," + NEXT + "wait:3000", {"BUILTIN": "own", "BUILTIN_WRITE": None}),
    "books, broken": ("books", PROGRAM["books"] + PLAY + "wait:900,err:1," + NEXT * 9 + "wait:900", {}),
    "epub": ("epubs", PROGRAM["books"] + PLAY + says("Getting ready") + shot("epub") + BACK + "wait:600," + "".join(DOWN + PLAY + says(why) + shot(f"epub {i}") + BACK + "wait:600,"
             for i, why in enumerate(("There is no text in this book", "Only the shop's own app can open it", "Copy it once more", "Make it ready on the computer first"))), {}),
    "epub, beside a song": ("epubs", START + SONG + HOME + MORE + NEXT * ENTRY["books"] + PLAY + PLAY + says("The music waits") + shot("epub beside a song"), {}),
    "epub, beside a recording": ("epubs", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + NEXT + PLAY + NEXT * ENTRY["books"] + PLAY + PLAY + says("Not while something is recorded"), {}),
    "epub, broken": ("epubs", PROGRAM["books"] + "play,wait:300,err:1," + says("Open it once more"), {}),
    "library": ("songs", PROGRAM["library"] + "wait:2500," + shot("library") + PLAY + "wait:300," + PLAY + "wait:300," + shot("artist") + DOWN * 3 + PLAY + "wait:300," + BACK * 3 + DOWN + PLAY + BACK + DOWN + PLAY + BACK + DOWN + PLAY + BACK + DOWN + PLAY + "wait:300,"
                + shot("search") + PLAY + "wait:300", {}),
    "letters": ("crowd", START + PLAY + "wait:900," + shot("many folders") + PREV + "wait:300," + shot("the last ones") + "down,wait:20," * 20 + shot("next letter") + NEXT * 3 + PLAY, {}),
    "library, from the bar": ("few", START + PLAY + "wait:900," + DOWN * 2 + "wait:300," + shot("find music") + PLAY + "wait:2500", {}),
    "library, kinds": ("tagged", PROGRAM["library"] + "wait:4000," + shot("kinds of music") + slowly(DOWN, 4) + UP + PLAY + "wait:900," + shot("letter by letter") + BACK + UP * 2 + PLAY + "wait:900," + PLAY + "wait:900," + shot("only one song"), {}),
    "library, reading": ("songs", PROGRAM["library"].replace("wait:250", "wait:30") + "wait:30,wait:900", {"SECTOR": "9000"}),
    "library, a large one": ("songs", PROGRAM["library"] + "until:done,wait:600", {"LARGE": "0", "SECTOR": "9000"}),
    "library, no songs": ("empty", PROGRAM["library"] + "wait:2500", {}),
    "steps": ("steps", PROGRAM["steps"] + "wait:1700," + shot("steps") + says("\ue005 Goal: _?") + shot("a goal that fits") + DOWN + "wait:700," + shot("a goal in the ring") + UP * 3 + PLAY + says("\ue005 How tall are you?") + shot("how tall")
              + DOWN + "wait:300," + shot("height") + PREV * 2 + "wait:26000," + UP + "wait:1500," + shot("yesterday") + UP + "wait:1500," + shot("another day") + PLAY + "wait:700," + shot("month") + UP * 5 + PREV + "wait:700," + shot("month before")
              + BACK + DOWN * 2 + "walk:110," + says("Done at _") + shot("done at") + says("Goal reached") + "wait:1500," + shot("goal reached") + "wait:26000,", FEET),
    "steps, walks": ("steps", PROGRAM["steps"] + NEXT + "wait:300," + shot("no walk") + UP + says("Fastest so far") + shot("fastest walk") + UP + says("Longest so far") + shot("longest walk") + UP + BACK + "walk:110,play,wait:9000," + shot("walk") + "walk:0,"
                     + says("Waiting for you") + shot("waiting") + PLAY + "wait:400," + shot("pause") + "m,wait:1500," + shot("walk over"), FEET),
    "steps, height": ("empty", PROGRAM["steps"] + NEXT + "wait:300,walk:110," + PLAY + "wait:9000," + PLAY + UP + "walk:0,wait:1500," + shot("the first walk") + BACK + says("Your height") + shot("your height") + UP * 5 + PLAY + "wait:900,", FEET),
    "steps, proud": ("proud", PROGRAM["steps"] + says("_ days in a row") + shot("days in a row") + "walk:110," + says("Goal reached") + "wait:1500," + shot("goal reached again") + says("_ to your best day") + shot("nearly the best"), FEET),
    "steps, no days": ("empty", PROGRAM["steps"] + "wait:1700," + shot("take me") + NEXT * 2 + "wait:300," + shot("goal") + PLAY + "wait:700," + shot("goal in the ring") + UP + BACK, FEET),
    "a large card": ("roomy", START + SETTINGS + each(3) + slowly(DOWN, 2) + shot("a large card"), {}),
    "steps, choices": ("steps", PROGRAM["steps"] + NEXT * 2 + "wait:200," + shot("choices") + slowly(DOWN, 3) + shot("units") + PLAY + shot("miles") + slowly(UP, 2) + shot("feet") + PLAY + UP + shot("taller") + PLAY + slowly(DOWN, 3) + shot("counting")
                       + PLAY + "wait:200," + shot("nothing counted") + PREV + "wait:300," + shot("no walk in miles") + UP + "wait:3500," + shot("a walk in miles") + BACK + PREV + "wait:1700," + shot("counting off") + PLAY + says("_ miles") + shot("so many miles")
                       + PLAY + "wait:700," + shot("month in miles"), FEET),
    "steps, no card": ("steps", "cardout," + PROGRAM["steps"] + says("Days need a card") + shot("nothing kept"), FEET),
    "steps, locked": ("steps", "readonly:2,cardout,wait:900,cardin,wait:900," + PROGRAM["steps"] + "wait:4000," + says("Card is locked") + shot("steps locked"), FEET),
    "steps, no clock": ("steps", PROGRAM["steps"] + says("No day is kept yet") + shot("no clock"), {"WALK": "1"}),
    "pulse": ("pulse", PROGRAM["pulse"] + "wait:1200," + shot("pulse") + DOWN + "wait:300," + shot("its second page") + (NEXT + "wait:200,") * 12 + slowly(DOWN, 7) + shot("its last rows") + PLAY + NEXT + "wait:900," + shot("recording a minute")
              + says("Saved in Memos") + shot("a minute saved") + DOWN + NEXT + "wait:300," + shot("delete pattern") + BACK + "wait:300," + BACK + UP * 4 + "wait:300," + NEXT + DOWN * 4 + NEXT + UP + NEXT + says("Delete one first")
              + shot("no more patterns"), {"WRITE": "400"}),
    "liquid": ("songs", PROGRAM["liquid"] + says("Tilt or shake it") + shot("tilt it"), {"WALK": "1"}),
    "pulse, first time": ("songs", PROGRAM["pulse"] + says("Shake for a new one") + shot("shake it"), {"WALK": "1"}),
    "pulse, no volume buttons": ("songs", PROGRAM["pulse"] + "wait:300," + DOWN * 8 + shot("with volume") + NEXT + "wait:300,", {"NOVOL": "1"}),
    "pulse, nothing to keep it": ("songs", "cardout," + PROGRAM["pulse"] + UP + NEXT + "wait:2000," + shot("not kept") + DOWN * 9 + NEXT + "wait:300,", {}),
    "steps, no sensor": ("songs", PROGRAM["steps"] + "wait:700," + shot("no sensor"), {}),
    "radio, full list": ("list", "ladder:700," + START + RADIO + "wait:4000," + UP + DOWN * 2 + PLAY + "wait:300", {}),
    "videos": ("films", PROGRAM["videos"] + PLAY + "wait:12000," + UP + shot("video menu") + DOWN * 3 + PLAY + "wait:300," + shot("delete video") + BACK * 3 + PLAY + "wait:900," + shot("video") + "readonly:1," + UP + DOWN * 3 + PLAY + DOWN + PLAY + "wait:3000", {}),
    "videos, how far": ("films", PROGRAM["videos"] + "wait:1500," + shot("how long a film") + PLAY + "wait:20000," + BACK + "wait:2500," + shot("how far a film"), {}),
    "videos, a whole one": ("films", PROGRAM["videos"] + DOWN * 3 + PLAY + "wait:3500," + UP + shot("whole film") + SURE + "wait:900," + UP + shot("full screen") + BACK, {}),
    "videos, one less": ("films", PROGRAM["videos"] + PLAY + "wait:900," + UP + DOWN * 3 + PLAY + DOWN + PLAY + "wait:3000", {}),
    "videos, broken": ("films", PROGRAM["videos"] + PLAY + "wait:900,err:1,wait:9000", {}),
    "videos, no sound": ("films", PROGRAM["videos"] + DOWN + PLAY + "wait:3500", {}),
    "videos, no film": ("films", PROGRAM["videos"] + DOWN * 2 + PLAY + "wait:900," + shot("no film"), {}),
    "videos, other files": ("letter", PROGRAM["videos"] + shot("other files"), {}),
    "books, other files": ("letter", PROGRAM["books"] + shot("no books"), {}),
    "videos, headphones": ("films", START + NEXT + "play,wait:4500," + BACK + NEXT * 2 + PLAY + NEXT * ENTRY["videos"] + PLAY + PLAY + "wait:3000,btaway:1,wait:4000," + shot("reconnecting") + "play,wait:500," + shot("video waits") + "wait:600000,", {"BTPAIRED": "1"}),
    "videos, upright": ("films", START + NEXT + "play,wait:4500," + BACK + NEXT * 2 + PLAY + NEXT * ENTRY["videos"] + PLAY + DOWN * 4 + PLAY + "wait:15000," + UP + DOWN * 2 + NEXT * 4 + "expect:text=10$," + shot("upright film menu") + UP + PLAY
              + "wait:900," + UP + shot("upright film whole") + BACK * 2 + "wait:900," + PLAY + "wait:900," + shot("upright film goes on") + "wait:4500,btaway:1,wait:4000," + shot("upright film reconnects") + "wait:300,", {"BTPAIRED": "1"}),  # 90 pixels for a row, 95 beside a button
}


# ---------- Files ----------
FILES = PROGRAM["files"] + "wait:200,"
PLAYING = START + SONG
TO_FILES = BACK * 3 + "wait:300," + MORE + NEXT * ENTRY["files"] + PLAY + "wait:200,"
GOOD = {"BUILTIN": "own", "WRITE": "60", "SECTOR": "300"}
CARD, OWN = 0, 1
OVER = "wait:2000,"
CHECK, FORMAT = NEXT + "wait:200," + DOWN + PLAY, NEXT + "wait:200," + DOWN * 2 + PLAY + "wait:200,"
COMES, SILENT = "clock:2026-12-29 06:59:59" + chip("2026-12-29 07:00", 0) + ",", "until:rings=1,wait:1500,ladder:560,wait:1300,ladder:837,until:rings=0,wait:3500,"


class Way(files_test.Pilot):
    """The keys to do things in Files, one after the other: it knows what is there by then"""

    def __init__(self, card, start=FILES, **how):
        super().__init__(whole({**CARDS[card][1], **{p + "/" * ("data" not in x): b"" for p, x in ADDED.get(card, {}).items()}}), whole(OWN_FILES), **how)
        self.steps = start

    def menu(self, what):
        rows = ["copy"] * any(self.writable) + ["move", "name", "delete"] * self.writable[self.store] + ["details"]  # below "Open", if that is there
        return NEXT + "wait:100," + UP * (len(rows) - rows.index(what)) + "play,wait:300,"

    def ask(self, what, store, path, *to):
        """up to the question, or until it begins; and how to get back to the first page"""
        self.steps += self.into(store, path) + self.menu(what) + (re.sub("expect:[^,]*,", "", self.pick(what, *to)) if to else "")  # those are in English
        self.home = BACK * path.count("/")
        return self

    def then(self, steps, *done):
        self.steps += steps + self.home
        if done:
            self.files = files_test.expected(self.files, *done)
        return self

    def do(self, end, *job):
        return self.ask(*job).then(says(end) + OVER, *job)


def files_ways():
    first, menu = FILES + PLAY + "wait:200,", NEXT + "wait:200,"
    question, details = NEXT + UP * 2 + PLAY + "wait:500,", NEXT + UP + PLAY + "wait:500,"
    yield "files", "files", (FILES + shot("files") + DOWN + "wait:200," + menu + shot("built-in") + BACK + UP + menu + shot("storage") + BACK + PLAY + "wait:900," + shot("folders") + menu + shot("folder menu") + BACK + DOWN + details + shot("details")
                             + BACK + UP + PLAY + "wait:200," + shot("nothing in it") + BACK + UP + "wait:900," + shot("a new folder?") + UP + "wait:900," + menu + shot("file menu") + BACK * 2), GOOD
    yield "files, its own", "files", first + (question + BACK + "wait:300," + DOWN) * len(Way("files").rows(CARD, "/")), GOOD
    w, copy, gone = Way("files"), ("copy", CARD, "/Style", OWN, "/"), ("delete", CARD, "/REC/A")
    w.do("Copied", *copy).ask(*copy).then(says("Keep both") + shot("twin") + PLAY + says("Copied") + OVER)
    w.ask(*copy).then(says("Keep both") + DOWN + PLAY + "wait:2500," + shot("there already") + BACK)
    w.do("Copied", "copy", CARD, "/Radio.txt", OWN, "/Style").ask("copy", CARD, "/Radio.txt", OWN, "/Style").then(says("Keep both") + shot("twin file") + BACK)
    w.do("Moved", "move", CARD, "/Music/A", CARD, "/REC").ask(*gone).then(says("Are you sure?") + SURE + says("Deleted") + shot("deleted") + OVER, *gone)
    memo = "/REC/MEMO0001.WAV"
    w.ask("move", CARD, memo, CARD, "/REC").then("wait:300," + BACK).ask("copy", CARD, "/REC", CARD, "/REC").then("wait:300," + BACK)
    w.steps += w.into(CARD, memo) + w.menu("move") + BACK * 2 + shot("where to")
    yield "files, jobs", "files", w.steps, GOOD
    long = Way("files").ask("copy", CARD, "/Music/A", CARD, "/Style").steps
    yield "files, slowly", "files", long + "wait:30000," + shot("copying") + BACK + "wait:100," + says("Stopped") + shot("stopped") + BACK, {**GOOD, "WRITE": "1500"}
    yield "files, more slowly", "files", Way("files").ask("copy", CARD, "/Music/A/two.wav", CARD, "/Style").steps + "wait:6000," + OVER, {**GOOD, "WRITE": "20000"}
    to_card = Way("files").ask("copy", OWN, "/Music/B", CARD, "/").steps
    yield "files, card out", "files", to_card + "wait:1000,cardout," + says("Not finished") + shot("card out") + "cardin,wait:4000," + shot("card in") + BACK, {**GOOD, "WRITE": "9000"}
    yield "files, only some", "large", Way("large").ask("move", CARD, "/films", OWN, "/").steps + says("Copy the rest") + shot("not all") + PLAY + says("Moved") + shot("some") + BACK, GOOD
    w = Way("large").ask("copy", CARD, "/films/a.avi", OWN, "/").then("wait:900," + BACK).ask("copy", CARD, "/much.wav", OWN, "/")
    yield "files, too large", "large", w.steps + "wait:900," + shot("no room"), GOOD
    w = Way("large").ask("copy", CARD, "/names", OWN, "/").then("wait:900," + BACK).ask("move", CARD, "/names/*", OWN, "/").then("wait:900," + BACK)
    yield "files, odd names", "large", w.steps, GOOD  # a star, which no system takes
    w = Way("odd")
    w.steps += w.into(CARD, "/TWIN.TXT") + PLAY + "wait:900," + BACK
    yield "files, twins", "odd", w.steps + w.into(CARD, DEEP[:122]) + PLAY * 4 + shot("too deep"), GOOD
    w = Way("lists")
    w.steps += w.into(CARD, "/Music/gone.m3u") + "play,wait:1500," + BACK * 2
    yield "files, lists", "lists", w.ask("delete", CARD, "/Music/Favorites.m3u8").then(says("Are you sure?") + BACK).steps, GOOD
    for name, what in ("files, card out on the way", "/Music/A"), ("files, not read", "/Music/A/one.wav"):
        yield name, "files", Way("files").ask("copy", CARD, what, OWN, "/Music").steps + "wait:1000,cardout,wait:90000," + BACK, GOOD
    w = Way("many").ask("delete", CARD, "/Photos/A")
    yield "files, deleting", "many", w.steps + SURE + "wait:900," + shot("deleting") + BACK + says("Stopped") + BACK, {**GOOD, "WRITE": "3000"}
    w = Way("many").ask("move", CARD, "/Photos/A", OWN, "/")
    yield "files, stopped late", "many", w.steps + "until:text=98%$," + BACK + says("Stopped") + "wait:300," + shot("all moved") + BACK, {**GOOD, "WRITE": "3000"}
    yield "files, a job for ever", "files", to_card + "wait:1000,cardout," + says("Not finished") + BACK + "readonly:1,cardin,wait:4000," + DOWN + PLAY + "wait:200," + menu + DOWN + PLAY + "wait:500," + shot("damaged"), {**GOOD, "WRITE": "9000"}
    # new names: on the page of letters the way to the keys beside them is the same in all languages, over the name to the first letter
    erase, done = UP + NEXT * 7 + "wait:300,", DOWN * 3 + "wait:300," + PLAY + "wait:300,"
    w = Way("files")
    w.steps += w.into(CARD, "/Music/A/two.wav") + w.menu("name") + shot("a new name") + PLAY + "wait:300," + shot("its first letter") + BACK * 2
    w.steps += BACK * 2 + "wait:200," + UP + PLAY + "wait:400," + shot("a new folder") + BACK
    yield "names", "files", w.steps + DOWN * 2 + menu + UP * 3 + PLAY + "wait:400," + shot("a name that stays") + BACK, GOOD
    w = Way("files")  # behind the o there may be a tone in Vietnamese, behind the w none
    w.steps += w.into(CARD, "/Music/A/two.wav") + w.menu("name") + says("New name") + UP + "wait:900," + shot("behind the o") + PREV + "wait:3000," + shot("behind the w") + NEXT + "wait:3000,"
    yield "names, the cursor", "files", w.steps + BACK, {**GOOD, "REDRAW": "1"}
    w = Way("typed")
    w.steps += w.into(CARD, "/con1.txt") + w.menu("name") + erase + PLAY + done + "wait:300," + shot("not for Windows") + "wait:2200," + UP * 3 + PLAY * 3 + "wait:200," + done + shot("no name") + BACK * 5
    w.steps += "wait:200," + DOWN * 2 + "wait:200," + w.menu("name") + erase + PLAY + done + shot("taken") + BACK * 2 + "wait:200," + DOWN + "wait:200," + w.menu("name") + UP + NEXT + PLAY + shot("full") + BACK
    yield "names, refused", "typed", w.steps, GOOD
    w = Way("typed")
    w.steps += w.into(CARD, "/ab.txt") + w.menu("name") + erase + PLAY + DOWN * 3 + "wait:300,"
    song = Way("files")
    song.steps += song.into(CARD, "/Music/A/two.wav") + song.menu("name") + erase + PLAY + DOWN * 3 + PLAY
    yield "names, slowly", "files", song.steps + says("One moment") + shot("a moment for the name") + "wait:3000", {**GOOD, "SECTOR": "40000"}
    yield "names, another card", "typed", w.steps + f"card:{D}/none.img,wait:3000," + PLAY + "wait:900," + shot("another card"), GOOD
    yield "names, no card", "typed", w.steps + "cardout,wait:3000," + PLAY + "wait:900," + shot("the card was removed"), GOOD
    yield "files, no writing", "files", to_card + "readonly:1," + says("Not finished") + BACK, {**GOOD, "WRITE": "9000"}
    yield "files, alarm", "files", long + "wait:5000," + COMES + SILENT + shot("alarm came") + BACK, {**GOOD, "WRITE": "1500"}
    w = Way("files", PLAYING + TO_FILES)
    w.steps += w.into(CARD, "/Music/A/one.wav") + NEXT + PLAY + "wait:300," + shot("song") + OVER + BACK * 3
    w.ask("delete", CARD, "/Music/A/one.wav").then(BACK).ask("copy", CARD, "/Style", OWN, "/").then(says("Go on") + shot("music stops") + BACK)
    yield "files, a song", "files", w.steps, GOOD
    w = Way("files", PLAYING + PLAY + TO_FILES).ask("move", CARD, "/Music/A/one.wav", CARD, "/Style").then(says("Go on") + BACK)
    yield "files, a song that waits", "files", w.ask("delete", CARD, "/Music/A/one.wav").then("wait:500," + shot("delete the song") + BACK).steps, GOOD
    w = Way("files", "ladder:700," + START + RADIO + "wait:7000," + UP + DOWN + "play,wait:3000," + BACK + "wait:300," + NEXT + PLAY + NEXT * ENTRY["files"] + PLAY + "wait:200,")
    yield "files, radio", "files", w.steps + w.into(CARD, "/Style") + w.menu("copy") + "wait:300", GOOD
    yield "files, to no card", "files", "cardout," + FILES + PLAY + "wait:200," + menu + DOWN + PLAY + "wait:500," + UP + PLAY + shot("to no card"), GOOD
    yield "files, no card", "files", "cardout," + FILES + shot("no card") + UP + menu + shot("no card's page") + BACK, GOOD
    w = Way("files")
    yield "files, card out before", "files", w.steps + w.into(CARD, "/Style") + w.menu("copy") + BACK + "cardout,wait:3000," + UP + PLAY + "wait:300", GOOD
    w = Way("files", writable=(True, False))
    yield "files, built-in", "files", FILES + DOWN + menu + shot("only read") + BACK + PLAY + menu + shot("only its files") + BACK, {**GOOD, "BUILTIN_WRITE": None}
    yield "files, nowhere to", "files", FILES + PLAY + "wait:200," + menu + DOWN + PLAY + "wait:500," + shot("nowhere to"), {**GOOD, "BUILTIN_WRITE": None}
    yield "files, to a locked card", "files", LOCKED + FILES + DOWN + PLAY + "wait:200," + menu + DOWN + PLAY + "wait:500," + shot("to a locked card"), GOOD
    yield "files, built-in, unreadable", "files", FILES + DOWN + menu + shot("built-in unreadable"), {**GOOD, "BUILTIN": "junk"}
    yield "files, a damaged folder", "odd", Way("odd").into(CARD, "/broken").join((FILES, PLAY)) + "wait:300," + shot("damaged folder"), GOOD
    yield "files, unreadable", "junk", FILES + UP + shot("unreadable") + menu + shot("unreadable page") + BACK, GOOD
    yield "files, locked", "files", LOCKED + FILES + shot("locked") + menu + BACK + PLAY + menu + shot("locked menu"), {k: v for k, v in GOOD.items() if k != "BUILTIN"}
    yield "files, counting", "full", FILES + "wait:300," + menu + "wait:900,err:1," + BACK * 2 + PLAY + "wait:9000", {**GOOD, "SECTOR": "9000"}
    yield "files, no room", "filled", FILES + "wait:300," + menu, GOOD
    yield "files, many", "many", first + DOWN + PLAY + PLAY + "wait:3000", {**GOOD, "SECTOR": "3000"}
    yield "files, odd ones", "odd", first + (details + BACK + "wait:300," + DOWN) * 7, GOOD
    yield "files, dates", "dated", first + (PLAY + "wait:300,") * 2 + (details + BACK + "wait:300," + DOWN) * 12, GOOD
    # the card itself
    yield "card", "files", FILES + CHECK + shot("checking") + says("Writing") + says("The card is fine") + shot("checked") + BACK + BACK + FORMAT + shot("format") + SURE + "wait:300," + shot("formatting") + says("Ready") + shot("formatted") + BACK, GOOD
    yield "card, a song", "files", PLAYING + TO_FILES + CHECK + shot("check with a song") + BACK * 2 + FORMAT + shot("format with a song") + BACK, GOOD
    yield "card, empty", "empty", FILES + FORMAT, GOOD
    yield "card, too small", "none", FILES + FORMAT + shot("too small"), GOOD
    yield "card, unreadable", "junk", FILES + UP + menu + PLAY + says("The card is fine") + BACK * 2 + menu + DOWN + PLAY + "wait:300," + shot("format unreadable"), GOOD
    yield "card, locked", "files", LOCKED + FILES + CHECK + says("The card is fine") + BACK * 2 + FORMAT + shot("format locked"), GOOD
    yield "card, full", "filled", FILES + CHECK + says("The card is fine"), GOOD
    yield "card, false size", "none", FILES + "fake:32768," + CHECK + says("Fake card") + shot("false size"), GOOD
    yield "card, bad contact", "files", FILES + "err:40," + CHECK + "wait:9000", GOOD
    yield "card, slow", "files", FILES + CHECK + says("Slow"), {**GOOD, "SECTOR": "20000"}
    yield "card, slow to write", "files", FILES + CHECK + says("Slow to write") + shot("slow"), {**GOOD, "WRITE": "5000"}
    yield "card, damaged", "files", FILES + "readonly:1," + CHECK + says("Damaged") + BACK * 2 + FORMAT + SURE + says("Damaged"), GOOD
    yield "card, worn out", "files", FILES + "lost:0," + FORMAT + SURE + says("Broken card"), GOOD
    yield "card, formatted, holds less than it says", "files", FILES + "lost:12000," + FORMAT + SURE + says("Fake card"), GOOD
    yield "card, out", "files", FILES + CHECK + "cardout," + says("No card"), GOOD
    yield "card, out while it is formatted", "files", FILES + "pull:3," + FORMAT + SURE + says("No card"), GOOD
    yield "card, another", "files", FILES + CHECK + f"card:{D}/none.img," + says("Another card"), GOOD
    yield "card, alarm", "files", FILES + CHECK + COMES + SILENT, {**GOOD, "SECTOR": "9000"}


# ---------- a computer at the cable ----------
COPY = START + SETTINGS + DOWN * ROW["copy"] + PLAY
PC = {"USB": "1", "PC": "1", "WRITE": "60", "SECTOR": "300", "BUILTIN": "own", "NANDWRITE": "600", "NAND": "300"}
ONLY_READ = {**PC, "BUILTIN_WRITE": None}


def computer_ways():
    there, new, all_ = COPY + says("Connected"), f"pc:card={D}/new.img,", "until:pc=0,"  # new: it copies some songs
    leave = BACK + DOWN + "wait:200," + PLAY + "wait:600,"  # although a computer is there
    yield "computer", "songs", (there + shot("connected") + "pc:read=own," + says("Reading") + all_ + new + says("Copying") + "wait:300," + shot("copying songs") + BACK + says("Still in use") + shot("still in use") + PLAY + all_
                                + says("Eject the player on the computer") + "wait:500,pc:eject," + says("Unplug now") + shot("unplug now") + "usb:0,wait:3000"), PC
    yield "computer, torn out", "songs", there + new + says("Copying") + "wait:300,usb:0," + says("Too early") + shot("torn out") + PLAY, PC
    yield "computer, not ejected", "songs", there + new + all_ + says("Eject the player on the computer") + "wait:3000,usb:0," + says("Unplugged") + shot("unplugged") + PLAY, PC
    yield "computer, an alarm", "songs", there + new + says("Copying") + COMES + "until:rings=1,wait:900," + shot("alarm at a computer") + "wait:1500,play,until:rings=0,", PC
    yield "computer, the timer", "songs", PROGRAM["clock"] + NEXT * 3 + DOWN * 5 + PLAY + BACK * 3 + PREV * 3 + "wait:300," + there[len(START):] + "until:rings=1,wait:900," + shot("timer at a computer") + "wait:1500,play,until:rings=0,", PC
    yield "computer, the card fails", "songs", there + new + says("Copying") + "wait:400,readonly:1," + says("Not all saved") + "wait:300," + shot("not all saved"), {**PC, "PCSLOW": "300"}
    yield "computer, its own program", "songs", START + "pc:show," + says("Connected") + shot("by itself") + new + all_ + says("The computer says when it is done") + "pc:done,wait:2500", PC
    yield "computer, none", "songs", COPY + says("Plug it in") + "usb:1," + says("No computer") + shot("no computer"), {}
    yield "computer, the choice", "songs", START + "usb:1," + says("Just charge") + shot("the choice") + DOWN + "wait:200," + PLAY, {"PC": "1"}
    yield "computer, after a new start", "songs", START + "shut," + COPY[len(START):] + "wait:5000,", PC  # "The player checks its storage"
    yield "computer, the player can only be read", "songs", there + shot("use the card") + leave + "cardout,wait:900," + PLAY + says("Connected") + shot("read only"), ONLY_READ
    yield "computer, no storage", "songs", START + "cardout,wait:900," + there[len(START):] + shot("no storage"), {k: v for k, v in PC.items() if k != "BUILTIN"}
    yield "computer, the card can only be read", "songs", LOCKED + there, PC
    yield "computer, for each kind", "empty", START + PLAY * 2 + says("Connected") + leave + BACK + MORE + "".join(NEXT * i + PLAY * 2 + says("Connected") + shot(f"copy {i}") + leave + BACK + PREV * i for i in FOLDERS), {k: v for k, v in PC.items() if k != "BUILTIN"}


def version_ways():
    """A new version from one file, and Settings, System, This player, and Play there (os/src/updateapp.c). PLACES: what is in the two places for such, see places()"""
    there = {"BUILTIN": "own", "PLACES": "none"}
    runs, slow = {**there, "PLACES": "one", "UPDATE": "155648", "INSTALLED": "2048"}, {"SECTOR": "300"}
    thrice = {"GIVENUP": str(mkupdate.number(RUNS)), "STARTS": str(mkupdate.number(RUNS) << 8 | 0x44)}  # no start lasted a minute, as in version_test.py
    later = "cardout,wait:12000,cardin,wait:4000,"  # when it is switched on it says nothing of a file that is not newer
    asked, yes = START + says("New version"), DOWN + "wait:200," + PLAY
    row = SETTINGS + slowly(DOWN, ROW["about"]) + "wait:300,"
    about = START + row + shot("this player in Settings") + PLAY + "wait:900," + PLAY + "wait:400,"
    yield "version, new", "newer", asked + shot("a new version") + yes + "wait:900," + shot("updating") + says("Restarting") + shot("restarting") + "wait:3000", {**there, **slow}
    yield "version, not now", "newer", asked + PLAY + shot("it waits") + "wait:3000," + row + says("A new version waits") + shot("a new version waits") + PLAY + "wait:900," + shot("where it waits") + PLAY + "wait:400," + says("New version") + PLAY + "wait:300", there
    yield "version, the same", "same", later + says("Nothing to do") + shot("the same version"), there
    yield "version, half of it", "half", START + "wait:1000," + says("Not complete") + shot("half a version"), there
    yield "version, another player", "others", START + "wait:1000," + says("Wrong player") + shot("for another player"), there
    yield "version, by cable", "later", START + "wait:1000," + says("Not this way") + shot("with a computer"), there
    yield "version, no room", "huge", START + "wait:1000," + says("No room") + shot("no room"), runs
    yield "version, refused", "newer", asked + yes + says("Not saved") + "wait:300," + shot("refused"), {**there, "PLACEFAILS": "4"}
    yield "version, not stored", "newer", asked + yes + "sys:1," + says("Not saved") + "wait:300," + shot("not stored"), {**there, **slow}
    yield "version, taken out", "newer", asked + yes + "wait:300,cardout," + says("No card") + "wait:300," + shot("taken out"), {**there, **slow}
    yield "version, no power", "newer", "battery:738," + asked + yes + says("Battery low") + "wait:300," + shot("no power"), there
    yield "version, it went back", "empty", START + "wait:1000," + says("It went back") + shot("it went back"), {**there, "PLACES": "one", **thrice}
    yield "version, the installed one", "empty", about + shot("the installed version"), there
    yield "version, with a computer", "empty", about + shot("only with a computer"), {**there, "BUILTIN_WRITE": None}
    yield "version, back", "empty", about + shot("an update runs") + yes + says("Are you sure?") + shot("back to the first") + yes.replace("wait:250", "wait:40") + shot("it goes back") + "wait:3000", runs
    yield "version, damaged", "empty", about + "wait:3000," + shot("a damaged version"), {**runs, "PLACES": "damaged"}


# ---------- what is on the cards ----------

def film(codec, secs, both=False, w=160, h=128):
    """AVI: every 100 ms a picture, and 8,000 bytes of sound a second. both: a second picture behind each, the whole one"""
    chunk = lambda name, what: name + struct.pack("<I", len(what)) + what + bytes(len(what) & 1)
    b = io.BytesIO()
    Image.radial_gradient("L").resize((w, h)).convert("RGB").save(b, "JPEG")
    head = lambda *of: chunk(b"LIST", b"strl" + chunk(b"strh", of[0]) + chunk(b"strf", of[1]))
    pictures = lambda hidden: head(struct.pack("<4s4sIHHIIIIIIIIHHHH", b"vids", b"MJPG", hidden, 0, 0, 0, 1, 10, 0, 10 * secs, 0, 0, 0, 0, 0, w, h), struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", 61440, 0, 0, 0, 0))
    sound = head(struct.pack("<4s4sIHHIIIIIIIIHHHH", b"auds", b"", 0, 0, 0, 0, 1, 8000, 0, 8000 * secs, 0, 0, 1, 0, 0, 0, 0), struct.pack("<HHIIHHH", codec, 1, 8000, 8000, 1, 8, 0))
    first = chunk(b"avih", struct.pack("<14I", 100000, 0, 0, 0, 10 * secs, 0, 2, 0, w, h, 0, 0, 0, 0))
    return chunk(b"RIFF", b"AVI " + chunk(b"LIST", b"hdrl" + first + pictures(0) + sound + pictures(1) * both) + chunk(b"LIST", b"movi" + (chunk(b"01wb", b"\x80" * 800) + chunk(b"00dc", b.getvalue()) + chunk(b"02dc", b.getvalue()) * both) * 10 * secs))


def wav(secs, hz=22050):
    n = hz * 2 * secs
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, hz, 2 * hz, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


def bmp(w, h):
    rows = b"".join(bytes((x * 9 & 255, y * 7 & 255, 160)[k] for x in range(w) for k in range(3)) + bytes(-w * 3 % 4) for y in range(h))
    return b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(rows), 0, 54, 40, w, h, 1, 24, 0, len(rows), 0, 0, 0, 0) + rows


def png(w, h):
    """only its beginning, with four bytes a pixel"""
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sIIBBBBBI", 13, b"IHDR", w, h, 8, 6, 0, 0, 0, 0) + struct.pack(">I4s", 9999, b"IDAT") + b"\x78\x9c" + bytes(999)


def jpeg(how, parts):
    """only its beginning"""
    return b"\xff\xd8\xff" + struct.pack(">BHBHHB", how, 8 + 3 * parts, 8, 16, 16, parts) + b"\x01\x11\x00" * parts + b"\xff\xd9"


def book(chapters, paragraphs):
    text = "Once upon a time there was a player that everybody could read. "
    return "\n".join(line for c in range(chapters or 1) for line in ([f"## Chapter {c + 1}", ""] if chapters else []) + [text * 5, ""] * paragraphs).encode()


def whole(files):
    """with the folders they are in"""
    return {**{"/" + "/".join(p.strip("/").split("/")[:i]): None for p in files for i in range(1, len(p.strip("/").split("/")))}, **{p.rstrip("/"): c if p[-1] != "/" else None for p, c in files.items()}}


def when(day, minute=0):
    """as FAT writes it"""
    return ((day.year - 1980) << 9 | day.month << 5 | day.day) << 16 | (minute // 60 << 11 | minute % 60 << 5)


RUNS = (HERE.parent / "VERSION").read_text().strip()


def update(version="250.0.0", kb=300, news=("Copy songs by cable", "Books read faster"), **head):
    """a file with a version (tools/mkupdate.py): the boot loader starts none of these. head: what its first sector says instead"""
    body = image.joined([("NOCLOAD BIN", b"pG"), ("NOTHING BIN", bytes(kb << 10))])
    return mkupdate.head(body, version, news, **head) + body


def places():
    """The two places for new versions in front of the disk: PLACES. There is nothing in them, or the version that runs, or a part of that has gone bad"""
    for name, there in ("none", b""), ("one", update(RUNS)), ("damaged", update(RUNS)[:-512] + b"\1" * 512):
        (D / f"{name}.places").write_bytes(there.ljust(mkupdate.MOST * 2 * 512, b"\0"))


TALE = "</p><p>".join(test_book.LONG)  # some 60 KB in all of them
OWN_FILES = {"/Music/B/b.wav": wav(5), "/Books/A/1.txt": book(2, 4)}
CARDS = {  # name: (MB, {path: bytes})
    "none": (40, {}),
    "photos": (40, {"/Photos/A/1.bmp": bmp(200, 150), "/Photos/A/2.jpg": b"\xff\xd8\xff" + bytes(99), "/Photos/A/3.jpg": jpeg(0xc9, 3), "/Photos/A/4.jpg": jpeg(0xc0, 4), "/Photos/A/5.jpg": b"RIFF\x64\0\0\0WEBPVP8 " + bytes(99)}),
    "wide photos": (40, {"/Photos/1.png": png(40000, 9), "/Photos/2.png": png(5000, 9), "/Music/A/one.wav": wav(60)}),  # too large; one that has no room beside a song
    "many": (40, {f"/Photos/A/{n}.bmp": bmp(8, 8) for n in range(100, 1200)}),
    "books": (40, {"/Books/A/1.txt": b"# A book\n\n" + book(5, 4), "/Books/A/2.txt": book(0, 3), "/Books/A/3.txt": b"\n" * 999, "/Books/A/4.txt": book(0, 9000), "/Books/A/5.txt": book(0, 900)}),
    "epubs": (40, {"/Books/1.epub": test_book.packed(test_book.epub({f"{i}.xhtml": f"<h1>Chapter {i}</h1><p>{TALE}</p>" for i in range(1, 30)})),
                   "/Books/2.epub": test_book.packed(test_book.epub({"1.xhtml": '<img src="1.jpg"/>'})), "/Books/3.epub": test_book.locked(), "/Books/4.epub": test_book.locked()[:-99],
                   "/Books/5.epub": test_book.packed(test_book.epub({f"{i}.xhtml": "<p>x</p>" for i in range(1500)})), "/Music/A/one.wav": wav(60)}),
    "songs": (100, {"/Music/A/one.wav": wav(600), "/Music/A/two.wav": wav(5), "/three.wav": wav(5), "/REC/MEMO0003.WAV": wav(9)}),
    "alarms": (100, {"/Music/A/one.wav": wav(600), "/Music/A/two.wav": wav(5), "/Music/B/three.wav": wav(5), "/A02OS.ALM": alm(wake("6:15", WEEKDAYS, tune=BELLS, on=0), wake("7:00", EVERY, song=1, rise=1), wake("7:30", 96, song=2),
        wake("8:00", WEEKDAYS, tune=RISING, later=1), wake("9:30", day=moment("2026-12-30 00:00") // 1440, tune=BEEPS), wake("22:45", day=moment("2026-12-29 00:00") // 1440, tune=NOCTURNE), songs=[("/Music/A", "one.wav"), ("/Music/A", "gone.wav")], nap=moment("2026-12-29 19:20"))}),
    "each sound": (40, {"/REC/MEMO0099.WAV": wav(2), "/A02OS.ALM": alm(*(wake(f"{h}:{i}0", tune=i, day=moment(f"2026-12-{d} 00:00") // 1440)
        for h, d in ((7, 30), (20, 29)) for i in range(6)), *(wake(f"{h}:00", song=1, day=moment(f"2026-12-{d} 00:00") // 1440) for h, d in ((8, 30), (21, 29))), songs=[("/REC", "MEMO0099.WAV")])}),
    "most alarms": (40, {"/A02OS.ALM": alm(*(wake(f"{h}:10", on=0) for h in range(24)))}),
    "a week of alarms": (40, {"/A02OS.ALM": alm(*(wake(f"{6 + i}:00", 1 << i) for i in range(7)))}),
    "greetings": (40, {"/A02OS.ALM": alm(*(wake(f"{h}:00", EVERY, tune=(BELLS, RISING, BEEPS, NOCTURNE)[i // 2]) for i, h in enumerate((1, 3, 7, 9, 13, 15, 19, 21))))}),
    "tagged": (40, {f"/Music/{n}.mp3": id3v2(dict(title=f"Song {n}", artist=f"Band {n % 7}", album="A single" if n == 1 else f"Record {n % 9}", genre=("Rock", "Pop")[n % 2])) for n in range(1, 60)}),
    "typed": (40, {"/ab.txt": b"x", "/con1.txt": b"x", "/x.txt": b"x", "/x1.txt": b"x", "/" + "z" * 251 + ".txt": b"x"}),
    "lists": (60, {"/Music/A/one.wav": wav(600), "/Music/A/one.lrc": b"[00:00.50]La la la\n", "/Music/A/two.wav": wav(5), "/Music/Favorites.m3u8": b"A/two.wav\n", "/Music/gone.m3u": b"nothing.mp3\n"}),
    "steps": (60, {"/A02OS.STP": days.made(*WEEKS(5900), (days.place(TODAY, 0), days.day(TODAY, 7970)), (days.WISHES, days.wish(5)), *((days.walk_place(n, 0), days.walk(
        n, days.number(TODAY - datetime.timedelta(9 - n)) * 86400 + 36000, secs, steps, secs, meters)) for n, secs, steps, meters in ((1, 1200, 2200, 1560), (2, 3900, 7100, 5040), (3, 1500, 3000, 2130))))}),
    "proud": (60, {"/A02OS.STP": days.made(*WEEKS(9000), (days.place(TODAY - datetime.timedelta(13), 0), days.day(TODAY - datetime.timedelta(13), 10500)), (days.place(TODAY, 0), days.day(TODAY, 7970)), (days.WISHES, days.wish(5, bits=32)))}),
    "pulse": (60, {"/A02OS.PUL": pulses.made(0x3ff, len(pulses.NAMES) + 9)}),
    "empty": (60, {}),
    "hollow": (40, {"/Music/Full/a.wav": wav(1), "/Music/Empty/": b"", "/Photos/Full/a.jpg": b"\xff\xd8\xff\xd9", "/Photos/Empty/": b"", "/Videos/Full/a.amv": b"RIFF", "/Videos/Empty/": b"", "/Books/Full/a.txt": b"Once", "/Books/Empty/": b""}),
    "loose": (40, {"/a.wav": wav(5), "/Photos/a.jpg": b"\xff\xd8\xff\xd9", "/Videos/a.amv": b"RIFF", "/Books/a.txt": b"Once"}),
    "few": (40, {f"/{what}/{folder}/{n}{end}": b"Once" for what, end in (("Music", ".wav"), ("Photos", ".jpg"), ("Videos", ".amv"), ("Books", ".txt")) for folder, n in (("One", 1), ("Two", 1), ("Two", 2), ("All/A", 1), ("All/B", 2))}),
    "letter": (40, {"/Videos/a.txt": b"Once", "/Books/a.pdf": b"%PDF"}),
    "beside": (40, {"/a.wav": wav(5), "/Music/A/a.wav": wav(5), "/Photos/a.jpg": b"\xff\xd8\xff\xd9", "/Photos/A/a.jpg": b"\xff\xd8\xff\xd9", "/Videos/a.amv": b"RIFF", "/Videos/A/a.amv": b"RIFF", "/Books/a.txt": b"Once",
                    "/Books/A/a.txt": b"Once"}),
    "crowd": (40, {**{f"/Music/{chr(65 + i)}'s band/1.wav": wav(1) for i in range(22)}, "/x.wav": wav(1), "/REC/MEMO0003.WAV": wav(2)}),
    "bad": (40, {"/Music/A/a.mp3": b"no song at all " * 999, "/Music/A/b.mp3": b"neither " * 999}),
    "full": (34, {"/Music/A/a.wav": wav(1), "/fill.bin": bytes(65 << 19)}),
    "memos": (40, {}),
    "months": (40, {}),
    "1501": (40, {f"/REC/MEMO{n:04}.WAV": wav(1)[:100] for n in range(1, 1502)}),
    "dated": (40, {}),
    "talks": (100, {}),
    "heavy": (40, {"/Music/A/one.mp3": (b"\xff\xfb\x90\xc4" + bytes(413)) * 2300}),  # silence
    "big": (8000, {}),
    "names": (40, {"/Music/Music/Alarm.wav": wav(5), "/Music/Settings/Radio.wav": wav(5)}),
    "theme": (40, {"/Music/A/a.wav": wav(1), "/Style/theme.txt": b"accent = #ff8800\n"}),
    "long": (40, {"/Music/" + "/".join(c * 60 for c in "ABCDEF") + "/a.wav": wav(1)}),
    "odd": (40, {}),
    "large": (40, {}),
    "roomy": (40, {}),
    "9999": (40, {"/REC/MEMO9999.WAV": wav(1)}),
    "files": (100, {"/Books/": b"", "/Music/A/one.wav": wav(600), "/Music/A/two.wav": wav(5), "/Style/x.txt": b"x", "/REC/MEMO0001.WAV": wav(1), "/Radio.txt": b"* 100.0\n"}),
    "films": (40, {"/Videos/A/1.avi": film(1, 60), "/Videos/A/2.avi": film(0x55, 10), "/Videos/A/3.avi": b"RIFF", "/Videos/A/4.avi": film(1, 20, True), "/Videos/A/5.avi": film(1, 60, True, 128, 160)}),
    "newer": (40, {"/Nocturne-250.0.0.nocturne": update(kb=1200)}),
    "same": (40, {"/Nocturne.nocturne": update(RUNS)}),
    "half": (40, {"/Nocturne-250.0.0.nocturne": update()[:99 << 10]}),
    "others": (40, {"/Nocturne-250.0.0.nocturne": update(player=b"A07")}),
    "later": (40, {"/Nocturne-250.0.0.nocturne": update(format=2)}),
    "huge": (40, {"/Nocturne-250.0.0.nocturne": update(kb=2200)}),
    "list": (100, {"/Radio.txt": "".join(f"* {(890 + i) // 10}.{i % 10}\n" for i in range(40)).encode()}),
}
DEEP = "/".join([""] + ["D" * 60] * 5)
ADDED = {  # what other programs do not make: {path: more about it}
    "odd": {"/broken": {}, **{DEEP[:61 * n]: {} for n in range(1, 6)}, "/both.txt": {"data": b"1", "attr": 0x23}, "/hidden.txt": {"data": b"1", "attr": 0x22},
            "/only read.txt": {"data": b"1", "attr": 0x21}, "/twin.txt": {"data": b"1"}, "/TWIN.TXT": {"data": b"1", "twin": True}},
    "talks": {"/Music": {}, "/Music/Podcasts": {}, "/Music/Podcasts/1.wav": {"data": wav(4500, 8000)[:44], "size": 4500 * 16000 + 44}, "/Music/Podcasts/2.wav": {"data": wav(5)}},
    "dated": {"/Photos": {}, "/Photos/A": {}, **{f"/Photos/A/IMG_2026{m:02}28.bmp": {"data": bmp(8, 8), "time": when(datetime.date(2026, m, 28))} for m in range(1, 13)}},
    "months": {"/REC": {}, **{f"/REC/MEMO{12 * (y - 2026) + m:04}.WAV": {"data": wav(1), "time": when(datetime.date(y, m, 28), 1100)} for y in (2026, 2027) for m in range(1, 13)}},
    "memos": {"/REC": {}, "/REC/MEMO0001.WAV": {"data": wav(9), "time": 0}, **{f"/REC/MEMO{n:04}.WAV": {"data": wav(9), "time": when(TODAY - datetime.timedelta(ago), 1100)} for n, ago in ((2, 500), (3, 30), (4, 2), (5, 1))},
              "/REC/MEMO0004.MRK": {"data": b"0:00:02 MARK 1\n"}, "/REC/MEMO0005.MRK": {"data": b"0:00:02 MARK 1\n0:00:05 MARK 2\n"}},
    "large": {"/names": {}, "/names/*": {"data": b"1"}, "/names/a.txt": {"data": b"1"}, "/films": {}, "/films/a.avi": {"data": b"1", "size": 5 << 30}, "/films/b.avi": {"data": b"1"}, "/much.wav": {"data": b"1", "size": 200 << 20}},
}
WALKS.update((name, way) for name, *way in [*files_ways(), *computer_ways(), *version_ways()])
# every month and every day, long and short, and what rings today and tomorrow beside its sound: in all languages
DATES = "clock, dates", "recorder, dates", "files, dates", "photos, days", "alarms, each sound", "alarms, the radio's tape"


def from_the_air(text):
    """what a station sends: some letters may be damaged on the way, up to half of a short name, and the end may still be to come"""
    most = len(text) / (2 if len(text) <= 8 else 3)
    return any(3 < len(text) <= len(sent) and sum(a != b for a, b in zip(text, sent)) <= most for sent in AIR)


def words_in(text):
    """but not those in capitals only: units, stations, kinds of files"""
    return {w for w in re.findall("[A-Za-z]{2,}", text) if not w.isupper()}


@functools.cache
def catalogue(code): return mklang.Catalogue(code).of

def words_of(code, text):
    """the Latin words in the translations of one of our texts"""
    return {w for (_, t), said in catalogue(code).items() if t == text and said for w in words_in(said)}


# Words that are on the screen and in no list, as they are the same in all languages: signs of the technique; what a station says and the headphones of
# the simulator are called; what is in the songs and books on the cards; the names of files and folders there, and those of the languages
NAMES = words_in("""MHz exFAT Nocturne   Jazz at night: Blue Hour Trio - Lantern   Flip Kitchen Speaker   Song, Band, Record, A single, La la la, New
    A book, Chapter, Once upon a time there was a player that everybody could read   tw.wav, co""")
NAMES |= words_in(" ".join(pulses.NAMES + pulses.OWN))
NAMES |= words_in("Copy songs by cable, Books read faster")  # what a new version tells of itself
NAMES |= words_in("Serif Sans")  # the two kinds of letters that a book can have
NAMES |= words_in("nce upon")  # where a chapter begins: its O is as high as two lines
NAMES |= words_in("The Old Mill Ann Example")  # what an EPUB tells of itself
NAMES |= words_in(" ".join(p for files in [*(files for _, files in CARDS.values()), *ADDED.values(), OWN_FILES] for p in files)) | words_in(" ".join(n for n, _ in mklang.NAMES.values()))
AIR = [t.encode().decode("unicode_escape").rstrip() for t in re.findall(r'"([^"\n]*)"', (HERE.parent / "os/host/rda5807.h").read_text())]  # what the stations send
AIR += [t[8:] for t in AIR]  # a name that is longer comes in two pieces
ENV = {**{k: v for k, v in os.environ.items() if k not in ("SYSTEM", "REDRAW")}, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}


def call(*a): subprocess.run([str(x) for x in a], check=True, capture_output=True, env=ENV)


def cards():
    places()
    for name, (mb, files) in CARDS.items():
        img = D / f"{name}.img"
        with open(img, "wb") as f:
            f.truncate(mb << 20)
        call("mkfs.fat", "-F", "16" if name == "full" else "32", img)
        put = []
        for i, (path, what) in enumerate((p, w) for p, w in files.items() if p[-1] != "/"):
            (D / f"f{i}").write_bytes(what)
            put += [D / f"f{i}", path]
        if put:
            call(SIM, img, "put", *put)
        for f in put[::2]:
            f.unlink()
        for path in (p for p in files if p[-1] == "/"):
            for i in range(2, len(path.split("/"))):  # also those around it, which may be there
                subprocess.run(["mmd", "-D", "s", "-i", img, "::" + "/".join(path.split("/")[1:i])], capture_output=True, env=ENV)
    with open(D / "junk.img", "wb") as f:
        f.write(b" " * 200)
        f.truncate(60 << 20)
    call("cp", "--sparse=always", D / "songs.img", D / "new.img")
    song = wav(40)
    (D / "new").write_bytes(song[:44] + b"\1\2" * (len(song) // 2 - 22))  # a computer writes only what is different, and an empty card is full of zeros
    call(SIM, D / "new.img", "put", D / "new", "/Music/New/1.wav", D / "new", "/Music/New/2.wav")
    files_test.make(D / "large.img", "exfat", 8000, 32768)
    files_test.make(D / "roomy.img", "exfat", 476000, 131072, start=0)  # as large as the owners' cards are
    for name, files in ADDED.items():
        v = fat.Volume(fat.opened(D / f"{name}.img"))
        for path, how in files.items():
            v.add(path, **how)
        for folder in (e for e in v.tree() if e.path == "/broken"):
            v.change(folder, start=0xFFFFF0)  # far behind the end
        v.settle()
    filled = files_test.make(D / "filled.img", "fat16", 32, 2048)
    filled.leave(10 ** 9)
    filled.settle()
    for name, more in ("own", {}), ("brim", {"/Music/B/c.wav": bytes(68 << 20)}), ("taped", {"/REC/": b""}):  # the player's own storage; one that is nearly full; and one with a recording
        v = files_test.make(D / f"{name}.img", "fat32", 80, 1024, 1024, 0)
        files_test.fill(v, whole({**OWN_FILES, **more}))
        if name == "taped":
            v.add("/REC/MEMO0007.WAV", wav(9), time=0)
            v.settle()


def system():
    """An image with letters and languages. The Chinese and Korean letters: those of ORIGINAL, or none, as wide as they are there.
    Returns how to make another one, from the file with the languages"""
    font = None
    if os.environ.get("ORIGINAL"):
        font = next(f[2] for f in image.parse(Path(os.environ["ORIGINAL"]).read_bytes()) if f[0] == "UNICODE FON" or f[0] == b"UNICODE FON")
    font = font or b"".join(bytes(32) + bytes([14 if c >= 0x2e80 else 8]) for c in range(0x10000))
    words = mklang.make(mklang.Texts())[0]

    def write(name, words):
        files = {"UNICODE FON": font[:0x10000 * 33], "NOCLETTRART": (HERE.parent / "os/art/letters.art").read_bytes(), "NOCLANG BIN": words}
        (D / f"{name}.sys").write_bytes(mklang.small_image({n: b for n, b in files.items() if b}))
        return str(D / f"{name}.sys")
    write("all", words)
    return write, words


LOOK = int(os.environ.get("THEME", 0)) * kept.LEVELS + 6


def number(code): return image.LANGUAGES.index(code)


def habit(name):
    """The numbers of the languages that lang.h names there: AM_PM_IN, SUNDAYS_IN"""
    text = (HERE.parent / "os/src/lang.h").read_text()
    numbers = dict(re.findall(r"([A-Z]+) = (\d+)", "ENGLISH = 0" + re.search(r"enum \{ ENGLISH(.*?)\}", text)[1]))
    return {int(numbers[n]) for n in re.findall(r"1u << ([A-Z]+)", re.search(rf"#define {name} +\((.*)\)", text)[1])}


QUIET = {"chime_off": 1, "idle": 2}  # no sound at the start, which it would be too late for, and it does not switch off by itself


def speaks(file, n, **more):
    """What the registers keep when language n was chosen, and never how the time is told."""
    Path(file).write_bytes(struct.pack("<4I", *kept.pack({"vol": 12, "look": LOOK, "language": n, "clock": n in habit("AM_PM_IN"), **more}, kept.NEWEST)))
    return str(file)


def damaged(words, code, which):
    """one bit of a block is wrong: that of the codes and the system (0), the menus, of a program (from 2 on), or of the power menu behind them"""
    blocks = mklang.programs()[1] + 4  # the last one: the sentences of help.c
    at, _, _ = struct.unpack_from("<HHI", words, 8 * (number(code) * blocks + which))
    return words[:at * 16 + 40] + bytes([words[at * 16 + 40] ^ 4]) + words[at * 16 + 41:]


# ---------- walking ----------

def walk(code, name):
    """[(whether it has a translation, its places in both fonts, text)] of all texts seen on this way, and what is wrong. "A + B": two
    that stand side by side, and their place together"""
    card, steps, env = WALKS[name]
    with tempfile.TemporaryDirectory(dir=D) as d:
        img = f"{d}/card.img"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", D / f"{card}.img", img], check=True)
        env = {**ENV, **({"REDRAW": "1"} if ALL and name != "days" else {}), "TEXTS": f"{d}/texts", "KEPT": speaks(f"{d}/kept", number(code), **QUIET if "UPTIME" in env else {}), "SYSTEM": str(D / "all.sys"), **env}
        if env.get("BUILTIN"):
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", D / f"{env['BUILTIN']}.img", f"{d}/own.img"], check=True)
            env = {k: v for k, v in {"BUILTIN_WRITE": "0", **env, "BUILTIN": f"{d}/own.img"}.items() if v is not None}  # None: it can only be read
        if env.get("PLACES"):
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", D / f"{env['PLACES']}.places", f"{d}/places"], check=True)
            env = {**env, "PLACES": f"{d}/places"}
        pictures = os.environ.get("PICTURES")
        steps = re.sub(r"shot:([^,]+)\.ppm,", (lambda m: f"shot:{pictures}/{code}-{m[1].replace(' ', '-')}.ppm,") if pictures else "", steps)
        r = subprocess.run([SIM, img, steps.strip(",")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=PATIENCE, env=env)
        bad = re.findall(r"^TEXT (.*)", r.stdout, re.M)
        if "sys:1," in steps:  # nothing can be read any more, so there are no letters either
            bad = [x for x in bad if not x.startswith("a box in place")]
        if not re.search(r"^done:|POWER OFF|REBOOT|RESTART|USB RECOVERY", r.stdout, re.M):
            at = r.stdout.find("ERROR: ")  # of the address sanitizer: its first lines say where
            bad.append("the simulator stopped: " + (r.stdout[at:at + 900] if at >= 0 else r.stdout[-600:]))
        lines = (Path(d) / "texts").read_text().splitlines() if (Path(d) / "texts").exists() else []
        lines = [x.split("\t") for x in lines]
        if code != "en" and min(mklang.NAMES[code][0]) > "\u036f":  # what is put together in other letters has no Latin word but a name
            # the unit stands alone below a large number
            bad += [f'in no list: "{x[1]}"' for x in lines if x[0] == "?" and words_in(x[1]) - NAMES - words_of(code, x[2]) - words_of(code, "_ cm") and not ("ladder:" in steps and from_the_air(x[1]))]
        lines = [x for x in lines if x[0] != "?"]
        return [(known == "+", (int(a), int(b)), t) for known, a, b, t in (x for x in lines if x[0] != "&")] + [(True, (int(w), 0), f"{a} + {b}") for _, w, a, b in (x for x in lines if x[0] == "&")], bad


def checks(write, words):
    """(name, steps, environment): the way from the file to the screen, in German"""
    all_there = str(D / "all.sys")
    clock = MORE + NEXT * ENTRY["clock"] + PLAY + NEXT + "wait:300,"
    said, english = "expect:text=Musik$,expect:notext=Music,", "expect:text=Music$,expect:notext=Musik,"
    yield "in German", START + said + clock + "expect:text=Wecker$,back,wait:300,expect:text=Uhr$", {"SYSTEM": all_there}
    yield "English unless somebody chose", START + english + clock + "expect:text=Alarm$", {"SYSTEM": all_there, "KEPT": None}
    yield "nothing there", START + english + clock + "expect:text=Alarm$", {"SYSTEM": write("b", b"")}
    yield "no image at all", START + english + clock + "expect:text=Alarm$", {}
    yield "damaged", START + english + clock + "expect:text=Alarm$", {"SYSTEM": write("c", damaged(words, "de", 0))}
    yield "only that of the menus is", START + english + clock + "expect:text=Wecker$,back,wait:300,expect:text=Clock$,power,wait:300,expect:text=Ausschalten", {"SYSTEM": write("m", damaged(words, "de", 1))}
    yield "only the clock's part is", START + said + clock + "expect:text=Alarm$,back,wait:300,expect:text=Uhr$", {"SYSTEM": write("d", damaged(words, "de", 2 + mklang.programs()[0]["clockapp"]))}
    yield "only the power menu's is", START + said + "power,wait:300,expect:text=Power off$,expect:notext=Ausschalten,back,wait:300,expect:text=Musik$," + clock + "expect:text=Wecker$", {"SYSTEM": write("p", damaged(words, "de", 2 + mklang.programs()[1]))}
    yield "a language that is not there", START + english + clock + "expect:text=Alarm$", {"SYSTEM": all_there, "KEPT": 31}
    yield "cut off", START + english + SETTINGS + "expect:text=Sound$", {"SYSTEM": write("f", words[:900])}
    for every in 2, 3, 7:  # reads that fail
        yield f"every {every}th read fails", f"sys:{every}," + START + (NEXT + "wait:300,") * 3 + PLAY + "wait:300," + clock + "wait:300", {"SYSTEM": all_there}
    yield "names are no texts", START + PLAY + "expect:text=Music$,expect:text=Settings$,expect:notext=Einstellungen," + PLAY + "expect:text=Alarm$,play,wait:900,expect:text=Alarm$", {"SYSTEM": all_there, "CARD": "names"}


def check(name, steps, env):
    with tempfile.TemporaryDirectory(dir=D) as d:
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", D / f"{env.pop('CARD', 'songs')}.img", f"{d}/card.img"], check=True)
        n = env.pop("KEPT", number("de"))  # None: a player that was never used
        env = env if n is None else {**env, "KEPT": speaks(f"{d}/kept", n)}
        r = subprocess.run([SIM, f"{d}/card.img", steps.strip(",")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=PATIENCE, env={**ENV, **env})
        return [] if re.search("^done:", r.stdout, re.M) else [r.stdout[-400:]]


def chosen(write, words):
    """Settings > System > Language: at once, also beside the folders and in a program that is open; after switching off by what the registers keep, or by the
    file on the card; and English again when the settings are reset. Only languages with texts are there, each in its own letters"""
    offered = ["en", *mklang.catalogues()]
    offered = [c for c in mklang.NAMES if c in offered]
    en, de, ru = map(offered.index, ("en", "de", "ru"))
    env = {**ENV, "SYSTEM": str(D / "all.sys")}
    songs = next(v for (_, t), v in mklang.catalogues()["ru"].of.items() if t == "_ songs").replace("_", "2")  # how much is in a folder stays in memory
    there = DOWN * ROW["language"] + "expect:text=Language$,expect:text=AΩЯ$," + PLAY + "expect:screen=12,expect:on=English$,"
    russian = DOWN * (ru - en) + "expect:on=Русский$," + PLAY + "wait:300,expect:text=Язык$," + BACK + "expect:screen=6,expect:text=Система$,expect:on=Язык$," + BACK * 2
    german = UP * (en - de) + "expect:on=Deutsch$," + PLAY + "wait:300,expect:text=Sprache$," + DOWN * (en - de) + PLAY + "wait:300,expect:text=Language$,"
    round_ = DOWN * len(offered) + "expect:on=English$,"  # from the last one to the first, and so on
    for card, kept_in, steps, end in (
            ("a", "a", ON_AIR + BACK + "expect:screen=0," + NEXT * 3 + PLAY + there + russian + PREV + PLAY + MENU + "expect:text=Найти станции$", "done:"),
            ("b", "b", START + PLAY + "until:text=2 songs$," + BACK + SETTINGS + there + round_ + german + russian + f"expect:screen=0,expect:text=Музыка$,{PREV * 5}{PLAY}until:text={songs}$,{BACK}power,wait:900,play,wait:3000", "POWER OFF"),
            ("b", "b", START + "expect:text=Музыка$", "done:"),
            ("b", "c", START + "expect:text=Музыка$," + SETTINGS + DOWN * ROW["reset"] + PLAY + DOWN + PLAY + "wait:2500,expect:text=System$," + BACK * 2 + "expect:text=Music$", "done:")):
        card = D / f"chosen.{card}"
        if not card.exists():
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", D / "few.img", card], check=True)
        r = subprocess.run([SIM, card, steps], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=PATIENCE, env={**env, "KEPT": str(D / f"kept.{kept_in}")})
        if not re.search("^" + end, r.stdout, re.M):
            return [r.stdout[-400:]]
    return []


def habits(write, words):
    """The time with am and pm or 24 hours, and the day that weeks begin with, come with the language. What somebody chose instead of the usual stays"""
    names = {"am and pm": {"en", "es", "el", "ar", "zh-TW", "ko"}, "a week from Sunday on": {"en", "es", "id", "pt", "pt-BR", "he", "ar", "th", "ja", "zh-TW", "ko"}}
    if (are := {"am and pm": {image.LANGUAGES[n] for n in habit("AM_PM_IN")}, "a week from Sunday on": {image.LANGUAGES[n] for n in habit("SUNDAYS_IN")}}) != names:
        return [f"lang.h means {are}"]
    offered = [c for c in mklang.NAMES if c in ["en", *mklang.catalogues()]]
    tile, to_clock, now = 0, NEXT * ENTRY["clock"], "en"  # those of Home and More, which remember them

    def home(to):
        nonlocal tile
        way, tile = to - tile, to
        return NEXT * way + PREV * -way + PLAY

    def tells(time):  # in the title line of Home, while Music is chosen; and the first letters of the days in the calendar, behind the alarm, the watch and the timer
        nonlocal to_clock, tile
        way, to_clock = to_clock, ""
        to_music, tile = PREV * tile, 0
        return to_music + f"until:text={time}," + home(3) + way + PLAY + NEXT * 4 + "wait:300,texts," + BACK * 3

    def choose(code):
        nonlocal now
        n, now = offered.index(code) - offered.index(now), code
        return home(5) + DOWN * ROW["language"] + PLAY + DOWN * n + UP * -n + PLAY + BACK * 3

    def by_hand():  # the third thing to set, after hours and minutes
        return home(3) + PLAY * 2 + NEXT * 2 + UP + BACK * 3
    steps = START + tells("7:0")  # all this takes a few minutes
    for code, time in ("de", "19:0"), ("es", "7:0"), ("id", "19:0"), ("en", "7:0"):
        steps += choose(code) + tells(time)
    steps += by_hand() + tells("19:0") + choose("es") + tells("19:0") + choose("de") + by_hand() + choose("id") + tells("7:0")
    r = subprocess.run([SIM, "none", steps.strip(",")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=PATIENCE,
                       env={**ENV, "SYSTEM": str(D / "all.sys"), "KEPT": str(D / "kept.habits"), "CLOCK": "2026-12-30 19:05:00"})
    if not re.search("^done:", r.stdout, re.M):
        return [r.stdout[-400:]]
    weeks = ["".join(re.findall(r"\|([^\W\d])(?=\|)", line)) for line in re.findall("^texts (.*)", r.stdout, re.M)]  # what stands there twice is told once
    want = ["".join(dict.fromkeys(week)) for week in ("SMTWTFS", "MDMDFSS", "DLMMJVS", "MSSRKJS", "SMTWTFS", "MTWTFSS", "DLMMJVS", "MSSRKJS")]
    return [] if weeks == want else [f"the days of a week are {weeks}, not {want}"]


def lists(write, words):
    """Every text is in the lists, and every translation has room in its place, in all languages"""
    return mklang.problems(mklang.Texts())


def letters(write, words):
    """The pictures in letters.art are packed with the tables that the player unpacks them with: then each ends where its bytes end, and looks the same
    whatever lies behind it in the cache"""
    books = [face for size in range(3) for face in ourletters.book(size)]
    for i in range(0, len(ourletters.ART), ourletters.LETTER):
        used, _, _, box, *bits = ourletters.ART[i:i + ourletters.LETTER]
        if not used:
            continue
        plus = next((face.plus for face in books if face.first <= i // ourletters.LETTER < face.end), 0)
        if not box + plus:
            continue
        which = f"number {i // ourletters.LETTER} of os/art/letters.art"
        (one, read), (two, _) = (ourletters.unpacked(bytes([*bits[:used - 6], behind]), (box & 15) + plus, (box >> 4) + plus) for behind in (0, 255))
        if not one or not two:
            return [f"no shade in {which}: tools/mkassets.py has to make them anew"]
        if not used - 6 <= read <= used:
            return [f"{which} does not end where it should: tools/mkassets.py has to make them anew"]
        if one != two:
            return [f"{which} changes with what lies behind it: tools/mkassets.py has to make them anew"]
    return []


# In a row with one of these names stands a number, which may have so many figures: on these cards it has fewer. 88 pixels are for both, 7 for a figure
FIGURES = {"Songs": 5, "Artists": 4, "Albums": 4, "Genres": 3, "Chapters": 3, "Bookmarks": 2, "Stations": 2, "Brightness": 2}


def rooms(seen):
    """{text: the narrowest place in the body and in the bold font}"""
    out = {}
    for _, room, t in seen:
        out[t] = [min((x for x in pair if x), default=0) for pair in zip(out.get(t, (0, 0)), room)]
    out.update((t, [min(out[t][0], 88 - 7 * n), out[t][1]]) for t, n in FIGURES.items() if t in out)
    return {**out, **{t: out[like] for t, like in UNSEEN.items() if t not in out}}


def part(of):
    k, n = next((map(int, a[7:].split("/")) for a in sys.argv if a.startswith("--part=")), (1, 1))
    return of[k - 1::n]


def main():
    want = [a for a in sys.argv[1:] if not a.startswith("-") and a != "all"]
    ways = [n for n in WALKS if not os.environ.get("ONLY") or os.environ["ONLY"] in n]
    texts, there = mklang.Texts(), mklang.catalogues()
    codes = ["en", *there] if ALL else want or ["en", *(c for c in ONE_EACH if c in there)]
    if "--rooms" in sys.argv:
        codes = ["en"]
        ways = [n for n in ways if n != "alarms, each sound"]  # where a longer name has more room than it has here: the day gives way
    others = [] if want or "--rooms" in sys.argv else [c for c in there if c not in codes]
    cards()
    made = system()
    failed = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        for name, job in [] if want or os.environ.get("ONLY") or not part(["the first"]) else [*((c[0], pool.submit(check, *c)) for c in checks(*made)), ("chosen in the settings", pool.submit(chosen, *made)),
                                                                                    ("how it tells the time", pool.submit(habits, *made)), ("the letters", pool.submit(letters, *made)), ("the lists", pool.submit(lists, *made))]:
            bad = job.result()
            failed += bool(bad)
            print(f"{'FAIL' if bad else 'ok  '}  {name}" + "".join("\n      " + b for b in bad), flush=True)
        for code, jobs in [(code, [(n, pool.submit(walk, code, n)) for n in ways if code in codes or n in DATES]) for code in part(codes + others)]:
            seen, bad = [], {}
            for name, job in jobs:
                found, wrong = job.result()
                seen += [(known or name == "reset", room, t) for known, room, t in found]  # that one ends in English
                for w in wrong:
                    bad.setdefault(w, []).append(name)
            shown = {t for _, _, t in seen}
            bad.update((f'in no list: "{t}"', []) for t in shown - set(texts.of) if " + " not in t and words_in(t) - NAMES)
            if code == "en" and len(ways) == len(WALKS):
                bad.update((f"never seen: {t}", []) for t in texts.of if t not in shown and t not in UNSEEN and not any(t in soon for soon in mklang.SOON.values()))
            if code != "en":
                bad.update((f"{t}: {what}", []) for t, what in mklang.faults(texts, there[code], mklang.rooms_of()))
                words = {t for (s, t), v in there[code].of.items() if v and v != t} - {t for (s, t), v in there[code].of.items() if v == t}
                bad.update((f"has a translation, but appears in English: {t}", []) for known, _, t in seen if not known and t in words)
            if "--rooms" in sys.argv:
                lines = [f"{t} = {a} {b}" for t, (a, b) in rooms(seen).items() if (a or b) and (t in texts.of or " + " in t)]
                (mklang.LANG / "rooms.txt").write_text("# How wide the narrowest place of each text is, in pixels, in the body and in the bold font; 0 = it never appears in that one, or not in a place\n"
                                                       "# of its own. A + B: two texts that share a line, and the place for both together. Made by sim/lang_test.py --rooms\n" + mklang.plain("\n".join(sorted(lines, key=lambda x: x.rsplit(" = ", 1)[0]))) + "\n")
            failed += bool(bad)
            print(f"{'FAIL' if bad else 'ok  '}  {code:6} {len(shown & set(texts.of))} of {len(texts.of)} texts" + (f", {n} still in English" if code != "en" and (n := len(there[code].missing(texts))) else "") + "".join(f"\n      {b}" + (f" [{where[0]}{f', and {len(where) - 1} more' if where[1:] else ''}]" if where else "") for b, where in bad.items()), flush=True)
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
