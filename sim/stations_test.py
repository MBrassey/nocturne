#!/usr/bin/env python3
"""The radio's stations: the search through the whole band in several places, the list, its file in the player or on a card, the
regions; and random keys on all of its screens. stations_test.py [part of a name]"""
import os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import fat
from tape_test import Tape, disk, get as raw, tapes
HERE = Path(__file__).resolve().parent
SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
MODEL = (HERE.parent / "os/host/rda5807.h").read_text()
PLACE = {p: [int(x) // 100 for x in re.findall(r"\{ (\d{5,6}), \d+, \"", re.search(rf"fm_{p}\[\] = \{{(.*?)\{{ 0 \}}", MODEL, re.S)[1])] for p in ("home", "city", "america", "japan", "far")}
FIRST = "Radio stations (?). * = favorite\r\n"
HOME = FIRST + "88.3 +++ WAVE 88\r\n91.5 ++ \r\n101.9 ++++ NIGHT FM\r\n107.1 ++++ 107.1\r\n"
RADIO = "next,wait:120," * 4 + "play,wait:300,expect:screen=10,"
ON = "wait:3500,ladder:700," + RADIO + "wait:4000,"
LIST = "down,wait:300,expect:screen=12,"
MENU = "m,wait:200,expect:screen=12,"
OFF = "power,wait:300,play,wait:5000"
FIND = LIST + "play,wait:300,expect:text=Finding stations,"  # with an empty list
AGAIN = "m,wait:150,play,wait:300,expect:text=Finding stations,"  # from the first row of the list


def sim(img, steps, **env):
    """a variable that is None: without it"""
    env = {**ENV, **{k: str(v) for k, v in env.items() if v is not None}}
    r = subprocess.run([SIM, img, steps.strip(",")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    return r.stdout


def listed(data):
    """the list as the player reads it: from the copy that is whole, without what fills that up"""
    def whole(c): return len(c) == 2048 and c[16:17].islower() and c[16] == c[-3]
    if not whole(data[:2048]) and whole(data[2048:4096]): data = data[2048:]
    text = data.decode(errors="replace")
    again = text.find("\nRadio stations")
    text = text[:again + 1] if again >= 0 else text
    return re.sub(r" +[a-z]\r\n$", "", re.sub(r"^(Radio stations \()[a-z]", r"\1?", text))


def mtools(tool, img, *a): return subprocess.run([tool, "-i", img, *a], capture_output=True, env=ENV, input=b"").stdout
def data(img): return mtools("mcopy", img, "::/Radio.txt", "-") if img.endswith("own.img") else raw(img, "/Radio.txt")
def get(img): return listed(data(img))
def freqs(text): return [round(float(x) * 10) for x in re.findall(r"^(?:\* )?(\d+\.\d) ", text, re.M)]


def fill(d, img, files):
    for path, what in files:
        Path(f"{d}/x").write_bytes(what.encode() if isinstance(what, str) else what)
        if img.endswith("own.img"):
            for i in range(1, path.count("/")): mtools("mmd", img, "::" + "/".join(path.split("/")[:i + 1]))
            mtools("mcopy", img, f"{d}/x", "::" + path)
        else:
            subprocess.run([SIM, img, "put", f"{d}/x", path], check=True, capture_output=True, env=ENV)
    return img


def card(d, *files):
    img = f"{d}/c.img"
    with open(img, "wb") as f: f.truncate(100 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", img], check=True, capture_output=True)
    return fill(d, img, files)


def own(d, *files):
    """the storage of the player itself, formatted as it is there"""
    img = f"{d}/own.img"
    with open(img, "wb") as f: f.truncate(200 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", img], check=True, capture_output=True)
    return fill(d, img, files)


def roomy(d, *files):
    """..with as much room and clusters as large as there: in small ones a recording would have too much to write down"""
    disk(f"{d}/own.img", True)
    return fill(d, f"{d}/own.img", files)


def built_in(img, **env): return {"BUILTIN": img, "BUILTIN_WRITE": 0, "FLASHWRITE": 18000, **env}


CHECKS = []


def check(name, steps, *ok, before=(), then=None, on_card=False, place=own, end="^done:|POWER OFF", **env):
    """ok: functions that look at the storage and what the simulator said, or the text that the list has to be then. The list is kept in
    the player, which has no card in it, or, if it cannot write there, on_card"""
    def f(d):
        img = (card if on_card else place)(d, *before)
        if then: then(img)
        out = sim(img, steps, **{"REDRAW": 1, **env}) if on_card else sim("none", steps, **built_in(img, REDRAW=1, **env))
        bad = [] if re.search(end, out, re.M) else [out[-400:]]
        for o in ok:
            r = o(img, out) if callable(o) else get(img) == o or f"the list is {get(img)!r}"
            if r is not True: bad.append(r)
        return bad
    CHECKS.append((name, f))


def there(place, *more): return lambda img, out: sorted(freqs(get(img))) == sorted({*PLACE[place], *more}) or f"{freqs(get(img))} and not {PLACE[place]}"


# ---- finding them
check("all, with their names", ON + FIND + "wait:15000,expect:text=Names,wait:21000,expect:text=NIGHT FM$,expect:text=Listen,back,wait:300,expect:screen=10,expect:khz=88300,expect:wired", HOME)
check("a station's page says who it is, and how it comes in", ON + FIND + "wait:36000,expect:text=NIGHT FM$,forget,next,wait:300,expect:text=WAVE 88$,expect:text=Good signal$,down,wait:200,"
      "expect:text=At the top of the list$,down,wait:200,expect:text=Can be found again$,back,wait:300,down,wait:200,forget,next,wait:300,expect:text=91.5 MHz$,expect:text=Weak signal$,expect:notext=WAVE 88")
check("a city", "fm:city," + ON + FIND + "wait:26000,expect:text=23 stations,wait:70000,expect:light,wait:20000,volup,wait:1500,back,wait:300,expect:screen=10,expect:wired", there("city"),
      lambda i, o: get(i).count("\n") == 24 and "\r\n88.0 ++++ SUNRISE\r\n" in get(i) and "S\xdcD" in get(i) or get(i))
check("America, noticed by itself", "fm:america," + ON + FIND + "wait:60000,back,wait:300," + MENU + "expect:text=America", there("america"))
check("Europe, noticed as well", "fm:city," + ON + FIND + "wait:40000,back,wait:300," + MENU + "expect:text=Europe")
check("four are too few for that", ON + FIND + "wait:36000,back,wait:300," + MENU + "expect:text=Auto")
JAPAN = MENU + "down,wait:120," * 4 + "play,wait:300,expect:on=Automatic$,m,wait:200,expect:text=76 to 95 MHz$,play,wait:300,expect:text=Japan$,back,wait:300,expect:screen=10,"
check("Japan", "fm:japan,wait:3500,ladder:700," + RADIO + "wait:15000," + JAPAN + "wait:3000," + FIND + "wait:30000,back,wait:300,expect:wired", there("japan"))
check("far from everything", "fm:far," + ON + "wait:20000,expect:air=3," + FIND + "wait:50000", there("far"))
for us in 3000, 15000, 22000: check(f"..with {us // 1000} ms for a strip of a picture", "fm:far," + ON + "wait:20000,expect:air=3," + FIND + "wait:50000", there("far"), DRAW=us)
check("nothing without an antenna", "wait:3500," + RADIO + "wait:12000," + FIND + "wait:13000,expect:screen=10,expect:text=Plug in headphones$,expect:quiet,ladder:700,wait:4000,expect:khz=88300", lambda i, o: not get(i) or get(i))
# ---- once more, elsewhere
STAR = MENU + "down,wait:120,down,wait:120,play,wait:200,expect:text=Yes$,back,wait:200,"
check("favourites stay, the others are looked for anew", ON + FIND + "wait:36000,back,wait:200," + STAR + "fm:city," + LIST + AGAIN + "wait:60000,back,wait:200", there("city", 883),
      lambda i, o: get(i).startswith(FIRST + "* 88.3 +++ WAVE 88\r\n87.6 ") or get(i))
check("stopped on the way", ON + FIND + "wait:36000,fm:city,expect:screen=12," + AGAIN + "wait:4000,back,wait:900,expect:screen=12,expect:text=Listen,expect:wired,back,wait:300,expect:screen=10,expect:khz=88300",
      lambda i, o: set(PLACE["home"]) <= set(freqs(get(i))) and 5 <= len(freqs(get(i))) < 14 or get(i))
check("stopped before the first", ON + FIND + "back,wait:900,expect:screen=10,expect:khz=88300,wait:300,expect:wired", lambda i, o: not get(i) or get(i))
check("any button ends the look for names", ON + FIND + "wait:15000,expect:text=Names,down,wait:300,expect:text=Stations,forget,wait:6000,expect:notext=Names,play,wait:900,expect:screen=10,expect:wired")
TROUBLE = {"headphones pulled out": "ladder:837,wait:900,expect:quiet,ladder:700,wait:300,expect:quiet,", "the chip is gone": "fm:gone,wait:6000,expect:air=5,fm:back,",
           "the chip forgets everything": "fm:dip,wait:4000,", "power menu and back": "power,wait:300,m,wait:200,play,wait:900,", "the card is out": "cardout,wait:4000,cardin,wait:4000,"}
for name, trouble in TROUBLE.items():
    over = name in list(TROUBLE)[:2]  # that ends it; the others it does not even notice
    check("while it searches: " + name, ON + FIND + "wait:3000," + trouble + ("expect:screen=10,play,wait:4000,expect:khz=88300,expect:wired" if over else "wait:40000,back,wait:200,expect:screen=10,expect:wired"),
          *([] if over else [there("home")]), on_card="card" in name)
    check("while it asks for names: " + name, ON + FIND + "wait:15000,expect:text=Names," + trouble + ("expect:screen=12,play,wait:4000,expect:screen=10,expect:wired" if over else "wait:20000,back,wait:200,expect:screen=10,expect:wired"),
          there("home"), on_card="card" in name)
# It plays out loud, and then headphones connect: the speaker is silent before anything is drawn (sim.c looks at each picture)
for ms in (0, 20, 40):
    check(f"headphones connect while it plays out loud, {ms} ms later", "btaway:1,fm:city,wait:3500,ladder:700,next,wait:200,play,wait:9000,back,wait:300," + "next,wait:120," * 3
          + f"play,wait:4300,expect:screen=10,ladder:837,wait:1500,expect:text=Plug in headphones$,play,wait:{900 + ms},expect:speaker,btaway:0,btcall,wait:3000,expect:bt=5,expect:headphones,"
          + "expect:text=Connected$", BTPAIRED=1)
check("a key on Bluetooth headphones meanwhile", "wait:3500,ladder:700,next,wait:150,play,wait:4500,expect:bt=5,back,wait:300," + "next,wait:120," * 3 + "play,wait:4300," + FIND
      + "wait:3000,btkey:46,wait:900,expect:screen=10,expect:air=0,btkey:46,wait:3000,expect:khz=88300,expect:headphones,expect:screen=10", BTPAIRED=1)
# ---- the list
LINES = FIRST + "* 95.1 ++ KLASSIK\r\n* 101.9 ++++ NIGHT FM\r\n88.3 +++ WAVE 88\r\n91.5 ++ \r\n107.1 ++++ \r\n"
OLD = dict(before=[("/Radio.txt", LINES)])
check("choosing", ON + LIST + "m,wait:150,play,wait:1500,expect:screen=10,expect:khz=101900,expect:text=NIGHT FM$,expect:wired," + LIST + "down,wait:100,down,wait:100,play,wait:1500,expect:khz=91500", LINES, **OLD)
check("a favourite more, and one less", ON + LIST + "next,wait:200,expect:text=Remove,down,wait:120,play,wait:200,expect:text=Yes$,back,wait:200,expect:text=WAVE 88$,down,wait:120,next,wait:200,down,wait:120,play,wait:200,expect:text=No$,back",
      FIRST + "* 88.3 +++ WAVE 88\r\n* 101.9 ++++ NIGHT FM\r\n91.5 ++ \r\n95.1 ++ KLASSIK\r\n107.1 ++++ \r\n", **OLD)
REMOVE = "next,wait:200,m,wait:200,play,wait:400,expect:screen=9,expect:text=It comes back with the next search$,"
SURE = "down,wait:200,play,wait:400,expect:text=Removed$,"
check("removed", ON + LIST + REMOVE + "expect:text=WAVE 88$,expect:text=Keep it$,expect:text=Remove it$," + SURE + "expect:screen=12,expect:notext=WAVE 88,play,wait:1500,expect:khz=91500", LINES.replace("88.3 +++ WAVE 88\r\n", ""), **OLD)
check("..and right after it the next", ON + LIST + REMOVE + SURE + REMOVE + "expect:text=91.5 MHz$," + SURE + "play,wait:1500,expect:khz=107100", LINES.replace("88.3 +++ WAVE 88\r\n91.5 ++ \r\n", ""), **OLD)
check("..but not by one button, nor without the question", ON + LIST + REMOVE + "next,wait:200," * 12 + "expect:screen=9,play,wait:400,expect:screen=12,expect:text=Remove$,play,wait:400,expect:screen=9,back,wait:400,expect:screen=12,"
      "expect:text=Can be found again$,back,wait:300,expect:text=WAVE 88$,wait:500", LINES, **OLD)
check("the last in the list is removed", ON + LIST + "down,wait:120,down,wait:120," + REMOVE + "expect:text=107.1 MHz$," + SURE + "play,wait:1500,expect:khz=91500", LINES.replace("107.1 ++++ \r\n", ""), **OLD)
check("the only one is removed", ON + LIST + REMOVE + SURE + "expect:text=No stations yet$,wait:500", FIRST, before=[("/Radio.txt", "88.3")])
check("the dial finds the favourite's name", ON + "fwd,rwd,wait:300,expect:text=WAVE 88$", **OLD)
check("a name that is heard is remembered", ON + "wait:36000", LINES, before=[("/Radio.txt", LINES.replace("WAVE 88", ""))])
check("a favourite without a list", ON + "wait:3000," + STAR + LIST + "expect:text=88.3$,wait:3000,expect:text=WAVE 88$,wait:30000", FIRST + "* 88.3 +++ WAVE 88\r\n")
check("it is full", ON + STAR + "wait:900", lambda i, o: len(freqs(get(i))) == 40 and "* 88.3" in get(i) and "89.0" not in get(i) or get(i),
      before=[("/Radio.txt", "".join(f"{(890 + i) // 10}.{i % 10} {'+' * (1 + (i > 0))}\n" for i in range(40)))])
check("full of favourites", ON + MENU + "down,wait:120,down,wait:120,play,wait:200,expect:text=The list is full", before=[("/Radio.txt", "".join(f"* {(890 + i) // 10}.{i % 10}\n" for i in range(40)))])
check("written on a computer", ON + LIST + "expect:text=Zo\xe9 \xdcber$,expect:text=101.9$,expect:text=???$", before=[("/Radio.txt", "\ufeffmine:\n* 101,9 Zo\xe9 \xdcber alles\n\n  89.0\t日本語\nfoo\n999\n".encode())])
def brimful(img):
    """there is just room up to the second copy, and a list from long ago lies there"""
    v = fat.Volume(fat.Sparse(img))
    v.check()
    v.add("/fill.bin", b"", size=(v.free - 2048 // v.size + 1) * v.size)
    v.settle()
    for c in range(2, v.clusters + 2):
        if not v.fat(c):
            v.put(v.at(c), (b"99.9 ++++ LONG AGO\r\n" * (v.size // 20 + 1))[:v.size])


for where in 0, 1:
    check(f"written on a computer, and no room for more, {'on the card' if where else 'in the player'}", ON + "wait:2000," + STAR + "wait:900,expect:wired", lambda i, o: get(i).startswith("* 101,9 Mine") and "LONG AGO" not in get(i) or get(i),
          before=[("/Radio.txt", "* 101,9 Mine\n" + "# nothing\n" * 48), ("/A02OS.CFG", bytes(2048))], then=brimful, on_card=where)
check("nonsense", ON + LIST + "expect:text=No stations yet", before=[("/Radio.txt", bytes(range(256)) * 40)])
check("a folder of that name", ON + STAR + "wait:1000," + LIST + "expect:text=88.3$", before=[("/Radio.txt/x", "x")])
# ---- with and without a card
NOCARD = "cardout," + ON + FIND + "wait:36000,expect:text=WAVE 88$,"
check("without a card it is kept while the player is on", NOCARD + "back,wait:200,play,wait:200,back,wait:300,expect:screen=0,wait:500,play,wait:4000,expect:screen=10," + LIST + "expect:text=WAVE 88$", on_card=True)
check("..and is on the card when there is one", NOCARD + "cardin,wait:4000", HOME, on_card=True)
check("both lists come together", NOCARD + "cardin,wait:4000", HOME.replace("* = favorite\r\n", "* = favorite\r\n* 95.1 ++ KLASSIK\r\n* 101.9 ++++ NIGHT FM\r\n").replace("\r\n101.9 ++++ NIGHT FM", ""),
      before=[("/Radio.txt", "* 101.9 ++++\r\n* 95.1 ++ KLASSIK\r\n")], on_card=True)
check("a card that is locked: its list is known", "readonly:2,cardout,wait:2000,cardin," + ON + LIST + "expect:text=NIGHT FM$", before=[("/Radio.txt", "* 101.9 ++++ NIGHT FM\r\n")], on_card=True)
check("a card that can only be read", ON + "readonly:1," + FIND + "wait:80000,expect:text=WAVE 88$,expect:wired,back,wait:300,back,wait:300,expect:screen=10,expect:wired", lambda i, o: not get(i) or get(i), on_card=True)
check("the program cannot be read", "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:500,expect:screen=0,expect:air=0,expect:text=Can't open: try again,wait:3000,expect:quiet", NOPROGRAM=1)
# ---- the other pages
check("reception", ON + MENU + "m,wait:150,play,wait:3000,expect:text=Good$,expect:text=Go where the curve is highest$,expect:text=Fine-tune$,forget,next,wait:3500,expect:khz=91500,wait:900,expect:text=Weak$,down,wait:300,expect:khz=91400,m,wait:300,expect:khz=91500,wait:65000,expect:light,"
      "back,wait:300,expect:text=Signal,back,wait:300,expect:screen=10")
check("..without headphones", ON + MENU + "m,wait:150,play,wait:2050,ladder:837,wait:1500,expect:text=Paused$,expect:text=Plug in headphones as the antenna$,expect:text=Go on$,expect:notext=No signal,"
      "ladder:700,wait:900,forget,play,wait:2500,expect:air=3,expect:text=Good$,expect:text=Go where the curve is highest$,expect:notext=Paused")
check("..has the buttons of the radio's screen", ON + MENU + "m,wait:150,play,wait:2000,fwd,wait:300,expect:khz=88400,rwd,wait:300,expect:khz=88300,play,wait:400,expect:air=0,m,wait:300,expect:khz=88400,expect:text=88.4 MHz$,"
      "next,wait:4500,expect:air=3,expect:khz=91500")
check("..and says when the radio does not answer", ON + MENU + "m,wait:150,play,wait:2000,fm:gone,wait:9000,expect:text=No answer$,expect:text=Try again$,fm:back,wait:300,forget,play,wait:4000,expect:text=Good$,expect:notext=No answer")
check("..opened while it is paused, without volume buttons", ON + "play,wait:300,expect:air=0," + MENU + "m,wait:200,play,wait:2500,expect:screen=12,expect:air=3,expect:wired,next,wait:3500,expect:khz=91500", NOVOL=1)
check("sleep", ON + MENU + "down,wait:120," * 3 + "expect:on=Off$,play,wait:300,expect:on=15 min$,play,wait:300,expect:on=30 min$,play,wait:300,expect:on=60 min$,play,wait:300,expect:on=Off$")
check("a region without this station", ON + "next,wait:3500,next,wait:7000,expect:khz=101900," + JAPAN + "wait:9000,expect:air=3,expect:khz=88300")
check("back from Japan", "fm:japan,wait:3500,ladder:700," + RADIO + "wait:15000," + JAPAN + "wait:6000," + MENU + "down,wait:120," * 4 + "play,wait:200,down,wait:120,play,wait:200,expect:text=Auto,back,wait:4000,expect:air=3")
check("no station of the new region while it is paused", ON + "next,wait:3500,next,wait:7000,expect:khz=101900,play,wait:300," + JAPAN + "expect:text=No station$,expect:text=Find one$,play,wait:9000,expect:air=3,expect:khz=88300")


def next_time(khz):
    """switched off now: what is heard after the next start"""
    def f(img, out):
        said = sim("none", "wait:3500,ladder:700," + RADIO + f"wait:3000,expect:air=3,expect:khz={khz}", **built_in(img))
        return "done:" in said or said[-300:]
    return f


check("the next time: the dial was turned while it was paused", ON + "wait:4000,play,wait:300,fwd,wait:200,fwd,wait:200,expect:khz=88500," + OFF, next_time(88500))
check("..or a moment before", ON + "wait:4000,fwd,wait:200,fwd,wait:300,expect:khz=88500," + OFF, next_time(88500))
check("..the region was changed while it was paused", ON + "wait:4000,play,wait:300," + JAPAN + "expect:khz=88300," + OFF, next_time(88300))
check("..in the middle of the search through the band", ON + "wait:4000," + FIND + "wait:3000," + OFF, next_time(88300))
check("a menu without volume buttons", ON + "play,wait:300," + MENU + "expect:text=Signal,back,wait:300," + LIST + "back,wait:300,play,wait:3000,m,wait:200,expect:screen=10", NOVOL=1)


# ---- the player's own storage and a card
OTHER = FIRST + "87.6 ++++ RADIO 1\r\n* 99.9 + \r\n"


def both(name, steps, mine, cards, want, on_card=None, **env):
    """what lies on both at first, and what has to be there at the end"""
    def f(d):
        o, c = own(d, *([("/Radio.txt", mine)] if mine else [])), card(d, *([("/Radio.txt", cards)] if cards else []))
        out = sim(c, steps, **built_in(o, REDRAW=1, **env))
        return [] if "done:" in out and get(o) == want and get(c) == (cards if on_card is None else on_card) else [out[-300:], "player: " + get(o), "card: " + get(c)]
    CHECKS.append((name, f))


STARRED = LINES.replace("(?). * = favorite\r\n", "(?). * = favorite\r\n* 88.3 +++ WAVE 88\r\n").replace("\r\n88.3 +++ WAVE 88\r\n", "\r\n", 1)
FIRST_ROW_STAR = LIST + "next,wait:200,down,wait:120,play,wait:500,expect:text=Yes$,back,wait:300,"
both("the list of a card, for a player that has none", ON + LIST + "expect:text=NIGHT FM$", "", LINES, LINES)
both("..and one that comes in later", "cardout," + ON + LIST + "expect:text=No stations yet,cardin,wait:4000,expect:text=NIGHT FM$", "", LINES, LINES)
both("..but its own one is the one that counts", ON + LIST + "expect:notext=NIGHT FM,expect:text=99.9$,back,wait:200," + STAR, OTHER, LINES, OTHER.replace("RADIO 1\r\n* 99.9 + \r\n", "RADIO 1\r\n").replace("\r\n87.6", "\r\n* 88.3 +++ \r\n* 99.9 + \r\n87.6"))
both("a player that can only be read, and a card", ON + FIRST_ROW_STAR.replace("Yes$,", "Yes$,expect:text=At the top of the list$,"), "", LINES, "", STARRED, BUILTIN_WRITE=None)
BEFORE = 2 * (LINES.replace("?", "c").replace("favorite", "favourite").ljust(2045) + "c\r\n")  # as older ones have written it
check("the first line of an older version", ON + FIRST_ROW_STAR, STARRED, before=[("/Radio.txt", BEFORE)])
both("a card that is taken out changes nothing", ON + "cardout,wait:4000," + FIRST_ROW_STAR, LINES, "", STARRED)
check("a player that can only be read, without a card", ON + STAR + LIST + "expect:text=88.3$,next,wait:200,down,wait:300,expect:text=Until you switch off$,back,wait:300,wait:40000,expect:wired,expect:screen=12", lambda i, o: not get(i) or get(i), BUILTIN_WRITE=None)
check("a storage that has to be put in order: by itself it does not save now", ON + "wait:80000", LINES.replace("WAVE 88", ""), before=[("/Radio.txt", LINES.replace("WAVE 88", ""))], NANDDUE=40)
check("..but when it is left", ON + "wait:80000,back,wait:300,expect:screen=10,back,wait:9000,expect:screen=0", LINES, before=[("/Radio.txt", LINES.replace("WAVE 88", ""))], NANDDUE=40)


# ---- power lost, or the card pulled out, at any moment of writing the list: there is always a whole one, the old or the new. The player
# has to think so, too: it changes a star in whatever was left, and then all the others have to be there, and none from anywhere else
def cut(start, on_card=False):
    def f(d):
        img, log = (card if on_card else own)(d, ("/Music/A/a.mp3", b"x" * 3000), *([] if start == "none" else [("/Radio.txt", LINES)])), f"{d}/log"
        def run(steps, **env): return sim(img, ON + steps, WLOG=log, **env) if on_card else sim("none", ON + steps, **built_in(img, NANDLOG=log, **env))
        if start == "ours": run(LIST + "m,wait:150,next,wait:200,down,wait:120,play,wait:900")
        old, before = get(img), Path(img).read_bytes()
        star = LIST + "next,wait:200,down,wait:120,play,wait:900"
        out = run(STAR if start == "none" else star)
        new, w = get(img), Path(log).read_bytes()
        bad = [] if "done" in out and new != old and "* 88.3" in new and len(w) // 516 >= 10 else [out[-300:], old, new]
        def cut_after(n):
            """yields after each of the first n sectors"""
            with open(img, "r+b") as f:
                f.write(before)
                for i in range(n):
                    f.seek(struct.unpack_from("<I", w, i * 516)[0] * 512); f.write(w[i * 516 + 4:i * 516 + 516]); f.flush()
                    yield i + 1
        seen = {}
        for i in cut_after(len(w) // 516):
            if get(img) not in (old, new): bad.append(f"after sector {i} of {len(w) // 516}: {get(img)!r}")
            seen.setdefault(data(img), i)
        for i in seen.values() if start != "none" else ():
            for _ in cut_after(i): pass
            was = get(img)
            out, now = run(star), get(img)
            if "done" not in out or sorted(freqs(now)) != sorted(freqs(old)) or ("* 88.3" in now) == ("* 88.3" in was): bad.append(f"after sector {i}, and changed then: {was!r} became {now!r}")
        return bad if len(seen) > 1 else bad + ["nothing in between was seen"]
    return f


def pulled(d):
    bad = []
    for ms in range(60, 300, 24):
        img = card(d, ("/Radio.txt", LINES))
        out = sim(img, ON + LIST + f"next,wait:200,down,wait:120,play,wait:{ms},cardout,wait:4000,expect:wired,cardin,wait:35000,expect:wired", WRITE=9000)
        now = get(img)
        if "done" not in out or "* 88.3" not in now or freqs(now) != [883, 951, 1019, 915, 1071]: bad.append(f"after {ms} ms: {out[-200:]} {now!r}")
    return bad


def closes(d):
    """the player's storage cannot be written any more in the middle of it"""
    bad = []
    for n in range(1, 24, 2):
        o = own(d, ("/Radio.txt", LINES))
        out = sim("none", ON + FIRST_ROW_STAR + "wait:3000", **built_in(o, BUILTIN_WRITE=n))
        if not re.search("^done:|^RESTART", out, re.M) or get(o) not in (LINES, STARRED): bad.append(f"at write {n}: {out[-200:]} {get(o)!r}")
    return bad


CHECKS += [("power lost while the list is written: a new one", cut("none")), ("..one from a computer", cut("computer")), ("..one of its own", cut("ours")), ("..a new one on a card", cut("none", True)),
           ("..one of its own on a card", cut("ours", True)), ("the card pulled out while it is written, and put in again", pulled), ("the storage closes while it is written", closes)]



# ---- a recording has the storage for itself: a name that is learned meanwhile waits until that is over, whichever way it ends
UNNAMED = LINES.replace("WAVE 88", "")
WITHOUT = dict(before=[("/Radio.txt", UNNAMED)], place=roomy)
RECORDS = "m,wait:150,down,wait:150,play,wait:1200,expect:text=0:01$,wait:39000,"  # the first look at what is to be saved comes after 30 seconds
AWAKE = "voldn,wait:300,"  # the display is dark by then, and the first button only lights it
ENDS = AWAKE + "m,wait:150,down,wait:150,play,wait:900,expect:text=Saved in Memos,wait:3500,"  # nothing is saved within three seconds after a button
def went_off(img, out): return "POWER OFF" in out or out[-300:]


for on_card in False, True:
    where = "recording, on a card: " if on_card else "recording: "
    check(where + "a name that is learned waits", ON + RECORDS, UNNAMED, on_card=on_card, **WITHOUT)
    check(where + "..and is saved when that has ended", ON + RECORDS + ENDS, LINES, on_card=on_card, **WITHOUT)
    check(where + "..when somebody goes Home", ON + RECORDS + AWAKE + "back,wait:900,expect:screen=0,expect:air=3", LINES, on_card=on_card, **WITHOUT)
    check(where + "..when the player is switched off", ON + RECORDS + AWAKE + OFF, LINES, went_off, on_card=on_card, **WITHOUT)
    check(where + "..when the sleep timer does that", ON + MENU + "down,wait:120," * 3 + "play,wait:300,expect:on=15 min,back,wait:300," + RECORDS + "wait:900000", LINES, went_off, on_card=on_card, **WITHOUT)
    check(where + "the battery runs empty: the old list is whole", ON + RECORDS + "battery:600,wait:100000", UNNAMED, on_card=on_card, **WITHOUT)
    check(where + "what somebody chooses does not wait so long", ON + RECORDS.replace("39000", "9000") + STAR + "wait:31000", STARRED, on_card=on_card, **WITHOUT)
check("recording: the card is pulled out, the old list is whole", ON + RECORDS + "cardout,wait:40000,expect:air=3", UNNAMED, on_card=True, **WITHOUT)
check("recording: ..and when it is there again, and the display is on, the name is saved", ON + RECORDS + "cardout,wait:9000,cardin,wait:9000," + AWAKE + "wait:900,expect:air=3", LINES, on_card=True, **WITHOUT)


def cut_later(on_card):
    """the power goes after any write while a recording ends and the list is saved: the old one is whole, or the new one"""
    def f(d):
        img, log = (card if on_card else roomy)(d, *WITHOUT["before"]), f"{d}/log"
        subprocess.run(["cp", "--sparse=always", img, f"{d}/before"], check=True)
        out = sim(img, ON + RECORDS + ENDS, WLOG=log) if on_card else sim("none", ON + RECORDS + ENDS, **built_in(img, NANDLOG=log))
        bad, w, seen = [] if "done" in out and get(img) == LINES else [out[-300:], get(img)], Path(log).read_bytes(), []
        subprocess.run(["cp", "--sparse=always", f"{d}/before", img], check=True)
        with open(img, "r+b") as f:
            for i in range(0, len(w), 516):
                f.seek(struct.unpack_from("<I", w, i)[0] * 512); f.write(w[i + 4:i + 516])
                if i < len(w) - 80 * 516: continue  # so many are more than the end of the one and all of the other
                f.flush(); seen.append(get(img))
                if seen[-1] not in (UNNAMED, LINES): bad.append(f"{(len(w) - i) // 516 - 1} sectors before the end: {seen[-1]!r}")
        return bad if seen[0] == UNNAMED and seen[-1] == LINES else bad + [f"from {seen[0]!r} to {seen[-1]!r}"]
    return f


def pulled_later(d):
    """the card is pulled out at any moment while a recording ends and the list is saved, and put in again"""
    bad = []
    for ms in range(0, 900, 60):
        img = card(d, *WITHOUT["before"])
        out = sim(img, ON + RECORDS + AWAKE + f"m,wait:150,down,wait:150,play,wait:{ms},cardout,wait:4000,cardin,wait:35000,expect:text=WAVE 88", WRITE=9000)
        if "done" not in out or get(img) != LINES: bad.append(f"after {ms} ms: {out[-200:]} {get(img)!r}")
    return bad


CHECKS += [("recording: power lost while it ends and the list is saved", cut_later(False)), ("recording, on a card: power lost while it ends and the list is saved", cut_later(True)),
           ("recording: the card pulled out while it ends and the list is saved, and put in again", pulled_later)]


# ---- random keys, on its screens for the most part
seen = []


def damage(img, recording):
    """What is wrong with the player's storage. When the run ends in the midst of a recording, that one file is not finished: more is reserved
    for it than its size says, or, before that was written for the first time, for nobody. Nothing else may be lost, and what the storage
    says about how much is free has to be right, or that it does not know."""
    v = fat.Volume(fat.Sparse(img))
    wrong = v.check()
    odd = [re.match(r"/REC/[^/]+\.(?:WAV|MP3): (\d+) clusters instead of (\d+)$", w) for w in wrong]
    more = [len(v.nobodys)] * bool(v.nobodys) + [int(m[1]) - int(m[2]) for m in odd if m]
    if recording and len(more) == 1 and 0 < more[0] * v.size < 12 << 20:
        wrong = [w for w, m in zip(wrong, odd) if not (w.endswith("belong to nothing") or m)]
    return wrong


def keys(seed, **env):
    """every third player has nothing but its own storage, every third nothing but a card, and the others both"""
    def f(d):
        files = [("/Radio.txt", LINES)] if seed % 4 else []
        o, c = roomy(d, *files) if seed % 3 else None, card(d, *files) if seed % 3 < 2 else None
        out = sim(c or "none", f"fm:{['city', 'home', 'america', 'far'][seed % 4]}," + ON + "rand:500,wait:3000,expect:light,where",
                  **{**dict(SEED=seed, REDRAW=1, RAMP=1, EVENTS=2, KEYS="4,4,4,3,3,3,6,6,6,1,2,5,8,9,10,11", BAD=f"{d}/bad.ppm", KEPT=f"{d}/kept"), **(built_in(o, NANDDUE=seed % 5) if o else {}), **env})
        if os.environ.get("KEEP"): subprocess.run(f"cp {d}/bad.ppm* {os.environ['KEEP']}/", shell=True, capture_output=True)
        bad = [] if re.search("done:|POWER OFF|REBOOT|RESTART|USB", out.splitlines()[-1]) else [out[-400:]]
        ls = subprocess.run([SIM, c, "ls"], capture_output=True, text=True, env=ENV) if c else None  # it was pulled out now and then, also while something was written
        if ls and ls.returncode: bad.append(f"the card is damaged: {ls.stdout[-300:]}")
        wrong = o and damage(o, ", recording\n" in out)
        if wrong: bad.append(f"the player's storage is damaged: {wrong[:5]}")
        now = get(o or c)
        if not (now.startswith(FIRST) or now == LINES) and (files or now): bad.append(f"the list is {now!r}")
        for img, path in [(img, path) for img in (c, o) if img for path in tapes(img)]:
            if "MEMO" in path: continue  # the recorder's
            w = raw(img, path); t = Tape(w, d)
            if w and not (t.head and t.sides): bad.append(f"{path} of {len(w)}: {t}")
            seen.append(path)
        return [f"SEED={seed}: {b}" for b in bad]
    return f


s = int(os.environ.get("SEED", 1))
CHECKS += [(f"random keys {i}", keys(i, BTPAIRED=i % 3, **{"NOVOL": 1} if i % 5 == 4 else {})) for i in range(s, s + int(os.environ.get("RUNS", 12)))]

if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""

    def run(c):
        with tempfile.TemporaryDirectory() as d: return c[0], c[1](d)
    fail = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 6))) as ex:
        for name, bad in ex.map(run, [c for c in CHECKS if only in c[0]]):
            print(("FAIL  " if bad else "ok    ") + name + "".join(f"\n        {str(b)[-600:]}" for b in bad), flush=True)
            fail |= bool(bad)
    if "random".startswith(only or "random"): print(f"({len(seen)} recordings made at random)")
    sys.exit(fail)
