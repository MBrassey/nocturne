#!/usr/bin/env python3
"""The noise filter of the Recorder (os/src/quiet.c) with a made-up voice and noises: how quiet they are in the pauses, whether what is left is nearer to the voice than
before, and that a voice alone stays as it is.   quiet_test.py [part of a name].   SEED=N: other noises, JOBS=N: so many at a time"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
ONLY, JOBS, SEED = sys.argv[1] if len(sys.argv) > 1 else "", int(os.environ.get("JOBS", 4)), int(os.environ.get("SEED", 1))
subprocess.run(["make", "-s", "-C", HERE, "filter"], check=True)
HZ, PIECE, SECS = 24000, 256, 24


def voice():
    """somebody who speaks in words and sentences: tones with all their harmonics, of which the mouth makes three places stronger, and s and t in between"""
    r = np.random.default_rng(3)
    out, end = [np.zeros(HZ)], HZ
    while end < SECS * HZ:
        n = int(r.uniform(.12, .32) * HZ)
        t, rise = np.arange(n) / HZ, np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (.02 * HZ))
        if r.random() < .25:
            z = np.fft.rfft(r.standard_normal(n))
            z[:int(3500 * n / HZ)] = 0
            word = .5 * np.fft.irfft(z, n)
        else:
            pitch = r.uniform(95, 150) * (1 - .12 * t / t[-1])
            turn, word = np.cumsum(pitch) / HZ, np.zeros(n)
            mouth = (r.uniform(300, 800), 90, 1), (r.uniform(900, 2200), 140, .5), (r.uniform(2300, 3000), 200, .3)
            for h in range(1, 70):
                word += sum(a / (1 + ((h * pitch - c) / w) ** 2) for c, w, a in mouth) * np.sin(2 * np.pi * h * turn + h * h)
        out += [word * rise, np.zeros(int((r.uniform(.4, .9) if r.random() < .2 else r.uniform(.01, .08)) * HZ))]
        end += len(out[-1]) + n
    x = np.concatenate(out)[:SECS * HZ // PIECE * PIECE]
    return x / np.sqrt(np.mean(x[np.abs(x) > 0] ** 2)) * 2000


VOICE = voice()
N = len(VOICE)
LOUD = np.sqrt(np.convolve(VOICE ** 2, np.ones(480) / 480, "same"))
PAUSE = np.convolve(LOUD > 1, np.ones(3000), "same") < .5  # an eighth of a second long at least, and not at its edges
PAUSE[:HZ // 2] = False
SPEAKS = LOUD > 200


def noises(seed):
    r, t = np.random.default_rng(seed), np.arange(N) / HZ
    def low(steps, a):  # each pass a filter of the first order
        x = np.fft.rfft(r.standard_normal(N))
        return np.fft.irfft(x / (1 + (np.arange(len(x)) * HZ / N / a) ** 2) ** (steps / 2), N)
    yield "hiss", r.standard_normal(N)
    yield "a fan", low(1, 120) / low(1, 120).std() * (1 + .15 * np.sin(2 * np.pi * 1.3 * t)) + .4 * np.sin(2 * np.pi * 118 * t) + .2 * np.sin(2 * np.pi * 236 * t)
    yield "the hum of the mains", sum(np.sin(2 * np.pi * 50 * h * t + h) / h for h in (1, 2, 3, 4, 5, 7, 9, 11, 13)) + .1 * r.standard_normal(N)
    yield "a car", low(2, 300) / low(2, 300).std() + .1 * r.standard_normal(N)


def filtered(x):
    with tempfile.TemporaryDirectory() as d:
        np.clip(np.round(x), -32768, 32767).astype("<i2").tofile(f"{d}/in")
        subprocess.run([HERE / "filter", f"{d}/in", f"{d}/out"], check=True, timeout=120)
        y = np.fromfile(f"{d}/out", "<i2").astype(float)
    assert len(y) == len(x)
    return np.concatenate([y[PIECE:], np.zeros(PIECE)])


def db(x): return 10 * np.log10(np.mean(np.asarray(x, float) ** 2) + 1e-9)


def near(y):
    """how far the voice stands out from what is not the voice, in dB: the mean of pieces of 20 ms in which somebody speaks"""
    k = [i for i in range(0, N - 480, 480) if SPEAKS[i:i + 480].mean() > .8]
    return np.mean([np.clip(db(VOICE[i:i + 480]) - db(y[i:i + 480] - VOICE[i:i + 480]), -10, 35) for i in k])


TESTS = []
def test(f): TESTS.append((f.__name__.replace("_", " "), f))


@test
def a_voice_alone():
    y = filtered(VOICE)
    away, louder = db(VOICE) - db(y - VOICE), db(y[SPEAKS]) - db(VOICE[SPEAKS])
    return away > 20 and abs(louder) < .3, f"{away:.1f} dB away from it, {louder:+.2f} dB louder"


@test
def a_voice_from_the_first_moment():
    first = np.flatnonzero(VOICE)[0]
    x = VOICE[first:first + N // 2 // PIECE * PIECE]
    y = filtered(x)
    less = db(y[:HZ // 4]) - db(x[:HZ // 4])
    return less > -4, f"{less:+.2f} dB in the first quarter of a second"


@test
def a_noise_that_begins_later():
    r = np.random.default_rng(SEED)
    x = 200 * r.standard_normal(N)
    x[:6 * HZ] = 0
    y = filtered(x)
    less = [db(y[i:i + HZ // 4]) - db(x[i:i + HZ // 4]) for i in range(6 * HZ, 10 * HZ, HZ // 4)]
    return not y[:6 * HZ - 2 * PIECE].any() and max(less[8:]) < -11, f"{less[0]:+.1f} dB at first, {less[4]:+.1f} dB a second later, {less[8]:+.1f} dB after two"


@test
def as_loud_as_can_be():
    """nothing may turn over: where the loudest there is comes and goes, the sign stays"""
    t, r = np.arange(N) / HZ, np.random.default_rng(SEED)
    x = 32767 * np.sign(np.sin(2 * np.pi * 441 * t)) * np.repeat(r.random(N // HZ * 4 + 4) > .5, HZ // 4)[:N]
    y = filtered(x)
    turned = np.sum((np.abs(y) > 20000) & (x != 0) & (np.sign(x) != np.sign(y)))
    return not turned and np.abs(y).max() > 32000, f"{turned} samples have turned over, the loudest is {np.abs(y).max():.0f}"


def against(name, noise, above):
    def f():
        x = VOICE + noise / noise.std() * 2000 / 10 ** (above / 20)
        y = filtered(x)
        less, nearer = db(y[PAUSE]) - db(x[PAUSE]), near(y) - near(x)
        return less < -9 and nearer > 1, f"in the pauses {less:+.1f} dB, and {nearer:.1f} dB nearer to the voice"
    TESTS.append((f"{name}, {above} dB below the voice", f))


for above in 20, 10, 5:
    for k, (name, noise) in enumerate(noises(SEED * 100 + above)):
        against(name, noise, above)


if __name__ == "__main__":
    def run(job):
        try: return job[0], *job[1]()
        except Exception as e: return job[0], False, repr(e)
    bad = 0
    with ThreadPoolExecutor(JOBS) as ex:
        for name, ok, said in ex.map(run, [t for t in TESTS if ONLY in t[0]]):
            print(f"{'ok    ' if ok else 'FAIL  '}{name}: {said}", flush=True)
            bad |= not ok
    sys.exit(bad)
