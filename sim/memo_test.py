#!/usr/bin/env python3
"""The recorder, on a card and without one in the player itself: all that the microphone hears is in the file, in order, however long the
storage takes now and then; and whatever ends a recording, what was written can be played. The microphone hears a number that rises
with every sample (MIC=1), so that a piece that is missing or there twice shows: in a WAV file, and with MP3 in what the encoder
gets, all of whose work has to be in the file (recorded.py). Most of the tests are done with both. Some are done with the noise filter as well:
then the file has to hold exactly what the filter makes of that number."""
import os, random, re, struct, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import fat
from recorded import Mp3
from rows import RECORDER
SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "filter", "sim"], check=True)
OPEN = "wait:3500,down,wait:120,down,wait:120," + RECORDER
READY = OPEN + "wait:1300,expect:screen=12,"  # its list (memos_test.py), with a new one highlighted
END = "voldn,back,wait:900,expect:screen=12,expect:text=Saved$,expect:text=Memo 1$,"  # the light has gone out meanwhile: volume switches it on
RATE, HEAD = 24000, 16384
RAMP = struct.pack("<65536H", *range(65536)) * 2
OWN = ("-F", "32", "-S", "1024", "-s", "32")  # the built-in storage, as the player comes with it; it gets one file only: a large one costs nothing
TOOLS = {**os.environ, "MTOOLS_SKIP_CHECK": "1", "ASAN_OPTIONS": "detect_leaks=0"}
OLD = b"x" * 3000  # a file that was there before
SLOW = "until:text=Slow card: parts lost$,"  # it says so by itself, and once more at the end: "Saved, parts missing"
STOPPED = "until:text=Saved,expect:notext=Saved$,"
JOBS = []
HOW = threading.local()  # .mp3: whether this test records with that, and with how many kbit/s; .clean: with the noise filter
SMALL = ("usual card", "in the player, small clusters", "goes on after a short press", "marks and the power menu meanwhile", "a single failure, 2", "the power goes away in the player",
         "the end comes when it was told")  # these with 48, the others with 96


def test(f): JOBS.append((f.__name__.replace("_", " "), f)); return f


# These are done with the noise filter, too: as MP3 with so many kbit/s, or 0: WAV
CLEAN = {"usual card": 0, "a write takes half a second now and then": 96, "slow, and now and then a third of a second": 0, "slow, and so is all that is drawn": 96, "small clusters": 48,
         "in the player": 0, "in the player, each page takes 50 ms": 96, "in the player, drawing is slow": 0, "three parts two pauses": 96, "three parts two pauses in the player": 0,
         "many pauses in the player": 96, "a short press while the card takes its time": 0, "marks and the power menu meanwhile in the player": 96, "until the card is full": 0,
         "far too slow a card": 96, "a bad contact": 0, "the power goes away": 96, "the microphone stops": 0, "an hour and a half in the player": 96}


def both(f, name=None):
    """a test that is done with WAV, and then as MP3"""
    def how(kbps, clean=False):
        def run():
            HOW.mp3, HOW.clean = (kbps > 0, kbps), clean
            try: return f()
            finally: HOW.mp3, HOW.clean = (False, 0), False
        return run
    name = name or f.__name__.replace("_", " ")
    JOBS.extend(((name, f), ("MP3: " + name, how(48 if name in SMALL else 96))))
    if name in CLEAN: JOBS.append(("without noise: " + name, how(CLEAN[name], True)))
    return f


def mp3(): return getattr(HOW, "mp3", (False, 0))[0]
def clean(): return getattr(HOW, "clean", False)
def a_second(): return HOW.mp3[1] * 125 if mp3() else 48000


def presses(keys, least, n):
    """So many of these buttons, one after the other, with at least so many ms in between"""
    r = random.Random(f"{os.environ.get('SEED', 1)} {keys}")
    return "".join(f"{r.choice(keys.split())},wait:{r.choice([least, r.randrange(least, least + 2000)])}," for _ in range(n))


class Run:
    """The simulator's output, and the memos. own: no card, but storage in the player that can be written"""
    def __init__(self, steps, own=False, mb=0, make=(), ready=READY, before=(), fill=0, left=0, keep=None, **env):
        with tempfile.TemporaryDirectory() as d:
            img, exfat = keep or f"{d}/c.img", "exfat" in str(make)
            if not keep: disk(img, own, mb, make, before, fill, left)
            env = {"ASAN_OPTIONS": "detect_leaks=0", "MIC": 1, "HEARD": f"{d}/heard", "QUALITY": (2 if not mp3() else HOW.mp3[1] == 48) + 8 * clean(), **({"BUILTIN": img, "BUILTIN_WRITE": 0} if own else {}), **env}
            env = {k: str(v) for k, v in env.items() if v is not None}
            r = subprocess.run([SIM, "none" if own else img, ready + steps], capture_output=True, text=True, env={**os.environ, **env})
            self.out, self.bad = r.stdout + r.stderr, []
            names = re.findall(r"/REC/([^/\s]+)[ \n]", sh(SIM, img, "ls").stdout if exfat else sh("mdir", "-b", "-i", img, "::/REC").stdout)
            self.files = {n: get(img, f"REC/{n}", exfat) for n in names}
            self.free = 0 if exfat else int("".join(re.findall(r"([\d ]+) bytes free", sh("mdir", "-i", img, "::/").stdout)[0].split()))
            self.check = sh("fsck.exfat" if exfat else "fsck.fat", "-n", img).stdout
            if clean(): filtered(d)
            self.memos = [Memo(heard(w, d) if clean() else w) if n.endswith("WAV") else Coded(w, d) for n, w in sorted(self.files.items()) if (n.endswith("WAV") or re.match(r"MEMO\d+\.MP3$", n)) and w != OLD]
            # Clusters that belong to nothing are a fault, too; how many are free is only a hint, and its own write may be the one that failed
            self.wrong = [w for w in fat.Volume(fat.opened(img)).check() if not w.startswith("free: ")] if re.search("err:|once:", steps) else []

    def must(self, what, ok): self.bad += [] if (ok(self) if callable(ok) else ok) else [what]; return self

    def whole(self, *secs, n=1, breaks=0, full=False):
        """So many memos, and the last one is complete: its length in seconds is between these, with no samples missing. full: but for what had no room any more"""
        m = self.memos and self.memos[-1]
        ok = "FAILED" not in self.out and len(self.memos) == n and (m.whole or full and getattr(m, "says", 0)) and secs[0] <= m.secs <= secs[1] and len(m.parts) == breaks + 1
        return self.must(f"whole, {secs} s", ok and (breaks or "not heard" not in self.out))

    def marks(self): return [int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in re.findall(r"^(\d+):(\d+):(\d+) MARK \d+$", self.files.get("MEMO0001.MRK", b"").decode(), re.M)]

    def __bool__(self): return not self.bad and "FAILED" not in self.out

    def __str__(self): return f"{self.bad} {self.out[-300:]} {[str(m) for m in self.memos]} {[(n, len(f)) for n, f in self.files.items()]}"


class Memo:
    """What a file holds. whole: its header says how long it is; parts: how many samples follow each other without a break; still: silence between"""
    def __init__(self, w):
        head = w[:4] == b"RIFF" and w[8:16] == b"WAVEfmt " and struct.unpack_from("<IHHIIHH", w, 16) == (16, 1, 1, RATE, RATE * 2, 2, 16) \
            and w[36:44] == b"JUNK" + struct.pack("<I", HEAD - 52) and w[HEAD - 8:HEAD - 4] == b"data" \
            and struct.unpack_from("<I", w, 4)[0] == struct.unpack_from("<I", w, HEAD - 4)[0] + HEAD - 8
        assert head or not w, "its header"
        self.whole = head and struct.unpack_from("<I", w, 4)[0] == len(w) - 8 and struct.unpack_from("<I", w, HEAD - 4)[0] == len(w) - HEAD
        b, at, self.parts, self.still = w[HEAD:], 0, [], []
        self.secs = len(b) / 2 / RATE
        while at < len(b):
            if b[at:at + 8] == bytes(8):
                end = len(b) - len(b[at:].lstrip(b"\0"))
                end -= (end - at) % 2 + (0 if end == len(b) else 2 if (b[end - 1:end + 2] == b"\0\1\0" and end % 2) else 0)
                self.still.append((end - at) // 2)
            else:
                first, end = struct.unpack_from("<H", b, at)[0] * 2, at
                while True:
                    want = RAMP[(first + end - at) % 131072:][:131072]
                    got = b[end:end + len(want)]
                    if got == want[:len(got)] and got: end += len(got)
                    else: break
                low, high = 0, len(got) // 2
                while low < high:
                    mid = (low + high + 1) // 2
                    if got[:mid * 2] == want[:mid * 2]: low = mid
                    else: high = mid - 1
                end += low * 2
                self.parts.append((end - at) // 2)
            at = end

    def __str__(self): return f"whole {self.whole}, {self.secs:.2f} s: {[round(n / RATE, 2) for n in self.parts[:8]]}, silence {self.still[:8]}"


class Coded(Mp3):
    """The same of one as MP3"""
    def __init__(self, w, folder):
        super().__init__(w, folder)
        assert self.head or not w, f"its beginning, of {len(w)} bytes"
        self.secs, self.parts, self.still, was = self.frames * .024, [], [n * 576 for n in self.still], None
        assert not self.frames or (self.hz == 24000 and self.sides == 1), "the kind of MP3"
        for first, last, tail, n in self.given:  # so many samples follow each other from the first on, and up to the last: 576, or there is a break
            if tail < 0:
                was = None
                continue
            self.parts[-1:] = [self.parts[-1] + n] if was == first and self.parts else [*self.parts[-1:], n]
            if n < 576 and last: self.parts.append(tail)  # 0: nothing was heard any more
            was = (last + 1 + 32768) % 65536 - 32768 if last or n == 576 else None

    def __str__(self): return f"{super().__str__()}: {[round(n / RATE, 2) for n in self.parts[:8]]}"


def filtered(folder):
    """What the encoder got from the noise filter: is it exactly what the filter makes of what the microphone gave? Then take down that instead, as sim.c does without it"""
    for n in range(len(list(Path(folder).glob("heard*.raw")))):
        subprocess.run([SIM.parent / "filter", f"{folder}/heard{n}.raw", f"{folder}/heard{n}.clean"], check=True)
        if not os.path.exists(f"{folder}/heard{n}.all"): continue
        rows = []
        for x in before(np.fromfile(f"{folder}/heard{n}.all", "<i2"), f"{folder}/heard{n}").reshape(-1, 576):
            other = np.flatnonzero(np.diff(x) != 1)
            rows += [(x[0], x[-1], 575 - other[-1], other[0] + 1) if len(other) else (x[0], x[-1], 576, 576)] if x.any() else [(-1,) * 4]
        Path(f"{folder}/heard{n}").write_bytes(b"".join(struct.pack("<4h", *map(int, r)) for r in rows))


def before(got, name):
    """What the microphone gave in the place of each of these samples, if they are what the filter makes of that. In between and at the end there may be silence"""
    raw, made = (np.fromfile(name + x, "<i2") for x in (".raw", ".clean"))
    is_, at, i = np.zeros(len(got), "<i2"), 0, 0
    while at < len(got):
        n = min(len(got) - at, len(made) - i)
        other = np.flatnonzero(got[at:at + n] != made[i:i + n])
        n = int(other[0]) if len(other) else n
        is_[at:at + n] = raw[i:i + n]
        at, i = at + n, i + n
        sound = np.flatnonzero(got[at:])
        if not len(sound): break
        silent = int(sound[0]) - int(np.flatnonzero(made[i:])[0]) if made[i:].any() else 0
        assert silent > 0, f"sample {at} is {got[at]}, but the filter made {made[i:i + 1]}"
        at += silent
    return is_


def heard(w, folder):
    """The same for a WAV file"""
    got, n = np.frombuffer(w[HEAD:len(w) // 2 * 2], "<i2"), len(list(Path(folder).glob("heard*.raw")))
    for k in range(n):
        try: return w[:HEAD] + before(got, f"{folder}/heard{k}").tobytes()
        except AssertionError:
            if k == n - 1: raise
    return w


def sh(*a): return subprocess.run([str(x) for x in a], capture_output=True, text=True, env=TOOLS)
def get(img, path, exfat=False): return subprocess.run([SIM, img, "get", "/" + path] if exfat else ["mtype", "-i", img, f"::/{path}"], capture_output=True, env=TOOLS).stdout


def disk(img, own=False, mb=0, make=(), before=(), fill=0, left=0):
    """fill: MB in a file that is there; left: only so many are not in use, but no file has the others: that makes a large storage quickly"""
    with open(img, "wb") as f: f.truncate((mb or (8000 if own else 2200)) << 20)
    r = sh(*(make if "exfat" in str(make) else ["mkfs.fat", *(make or (OWN if own else ("-F", "32", "-s", "64")))]), img)
    assert not r.returncode, r.stderr
    sh(*(["mmd", "-i", img, "::/REC"] if before else ["true"]))
    for name in [f"REC/{n}" for n in before] + ["fill"] * (fill > 0):
        Path(img + ".x").write_bytes(OLD if name != "fill" else bytes(fill << 20))
        assert not sh("mcopy", "-i", img, img + ".x", f"::/{name}").returncode
        os.unlink(img + ".x")
    if not left: return
    with open(img, "r+b") as f:
        b = f.read(512)
        size, cluster, first, fat = struct.unpack_from("<H", b, 11)[0], b[13], struct.unpack_from("<H", b, 14)[0], struct.unpack_from("<I", b, 36)[0]
        n = (struct.unpack_from("<I", b, 32)[0] - first - 2 * fat) // cluster + 2
        f.seek(first * size)
        table = bytearray(f.read(fat * size))
        free = (left << 20) // (size * cluster)
        table[4 * 100:] = b"\xff\xff\xff\x0f" * (len(table) // 4 - 100)
        table[4 * 3000:4 * (3000 + free)] = bytes(4 * free)
        for i in 0, 1: f.seek((first + i * fat) * size), f.write(table)
        f.seek(size + 488), f.write(struct.pack("<II", sum(table[4 * i:4 * i + 4] == bytes(4) for i in range(2, n)), 2))


for name, env in (("quick card", dict(WRITE=100)), ("usual card", {}), ("a write takes half a second now and then", dict(STALL=450)),
                  ("slow, and now and then a third of a second", dict(WRITE=7000, STALL=300)), ("a write takes 90 ms, however short it is", dict(WRITE=500, EACH=90000)), ("small clusters", dict(STALL=300, mb=300, make=("-F", "32", "-s", "8"))),
                  ("slow, and so is all that is drawn", dict(DRAW=18000, SECTOR=2000, WRITE=7000, STALL=300)),
                  ("in the player", dict(own=1)), ("in the player, small clusters", dict(own=1, mb=300, make=("-F", "32", "-S", "1024", "-s", "2"))),
                  ("in the player, each page takes 50 ms", dict(own=1, NANDWRITE=12500)), ("in the player, drawing is slow", dict(own=1, NANDWRITE=10000, DRAW=20000))):
    # somebody looks at the microphone at least every 20 ms, or after each strip of a picture if that takes longer
    both(name=name, f=lambda env=env: Run("play,wait:20000,m,wait:9000,voldn,wait:20000,m,wait:9900," + END + f"copies:0,looks:{max(20, env.get('DRAW', 0) // 1000 + 3 + 9 * mp3())}", **env).whole(59, 61))


@both
def an_hour_and_a_half_in_the_player():  # and its battery is nearly empty at last
    r = Run("play,wait:4500000,battery:720,wait:900000," + END + "copies:0", own=1, NANDWRITE=8000)
    return r.whole(5399, 5400.5)


# Play does not have to wait until the recorder is ready: not for the room there is, nor for its storage being put in order (NANDDUE: 2 s each)
@both
def play_at_once():
    for own in 0, 1:
        r = Run("play,wait:20000,back,wait:900,expect:text=Saved$,copies:0", own=own, ready=OPEN).whole(18.5, 20.5)
        if r.bad: break
    return r
@both
def while_its_storage_is_put_in_order(): return Run("wait:500,expect:text=Getting ready,play,wait:20000,back,wait:900,expect:text=Saved$", own=1, ready=OPEN, NANDDUE=1).whole(17.5, 20.5)
@both
def a_short_press_meanwhile():  # it is over long before a button is looked at again. The rest is done before the microphone is on
    for at in 600, 1000, 2000, 2380, 2500, 4300:
        r = Run(f"playflag:120@{at},wait:30000,back,wait:900,expect:text=Saved$", own=1, ready=OPEN, before=("MEMO0001.WAV",), NANDDUE=3).whole(22, 27, n=1)
        if r.bad: break
    return r
@both
def goes_on_after_a_short_press():  # during a pause it is put in order as well
    for at in 500, 1100, 1700:
        r = Run(f"play,wait:5000,play,wait:300,expect:text=Paused$,due:1,playflag:120@{at},wait:9000,back,wait:2500,expect:text=Saved$", own=1).whole(7, 15, breaks=1)
        if r.bad or not r: break
    return r
@both
def a_short_press_while_the_card_takes_its_time():  # half a second, now and then: whenever Play is pressed, it pauses at once
    for at in range(2140, 3000, 170):
        r = Run(f"play,wait:4000,playflag:90@{at},wait:7000,back,wait:900,expect:text=Saved$", WRITE=1000, STALL=450).whole(at / 1000 + 3.9, at / 1000 + 4.9)
        if r.bad: break
    return r
# the rest is still to be written, and the storage takes its time for that: Play is pressed again, and it goes on
SLOWLY = (("set:WRITE=60000,", "set:WRITE=300,"), ("set:NANDWRITE=20000,", "set:NANDWRITE=300,"))  # a second for that, and then as usual; on the card, and in the player
@both
def a_short_press_while_it_pauses():
    for own, at in (0, 200), (0, 300), (0, 450), (1, 300), (1, 450):
        slow, fast = SLOWLY[own]
        r = Run(f"play,wait:5000,playflag:100@{at},{slow}play,{fast}wait:6000,back,wait:900,expect:text=Saved$", own=own).whole(9.5, 12, breaks=1)
        if r.bad or not r: break
    return r
# ..and at the end Back once more leads out of the list, too; but not past a page that says what went wrong
@both
def a_short_press_while_it_ends():
    for own, at in (0, 200), (0, 300), (0, 450), (1, 300), (1, 450):
        slow, fast = SLOWLY[own]
        r = Run(f"play,wait:5000,tap:{at},{slow}back,{fast}wait:4000,expect:screen=11", own=own).whole(4.5, 6.5)
        if r.bad or not r: return r
    for at in 200, 300, 450:
        r = Run(f"play,wait:5000,tap:{at},{SLOWLY[0][0]}pull:4,back,wait:4000,expect:text=Card removed$,expect:screen=4")
        if not r: break
    return r
@test
def after_its_storage_was_put_in_order():
    return Run("wait:3000,expect:text=Getting ready,wait:4000,expect:text=48 hours free,play,wait:20000,back,wait:900,expect:text=Saved$", own=1, ready=OPEN, NANDDUE=3).whole(19, 20.5)


# a pause ends with all that was heard until then, and the next part begins with what is heard then
THREE = "play,wait:9000,play,wait:3000," * 2 + "play,wait:9000,back,wait:900"


@both
def three_parts_two_pauses():
    r = Run(THREE, STALL=450)
    return r.whole(26.5, 28, breaks=2).must("parts", all(8.8 < n / RATE < 9.3 for n in r.memos[0].parts) and max([0, *r.memos[0].still]) <= 4 * 576 * mp3())


@both
def three_parts_two_pauses_in_the_player():  # a page of its storage is completed with silence
    r = Run(THREE + ",copies:0", own=1, NANDWRITE=8000)
    return r.whole(26.5, 29, breaks=2).must("parts", all(8.8 < n / RATE < 9.3 for n in r.memos[0].parts) and len(r.memos[0].still) < 3 and all(n <= (34 * 576 if mp3() else 8192) for n in r.memos[0].still))


@both
def many_pauses_in_the_player():  # and marks; more than its storage has room for without putting itself in order
    r = Run("play," + "wait:5000,m,wait:1000,play,wait:1500,play," * 150 + "wait:60000,voldn,back,wait:900,copies:0", own=1, NANDWRITE=8000)
    return r.whole(960, 1050 + 60 * mp3(), breaks=150).must("marks", len(r.marks()) == 150)


def ended_paused(**env): return Run("play,wait:9000,play,wait:3000,back,wait:900", **env).whole(8.8, 9.6)
@both
def ended_during_a_pause(): return ended_paused(STALL=450)
@both
def ended_during_a_pause_in_the_player(): return ended_paused(own=1)


# ..and forgotten there: the player saves it, then switches itself off
def forgotten(**env): r = Run("play,wait:9000,play,wait:1801000", **env); return r.whole(8.8, 9.6).must("off", "POWER OFF" in r.out)
@both
def switched_off_during_a_pause(): return forgotten()
@both
def switched_off_during_a_pause_in_the_player(): return forgotten(own=1)


def switched_off(**env): r = Run("play,wait:20000,power,wait:300,expect:text=The recording,play,wait:9000", **env); return r.whole(20, 21).must("off", "POWER OFF" in r.out)
@both
def switched_off_while_recording(): return switched_off(STALL=300)
@both
def switched_off_while_recording_in_the_player(): return switched_off(own=1)


# marks, the power menu and the volume meanwhile
def marks(**env):
    r = Run("play," + "wait:2000,m,wait:900,power,wait:4000,back,wait:500,volup,wait:500," * 6 + "back,wait:900,expect:text=Saved$", **env)
    return r.whole(47, 51).must("marks", len(r.marks()) == 6 and all(abs(m - 2 - 8.05 * i) < 1.5 for i, m in enumerate(r.marks())))
@both
def marks_and_the_power_menu_meanwhile(): return marks(STALL=300)
@both
def marks_and_the_power_menu_meanwhile_in_the_player(): return marks(own=1)


# a storage that is far too slow loses some, but what it holds is whole pieces in order
def too_slow(secs, **env):
    r = Run("play,wait:60000,voldn,back,wait:9000", **env)
    return r.must("pieces", "not heard" in r.out and len(r.memos) == 1 and r.memos[0].whole and secs < r.memos[0].secs < 59 and all(n % (RATE * 64 // 1000) == 0 for n in r.memos[0].parts))
@both
def far_too_slow_a_card(): return too_slow(20, STALL=2500 if not mp3() else 9000)
@both
def far_too_slow_in_the_player(): return too_slow(20, own=1, NANDWRITE=450000 if mp3() else 110000)


# ..and it says so, while buttons are answered all the same. A mark needs some new bars since the one before, or it is that one again
for ms in 12, 20, 40:
    JOBS.append((f"a card that takes {ms} ms for each sector: it says that parts are missing, and a mark is there within half a second", lambda ms=ms: Run(
        f"play,{SLOW}wait:3000,forget,{presses('m', 150 * ms, 20)}expect:prompt<500,back,{STOPPED}expect:text=Saving...,wait:900,expect:screen=12,expect:text=Memo 1$", WRITE=ms * 1000).must(
            "pieces", lambda r: len(r.memos) == 1 and r.memos[0].whole and all(n % (RATE * 64 // 1000) == 0 for n in r.memos[0].parts))))


@both
def a_slow_card_never_written_and_made_safe_in_the_same_turn():  # each takes about as long as a button may have to wait, and with marks there is more to make safe
    r = Run("play,wait:3000,forget," + "m,wait:2000," * 24 + "expect:stare<400,back,wait:5000", WRITE=30000)
    return r.must("marks", len(r.marks()) == 24)


# any moment for a short press: Back ends the recording
@both
def a_short_press_is_noticed_at_any_moment():
    late = []
    for own, t in [(own, t) for own in (0, 1) for t in range(0, 70, 7)]:
        r = Run(f"play,wait:{3000 + t},ladder:560,wait:25,ladder:837,wait:900,expect:text=Saved$,back,wait:900,expect:screen=11", own=own, WRITE=100)
        if not r: late.append((own, t))
    return r.must(f"late: {late}", not late)


# it fills up: the memo is complete up to there
@both
def until_the_card_is_full():
    r = Run(f"expect:text={'49' if mp3() else '12'} min free,play,wait:3500,m,wait:{3000000 if mp3() else 800000},power,wait:300,back,wait:300,expect:text=Card full,expect:text=Memo 1 is saved,back,wait:900,expect:screen=12",
            mb=34, make=("-F", "16", "-s", "4"), STALL=300, WRITE=1000)
    return r.whole(33 * 2**20 / a_second(), 36 * 2**20 / a_second(), full=True).must("marks", r.marks() == [3])


@both
def until_the_player_is_full():  # but for a little that the system may need
    r = Run(f"expect:text={'3 hours' if mp3() else '47 min'} free,play,wait:3500,m,wait:{11800000 if mp3() else 2950000},power,wait:300,back,wait:300,expect:text=Storage full,expect:text=Memo 1 is saved,back,wait:900,expect:screen=12",
            own=1, NANDCOPY=1000000, mb=138, make=("-F", "32", "-S", "1024", "-s", "2"))
    return r.whole(128 * 2**20 / a_second(), 130 * 2**20 / a_second(), full=True).must("marks", r.marks() == [3]).must(f"room left: {r.free}", 7.9 * 2**20 < r.free < 8.5 * 2**20)


@both
def the_last_ten_minutes():  # the title counts them, whatever has been linked ahead in the table of the storage; and else the line below the wave
    t = 2246000 if mp3() else 0  # there is room for four times as long: until as much is left
    return Run(f"expect:text={'49' if mp3() else '12'} min free,play,wait:3500,expect:text=Memo 1$,expect:text={'49' if mp3() else '12'} min left$,wait:{200000 + t},voldn,wait:900,expect:text=8 min left$,play,wait:900,expect:text=Paused$,expect:text=8 min left$,play,wait:480000,"
               "voldn,wait:900,expect:text=Nearly full$,back,wait:900", mb=34, make=("-F", "16", "-s", "4")).whole(684 + t / 1000, 688 + t / 1000, breaks=1)


@test
def the_last_ten_minutes_in_the_player():
    return Run("expect:text=47 min free,play,wait:3500,expect:text=Memo 1$,wait:2300000,voldn,wait:900,expect:text=8 min left$,back,wait:900",
               own=1, mb=138, make=("-F", "32", "-S", "1024", "-s", "2")).whole(2303, 2307)


def said(r): return [re.findall(r"\d+ (?:min|hours) left|Nearly full", texts) for texts in re.findall(r"^texts (.*)", r.out, re.M)]



@both
def a_pause_leaves_as_much_as_before():  # in the title while it records, and below the wave in the pause; whatever is linked ahead for it in the table of the storage
    bad = []
    for name, env in ("card", {}), ("card, minutes", dict(left=1)), ("player", dict(own=1)), ("player, minutes", dict(own=1, left=9)):
        r = Run("play,wait:3500,texts,play,wait:900,texts,play," + "until:text=Nearly full$,texts,play,wait:900,texts," * ("minutes" in name) + "back,wait:900", **env)
        told = said(r)
        if not r or len(told) != (4 if "minutes" in name else 2) or not all(a and b and a[-1:] == b for a, b in zip(told[::2], told[1::2])): bad.append((name, told, r.out[-200:]))
    return r.must(bad, not bad)


@both
def what_is_left_is_right_as_soon_as_it_is_light():
    r = Run("play,wait:1200000,expect:dark,voldn,wait:900,texts,back,wait:900", mb=50 if mp3() else 200, make=("-F", "16", "-s", "8"))
    return r.must(f"told: {said(r)}", [len(set(told)) for told in said(r)] == [1])


@both
def the_end_comes_when_it_was_told():  # also after many pauses. In the player each takes the rest of a page, and as MP3 that is more than its seconds say
    r = Run("play,wait:900," + "play,wait:500,play,wait:1300," * 60 + "until:text=Nearly full$,state,until:text=Storage full,state,back,wait:900", own=1, left=9 if mp3() else 16)
    at = [int(ms) / 1000 for ms in re.findall(r"^(\d+) ms: ", r.out, re.M)]
    return r.must(f"the last minute: {at}", len(at) == 2 and 52 < at[1] - at[0] < 66)


@test
def no_room_at_all():
    r = Run("expect:text=The player is full$,play,wait:900,expect:screen=12,expect:text=Delete some first$", own=1, mb=72, make=("-F", "32", "-S", "1024", "-s", "1"), fill=65)
    return r.must("nothing", not r.files)


# a card that fails now and then, but is there: all is written with a second try, and little is lost meanwhile
@both
def a_bad_contact():
    for every, make in ((97, ()), (31, ()), (13, ()), (31, ("mkfs.exfat", "-c", "128K")), (13, ("mkfs.exfat", "-c", "32K"))):
        r = Run(f"play,err:{every},wait:5000,m,wait:85000,err:0,wait:900,voldn,back,wait:900,expect:text=Saved$", make=make)
        if not r.must(f"every {every}th time {make}", len(r.memos) == 1 and r.memos[0].whole and 89 < r.memos[0].secs < 92 and len(r.memos[0].parts) == 1 and len(r.marks()) == 1).must(f"every {every}th time {make}: {r.wrong}", not r.wrong): return r
    return r


# one failure alone, at any moment: FatFs does not tell of all of them
def a_single_failure(part, make):
    for n in range(1 + part, 121, 4):
        r = Run(f"play,once:{n},wait:2500,m,wait:4500,back,wait:900,expect:text=Saved$", make=make).whole(6.9, 7.8)
        if not r.must(f"at transfer {n}: {r.wrong}", r.marks() == [2] and not r.wrong): break
    return r
for i in range(8): both(name=f"a single failure, {i + 1}", f=lambda i=i: a_single_failure(i % 4, ("mkfs.exfat", "-c", "4K") if i > 3 else ()))


# it fails for good: honest words, and what was made safe before can be played
@both
def the_card_refuses():
    r = Run("play,wait:20000,readonly:1,wait:3000,expect:text=Recording stopped,expect:text=Can't save,expect:text=Saved up to 0:1,expect:text=The last ,back,wait:900,expect:screen=12")
    return r.must("kept", len(r.memos) == 1 and 10 < r.memos[0].secs < 21 and len(r.memos[0].parts) == 1)


@both
def the_card_refuses_at_once():
    return Run("play,wait:3000,readonly:1,wait:3000,expect:text=Can't save,expect:text=Memo not saved,expect:text=Try another card,back,wait:900,expect:screen=12")


@both
def the_card_is_pulled_out():
    r = Run("play,wait:100000,cardout,wait:3000,expect:text=Card removed,expect:text=Saved up to 1:,expect:text=The last ,back,wait:900,expect:screen=12")
    return r.must("kept", len(r.memos) == 1 and 100 - 45 < r.memos[0].secs < 101 and len(r.memos[0].parts) == 1)


# during a pause it is noticed as well, with nobody pressing a button, also in the dark; and nothing of it is lost. On the player's own storage a card means nothing
@both
def pulled_out_during_a_pause():
    for wait in "wait:900", "wait:70000,expect:dark":
        r = Run(f"play,wait:13000,play,{wait},cardout,wait:1500,expect:light,expect:text=Card removed$,expect:text=Saved up to 0:1,expect:text=Put it back in$,expect:notext=The last,cardin,wait:900,back,wait:1200,expect:screen=12,"
                "expect:text=Memo 1$")
        if not r.must("kept", len(r.memos) == 1 and 12.5 < r.memos[0].secs < 13.5 and len(r.memos[0].parts) == 1): return r
    return Run("play,wait:9000,play,wait:900,cardin,wait:900,cardout,wait:3000,expect:text=Paused$,play,wait:9000,back,wait:900,expect:text=Saved$", own=1).whole(17.5, 19, breaks=1)


# what is said then is true, to the second: so much is in the file, and with what is called lost it is what the display had counted. And what helps is said, too
@both
def what_is_said_is_there():
    lit, out, no = "wait:29000,down,", "cardout,wait:3000", "readonly:1,wait:3000"
    for before, then, lost, env in (("wait:6400", out, 1, {}), ("wait:20000", out, 8, {}), (lit * 2 + "wait:29000", out, 43, {}), ("wait:20000", no, 8, {}), ("wait:13000,play,wait:900", "cardout,wait:1500", 0, {}),
                                    ("wait:12000", "wait:13000", None, dict(own=1, BUILTIN_WRITE=60 if mp3() else 100))):
        r = Run(f"play,{before},texts,{then},texts,back,wait:4000", **env)
        counted, page = re.findall(r"^texts (.*)$", r.out, re.M)
        secs = lambda t: sum(int(n) * 60 ** i for i, n in enumerate(reversed(t.split(":"))))
        shown, safe, gone = re.findall(r"\d+:\d\d", counted)[-1], re.search(r"Saved up to ([\d:]+)", page), re.search(r"The last (\d+) s (is|are) lost", page)
        if not r.must(f"{before},{then}: is there what it says?", len(r.memos) == 1 and safe and int(r.memos[0].secs) == secs(safe[1]) and len(r.memos[0].parts) == 1): break
        if env: shown = re.findall(r"\d+:\d\d", page.split("Recording stopped")[0])[-1]  # it goes on for a while
        if lost == 0: ok = not gone and shown == safe[1]
        else: ok = gone and (env or lost - mp3() <= int(gone[1]) <= lost + 1) and 0 <= secs(safe[1]) + int(gone[1]) - secs(shown) <= 1 and (gone[1] == "1") == (gone[2] == "is")
        if not r.must(f"{before},{then}: what is lost, of {shown}?", ok): break
        if not r.must(f"{before},{then}: what helps?", ("Restart the player" if env else "Put it back in" if "cardout" in then else "Try another card") in page): break
    return r


# nothing comes from it any more: after a second the memo ends, with all that was heard
@both
def the_microphone_stops():
    r = Run("play,wait:20000,deaf,wait:2500,expect:text=No microphone,expect:text=Memo 1 is saved,back,wait:900,expect:screen=12,expect:text=Memo 1$")
    return r.whole(19.5, 20.5)
@both
def there_is_no_microphone():  # then nobody says that something was saved
    r = Run("deaf,play,wait:2500,expect:text=No microphone,expect:text=Memo not saved,back,wait:900,expect:screen=12,expect:text=Record$,play,wait:2500,expect:text=Memo not saved")
    return r.must("nothing", all(len(f) <= 16384 for f in r.files.values()))
@both
def it_does_not_open():  # not for a new memo, which leaves nothing behind; and not after a pause: it says so, stays paused, and goes on with the next try
    r = Run("nomic:1,play,wait:900,expect:text=No microphone,expect:text=Memo not saved,back,wait:900,expect:screen=12,expect:text=Record$,"
            "nomic:0,play,wait:9000,play,wait:900,nomic:1,play,wait:300,expect:screen=4,expect:text=Paused: try again$,wait:2500,expect:text=Paused$,play,wait:300,expect:text=Paused: try again$,"
            "nomic:0,play,wait:300,expect:notext=No microphone,expect:notext=Paused,wait:9000,back,wait:900,expect:text=Saved$,expect:text=Memo 1$")
    return r.whole(17.5, 19, breaks=1).must("only one", len(r.files) == 1)


# the player's own storage closes: it starts anew by itself, once it lies in the dark and the recorder is closed, and the memo is there
@both
def the_player_cannot_save():
    for n, wait, words in ((20, "wait:15000", "Memo not saved"), (52, "wait:15000", "Memo not saved"), (60 if mp3() else 100, "wait:25000", "Saved up to 0:1"), (300 if mp3() else 900, "wait:400000,power,wait:300,back,wait:300", "Saved up to ")):
        r = Run(f"play,{wait},expect:text=Can't save,expect:text=Restart the player,expect:text={words},back,wait:90000,expect:dark,next,wait:300," + "back,wait:300," * 3 + "expect:screen=0,wait:20000,expect:light,wait:20000", own=1, BUILTIN_WRITE=n)
        secs = r.memos[0].secs if r.memos else 0
        if not r.must(f"{n}: a new start", "for the storage, in the dark" in r.out).must(f"{n}: kept {secs}", (secs > 0) == (n >= 60) and (not secs or len(r.memos[0].parts) == 1)): break
    return r


# the power goes away at any moment: at most what is due to be made safe is lost, and the file system is in order but for that
def cut(own, **env):
    for t in (1500, 3000, 5000, 5600, 6300, 11000, 12000, 23000, 45000, 91000, 700000, 1500000, 2500000):
        r = Run(f"play,wait:{t}", own=own, **env)
        heard, secs = t / 1000, r.memos[0].secs if r.memos else 0
        most = max(min(heard / 2, 44) + 7, heard / 14 + 3 if own else 0) if heard > 6.5 else heard
        r.must(f"after {heard} s: {secs:.1f} kept", heard - secs <= most and (not secs or len(r.memos[0].parts) == 1))
        wrong = [x for x in r.check.splitlines() if re.search("Bad|differ|shar|start|contain|cross", x)]
        if not r.must(f"after {heard} s: {wrong}", not [x for x in wrong if "FATs differ" not in x]): break
    return r
@both
def the_power_goes_away(): return cut(0)
@both
def the_power_goes_away_in_the_player(): return cut(1)


@both
def nearly_empty_battery():  # then it is made safe as often as at the beginning
    r = Run("play,wait:1800000,battery:720,wait:200000", own=1)
    return r.must("kept", len(r.memos) == 1 and 2000 - r.memos[0].secs < 46)


# what is left then can be played, up to its end; and if nothing had been written yet, the empty file goes away
@both
def what_was_cut_off_can_be_played():
    with tempfile.TemporaryDirectory() as d:
        for own in (0, 1):
            img = f"{d}/{own}.img"
            disk(img, own)
            r = Run("play,wait:30000", own=own, keep=img)
            secs = int(r.memos[0].secs)
            r.must("cut", not r.memos[0].whole and secs > 20)
            play = Run("wait:3500,play,wait:400,expect:nent=1,expect:text=Memos,play,wait:300,expect:text=Memo 1$,play,wait:700,expect:screen=100,expect:speaker,state,"
                       f"wait:{secs * 1000 - 2000},expect:speaker,wait:3000,expect:quiet", own=own, keep=img, ready="")
            r.bad += play.bad; r.out += play.out
            if not r.must(f"played {secs} s", f" of {secs} s" in play.out): return r
            disk(img, own)
            r = Run("play,wait:4000", own=own, keep=img)
            r.must("empty", len(r.files) == 1 and list(r.files)[0] == f"MEMO0001.{'MP3' if mp3() else 'WAV'}" and len(*r.files.values()) in (0, HEAD))
            again = Run("expect:text=Record$,play,wait:900,expect:text=Memo 1$,wait:8100,back,wait:900", own=own, keep=img).whole(8.5, 9.5)
            if not r or not again: return again if r else r
    return r


# Recordings of older versions: with a header of 44 bytes, with one of 4 KB, and both without a length, as after a power cut
@test
def older_recordings_can_be_played():
    def wav(secs, channels, head, cut):
        data = bytes(range(1, 241)) * (secs * RATE * channels // 120)
        size, most = (0, 0xffffff00) if head == 44 else (0xffffffff - head, 0xffffffff - 8)
        size, all = (size, most) if cut else (len(data), len(data) + head - 8)
        junk = b"JUNK" + struct.pack("<I", head - 52) + bytes(head - 52) if head > 44 else b""
        return b"RIFF" + struct.pack("<I", all & 0xffffffff) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, RATE, RATE * 2 * channels, 2 * channels, 16) + junk + b"data" + struct.pack("<I", size) + data
    files = {"memo0001.wav": wav(7, 1, 44, False), "memo0002.wav": wav(9, 1, 44, True), "Wave 88 1.wav": wav(11, 2, 4096, False), "Wave 88 2.wav": wav(6, 2, 4096, True)}
    with tempfile.TemporaryDirectory() as d:
        for own in 0, 1:
            img = f"{d}/{own}.img"
            disk(img, own, before=files)
            for n, w in files.items():
                Path(img + ".x").write_bytes(w)
                assert not sh("mcopy", "-o", "-i", img, img + ".x", f"::/REC/{n}").returncode
            r = Run("wait:3500,play,wait:400,expect:text=Memos,play,wait:300,expect:nent=4,expect:text=memo0001$,play,wait:900,expect:screen=100,state,"
                    "wait:7000,state,wait:9000,state,wait:11000,state,wait:6000,expect:quiet", own=own, keep=img, ready="")
            if not r.must("lengths", re.findall(r" of (\d+) s", r.out) == ["7", "9", "11", "6"]): return r
    return r


# both storages count for the number, and one that is taken never comes again
@both
def numbers():
    with tempfile.TemporaryDirectory() as d:
        disk(f"{d}/own.img", 1, before=("MEMO0007.WAV", "MEMO0002.MRK"))
        a = Run("play,wait:900,expect:text=Memo 8$,wait:2100,back,wait:900", before=("memo0003.wav", "LECT0005.WAV"), BUILTIN=f"{d}/own.img", BUILTIN_WRITE=0)
        kind = "MP3" if mp3() else "WAV"
        a.must("on the card", sorted(a.files) == ["LECT0005.WAV", f"MEMO0008.{kind}", "memo0003.wav"])
        b = Run("play,wait:900,expect:text=Memo 8$,wait:2100,back,wait:900", own=1, keep=f"{d}/own.img")
        a.bad += b.bad; a.out += b.out
        a.must("in the player", sorted(b.files) == ["MEMO0002.MRK", "MEMO0007.WAV", f"MEMO0008.{kind}"])
        c = Run("play,wait:900,expect:text=Memo 2$,wait:2100,back,wait:900", own=1, before=("MEMO0001.WAV", "MEMO0003.WAV", "MEMO9999.WAV"))
        a.out += c.out
        return a.must("after the last one", f"MEMO0002.{kind}" in c.files)


# what the power cut off in its first moments goes, and nothing else that has such a name: notes to a lecture, or another program's sound
@test
def only_what_is_empty_goes():
    files = {"MEMO0001.WAV": b"", "LECT0002.TXT": b"", "LECT0003.MP3": bytes(range(256)) * (HEAD // 256), "MEMO0004.MRK": b"0:00:01 MARK 1\n0" * (HEAD // 16)}
    with tempfile.TemporaryDirectory() as d:
        img = f"{d}/card.img"
        disk(img, before=files)
        for n, w in files.items():
            Path(img + ".x").write_bytes(w)
            assert len(w) in (0, HEAD) and not sh("mcopy", "-o", "-i", img, img + ".x", f"::/REC/{n}").returncode
        r = Run("play,wait:900,expect:text=Memo 5$,wait:3000,back,wait:900", keep=img)
        return r.must("what was there", {n: w for n, w in r.files.items() if n != "MEMO0005.WAV"} == {n: w for n, w in files.items() if n != "MEMO0001.WAV"})


@test
def the_player_can_only_be_read():  # as long as nothing may be written there (nand_writes)
    return Run("wait:300,expect:screen=12,expect:text=Insert an SD card$,play,wait:300,expect:screen=12,expect:text=Insert an SD card$,wait:2500,back,wait:300,expect:screen=11", own=1, ready=OPEN, BUILTIN_WRITE=None).must("no file", lambda r: not r.files)
@both
def other_file_systems_in_the_player():
    r = Run("play,wait:60000," + END, own=1, mb=2000, make=("mkfs.exfat", "-c", "32K")).whole(59, 60.5)
    if r: r = Run("play,wait:60000," + END, own=1, mb=200, make=("-F", "16", "-S", "1024", "-s", "4")).whole(59, 60.5)
    return r


def run(job):
    try: r = job[1]()
    except Exception as e: return job[0], False, repr(e)
    return job[0], bool(r), r


if __name__ == "__main__":
    want, bad = sys.argv[1:], 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 6))) as ex:
        for name, ok, r in ex.map(run, [j for j in JOBS if not want or any(w in j[0] for w in want)]):
            print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  {r}"), flush=True)
            bad |= not ok
    sys.exit(bad)
