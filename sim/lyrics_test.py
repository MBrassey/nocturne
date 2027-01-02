#!/usr/bin/env python3
"""Lyrics in the simulator: hundreds of files against a reader written here from the description, damaged ones, and what is on the
screen while a song plays: at the right moment, after winding, at the end of a pause, from slow cards.
lyrics_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time. PICTURES=folder"""
import os
import random
import re
import subprocess

from cards import BYTE, D, ENV, SEED, SIM, card, coded, every, hard, own, run, settings, song, spoiled

TITLE_FIRST, LONG_OVER = 3000, 10000  # ms


def sung(lines, secs, at):
    """what is to be read at this time (ms) of a song so long; "-" = nothing"""
    timed, plain, offset = [], [], 0
    for line in lines:
        rest, times = line, []
        while m := re.match(r"\[([^\]]*)\]", rest):
            rest = rest[m.end():]
            if t := re.match(r"(\d+):(\d+)(?:[.:](\d+))?", m[1]):
                times.append(int(t[1]) * 60000 + int(t[2]) * 1000 + int(((t[3] or "") + "000")[:3]))
            elif t := re.match(r"offset:([+-]?\d+)", m[1]):
                offset = int(t[1])
        timed += [(t, rest) for t in times]
        if not line.startswith("[") and line.strip("\t\r\n"):
            plain.append(line)
    if not timed:
        timed = [(i * (secs * 1000 // len(plain)), x) for i, x in enumerate(plain)]
    t = at + offset
    now = max((x for x in timed if x[0] <= t), key=lambda x: x[0], default=(t, ""))  # of several the first
    if t < TITLE_FIRST or t >= now[0] + LONG_OVER:
        return "-"
    text = now[1].replace("\t", " ").replace("\\", "/").lstrip(" ").encode()[:255].decode(errors="ignore")
    return text or "-"


WORDS = "la na oh yeah love night day café naïve über müde — “quoted” … don’t 100 % (x2) любовь ночь 夜 歌 [live] back\\slash a:b 3:45".split(" ")


def words(r, most=9):
    return " ".join(r.choice(WORDS) for _ in range(r.randint(1, most)))


def stamp(r, ms):
    m, s, c = ms // 60000, ms // 1000 % 60, ms % 1000
    form = r.randrange(5)
    return f"[{m:02}:{s:02}" + ["", f".{c // 100}", f".{c // 10:02}", f".{c:03}", f":{c // 10:02}"][form] + "]"


def lyric(r, secs):
    """a file as they are found, more or less in order"""
    if r.random() < .15:  # without times
        return [r.choice(["", words(r), words(r), "[Chorus]"]) for _ in range(r.randint(1, 40))] + ["end"]
    lines, t = [], r.randrange(20000)
    while t < secs * 1000:
        again = [r.randrange(secs * 1000) for _ in range(r.choice([0, 0, 0, 1, 3]))]
        lines.append("".join(stamp(r, x) for x in r.sample([t, *again], len(again) + 1)) + r.choice(["", " ", "", "   "]) + r.choice(["", words(r), words(r), words(r), words(r, 60)]))
        t += r.choice([r.randrange(200), r.randrange(4000), r.randrange(4000), r.randrange(30000)])
    if r.random() < .3:
        r.shuffle(lines)
    tags = ["[ti:A title]", "[ar:Somebody]", "[length: 03:20]", "[by:x]", "", "a line without a time", "[Chorus]"]
    for _ in range(r.randrange(6)):
        lines.insert(r.randrange(len(lines) + 1) if r.random() < .3 else 0, r.choice(tags))
    if r.random() < .3:
        lines.insert(0, f"[offset:{r.choice(['', '+', '-'])}{r.choice([0, 5, 250, 1000, 12000])}]")
    return lines


def said(files, times, name, fs="fat32"):
    """what the player shows at these times, for every file: name -> list"""
    c, t = card(D / f"{name}.img", {f"/L/{f}.lrc": b for f, b in files.items()}, fs), D / f"{name}.times"
    t.write_text("\n".join(map(str, times)))
    p = subprocess.run(["nice", SIM, c, "lyrics", "/L", t], capture_output=True, env=ENV)
    out = p.stdout.decode(errors="replace").replace("\ufffd", "?")
    assert not p.returncode and "FAILED" not in out, (" / ".join(out[-300:].split("\n")) + p.stderr.decode(errors="replace"))[-900:]
    got, f = {}, None
    for line in out.split("\n")[:-1]:
        if m := re.fullmatch(r"lyrics (.*)\.lrc ([01])", line):
            f = got[m[1]] = [int(m[2])]
        else:
            f.append(line)
    c.unlink()
    return got


def reading(seed, n=120):
    r = random.Random(seed)
    want, files = {}, {}
    times = [0, 1, 2999, 3000, 3001, 2999, 3000, 1500] + [r.randrange(280000) for _ in range(150)]
    times += [t + d for t in r.sample(range(3000, 200000), 20) for d in (0, 1, 26, 52)]  # as it plays: on and on
    for i in range(n):
        secs = r.choice([30, 200, 250])
        lines = lyric(r, secs)
        want[f"{i:03}-{secs}"] = [1] + [sung(lines, secs, t) for t in times]
        files[f"{i:03}-{secs}"] = coded(r, lines)
    got = said(files, times, f"r{seed}")
    assert got.keys() == want.keys()
    for f in want:
        for t, a, b in zip([-1, *times], got[f], want[f], strict=True):
            assert a == b, (f, t, a, b, files[f][:300])
    return f"({n} files, {sum(x != '-' for w in want.values() for x in w[1:])} lines at {len(times)} moments)"


def damaged(seed, n=700):
    r = random.Random(seed)
    files = {f"{i:04}-{r.choice([0, 1, 200, 4000000, 4294967])}": spoiled(r, coded(r, lyric(r, 200))) for i in range(n)}
    files |= {"a0": b"", "a1": r.randbytes(100000), "a2": b"[" * 100000, "a3": b"[1:2]" * 20000 + b"x", "a4": b"[99999999999:99999999999.999999999999]x\n" * 99,
              "a5": b"[offset:-99999999999]\n[0:1]x", "a6": b"[0:1]x\n" * 18725, "a7": b"[0:1]x\n" * 18724, "a8-9": b"\n", "a9-9": b"[ti:x]"}
    got = said(files, [0, 3000, 2147483, 4000, 1 << 30] + [r.randrange(300000) for _ in range(40)], f"d{seed}")
    assert len(got) == len(files)
    assert [got[x][0] for x in ("a0", "a6", "a7", "a8-9", "a9-9")] == [0, 0, 1, 0, 0], "none, too long, just not, none, none"
    return f"({len(files)} files, {sum(g[0] for g in got.values())} with lyrics)"


# ---------- while a song plays ----------


def playing(name, lines, secs=40, on_card=1, cfg=None, sound=None, kind="mp3"):
    """a player with one folder of three songs, of which the first two have these lyrics; the first is to go on"""
    drive = "" if on_card else "1:"
    text = lines if isinstance(lines, bytes) else "\n".join(lines).encode()
    files = {f"{drive}/Music/A/Song {n}.{kind}": sound or song(n, secs) for n in (1, 2, 3)} | {f"{drive}/Music/A/Song {n}.lrc": text for n in (1, 2)}
    cfg = {"1:/A02OS.CFG": cfg or settings(BYTE[0, "all"], f"{drive}/Music/A/Song 1.{kind}")}
    b = own(D / f"{name}.own", {**cfg, **({} if on_card else files)}, 300 if sound and not on_card else 80)
    return card(D / f"{name}.img", files, "exfat", 100 if sound else 40) if on_card else "none", {"BUILTIN": b, "BUILTIN_WRITE": 0}


def shown(out, lines):
    """after each step `texts`: which of the lines, or the title, was written last, and all times of the song"""
    got = []
    for x in out.splitlines():
        if x.startswith("texts "):
            t = x[6:].strip("|").split("||")
            got.append(([y for y in t if y in lines or re.fullmatch(r"\d|Song \d", y)], [int(m[1]) * 60 + int(m[2]) for y in t if (m := re.fullmatch(r"(\d+):(\d\d)", y))]))
    return got


def moments(on_card, kind):
    """each line comes together with its second, or so much after it"""
    r = random.Random(f"{on_card}{kind}{SEED}")
    at = sorted(r.sample(range(3000, 27000, 10), 25))
    at = [t for i, t in enumerate(at) if not i or t - at[i - 1] > 150]
    lines = [f"[00:{t // 1000:02}.{t % 1000 // 10:02}]Line {i} of the song" for i, t in enumerate(at)]
    c, env = playing(f"m{on_card}{kind}", lines, 40, on_card, sound=None if kind == "mp3" else hard("flac", 40), kind=kind)
    out = run(c, "wait:3500,play" + ",texts,state" * 1000 + ",gaps:0", **env)
    first = {}
    for texts, ms in re.findall(r"^texts (.*)\n(\d+) ms", out, re.M):
        for y in texts.strip("|").split("||"):
            first.setdefault(y, int(ms))
    late = [first[f"Line {i} of the song"] - first[f"0:{t // 1000:02}"] - t % 1000 for i, t in enumerate(at)]
    assert len(late) > 15 and -130 <= min(late) and max(late) <= 130, late  # the screen is looked at every 90 ms
    return f"({len(late)} lines, {min(late)} to {max(late)} ms beside their second)"


def winding(on_card):
    """held keys, forwards and back: the line of the new place comes at once; and while it is paused"""
    r = random.Random(f"w{on_card}{SEED}")
    at = list(range(1500, 58000, 2500))
    lines = [f"[00:{t // 1000:02}.{t % 1000 // 10:02}]Line {i} of the song" for i, t in enumerate(at)]
    names = [x[10:] for x in lines]
    c, env = playing(f"w{on_card}", lines, 60, on_card)
    steps = ["fwd"] * 4 + [r.choice(["fwd", "fwd", "rwd", "play,wait:200,fwd,wait:200,play", "play,wait:200,rwd,wait:200,rwd,wait:200,play"]) for _ in range(36)]
    out = run(c, "wait:3500,play,wait:4000," + "".join(f"{s},wait:700,texts,state," for s in steps) + "gaps:0", **env)
    got, secs = shown(out, names), [int(m[1]) for m in re.finditer(r"^\d+ ms: \d (\d+) of", out, re.M)]
    assert len(got) == len(secs) == 40 and len(set(secs)) > 3, secs
    for s, (texts, _), t in zip(steps, got, secs, strict=True):
        may = {sung(lines, 60, x) for x in range(t * 1000, t * 1000 + 1000, 20)}
        assert (texts[-1] if texts[-1] in names else "-") in may, (s, t, texts, may)
    return f"(at {sorted(set(secs))} s)"


def menu():
    """the row is there only for a song that has lyrics, and switches them off for all"""
    lines = ["[00:01]One", "[00:03.5]Two", "[00:08]Three", "[00:20]"]
    c, env = playing("menu", lines, 30)
    last = "m,wait:300,m,wait:200,m,wait:300,"  # the second row from below
    run(c, "wait:3500,play,wait:1500,expect:notext=One,wait:2400,expect:text=Two$,"
           f"{last}expect:text=Lyrics$,play,wait:300,expect:text=Off$,back,wait:300,expect:text=1$,expect:notext=Two,wait:3000,expect:notext=Three,"
           f"next,wait:5000,expect:notext=Two,{last}play,wait:200,expect:text=On$,back,wait:300,expect:text=Two$,"
           "next,wait:300,forget,wait:4700,expect:notext=Two,m,wait:300,m,wait:300,expect:notext=Lyrics,expect:text=Show in folder$,expect:text=Delete song$,expect:text=Use as alarm$,gaps:0", **env)
    # the third has none: with the menu open the rows close up, and the chosen one stays the chosen one
    c, env = playing("menu2", lines, 9)
    run(c, "wait:3500,play,wait:300,next,wait:300,m,wait:300,m,wait:300,expect:sel=10,wait:10000,expect:screen=8,expect:sel=9,play,wait:300,expect:text=Are you sure?$,back,wait:9000,expect:screen=8,expect:sel=10,gaps:0", **{**env, "REDRAW": 1})


def paused():
    """nothing moves meanwhile, and a long line goes on from where it was"""
    lines = ["[00:03.5]A line that is much too long for this screen and has to move along with the song", "[00:09]Next"]
    c, env = playing("paused", lines, 30)
    out = run(c, "wait:3500,play,wait:5500,play,wait:300,texts,wait:20000,m,wait:300,back,wait:300,expect:text=A line that,play,wait:300,expect:text=A line that,wait:5000,expect:text=Next$,gaps:0", **{**env, "REDRAW": 1})
    assert "A line that" in out, out


def after_power():
    """the Power page over a song that plays, and over one that is paused: afterwards its lyrics go on, and its menu is as it was"""
    c, env = playing("power", ["[00:01]One", "[00:08]Two", "[00:20]Three"], 40)
    power = "ladder:560,wait:2300,ladder:837,wait:400,expect:text=Power off$,back,wait:700,"
    run(c, f"wait:3500,play,wait:3000,{power}wait:3500,expect:text=Two$,play,wait:400,{power}m,wait:300,m,wait:300,expect:text=Lyrics$,expect:on=Delete song$,"
           f"{power}expect:on=Delete song$,expect:text=Lyrics$,back,wait:300,play,wait:13000,expect:text=Three$,gaps:0", **{**env, "REDRAW": 1})


def errors(on_card):
    """the card fails now and then, for a moment: the lyrics go on"""
    at = range(4, 28, 2)
    c, env = playing(f"err{on_card}", [f"[00:{t:02}]Line {t} of the song" for t in at], 40)
    out = run(c, "wait:3500,play,wait:3300," + "".join(f"once:{k},wait:2000,texts," for k in range(1, 13)) + "state", **env)
    got = [t[0][-1] for t in shown(out, [f"Line {t} of the song" for t in at])]
    assert len(got) == 12 and sum(g.startswith("Line") for g in got) >= 11 and len(set(got)) > 8, got


def resumed(on_card):
    """in the middle of a song after switching on"""
    lines = [f"[00:{t:02}]Line {t} of the song" for t in range(1, 60, 3)]
    drive = "" if on_card else "1:"
    c, env = playing(f"res{on_card}", lines, 60, on_card, settings(0, f"{drive}/Music/A/Song 2.mp3", secs=32))
    out = run(c, "wait:3500,play,wait:900,texts,state,wait:3000,texts,gaps:0", **env)
    first, then = (re.sub(r".* / 3\|\|", "", x).split("||") for x in out.splitlines() if x.startswith("texts "))  # without Home
    assert first[0] == "Line 31 of the song" and "Song 2" not in first and "Line 34 of the song" in then, out  # not the title first


def searched(resumes):
    """nothing but damaged data for a while: where the song goes on, or at its beginning. The keys work, and then the lyrics are right"""
    whole, junk = song(1, 40), bytes(900000)
    at = len(whole) * 3 // 4 if resumes else 100
    c, env = playing(f"search{resumes}", ["[00:01]One", "[00:29]" + "A line that is much too long " * 3, "[00:33]Three"], sound=whole[:at] + junk + whole[at:],
                     cfg=settings(0, "/Music/A/Song 1.mp3", secs=30 * resumes, pos=(at + 1000) * resumes))
    out = run(c, "wait:3500,play" + ",wait:150,play,wait:150,texts,back,wait:150" * 3 + ",play,wait:6000,texts,state,gaps:0", **{**env, "REDRAW": 1})
    assert "playing" in out and ("Three" if resumes else "One") in out.splitlines()[-3], out


def large(kind, slow):
    """as long as it may be, a line twice a second, on a slow card, while a song plays that needs all there is"""
    lines = [f"[{t // 120:02}:{t // 2 % 60:02}.{t % 2 * 50:02}]" + "la " * 30 + str(t) for t in range(1150)]
    b = "\n".join(lines).encode()
    assert 110000 < len(b) < 1 << 17
    c, env = playing(f"large{kind}{slow}", b, sound=hard(kind), kind=kind)
    env |= {"SECTOR": 4000, "WRITE": 60000 if kind == "mp3" else 15000} if slow == "card" else {"DRAW": 14000} if slow == "drawing" else {}
    out = run(c, "wait:3500,play,wait:20000,texts,fwd,wait:900,fwd,wait:900,texts,m,wait:900,m,wait:900,back,wait:5000,back,wait:900,back,wait:3000,gaps:0", **env)
    assert out.count("la la la") > 20, out


def pictures():
    """for looking at: PICTURES=folder"""
    to = os.environ.get("PICTURES")
    if not to:
        return
    lines = ["[00:03.2]A short line", "[00:06]And one that is much too long for this small screen", "[00:12]Любовь и ночь, 夜の歌"]
    for theme in range(9):
        c, env = playing(f"pic{theme}", lines, 30, cfg=settings(1, "/Music/A/Song 1.mp3", theme=theme))
        shot = f"shot:{to}/lyrics{theme}"
        run(c, f"wait:3500,play,wait:1500,{shot}a.ppm,wait:2500,{shot}b.ppm,wait:2700,{shot}c.ppm,wait:2000,{shot}d.ppm," + "m,wait:300," * 4 + f"wait:100,{shot}e.ppm", **env)


tests = [(reading, s) for s in range(SEED * 100, SEED * 100 + 4)] + [(damaged, s) for s in range(SEED * 100, SEED * 100 + 2)]
tests += [(moments, 1, "mp3"), (moments, 0, "mp3"), (moments, 1, "flac"), (winding, 1), (winding, 0), (menu,), (paused,), (after_power,)]
tests += [(errors, 1), (resumed, 1), (resumed, 0), (searched, 0), (searched, 1)]
tests += [(large, k, s) for k in ("mp3", "flac") for s in ("", "card", "drawing")] + [(pictures,)]

if __name__ == "__main__":
    every(tests)
