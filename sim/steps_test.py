#!/usr/bin/env python3
"""The step counter: how well it counts walks that are made up (gait.py), that it counts nothing where nobody walks, its file, its
days, its screens, and that the rest of the player does not notice it. steps_test.py [part of a check's name]
SEED=N: other walks"""
import datetime, os, random, re, struct, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import fat, files_test, gait
from days import DAYS, PIECE, WALKS, WISHES, day, known, made, number, place, summed, walk, walk_place, walks as walks_of, wish, year
from rows import ENTRY, ROW
from wakes import chip
sys.path.insert(1, str(Path(__file__).resolve().parent.parent / "tools"))
import kept
import player

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
only = sys.argv[1] if len(sys.argv) > 1 else ""
SEED = int(os.environ.pop("SEED", 1))
JOBS = int(os.environ.get("JOBS", 4))
pool, makers = ThreadPoolExecutor(JOBS), ProcessPoolExecutor(JOBS)
results = []
ENV = {**{k: v for k, v in os.environ.items() if k not in ("WALK", "CLOCK", "BUILTIN")}, "ASAN_OPTIONS": "detect_leaks=0"}
BAD = ("FAILED", "Sanitizer", "runtime error")
ENDS = ("done:", "POWER OFF", "RESTART", "REBOOT STOCK", "USB RECOVERY")  # where random buttons may lead to


def stored(img): return subprocess.run(["mtype", "-i", img, "::/A02OS.STP"], capture_output=True).stdout


# ---------- running ----------

def wav(secs):
    n = int(22050 * secs) * 2
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) \
        + b"".join(struct.pack("<h", (i * 97 & 4095) - 2048 << 3) for i in range(5000)) * (n // 10000)


def cards():
    for name in ("card", "own"):
        with open(D / name, "wb") as f:
            f.truncate(36 << 20 if name == "card" else 72 << 20)
        empty(D / name, *(["-S", "1024"] if name == "own" else []))
    (D / "a.wav").write_bytes(wav(330))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=70:a=0.004:r=96000:c=white", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", "-ac", "2", D / "a.flac"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=90:a=0.4:r=48000", "-ac", "2", *"-c:a aac -aac_pns 0 -aac_ms 0 -aac_tns 0 -b:a 320k".split(), D / "a.m4a"], check=True)
    for name in ("card", "own"):
        songs(D / name)


def empty(img, *how):
    """formatted: what was on it is still there, but nobody knows"""
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", *how, img], check=True, stdout=subprocess.DEVNULL)


def songs(img):
    subprocess.run(["mmd", "-i", img, "::/Music", "::/Music/A", "::/Music/B"], check=True)
    subprocess.run(["mcopy", "-i", img, D / "a.wav", "::/Music/A/one.wav"], check=True)
    subprocess.run(["mcopy", "-i", img, D / "a.flac", "::/Music/B/two.flac"], check=True)


def demanding(img):
    """its first song needs much of the card and of the processor"""
    subprocess.run(["mdel", "-i", img, "::/Music/A/one.wav"], check=True)
    subprocess.run(["mcopy", "-i", img, D / "a.m4a", "::/Music/A/one.m4a"], check=True)


def used(img):
    """somebody else had it, with a year of days"""
    subprocess.run(["mcopy", "-i", img, "-", "::/A02OS.STP"], input=made(*year(datetime.date(2026, 12, 30))[1], (WISHES, wish(9, goal=4000, height=199))), check=True)
    empty(img)
    songs(img)


def formats():
    """every kind of card, with large clusters and with the smallest, where whatever is written lies in as many pieces as possible"""
    for kind, mb, size in ("fat16", 31, 512), ("fat16", 200, 32768), ("fat32", 40, 512), ("fat32", 2200, 32768), ("exfat", 40, 512), ("exfat", 200, 32768):
        def fresh(img, kind=kind, mb=mb, size=size):
            os.truncate(img, 0)
            os.truncate(img, mb << 20)
            subprocess.run(["mkfs.exfat", "-c", str(size), img] if kind == "exfat" else ["mkfs.fat", "-F", kind[3:], "-s", str(size // 512), img], check=True, stdout=subprocess.DEVNULL)
            v = fat.Volume(fat.opened(img))
            for path, data in ("/Music", None), ("/Music/A", None), ("/Music/A/one.wav", (D / "a.wav").read_bytes()):
                v.add(path, data)
            if size == 512:
                v.leave(3)
            v.settle()
        yield f"{kind}, clusters of {size} bytes", kind, fresh


def full(img):
    free = re.search(r"([\d ]+) bytes free", subprocess.run(["mdir", "-i", img, "::/"], capture_output=True, text=True, check=True).stdout)[1].replace(" ", "")
    with tempfile.NamedTemporaryFile(dir=D) as f:
        f.truncate(int(free))
        subprocess.run(["mcopy", "-i", img, f.name, "::/BIG.BIN"], check=True)


class Ran:
    """what a run of the simulator has said and left behind"""
    def __init__(self, out, errors, img, folder):
        self.out, self.end, self.img, self.folder = (out + errors.strip(".\n")).strip(), out.strip().split("\n")[-1], img, folder
        self.says = [dict(zip("ms steps secs date walk walked sure there mode looks".split(), v)) for v in
                     re.findall(r"^(\d+) ms: (\d+) steps in (\d+) s on ([\d-]+), walk (\d+) in (\d+) s, sure (\d), there (\d), mode (\w\w), (\d+) looks$", self.out, re.M)]

    def __getitem__(self, what):
        """steps[-1] of what was printed with `steps`"""
        return [int(s[what]) for s in self.says]


def simulate(steps, store="card", file=None, second=None, after=None, first=None, **env):
    """store: the card, the player's own storage, both, or none. file: what is in the counter's file beforehand; second: the same for
    another card, two.img. after: the player as that run has left it. first: what is done to the cards before"""
    d = after.folder if after else tempfile.mkdtemp(dir=D)
    img = {k: f"{d}/{k}.img" for k in ("card", "own") if store in (k, "both")}
    for k in img if not after else ():
        subprocess.run(["cp", "--reflink=auto", D / k, img[k]], check=True)
        if file is not None:
            subprocess.run(["mcopy", "-i", img[k], "-", "::/A02OS.STP"], input=file, check=True)
    if second is not None:
        subprocess.run(["cp", "--reflink=auto", D / "card", f"{d}/two.img"], check=True)
        if second:
            subprocess.run(["mcopy", "-i", f"{d}/two.img", "-", "::/A02OS.STP"], input=second, check=True)
    for k in Path(d).glob("*.img") if first else ():
        first(k)
    if "own" in img:
        env = {"BUILTIN": img["own"], "BUILTIN_WRITE": "0", **env}
    env = {"REDRAW": "1", "WALK": "1", "CLOCK": "2026-12-30 12:00:00", "KEPT": "@/kept", **env}
    p = subprocess.run(["nice", SIM, img.get("card", "none"), steps.strip(",").replace("@", d)], capture_output=True, text=True, errors="replace",
                       env={**ENV, **{k: str(v).replace("@", d) for k, v in env.items() if v is not None}})
    return Ran(p.stdout, p.stderr, img.get("card") or img.get("own"), d)


def later(name, go):
    """go: says what this was, and what is wrong. If it breaks off that is wrong, too, and all the others go on"""
    def run():
        try:
            return go()
        except Exception as e:
            return name, f"{type(e).__name__} {str(e)[-700:]}"
    results.append(pool.submit(run))


def check(name, steps, look=None, ends="done:", **env):
    """look: is called with what came of it, and says what is wrong. ends: how the last line begins that the simulator prints; one that
    has not run says nothing at all"""
    def go():
        r = simulate(steps, **env)
        if not r.end.startswith(ends) or any(w in r.out for w in BAD):
            return name, r.out[-700:] or "it said nothing"
        try:
            wrong = look(r) if look else ""
        except (AssertionError, IndexError, KeyError, struct.error) as e:
            wrong = f"{type(e).__name__} {e}"
        subprocess.run(["rm", "-rf", r.folder])
        return name, wrong and f"{wrong}\n{r.out[-300:]}"
    if only in name:
        later(name, go)


def says(ok, *what): return "" if ok else " ".join(str(w) for w in what) or "wrong"


def group(n, space=" "): return f"{n // 1000}{space}{n % 1000:03}" if n > 999 else str(n)  # as the large figures are


def said(n): return group(n, "\u202f")  # the same in a text: a space that does not end the number


# ---------- where things are ----------

UP, DOWN, NEXT, PREV, PLAY, BACK = (k + ",wait:120," for k in ("m", "down", "next", "prev", "play", "back"))
START = "wait:3500,"
OPEN = NEXT * 3 + "play,wait:500,expect:screen=11," + NEXT * ENTRY["steps"] + "play,wait:700,expect:screen=12,"
WALK, GOAL = (OPEN + (NEXT + "wait:600,") * i for i in (1, 2))
MONTH = OPEN + PLAY + "wait:600,"
COUNTING = DOWN * 4  # the last of the rows below the goal
REDRAWN = "down,wait:100,"  # today is the last day: VOL does nothing there but to draw the page anew
HOME = BACK * 4 + "expect:screen=0,"
AGAIN = "play,wait:500,expect:screen=11,play,wait:700,expect:screen=12,"  # where it is found once it has been used
OFF = "power,wait:300,play,wait:9000,"  # and then off:SECONDS
WAKE = "back,wait:300,"  # after a minute the screen is dark
SONG = "play,wait:300,play,wait:300,play,wait:900,expect:screen=100,"
MIN = "wait:60000,"


# ---------- counting ----------

def walked(seed, pace, place, steps, stairs=False):
    r = random.Random(f"{SEED} {seed} {pace} {place}")
    return gait.sensed(r, gait.still(r, 5) + gait.walk(r, steps, pace * r.uniform(.96, 1.04), place, r.uniform(.8, 1.2), stairs) + gait.still(r, 6))


def count(moves):
    """how many steps the player finds in this"""
    f = tempfile.NamedTemporaryFile(dir=D, delete=False)
    f.write(moves)
    f.close()
    r = simulate(f"wait:{len(moves) * 8 // 3 + 200},steps", store="none", WALK=f.name)
    os.unlink(f.name)
    if not r.says or any(w in r.out for w in BAD):
        raise AssertionError(r.out[-400:])
    return r["steps"][-1]


def walks():
    for name, pace, stairs in (("slow", 82, 0), ("usual", 108, 0), ("brisk", 126, 0), ("up stairs", 94, 1), ("running", 164, 0)):
        for title, places in (("in the hand", ["hand", "arm"]), ("in a pocket", ["front pocket", "back pocket", "shirt"]), ("in a bag", ["bag"])):
            if only not in f"{name}, {title}":
                continue
            jobs = [(place, makers.submit(walked, i, pace, place, 300, stairs)) for place in places for i in range(6 // len(places))]

            def go(jobs=jobs, name=name, title=title):
                off = [count(moves.result()) / 3 - 100 for _, moves in jobs]
                usual, worst = sum(abs(x) for x in off) / len(off), max(off, key=abs)
                return f"{name}, {title}: {usual:.1f} % off on average, {worst:+.1f} % at most", says(usual < 4 and abs(worst) < 12, "too much")
            later(f"{name}, {title}", go)


def short(steps, seed):
    return walked(seed, 108, "hand", steps)


def beginnings():
    """the first steps count once there is a rhythm, and then all of them"""
    if only not in "the first steps":
        return
    jobs = {n: [makers.submit(short, n, i) for i in range(4)] for n in (3, 20, 40)}

    def go():
        got = {n: [count(m.result()) for m in moves] for n, moves in jobs.items()}
        return f"the first steps: {got}", says(not any(got[3]) and all(abs(x - n) <= 3 for n in (20, 40) for x in got[n]), "wrong")
    later("the first steps", go)


def none(kind, seed, secs, **more):
    r = random.Random(f"{SEED} {kind} {seed}")
    return gait.sensed(r, gait.still(r, 4) + getattr(gait, kind)(r, secs, **more))


def nobody():
    """kind of movement, how long, and how many steps an hour are tolerated"""
    for name, kind, secs, most, more in (("typing beside it", "typing", 600, 0, {}), ("pressing its buttons", "buttons", 600, 6, {}), ("going through a list", "buttons", 300, 12, {"every": .45}),
                                         ("a car", "car", 1200, 60, {}), ("a bus", "bus", 1200, 200, {}), ("a train", "train", 900, 30, {}), ("a washing machine", "washing", 1200, 1000, {}),
                                         ("being handled", "handled", 600, 400, {}), ("shaking it", "shaking", 60, 3000, {})):
        if only not in name:
            continue
        jobs = [makers.submit(none, kind, i, secs, **more) for i in range(2)]

        def go(jobs=jobs, name=name, secs=secs, most=most):
            got = [count(m.result()) * 3600 // secs for m in jobs]
            return f"{name}: {got} steps an hour", says(sum(got) / len(got) <= most, "more than", most)
        later(name, go)


def counting():
    walks()
    beginnings()
    nobody()
    check("lying still for an hour: nothing", "wait:1700000,volup,wait:1700000,volup,wait:200000,steps", lambda r: says(r["steps"] == [0] and r["sure"] == [0], r.says), store="none")
    check("25 looks a second, and none while it is off", START + "steps," + MIN + "steps," + WAKE + GOAL + COUNTING + PLAY + "steps," + MIN + "steps," + WAKE + PLAY + "steps,wait:10000,steps",
          lambda r: says(1495 <= r["looks"][1] <= 1505 and r["looks"][3] == 0 and 248 <= r["looks"][5] <= 253 and [s["mode"] for s in r.says] == ["1c", "1c", "9e", "9e", "1c", "1c"], r.says))
    check("a walk of an hour, dark, without any storage", START + "walk:112," + MIN * 60 + "steps", lambda r: says(abs(r["steps"][0] - 6720) < 30, r.says), store="none")


# ---------- the day and its file ----------

NEW_YEAR = datetime.date(2027, 1, 1)
TODAY = datetime.date(2026, 12, 30)


def days(r): return known(stored(r.img))[0]


def midnight(eve, clock):
    def look(r):
        got, after = days(r), eve + datetime.timedelta(1)
        return says(abs(got.get(eve, 0) - 120) < 6 and abs(got.get(after, 0) - 180) < 6 and abs(got[eve] + got[after] - r["walk"][-1]) <= 1, got, r.says)
    check(f"midnight on {eve}, walking", START + "walk:120,wait:150000,walk:0,wait:5000,steps," + OFF + "off:5,wait:3500,steps", look, CLOCK=clock)


def borrowed(r):
    """as long as a computer had the card nothing was saved, and the day waited; both days are in the file now, and all the others"""
    y, new, eve, got, was = year(TODAY)[0], TODAY + datetime.timedelta(1), r["steps"][0], days(r), [s["date"] for s in r.says]
    old = {k: v for k, v in y.items() if (k.month, k.day) != (new.month, new.day)}
    return says(eve > 170 and r["steps"] == [eve, eve, 0][:len(was)] and was == [str(TODAY)] * 2 + [str(new)] * (len(was) - 2) and got == {**old, TODAY: eve, new: 0}, r.says, got.get(TODAY), got.get(new), len(got))


def filed():
    y, before = year(TODAY)
    for eve, clock in ((datetime.date(2026, 12, 31), "2026-12-31 23:58:56"), (datetime.date(2028, 2, 28), "2028-02-28 23:58:56"), (datetime.date(2028, 2, 29), "2028-02-29 23:58:56"),
                       (datetime.date(2027, 4, 30), "2027-04-30 23:58:56")):
        midnight(eve, clock)
    check("a year stays as it is when a day is added", START + "walk:110,wait:400000,walk:0,wait:3000,steps", lambda r: says(
        {k: v for k, v in days(r).items() if k != TODAY} == y and 520 < days(r)[TODAY] <= r["steps"][0], "changed", days(r).get(TODAY)), file=made(*before))
    check("today goes on after the player was off", START + "walk:110," + MIN + "walk:0,wait:4000,steps," + OFF + "off:600,wait:3500,steps,walk:110," + MIN + "walk:0,wait:4000,steps",
          lambda r: says(r["steps"][0] > 100 and r["steps"][1] == r["steps"][0] and abs(r["steps"][2] - 2 * r["steps"][0]) < 5, r.says))
    check("and after a restart, without any storage", START + "walk:110," + MIN + "steps,reset,wait:3500,steps,walk:110," + MIN + "steps", lambda r: says(r["steps"][0] > 100 and r["steps"][1] == r["steps"][0]
                                                                                                                       and r["steps"][2] > r["steps"][1] + 95, r.says), store="none")
    check("the clock set back by a day, and right again", START + "walk:110," + MIN * 2 + "walk:0,wait:3000,steps,clock:2026-12-29 12:00:00,wait:3000,steps,walk:110," + MIN + "walk:0,wait:3000,steps,"
          "clock:2026-12-30 12:05:00,wait:3000,steps," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][1] == y[TODAY - datetime.timedelta(1)] and r["steps"][2] > r["steps"][1] + 95 and r["steps"][3] == r["steps"][0] > 200 and r["steps"][4] == r["steps"][3]
                         and {k: v for k, v in days(r).items() if k not in (TODAY, TODAY - datetime.timedelta(1))} == {k: v for k, v in y.items() if k != TODAY - datetime.timedelta(1)}
                         and days(r)[TODAY - datetime.timedelta(1)] == r["steps"][2], r.says), file=made(*before))
    check("the clock set to another year, and right again", START + "walk:110," + MIN * 2 + "walk:0,wait:3000,steps,clock:2099-01-01 00:00:10,wait:3000,steps,clock:2026-12-30 12:05:00,wait:3000,steps",
          lambda r: says(r["steps"][0] > 200 and r["steps"][1] == 0 and r["steps"][2] == r["steps"][0], r.says))
    check("steps before the clock is set are that day's", START + "walk:110," + MIN + "walk:0,wait:3000,steps,clock:2027-01-01 08:00:00,wait:2000,steps," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][0] > 100 and r["steps"] == [r["steps"][0]] * 3 and days(r) == {NEW_YEAR: r["steps"][0]}, r.says, days(r)), CLOCK=None)
    for when, clock in (("while the program is closed", "clock:2026-12-30 12:00:00,wait:2000," + GOAL + COUNTING), ("while it was open", GOAL + HOME + "clock:2026-12-30 12:00:00,wait:2000," + AGAIN + (NEXT + "wait:600,") * 2 + COUNTING)):
        check(f"counting was off, and the clock is set {when}: the day in the file stays as it was", START + clock + "expect:text=Off," + PLAY + "expect:text=On$,wait:2000,steps," + OFF + "off:5,wait:3500,steps",
              lambda r: says(r["steps"] == [5000, 5000] and days(r)[TODAY] == 5000, r.says, days(r)), CLOCK=None, file=made((WISHES, wish(6, bits=1)), (place(TODAY, 0), day(TODAY, 5000))))
    check("steps before the clock is set, then counting is switched off and on: they are that day's, too", START + "walk:110," + MIN + "walk:0,wait:3000,steps," + WAKE + GOAL + COUNTING + PLAY + HOME + "clock:2026-12-30 12:00:00,wait:2000,"
          + AGAIN + (NEXT + "wait:600,") * 2 + COUNTING + PLAY + "wait:2000,steps," + OFF + "off:5,wait:3500,steps", lambda r: says(
              r["steps"][0] > 100 and r["steps"][1:] == [r["steps"][0] + 5000] * 2, r.says), CLOCK=None, file=made((place(TODAY, 0), day(TODAY, 5000))))
    check("a card that comes later: today's steps in it are added", START + "walk:110," + MIN + "walk:0,wait:3000,steps,card:@/two.img," + WAKE + "wait:3000," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][1] == r["steps"][0] + 3000, r.says), store="none", second=made((place(TODAY, 0), day(TODAY, 3000))))
    for name, back in (("ejects it", "pc:eject,until:text=Unplug now$,usb:0,wait:5000,steps,"), ("still has it when the player is switched off", "")):  # usbapp.c
        check(f"midnight while a computer has the card, and it {name}", START + "walk:110,wait:100000,walk:0,wait:5000,steps," + WAKE + "back,wait:300," + NEXT * 5 + "play,wait:300," + "down,wait:200," * ROW["copy"]
              + "play,until:text=Connected$," + MIN * 2 + "steps," + UP + "wait:200," + back + OFF, borrowed, "POWER OFF", CLOCK="2026-12-30 23:57:00", file=made(*before), USB="1", PC="1")
    check("a card that is exchanged gets today's steps", START + "walk:110," + MIN + "walk:0,wait:3000,steps,card:@/two.img," + WAKE + "wait:3000," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][0] > 100 and r["steps"][1] == r["steps"][0], r.says), second=b"")
    check("a card that nothing can be written to any more", START + "readonly:1,walk:110," + MIN * 6 + WAKE + OPEN + "steps," + HOME + "steps", lambda r: says(r["steps"][0] > 600, r.says))
    check("a card that is locked says so, and its days are known", START + "walk:110,readonly:2,card:@/two.img,wait:4000," + OPEN + "expect:text=Card is locked$," + UP + "wait:900,"
          + f"expect:text={group(y[TODAY - datetime.timedelta(1)])}$," + MIN * 6 + "steps", lambda r: says(r["steps"][0] > 600, r.says), store="none", second=made(*before))
    check("a card that is full", START + "walk:110," + MIN * 6 + WAKE + OPEN + "expect:text=Can't save,steps," + HOME + "steps", lambda r: says(r["steps"][0] > 600 and not known(stored(r.img))[0], r.says), first=full)
    check("a card that was formatted: the days on it are gone", START + "walk:110," + MIN + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500," + GOAL + f"expect:text={said(8000)}$,steps",
          lambda r: says(days(r) == {TODAY: r["steps"][0]} and len(stored(r.img)) == 32768, len(days(r)), len(stored(r.img))), first=used)
    check("and so they are if it comes later", START + "walk:110," + MIN + "walk:0,wait:3000,steps,card:@/two.img," + WAKE + "wait:3000," + OFF + "off:5,wait:3500," + GOAL + f"expect:text={said(8000)}$,steps",
          lambda r: says(known(stored(f"{r.folder}/two.img"))[0] == {TODAY: r["steps"][0]}), store="none", second=b"", first=used)
    check("without a card: the built-in storage", START + "walk:110," + MIN + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][0] > 100 and r["steps"][1] == r["steps"][0] == days(r)[TODAY], r.says), store="own")
    check("a built-in storage that can only be read: it counts all the same", START + "walk:110," + MIN + "steps," + WAKE + OPEN + "until:text=Days need a card$," + MIN + "steps",
          lambda r: says(r["steps"][0] > 100 and r["steps"][1] > r["steps"][0] + 100 and not stored(r.img), r.says), store="own", BUILTIN_WRITE=None)
    # Why no day is kept, and what helps: nobody has to buy a card because the player's own storage has closed
    missing, closed, locked, lock = "Days need a card", "Built-in: see Settings", "Card is locked", "readonly:2,cardout,wait:900,cardin,wait:4000,"
    for what, before_, why, env in (("it writes, and there is no card", "", "", dict(store="own")), ("it writes, and there is a card", "", "", dict(store="both")), ("it writes, and the card is locked", lock, "", dict(store="both")),
                                    ("it only reads, and the card is locked", lock, locked, dict(store="both", BUILTIN_WRITE=None)), ("closed until the next start", "shut:1,", closed, dict(store="own")),
                                    ("closed until the next start, and there is a card", "shut:1,", closed, dict(store="both")),
                                    ("closed for good", "shut:-2,", closed, dict(store="own")), ("closed, and there is a card", "shut:-2,", "", dict(store="both")), ("closed, and the card is locked", "shut:-2," + lock, locked, dict(store="both"))):
        check(f"why no day is kept: {what}", START + before_ + OPEN + "wait:900," + (f"expect:text={why}$," if why else "") + "".join(f"expect:notext={t}," for t in (missing, closed, locked) if t != why), **env)
    check("why no day is kept: it closes just then", START + OPEN + "wait:900,shut:-2," + f"until:text={closed}$,expect:notext={missing}", store="own")
    check("both: what the card knows is shown, too", START + DAY_BACK, store="both", file=made((place(TODAY - datetime.timedelta(1), 0), day(TODAY - datetime.timedelta(1), 7654))))
    # What the player's own storage knows is known also when it has closed, and what a card knows also when the player keeps everything in itself
    ago = lambda n: TODAY - datetime.timedelta(n)
    walks_there = lambda *numbers, more=1000: [(walk_place(i, copy), walk(i, number(ago(60 - i)) * 86400 + 3600 * 8, 700, more + i, 640, 650)) for i in numbers for copy in (0, 1)]
    known_walks = lambda *steps: NEXT + "wait:600," + "".join(UP + f"wait:1200,expect:text={said(n)}$," for n in steps)
    old = made((WISHES, wish(5, goal=6500, bits=32)), (place(ago(1), 0), day(ago(1), 7654)), *walks_there(1, 2))
    check("closed from the start: its days, the walks and the goal are known", START + DAY_BACK + known_walks(1002, 1001) + PREV + GOAL_IS.format(said(6500)), store="own", file=old, SHUT=-2)
    newer = made((WISHES, wish(6, goal=9000, bits=32)), (place(ago(2), 0), day(ago(2), 4321)), (place(TODAY, 0), day(TODAY, 3000)), *walks_there(3))
    for store in "own", "both":  # until the next good start: nothing goes anywhere else, where nobody would look for it then
        check(f"closed from the start, and only for now, {store}: its days, the walks and the goal are known, and nothing is written", START + "walk:110," + DAY_BACK + known_walks(1002, 1001) + PREV + GOAL_IS.format(said(6500))
              + PLAY + UP + PLAY + "wait:900,walk:0,wait:400000", lambda r, both=store == "both": says([stored(f"{r.folder}/{k}.img") for k in ("own", "card") if Path(f"{r.folder}/{k}.img").exists()] == [old, newer][:1 + both], r.says),
              store=store, first=put(old, newer), SHUT=1)
    check("it closes while a day is on show: that stays", START + DAY_BACK + "shut:-2,wait:6000,expect:text=7 654$," + known_walks(1002, 1001) + PREV + GOAL_IS.format(said(6500)), store="own", file=old)
    check("closed, and a card goes on with it: both are known", START + "steps," + DAY_BACK + UP + "wait:900,expect:text=4 321$," + known_walks(1003, 1002, 1001) + PREV + GOAL_IS.format(said(9000)), lambda r: says(r["steps"] == [3000], r.says),
          store="both", first=put(old, newer), SHUT=-2)
    check("the card of somebody else changes neither the goal nor the walks", START + OPEN + known_walks(1002, 1001) + UP + "wait:900,expect:notext=" + said(2002) + "," + PREV + GOAL_IS.format(said(6500)), store="both",
          first=put(old, made((WISHES, wish(50, goal=12000, bits=32)), *walks_there(*range(1, 51), more=2000))))
    def moves_in():
        """A version that kept everything on the card is followed by one that writes to the player itself"""
        begin = START + "steps," + OPEN + "wait:3000," + NEXT + "wait:600,walk:112," + PLAY + MIN + WAKE + PLAY + UP + "wait:300,walk:0,wait:9000," + HOME + OFF
        r = simulate(begin, store="both", first=put(card=newer))
        assert r.end.startswith("POWER OFF"), r.out[-500:]
        there = walks_of(stored(f"{r.folder}/own.img"))
        last = known_walks() + f"expect:text={said(there[4][2])}$,"  # it is on show until somebody starts another one
        r2 = simulate(START + "steps," + OPEN + UP * 2 + "wait:900,expect:text=4 321$," + last + UP + f"wait:1200,expect:text={said(1003)}$," + PREV + GOAL_IS.format(said(9000)), store="both", after=r, KEPT=None)
        r3 = simulate(START + "steps," + OPEN + last + PREV + GOAL_IS.format(said(9000)), store="own", after=r, KEPT=None)
        for x in r2, r3:
            assert x.end.startswith("done:"), x.out[-500:]
        wrong = says(r["steps"] == [3000] and sorted(there) == [4] and r2["steps"] == r3["steps"] and r3["steps"][0] > 3090, sorted(there), r.says, r2.says, r3.says)
        subprocess.run(["rm", "-rf", r.folder])
        return name, wrong
    name = "from the card into the player: days, walks and goal go on"
    if only in name:
        later(name, moves_in)


DAY_BACK = OPEN + UP + "expect:text=Yesterday,wait:900,expect:text=7 654$,"
GOAL_IS = NEXT + "wait:600," + NEXT + "wait:600,expect:text={}$,"  # from today or any other day


def put(own=None, card=None):
    """for first=: what is in the counter's file of each storage"""
    def into(img):
        what = {"own.img": own, "card.img": card}.get(img.name)
        if what:
            subprocess.run(["mcopy", "-o", "-i", img, "-", "::/A02OS.STP"], input=what, check=True)
    return into


# ---------- damaged and foreign files ----------

LOOK_ROUND = OPEN + UP * 9 + "wait:4000," + PLAY + "wait:700," + UP * 5 + PREV * 9 + DOWN * 2 + NEXT * 2 + PLAY + "wait:4000," + NEXT + "wait:700," + UP * 3 + "wait:3500," + DOWN + UP * 9 + BACK + PLAY + "wait:1200," + PLAY + UP + UP * 2 \
    + "wait:3500," + NEXT + "wait:700," + DOWN + PLAY + UP + BACK + PREV + PREV + "wait:9000," + HOME


def spoiled(seed):
    """a file that is not as it should be"""
    r = random.Random(f"{SEED} {seed}")
    days, records = year(TODAY, seed)
    good = bytearray(made(*records, (WISHES, wish(3)), (WISHES + 512, wish(4, 6000))))
    kind = seed % 8
    if kind == 0:
        return bytes(good[:r.randrange(len(good))])
    if kind == 1:
        return r.randbytes(r.choice([1, 31, 32, 1000, 32768, 90000]))
    if kind == 2:
        return bytes([r.choice([0, 255, 0x20])]) * r.choice([5, 32768, 70000])
    if kind == 3:  # single bits
        for _ in range(r.randrange(1, 3000)):
            good[r.randrange(len(good))] ^= 1 << r.randrange(8)
        return bytes(good)
    if kind == 4:  # whole sectors
        for _ in range(r.randrange(1, 40)):
            at = r.randrange(64) * 512
            good[at:at + 512] = r.choice([bytes(512), b"\xff" * 512, r.randbytes(512), bytes(good[at ^ 512:][:512])])
        return bytes(good)
    if kind == 5:  # everything in the wrong place
        return bytes(good[32 * r.randrange(1, 900):]) + bytes(good)
    for i in range(1024):  # right sums, wrong numbers
        big = lambda: r.choice([0, 1, 255, 0x7fffffff, 0x80000000, 0xffffffff, r.getrandbits(32), r.getrandbits(24)])
        if i % 512 >= DAYS and i % 5:
            good[i * 32:i * 32 + 32] = summed(struct.pack("<7I", i % 512 - DAYS + WALKS * r.choice([0, 1, 1, 2, r.randrange(1 << 25)]), *(big() for _ in range(6))))
        elif i % 512 == WISHES:
            b = struct.pack("<2I4B4I", big(), big(), r.getrandbits(8), r.getrandbits(8), r.getrandbits(8), 0x53, big(), big(), big(), big())
            if kind == 7:
                b = struct.pack("<2I4B4I", r.randrange(1, 99), r.randrange(1000, 40000) << 8, r.randrange(80, 221), r.randrange(15, 201), r.getrandbits(8), 0x53, big(), big(), big(), big())
            good[i * 32:i * 32 + 32] = summed(b)
        elif r.random() < .9:
            b = struct.pack("<7I", r.choice([26, 27, 0, 0xffff]) << 16 | (i % 512 >> 5) << 8 | i & 31, r.choice([big(), r.randrange(200000 << 8)]), big(), big(), big(), big(), big())
            good[i * 32:i * 32 + 32] = summed(b)
    return bytes(good)


def fuzz():
    for i in range(24):
        def look(r, was=known(spoiled(i))[0] if i % 8 < 5 else {}):
            now = days(r)
            lost = {k: v for k, v in was.items() if k != TODAY and v and now.get(k) != v and k + datetime.timedelta(365) not in now}  # a new day takes the place of last year's
            return says(not lost and TODAY in now, "lost", list(lost.items())[:3], "today", now.get(TODAY))
        check(f"a file that is damaged, {i}", START + "walk:110,wait:8000," + LOOK_ROUND + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps", look if i % 8 < 5 else None, file=spoiled(i),
              CLOCK="2026-12-30 23:59:30" if i % 5 == 4 else "2026-12-30 12:00:00", WILD="1")


def cuts():
    """the power goes in the middle of writing: the card as it was after each single sector"""
    name = "the power goes while the file is written"
    if only not in name:
        return

    def go():
        y, before = year(TODAY)
        last = "wait:3500,walk:110," + MIN + "back,wait:200," + MIN * 5 + WAKE + OPEN + NEXT + "wait:100," + PLAY + "wait:5000," + PLAY + UP + "wait:300," + MIN * 5 + "steps"
        bad, n, gone = [], 0, [(walk_place(i, copy), walk(i, 1000 * i, 600, i, 600, 700)) for i in range(5, 5 + WALKS) for copy in (0, 1)]
        for there in (made(*before, (WISHES, wish(3, 9000)), *gone), None):
            r = simulate(last, file=there, WLOG="@/log")
            if any(w in r.out for w in BAD) or not r.says:
                return name, r.out[-500:] or "it said nothing"
            log, img = Path(f"{r.folder}/log").read_bytes(), f"{r.folder}/again.img"
            subprocess.run(["cp", D / "card", img], check=True)
            if there:
                subprocess.run(["mcopy", "-i", img, "-", "::/A02OS.STP"], input=there, check=True)
            most, goal, ways = 0, 0, walks_of(there or b"")
            with open(img, "r+b") as f:
                for i in range(len(log) // 516):
                    f.seek(struct.unpack_from("<I", log, i * 516)[0] * 512)
                    f.write(log[i * 516 + 4:i * 516 + 516])
                    f.flush()
                    now, chosen = known(stored(img))
                    lost = {k: v for k, v in y.items() if now.get(k) != v} if there else {}
                    kept_ones = walks_of(stored(img))
                    if lost or now.get(TODAY, 0) < most or (chosen or {"goal": 0})["goal"] < goal or len(kept_ones) < min(len(ways), WALKS) or max(kept_ones, default=0) < max(ways, default=0):
                        bad.append(f"after sector {i + 1}: {now.get(TODAY)} after {most}, {chosen}, {list(lost)[:2]}, {len(kept_ones)} walks after {len(ways)}")
                    ways = kept_ones
                    most, goal, n = max(most, now.get(TODAY, 0)), (chosen or {"goal": 0})["goal"], n + 1
            if most < 1000 or not goal or max(ways, default=0) != (WALKS + 5 if there else 1) or walks_of(stored(img), [0]) != walks_of(stored(img), [1]):
                bad.append(f"it was not written: {most} {goal} {max(ways, default=0)}")
        return f"{name}: {n} moments", "\n".join(bad[:5])
    later(name, go)


def same_card():
    """the song is read from the card on which the file is made and then written, again and again: neither of the two suffers, nor does the card"""
    goals = "".join(PLAY + UP + PLAY + f"wait:{3000 + i * 2311 % 7000}," for i in range(20))  # each one is saved, and the day with it
    for title, kind, fresh in formats():
        for when, clock in ("at noon", "2026-12-30 12:00:00"), ("through midnight", "2026-12-31 23:58:56"):
            def look(r, kind=kind, when=when):
                f = subprocess.run(["fsck.exfat" if kind == "exfat" else "fsck.fat", "-n", r.img], capture_output=True, text=True)
                card = fat.Volume(fat.opened(r.img))
                files, wrong = card.files(), [w for w in card.check() if not w.startswith("in use")]  # FatFs has not counted
                if f.returncode or wrong or files["/Music/A/one.wav"] != (D / "a.wav").read_bytes():
                    return f"the card or the song is damaged: {wrong} {f.stdout}"
                got, chosen = known(files["/A02OS.STP"])
                parts = [got.get(TODAY, 0)] if when == "at noon" else [got.get(NEW_YEAR - datetime.timedelta(1), 0), got.get(NEW_YEAR, 0)]
                return says(chosen["goal"] == 8000 + 20 * 500 and min(parts) > 90 and 0 <= r["steps"][0] - parts[-1] < 40 and len(got) == len(parts), chosen, got, r.says)
            check(f"{title}: a song plays from the card on which the file is written, {when}", START + "walk:112," + SONG + BACK * 3 + "expect:screen=0," + GOAL + goals
                  + "steps,gaps:0,expect:playing=1", look, first=fresh, CLOCK=clock)


def copying(kind, folder):
    """Files copies on the card, a song is read from it, and in the middle of that a new day begins and the file is made"""
    r = files_test.Run(folder, lambda img: files_test.make(img, kind, 30 if kind == "fat16" else 64, 4096 if kind == "exfat" else 512), None)
    dice = random.Random(SEED)
    files_test.fill(r.v[0], {"/Music": None, "/Music/song.mp3": files_test.song(folder, "mp3"), "/To": None, "/Work": None, **{f"/Work/{i}.txt": dice.randbytes(dice.choice([300, 40000, 200000])) for i in range(9)}})
    files, job = r.files(), ("copy", 0, "/Work", 0, "/To")
    keys = files_test.calmly(files_test.PLAYING + files_test.GO_ON + files_test.before(files_test.Pilot(*files).do(*job)))
    last = keys.rindex("play,")
    r.go("walk:110," + keys[:last] + "wait:900,play,wait:700,expect:notext=Copied,clock:2027-01-01 08:00:00,wait:1500,expect:notext=Copied,until:text=Copied$,wait:3000,expect:playing=1", WRITE=2500, WALK=1, CLOCK="2026-12-31 12:00:00")
    files_test.differ(r.files(), files_test.expected(files, *job))
    card = fat.Volume(r.v[0].card)
    wrong = [w for w in card.check() if not w.startswith("in use")]
    got = known(card.files()["/A02OS.STP"])[0]
    return says(not wrong and sorted(got) == [NEW_YEAR - datetime.timedelta(1), NEW_YEAR] and min(got.values()) >= 0 and max(got.values()) > 30, wrong, got)


def beside_files():
    for kind in "fat16", "fat32", "exfat":
        name = f"the file is made while Files copies on the same card, {kind}"
        if only not in name:
            continue

        def go(name=name, kind=kind):
            with tempfile.TemporaryDirectory(dir=D) as folder:
                return name, copying(kind, folder)
        later(name, go)


def pulled():
    """the card goes, or fails, or is exchanged, in the middle of writing: the count goes on, and nothing that the card knew is lost"""
    y, before = year(TODAY)
    for name, what, more in (("pulled out", "pull:{}", {}), ("exchanged", "swap:{}=@/two.img", {"second": b""}), ("failing", "once:{}", {})):
        name = f"the card is {name} while the file is written"
        if only not in name:
            continue

        def go(name=name, what=what, more=more):
            bad = []
            for n in range(1, 7):
                # three times it is written in minute 5, and three times in minute 10. The card is back only after that
                r = simulate(START + "walk:110," + MIN * 4 + what.format(n) + "," + MIN * 7 + "steps," + WAKE + "card:@/card.img,wait:5000," + MIN * 5 + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps",
                             file=made(*before), **more)
                now = days(r) if not any(w in r.out for w in BAD) and len(r.says) == 3 else {}
                if {k: v for k, v in now.items() if k != TODAY} != y or not r["steps"][1] == r["steps"][2] == now[TODAY] or abs(r["steps"][1] - 1767) > 15:
                    bad.append(f"{n}: {r['steps']} {now.get(TODAY)} {r.out[-300:]}")
                subprocess.run(["rm", "-rf", r.folder])
            return name, "\n".join(bad)
        later(name, go)


def at_first():
    """a card without the file, when the player is switched on: that takes no longer, the file is made afterwards, and what is counted meanwhile is in it"""
    begun = "walk:110,wait:1000,until:text=Music$,state,"
    when = lambda r: int(re.search(r"^(\d+) ms: ", r.out, re.M)[1])
    whole = lambda r: says(r["steps"][0] > 60 and days(r) == {TODAY: r["steps"][1]} == {TODAY: r["steps"][0]} and len(stored(r.img)) == 32768, r.says, days(r), len(stored(r.img)))
    for ms in 15, 60:
        def look(r, ms=ms):
            known_card = simulate(begun + "wait:100", file=made(*year(TODAY)[1]), WRITE=ms * 1000)
            subprocess.run(["rm", "-rf", known_card.folder])
            return says(when(r) < when(known_card) + 300, f"Home is there after {when(r)} ms, and with the file after {when(known_card)}") or whole(r)
        check(f"a new card that needs {ms} ms for each write", begun + "wait:20000," + (NEXT + "wait:700,") * 8 + "expect:slowest<300," + MIN + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps", look, WRITE=ms * 1000)
    cut = made(*year(TODAY)[1])[:20000]
    check("a file that was not finished, and somebody walks at once: that is today", "walk:110," + MIN + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps",
          lambda r: says(r["steps"][0] > 90 and days(r) == {**known(cut)[0], TODAY: r["steps"][0]} and r["steps"][1] == r["steps"][0] and len(stored(r.img)) >= 32768, r.says, days(r).get(TODAY)), file=cut, WRITE=15000)
    for ms, most in (15, 300), (60, 450):
        check(f"a new card that needs {ms} ms for each write, and a song that needs all there is", "walk:110," + START + SONG + BACK * 2 + "forget," + (NEXT + "wait:700,") * 40 + f"expect:slowest<{most},gaps:0,expect:playing=1,back,until:screen=0,"
              + "wait:120," + OPEN + "walk:0,wait:3000,steps," + BACK * 2 + OFF + "off:5,wait:3500,steps", whole, first=demanding, SECTOR=4000, WRITE=ms * 1000, DRAW=14000)
    for n in 1, 5, 30, 60, 80:
        check(f"a new card that is pulled out while its file is made, at write {n}", f"pull:{n}," + begun + MIN + WAKE + "card:@/card.img,wait:5000," + MIN * 6 + "walk:0,wait:3000,steps," + OFF + "off:5,wait:3500,steps", whole, WRITE=15000)


# ---------- the goal, the sensor, the rest of the player ----------

def goal():
    near = made((place(TODAY, 0), day(TODAY, 7950)))
    check("the goal is reached: a line on the screen and a sound, once", START + "steps,walk:110,wait:20000,expect:quiet,back,until:text=Goal reached,until:speaker,wait:20000,expect:quiet,"
          + WAKE + "expect:notext=Goal reached," + MIN * 2 + WAKE + "expect:notext=Goal reached,expect:quiet,steps", lambda r: says(r["steps"][0] == 7950 and r["steps"][1] > 8100, r.says), file=near)
    check("in Bluetooth headphones it is heard there", START + "next,play,wait:4500,expect:bt=5," + BACK + PREV + "walk:110,until:text=Goal reached,until:headphones,expect:amp=0", file=near, BTPAIRED=1)
    check("not while an alarm rings", START + "walk:110,wait:15000,expect:rings=1,wait:25000,expect:rings=1,expect:steps>8000,wait:2000,expect:rings=1,expect:amp=1", file=near, CLOCK="2026-12-30 06:59:50" + chip("2026-12-30 07:00"))
    check("with the player's sounds off only the line", START + SOUNDS_OFF + "walk:110,wait:2000,back,wait:15000,back,until:text=Goal reached,wait:400,expect:quiet,wait:2000,expect:quiet", file=near)
    done, chosen = said(8000), (WISHES, wish(3, bits=32))  # 32: nobody needs to be asked about goal and height any more
    near = made((place(TODAY, 0), day(TODAY, 7950)), chosen)
    again = REDRAWN + f"expect:text=of {done}$,"
    for i in range(6):  # whatever the millisecond
        check(f"the goal is celebrated once: the figures go, and are there again, {i}", START + f"wait:{i}," + OPEN + "walk:110,until:text=Goal reached,wait:1600," + REDRAWN + f"expect:notext=of {done},expect:text=Goal reached$,wait:6000,"
              + again + "expect:text=Today$," + HOME + AGAIN + "wait:2500," + again, file=near)
    check("a goal that was reached while the program was closed is celebrated when somebody comes, and never again", START + "walk:110," + MIN + "walk:0,wait:400000," + WAKE + OPEN + "wait:1800," + REDRAWN + f"expect:notext=of {done},wait:6000,"
          + again + OFF + "off:5,wait:3500," + OPEN + "wait:2500," + again, file=near)
    lazy = [(place(d, 0), day(d, 5900)) for d in (TODAY - datetime.timedelta(i) for i in range(1, 12))]
    offer, better = f"until:text=\ue005 Goal: {said(6500)}?$,down,wait:300,expect:text=Goal$,expect:text={group(6500)}$,expect:text=Cancel$,", "wait:4000,expect:notext=\ue005 Goal," * 10
    for title, key, goal in ("taken", "play", 6500), ("not wanted", "back", 8000):
        check(f"a goal that fits better is offered, and {title}: for two weeks nobody is asked again", START + OPEN + offer + key + f",wait:600,expect:text=of {said(goal)}$," + better + OFF + "off:80000,wait:3500," + OPEN + better,
              lambda r, goal=goal: says(known(stored(r.img))[1]["goal"] == goal, known(stored(r.img))[1]), file=made(*lazy))
    check("..and it is still that one when the button that opens it is held", START + OPEN + offer.replace("down,wait:300,", "ladder:400,wait:2000,ladder:837,wait:300,") + "ladder:400,wait:200,ladder:837,wait:300,"
          + f"expect:text={group(6000)}$,play,wait:600,expect:text=of {said(6000)}$", file=made(*lazy))
    check("how tall somebody is, is asked for also after a goal was taken, and never again once it was told", START + OPEN + offer + "play,until:text=\ue005 How tall are you?$,down,wait:500,expect:text=Goal$,play,m,play,wait:300,"
          + PREV * 2 + "expect:text=Today$," + "wait:4000,expect:notext=\ue005 How," * 10, lambda r: says(known(stored(r.img))[1]["height"] == 171, known(stored(r.img))[1]), file=made((place(TODAY, 0), day(TODAY, 2000)), *lazy))
    check("nobody is asked for another goal who has set one that is reached now and then", START + OPEN + better, file=made(chosen, *lazy[:5], *((p, day(d, 9000)) for d, (p, _) in zip((TODAY - datetime.timedelta(i) for i in range(6, 12)), lazy[5:]))))
    check("while music plays it is heard in it", START + SONG_GOAL, lambda r: rung(r, START + SONG_GOAL), file=near, PCM="@/pcm")
    check("and not with the player's sounds off", START + SOUNDS_OFF + PREV * 5 + SONG_GOAL, lambda r: rung(r, START + SOUNDS_OFF + PREV * 5 + SONG_GOAL, 0), file=near, PCM="@/pcm")


SOUNDS_OFF = NEXT * 5 + "play,wait:300," + DOWN * ROW["sounds"] + PLAY + HOME
SONG_GOAL = SONG + "walk:110,back,until:text=Goal reached,wait:20000,gaps:0"


def rung(r, steps, bell=1):
    """is there a bell in the sound that is not in the song: once, 1 to 2 seconds long, not too loud, and over without a click?"""
    song = simulate(steps.replace("until:text=Goal reached", "wait:15000"), file=made((place(TODAY, 0), day(TODAY, 100))), PCM="@/pcm")
    a, b = (struct.unpack(f"<{len(p) // 2}h", p) for p in (Path(f"{f}/pcm").read_bytes() for f in (r.folder, song.folder)))
    n = min(len(a), len(b))
    apart = [i for i in range(n) if a[i] != b[i]]
    loud, end = (max((abs(a[i] - b[i]) for i in some), default=0) for some in (apart, apart[-200:]))
    return says(n > 1400000 and (20000 < apart[-1] - apart[0] < 200000 and 4000 < loud < 24000 and end < 100 if bell else not apart), n, len(apart), apart[:1], apart[-1:], loud, end)


def lines():
    """what the line below the ring says is true"""
    back = lambda i: TODAY - datetime.timedelta(i)
    chosen = (WISHES, wish(3, bits=32))
    def at_last(r):
        now = datetime.datetime(2026, 12, 30, 12) + datetime.timedelta(milliseconds=int(r.says[-1]["ms"]))
        then = [datetime.datetime(2026, 12, 30, int(h) % 12 + 12, int(m)) for h, m in re.findall(r"Done at (\d+):(\d\d) pm\b", r.out)]
        end = now + datetime.timedelta(minutes=(8000 - r["steps"][-1]) / 112)
        return says(then and all(-60 < (t - end).total_seconds() < 100 for t in then), then, end)
    check("that minute stays while it is on show, also when somebody stops", START + "walk:112," + OPEN
          + "".join(f"wait:{ms},walk:0,wait:6000,walk:112," + REDRAWN for ms in (7000, 9000, 8000, 12000, 10000)))
    check("when the goal is reached at this pace", START + "walk:112," + OPEN + "until:text=Done at,texts,steps", at_last, file=made((place(TODAY, 0), day(TODAY, 3000)), chosen))
    row = [(place(back(i), 0), day(back(i), 9000 if i < 6 else 3000 if i < 7 else 9500)) for i in range(1, 12)]
    check("days in a row, with today and without", START + OPEN + "until:text=5 days in a row$,walk:110,until:text=6 days in a row$", file=made(chosen, *row, (place(TODAY, 0), day(TODAY, 7980))))
    check("so much is left, and so long it takes", START + OPEN + f"until:text={said(1500)} to go; 14 min$", file=made(chosen, *((p, day(back(i), 9000, 9000 / 110 * 60)) for i, (p, _) in enumerate(row, 1)), (place(TODAY, 0), day(TODAY, 6500))))
    check("the best day, and nearly the best", START + OPEN + "until:text=The best day so far$," + HOME + "clock:2026-12-31 12:00:00,wait:2000,walk:110," + AGAIN + "expect:notext=The best day so far,wait:30000,expect:notext=The best day so far",
          file=made(chosen, *row, (place(TODAY, 0), day(TODAY, 9501))))
    check("so much to the best day", START + OPEN + f"until:text={said(1200)} to your best day$", file=made(chosen, *row, (place(TODAY, 0), day(TODAY, 8300))))
    check("a day keeps the goal that it had", START + OPEN + UP + f"wait:1500,expect:text=of {said(5000)}$,expect:text=Goal reached$," + UP + f"wait:9000,expect:text=of {said(8000)}$,expect:notext=Goal reached",
          file=made(chosen, (place(back(1), 0), day(back(1), 6000, goal=5000)), (place(back(2), 0), day(back(2), 6000))))
    check("the day that is counted gets the goal that is set", START + GOAL + PLAY + UP * 2 + PLAY + HOME + "walk:110," + MIN + "walk:0,wait:3000," + OFF, lambda r: says(
        struct.unpack_from("<6I", stored(r.img), place(TODAY, 0) * 32)[5] == 9000 << 8, "another goal"), ends="POWER OFF")


def sensor():
    check("no sensor: it says so, and nothing is asked", START + "walk:110," + OPEN + "expect:text=No sensor$," + NEXT + PLAY + UP + DOWN + "expect:text=No sensor$,steps," + MIN + "steps," + HOME, lambda r: says(
        r["steps"] == [0, 0] and r["looks"] == [0, 0] and r["there"] == [0, 0], r.says), WALK=None)
    check("no sensor: nothing is written", START + MIN + "back,wait:300," + MIN * 5 + "clock:2026-12-31 08:00:00,wait:3000," + OFF + "off:2,wait:3500", lambda r: says(not stored(r.img), "there is a file"), WALK=None)
    check("it stops answering, and comes back", START + "walk:110," + MIN + "steps,walk:gone," + MIN + "steps," + WAKE + OPEN + "expect:text=No sensor$," + HOME + "walk:back," + AGAIN + "expect:text=Today," + HOME + MIN + "steps",
          lambda r: says(r["steps"][0] > 95 and r["steps"][1] <= r["steps"][0] + 14 and r["steps"][2] > r["steps"][1] + 90, r.says))
    check("it stops answering, and the player starts anew: nothing is counted twice", START + "walk:110," + MIN * 6 + "walk:0,wait:3000,steps,walk:gone,reset,wait:3500," + OFF + "off:5,wait:3500,walk:back,reset,wait:3500,steps",
          lambda r: says(500 < r["steps"][1] <= r["steps"][0], r["steps"]))
    check("a wire stays down: nothing is counted, and nothing stops", START + "walk:110," + MIN + "steps,walk:held," + MIN + "steps," + WAKE + OPEN + HOME + "walk:back," + AGAIN + HOME + MIN + "steps",
          lambda r: says(r["steps"][1] <= r["steps"][0] + 14 and r["steps"][2] > r["steps"][1] + 90, r.says))
    check("it forgets what it was told: opening Steps wakes it", START + "walk:110," + MIN + "walk:dip," + MIN + "steps," + WAKE + OPEN + HOME + MIN + "steps", lambda r: says(r["steps"][1] > r["steps"][0] + 90, r.says))


def beside():
    """the rest of the player goes on as if there were no counter"""
    all_pages = (NEXT + "wait:2500,") * 2 + PREV * 2 + UP + "wait:2500," + PLAY + "wait:2500," + UP + "wait:1500," + BACK + "wait:1500,"
    for name, way in (("a song", SONG), ("a song in FLAC, 96 kHz", "play,wait:300,down,wait:120,play,wait:300,play,wait:900,expect:screen=100,")):
        check(f"{name} plays without a gap, walking, with Steps open", START + "walk:112," + way + "back,wait:300," * 3 + "expect:screen=0," + OPEN + all_pages * 2 + BACK + BACK + "wait:9000,expect:playing=1,gaps:0,steps",
              lambda r: says(abs(r["steps"][-1] - 112 * int(r["ms"][-1]) / 60000) < 16, r.says))
        check(f"{name} plays without a gap, walking, with Liquid open", START + "walk:112," + way + "back,wait:300," * 3 + "expect:screen=0," + NEXT * 3 + "play,wait:500," + NEXT * ENTRY["liquid"] + "play,wait:700," + "m,wait:9000," * 6
              + "expect:screen=12,expect:playing=1,gaps:0,steps", lambda r: says(abs(r["steps"][-1] - 112 * int(r["ms"][-1]) / 60000) < 16, r.says))
        # MP3 with 320 kbit/s takes a third of 96 MHz, FLAC with 96 kHz two thirds; and there is as much of the liquid as there can be
        check(f"{name} plays without a gap while somebody shakes Liquid", START + way + "back,wait:300," * 3 + "expect:screen=0," + NEXT * 3 + "play,wait:500," + NEXT * ENTRY["liquid"] + "play,wait:700," + "m,wait:900," * 2
              + "shake:30000,wait:33000,expect:screen=12,expect:playing=1,gaps:0", DECODE="8900" if name == "a song" else "8000", SECTOR="3000")
    check("a song plays without a gap from a slow card, while the file is written", START + "walk:112," + SONG + MIN * 5 + "wait:20000,gaps:0,expect:playing=1",
          lambda r: says(days(r).get(TODAY, 0) > 500, days(r).get(TODAY)), file=made(*year(TODAY)[1]), WRITE="12000", STALL="250")
    check("a song plays without a gap while the file is made on a slow card that has just come", START + "walk:112," + SONG + "wait:3000,card:@/two.img," + BACK + "wait:3000,expect:text=Card ready,"
          + MIN * 6 + "gaps:0,expect:playing=1", lambda r: says(len(stored(f"{r.folder}/two.img")) == 32768 and known(stored(f"{r.folder}/two.img"))[0].get(TODAY, 0) > 400, stored(f"{r.folder}/two.img")[:9]), store="own", second=b"", BUILTIN_WRITE=None, WRITE="12000", STALL="250")
    check("a song that needs all there is plays on while the file is made at midnight on a card that takes 60 ms for each write", START + "walk:112," + SONG + "wait:3000,card:@/two.img,"
          + BACK + "wait:1500,expect:text=Card ready," + BACK * 2 + "play,wait:900,expect:screen=1,wait:105000,gaps:0,expect:playing=1", lambda r: says(len(stored(f"{r.folder}/two.img")) == 32768 and known(stored(f"{r.folder}/two.img"))[0].get(TODAY, 0) > 40, stored(f"{r.folder}/two.img")[:9]),
          store="own", second=b"", first=demanding, BUILTIN_WRITE=None, SECTOR="4000", WRITE="60000", DRAW="14000", CLOCK="2026-12-30 23:59:20")
    check("a song plays in Bluetooth headphones, walking, with Steps open", START + "next,play,wait:4500,expect:bt=5," + BACK + PREV + "walk:112," + SONG + BACK * 3 + OPEN + all_pages * 2
          + "expect:headphones,gaps:0,steps", lambda r: says(r["steps"][-1] > 40, r.says), BTPAIRED=1)
    check("the power menu comes over it, and it is there again", START + OPEN + NEXT + "walk:112," + PLAY + "wait:9000,power,wait:300,expect:text=Power off,back,wait:300,expect:text=Walk$,wait:3000,steps",
          lambda r: says(r["walk"][0] > 10, r.says))
    check("the radio plays", START + "walk:112,down,wait:120,play,wait:4000," + MIN + "steps", lambda r: says(r["steps"][0] > 100, r.says), store="none")
    check("it stays on as long as somebody walks", START + "walk:112," + MIN * 40 + "steps,walk:0," + MIN * 31, lambda r: says(r["steps"][0] > 4400, r.says), ends="POWER OFF")


# ---------- a walk ----------

def outing():
    came = lambda r, img=None: walks_of(stored(img or r.img))
    begin, stop = "walk:112," + PLAY, PLAY + UP + "wait:300,"
    def first(r):
        (_, secs, steps, time, far), = came(r).values()
        return says(abs(secs - 80) < 5 and abs(steps - 149) < 14 and abs(time - 80) < 7 and abs(far - steps * .71) < steps * .06 and walks_of(stored(r.img), [0]) == walks_of(stored(r.img), [1]), came(r))
    check("a walk: begins, stops, goes on, ends, and is kept", START + WALK + "expect:text=0:00$,expect:text=Start$," + begin + MIN + WAKE + "expect:text=Walk$," + PLAY + "expect:text=Go on$,expect:text=End$," + MIN + WAKE + "expect:text=Pause$,"
          + PLAY + "expect:text=Walk$,wait:20000," + stop + "expect:text=time$,expect:text=Start$,expect:text=Today$," + PREV + "expect:notext=time," + NEXT + "expect:text=time$," + HOME + AGAIN + "expect:text=of,steps", first)
    check("the time of a walk, and what shines around it: somebody stops as soon as it has begun", START + "walk:110," + WALK
          + "wait:3000,play,wait:400,walk:0,wait:8000")
    check("who stands still is waited for: that is no part of the time", START + WALK + "walk:110," + PLAY + MIN * 2 + "walk:0," + MIN * 3 + WAKE + "expect:text=Waiting for you$,expect:text=2:0,walk:110," + MIN * 2 + "walk:0,wait:9000," + WAKE
          + "expect:text=4:0," + stop + "steps", lambda r: says([(abs(t - 240) < 9 and abs(n - 440) < 12 and secs > 410) for _, secs, n, t, _ in came(r).values()] == [True], came(r)))
    two, told = "walk:110," + PLAY + MIN + WAKE + stop + PLAY + MIN * 2 + WAKE + stop + "walk:0,wait:3000,", made((WISHES, wish(9, bits=64)))  # 64: nobody is asked how tall they are
    seen = "expect:text=2:0," + UP + "expect:text=1:0," + UP + "expect:text=1:0," + DOWN + "expect:text=2:0,"
    check("earlier walks: M shows them, also after the player was off", START + WALK + two + seen + OFF + "off:5,wait:3500," + WALK + seen, lambda r: says([round(t / 60) for *_, t, _ in came(r).values()] == [1, 2] == sorted(came(r)), came(r)), file=told)
    hold = "ladder:300,wait:{},ladder:837,wait:900,".format
    check("whoever holds M at its end sees that walk, and not one before it; pressed once more and held, it goes through them all", START + WALK + two + "walk:110," + PLAY + MIN * 3 + WAKE + "play,wait:500," + hold(3000)
          + "expect:text=3:0,expect:notext=2:0,expect:notext=1:0," + hold(3000) + "expect:text=1:0", lambda r: says(sorted(came(r)) == [1, 2, 3], came(r)), file=told)
    check("a walk without a card gets into the file of the card that comes, once", START + WALK + begin + MIN + WAKE + stop + "expect:text=time$,walk:0,card:@/two.img," + WAKE + "wait:4000," + HOME + AGAIN + NEXT + "wait:3000," + HOME + AGAIN + "wait:2000,steps",
          lambda r: says(len(came(r, f"{r.folder}/two.img")) == 1, came(r, f"{r.folder}/two.img")), store="none", second=b"")
    all_ = [(walk_place(i, copy), walk(i, number(TODAY - datetime.timedelta(200 - i)) * 86400 + 3600 * 8, 700, 1000 + i, 640, 650)) for i in range(94, 94 + WALKS) for copy in (0, 1)]
    check("the newest walk takes the place of the oldest, and no other", START + WALK + begin + MIN + WAKE + stop + "steps", lambda r: says(sorted(came(r)) == list(range(95, 95 + WALKS)) and all(came(r)[i][2] == 1000 + i for i in range(95, 94 + WALKS)),
                                                                                                                                 sorted(came(r))), file=made(*all_))
    check("an earlier walk tells its day", START + WALK + UP + f"wait:1200,expect:text=Sat; Dec 19$,expect:text=0.65$,expect:text=10:40$,expect:text={said(1189)}$," + UP + "expect:text=Fri; Dec 18$", file=made(*all_, (WISHES, wish(9, bits=48))))
    check("the longest walk so far says so, and no other", START + WALK + begin + MIN * 9 + WAKE + stop + "wait:5000,expect:text=Longest so far$," + UP + "wait:8000,expect:notext=Longest,expect:notext=Fastest", file=made(*all_[:2], *all_[4:6], (WISHES, wish(9, bits=48))))
    check("a walk goes on after a restart", START + WALK + "walk:112," + PLAY + MIN + "steps,reset,wait:3500,walk:112,steps," + OPEN + "expect:text=1:0,expect:notext=0:0,until:text=Walk$,expect:text=Pause$,wait:2000,steps",
          lambda r: says(r["walk"][0] > 100 and r["walk"][1] >= r["walk"][0], r.says))
    check("a walk is held when the player was off", START + WALK + "walk:112," + PLAY + MIN + "steps," + OFF + "off:4000,wait:3500," + OPEN + "expect:text=Go on$,expect:text=1:0", lambda r: says(r["walk"][0] > 100, r.says))
    gone = (WISHES, wish(9, bits=4, began=852000000, held=851999000)), (place(TODAY, 0), day(TODAY, 3000, walk=(500, 300)))
    check("a walk that went on when the clock was lost is over", START + WALK + "expect:text=Start$,expect:text=0:00$", CLOCK=None, file=made(*gone))
    check("a walk that went on in the file of a card that comes later is over", START + "walk:110," + MIN + "steps,card:@/two.img," + WAKE + "wait:3000," + WALK + "expect:text=Start$,expect:text=0:00$,steps", lambda r: says(
        r["steps"][0] > 100, r.says), store="none", second=made(*gone))
    check("a walk through midnight", START + WALK + "walk:112," + PLAY + MIN * 3 + "back,wait:300,expect:text=3:0," + stop + "expect:text=3:0,steps", lambda r: says(abs(r["walk"][0] - 336) < 14 and [n // 10 for _, _, n, _, _ in came(r).values()] in (
        [33], [34], [32]), r.says, came(r)), CLOCK="2026-12-31 23:58:30")
    check("the clock is set during a walk", START + WALK + "walk:112," + PLAY + MIN + "clock:2027-03-01 07:00:00," + MIN + "back,wait:300,expect:text=2:0,clock:2026-01-01 00:00:00," + MIN + "back,wait:300,expect:text=3:0")
    check("a day in the clock that no calendar has: as if it was not set", START + OPEN + "expect:text=Set clock$," + UP + "expect:text=Today$," + NEXT + "wait:600," + NEXT + "wait:600", RTC="-17280000 0 10 0 0 0 0 0 0 0")
    check("a walk while counting is off switches it on", START + GOAL + COUNTING + PLAY + "steps," + PREV + PLAY + "walk:112," + MIN + "steps", lambda r: says(r["there"] == [2, 1] and r["walk"][1] > 100, r.says))


def tall():
    """What the distance is worked out with: after the result of the very first walk the player asks for it, once, unless somebody has told it. The walk that is still to be seen follows"""
    ended = "walk:112," + PLAY + MIN + WAKE + PLAY + UP + "walk:0,wait:1500,expect:text=time$,expect:text=Start$,"
    asks = "wait:600,expect:text=Your height$,expect:text=Done$," + UP + DOWN + "expect:notext=time,"  # what is written counts from the last key on
    kept_ = "expect:text=170$,expect:text=cm$,"
    result, leaves = "wait:600,expect:text=time$,expect:notext=Your height,", BACK + "wait:300,expect:screen=11,"

    def right(r, cm, n=1, known_=1):
        """n walks are in the file, twice each, and the last one is as long as somebody walks who is so tall"""
        chosen, there = known(stored(r.img))[1], walks_of(stored(r.img))
        _, _, steps, time, meters = there[n]
        far = steps * steps / (time / 60) * cm * .415 / 110 / 100
        return says(chosen["height"] == cm and bool(chosen["bits"] & 64) == known_ and sorted(there) == list(range(1, n + 1)) and abs(meters - far) <= 1 and all(walks_of(stored(r.img), [i]) == there for i in (0, 1)), chosen, there, far)

    check("the height is asked for after the very first walk, once, and the distance follows", START + WALK + ended + BACK + asks + kept_ + UP * 14 + "expect:text=184$," + DOWN + "expect:text=183$," + PLAY + result + leaves
          + PLAY + "wait:700," + NEXT + result + leaves, lambda r: right(r, 183))
    check("the height is asked for before another walk begins, and Back keeps it", START + WALK + ended + PLAY + asks + kept_ + BACK + result + PLAY + "expect:text=Pause$,walk:112," + MIN + WAKE + PLAY + UP + "walk:0,wait:900," + result + leaves,
          lambda r: right(r, 170, 2))
    check("the height is asked for also when the player was off meanwhile, and not twice", START + WALK + ended + OFF + "off:5,wait:3500," + WALK + result + BACK + asks + kept_ + UP * 3 + OFF + "off:5,wait:3500," + WALK + result + leaves,
          lambda r: right(r, 173))
    check("the height in feet and inches", START + WALK + ended + BACK + asks + "expect:text=5$,expect:text=7$,expect:notext=cm," + UP * 4 + "expect:text=5$,expect:text=11$," + UP + "expect:text=6$,expect:text=0$," + PLAY + result + leaves,
          lambda r: right(r, 182), file=made((WISHES, wish(9, bits=2))))
    for name, way in ("another one", UP * 5), ("the one that stands there", ""):
        cm = 175 if way else 170
        check(f"the height is not asked for if somebody has set it before: {name}", START + GOAL + DOWN + PLAY + way + PLAY + f"expect:text={cm} cm$," + PREV + "wait:600," + ended + leaves, lambda r, cm=cm: right(r, cm))
    check("the height is not asked for in the list alone, but after the walk", START + GOAL + DOWN * 2 + PLAY + UP + PLAY + PREV + "wait:600," + ended + BACK + asks + BACK + result + leaves, lambda r: right(r, 170))
    check("the height is not asked for if it is known from another player, or after many walks", START + WALK + "expect:text=time$," + leaves, file=made(
        (WISHES, wish(9, bits=16)), *((walk_place(i, copy), walk(i, 852000000 + i * 90000, 700, 1000 + i, 640, 650)) for i in (1, 2) for copy in (0, 1))))
    check("the height is set in the list while a walk is still to be seen: its distance follows", START + WALK + ended + NEXT + "wait:600," + DOWN + PLAY + UP * 13 + PLAY + PREV + result + leaves, lambda r: right(r, 183))
    check("the height is asked for while a song plays", START + SONG + "back,wait:300," * 3 + "expect:screen=0," + WALK + ended + BACK + asks + UP * 9 + PLAY + result + leaves + "expect:playing=1,gaps:0", lambda r: right(r, 179))
    check("the height is asked for, and the card comes out: nothing is lost", START + WALK + ended + BACK + asks + UP * 3 + "cardout,wait:4000,expect:text=173$," + PLAY + result + "cardin,wait:6000," + leaves + "wait:1000", lambda r: right(r, 173))


# ---------- raw motion, for whoever improves the counting: tools/player.py motion ----------

def recording():
    way = player.trial(player.way_to_tape())[0]
    for name, before, late in (("on a new player", "", 0), ("with a song to go on with, and the cable comes late", SONG + "wait:5000," + OFF, 1)):
        name = f"two minutes of raw motion {name}"
        if only not in name:
            continue

        def go(name=name, before=before, late=late):
            r = simulate(START + before)
            r = simulate("wait:15000,expect:text=Walk with me,walk:110," + PLAY + UP + BACK + "wait:125000,expect:text=Plug me in," + "wait:200000," * late + "usb:1,wait:9000", after=r,
                         TRIAL="0," + ",".join(map(str, way)))
            return name, says(r.out.endswith("USB RECOVERY") and not any(w in r.out for w in BAD), r.out[-600:])
        later(name, go)
    # the sound that the player makes for them lies where the record is
    check("headphones go in and out while the motion is recorded: it begins again", START + OPEN + "ladder:700,wait:300,fwd,wait:300,fwd,wait:3000,fwd,wait:30000,expect:text=Walk with me$,ladder:837,wait:3000,expect:text=0:0,"
          + "wait:100000,expect:text=Walk with me$,wait:25000,expect:text=Plug me in$,ladder:700,wait:3000,expect:text=Walk with me$")
    linked = START + "next,play,wait:4500,expect:bt=5," + BACK + PREV + SONG + "wait:3000,"
    check("a song that is paused is whole when it goes on: its place is not taken for the motion", linked + "btkey:46,wait:1500," + "back,wait:300," * 3 + OPEN + "fwd,wait:5000,expect:notext=Walk with me,btkey:44,wait:5000,gaps:0", BTPAIRED=1)
    check("a song that begins while the motion is recorded is whole", linked + OFF + "off:5,wait:9000,expect:bt=5," + OPEN.removeprefix(NEXT * 2)  # Home remembers the headphones
          + "fwd,wait:9000,expect:text=Walk with me$,btkey:44,wait:6000,expect:playing=1,gaps:0", BTPAIRED=1)


# ---------- what can be chosen ----------

def choices():
    ten = PLAY + UP * 4 + PLAY  # the goal is changed where it is seen, in the ring
    check("what was chosen stays", START + GOAL + ten + DOWN + PLAY + UP * 5 + PLAY + DOWN + PLAY + DOWN * 4 + PREV + NEXT * 2 + PLAY + OFF + "off:5,wait:3500," + GOAL + f"expect:text={said(10000)}$,expect:text=175 cm,expect:text=67 kg,",
          lambda r: says({k: v for k, v in known(stored(r.img))[1].items() if k in ("goal", "height", "weight")} == {"goal": 10000, "height": 175, "weight": 67}, known(stored(r.img))[1]))
    check("a goal that is given up again stays as it was", START + GOAL + PLAY + f"expect:text=Cancel$,expect:text={group(8000)}$," + UP * 4 + BACK + f"expect:text=Height$,expect:text={said(8000)}$," + HOME + "steps")
    check("another card, where something else was chosen: the last choice counts", START + GOAL + ten + HOME + "card:@/two.img,wait:4000," + AGAIN + (NEXT + "wait:600,") * 2 + f"expect:text={said(10000)}$," + OFF
          + "off:5,wait:3500," + GOAL + f"expect:text={said(10000)}$,", lambda r: says([known(stored(f"{r.folder}/{n}.img"))[1]["goal"] for n in ("card", "two")] == [10000, 10000], r.folder),
          second=made((WISHES, wish(8, goal=4000)), (WISHES + 512, wish(9, goal=5000)), (place(TODAY, 0), day(TODAY, 100))))
    miles = f"{5000 * 5000 / (int(5000 / 1.8 / PIECE) * PIECE / 60) * 182 * .415 / 110 / 100 / 1609.344:.2f}"  # of somebody of 182 cm, as docs/dev/steps.md has it
    check("miles, feet and pounds", START + GOAL + DOWN * 3 + PLAY + "expect:text=miles,expect:text=5'7\"$,expect:text=154 lb," + UP * 2 + PLAY + UP + "expect:text=5'8\"$," + UP * 4 + "expect:text=6'0\"$," + BACK + PREV * 2
          + f"until:text={miles} miles; 46 min$," + PLAY + f"expect:text={miles} miles$", file=made((place(TODAY, 0), day(TODAY, 5000))))
    check("off stays off, also after it was switched off", START + GOAL + COUNTING + PLAY + "expect:text=Off,walk:110,steps," + MIN + "steps," + OFF + "off:5,wait:3500," + MIN + "steps," + WAKE + OPEN + "expect:text=Counting is off,",
          lambda r: says(r["steps"][0] == r["steps"][1] == r["steps"][2] and r["looks"][2] <= 1 and r.says[-1]["mode"] == "9e", r.says))
    check("where it says that counting is off it can be switched on", START + GOAL + COUNTING + PLAY + PREV * 2 + "expect:text=Turn on$," + PLAY + "wait:300,expect:text=Month$,walk:110," + MIN + "steps", lambda r: says(r["there"] == [1] and r["steps"][0] > 90, r.says))
    check("a value that is being changed is kept when the player is switched off", START + GOAL + PLAY + UP * 2 + OFF + "off:5,wait:3500," + GOAL + f"expect:text={said(9000)}$,")


def unasked():
    """what is on show changes, and nobody walks or presses a button. If the picture does not follow, the simulator says so (REDRAW)"""
    (y, before), (z, second) = year(TODAY), year(TODAY, 2)
    a, b = (group(days[TODAY - datetime.timedelta(1)]) for days in (y, z))
    for page, way, key in (("day", OPEN, UP), ("month", MONTH, PREV), ("walk", WALK, ""), ("goal", GOAL, "")):
        there, gone = (f"expect:text={a}$,", "expect:text=0$,") if key else ("", "")
        check(f"the card goes and comes back, {page}", START + way + key + "wait:2000," + there + "cardout,wait:6000," + gone + "cardin,wait:6000," + there, file=made(*before))
        check(f"it is a while before the next picture, {page}", START + way + "wait:5000," + NEXT + PREV + "wait:5000", file=made(*before), DRAW="90000")
    check("another card while it is dark: its days", START + OPEN + UP + f"wait:1500,expect:text={a}$,wait:70000,card:@/two.img,wait:3000," + WAKE + f"wait:5000,expect:text={b}$", file=made(*before), second=made(*second))


def screens():
    y, before = year(TODAY)
    shown = [TODAY - datetime.timedelta(i) for i in range(1, 8)]
    last = group(y[TODAY - datetime.timedelta(364)])
    for name, way, key in (("day by day", OPEN, UP + "wait:1500,"), ("in the month", MONTH, PREV)):
        check(f"each of the last days has its number, {name}", START + way + "".join(key + f"expect:text={group(y[d])}$," for d in shown), file=made(*before))
    check("a whole year back, day by day", START + OPEN + "m,wait:70," * 365 + f"wait:2500,expect:text=Wed; Dec 31$,expect:text={last}$", file=made(*before))
    check("a whole year back, week by week", START + MONTH + "m,wait:70," * 53 + f"wait:600,expect:text=December 2025$,expect:text=Wed 31$,expect:text={last}$," + PLAY + f"wait:2500,expect:text=Wed; Dec 31$,expect:text={last}$", file=made(*before))
    check("in the month one goes as among tiles, opens a day, or comes back to the one before", START + OPEN + UP + PLAY + "expect:text=Tue 29$,expect:text=December 2026$," + PREV + "expect:text=Mon 28$," + NEXT * 3 + "expect:text=Wed 30$," + UP
          + "expect:text=Wed 23$," + UP * 3 + "expect:text=Wed 2$," + PREV * 2 + "expect:text=Mon 30$,expect:text=November 2026$," + DOWN + "expect:text=Mon 7$,expect:text=December 2026$," + PLAY + "expect:text=Mon; Dec 7$," + PLAY + UP * 2 + BACK
          + "expect:text=Mon; Dec 7$," + DOWN + "expect:text=Tue; Dec 8$", file=made(*before))
    for clock, weeks in ("2027-02-14 09:00:00", "four"), ("2026-12-14 09:00:00", "five"), ("2026-11-30 09:00:00", "six"):
        check(f"a month of {weeks} weeks", START + "walk:112," + MONTH + (PREV + "wait:200,") * 9 + "wait:4000," + UP * 2 + "wait:2500,expect:text=Open$", file=made(*before), CLOCK=clock)
    check("the month goes on while somebody walks", START + "walk:112," + MONTH + "wait:20000," + NEXT + PREV + "wait:9000," + PREV * 30 + "wait:4000", file=made(*before))
    check("a day of the past is on show at midnight", START + OPEN + UP * 2 + "expect:text=Mon; Dec 28$,wait:20000,expect:text=Tue; Dec 29$," + UP + "expect:text=Mon; Dec 28$", CLOCK="2026-12-30 23:59:45", file=made(*before))
    check("the clock is not set: there are no days, and Play leads to the clock and back", START + "walk:110," + OPEN + "expect:text=Set clock$," + UP + "expect:text=Today$,until:text=No day is kept yet$," + NEXT + "wait:600,expect:text=Start$,expect:text=0:00$," + PREV + PLAY
          + "wait:700,expect:text=What time is it?," + BACK + "wait:700,expect:text=Set clock$", CLOCK=None)
    check("each row says what it is for", START + GOAL + "".join(f"expect:text={t}$," + DOWN for t in ("steps every day", "A step: 71 cm", "for the kcal", "km; cm and kg", "All day; in a pocket")) + UP + PLAY + "expect:text=Nothing is counted$," + UP + PLAY
          + "expect:text=Miles; feet; pounds$," + UP * 2 + "expect:text=A step: 28 inches$")
    message = lambda i: f"cardout,until:text=Card removed$,wait:60,shot:@/{i}.ppm,cardin,wait:4000,"
    top = lambda r, i: Path(r.folder, f"{i}.ppm").read_bytes()[-128 * 160 * 3:][:128 * 13 * 3]  # the shine of what is below begins there
    check("nothing is drawn where a message is told, on no page", START + message(0) + OPEN + message(1) + PLAY + "wait:600," + message(2) + BACK + NEXT + "wait:600," + message(3) + NEXT + "wait:600," + message(4),
          lambda r: says(len({top(r, i) for i in range(5)}) == 1, [top(r, i) == top(r, 0) for i in range(5)]), NOART=1)
    for theme in range(9):
        look = D / f"theme{theme}"
        look.write_bytes(struct.pack("<4I", *kept.pack({"look": theme * kept.LEVELS + 8, "vol": 12, "jack_guard": 1, "alone": 1})))
        check(f"theme {theme}: every page", START + "walk:112," + OPEN + UP * 2 + "wait:1500," + PLAY + UP * 3 + PREV * 3 + BACK + NEXT + PLAY + "wait:5000," + PLAY + UP + "wait:3000," + PLAY + "wait:3000," + NEXT + (DOWN + PLAY + UP * 2 + PLAY) * 4 + PLAY + UP + PLAY,
              file=made(*before), KEPT=look)
    for i in range(3):
        check(f"anything at any time {i}", START + OPEN + "walk:110,rand:500,wait:3000", ends=ENDS, SEED=SEED * 10 + i, EVENTS=1, BTPAIRED=i, KEYS="1,2,3,4,4,3,6,6,5,6,8,9,7", file=made(*before), NOVOL=int(i == 2))
    check("random keys in it", START + OPEN + "walk:110,rand:1500,steps", SEED=SEED, CARD="0", KEYS="1,2,3,4,6", file=made(*before))


def weeks():
    """In English a week begins with Sunday, and with Monday if the clock has 24 hours: in the month as in the calendar of the Clock. The day on
    show is the brightest of all, and lies where that puts it"""
    clock = NEXT * 3 + "play,wait:500,expect:screen=11," + NEXT * ENTRY["clock"] + "play,wait:700,"
    there = NEXT * 4 + "wait:300,texts," + BACK + "wait:500,expect:screen=11," + NEXT * (ENTRY["steps"] - ENTRY["clock"]) + "play,wait:700,expect:screen=12,wait:1500," + PLAY + "wait:2000,texts,shot:@/month"
    for date in "2026-12-30", "2026-11-01", "2026-08-31", "2026-02-01", "2027-02-28":  # five weeks, six or five, six, five or four, four or five
        today = datetime.date.fromisoformat(date)
        days_ = [(place(d, 0), day(d, 9000, told=number(d) & 0xffff)) for d in (today - datetime.timedelta(i) for i in range(40))]  # each of them is full of light
        for half in 0, 1:
            def look(r, day=today, half=half):
                begins = [re.search(r"\|([A-Z])\|", l)[1] for l in r.out.splitlines() if l.startswith("texts")]
                pic = Path(f"{r.folder}/month").read_bytes()[-128 * 160 * 3:]
                dot = [(x, y) for y in range(62, 142) for x in range(128) if min(pic[(y * 128 + x) * 3:][:3]) > 140]
                before = (day.replace(day=1).weekday() + half) % 7
                at = before + day.day - 1
                high = min(17, 77 // ((before + (day.replace(day=28) + datetime.timedelta(4)).replace(day=1).toordinal() - day.replace(day=1).toordinal() + 6) // 7))
                want = 13 + at % 7 * 17, 63 + high // 2 + at // 7 * high
                here = tuple(sum(c) / max(len(dot), 1) for c in zip(*dot))
                return says(begins == ["MS"[half]] * 2, "begin with", begins) or says(len(dot) > 30 and all(abs(a - b) < 1.6 for a, b in zip(here, want)), "the day is at", here, "and not at", want, len(dot))
            check(f"a week begins with {('Monday', 'Sunday')[half]}, {date}", START + clock + (PLAY + NEXT * 2 + "expect:text=12 hours$," + UP + "expect:text=24 hours$," + PLAY + "wait:300," + PLAY + "wait:300,") * (not half) + there, look,
                  file=made(*days_), CLOCK=f"{date} 12:00:00")


if __name__ == "__main__":
    cards()
    for part in (counting, filed, fuzz, cuts, same_card, beside_files, pulled, at_first, goal, lines, sensor, beside, outing, tall, recording, choices, unasked, screens, weeks):
        part()
    bad = 0
    for f in results:
        name, wrong = f.result()
        bad += bool(wrong)
        print(f"{'FAIL' if wrong else 'ok  '}  {name}{': ' + str(wrong) if wrong else ''}", flush=True)
    print(f"{len(results) - bad} of {len(results)} passed" if bad else f"all {len(results)} passed")
    sys.exit(bool(bad))
