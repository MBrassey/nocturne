#!/usr/bin/env python3
"""Recordings from the radio, on a card and without one in the player itself. Its sound is a number here that rises and falls evenly
(RAMP=1), so that a piece that is missing or there twice shows: nothing may be, however long the storage takes now and then. And
whatever ends a recording, the file can be played."""
import os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from memo_test import disk, get as get_own, sh
from rows import AT_RECORDER, ENTRY, RECORDER, ROW
SIM = Path(__file__).resolve().parent / "sim"
HZ, HEAD = 24000, 16384
HOME = "wait:3500,ladder:700,"
RADIO = "next,wait:120," * 4 + "play,wait:300,expect:screen=10,"
ON = HOME + RADIO + "wait:7000,expect:khz=88300,until:text=MOON 88$,"
TAPE = "m,wait:150,down,wait:150,play,wait:700,"
BEGIN = "m,wait:150,down,wait:150,play,state,wait:1200,expect:screen=10,expect:text=0:01$,"
REC = ON + BEGIN  # state: takes down the time; the last one is when it ended
MOON = "/REC/MOON 88.WAV"


def sim(img, steps, **env):
    """HERE in the steps is the folder of the card's image"""
    r = subprocess.run([SIM, img, steps.replace("HERE", str(Path(img).parent))], capture_output=True, text=True,
                       env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "RAMP": "1", **{k: str(v) for k, v in env.items() if v is not None}})
    return r.stdout + r.stderr


def get(img, path):
    if img.endswith("own.img"): return get_own(img, path[1:])
    r = subprocess.run([SIM, img, "get", path], capture_output=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    assert r.returncode in (0, 1), f"{path}: reading it ended with {r.returncode}, {r.stderr[-300:]}"  # 1: it is not there
    return r.stdout


def tapes(img):
    """The recordings there, and how long each is; only their names from the player's own storage"""
    if img.endswith("own.img"): return dict.fromkeys(re.findall(r"^::(/REC/.*WAV)$", sh("mdir", "-b", "-i", img, "::/REC").stdout, re.M))
    return dict(re.findall(r"^(/REC/.*WAV) (\d+) \w+$", sim(img, "ls"), re.M))


class Tape:
    """What a file holds. whole: its header says how long it is; breaks: where samples do not follow each other"""
    def __init__(self, w):
        self.head = w[:4] == b"RIFF" and w[8:16] == b"WAVEfmt " and struct.unpack_from("<IHHIIHH", w, 16) == (16, 1, 2, HZ, HZ * 4, 4, 16) \
            and w[36:40] == b"JUNK" and struct.unpack_from("<I", w, 40)[0] == HEAD - 52 and w[HEAD - 8:HEAD - 4] == b"data" \
            and struct.unpack_from("<I", w, 4)[0] == struct.unpack_from("<I", w, HEAD - 4)[0] + HEAD - 8
        self.whole = self.head and struct.unpack_from("<I", w, 4)[0] == len(w) - 8 and struct.unpack_from("<I", w, HEAD - 4)[0] == len(w) - HEAD
        self.secs, self.breaks, self.sides = (len(w) - HEAD) // 4 / HZ, [], True
        if self.secs > 900:
            self.look(w)
            return
        s = struct.unpack_from(f"<{(len(w) - HEAD) // 2 // 2 * 2}h", w, HEAD) if self.head else ()
        left = s[128::2]  # the filter has begun
        for i in range(len(left) - 2):
            if not -2 <= left[i + 2] - left[i] <= 2 and (not self.breaks or i > self.breaks[-1] + 99): self.breaks.append(i)
        self.sides = all(-2 <= a + b <= 2 for a, b in zip(left, s[129::2]))

    def look(self, w):
        """A long one: every 25th of a second it has to be where it would be by now, 5 seconds after each other time it was there"""
        at = lambda i: struct.unpack_from("<h", w, HEAD + 4 * i)[0]
        first = {i: at(i) for i in range(960, 960 + 120000, 960)}
        for i in range(120960, (len(w) - HEAD) // 4, 960):
            if abs(at(i) - first[(i - 960) % 120000 + 960]) > 3: self.breaks.append(i)

    def __str__(self): return f"head {self.head}, whole {self.whole}, {self.secs:.2f} s, sides {self.sides}, breaks at {self.breaks[:6]}"


def wave(secs):
    n = 22050 * 2 * secs
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


CHECKS = []


def check(name, steps, *ok, mb=300, fill=0, before=(), **env): CHECKS.append((name, steps, ok, mb, fill, before, {"WRITE": 1000, **env}))
def check_own(name, steps, *ok, **how): CHECKS.append(("in the player: " + name, steps, ok, 0, 0, (), {"none": how}))  # no card
OWN = dict(BUILTIN="own", BUILTIN_WRITE=0, FLASHWRITE=28000)  # the player's storage can be written, too


def run(c):
    name, steps, ok, mb, fill, before, env = c
    with tempfile.TemporaryDirectory() as d:
        if "none" in env:
            img, how = f"{d}/own.img", env["none"]
            disk(img, True, how.pop("mb", 0), how.pop("make", ()), left=how.pop("left", 0))
            for path, what in how.pop("before", ()):
                Path(f"{d}/x").write_bytes(what)
                for i in range(2, path.count("/") + 1): sh("mmd", "-i", img, "::" + "/".join(path.split("/")[:i]))
                assert not sh("mcopy", "-i", img, f"{d}/x", "::" + path).returncode
            out = sim("none", steps, **{"BUILTIN": img, "BUILTIN_WRITE": 0, **how})
            return name, wrong(ok, img, out)
        img = f"{d}/c.img"
        with open(img, "wb") as f: f.truncate(mb << 20)
        subprocess.run(["mkfs.fat", "-F", "32" if mb > 40 else "16", "-s", str(env.pop("small", 8)), img], check=True, capture_output=True)
        for path, what in [*before, *([("/fill.bin", bytes(fill))] if fill else [])]:
            Path(f"{d}/x").write_bytes(what)
            subprocess.run([SIM, img, "put", f"{d}/x", path], check=True, capture_output=True)
        if "BUILTIN" in env:
            env["BUILTIN"] = f"{d}/own.img"
            with open(env["BUILTIN"], "wb") as f: f.truncate(200 << 20)
            subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", env["BUILTIN"]], check=True, capture_output=True)
            if "OWNFILE" in env:
                Path(f"{d}/x").write_bytes(b"x")
                assert not (sh("mmd", "-i", env["BUILTIN"], "::/REC").returncode | sh("mcopy", "-i", env["BUILTIN"], f"{d}/x", "::" + env["OWNFILE"]).returncode)
        return name, wrong(ok, img, sim(img, steps, **env))


def wrong(ok, img, out):
    def look(f):
        try: return f(img, out)
        except AssertionError as e: return str(e)
    ended = re.search("^done:|POWER OFF|RESTART", out, re.M) and "FAILED at" not in out  # that may come after switching on again
    return [out[-400:]] * (not ended) + [r for r in map(look, ok) if r is not True]


def tape(path=MOON, breaks=0, whole=True, short=(-.9, .3)):
    """short: by how much it may be shorter than the time between the first and the last state, which lie within two presses, and
    a write that takes long (STALL) may come first; None = any length"""
    def f(img, out):
        t = Tape(get(img, path))
        at = [int(x) / 1000 for x in re.findall(r"^(\d+) ms:", out, re.M)]
        less = at[-1] - at[0] - t.secs if at else 0
        good = t.head and t.whole >= whole and t.sides and len(t.breaks) <= breaks and (short is None or short[0] < less < short[1])
        return good or f"{path}: {t}, {less:.2f} s too short; there are {list(tapes(img))}"
    return f


def files(*names): return lambda img, out: sorted(tapes(img)) == sorted(f"/REC/{n}.WAV" for n in names) or f"files: {list(tapes(img))}"


def red(**pages):
    """In the title line of these pictures is the red disc of a recording (1) or not (0)"""
    def f(img, out):
        seen = {}
        for name in pages:
            p = Path(img).parent / f"{name}.ppm"
            w = p.read_bytes()[-128 * 160 * 3:] if p.exists() else b""
            seen[name] = w and int(any(w[i] > 200 and w[i + 1] < 120 for y in range(3, 16) for i in range(y * 384, (y + 1) * 384, 3)))
        return seen == pages or f"the red disc: {seen}"
    return f


# ---- every sample, whatever the card does
END = "m,wait:150,down,wait:150,state,play,wait:900,expect:screen=10,expect:text=Saved in Memos,gaps:0,expect:wired"
for name, env in (("quick card", dict(WRITE=100)), ("slow card", dict(WRITE=4000)), ("small clusters", dict(small=1, mb=100, WRITE=3000)), ("a write takes 0.45 s now and then", dict(STALL=450, WRITE=1500)),
                  ("slow, and now and then a third of a second", dict(STALL=330, WRITE=3000))):
    check(name, REC + "wait:39000,back,wait:200," + END, tape(short=(-1.7, .3)), files("MOON 88"), REDRAW=1, **env)
check("drawing is slow, too", REC + "wait:39000,back,wait:200," + END, tape(short=(-1.7, .3)), STALL=300, WRITE=1500, DRAW=30000)
check("barely fast enough, and 0.4 s now and then", REC + "wait:39000,back,wait:200," + END, tape(short=(-2.9, .3)), STALL=400, WRITE=4000)
check("a card that is far too slow", REC + "wait:39000,back,wait:3000," + TAPE + "wait:3000", tape(breaks=99, short=None), STALL=2000)
PLACES = ("back,wait:500,expect:screen=0,shot:HERE/home.ppm,next,wait:120,play,wait:400,expect:screen=11,shot:HERE/more.ppm,back,wait:300," + "next,wait:120," * 2
          + "play,wait:400,expect:screen=6,shot:HERE/settings.ppm,back,wait:300,prev,wait:120,play,wait:900,expect:screen=10,shot:HERE/radio.ppm,")
check("the red disc is on every page", REC + PLACES + END + ",wait:2500,back,wait:500,expect:screen=0,shot:HERE/after.ppm", red(home=1, settings=1, more=1, radio=1, after=0), files("MOON 88"))
SLOW = dict(STALL=300, WRITE=1500)
# ---- the player is used meanwhile
check("search and dial meanwhile", REC + "next,wait:3000,expect:khz=91500,next,wait:8000,expect:khz=101900," + "fwd,wait:300," * 5 + "rwd,wait:300,prev,wait:9000," + END, tape(), **SLOW)
check("menus, list, region and reception meanwhile", REC + "m,wait:200," + "down,wait:200," * 5 + "play,wait:3000,next,wait:3000,back,wait:200,back,wait:200,down,wait:300,back,wait:200,m,wait:200,"
      + "down,wait:200," * 4 + "play,wait:300,down,wait:200,play,wait:300,back,wait:3000," + END, tape(), **SLOW)
check("a search through the band has to wait", REC + "down,wait:200,play,wait:300,expect:text=Stop recording first,back,wait:4000," + END, tape(), **SLOW)
check("Home, More, Photos, Settings meanwhile", REC + "back,wait:400,expect:screen=0,expect:sel=2,next,wait:200,play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["photos"] + "play,wait:2000,back,wait:900,back,wait:900,"
      "expect:sel=3,next,wait:200,next,wait:200,play,wait:500,expect:screen=6,back,wait:500,expect:air=3,prev,wait:200,prev,wait:200,prev,wait:200,play,wait:500,expect:screen=10," + END, tape(), **SLOW)
check("in the dark", REC + "wait:69000,expect:dark,back,wait:300,expect:light,expect:screen=10," + END, tape(), **SLOW)
check("power menu and back", REC + "power,wait:300,expect:text=The recording,wait:5000,m,wait:200,play,wait:3000,expect:air=3," + END, tape(), **SLOW)
check("buttons locked meanwhile", REC + "power,wait:300,down,wait:200,play,wait:4000,next,wait:300,expect:khz=88300,wait:9000,state", tape(whole=False, short=(-.6, 6.5)))
BT = HOME + "next,wait:150,play,wait:4500,expect:bt=5,back,wait:300," + "next,wait:120," * 3 + "play,wait:7300,expect:headphones," + BEGIN
check("in Bluetooth headphones", BT + "wait:19000,expect:headphones," + END.replace("wired", "headphones"), tape(), BTPAIRED=1, REDRAW=1, **SLOW)
LIKED = "m,wait:200,down,wait:120,down,wait:120,play,wait:200,"  # there is a list then; the menu stays
STARS = "down,wait:300,next,wait:200,down,wait:120," + "play,wait:900," * 6 + "back,wait:200,back,wait:300,"
check("favourites are saved in the player meanwhile", ON + LIKED + "back,wait:200," + BEGIN + STARS + "back,wait:900,expect:screen=0,play,wait:500,expect:screen=10," + END, tape(), **SLOW, **OWN)
check("its storage has to be put in order first", ON + LIKED + "m,wait:200,play,wait:9000,expect:screen=10,expect:text=0:04$," + STARS + "wait:9000," + END, tape(short=None), files("MOON 88"), NANDDUE=2, **SLOW, **OWN)
# ---- what ends it. The player's own buttons ask before that; a yes does what was wanted
ASKS = "wait:300,expect:screen=9,expect:text=Recording$,expect:text=Keep recording$,expect:air=3,"
NO, YES = "play,wait:300,expect:air=3,", "down,wait:150,state,play,"
FILM, MEMO_1, SONG_1 = ("/Videos/a.avi", b"x"), ("/REC/MEMO0001.WAV", wave(60)), ("/Music/A/a.wav", wave(60))
CLOCK = "next,wait:150,expect:sel=3,play,wait:300,expect:screen=11,expect:sel=0," + "next,wait:120," * ENTRY["clock"] + "play,wait:600,expect:screen=12,back,wait:300,expect:screen=11,"
check("pause", REC + "wait:4000,play," + ASKS + YES + "wait:500,expect:screen=10,expect:text=Saved in Memos,expect:air=0", tape())
check("no pause: the answer is no, or Back", REC + "wait:4000,play," + ASKS + NO + "expect:screen=10,wait:900,play," + ASKS + "back,wait:300,expect:screen=10,expect:air=3," + END, tape())
check("the card goes before the answer", REC + "wait:4000,play," + ASKS + "state,cardout,wait:1500,expect:screen=10,expect:text=Recording cut short,expect:air=3,expect:wired", tape(whole=False, short=(-.6, 6.5)))
# it ends by itself before the answer: a yes still does what was wanted, and only that
TO_SONG = "back,wait:300,prev,wait:150,prev,wait:150,play,wait:300,play,wait:300,play," + ASKS
SONG_THEN = "expect:screen=9,down,wait:150,play,wait:900,expect:screen=100,expect:air=0,wait:2000,gaps:0"
check("headphones pulled out before the answer", REC + TO_SONG + "state,ladder:837,wait:700,expect:text=Saved in Memos$,expect:air=0,expect:quiet," + SONG_THEN, tape(), files("MOON 88"), before=[SONG_1], REDRAW=1)
check("the card is full before the answer", REC + TO_SONG + "until:text=Card full: saved$,expect:air=3," + SONG_THEN, tape(short=None), files("MOON 88"), mb=34, fill=(30 << 20) - 300000, before=[SONG_1], REDRAW=1)
# A no changes nothing: what played last keeps its list and its order. In the Library's list Berta follows Alma, in the folder Carla does
SONGS = "play,wait:300,expect:screen=11,play,wait:900,until:done,wait:500," + "down,wait:200," * 2 + "play,wait:600,until:done,wait:300,"  # from Home, with More highlighted
HOMEWARD, THREE = "back,wait:300," * 3 + "expect:screen=0,", [(f"/Music/{f}.wav", wave(60)) for f in ("A/Alma", "B/Berta", "A/Carla")]
for name, to in ("a song", "down,wait:200," * 4), ("Play all", ""), ("Shuffle", "down,wait:200,"):
    check(f"the Library, {name}: no", HOME + "next,wait:120," * 3 + SONGS + "down,wait:200," * 2 + "play,wait:900,expect:screen=100,expect:text=Alma$,back,wait:300," + HOMEWARD + "next,wait:120,play,wait:7000,until:text=MOON 88$," + BEGIN
          + "back,wait:300,next,wait:200," + SONGS + to + "play," + ASKS + NO + "expect:screen=12," + HOMEWARD + "power,wait:300,state,play,wait:6000,off:50000,wait:4000,play,wait:1500,expect:text=Alma$,forget,next,wait:1500,expect:text=Berta$", tape(), before=THREE)
    check(f"the Library, {name}: yes", REC + "back,wait:300,next,wait:200," + SONGS + to + "play," + ASKS + YES + "wait:1500,expect:screen=100,expect:air=0,wait:2000,gaps:0", tape(), before=THREE)
ORDER = "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["shuffle"]
check("the Library, Play all: the order stays", HOME + "next,wait:120," * 5 + ORDER + "play,wait:300,expect:text=Shuffle on$,back,wait:300,back,wait:300,expect:screen=0,prev,wait:120,play,wait:7000,until:text=MOON 88$," + BEGIN
      + "back,wait:300,next,wait:200," + SONGS + "play," + ASKS + NO + HOMEWARD + "next,wait:120,next,wait:120,forget," + ORDER + "play,wait:300,expect:text=Shuffle off$,power,wait:300,state,play,wait:3000", tape(), before=THREE)
check("headphones pulled out", REC + "wait:4000,state,ladder:837,wait:700,expect:text=Saved in Memos,expect:air=0,expect:quiet", tape())
check("Bluetooth is lost", BT + "wait:5000,state,btdrop,wait:700,expect:quiet,expect:text=Saved in Memos", tape(), BTPAIRED=1)
check("a song", REC + "back,wait:300,prev,wait:150,prev,wait:150,play,wait:300,play,wait:300,play," + ASKS + NO + "expect:screen=1,expect:nent=1,wait:3000,play," + ASKS + YES
      + "wait:900,expect:screen=100,expect:air=0,wait:2000,gaps:0", tape(), before=[SONG_1])
check("a song of the Library", REC + "back,wait:300,next,wait:150,play,wait:300,play,until:done,down,wait:150,down,wait:150,play,until:done,wait:600,play," + ASKS + NO + "expect:screen=12,play," + ASKS + YES
      + "wait:1500,expect:screen=100,expect:air=0,wait:2000,gaps:0,back,wait:300,expect:screen=12", tape(), before=[SONG_1])
check("a memo", REC + "back,wait:300,next,wait:200," + RECORDER + "wait:900,down,wait:300,down,wait:300,play," + ASKS + NO + "expect:screen=12,play," + ASKS + YES + "wait:900,expect:screen=100,expect:air=0,wait:2000,gaps:0", tape(),
      before=[MEMO_1])
check("a film", REC + "back,wait:300,next,wait:200,play,wait:300," + "next,wait:120," * ENTRY["videos"] + "play,wait:600,play," + ASKS + NO + "expect:screen=1,play," + ASKS + YES + "wait:1500,expect:screen=12,expect:text=Can't play this$",
      tape(), before=[FILM])
check("a film in Files, and nothing comes back that was not wanted", REC + "back,wait:300,next,wait:200,play,wait:300," + "next,wait:120," * ENTRY["files"] + "play,wait:900,play,wait:900,down,wait:300,expect:text=Videos$,play,wait:600,play,"
      + ASKS + NO + "expect:screen=12," + "back,wait:600," * 3 + "expect:screen=11," + "prev,wait:120," * (ENTRY["files"] - ENTRY["clock"]) + "play,wait:900,expect:screen=12,back,wait:600,expect:screen=11,expect:air=3,"
      + "back,wait:300,expect:screen=0,next,wait:150,play,wait:500,expect:screen=10," + END, tape(), before=[FILM])
check("files by cable", REC + "back,wait:300," + "next,wait:120," * 3 + "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["copy"] + "play," + ASKS + NO + "expect:screen=6,expect:text=Storage$,back,wait:300,back,wait:300,expect:screen=0,"
      + "prev,wait:120," * 3 + CLOCK + "back,wait:300,next,wait:120,next,wait:120,play,wait:300,expect:screen=6," + "down,wait:120," * ROW["copy"] + "play," + ASKS + YES + "wait:900,expect:screen=12,expect:air=0,back,wait:900,expect:screen=6,expect:text=Copy files$",
      tape(), before=[SONG_1])
check("the recorder waits for its end", REC + "wait:3000,back,wait:300,next,wait:200," + RECORDER + "wait:900,expect:screen=12,play,wait:600,expect:text=Stop it in Radio$,expect:screen=12,expect:air=3,"
      "back,wait:300,back,wait:300,expect:screen=0,prev,wait:200,play,wait:500,expect:screen=10," + END, tape())
check("switched off", REC + "wait:4000,power,wait:300,state,play,wait:5000", tape())
check("the sleep timer", REC + "wait:300,m,wait:200," + "down,wait:150," * 3 + "play,wait:300,expect:text=Off in 15 min,back,wait:1000000", lambda i, o: "POWER OFF" in o or o, tape(short=None),
      lambda i, o: 900 < Tape(get(i, MOON)).secs < 906 or "its length", WRITE=200)
check("the chip forgets everything", REC + "wait:3000,fm:dip,wait:8000,expect:air=3,expect:khz=88300," + END, tape(breaks=3, short=(-.9, 1.2)))
check("the chip stops answering", REC + "wait:3000,state,fm:gone,wait:7000,expect:air=5,expect:text=No answer,expect:text=Saved in Memos", tape(breaks=3, short=(-5, .3)))
# ---- the card
check("pulled out", REC + "wait:14000,state,cardout,wait:1500,expect:text=Recording cut short,expect:air=3,expect:wired", tape(whole=False, short=(-.6, 6.5)))
check("pulled out: the next one", REC + "cardout,wait:1500,cardin,wait:3000," + BEGIN + "wait:4000," + TAPE + "expect:text=Saved in Memos", tape("/REC/MOON 88 (2).WAV", short=None), files("MOON 88", "MOON 88 (2)"))
check("out and in again at once", REC + "wait:9000,cardout,wait:20,cardin,wait:9000,state", tape(whole=False, short=(0, 16)))
for n in 1, 2, 3, 5, 8:  # it may be one that only reads: that is done again, and the recording goes on
    check(f"transfer {n} from now on fails", REC + f"wait:9000,once:{n},wait:2500,expect:air=3,expect:wired", tape(whole=False, short=None))
check("a write fails", REC + "wait:9000,state,badwrite:3,wait:2500,expect:text=Recording cut short,expect:air=3,expect:wired", tape(whole=False, short=(-.6, 6.5)))
check("it refuses from now on", REC + "wait:9000,state,readonly:1,wait:2500,expect:text=Recording cut short,expect:air=3", tape(whole=False, short=(-.6, 6.5)))
check("the power is gone without a word", REC + "wait:29000,state", tape(whole=False, short=(-.6, 6.5)))
check("until it is full", REC + "wait:38000,back,wait:300,expect:text=Card full: saved,expect:air=3,expect:wired," + TAPE + "expect:text=The card is full,expect:screen=12", tape(short=None), files("MOON 88"), mb=34, fill=31 << 20)
check("nearly full from the start", ON + TAPE + "wait:1000,expect:text=Card full: saved,expect:air=3", tape(short=None), mb=34, fill=(34 << 20) - 200000)
# ---- without a card, in the player itself: it must not have to copy a block meanwhile, which takes too long (NANDCOPY)
CLEAN = "copies:0," + END
for name, how in (("as it is", {}), ("each page takes 50 ms", dict(NANDWRITE=12500)), ("small clusters", dict(mb=300, make=("-F", "32", "-S", "1024", "-s", "2"))),
                  ("drawing is slow", dict(NANDWRITE=10000, DRAW=30000))):
    check_own(name, REC + "wait:39000,back,wait:200," + CLEAN, tape(short=(-.9, 1.8 if "DRAW" in how else .8)), files("MOON 88"), REDRAW=1, **how)
check_own("an hour", REC + "wait:3600000,back,wait:300," + CLEAN, tape(), files("MOON 88"), NANDWRITE=8000)
SET = "back,wait:400,expect:screen=0,expect:sel=2," + "next,wait:200," * 3 + "play,wait:500,expect:screen=6,"
check_own("favourites and settings are saved meanwhile", ON + LIKED + "back,wait:200," + BEGIN + (STARS + SET + "down,wait:200," * ROW["style"] + "play,wait:400,down,wait:300,play,wait:900," + "back,wait:300," * 3
          + "expect:screen=0," + "prev,wait:200," * 3 + "play,wait:500,expect:screen=10,") * 4 + "wait:190000,back,wait:300," + CLEAN, tape(), files("MOON 88"), NANDWRITE=8000)
check_own("a card is put in and pulled out", REC + "wait:4000,cardin,wait:4000,cardout,wait:4000,cardin,wait:3000," + CLEAN, tape(), files("MOON 88"))
check_own("pause", REC + "wait:4000,play," + ASKS + YES + "wait:500,expect:text=Saved in Memos,expect:air=0", tape())
check_own("switched off", REC + "wait:4000,power,wait:300,state,play,wait:5000", tape())
check_own("a song", REC + "back,wait:300,prev,wait:150,prev,wait:150,play,wait:300,play,wait:300,play," + ASKS + YES + "wait:900,expect:screen=100,expect:air=0,wait:2000,gaps:0", tape(short=(-.9, .8)), before=[("/Music/A/a.wav", wave(60))])
# the Recorder puts its pages together where the radio's code goes: by turns
MEMO = "play,wait:1500,expect:screen=12,play,wait:3000,expect:screen=4,back,wait:1500,expect:text=Saved$,back,wait:300,back,wait:300,expect:screen=0,"
AIR = "expect:sel=4,play,wait:300,expect:screen=10,wait:7000,expect:khz=88300,until:text=MOON 88$," + BEGIN + "wait:5000," + CLEAN + ",back,wait:300,expect:screen=0,expect:sel=2,next,wait:120,play,wait:300,expect:screen=11,"
check_own("the recorder and the radio by turns", HOME + "next,wait:120," * 3 + AT_RECORDER + MEMO + "expect:sel=3,next,wait:120," + (AIR + MEMO + "expect:text=Continue the radio?$,") * 2 + "wait:300", tape(short=None), tape("/REC/MOON 88 (2).WAV", short=None),
          lambda i, o: len(tapes(i)) == 5 or list(tapes(i)))
check_own("it has to be put in order first", ON + TAPE + "wait:9000," + CLEAN, tape(short=None), files("MOON 88"), NANDDUE=3)
check_own("nothing more can be saved", REC + "wait:9000,state,shut,wait:1500,expect:text=Recording cut short,expect:air=3,wait:9000,expect:air=3,last,play,wait:9000", tape(whole=False, short=(-.6, 6.5)),
          lambda i, o: ("last: how" in o and "RESTART" in o) or o[-300:])  # that can be read, the station goes on, and when nothing is to be heard any more the player starts anew
check_own("the power is gone without a word", REC + "wait:29000,state", tape(whole=False, short=(-.6, 9)))  # made safe after 22 seconds, and the next time after 44
check_own("..after ten minutes", REC + "wait:600000,state", tape(whole=False, short=(-.6, 45)))
check_own("..when the battery is nearly empty", REC + "wait:1800000,battery:720,wait:150000,state", tape(whole=False, short=(-.6, 45)))
check_own("until only the system's part is left", REC + "wait:400000,copies:0,back,wait:300,expect:text=Storage full: saved,expect:air=3,expect:wired," + TAPE + "expect:text=The player is full,expect:screen=12", tape(short=None),
          files("MOON 88"), lambda i, o: 8 << 20 > int("".join(re.findall(r"([\d ]+) bytes free", sh("mdir", "-i", i, "::/").stdout)[0].split())) > 7 << 20 or "what is free", left=40)
check_own("the next number", ON + TAPE + "wait:900," + TAPE + "wait:900,back", files("MOON 88 (7)", "MOON 88 (8)"), before=[("/REC/MOON 88 (7).WAV", b"x")])
check_own("the next number after an older name", ON + TAPE + "wait:900," + TAPE + "wait:900,back", files("MOON 88 7", "MOON 88 (8)"), before=[("/REC/MOON 88 7.WAV", b"x")])
check("the next number, also of those in the player", ON + TAPE + "wait:900," + TAPE + "wait:900,back", files("MOON 88", "MOON 88 (13)"), before=[("/REC/MOON 88.WAV", b"x")], OWNFILE="/REC/MOON 88 (12).WAV", **OWN)
# ---- begun while it is paused: it goes on, and as soon as there is sound it begins; without volume buttons that is the only way to the menu
PAUSED = ON + "play,wait:300,expect:air=0,expect:quiet,m,wait:150,down,wait:150,play,wait:1500,state,expect:screen=10,expect:air=3,expect:wired,wait:9000,"
check("begun while it is paused", PAUSED + END, tape(short=(-1.4, .3)), files("MOON 88"))
check("begun without volume buttons", PAUSED + "m,wait:200,expect:screen=10,play," + ASKS + YES + "wait:900,expect:text=Saved in Memos,expect:air=0", tape(short=(-1.4, .3)), NOVOL=1)
# ---- what does not begin
check("without a card", ON.replace("wait:3500", "cardout,wait:3500", 1) + TAPE + "expect:text=Insert an SD card,expect:air=3", files())
READ_ONLY = dict(BUILTIN_WRITE=None)  # the player's own storage, as long as nothing may be written there (nand_writes)
check_own("it can only be read", ON + TAPE + "expect:text=Insert an SD card,expect:air=3,wait:9000,expect:air=3", files(), **READ_ONLY)
check("to the card while the player can only be read", ON + TAPE + "wait:900," + TAPE + "wait:900,back", files("MOON 88 (13)"), OWNFILE="/REC/MOON 88 12.WAV", BUILTIN="own")
check("the card can only be read", ON + "readonly:1," + TAPE + "wait:900,expect:text=Can't write to card,expect:air=3", files())
check("while it searches", ON + "next,wait:900,expect:air=4," + TAPE + "expect:text=No station yet", files())
check("no such chip", ON + "fm:gone,wait:7000,expect:air=5," + TAPE + "wait:4000,expect:text=No station yet", files())
# ---- names
check("the next number, whatever is there", HOME + RADIO + "wait:7000," + TAPE * 4 + "next,wait:3500," + TAPE + TAPE + "back",
      files("MOON 88", "MOON 88 (3)", "moon 88 17", "MOON 88 (18)", "MOON 88 (19)", "MOON 88 x", "MOON 88 (x)", "MOON 88 (50) x", "MOON 88 (60)x", "MOON 885", "91.5 MHz"),
      tape("/REC/MOON 88 (18).WAV", short=None), tape("/REC/91.5 MHz.WAV", short=None),
      before=[(f"/REC/{n}.WAV", b"x") for n in ("MOON 88", "MOON 88 (3)", "moon 88 17", "MOON 88 x", "MOON 88 (x)", "MOON 88 (50) x", "MOON 88 (60)x", "MOON 885")])

if __name__ == "__main__":
    only = " ".join(sys.argv[1:])
    fail = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 6))) as ex:
        for name, bad in ex.map(run, [c for c in CHECKS if only in c[0]]):
            print(("FAIL  " if bad else "ok    ") + name + "".join(f"\n        {str(b)[-500:]}" for b in bad), flush=True)
            fail |= bool(bad)
    sys.exit(fail)
