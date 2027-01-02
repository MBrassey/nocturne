#!/usr/bin/env python3
"""The second picture of the music on Now playing (coverviz.c, docs/dev/visualizer.md): whether it shows what is heard, how VOL calls it up, that it is
kept, and that nothing around it changes. view_test.py [part of a check's name]
SEED=N: other tones, other moments"""
import math, os, random, subprocess, sys, tempfile, wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import kept

SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
only = sys.argv[1] if len(sys.argv) > 1 else ""
SEED = int(os.environ.pop("SEED", 1))
pool = ThreadPoolExecutor(int(os.environ.get("JOBS", 4)))
results = []
ENV = {**{k: v for k, v in os.environ.items() if k not in ("WALK", "CLOCK", "BUILTIN")}, "ASAN_OPTIONS": "detect_leaks=0", "BUILTIN_WRITE": "0"}
HZ = 44100
TOP, BOTTOM, LOWEST = 18, 121, 41.2034  # the field on the display, and the pitch of its lowest row: E1. A semitone is a row
COLUMN = 1152  # samples
STRIP = slice(66, 85)  # these rows are drawn at once: a picture may be taken in the middle of another one
NP = "wait:800,play,until:screen=1,wait:300,play,wait:500,play,until:screen=100,"  # Music, all songs, the first one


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


def row_of(hz): return BOTTOM - round(12 * math.log2(hz / LOWEST))


def tones(parts, hz=HZ):
    """[(seconds, pitch or 0, dB)]: one after the other, without a click between them"""
    out = []
    for secs, f, db in parts:
        t = np.arange(int(secs * hz)) / hz
        out.append(np.sin(2 * math.pi * f * t) * 10 ** (db / 20) * np.clip(np.minimum(t, secs - t) / .008, 0, 1))
    return np.concatenate(out)


def sound(path, x, hz=HZ):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(hz)
        w.writeframes(np.repeat(np.round(x * 32767).astype("<i2"), 2).tobytes())
    return path


def walk(songs, steps, words=None, **env):
    """songs: {name on the card: file}. Returns what the simulator says, its pictures, and what it kept. DRAW: a strip takes as long as on the player"""
    d = Path(tempfile.mkdtemp(dir=D))
    img = d / "card"
    subprocess.run(["truncate", "-s", "80M", img], check=True)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", img], check=True, capture_output=True)
    subprocess.run([SIM, img, "put", *(a for name, f in songs.items() for a in (f, "/Music/" + name))], check=True, capture_output=True, env=ENV)
    if words is not None:
        (d / "kept").write_bytes(np.array(kept.pack(words), "<u4").tobytes())
    r = subprocess.run(["nice", SIM, "card", steps], cwd=d, capture_output=True, text=True, timeout=1500, env={**ENV, "KEPT": "kept", "DRAW": "1300", **{k: str(v) for k, v in env.items()}})
    out = r.stdout + r.stderr
    if r.returncode or "FAILED" in out or "Sanitizer" in out or "runtime error" in out:
        raise AssertionError(out[-900:])
    shots = {f.stem: np.frombuffer(f.read_bytes()[-128 * 160 * 3:], np.uint8).reshape(160, 128, 3).astype(int) for f in sorted(d.glob("*.ppm"))}
    return out, shots, kept.unpack([int(w) for w in np.frombuffer((d / "kept").read_bytes()[:16], "<u4")])[1]


NEW = {"vol": 12, "alone": 1}  # nothing of it is asked at the first start
ON = {**NEW, "viz": 1}


def light(pic):
    """how bright the field is, from its lowest row up, without the faint points"""
    f = pic[TOP:BOTTOM + 1].sum(2)[::-1]
    return np.where(f > 150, f, 0)


def loudest(pic):
    """the brightest row of each column, or -1. If there are several, the middle of them"""
    return [int(np.median(np.flatnonzero(c == c.max()))) if c.any() else -1 for c in light(pic).T]


def runs(a, least):
    """the rows in which it stays for so many columns"""
    out = []
    for v in a:
        if out and v >= 0 and abs(out[-1][-1] - v) <= 1:
            out[-1].append(v)
        else:
            out.append([v])
    return [sorted(r)[len(r) // 2] for r in out if len(r) >= least and r[0] >= 0]


# ---------- what it shows ----------

def pitches(seed):
    """tones from the lowest to the highest row, in any order: each is where it belongs, for as long as it sounds. In the lowest rows, whose pitches
    lie closer together than such a short sound can tell, it may be the one after the next"""
    r = random.Random(seed)
    rows = r.sample(range(1, 103), 14)
    rows = [n for i, n in enumerate(rows) if not i or abs(n - rows[i - 1]) > 2]
    x = tones([(.4, LOWEST * 2 ** ((n + r.uniform(-.2, .2)) / 12), -12) for n in rows] + [(1, 0, 0)])
    _, shots, _ = walk({"a.wav": sound(D / f"p{seed}.wav", x)}, NP + "wait:2600,shot:a.ppm,wait:2500,shot:b.ppm", ON)
    seen = [runs(loudest(shots[k]), 9) for k in "ab"]
    there = [[*range(len(rows))][i:j] for i in range(len(rows)) for j in range(i + 1, len(rows) + 1)]
    for s in seen:
        if len(s) < 5 or not any(len(p) == len(s) and all(abs(rows[k] - v) <= 1 + (rows[k] < 6) for k, v in zip(p, s)) for p in there):
            return f"tones in the rows {rows}, light in {s}"
    return ""


def one_row(hz):
    """a pure tone is one line and not more: at half its light it is three rows wide at the most"""
    x = tones([(4, hz, -12)])
    _, shots, _ = walk({"a.wav": sound(D / f"o{hz}.wav", x)}, NP + "wait:2500,shot:a.ppm", ON)
    f = light(shots["a"])[:, 60:110]
    wide = (f > f.max(0) / 2).sum(0).max()
    return says(wide <= (3 if hz > 150 else 7), wide, "rows")


def loudness():
    """fainter tones have less light, down to none: 54 dB below the loudest there is nothing"""
    x = tones([(.5, 1000, db) for db in (-8, -20, -32, -44, -70)] + [(1, 0, 0)])
    _, shots, _ = walk({"a.wav": sound(D / "l.wav", x)}, NP + "wait:2300,shot:a.ppm", ON)
    f = shots["a"][row_of(1000) - 1:row_of(1000) + 2].sum(2).max(0)
    steps = [int(np.median(f[i:i + 8])) for i in range(32, 120, 8)]
    steps = steps[steps.index(max(steps)):]
    drops = [a - b for a, b in zip(steps, steps[1:])]
    return says(steps[0] > 500 and steps[-1] < 120 and min(drops) >= 0 and len({s // 40 for s in steps}) >= 4, steps)


def clicks():
    """drums are upright lines: a click is at most three columns wide where the treble is, and they are as far apart as they sound. None is missing,
    wherever in a piece of sound it falls"""
    x = np.zeros(int(HZ * 5.5))
    for k in range(11):
        x[int(HZ * .5 * k) + 2000 + SEED * 97 % COLUMN:][:40] = .7 * np.random.default_rng(SEED + k).choice([-1, 1], 40)
    _, shots, _ = walk({"a.wav": sound(D / "c.wav", x)}, NP + "wait:3600,shot:a.ppm", ON)
    treble = shots["a"][TOP:BOTTOM + 1][::-1][69:85]  # above 2.1 kHz, where the shortest spectra are; and drawn at once
    lit = (abs(treble - np.median(treble, 1, keepdims=True)).sum(2) > 9).mean(0) > .6
    at = [i for i in range(33, 128) if lit[i] and not lit[i - 1]]
    wide = [next(k for k in range(1, 20) if i + k > 127 or not lit[i + k]) for i in at]
    apart = [b - a for a, b in zip(at, at[1:])]
    return says(len(at) >= 4 and at[0] < 53 and at[-1] > 107 and max(wide) <= 3 and all(18 <= a <= 20 for a in apart), f"columns {at}, so wide: {wide}")


def sweep():
    """a tone that rises from the lowest to the highest row is one line without a step or a hole"""
    n = int(HZ * 3.3)
    f = LOWEST * 2 ** (np.arange(n) / n * 102 / 12)
    x = np.concatenate([np.sin(2 * math.pi * np.cumsum(f) / HZ) * .3, np.zeros(HZ)])
    _, shots, _ = walk({"a.wav": sound(D / "s.wav", x)}, NP + "wait:2700,shot:a.ppm", ON)
    line = [v for v in loudest(shots["a"])[33:122] if v >= 0]
    jumps = [b - a for a, b in zip(line, line[1:])]
    return says(len(line) > 60 and min(jumps) >= -2 and max(jumps) <= 4 and line[-1] - line[0] > 50, line)


def rate(hz, kind="wav"):
    """a tone is in the same row at every rate, and in every kind of file, however long their pieces are; the picture goes on"""
    f = random.Random(hz).choice([440, 1000, 2500])
    a = sound(D / f"r{hz}{kind}.wav", tones([(24, f, -10)], hz), hz)
    if kind != "wav":
        b = a.with_suffix("." + kind)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a, "-map_metadata", "-1", *{"wma": ["-c:a", "wmav2"], "m4a": ["-c:a", "aac"], "ogg": ["-c:a", "libvorbis"]}.get(kind, []), b], check=True)
        a = b
    secs = max(3.6, 60 * COLUMN / hz)  # the slower the rate the longer is a piece of the sound
    _, shots, _ = walk({"a." + kind: a}, NP + f"wait:{int(secs * 1000)},shot:a.ppm", ON)
    seen = loudest(shots["a"])[90:125]
    good = sum(abs(BOTTOM - v - row_of(f)) <= 1 for v in seen)
    return says(good >= 33, f"{f} Hz is row {BOTTOM - row_of(f)}, light in {seen}")


def flows():
    """picture by picture it moves to the left by whole columns, never back, about 38 in a second, and what has been drawn does not change"""
    r = random.Random(SEED)
    x = tones([(r.uniform(.05, .3), r.uniform(1950, 5200), r.uniform(-30, -6)) for _ in range(40)])
    _, shots, _ = walk({"a.wav": sound(D / "f.wav", x)}, NP + "wait:3500,film:f:30:50,wait:1700", ON)
    films = [light(shots[k])[STRIP] for k in sorted(shots)]
    steps = 0
    for a, b in zip(films, films[1:]):
        far = [k for k in range(5) if (a[:, 40 + k:112] == b[:, 40:112 - k]).all()]
        if not far:
            return "a picture that does not follow from the one before"
        steps += far[0]
    want = 30 * (len(films) - 1) / 1000 * HZ / COLUMN
    return says(abs(steps - want) <= 4, f"{steps} columns in {len(films) - 1} pictures, not {want:.0f}")


# ---------- how it is called up ----------

def plain(name="t.wav"): return {"a.wav": sound(D / name, tones([(20, 700, -12)]))}


def is_second(pic):
    """the line that says how much has been played is there only in the second one"""
    return pic[123].sum(1).min() > 40 and pic[117, 40:100].sum(1).max() < 120


def button():
    """each press of VOL shows the other one; held it does so once; it is kept for the next start"""
    out, shots, was = walk(plain("b.wav"), NP + "wait:600,shot:a.ppm,down,wait:900,shot:b.ppm,down,wait:900,shot:c.ppm,ladder:420,wait:1900,ladder:837,wait:500,shot:d.ppm,power,wait:900", NEW)
    seen = [is_second(shots[k]) for k in "abcd"]
    if seen != [False, True, False, True]:
        return f"after each press: {seen}"
    if was["vol"] != 12:
        return f"the volume is {was['vol']}"
    return says(was["viz"] == 1, "it was not kept")


def without_buttons():
    """without buttons for the volume M and VOL are those, until the song pauses"""
    out, shots, was = walk(plain("n.wav"), NP + "wait:600,down,wait:900,shot:a.ppm,play,wait:600,down,wait:700,shot:b.ppm,down,wait:700,shot:c.ppm,down,wait:300,play,wait:900,shot:d.ppm,down,wait:900,shot:e.ppm,power,wait:900", NEW, NOVOL=1)
    seen = [is_second(shots[k]) for k in "abcde"]
    if seen != [False, True, False, True, True]:
        return f"after each press: {seen}"
    return says(was["vol"] < 12 and was["viz"] == 1, was["vol"], was["viz"])


def file_too():
    """a card that has been in this player says it, too, after all else was forgotten"""
    d = Path(tempfile.mkdtemp(dir=D))
    sound(d / "a.wav", tones([(20, 700, -12)]))
    subprocess.run(["truncate", "-s", "80M", d / "card"], check=True)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", d / "card"], check=True, capture_output=True)
    subprocess.run([SIM, d / "card", "put", d / "a.wav", "/Music/a.wav"], check=True, capture_output=True, env=ENV)
    for steps in (NP + "wait:600,down,wait:900,power,wait:900,play,wait:2500", "wait:2500,play,wait:2500,shot:a.ppm"):
        r = subprocess.run(["nice", SIM, "card", steps], cwd=d, capture_output=True, text=True, timeout=1500, env=ENV)
        assert "done:" in r.stdout or "POWER OFF" in r.stdout, (r.stdout + r.stderr)[-400:]
    pic = np.frombuffer((d / "a.ppm").read_bytes()[-128 * 160 * 3:], np.uint8).reshape(160, 128, 3).astype(int)
    return says(is_second(pic), (r.stdout + r.stderr)[-300:])


def cannot_be_read():
    """if the part cannot be loaded, the first one is there, and all goes on"""
    out, shots, _ = walk(plain("x.wav"), NP + "wait:900,shot:a.ppm,down,wait:900,shot:b.ppm,down,wait:900,shot:c.ppm,back,wait:900,back,wait:900,play,wait:900,back,wait:300", ON, NOPROGRAM=1)
    return says(not any(is_second(s) for s in shots.values()) and " 0 gaps" in out, [is_second(s) for s in shots.values()], out[-200:])


# ---------- everything else stays ----------

AROUND = ("m,wait:900,shot:{0}menu.ppm,down,wait:300,next,wait:300,next,wait:300,next,wait:300,next,wait:600,shot:{0}row.ppm,back,wait:900,power,wait:900,shot:{0}off.ppm,back,wait:900,"
          "back,wait:900,shot:{0}list.ppm,back,wait:900,back,wait:900,shot:{0}home.ppm,down,wait:900,down,wait:900,shot:{0}low.ppm,play,wait:1200,shot:{0}page.ppm")


def around():
    """the song's menu, the question before it switches off, the lists, Home and the pages behind it are the same with both, pixel by pixel"""
    song = plain("g.wav")
    a, b = (walk(song, NP + "wait:2500," + AROUND.format(""), w)[1] for w in (NEW, ON))
    bad = {k: int((a[k] != b[k]).any(2).sum()) for k in a if (a[k] != b[k]).any()}
    # the time goes on, and the picture of the music on Home with it
    return says(len(a) == 7 and all(n < 400 for n in bad.values()) and not {"menu", "off", "row"} & set(bad), bad)


def again_and_again():
    """in and out, on and off, dark and light, in every order: no gap, nothing drawn wrong (REDRAW looks at each picture)"""
    r = random.Random(SEED)
    ways = ["down,wait:{}", "m,wait:{},back,wait:300", "back,wait:{},next,wait:500", "play,wait:{},play", "next,wait:{}", "power,wait:{},back", "down,wait:20,down,wait:{}", "back,wait:20,next,wait:{}"]
    steps = ",".join(r.choice(ways).format(r.choice([10, 60, 200, 700, 1500])) for _ in range(45))
    out, _, _ = walk({f"{k}.wav": sound(D / f"q{k}.wav", tones([(30, 300 * k, -12)])) for k in (1, 2, 3)}, NP + steps + ",wait:500", ON, REDRAW=1, DRAW=r.choice([1300, 9000]))
    return says(" 0 gaps" in out, out[-300:])


def over_the_library(seed):
    """a song of Find music, whose program lies in the same place: it takes that back when it has to write down the rest of a long list, and leaves it
    alone in a pause"""
    r = random.Random(seed)
    n, secs = r.choice([(20, 9), (300, 3), (700, 1)])
    song = sound(D / f"v{seed}.wav", tones([(secs, 500, -12)], 8000), 8000)
    ways = ["wait:{}", "play,wait:{},play", "down,wait:{}", "m,wait:{},back", "back,wait:{},play,until:screen=100", "next,wait:{}", "play,wait:1900,next,wait:{}", "play,wait:1900,down,wait:{},play"]
    steps = ",".join(r.choice(ways).format(r.choice([30, 400, 1700, 4000])) for _ in range(30))
    way = "wait:800,play,until:screen=1,wait:300,down,wait:300,play,wait:4000,play,wait:600,play,wait:600,play,until:screen=100,"
    out, _, _ = walk({f"{k:03}.wav": song for k in range(n)}, way + steps + ",wait:2000", ON, REDRAW=1)
    return says(" 0 gaps" in out, out[-300:])


for s in range(6):
    later(f"over the library {s + SEED}", lambda s=s: over_the_library(s + SEED))
    later(f"pitches {s + SEED}", lambda s=s: pitches(s + SEED))
for f in (90, 220, 1000, 4000, 12000):
    later(f"one row {f}", lambda f=f: one_row(f))
for go in (loudness, clicks, sweep, flows, button, without_buttons, file_too, cannot_be_read, around, again_and_again):
    later(go.__name__.replace("_", " "), go)
for hz in (8000, 11025, 16000, 22050, 32000, 48000, 88200, 96000):
    later(f"rate {hz}", lambda hz=hz: rate(hz))
for hz, kind in ((44100, "mp3"), (22050, "mp3"), (44100, "flac"), (96000, "flac"), (44100, "ogg"), (44100, "m4a"), (22050, "m4a"), (44100, "wma")):
    later(f"kind {kind} {hz}", lambda hz=hz, kind=kind: rate(hz, kind))

bad = 0
for r in results:
    name, wrong = r.result()
    bad += bool(wrong)
    print(f"FAIL  {name}: {wrong}" if wrong else f"ok    {name}", flush=True)
sys.exit(bad > 0)
