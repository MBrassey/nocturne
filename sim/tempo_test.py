#!/usr/bin/env python3
"""Playing faster and slower. First the sound, through the real player (fuzz.c): the pitch stays, nothing clicks, nothing is
missing, at every rate and speed. Then the player as a whole (sim.c): its menu, the clock, gaps, repeating a part.
tempo_test.py [part of a name]...   JOBS=4 OWN=1"""
import array
import itertools
import math
import os
import random
import re
import subprocess
from pathlib import Path
import ape
import device
import fat
from device import D, ENV, HERE, HOME, OPTIONS, PART, SONG, check, pack, pitch, sh
from device import SPEED as ROW
from edges import numbers, places_of, without_silence
from rows import IN_SONG, RECORDER
from rows import ROW as ROW_OF

SPEED = {1: 1.25, 2: 1.5, 3: 1.75, 4: 2, 5: .75, 0: 1}  # what set.speed stands for (player.h)
RATES = 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000


# ---------- the sound ----------

def wav(name, s, hz, channels=2):
    return device.wav(D / name, s, hz, channels)


def play(song, speed, **env):
    """what the player makes of a file: left and right"""
    out = D / f"{song.name}-{speed}-{'-'.join(env.values()).replace(' ', '_')}.pcm"
    p = subprocess.run([HERE / "fuzz", "0", "1", song], capture_output=True, text=True, env={**ENV, "PCM": str(out), "SPEED": str(speed), **env})
    assert not p.returncode, (p.stdout + p.stderr)[-500:]
    b = array.array("h", out.read_bytes())
    out.unlink()
    return b[::2], b[1::2]


def sine(f, hz, secs, amp=12000):
    return [round(amp * math.sin(2 * math.pi * f * i / hz)) for i in range(int(hz * secs))]


def twice(s):
    return [x for x in s for _ in (0, 1)]


def bend(s):
    return max(abs(s[i - 1] - 2 * s[i] + s[i + 1]) for i in range(1, len(s) - 1))


def levels(s, n):
    return [math.sqrt(sum(x * x for x in s[i:i + n]) / n) for i in range(0, len(s) - n, n)]


for hz in RATES + (88200, 96000):
    @check(f"tones, {hz} Hz")
    def tones(hz=hz):
        real = hz // 2 if hz > 64000 else hz
        for f, channels in (110, 1), (440, 2), (1234, 2), (real * .31, 1):
            s = sine(f, hz, 1.5)
            song = wav(f"tone{hz}-{f:.0f}.wav", s if channels == 1 else twice(s), hz, channels)
            for speed, x in SPEED.items():
                left, right = play(song, speed)
                assert left == right, "the channels differ"
                assert abs(len(left) * x - len(s) * real / hz) < .06 * real, f"{len(left)} samples of {len(s)} at {x}"
                got, n = pitch(left, real), real // 40
                assert abs(got / f - 1) < .004, f"{f} Hz became {got:.1f} at {x}"
                calm = left[n:-n]
                assert bend(calm) < 12000 * (2 * math.sin(math.pi * f / real)) ** 2 * 1.35 + 6, f"a click in {f:.0f} Hz at {x}: {bend(calm)}"
                loud = levels(calm, n)
                assert min(loud) > .93 * 8485 and max(loud) < 1.05 * 8485, f"{f:.0f} Hz at {x}: {min(loud):.0f} to {max(loud):.0f}"
        return "4 tones at 6 speeds"

for hz in RATES:
    @check(f"every sample from its place, {hz} Hz")
    def places(hz=hz):
        n = int(hz * 4.3) + 17
        song, worst = wav(f"numbers{hz}.wav", numbers(n), hz), 0
        for speed, x in SPEED.items():
            at = places_of(*play(song, speed))
            if not speed:
                assert at == list(range(n)), "not as it was"
                continue
            assert at[0] == 0 and at[-1] == n - 1, f"from {at[0]} to {at[-1]} of {n} at {x}"
            exact = [i for i in range(1, len(at)) if at[i] == at[i - 1] + 1]  # the others are faded
            assert len(exact) > .48 * len(at), f"only {len(exact) / len(at):.0%} are as they were"
            off = max(abs(at[i] - i * x) for i in exact) / hz
            worst = max(worst, off)
            assert off < .06, f"{off * 1000:.0f} ms off the right place at {x}"
        return f"exact at 1x, never more than {worst * 1000:.0f} ms off at the others"


@check("a rising tone")
def rising():
    hz, secs, a, b = 44100, 6, 200, 3000
    s = [round(9000 * math.sin(2 * math.pi * (a * t + (b - a) * t * t / 2 / secs))) for t in (i / hz for i in range(hz * secs))]
    song, n, worst = wav("rising.wav", twice(s), hz), hz // 25, 0
    for speed, x in SPEED.items():
        left, _ = play(song, speed)
        for i in range(n, len(left) - 2 * n, n):
            want = a + (b - a) * (i + n / 2) / hz * x / secs
            worst = max(worst, abs(pitch(left[i:i + n], hz) - want))
    assert worst < 60, f"{worst:.0f} Hz off"
    return f"within {worst:.0f} Hz"


@check("beats")
def beats():
    hz, rng = 32000, random.Random(3)
    s = [0] * (hz * 6)
    for k in range(20):
        for i in range(hz // 20):
            s[hz // 10 + k * hz * 7 // 25 + i] = round(rng.uniform(-15000, 15000) * (1 - i * 20 / hz))
    song, weak = wav("beats.wav", twice(s), hz), 1
    for speed, x in SPEED.items():
        left, _ = play(song, speed)
        loud = levels(left, hz // 200)
        on = [i / 200 for i in range(10, len(loud)) if loud[i] > 1500 and max(loud[i - 10:i]) < 1500]
        assert len(on) == 20, f"{len(on)} of 20 beats at {x}"
        off = max(abs(t * x - (.1 + k * .28)) for k, t in enumerate(on))
        assert off < .05, f"{off * 1000:.0f} ms off at {x}"
        top = [max(loud[round(t * 200):round(t * 200) + 10]) / 8300 for t in on]
        assert min(top) > .25 and sum(top) > 20 * .55, f"weak at {x}: {min(top):.0%}, {sum(top) / 20:.0%} on average"
        weak = min(weak, min(top))
    return f"20 of 20 at each speed, in time, the weakest with {weak:.0%}"


@check("loud, silent and opposite")
def extremes():
    hz, rng = 44100, random.Random(5)
    for what, s in {"silence": [0] * hz, "top": [32767] * hz, "bottom": [-32768] * hz}.items():
        for speed in SPEED:
            left, right = play(wav(f"{what}.wav", twice(s), hz), speed)
            slope = next(i for i, x in enumerate(left) if x == s[0])  # it comes out of silence within 15 ms, and never by a step
            assert left == right and set(left[slope:]) == {s[0]} and slope < hz * .016, (what, slope)
            assert all(abs(b) >= abs(a) and abs(b - a) <= 513 for a, b in zip([0, *left], left[:slope + 1])), what
    for what, s in {"full tone": sine(330, hz, 2, 32767), "noise": [rng.choice((-32768, 32767)) for _ in range(hz)], "steps": [32767 if i // 100 & 1 else -32768 for i in range(hz)]}.items():
        song = wav(f"{what}.wav", [x for v in s for x in (v, max(-v, -32768) if v > -32768 else 32767)], hz)
        for speed in SPEED:
            left, right = play(song, speed)
            assert all(-2 <= a + b <= 1 for a, b in zip(left, right)), f"{what}: the channels came apart"
            if what == "full tone":
                assert bend(left[1000:-1000]) < 32767 * (2 * math.sin(math.pi * 330 / hz)) ** 2 * 1.35 + 6, "it went over the top"
    return "nothing turns over, the channels stay together"


@check("very short songs")
def short():
    rng = random.Random(7)
    for hz in 8000, 44100, 48000:
        for n in 1, 2, 3, 100, hz // 320 * 8 - 1, hz // 320 * 8, hz // 320 * 8 + 1, 1151, 1152, 1153, 2305, 5000:
            s = [rng.randrange(-20000, 20000) for _ in range(2 * n)]
            song = wav(f"short{hz}-{n}.wav", s, hz)
            for speed, x in SPEED.items():
                left, right = play(song, speed)
                if not speed or n <= hz // 320 * 6:
                    assert (list(left), list(right)) == (s[::2], s[1::2]), f"{n} samples changed at {x}"
                assert left[0] == s[0] and left[-1] == s[-2], f"{n} samples lost an end at {x}"
                assert abs(len(left) * x - n) < .06 * hz, f"{len(left)} of {n} at {x}"
    return "1 to 5000 samples"


for kind in ".wav", ".ogg", ".wma":  # the last two leave one buffer less
    @check(f"changing on the way, {kind}")
    def change(kind=kind):
        hz, f = 44100, 523
        song = wav(f"change{kind}.wav", twice(sine(f, hz, 14)), hz)
        if kind != ".wav":
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", song, "-b:a", "192k", song.with_suffix(kind)], check=True)
            song = song.with_suffix(kind)
        plain, _ = play(song, 0)
        most = 6 + 1.35 * bend(plain[2500:-2500])
        for speeds in "402153", "0", "1", "50", "0400", "0040", "00004", "31":
            for alone in {}, {"ALONE": "1"}:
                left, right = play(song, speeds, **alone)
                assert left == right
                assert bend(left[2500:-2500]) < most, f"a click with {speeds}"
                assert abs(pitch(left, hz) / f - 1) < .002
                if speeds[-1] == "0":  # to the last bit again
                    assert left[-hz:] == plain[-hz:], "not as it was after going back to 1x"
        return "no click, and as it was after going back"


@check("damaged near the end")
def damaged():
    """The decoder passes over a damaged frame with all that is in memory, and goes on behind it: that is not the end of the song, even if
    the file has been read to its end by then. So it sounds the same whenever its pieces are made. These are read on for the last time while
    the decoder is at the damage, or just before."""
    r = random.Random(5)
    x = [round(9000 * math.sin(i / 20) + r.uniform(-6000, 6000)) for i in range(2 * 9800)]
    song = D / "damaged.ape"
    for n, back in (9300, 5000), (9600, 6500), (9700, 6500), (9800, 6500):
        b = bytearray(ape.ape(x[:2 * n], 44100, per=2000))
        b[-back] ^= 0x55
        song.write_bytes(b)
        for speed in 2, 3, 4:
            assert play(song, speed) == play(song, speed, ALONE="1"), f"{n} samples, {SPEED[speed]}x: depends on when its pieces are made"


@check("winding")
def winding():
    hz = 22050
    n = hz * 20
    song = wav("wind.wav", numbers(n), hz)
    to = [15, 3, 19, 0, 8, 1]
    for speed, x in SPEED.items():
        at = places_of(*play(song, speed, PLACES=" ".join(map(str, to))))
        jumps = [i for i in range(1, len(at)) if abs(at[i] - at[i - 1]) > hz // 5]
        assert [at[i] for i in jumps] == [t * hz for t in to], f"{jumps} at {x}"
    return "at once, and nothing of the old place"


def fft(x):
    n = len(x)
    if n == 1:
        return x
    a, b = fft(x[::2]), fft(x[1::2])
    t = [complex(math.cos(2 * math.pi * k / n), -math.sin(2 * math.pi * k / n)) * b[k] for k in range(n // 2)]
    return [p + q for p, q in zip(a, t)] + [p - q for p, q in zip(a, t)]


@check("like atempo of ffmpeg")
def reference():
    """a voice made of pulses and three formants that glide; both must have the same colours at the same time"""
    hz, secs, rng = 16000, 5, random.Random(11)
    x, phase = [0.0] * (hz * secs), 0
    for i in range(len(x)):
        t = i / hz
        phase += (130 + 45 * math.sin(2.1 * t) + 10 * math.sin(31 * t)) / hz
        voiced = math.sin(4.7 * t) > -.5
        x[i] = (phase >= 1) * 1.0 if voiced else rng.uniform(-.05, .05)
        phase %= 1
    for low, high, rate, r in (300, 750, 3.1, .985), (900, 2200, 2.3, .98), (2300, 3100, 1.7, .97):
        a = b = 0.0
        for i in range(len(x)):
            f = low + (high - low) * (.5 + .5 * math.sin(rate * i / hz))
            a, b = x[i] + 2 * r * math.cos(2 * math.pi * f / hz) * a - r * r * b, a
            x[i] = a
    top = max(map(abs, x))
    song = wav("voice.wav", [round(20000 * v / top) for v in x], hz, 1)

    def colours(s):
        w = [.5 - .5 * math.cos(2 * math.pi * i / 512) for i in range(512)]
        rows = []
        for i in range(0, len(s) - 512, 320):
            p = [abs(v) ** 2 for v in fft([a * b for a, b in zip(s[i:i + 512], w)])[:256]]
            rows.append([math.log(sum(p[k:k + 8]) + 1e5) for k in range(0, 192, 8)])
        return rows

    def alike(a, b):
        a, b = zip(*[(p, q) for r, s in zip(a, b) for p, q in zip(r, s)])
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        return sum((p - ma) * (q - mb) for p, q in zip(a, b)) / math.sqrt(sum((p - ma) ** 2 for p in a) * sum((q - mb) ** 2 for q in b))

    got = []
    for speed, f in SPEED.items():
        if not speed:
            continue
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", song, "-af", f"atempo={f}", "-f", "s16le", "-"], check=True, capture_output=True).stdout
        got.append(alike(colours(play(song, speed)[0]), colours(array.array("h", out[:len(out) & ~1]))))
    assert min(got) > .9, got
    return "alike to " + ", ".join(f"{g:.3f}" for g in got)


# ---------- the whole player ----------

def player(name, songs, own="OWN" in os.environ):
    """with these on a card, or (OWN=1: all of them) in itself and no card"""
    return device.Player(re.sub(r"\W+", "-", name), **{"own" if own else "card": songs})


def times(out):
    """what `state` said: (ms, second of the song)"""
    return [(int(a), int(b)) for a, b in re.findall(r"^(\d+) ms: .*?(\d+) of \d+ s", out, re.M)]


def faster(n):
    """from the song on show and back to it"""
    return OPTIONS + ROW + "play,wait:300," * n + "back,wait:500,expect:screen=100,"


OFF = "power,wait:900,play,wait:3000"
WAKE = "voldn,volup,wait:200,"  # the display may be dark


def slowly(steps, times):
    return re.sub(r"wait:(\d+)", lambda m: f"wait:{round(int(m[1]) * times)}", steps)


def heard(name, last=False):
    """left and right of all that was heard; last: the last song has come to its end"""
    b = (D / name).read_bytes()
    b = array.array("h", without_silence(b) if last else b)
    (D / name).unlink()
    return b[::2], b[1::2]


def tone(name, secs, f=441, hz=44100, start=0):
    return wav(name, twice([round(9000 * math.sin(2 * math.pi * f * (start * hz + i) / hz)) for i in range(int(secs * hz))]), hz)


@check("the song's options")
def options():
    p = player("options", {"/Music/A/1.wav": tone("o.wav", 100)})
    name = "1x", "1.25x", "1.5x", "1.75x", "2x", "0.75x"
    p.on(SONG + "expect:notext=x$," + OPTIONS + ROW + "expect:text=1x$," + "".join(f"play,wait:300,expect:screen=8,expect:text={name[n % 6]}$," for n in range(1, 9))
         + "back,wait:500,expect:screen=100,expect:text=1.5x$," + HOME + "back,wait:500,expect:screen=100,expect:text=1.5x$," + faster(4) + "expect:notext=x$,gaps:0")
    return "six speeds, and a sign while it is not 1x"


@check("the clock")
def clock():
    p, got = player("clock", {"/Music/A/1.wav": tone("c.wav", 200)}), []
    for n, x in SPEED.items():
        (t, a), (u, b) = times(p.forget().on(SONG + faster(n) * (n > 0) + "wait:500,state,wait:40000,state,gaps:0,expect:speaker"))
        got.append((b - a) / (u - t) * 1000)
        assert abs(got[-1] - x) < .03, f"{got[-1]:.3f} instead of {x}"
    return " ".join(f"{g:.2f}" for g in got)


@check("an album without a gap")
def album():
    f, secs = 441, 7  # so that no song ends while the speed is saved
    p = player("album", {f"/Music/A/{k}.wav": tone(f"a{k}.wav", secs, f, start=k * secs) for k in range(4)})
    for n, x in SPEED.items():
        out = p.forget().on(SONG + faster(n) * (n > 0) + f"wait:{round(4 * secs / x + 2) * 1000},state,gaps:0,expect:quiet", PCM=str(D / "album.pcm"))
        assert "stopped" in out, out
        left, right = heard("album.pcm", last=True)
        s = left[-round((3 * secs + .5) * 44100 / x):-100]  # from the first song's last second, or so
        assert left == right and bend(s) < 9000 * (2 * math.sin(math.pi * f / 44100)) ** 2 * 1.35 + 6, f"a click at {x}: {bend(s)}"
        assert abs(pitch(s, 44100) / f - 1) < .002 and min(levels(s, 441)) > .9 * 6364, f"not in one go at {x}"
    return "one tone through four songs at each speed"


@check("which songs it is for")
def whose():
    songs = {"/Music/A/1.wav": tone("w.wav", 100), "/Music/A/2.wav": D / "w.wav", "/Music/B/1.wav": D / "w.wav"}
    off, on = HOME + OFF, "expect:screen=0,play,wait:1500,expect:screen=100,"
    for p in player("whose", songs), player("whose own", songs, own=True):
        out = p.on(SONG + faster(2) + "next,wait:900,expect:text=1.5x$,back,wait:300,back,wait:300,expect:screen=1,"
                   "next,wait:200,play,wait:300,play,wait:900,expect:screen=100,expect:notext=x$,state,wait:10000,state," + faster(3) + off)
        (t, a), (u, b) = times(out)
        assert 9 <= b - a <= 11 and "POWER OFF" in out, out
        # the same song after it was switched on, and its folder; not another one
        p.on(on + "expect:text=1.75x$,back,wait:300,play,wait:600,expect:text=1.75x$,back,wait:300,back,wait:300,prev,wait:200,play,wait:300,play,wait:900,expect:screen=100,expect:notext=x$")
    p = device.Player("whose-nowhere", own=songs, writes=False)  # only the clock's registers know it
    assert "POWER OFF" in p.on(SONG + faster(5) + off)
    p.on(on + "expect:text=0.75x$")
    return "the folder's, also after switching off; another one begins at 1x"


def between(name, **env):
    """A song at 2x, a memo of five seconds that is recorded and played, and the song again, which has to be fast then. Also all that was heard"""
    p = player(name, {"/Music/A/1.wav": tone(name + ".wav", 100)}, own=False)
    out = p.on(SONG + faster(4) + slowly(HOME + "next,wait:120," * 3 + RECORDER, 2) + "wait:1300,expect:screen=12,play,wait:5000,expect:screen=4,back,wait:900,expect:text=Memo 1$,play,wait:7000,"
               "expect:quiet,back,wait:300,back,wait:300,back,wait:500,expect:screen=0,play,wait:900,expect:screen=100,expect:text=2x$,state,wait:5000,state,gaps:0", PCM=str(D / f"{name}.pcm"), **env)
    (t, a), (u, b) = times(out)
    left, right = heard(f"{name}.pcm")
    assert left == right and 9 <= b - a <= 11, f"{b - a} s of the song in {u - t} ms"
    return p, left


@check("a memo in between")
def memo():
    """played as it was spoken, and the song after it fast again. As WAV, so that every number that the microphone heard comes back"""
    _, left = between("memo", MIC="1", QUALITY="2")
    steps = [0] + [i for i in range(1, len(left)) if (left[i] - left[i - 1]) & 0xffff != 1] + [len(left)]
    whole = max(b - a for a, b in zip(steps, steps[1:]))
    assert whole > 4.5 * 24000, f"{whole} samples in one go"
    return f"{whole / 24000:.1f} s in one go"


@check("a memo as MP3 in between")
def memo_mp3():
    """the same: what is heard is what the file has at 1x, sample for sample"""
    p, left = between("memo-mp3", MIC="2", QUALITY="0")
    sh("mcopy", "-i", p.card, "::/REC/MEMO0001.MP3", D / "memo.mp3")
    alone = play(D / "memo.mp3", 0)[0]
    whole = alone[2400:-2400]  # without the tenths of a second in which it fades in and out
    assert len(whole) > 4.5 * 24000 and max(levels(whole, 2400)) > 500 and left.tobytes().find(whole.tobytes()) > 0, f"{len(alone)} samples in the file, of {len(left)} that were heard"
    return f"{len(whole) / 24000:.1f} s in one go"


# ---------- a part over and over ----------

def scale(name, secs, **k):
    """each second has a tone of its own"""
    s, phase = [], 0
    for i in range(round(secs * 44100)):
        phase += 2 * math.pi * (300 + 50 * (i // 44100)) / 44100
        s.append(round(9000 * math.sin(phase)))
    song = wav("scale" + name + ".wav", twice(s), 44100)
    if name.endswith("ape"):
        return pack(song, D / name, "level=1000")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", song, *sum((["-" + a, v] for a, v in k.items()), []), D / name], check=True)
    return D / name


def seconds(name):
    """the seconds of the scale that were heard, one after the other"""
    left, _ = heard(name)
    got, n = [], 2205
    for i in range(0, len(left) - 2 * n, n):
        a, b = ((pitch(s, 44100) - 300) / 50 if max(s) > 6000 else -9 for s in (left[i:i + n], left[i + n:i + 2 * n]))
        if abs(a - round(a)) < .1 and abs(b - a) < .1 and got[-1:] != [round(a)]:
            got.append(round(a))
    return got


def rounds(got):
    """where it went back: the beginning, then each time what was heard"""
    cuts = [0] + [i for i in range(1, len(got)) if got[i] < got[i - 1]] + [len(got)]
    return [got[a:b] for a, b in zip(cuts, cuts[1:])]


MARK = "voldn,volup,wait:200,state,m,state,wait:300,expect:screen=8,"  # a second may end while the key goes down
AGAIN = MARK + f"expect:sel={IN_SONG['part']},"  # the highlight is on that row by itself
KINDS = {"steady.mp3": {"b:a": "128k"}, "varying.mp3": {"q:a": "4"}, "old.mp2": {}, "voice.flac": {}, "book.m4a": {"movflags": "+faststart"}, "raw.aac": {}, "free.ogg": {}, "old.wma": {}, "small.ape": {}, "plain.wav": {}}


for kind, k in KINDS.items():
    @check(f"repeating a part, {kind}")
    def part(kind=kind, k=k):
        """until it is stopped; and one until the song's end, whatever that looks like: the next song never comes"""
        song = scale("part-" + kind, 40, **k)
        p = player("part-" + kind, {"/Music/A/1" + song.suffix: song, "/Music/A/2" + song.suffix: song}, own=kind == "book.m4a")
        out = p.on(SONG + "expect:text=1 / 2$,wait:3000," + MARK + PART + "expect:text=Repeat part$,play,wait:700,expect:screen=100,expect:text=At its end: \ue004,wait:3500,"
                   + AGAIN + "expect:text=Repeat to here$,play,wait:22000," + AGAIN + "expect:text=Stop repeating$,play,wait:700,expect:text=1 / 2$,wait:10000,gaps:0", PCM=str(D / f"part{kind}.pcm"))
        a, a2, b, b2, *_ = (t for _, t in times(out))
        first, *again, last = [[s for s in r if s >= 0] for r in rounds(seconds(f"part{kind}.pcm"))]
        assert first[0] == 0 and len(again) > 1 and all(r == again[0] for r in again) and again[0][0] == last[0] and last[-1] > max(first), (first, again, last)
        assert a - 1 <= again[0][0] <= a2 and b <= again[0][-1] <= b2 + 1, (a, a2, b, b2, again)
        song, other = scale("end-" + kind, 13.9, **k), wav(f"other{kind}.wav", sine(2000, 44100, 20), 44100, 1)
        data = song.read_bytes()
        for how, d in {"whole": data, "cut": data[:-300], "more": data + b"TAG" + bytes(125) + b"nothing" * 300}.items():
            song.write_bytes(d)
            p = player(f"end-{kind}-{how}", {"/Music/A/1" + song.suffix: song, "/Music/A/2.wav": other})
            out = p.on(SONG + "wait:3000," + MARK + PART + "play,until:text=0:11$,wait:2100,state,m,wait:100,play,wait:30000", PCM=str(D / f"end{kind}.pcm"))
            a, a2, b = (t for _, t in times(out))
            first, *again, last = [[s for s in r if s >= 0] for r in rounds(seconds(f"end{kind}.pcm"))]
            assert b == 13 and len(again) > 1 and all(r == again[0] for r in again) and a - 1 <= again[0][0] <= a2 and again[0][-1] == 13 and last == again[0][:len(last)], (how, a, b, first, again, last)


def unreadable(img, path, at, secs, whole):
    """HOLE= or NANDHOLE= for so many seconds of that file, which lasts so long, from this one on. A page of the built-in storage has 16 KB at most"""
    v = fat.Volume(fat.Sparse(img))
    e = next(e for e in v.tree() if e.path == path)
    first, sectors = (e.size * n // whole // 512 for n in (at, secs))
    return f"{(v.base + v.at(v.chain(e.start, e.whole, e.size)[first * 512 // v.size]) + first * 512 % v.size) // 512}+{min(sectors, 32) if secs == 1 else sectors}"


for kind, k in ((n, k) for n, k in KINDS.items() if n != "raw.aac"):  # nothing says how long that one is: so it is read from end to end before it can begin
    @check(f"a place that nobody can read, {kind}")
    def damaged_place(kind=kind, k=k):
        """the song goes on behind it, and after that the next one comes. That one comes soon if the place is very long"""
        song, own = scale("hole-" + kind, 40, **k), kind in ("book.m4a", "voice.flac", "steady.mp3")
        other = wav(f"next{kind}.wav", sine(5000, 44100, 20), 44100, 1)
        most, said = 8 if kind in ("voice.flac", "free.ogg") else 4, []  # what is looked for in the file may lead there once more
        for secs in 1, 16:
            p = player(f"hole-{kind}-{secs}", {"/Music/A/1" + song.suffix: song, "/Music/A/2.wav": other}, own=own)
            hole = unreadable(p.own if own else p.card, "/Music/A/1" + song.suffix, 20, secs, 40)
            p.on(SONG + "expect:text=1 / 2$,wait:12000," + WAKE + ("expect:text=1 / 2$,wait:31000," if secs == 1 else "wait:20000,") + WAKE + "expect:text=2 / 2$,state",
                 PCM=str(D / f"hole{kind}.pcm"), **{"NANDHOLE" if own else "HOLE": hole})
            got = [s for s in seconds(f"hole{kind}.pcm") if 0 <= s < 40]
            lost = sorted(set(range(40)) - set(got))
            assert got == sorted(got) and got[:14] == list(range(14)), (secs, got)  # the rate is not the same everywhere
            if secs == 1:
                assert 0 < len(lost) <= most and lost == list(range(lost[0], lost[-1] + 1)) and got[-1] == 39, got
            else:
                assert not set(got) & set(range(24, 35)), got
            said.append(len(lost))
        return f"{said[0]} s are missing of a long song, or {said[1]}"


@check("repeating a part, only from some places")
def rough():
    """Monkey's Audio at its highest level can go on every seven seconds: then from there, but around and around all the same"""
    (D / "rough.ape").write_bytes(ape.ape([0] * 2 * 294912, 44100, level=4000, per=294912, times=14))
    p, off = player("rough", {"/Music/A/1.ape": D / "rough.ape", "/Music/A/2.wav": tone("rough.wav", 5)}), []
    for a, b in (7, 3), (11, 4), (11, 1):
        out = p.forget().on(SONG + f"wait:{a}000," + MARK + PART + f"play,wait:{b}000," + AGAIN + "play," + "wait:400,state," * 90 + "gaps:0")
        (_, begin), _, _, (_, end), *loop = times(out)
        back = [u for (_, t), (_, u) in zip(loop, loop[1:]) if u < t]
        assert len(back) > 2 and max(back) - min(back) < 2 and max(t for _, t in loop) <= end + 1 and begin - 7 <= back[0] <= begin + 4, (begin, end, loop)
        off.append(f"{back[0] - begin:+}")
    return f"{', '.join(off)} s"


@check("a part and everything else")
def around():
    song = scale("around.wav", 40)
    p = player("around", {"/Music/A/1.wav": song, "/Music/A/2.wav": song})
    begin, end = MARK + PART + "play,wait:400,", AGAIN + "play,wait:500,"  # shorter than a step when winding

    def on(steps, repeats=0, mark=0):
        out = p.forget().on(SONG + "wait:3000," + steps + ",gaps:0", PCM=str(D / "around.pcm"))
        t, r = [t for _, t in times(out)][mark:], [[s for s in r if s >= 0] for r in rounds(seconds("around.pcm"))]
        if repeats:
            whole = r[max(i for i, x in enumerate(r) if x[0] == 0) + 1:-1]
            assert len(whole) >= repeats and all(x == whole[0] for x in whole) and t[0] - 1 <= whole[0][0] <= t[1] and t[2] <= whole[0][-1] <= t[3] + 1, (steps[:60], t, r)
        return r

    for x in 1, 4, 5:
        on(faster(x) + begin + end + "wait:15000,expect:text=" + ("2x$" if x == 4 else ""), 2)
    for late in range(0, 500, 50):  # its end is chosen at any moment of a second: each time it begins at the same place
        on(faster(4) + begin + AGAIN + f"wait:{late},play,wait:500,wait:15000", 2)
    on(begin + end + HOME + "wait:18000", 2)  # while something else is looked at, and in the dark
    # wound back to before it: it stays, also as long as it has no end. But what is chosen there is another beginning
    back = begin + "rwd,wait:400,rwd,wait:400,rwd,wait:600,"
    on(back + "wait:9000," + end + "wait:20000", 2)
    on(back + AGAIN + "play,wait:700,expect:text=At its end: \ue004,wait:3000," + end + "wait:16000", 2, 2)
    # Wound on beyond its end: that is its end
    r = on(begin + end + "rwd,wait:400,rwd,wait:400,rwd,wait:25000", 2)
    assert any(x[0] == 0 for x in r[1:]), r
    on(begin + end + "fwd,wait:300,fwd,wait:300,fwd,wait:15000", 2)
    on(begin + end + "wait:2000,play,wait:3000,play,wait:3000,power,wait:900,back,wait:12000", 2)  # paused; the power menu
    for away in "fwd,wait:300," * 3, "rwd,wait:300," * 3:  # wound while it is paused: from beyond its end it goes to its beginning
        out = p.forget().on(SONG + "wait:3000," + begin + end + "wait:2000,play,wait:400," + away + "state,play,wait:1500,state,wait:18000,gaps:0", PCM=str(D / "around.pcm"))
        a, a2, _, _, held, on_ = (t for _, t in times(out))
        assert (a <= held <= a2 if away[0] == "f" else held == 0) and held < on_ <= held + 2, out
        assert sum(a <= r[0] <= a2 for r in rounds(seconds("around.pcm"))) >= 2
    for k, title in ("next", "2 / 2$"), ("prev", "1 / 2$"):  # without the part, from the beginning
        r = on(begin + end + "wait:4000," + k + ",wait:12000,expect:text=" + title)
        assert r[-1][0] == 0 and r[-1][-1] > 10, (k, r)
    p.forget().on(SONG + "wait:3000," + begin + end + "wait:3000,back,wait:300," + OFF)
    p.on("play,wait:900,expect:screen=100,expect:text=1 / 2$,wait:9000", PCM=str(D / "around.pcm"))
    r = rounds(seconds("around.pcm"))
    assert len(r) == 1 and r[0][-1] > 13, r
    return "wound, paused, in the dark, other speeds, the next song, switched off"


# ---------- in time ----------

def noise(name, rate, *how, secs=100, loud=.4):
    if name.endswith("ape"):  # the same frame over and over
        n = 36864
        return pack(noise(name + ".wav", rate, *how, secs=n / rate, loud=loud), D / name, "level=3000", f"per={n}", f"times={round(secs * rate / n)}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed=3:d={secs}:a={loud}:r={rate}:c=white", "-ac", "2", *how, D / name], check=True)
    return D / name


# The ones that need the most of the card or the processor; what it costs to decode a piece of them, and to stretch one and change
# its tone (microseconds at 96 MHz, counted on the emulated processor); and the fastest that is possible then, also with a slow card.
COST = {"STRETCH": "5150", "BTPAIRED": "1"}
HARD = {"noise.mp3": (48000, ["-b:a", "320k"], 6730, 4, 4), "noise.wav": (48000, [], 700, 4, 4), "noise.m4a": (48000, ["-b:a", "256k"], 8130, 4, 4),
        "noise.ogg": (48000, ["-q:a", "10"], 8400, 4, 4), "noise.wma": (48000, ["-b:a", "256k"], 5300, 4, 4),  # with one buffer less
        "cd.flac": (44100, [], 5470, 4, 4), "studio.flac": (96000, ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"], 7530, 3, 2),
        "high.ape": (44100, [], 7830, 4, 4), "extra high.ape": (48000, [], 18960, 3, 2)}
R, STYLE = "wait:700,", ROW_OF["style"]
BUSY = ("back," + R + "down,wait:90," * 60 + ("back," + R + "play," + R) * 2 + ("back," + R) * 2 + "expect:screen=0," + ("next," + R) * 5 + "play," + R + "expect:screen=6,"
        + ("next," + R) * STYLE.tile + "play," + R + ("down," + R) * int(STYLE) + "play," + R + "expect:screen=5," + ("down," + R + "play," + R) * 2 + ("back," + R) * 3 + "expect:screen=0,")
BLUETOOTH = ("prev," + R) * 4 + "play,wait:4000,expect:screen=2,m," + R + "expect:sel=0,play,wait:1200,expect:bt=0,play,wait:5000,expect:bt=5,back," + R + "expect:screen=0,"

for name, (rate, how, cost, *most) in HARD.items():
    @check(f"in time, {name}")
    def hard(name=name, rate=rate, how=how, cost=cost, most=most):
        slow = 1.5 if name.endswith("ape") else 1  # the screens come later then
        song, small = noise(name, rate, *how, secs=170 * slow * (1 + most[0] / 4), loud=.004 if rate == 96000 else .4), noise(f"small-{name}.mp3", 44100, secs=2)
        p = player("hard " + name, {f"/Music/A/{i:02} - A rather long title of a song{'.mp3' if i else song.suffix}": small if i else song for i in range(60)})
        for longer, env, n in (1.5, {}, most[0]), (2, {"DRAW": "14000"}, most[0]), (2, {"SECTOR": "3000", "WRITE": "10000"}, most[1]):
            said = f"expect:text={SPEED[n]}x$,"
            p.forget().on(slowly(SONG + OPTIONS + ROW + "play,wait:600," * n + said + "back,wait:900,expect:screen=100,wait:2000," + BUSY + "expect:speaker,back,wait:900,expect:screen=100," + said
                                 + "back,wait:900," + BLUETOOTH + "gaps:0", longer * slow), DECODE=str(cost), **COST, **env)
        return f"{SPEED[most[0]]}x, also with slow drawing, and {SPEED[most[1]]}x with a slow card"


@check("folders beside it")
def folders():
    """this song leaves a slow card hardly any time. Nothing of it is missing, at whatever moment its folder is opened"""
    song, small = noise("studio.flac", 96000, "-sample_fmt", "s32", "-bits_per_raw_sample", "24", secs=170, loud=.004), noise("small.mp3", 44100, secs=2)
    p = player("folders", {f"/Music/A/{i:02} - A rather long title of a song{'.mp3' if i else '.flac'}": small if i else song for i in range(60)})
    p.forget().on(slowly(SONG + OPTIONS + ROW, 2) + "play,wait:1200," * 2 + "expect:text=1.5x$,back,wait:1800,expect:screen=100,wait:4000,back,wait:1400,"
                  + "".join(f"back,wait:{900 + 7 * i},play,wait:900," for i in range(20)) + "expect:speaker,gaps:0", DECODE="7530", SECTOR="3000", WRITE="10000", **COST)
    return "20 times"


@check("too fast")
def too_fast():
    """what the processor cannot do is not offered; and a song that needs more than the one before brings the speed down"""
    easy, hard = noise("easy.mp3", 44100), noise("hard.flac", 96000, "-sample_fmt", "s32", secs=60, loud=.004)
    no = "play,wait:500,expect:text=This song: no faster,"
    # like Monkey's Audio at Extra High and 96 kHz; and a usual one, in a player that does not go beyond 96 MHz, as it has stopped working there.
    # At 1x its tone has a part in what a piece costs, too: at any other speed that is in STRETCH.
    for at_1x, cost, more in (18000, 18000, {}), (8730, 7530, {"LASTHOW": "0:0:3"}):
        p, more = player("too fast", {"/Music/A/1.flac": hard, "/Music/A/2.mp3": easy}).forget(), {**more, **COST}
        p.on(SONG + "wait:1500," + slowly(OPTIONS + ROW, 2) + "expect:text=1x$," + no + "expect:text=0.75x$,play,wait:900,expect:text=1x$," + no + "back,wait:1200,expect:screen=100,expect:text=0.75x$,gaps:0," + slowly(OFF, 2), DECODE=str(at_1x), **more)
        out = p.on("play,wait:900,next,wait:900," + slowly(faster(5), 3) + "expect:text=2x$,gaps:0,prev,wait:1500,prev,wait:1500,expect:text=This song: no faster,wait:5000,back,wait:900,back,wait:900,"
                   "expect:notext=x$,state,wait:10000,state,gaps:0", DECODE=str(cost), **more)
        (t, a), (u, b) = times(out)
        assert abs((b - a) * 1000 / (u - t) - 1) < .11, out
    return "it is said, and slowed down, at 192 and at 96 MHz"


@check("from a slow card")
def slow_card():
    """what it cannot deliver in time is not offered either"""
    for name, cost in ("slow.wav", 700), ("slow.flac", 5470):
        song = noise(name, 48000, secs=100)
        p = device.Player("slow " + name, card={"/Music/A/1" + song.suffix: song}, own={})
        for ms, gaps in (3, 0), (6, 3), (10, 3):  # these leave too little in the moment when the settings are saved
            for times in 1, 2, 3, 4:
                p.forget().on(slowly(SONG + OPTIONS + ROW, 3) + "play,wait:2500," * times + f"back,wait:9000,expect:speaker,gaps:{gaps}", DECODE=str(cost), SECTOR=f"{ms}000", **COST)
    return "3, 6 and 10 ms a read"


@check("a card that makes a pause")
def pause():
    """now and then one takes a quarter of a second for a read. That may be heard, but it is no reason to go slower from then on"""
    for name, cost in ("pause.flac", 5470), ("pause.mp3", 6730):
        song = noise(name, 48000, *["-b:a", "320k"] * name.endswith("mp3"), secs=60)
        p = player(name, {"/Music/A/1" + song.suffix: song})
        for wait in 100, 700, 2500:
            p.forget().on(slowly(SONG + OPTIONS + ROW, 2) + "play,wait:900," * 4 + f"back,wait:900,fwd,wait:{wait},set:SECTOR=250000,wait:40,set:SECTOR=1000,wait:3000," + slowly(OPTIONS + ROW, 2) + "expect:text=2x$,expect:speaker", DECODE=str(cost), **COST)
    return "right after winding, and later"


@check("saved beside Ogg")
def saved():
    """it leaves the fewest buffers: what the settings are written with has to fit in, or it waits for the end of the song"""
    for quality in 9, 9.6, 10:
        song = noise(f"saved{quality}.ogg", 48000, "-q:a", str(quality), secs=60)
        p = player(f"saved {quality}", {"/Music/A/1.ogg": song, "/Music/A/2.ogg": song})
        for n, wait in itertools.product((2, 4), range(2000, 2100, 25)):
            p.forget().on(slowly(SONG + OPTIONS + ROW + "play,wait:600," * n + f"expect:text={SPEED[n]}x$,back,wait:900,expect:screen=100,wait:{wait},back,wait:4000,gaps:0", 2), DECODE="8400", SECTOR="3000", WRITE="10000", **COST)
    return "31, 47 and 53 KB a second, at 1.5x and 2x"


for seed in range(1, 5):
    @check(f"any key at any moment, {seed}")
    def keys(seed=seed):
        """mostly the ones that lead to the song's options and change them; every song is another kind"""
        songs = {f"/Music/A/{i}{Path(kind).suffix}": scale(f"keys{seed}-" + kind, 12, **k) for i, (kind, k) in enumerate(KINDS.items())}
        p = player(f"keys {seed}", {**songs, "/Music/B/1.mp3": songs["/Music/A/0.mp3"]}, own=seed > 2)
        out = p.on(SONG + "rand:1000,wait:2000", SEED=str(seed), KEYS="3,3,3,3,3,6,6,6,6,6,5,4,1,10,11,8", CARD="0", GAPLOG="1")
        gaps = re.findall(r"^a (?:gap|piece twice).*? (\d+) bytes read ahead", out, re.M)
        assert set(gaps) <= {"0"}, gaps  # only where a song ends while something is drawn


if __name__ == "__main__":
    device.run("sim", "fuzz")
