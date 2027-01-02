#!/usr/bin/env python3
"""The voices of a recording (os/src/voice.c, room.c), measured: a made-up speaker of whom the pitch and the mouth are known at every moment says the same words with
another pitch and another mouth, as they should sound.   voice_test.py [part of a name].   SEED=N: other words, JOBS=N: so many at a time"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from time import monotonic as clock
import numpy as np
HERE = Path(__file__).resolve().parent
ONLY, JOBS, SEED = sys.argv[1] if len(sys.argv) > 1 else "", int(os.environ.get("JOBS", 4)), int(os.environ.get("SEED", 3))
SAME, DEEP, HIGH, GIANT, ROBOT, WHISPER, ALIEN, TELEPHONE, ECHO, HALL = range(10)  # as in voice.h
NAME = "as it was, Deep, High, Giant, Robot, Whisper, Alien, Telephone, Echo, Hall".split(", ")
CHANGED = {DEEP: (.72, .88), HIGH: (1.5, 1.2), GIANT: (.55, .75)}  # the pitch and the mouth times this
HZ = 24000
subprocess.run(["make", "-s", "-C", HERE, "voices"], check=True)

# ---------- who speaks ----------

VOWELS = [(750, 1250, 2550), (480, 1900, 2600), (290, 2250, 3000), (450, 850, 2500), (310, 800, 2350), (520, 1450, 2500), (680, 1700, 2450)]
AIR = {"s": (.11, 6500, 2200, .05), "sh": (.11, 3300, 1300, .07), "f": (.09, 9000, 6000, .012), "t": (.07, 4200, 2500, .12), "k": (.07, 1900, 700, .1)}  # seconds, where, how wide, how loud


def tones(x, f, hz, beta=1.):
    """through a mouth with its tones at f"""
    z, w = np.fft.rfft(x, 2 * len(x)), 2 * np.pi * np.arange(len(x) + 1) / (2 * len(x))
    for m in [*f, *range(3500, 40000, 1000)]:
        if m * beta < .46 * hz:
            c, b = -np.exp(-2 * np.pi * (60 + .035 * m) * beta / hz), 2 * np.exp(-np.pi * (60 + .035 * m) * beta / hz) * np.cos(2 * np.pi * m * beta / hz)
            z *= (1 - b - c) / (1 - b * np.exp(-1j * w) - c * np.exp(-2j * w))
    return np.fft.irfft(z)[:len(x)]


@cache
def speaker(pitch=115, alpha=1., beta=1., secs=8, seed=SEED):
    """The sound at 24 kHz, and the pitch at each sample: 0 = none. alpha: the pitch times this, beta: all tones of the mouth times this"""
    words, air, hz, phase, last, out, pitches = np.random.default_rng(seed), np.random.default_rng(7), 2 * HZ, 0., VOWELS[5], [np.zeros(HZ // 2)], [np.zeros(HZ // 2)]
    while sum(map(len, out)) < secs * hz:
        kind = words.choice(["vowel", "pause", *AIR], p=[.64, .04, .08, .07, .06, .06, .05])
        if kind == "pause":
            y = f = np.zeros(int(words.uniform(.25, .35) * hz) & ~1)
        elif kind == "vowel":
            to, n, f0 = VOWELS[words.integers(7)], int(words.uniform(.11, .28) * hz) & ~1, pitch * 2 ** (words.uniform(-4, 5) / 12)
            i, t = np.arange(n), np.arange(n) / n
            f = f0 * alpha * 2 ** (words.uniform(-4, 2) / 12 * t) * (1 + .004 * np.cumsum(air.standard_normal(n)) / np.sqrt(i + 1))
            turn = phase + np.cumsum(f) / hz
            phase, p = turn[-1] % 1, turn % 1
            buzz = np.where(p < .6, 2 * (p / .6) - 3 * (p / .6) ** 2, 0)  # how the flow through the folds changes (Klatt and Klatt, 1990)
            buzz = np.convolve(buzz, [.25, .5, .25], "same") + .03 * air.standard_normal(n) * (p < .6)
            steps, y = max(2, n // (hz * 12 // 1000)), np.zeros(n)
            for at in np.linspace(0, n - 1, steps):  # from one mouth to the next, one fading into the other
                go, each = min(1, at / n * 2.2), (n - 1) / (steps - 1)
                begin, end = max(0, int(at - each)), min(n, int(at + each) + 1)
                early = max(0, begin - hz // 40)  # until it sounds
                y[begin:end] += np.clip(1 - np.abs(i[begin:end] - at) / each, 0, 1) * tones(buzz[early:end], [a + (b - a) * go for a, b in zip(last, to)], hz, beta)[begin - early:]
            y *= np.minimum(1, np.minimum(i, i[::-1]) / (.012 * hz))
            last = to
        else:
            secs_, at, wide, loud = AIR[kind]
            n = int(secs_ * words.uniform(.8, 1.2) * hz) & ~1
            t, f = np.arange(n) / n, np.zeros(n)
            y = np.fft.irfft(np.fft.rfft(air.standard_normal(n)) * np.exp(-((np.arange(n // 2 + 1) * hz / n - at * beta) / (wide * beta)) ** 2), n)
            y *= loud / np.sqrt(np.mean(y ** 2)) * (np.where(t < .55, 0, np.exp(-(t - .55) * 9)) if kind in "tk" else np.minimum(1, np.minimum(t, 1 - t) * 5))
        out.append(y)
        pitches.append(f)
    x, f = np.concatenate([*out, np.zeros(HZ // 2)]), np.concatenate([*pitches, np.zeros(HZ // 2)])
    x[f > 0] *= .16 / np.sqrt(np.mean(x[f > 0] ** 2))
    n = len(x) & ~1
    x = np.fft.irfft(np.fft.rfft(x[:n])[:n // 4 + 1], n // 2)
    return np.clip(np.round(x / np.sqrt(np.mean(x[np.abs(x) > 1e-5] ** 2)) * 2600), -32768, 32767), f[:n:2]


def at_rate(x, hz):
    """the same sound with more or fewer samples a second"""
    n = len(x) * hz // HZ & ~1
    z = np.fft.rfft(x)
    return np.fft.irfft(np.pad(z, (0, max(0, n // 2 + 1 - len(z))))[:n // 2 + 1], n) * n / len(x)


def voiced(x, which, hz=HZ, every=1 << 30, stereo=False, prompt=True):
    """through the voice or several of them; prompt: that it is late is taken away again"""
    x = np.asarray(x, float)
    with tempfile.TemporaryDirectory() as d:
        np.clip(np.round(x if stereo else np.column_stack([x, x])), -32768, 32767).astype("<i2").tofile(f"{d}/in")
        late = int(subprocess.run([HERE / "voices", str(which), str(hz), str(every), f"{d}/in", f"{d}/out"], check=True, timeout=300, capture_output=True, text=True).stdout)
        y = np.fromfile(f"{d}/out", "<i2").reshape(-1, 2).astype(float)
    assert len(y) == len(x), "other than so many samples come out"
    if prompt and late:
        y = np.concatenate([y[late:], np.zeros((late, 2))])
    return y if stereo else y[:, 0]


# ---------- what is measured ----------

def db(x): return 10 * np.log10(np.mean(np.asarray(x, float) ** 2) + 1e-9)


def frames(x, n, hop):
    return np.lib.stride_tricks.sliding_window_view(np.pad(np.asarray(x, float), n // 2), n)[::hop]


def pitch(x, hz=HZ, low=35, high=500):
    """for every 10 ms: the pitch, and how sure that is, 0 to 1. By how alike the sound is to itself later, with what the window does to that taken out (Boersma 1993)"""
    n = hz // 20 & ~1
    w, size = np.hanning(n), 1 << (2 * n).bit_length()
    f = frames(x, n, hz // 100)
    f = (f - f.mean(1, keepdims=True)) * w
    r, own = (np.fft.irfft(np.abs(np.fft.rfft(v, size)) ** 2)[..., :n] for v in (f, w))
    r = r / (r[:, :1] + 1e-9) / (own / own[0] + 1e-9)
    a, b = hz // high, min(hz // low, n * 2 // 3)
    lag, i = np.arange(a, b), np.arange(len(r))
    s = r[:, a:b] - .08 * np.log2(lag / a)  # two turns are as much alike as one: the higher pitch is meant
    k = np.clip(s.argmax(1), 1, b - a - 2)
    y0, y1, y2 = s[i, k - 1], s[i, k], s[i, k + 1]
    return hz / (lag[k] + np.clip(.5 * (y0 - y2) / (y0 - 2 * y1 + y2 - 1e-12), -1, 1)), np.clip(r[i, a + k], 0, 1)


def known(f, n):
    """for every 10 ms, n of them at most: the pitch that the speaker had, and whether it was about the same for 30 ms before and after"""
    f = f[:min(n, len(f) // 240) * 240:240]
    near = np.lib.stride_tricks.sliding_window_view(np.pad(f, 3), 7)
    return f, (near.min(1) > 0) & (near.max(1) < 1.1 * near.min(1))


def mouths(x):
    """for every 10 ms: how loud it is at 1,025 places up to 12 kHz, in dB, the tones of the buzz smoothed away"""
    s = np.abs(np.fft.rfft(frames(np.append(x[:1], x[1:] - .9 * np.asarray(x, float)[:-1]), 720, 240) * np.hanning(720), 2048)) ** 2 + 1e-2
    w = np.hanning(27)[1:-1]
    return 10 * np.log10(np.apply_along_axis(lambda v: np.convolve(np.pad(v, 12, mode="edge"), w / w.sum(), "valid"), 1, s))


def apart(ideal, y):
    """dB between two mouths from 100 to 10,000 Hz, however loud they are: in the middle of all loud moments"""
    a, b = (m[:min(len(ideal), len(y)) // 240, 8:853] for m in (mouths(ideal), mouths(y)))
    d, loud = b - a, a.max(1) > a.max() - 30
    d -= np.median(d, 1, keepdims=True)
    return float(np.median(np.sqrt((d[loud] ** 2).mean(1))))


def loudness(x, hz=HZ):
    """as the ear has it, in LUFS (ITU-R BS.1770, with its gate)"""
    n = hz * 2 // 5
    f = np.fft.rfftfreq(n, 1 / hz)
    z = np.exp(-2j * np.pi * f / 48000)
    ear = np.abs((1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z ** 2) / (1 - 1.69065929318241 * z + .73248077421585 * z ** 2)
                 * (1 - 2 * z + z ** 2) / (1 - 1.99004745483398 * z + .99007225036621 * z ** 2)) ** 2
    s = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(np.asarray(x, float) / 32768, n)[::n // 4])) ** 2 * ear
    p = 2 * s.sum(1) / n ** 2
    p = p[p > 1e-7]
    return -.691 + 10 * np.log10(p[p > p.mean() / 10].mean())


def spectrum(x, hz, at):
    """dB of a tone at each of these frequencies"""
    w = np.hanning(len(x))
    t = np.arange(len(x)) / hz
    return [20 * np.log10(abs(np.sum(x * w * np.exp(-2j * np.pi * f * t))) / w.sum() * 2 + 1e-6) for f in at]


TESTS = []
def test(f): TESTS.append((f.__name__.replace("_", " "), f))


def every_voice(names):
    def of(f):
        for which in names:
            TESTS.append((f"{NAME[which]}: {f.__name__.replace('_', ' ')}", lambda which=which: f(which)))
    return of


@every_voice(CHANGED)
def its_pitch_and_its_mouth(which):
    alpha, beta = CHANGED[which]
    most = {DEEP: 3.9, HIGH: 3.2, GIANT: 5.4}[which]
    said = []
    for speaks in (115, 190):
        x, f = speaker(speaks)
        y = voiced(x, which)
        got, sure = pitch(y)
        was, steady = known(f, len(got))
        r = got[:len(was)][steady] / was[steady] / alpha
        right, off = np.mean(np.abs(r - 1) < .05), np.median(r) - 1
        d = apart(speaker(speaks, alpha, beta)[0], y)
        said.append(f"{speaks} Hz: {100 * right:.0f} % of its moments have the right pitch, in the middle {100 * off:+.1f} %, the mouth is {d:.1f} dB from the right one")
        assert right > .9 and abs(off) < .012 and d < most, said
    return "; ".join(said)


@test
def Robot_has_one_pitch_whoever_speaks():
    said = []
    for speaks in (95, 115, 190, 260):
        x, f = speaker(speaks)
        got, sure = pitch(voiced(x, ROBOT))
        was, steady = known(f, len(got))
        got = got[:len(was)][steady]
        right = np.mean(np.abs(got / 110.1 - 1) < .02)
        said.append(f"{speaks} Hz becomes {np.median(got):.1f}, in {100 * right:.0f} % of its moments")
        assert right > .9, said
    return "; ".join(said)


@test
def Whisper_has_no_pitch_and_an_s_stays_as_loud():
    x, f = speaker()
    y = voiced(x, WHISPER)
    got, sure = pitch(y)
    was, steady = known(f, len(got))
    n = len(was)
    a, b = (np.sqrt((v[:n * 240].reshape(n, 240) ** 2).mean(1)) + 1 for v in (x, y))
    air = (np.convolve(was > 0, np.ones(9), "same") == 0) & (a > 100)
    hers = np.mean((np.abs(got[:n][steady] / was[steady] - 1) < .04) & (sure[:n][steady] > .5))
    louder, still = np.median(20 * np.log10(b[air] / a[air])), np.sqrt(np.mean(b[np.convolve(a < 2, np.ones(9), "same") > 8] ** 2))
    d, peak = apart(speaker(beta=1.05)[0], y), np.abs(y).max() / 32768
    said = f"the pitch is left in {100 * hers:.0f} % of its moments, s and sh {louder:+.1f} dB, pauses {still:.1f}, the mouth {d:.1f} dB from the right one, peaks {peak:.2f}"
    assert hers < .05 and abs(louder) < 1.5 and still < 5 and peak < .9 and d < 6, said
    return said


@test
def Alien_makes_two_tones_of_one():
    hz = 24000
    y = voiced(8000 * np.sin(2 * np.pi * 1000 * np.arange(2 * hz) / hz), ALIEN)[hz // 2:hz]
    s = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
    at = np.arange(len(s)) * hz / len(y)
    low, own, high = (10 * np.log10(s[(at > a) & (at < b)].sum()) for a, b in ((930, 965), (990, 1010), (1035, 1070)))
    assert abs(low - high) < 1 and own < low - 30, (low, own, high)
    return f"lower and higher are as loud, the old one is {low - own:.0f} dB fainter"


@test
def Telephone_has_no_bass_and_no_treble():
    t = np.arange(HZ) / HZ
    at = [100, 150, 300, 500, 1000, 2000, 3000, 3400, 5000, 8000]
    y = voiced(sum(1500 * np.sin(2 * np.pi * f * t + f) for f in at), TELEPHONE)[HZ // 2:]
    got = np.array(spectrum(y, HZ, at))
    got -= got[4]
    assert max(got[0], got[1], *got[8:]) < -20 and np.abs(got[3:7]).max() < 1.5 and -5 < got[2] < -1 and -5 < got[7] < -1, got.round(1)
    return ", ".join(f"{f} Hz {g:+.0f} dB" for f, g in zip(at, got))


@test
def Echo_and_Hall_ring_out_and_come_to_an_end():
    said = []
    for which, least, most in ((ECHO, 1.1, 1.7), (HALL, .7, 1.4)):
        x = np.concatenate([speaker()[0][:3 * HZ], np.zeros(6 * HZ)])
        x[2 * HZ:3 * HZ] = np.random.default_rng(1).standard_normal(HZ) * 4000
        y = voiced(np.column_stack([x, x]), which, stereo=True)
        loud = np.array([db(y[3 * HZ + i:3 * HZ + i + 2400]) for i in range(0, 5 * HZ, 1200)]) - db(y[2 * HZ + 12000:3 * HZ])
        down = [np.flatnonzero(loud > -d)[-1] / 20 + .05 for d in (20, 40, 60)]
        two = np.corrcoef(y[3 * HZ:4 * HZ].T)[0, 1]
        said.append(f"{NAME[which]}: 20, 40 and 60 dB fainter after {down[0]:.2f}, {down[1]:.2f} and {down[2]:.2f} s, both ears {two:.2f} alike")
        assert least < down[1] < most and not y[-HZ:].any() and two < .8, said
    return "; ".join(said)


@test
def all_are_as_loud_as_it_was():
    said = []
    for speaks in (115, 190):
        x, _ = speaker(speaks)
        for which in range(1, 10):
            y = voiced(x, which, stereo=False) if which < ECHO else voiced(np.column_stack([x, x]), which, stereo=True).mean(1)
            d = loudness(y) - loudness(x)
            said.append(f"{NAME[which]} {d:+.1f}")
            assert abs(d) < (1 if which < ECHO else 1.6), said
    return ", ".join(said) + " dB"


@cache
def loud_song(seed=SEED, secs=6):
    """as songs are made: chords, a beat and hiss, pressed together until nearly all of it is as loud as a sample can be. In steps of 12, so that a quarter of it is
    exactly the same to the voices: a chord has no pitch of its own, and the least difference would make them see another one in it"""
    r, t = np.random.default_rng(seed), np.arange(secs * HZ) / HZ
    x = 3 * np.sin(2 * np.pi * 60 * t) * np.exp(-12 * (2 * t % 1)) + .6 * r.standard_normal(len(t)) * np.exp(-20 * (4 * t % 1))
    for f in (65, 110, 131, 165, 220, 330, 440, 660, 990, 1500):
        x += r.uniform(.3, 1) * np.sin(2 * np.pi * f * t + r.uniform(0, 6)) * (1 + .5 * np.sin(2 * np.pi * r.uniform(.2, 2) * t))
    y = np.tanh(3 * x / np.abs(x).max())
    return 12 * np.round(2730 * y / np.abs(y).max())


def rough(y, clean, n=HZ // 50):
    """What is in it that no change of loudness explains, in dB: for each 20 ms that may go along a straight line"""
    k = min(len(y), len(clean)) // n * n
    x, y = clean[:k].reshape(-1, n), y[:k].reshape(-1, n)
    a = np.stack([x, x * np.linspace(-1, 1, n)], 2)
    turned = a.transpose(0, 2, 1)
    left = y - (a @ np.linalg.solve(turned @ a + np.eye(2), turned @ y[..., None]))[..., 0]
    return 10 * np.log10((left ** 2).sum() / (y ** 2).sum())


@test
def a_loud_song_does_not_get_rough():
    """A voice has moments that are louder than what it is made from, and a song leaves no room for them: then all of it gets less loud (held() in voice.c), but nothing is cut off or bent.
    With a quarter of its loudness there is room"""
    said = []
    for which in range(1, 10):
        y, clean = (voiced(x, which, stereo=False) if which < ECHO else voiced(np.column_stack([x, x]), which, stereo=True)[:, 0] for x in (loud_song(), loud_song() / 4))
        said.append(f"{NAME[which]} {rough(y, clean):.0f}")
        assert rough(y, clean) < (-24 if which in (ROBOT, WHISPER) else -30), said  # a buzz and air of their own have more moments that are too loud
    return ", ".join(said) + " dB"


@test
def other_rates_sound_the_same():
    said = []
    x, f = speaker()
    for hz in (48000, 44100, 32000, 22050, 16000):
        y = voiced(at_rate(x, hz), DEEP, hz)
        got, sure = pitch(y, hz)
        was, steady = known(f, len(got))
        right = np.mean(np.abs(got[:len(was)][steady] / was[steady] / .72 - 1) < .05)
        said.append(f"{hz} Hz: {100 * right:.0f} %")
        assert right > .88, said
    return "the right pitch: " + ", ".join(said)


@test
def from_voice_to_voice_without_a_click():
    """A steady low tone goes through all of them, for half a second each. What clicks has tones up to the highest: so nothing above 6 kHz may be louder than while a voice stays"""
    hz, every = 24000, 12000
    order = [0, 1, 5, 2, 9, 3, 8, 4, 6, 7, 0, 9, 1, 0]
    t = np.arange(len(order) * every) / hz
    x = sum(4000 / h * np.sin(2 * np.pi * 150 * h * t) for h in range(1, 5))
    y = voiced(x, ",".join(map(str, order)), hz, every, prompt=False)
    z = np.fft.rfft(y)
    z[:len(z) // 2] = 0
    high = np.abs(np.fft.irfft(z, len(y)))
    worst = []
    for i in range(1, len(order)):
        at = i * every
        if {order[i - 1], order[i]} & {ROBOT, WHISPER}:
            continue  # these have high tones of their own
        worst.append((high[at - 20:at + 400].max(), f"{NAME[order[i - 1]]} to {NAME[order[i]]}"))
    assert max(worst)[0] < 250, max(worst)
    return f"at most {max(worst)[0]:.0f} of 32,768 above 6 kHz, {max(worst)[1]}"


@test
def soon_enough_to_be_called_at_once():
    said = []
    for which in range(10):
        x = np.zeros(HZ)
        x[HZ // 2:] = 6000 * np.sign(np.sin(2 * np.pi * 120 * np.arange(HZ // 2) / HZ))
        y = voiced(x, which, prompt=False)
        first = np.flatnonzero(np.abs(y) > 600)[0] / HZ - .5
        said.append(f"{NAME[which]} {1000 * first:.0f}")
        assert first < .045, said
    return "after " + ", ".join(said) + " ms"


def main():
    bad = 0
    def one(t):
        begin = clock()
        try:
            return t[0], t[1](), None, clock() - begin
        except Exception as e:
            return t[0], None, e, clock() - begin
    with ThreadPoolExecutor(JOBS) as pool:
        for name, says, wrong, secs in pool.map(one, [t for t in TESTS if ONLY in t[0]]):
            bad += wrong is not None
            print(f"{'FAIL' if wrong is not None else 'ok  '}  {name:55} {repr(wrong)[:600] if wrong is not None else says} ({secs:.0f} s)", flush=True)
    print(f"{bad} failed")
    return bad != 0


sys.exit(main())
