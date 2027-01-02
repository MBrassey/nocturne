#!/usr/bin/env python3
"""Pulse: the instrument alone (instrument.c), what the program does with every button and whatever may come in between, its file, and the
recordings it makes. pulse_test.py [part of a check's name]
SEED=N: other patterns, other moments, other buttons"""
import math, os, random, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from kept import LEVELS, pack  # noqa: E402
from pulses import NAMES, copies, made
from rows import ENTRY, ROW
from wakes import chip

HERE = Path(__file__).resolve().parent
SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
only = sys.argv[1] if len(sys.argv) > 1 else ""
SEED = int(os.environ.pop("SEED", 1))
pool = ThreadPoolExecutor(int(os.environ.get("JOBS", 4)))
results = []
ENV = {**{k: v for k, v in os.environ.items() if k not in ("WALK", "CLOCK", "BUILTIN")}, "ASAN_OPTIONS": "detect_leaks=0"}
BAD = ("FAILED", "Sanitizer", "runtime error")
HZ = 44100
LCD = 128, 160


def later(name, go):
    """go: says what is wrong. If it breaks off that is wrong, too, and all the others go on"""
    def run():
        try:
            return name, go()
        except Exception as e:
            return name, f"{type(e).__name__} {str(e)[-900:]}"
    if only in name:
        results.append(pool.submit(run))


def says(ok, *what): return "" if ok else " ".join(str(w) for w in what) or "wrong"


# ---------- the instrument ----------

def instrument(*a):
    r = subprocess.run(["nice", D / "instrument", *map(str, a)], capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise AssertionError((r.stdout + r.stderr)[-900:])
    return r.stdout


def corners():
    """each corner sounds at its sample: a bar of n corners has them all at the same distance, at every tempo, and none is missing"""
    seen = 0
    for line in instrument("corners").splitlines():
        (tempo, n), at = map(int, line.split(":")[0].split()), [*map(int, line.split(":")[1].split())]
        off = max(abs(x - k * 240 * HZ / tempo / n) for k, x in enumerate(at))
        if len(at) != 3 * n or off > 2:
            return f"{n} corners, {tempo} beats: {len(at)} sounds, up to {off:.1f} samples off"
        seen += 1
    return says(seen > 40, seen)


def by_chance(seed):
    out = instrument("random", seed, 80)
    most, ms, rest = map(int, re.match(r"most (\d+) of 32768, silent after (\d+) ms, then (\d+)", out).groups())
    return says(4000 < most < 32700 and ms < 14000 and rest < 40, out)


def samples(f):
    b = f.read_bytes() if isinstance(f, Path) else f
    return np.frombuffer(b[b.index(b"data") + 8:], "<i2").reshape(-1, 2) / 32768


def level(x): return 10 * math.log10((x ** 2).mean() + 1e-12)


def sounds_well(i):
    """a pattern that comes along: as loud as the others, nothing cut off, the same at both sides, and nothing that only moves the cone"""
    instrument("wav", D / f"{i}.wav", i, 16)
    x = samples(D / f"{i}.wav")
    loud, low = level(x), np.abs(np.fft.rfft(x.sum(1)[HZ:HZ + 2 ** 18]))[:60].max() / 2 ** 18
    sides = level(x[:, 0]) - level(x[:, 1])
    flat = np.abs(np.diff(np.flatnonzero(np.abs(x[:, 0]) >= .999))).min(initial=9)
    return says(-21 < loud < -11 and np.abs(x).max() <= 1 and abs(sides) < 3 and abs(x.mean()) < .001 and low < .004 and flat > 2, f"{loud:.1f} dB, sides {sides:.1f} dB, mean {x.mean():.5f}, below 10 Hz {low:.4f}, flat {flat}")


# ---------- running the program ----------

def wav(secs): return b"RIFF" + struct.pack("<I", secs * 44100 + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", secs * 44100) + bytes(range(64)) * (secs * 44100 // 64)


def cards():
    for name, size, how in ("card", 40, []), ("own", 72, ["-S", "1024"]):
        with open(D / name, "wb") as f:
            f.truncate(size << 20)
        subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", *how, D / name], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["mmd", "-i", D / name, "::/Music"], check=True)
        subprocess.run(["mcopy", "-i", D / name, "-", "::/Music/one.wav"], input=wav(200), check=True)


UP, DOWN, NEXT, PREV, PLAY, BACK = (k + ",wait:120," for k in ("m", "down", "next", "prev", "play", "back"))
START = "wait:3500,"
FROM_HOME = NEXT * 3 + "play,wait:500,expect:screen=11," + NEXT * ENTRY["pulse"] + "play,wait:700,expect:screen=12,"
AGAIN = "play,wait:500,expect:screen=11,play,wait:700,expect:screen=12,"  # where it is found once it has been used
SPEAKER, WIRED, AIR, QUIET = "expect:speaker,", "expect:wired,", "expect:headphones,", "expect:quiet,"
IN, OUT = "ladder:700,wait:1200,", "ladder:837,wait:1200,"
FIRST = START + FROM_HOME + SPEAKER  # it begins by itself
INNER, OUTER = UP, UP * 4  # which shape is chosen, from the pattern's name on
HOLDS = "wait:2200,"  # until its file is written
OFF = "power,wait:300,play,wait:9000,"
SECOND = DOWN + "wait:300,"  # the second page, from the pattern's name on
ON = "forget,down,wait:300,m,wait:300,"  # to the second page and back: all is drawn anew, and what was there before is not looked at any more
ROWS = "Sound", "Melody", "Pitch", "Loudness", "Echo", "Tempo", "Scale", "Record 1 minute", "Delete pattern"
TAPE = SECOND + DOWN * ROWS.index("Record 1 minute")


class Ran:
    """what a run of the simulator has said and left behind"""
    def __init__(self, out, folder):
        self.out, self.end, self.folder = out, out.strip().split("\n")[-1], folder

    def img(self, store): return f"{self.folder}/{store}.img"

    def file(self, name, store="card"): return subprocess.run(["mtype", "-i", self.img(store), "::" + name], capture_output=True).stdout

    def names(self, folder, store="card"):
        return sorted(x.removeprefix("::" + folder + "/") for x in subprocess.run(["mdir", "-b", "-i", self.img(store), "::" + folder], capture_output=True, text=True).stdout.split("\n") if x)


def simulate(steps, store="card", file=None, first=None, gaps=True, **env):
    """store: the card, the player's own storage, both, or none. file: what is in Pulse's file beforehand; first: what is done to them before"""
    d = tempfile.mkdtemp(dir=D)
    img = {k: f"{d}/{k}.img" for k in ("card", "own") if store in (k, "both")}
    for k in img:
        subprocess.run(["cp", "--reflink=auto", D / k, img[k]], check=True)
        if file is not None:
            subprocess.run(["mcopy", "-i", img[k], "-", "::/A02OS.PUL"], input=file, check=True)
        if first:
            first(img[k])
    if "own" in img:
        env = {"BUILTIN": img["own"], "BUILTIN_WRITE": "0", **env}
    env = {"REDRAW": "1", "WALK": "1", "CLOCK": "2026-12-30 12:00:00", "KEPT": "@/kept", "WRITE": "400", "DRAW": "3700", "HOURS": "24", **env}
    p = subprocess.run(["nice", SIM, img.get("card", "none"), (steps.strip(",") + ",gaps:0" * gaps).replace("@", d)], capture_output=True, text=True, errors="replace",
                       env={**ENV, **{k: str(v).replace("@", d) for k, v in env.items() if v is not None}})
    return Ran("".join(x for x in (p.stdout + p.stderr).splitlines(True) if "makecontext" not in x).strip(), d)


def check(name, steps, look=None, ends="done:", **env):
    """look: is called with what came of it, and says what is wrong. ends: how the last line begins that the simulator prints"""
    def go():
        r = simulate(steps, **env)
        if not r.end.startswith(ends) or any(w in r.out for w in BAD):
            return r.out[-700:] or "it said nothing"
        wrong = look(r) if look else ""
        subprocess.run(["rm", "-rf", r.folder])
        return wrong and f"{wrong}\n{r.out[-300:]}"
    later(name, go)


# ---------- its file ----------

def kept(r, store="card"):
    all_ = copies(r.file("/A02OS.PUL", store))
    if not all_:
        raise AssertionError(f"no file with anything in it: {r.out[-300:]}")
    return all_[0]


def file_checks():
    begun = lambda r: (lambda k: says(k["have"] == 0 and k["number"] == 0 and k["news"] >= 1, k))(kept(r))
    check("its file: there after the first look", FIRST + "wait:3000," + BACK * 2 + "wait:300", begun)
    changed = FIRST + NEXT + OUTER + NEXT * 2 + "wait:300,expect:text=Rigel$,"  # Orbit, its outermost shape with two corners more

    def is_own(store):
        def look(r):
            k = kept(r, store)
            return says(k["have"] == 1 and k["number"] == len(NAMES) and k["sel"] == 0 and k["who"] == 3, k)
        return look
    for store in "card", "own":
        check(f"an own pattern is kept, {store}", changed + HOLDS + OFF + "off:5,wait:3500," + FROM_HOME + "expect:text=Rigel$", is_own(store), store=store)
        check(f"it is kept as soon as it is left, {store}", changed + BACK + "wait:300", is_own(store), store=store)
        check(f"it can be deleted, {store}", changed + DOWN * 5 + DOWN * ROWS.index("Delete pattern") + "expect:text=Delete pattern$," + NEXT + "wait:300,expect:text=Rigel$,expect:text=Keep it$," + DOWN + PLAY
              + "wait:600,expect:text=Atlas$," + ON + "expect:notext=Rigel," + HOLDS + BACK * 2, lambda r, s=store: says(kept(r, s)["have"] == 0, kept(r, s)), store=store)
    check("Play asks whether it is to be deleted, too", changed + DOWN * 5 + DOWN * ROWS.index("Delete pattern") + "expect:text=Delete pattern$," + PLAY + "wait:300,expect:text=Keep it$," + PLAY + "wait:600,expect:text=Delete pattern$,expect:text=Rigel$,"
          + SPEAKER + HOLDS, lambda r: says(kept(r)["have"] == 1, kept(r)))
    check("or is not deleted after all", changed + DOWN * 5 + DOWN * ROWS.index("Delete pattern") + NEXT + "wait:300," + PLAY + "wait:600,expect:text=Delete pattern$,expect:text=Rigel$," + HOLDS, lambda r: says(kept(r)["have"] == 1, kept(r)))
    check("one that came along can't be deleted", FIRST + SECOND + DOWN * 12 + "expect:text=Record 1 minute$,expect:notext=Delete")
    check("no storage: said once, and it plays", FIRST + OUTER + NEXT + HOLDS + "expect:text=Insert an SD card$,wait:3000,expect:text=Rigel$," + NEXT + HOLDS + "expect:notext=Insert," + SPEAKER, store="none")
    check("no storage, nothing changed: nothing is said", FIRST + NEXT * 3 + HOLDS + "expect:notext=Insert,expect:text=Lyra$", store="none")
    check("a card that is locked", "readonly:2," + FIRST + OUTER + NEXT + HOLDS + "expect:text=Card is locked$," + SPEAKER)
    check("a card that is full", FIRST + OUTER + NEXT + HOLDS + "expect:text=Can't save: is it full?$," + SPEAKER, first=lambda img: full(img))
    check("the card out: the player's own storage", FIRST + "cardout,wait:3000," + OUTER + NEXT + HOLDS + SPEAKER, lambda r: says(kept(r, "own")["have"] == 1), store="both")
    check("another card has other patterns", FIRST + OUTER + NEXT + HOLDS + "expect:text=Rigel$," + BACK + "cardout,wait:3000,cardin,wait:3500", lambda r: says(kept(r)["have"] == 1))
    check("a storage that has to be put in order waits until nothing sounds", changed + "wait:9000,expect:speaker," + BACK, is_own("own"), store="own", DUE=1500, NANDDUE=1)
    ten = made(0x3ff, number=len(NAMES) + 9)
    check("ten own ones", START + FROM_HOME + "expect:text=Atria$," + NEXT + "expect:text=Aurora$," + PREV * 2 + "expect:text=Capella$," + PREV * 8 + "expect:text=Rigel$," + PREV + "expect:text=Atlas$", file=ten)
    check("ten are all: none makes way", START + FROM_HOME + NEXT + "expect:text=Aurora$," + OUTER + NEXT + "expect:text=Delete one first$,wait:2500,expect:text=Aurora$," + HOLDS, lambda r: says(kept(r)["own"] == copies(ten)[0]["own"], "one is another one"), file=ten)
    check("ten are all, but own ones can be changed", START + FROM_HOME + OUTER + NEXT + HOLDS + "expect:text=Atria$,expect:notext=Delete", lambda r: says(
        kept(r)["own"][:9] == copies(ten)[0]["own"][:9] and kept(r)["own"][9] != copies(ten)[0]["own"][9]), file=ten)
    ten, theirs = made(0x3ff, number=len(NAMES)), copies(made(0x3ff))[0]["own"]
    all_ten = lambda r, store="card": says(kept(r, store)["have"] == 0x3ff and kept(r, store)["own"] == theirs, kept(r, store)["have"])
    away, looks = START + "cardout,wait:3000," + FROM_HOME, (UP * 4 + HOLDS + DOWN + HOLDS) * 2  # where the light is goes into the file, too: so often that both copies are new ones
    check("the card comes after the program: its patterns stay", away + "cardin,wait:4000," + looks, all_ten, file=ten)
    check("the card can't be read when the program opens: its patterns stay", START + NEXT * 3 + "play,wait:500," + NEXT * ENTRY["pulse"] + "err:1,play,wait:700,err:0,expect:screen=12,wait:4000," + looks, all_ten, file=ten)
    check("the card that was asked for is put in: what was made is kept", away + OUTER + NEXT + HOLDS + "expect:text=Insert an SD card$,wait:3000,cardin,wait:9000,expect:text=Card ready$," + BACK * 2 + "wait:300", lambda r: says(kept(r)["have"] == 1, kept(r)))
    check("the card that was asked for is put in, and it is left at once", away + OUTER + NEXT + HOLDS + "expect:text=Insert an SD card$,wait:3000,cardin,wait:400," + BACK + "wait:900", lambda r: says(kept(r)["have"] == 1, kept(r)))
    check("the card comes, and one place is taken: another one is found", away + OUTER + NEXT + HOLDS + "expect:text=Rigel$,cardin,wait:4000," + looks + "expect:text=Rigel$", lambda r: says(
        kept(r)["have"] == 7 and kept(r)["own"][1:3] == [theirs[0], theirs[2]] and kept(r)["own"][0] not in theirs, kept(r)), file=made(5))
    check("the card comes, and one place is taken: only that one gets another name", away + OUTER + NEXT + HOLDS + "cardin,wait:4000," + looks, lambda r: says(
        kept(r)["have"] == 15 and kept(r)["own"][1:4] == [theirs[1], theirs[2], theirs[0]], kept(r)), file=made(7))
    check("the card comes with ten, and one is new: nothing is lost", away + OUTER + NEXT + HOLDS + "cardin,wait:4000,forget," + looks + "expect:text=Delete one first$", lambda r: says(r.file("/A02OS.PUL") == ten, "changed"), file=ten)
    check("the card comes, and its file says that there are more than there can be: what was made is kept", away + OUTER + NEXT + HOLDS + "cardin,wait:4000,forget," + looks
          + "expect:notext=Delete one", lambda r: says(kept(r)["have"] & 3 == 3, kept(r)), file=made(0xfc01))
    check("without a card it is said once, and not again", away + OUTER + NEXT + PLAY + HOLDS + "expect:text=Insert an SD card$,wait:5000," + "volup,wait:20000,expect:notext=Insert,voldn,wait:20000,expect:notext=Insert," * 21,
          gaps=False)
    gone = DOWN * 5 + DOWN * ROWS.index("Delete pattern") + NEXT + "wait:300," + DOWN + PLAY + "wait:600,"
    check("..and one is deleted: then there is a place", away + OUTER + NEXT + HOLDS + "cardin,wait:4000," + DOWN + HOLDS + DOWN * 3 + NEXT + "expect:text=Mira$," + UP * 4 + gone + HOLDS + looks, lambda r: says(
        kept(r)["have"] == 0x3ff and kept(r)["own"][1:] == [theirs[0]] + theirs[2:] and kept(r)["own"][0] not in theirs, kept(r)), file=ten)

    def only_card(img):
        if img.endswith("own.img"):
            subprocess.run(["mdel", "-i", img, "::/A02OS.PUL"], check=True)
    check("the card has them from an earlier version: the player takes them over", START + FROM_HOME + "expect:text=Rigel$," + looks, lambda r: all_ten(r, "own") or says(r.file("/A02OS.PUL") == ten, "changed"),
          store="both", file=ten, first=only_card)
    def other_card(img):
        subprocess.run(["cp", img, Path(img).with_name("other.img")], check=True)
        subprocess.run(["mdel", "-i", img, "::/A02OS.PUL"], check=True)
    check("another card with patterns of its own: it has all of them then, and the first one keeps what it had", FIRST + OUTER + NEXT + HOLDS + "card:@/other.img,wait:2500," + looks, lambda r: says(
        kept(r, "other")["have"] == 7 and kept(r, "other")["own"][1:3] == [theirs[0], theirs[2]] and kept(r, "other")["own"][0] == kept(r)["own"][0] and kept(r)["have"] == 1, kept(r, "other"), kept(r)),
        file=made(5), first=other_card)
    check("a save goes wrong: the later copy stays until there is another", FIRST + OUTER + NEXT + HOLDS + NEXT + HOLDS + "badwrite:1," + PREV + HOLDS + "expect:text=Can't save," + PREV + HOLDS, lambda r: (lambda a, b: says(a - b == 1, a, b))(
        *(c["news"] for c in copies(r.file("/A02OS.PUL")))))
    check("the card out after it is kept: nothing is said", FIRST + OUTER + NEXT + HOLDS + "cardout,wait:3000,forget," + DOWN + HOLDS + "expect:notext=Insert")
    check("slow storage: no gap when it is kept", FIRST + looks + OUTER + NEXT + HOLDS, SECTOR=40000, WRITE=40000)
    check("those between are free", START + FROM_HOME + OUTER + NEXT + HOLDS + "expect:text=Mira$", lambda r: says(kept(r)["have"] == 7, kept(r)["have"]), file=made(5))
    good = made(1, number=len(NAMES))
    late = made(1, number=len(NAMES), news=6, own=bytes((9, 9, 0, 0, 4, 0) * 4) + bytes(8))
    spoiled = {
        "empty": b"", "noise": random.Random(SEED).randbytes(900), "cut off": good[:200], "of another form": good.replace(b"PLS1", b"PLS0"),
        "the first copy spoiled": bytes(340) + good[340:], "the second one spoiled": good[:512] + bytes(340), "both spoiled": good[:100] + b"\xff" + good[101:612] + b"\xff" + good[613:]}
    for what, b in spoiled.items():
        whole = len(copies(b)) and b[:4] != b"PLS0"
        check(f"its file: {what}", START + FROM_HOME + f"expect:text={'Rigel' if whole and 'form' not in what else 'Aurora'}$," + SPEAKER + OUTER + NEXT + HOLDS, lambda r: says(kept(r)["have"] & 1), file=b)
    check("the later copy counts", START + FROM_HOME + OUTER + "expect:text=9$," + NEXT + "expect:text=9$," + HOLDS, file=late[:340] + bytes(172) + good[:340])
    wild = bytes((200, 99, 77, 9, 88, 250) * 4) + bytes((250, 251, 1, 2, 3, 4, 5, 6))
    check("numbers that cannot be", START + FROM_HOME + SPEAKER + SECOND + DOWN * 8 + "wait:2000," + BACK + INNER + NEXT * 3 + PREV * 9, file=made(1, number=len(NAMES), own=wild), WILD=1)
    check("the power fails while it writes", FIRST + OUTER + "".join(f"next,wait:{1494 + i * 5},reset,wait:3500," + FROM_HOME + OUTER for i in range(7)) + NEXT + HOLDS,
          lambda r: says(kept(r)["have"] > 0), gaps=False, WRITE=4000)


def full(img):
    free = re.search(r"([\d ]+) bytes free", subprocess.run(["mdir", "-i", img, "::/"], capture_output=True, text=True, check=True).stdout)[1].replace(" ", "")
    with tempfile.NamedTemporaryFile(dir=D) as f:
        f.truncate(int(free))
        subprocess.run(["mcopy", "-i", img, f.name, "::/BIG.BIN"], check=True)


# ---------- buttons, and what comes in between ----------

def bright(img):
    """a style of one's own: dark words on a bright ground"""
    (style := Path(img).with_name("theme.txt")).write_text("background = #f6f6f0\nbackground2 = #e2e8ea\ntext = #182028\ndim = #60707c\naccent = #0078b4\n")
    subprocess.run(["mmd", "-i", img, "::/Style"], check=True)
    subprocess.run(["mcopy", "-i", img, style, "::/Style/theme.txt"], check=True)
    style.with_name("kept").write_bytes(struct.pack("<4I", *pack({"vol": 12, "look": 9 * LEVELS + 8})))  # after the nine that are built in


def program():
    check("on a bright ground: all pages have its colors from the first picture on", FIRST + "wait:2000," + (SECOND + "wait:2000," + DOWN * 2 + BACK + "wait:2000," + NEXT + "wait:2000,") * 2, first=bright)
    check("it plays when it opens, and stops", FIRST + "expect:text=Aurora$," + PLAY + "wait:9000," + QUIET + PLAY + SPEAKER + "wait:2000," + SPEAKER)

    def ring():
        """it opens around the corner that has just sounded, and is not cut off below the title: there is light in the middle of that line, where nothing stands"""
        r = simulate(FIRST + "wait:1500," + "".join(f"wait:33,shot:@/s{i}," for i in range(30)))
        if not r.end.startswith("done:"):
            return r.out[-500:]
        line = [np.frombuffer(Path(r.folder, f"s{i}").read_bytes()[-LCD[0] * LCD[1] * 3:], np.uint8).reshape(LCD[1], LCD[0], 3).astype(int).sum(2)[:19, 50:79] for i in range(30)]
        subprocess.run(["rm", "-rf", r.folder])
        return says(max(p[12:].max() for p in line) > 200 > 90 > max(p[:8].max() for p in line), [(p[12:].max(), p[:8].max()) for p in line])
    later("the ring around a corner is whole", ring)
    check("all patterns, and round", FIRST + "".join(f"expect:text={n}$," + NEXT for n in NAMES) + "expect:text=Aurora$," + PREV + "expect:text=Atlas$," + SPEAKER)
    check("up to nine corners, and none", FIRST + INNER + PREV * 10 + "expect:text=0$," + NEXT * 12 + "expect:text=9$," + SPEAKER + "expect:text=Rigel$")
    check("M stops at the outermost, VOL at the last row", FIRST + UP * 7 + "wait:200," + NEXT + "expect:text=Rigel$," + DOWN * 20 + "expect:text=Delete pattern$")
    check("the second page, and back", FIRST + SECOND + "".join(f"expect:text={r}$," for r in ROWS[:7]) + BACK + "wait:300,expect:notext=Melody,expect:text=Aurora$," + BACK + "wait:500,expect:screen=11," + QUIET)
    turns = "".join((NEXT * n + PREV * (n // 2) + DOWN) for n in (13, 7, 4, 7, 6, 40, 9))
    check("every value of every row", FIRST + SECOND + turns + "wait:300," + SPEAKER + "expect:text=Rigel$")
    check("one shape after the other on the second page", FIRST + "".join(UP * (i + 1) + DOWN * (i + 1) + SECOND + NEXT + "expect:text=Rigel$," + BACK + DOWN * (i + 1) for i in range(4)))
    check("headphones in, and out", FIRST + IN + WIRED + OUT + QUIET + "wait:4000," + QUIET + PLAY + "wait:500," + SPEAKER)
    check("the power menu, and back", FIRST + "power,wait:500," + QUIET + "wait:2000," + QUIET + BACK + "wait:900," + SPEAKER + PLAY + "wait:8000," + QUIET + "power,wait:500,back,wait:1500," + QUIET)
    check("switched off while it sounds", FIRST + OUTER + NEXT + HOLDS + "power,wait:300,play,wait:4000", ends="POWER OFF", gaps=False)
    check("the buttons locked", FIRST + "power,wait:300,down,play,wait:600," + SPEAKER + "next,wait:200,expect:text=Hold \ue001 to unlock$,m,wait:200,wait:3000,expect:text=Aurora$," + SPEAKER)
    check("it goes on in the dark", FIRST + "wait:260000,expect:dark," + SPEAKER + "wait:600000," + SPEAKER + "expect:dark," + BACK + "expect:light," + SPEAKER, DRAW=9000)
    check("it rests in the dark, and Play wakes it", FIRST + PLAY + "wait:75000,expect:dark," + QUIET + "play,wait:300,expect:light," + PLAY + "wait:300," + SPEAKER)
    check("steps are counted beside it", FIRST + "walk:110,wait:60000,expect:steps>95,expect:text=Aurora$," + SPEAKER + "expect:notext=Rigel")
    check("no buttons for the volume", FIRST + SECOND + DOWN * 7 + "expect:text=Volume$," + PREV * 16 + "expect:loud<20," + NEXT * 12 + "expect:loud>90," + SPEAKER + BACK, NOVOL=1)
    check("the volume, in its title", FIRST + "volup,wait:200,expect:loud>100,voldn,voldn,voldn,wait:300," + SPEAKER + SECOND + "forget,voldn,wait:300,expect:notext=Aurora,wait:2500,expect:text=Aurora$")
    check("an alarm in between", FIRST.replace("wait:700", "wait:400") + "until:rings=1,wait:1500,expect:screen=12,m,wait:9000,expect:rings=0," + QUIET + PLAY + "wait:500," + SPEAKER, CLOCK="2026-12-30 06:59:40" + chip("2026-12-30 07:00", 0))
    check("the sleep timer", START + NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["sleep"] + PLAY + "wait:300,expect:on=15 min$," + BACK * 2 + "wait:300,expect:screen=0," + PREV * 2 + FROM_HOME.removeprefix(NEXT * 3) + "wait:910000",
          ends="POWER OFF", gaps=False)
    song = START + "play,wait:400,play,wait:400,play,wait:900,expect:screen=100," + SPEAKER + BACK * 3 + "wait:300,expect:screen=0,"
    check("a song makes way for it, and is offered again", song + FROM_HOME + SPEAKER + "expect:playing=0," + BACK * 2 + "wait:300,expect:screen=0,expect:text=Continue your song?$," + QUIET)
    check("it cannot be read", START + NEXT * 3 + "play,wait:500," + NEXT * ENTRY["pulse"] + "play,wait:900,expect:screen=11,expect:text=Can't open: try again$," + QUIET, NOPROGRAM=10 + ENTRY["pulse"])
    check("its instrument cannot be read", START + NEXT * 3 + "play,wait:500," + NEXT * ENTRY["pulse"] + "play,wait:900,expect:screen=11," + QUIET + "set:NOPART=,play,wait:900,expect:screen=12," + SPEAKER, NOPART="SYNTH")
    check("the card out and in again", FIRST + "cardout,wait:3000," + SPEAKER + "expect:screen=12,cardin,wait:4000," + SPEAKER + "expect:screen=12")
    check("the battery gets low", FIRST + "battery:640,until:text=Battery low$,wait:3000,expect:text=Aurora$," + SPEAKER)
    check("slow everything", FIRST + NEXT + OUTER + NEXT * 4 + SECOND + NEXT * 2 + BACK + "wait:5000", DRAW=14000, PULSE=9000, WRITE=4000)
    paired = START + "next,play,wait:4500,expect:bt=5,back,wait:200," + FROM_HOME.replace(NEXT, "", 1) + AIR
    check("Bluetooth", paired + "wait:3000," + AIR + NEXT + "volup,wait:300," + AIR + "btkey:46,wait:9000," + QUIET + "btkey:44,wait:900," + AIR, BTPAIRED=1)
    check("Bluetooth, lost and back", paired + "btdrop,wait:400," + QUIET + "expect:text=Connection lost$,wait:7000,expect:bt=5," + AIR, BTPAIRED=1)
    alone = paired + "btaway:1,wait:500," + QUIET + "play,wait:500,expect:screen=7,down,play,wait:1200,expect:screen=12," + SPEAKER
    check("Bluetooth, away: the speaker", alone, BTPAIRED=1)
    for draw, late in (1300, 0), (9000, 3), (14000, 0), (14000, 7):  # the title is drawn anew when they come. A piece of sound that is due meanwhile is for them
        check(f"Bluetooth comes while the speaker sounds, {draw} {late}", alone + f"wait:{1000 + late},btcall,wait:1500,expect:bt=5," + AIR, BTPAIRED=1, DRAW=draw)


def moves(what):
    """the player in a hand: shaken twice, or leant to the side, or carried about; 62.5 times a second, 4096 = 1 g"""
    r = random.Random(f"{SEED} {what}")
    out = []
    for i in range(int(62.5 * 40)):
        t = i / 62.5
        x, y, z = .05, -.55, .83
        if what == "shaken" and 12 < t < 13.2:
            x += 2.4 * math.sin(t * 2 * math.pi * 3.3)
        if what == "leant" and t > 12:
            x = min(.75, (t - 12) * .6)
            z = math.sqrt(max(0, 1 - x * x - y * y))
        if what == "nudged" and 12 < t < 12.15:
            x += 1.1
        out += [int(4096 * (v + r.gauss(0, .01))) & ~3 for v in (x, y, z)]
    f = D / f"moves {what}"
    f.write_bytes(struct.pack(f"<{len(out)}h", *(max(-32768, min(32764, v)) for v in out)))
    return f


def motion():
    till = lambda ms: f"wait:{ms - 3500 - 1420 - ENTRY['pulse'] * 121},"  # from the first start on
    check("shaken: another pattern", FIRST + till(14500) + "expect:text=Rigel$," + SPEAKER + HOLDS, lambda r: says(kept(r)["have"] == 1 and all(0 < kept(r)["own"][0][s * 6] < 10 for s in range(4)), kept(r)), WALK=moves("shaken"))
    check("shaken while it rests: it begins", FIRST + PLAY + till(14500) + "expect:text=Rigel$," + SPEAKER, WALK=moves("shaken"))
    check("shaken on the second page: it shows the new one", FIRST + SECOND + "forget," + till(14500) + "expect:text=Rigel$,expect:text=Melody$," + SPEAKER, WALK=moves("shaken"))
    check("shaken with the buttons locked: nothing", FIRST + "power,wait:300,down,play," + till(14500) + "expect:text=Aurora$,expect:notext=Rigel," + SPEAKER, WALK=moves("shaken"))
    check("nudged: nothing", FIRST + till(14500) + "expect:text=Aurora$,expect:notext=Rigel", WALK=moves("nudged"))
    check("ten are all: shaken, and none makes way", START + FROM_HOME + NEXT + till(14300) + "expect:text=Delete one first$,expect:text=Aurora$," + HOLDS, lambda r: says(kept(r)["have"] == 0x3ff and kept(r)["own"] == copies(made(0x3ff))[0]["own"]),
          file=made(0x3ff, number=len(NAMES) + 9), WALK=moves("shaken"))
    check("what nobody can guess is said once", FIRST + "wait:8000,until:text=Shake for a new one$,wait:4000," + ON + "expect:notext=Shake," + HOLDS + BACK * 2 + "expect:screen=0," + AGAIN + "wait:14000,expect:notext=Shake")
    check("no sensor: nothing is said of it", FIRST + "".join("wait:900,expect:notext=Shake," for _ in range(16)), WALK=None)

    def filtered():
        """leant to the right it opens, and it is brighter: how much there is above 3 kHz"""
        bright = {}
        for what in "leant", "still":
            r = simulate(FIRST + "wait:20000", PCM="@/pcm", WALK=moves(what))
            if not r.end.startswith("done:"):
                return r.out[-500:]
            x = np.frombuffer(Path(r.folder, "pcm").read_bytes(), "<i2").reshape(-1, 2)[-8 * HZ:].sum(1) / 65536
            f = np.abs(np.fft.rfft(x)) ** 2
            bright[what] = 10 * math.log10(f[len(f) * 3000 // (HZ // 2):].sum() / f.sum())
            subprocess.run(["rm", "-rf", r.folder])
        return says(abs(bright["leant"] - bright["still"]) > 4, bright)
    later("leant: the filter opens or closes", filtered)


# ---------- recordings ----------

def tape(r, name="Aurora 1.wav", store="card"):
    b = r.file(f"/REC/{name}", store)
    riff, size, kind, fmt, n, how, ch, hz, rate, block, bits = struct.unpack("<4sI4s4sIHHIIHH", b[:36])
    mark, data = struct.unpack("<4sI", b[8184:8192])  # what comes before the sound is as long as a piece of it
    x = samples(b[8184:8192 + data])
    tail = level(x[-HZ // 10:])
    ok = riff + kind + fmt == b"RIFFWAVEfmt " and (how, ch, hz, rate, block, bits) == (1, 2, HZ, HZ * 4, 4, 16) and size == len(b) - 8 and data == len(b) - 8192 and mark == b"data"
    return says(ok and 55 * HZ < len(x) < 75 * HZ and -22 < level(x[:50 * HZ]) < -11 and tail < -55, len(b), size, data, len(x) / HZ, level(x), tail)


def recordings():
    done = TAPE + "expect:text=Record 1 minute$," + NEXT
    whole = done + "until:text=Saved in Memos$,wait:400," + SPEAKER
    for store in "card", "own":
        check(f"one minute of it, {store}", FIRST + whole + BACK * 2 + "wait:300", lambda r, s=store: tape(r, store=s) or says(r.names("/REC", s) == ["Aurora 1.wav"], r.names("/REC", s)), store=store)
    check("Play begins it, too, and ends it", FIRST + done.replace(NEXT, PLAY) + QUIET + "until:text=Saved in Memos$,wait:400," + SPEAKER + PLAY + "wait:9000,play,wait:900," + SPEAKER, lambda r: tape(r) or says(r.names("/REC") == ["Aurora 1.wav"], r.names("/REC")))
    check("the next one gets another number", FIRST + whole + "wait:3000," + NEXT + "until:text=Saved in Memos$", lambda r: tape(r) or tape(r, "Aurora 2.wav"))
    check("it can be heard among the memos", FIRST + whole + BACK * 3 + "wait:300,expect:screen=0," + "play,wait:500," + PREV * (ENTRY["pulse"] - ENTRY["recorder"]) + "play,wait:900,expect:text=Aurora 1$," + DOWN + PLAY + "wait:1200," + SPEAKER
          + "wait:62000," + SPEAKER + "wait:15000," + QUIET)
    for k in "back", "play":
        check(f"{k} ends it, and nothing stays", FIRST + done + f"wait:9000,{k},wait:900,expect:screen=12," + SPEAKER, lambda r: says(not r.names("/REC"), r.names("/REC")))
    check("the power menu ends it", FIRST + done + "wait:9000,power,wait:600," + QUIET + BACK + "wait:900," + SPEAKER, lambda r: says(not r.names("/REC"), r.names("/REC")))
    check("in the dark it goes on", FIRST + done + "wait:55000," + "until:text=Saved in Memos$", tape, WRITE=1500)
    check("the card out while it records", FIRST + done + "wait:9000,cardout,wait:3000,expect:screen=12," + SPEAKER)
    check("the card is full", FIRST + done + "wait:700,expect:text=Can't save: is it full?$,wait:900," + SPEAKER, lambda r: says(not r.names("/REC"), r.names("/REC")), first=full)

    def nearly(img):
        full(img)
        subprocess.run(["mdel", "-i", img, "::/Music/one.wav"], check=True)  # 8.6 MB: not quite a minute
    check("the card gets full", FIRST + done + "until:text=Can't save: is it full?$,wait:900," + SPEAKER, lambda r: says(not r.names("/REC"), r.names("/REC")), first=nearly)
    check("a card that is locked, a recording", "readonly:2," + FIRST + done + "wait:300,expect:text=Card is locked$,wait:900," + SPEAKER)
    check("no storage, a recording", FIRST + done + "wait:300,expect:text=Insert an SD card$,wait:900," + SPEAKER, store="none")
    check("no card, a recording: it is put in, and then it goes", START + "cardout,wait:3000," + FROM_HOME + done + "wait:300,expect:text=Insert an SD card$,wait:3000,cardin,wait:1500," + NEXT + "until:text=Saved in Memos$,wait:400," + SPEAKER, tape)
    check("writes fail", FIRST + done + "wait:5000,readonly:1,wait:4000," + SPEAKER)
    check("an alarm waits for it", FIRST + done + "until:text=Saved in Memos$,wait:4000,expect:rings=1,m,wait:4000,expect:rings=0", tape, CLOCK="2026-12-30 06:59:40" + chip("2026-12-30 07:00", 0), gaps=False)
    check("switched off meanwhile", FIRST + done + "wait:9000,power,wait:300,play,wait:4000", lambda r: says(not r.names("/REC"), r.names("/REC")), ends="POWER OFF", gaps=False)


# ---------- anything at all ----------

def anything(i):
    r = random.Random(f"{SEED} {i}")
    keys = "next prev m down play back".split() * 5 + ["volup", "voldn", "fwd,fwd", "rwd,rwd,rwd", "power,wait:200,back", "power,wait:300,down,play,wait:900,ladder:560,wait:2300,ladder:837", "ladder:700", "ladder:837", "cardout", "cardin"]
    steps = FIRST
    for _ in range(70):
        k = r.choice(keys)
        steps += f"{k},wait:{r.choice((0, 5, 30, 120, 120, 300, r.randrange(4000)))},"
    env = dict(store=r.choice(("card", "own", "both", "none")), DRAW=r.choice((3700, 9000)), PULSE=r.choice((4000, 7000)), WRITE=r.choice((400, 1500)))
    r = simulate(steps, gaps=False, **env)
    ok = r.end.startswith(("done:", "POWER OFF")) and not any(w in r.out for w in BAD)
    subprocess.run(["rm", "-rf", r.folder])
    return "" if ok else f"{steps[len(FIRST):]} {env}: {r.out[-700:]}"


def main():
    src = HERE.parent / "os"
    subprocess.run(["gcc", "-DSIM", "-O2", "-g", "-fsanitize=undefined,address", "-fno-sanitize=alignment", "-fno-sanitize-recover=undefined", f"-I{src}/src", f"-I{src}/lib/fatfs", HERE / "instrument.c", "-lm", "-o", D / "instrument"], check=True)
    cards()
    later("each corner at its sample", corners)
    for i in range(6):
        later(f"patterns by chance, {i}", lambda i=i: by_chance(SEED * 100 + i))
    for i, n in enumerate(NAMES):
        later(f"{n} sounds well", lambda i=i: sounds_well(i))
    program()
    file_checks()
    motion()
    recordings()
    for i in range(12):
        later(f"anything at all, {i}", lambda i=i: anything(i))
    bad = 0
    for r in results:
        name, wrong = r.result()
        bad += bool(wrong)
        print(f"FAIL {name}: {wrong}" if wrong else f"ok   {name}", flush=True)
    print(f"{len(results)} checks, {bad} failed")
    sys.exit(bool(bad) or not results)


if __name__ == "__main__":
    main()
