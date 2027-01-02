#!/usr/bin/env python3
"""The encoder of recordings (os/src/mp3enc.c) against two decoders that have nothing to do with it, ffmpeg and mpg123: neither may have a word to say, the length has
to be right, also after pauses and when the file was cut off anywhere, and what is heard has to be as near to the sound as it was when this was written.
encoder_test.py [part of a name].   SEED=N: other places for the cuts and pauses, JOBS=N: so many at a time"""
import os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
ONLY, JOBS, SEED = sys.argv[1] if len(sys.argv) > 1 else "", int(os.environ.get("JOBS", 4)), int(os.environ.get("SEED", 1))
subprocess.run(["make", "-s", "-C", HERE, "encoder"], check=True)
LATE = 1057  # samples, before the first one is heard: 528 in the encoder, 529 in any decoder


# ---------- sounds ----------

def sounds(hz):
    """three seconds of each, one channel: (name, samples)"""
    n = 3 * hz
    t, r = np.arange(n) / hz, np.random.default_rng(7)
    pitch = 118 + 14 * np.sin(2 * np.pi * .7 * t) + 9 * np.sin(2 * np.pi * 1.9 * t)
    turn = np.cumsum(pitch) / hz
    voice = np.zeros(n)
    for h in range(1, int(hz * .45 / 150)):  # a voice: a tone with all its harmonics, three of which places move, and breath in between
        f = h * pitch
        strong = sum(a / (1 + ((f - c * (1 + .25 * np.sin(2 * np.pi * (1.3 + k) * t))) / w) ** 2) for k, (c, w, a) in enumerate(((550, 90, 1), (1500, 140, .5), (2600, 200, .25))))
        voice += strong * np.sin(2 * np.pi * h * turn + h * h) * (f < hz * .45)
    speaks = np.clip(np.sin(2 * np.pi * 2.3 * t) * 3 + .8, 0, 1) * (np.sin(2 * np.pi * .4 * t) > -.8)
    yield "voice", 5500 * (voice * speaks + .04 * r.standard_normal(n) * (1 - speaks) + .01 * r.standard_normal(n))
    chord = sum(np.sin(2 * np.pi * f * h * t + f * h) * np.exp(-(t % .75) * (1.5 + h)) / h for f in (196, 246.9, 293.7, 392) for h in range(1, 9))
    yield "music", 3300 * chord
    yield "tone", 12000 * np.sin(2 * np.pi * 1000 * t)
    yield "sweep", 12000 * np.sin(2 * np.pi * (40 * t + (hz * .22 - 20) * t * t / 3))
    yield "noise", 5000 * r.standard_normal(n)
    beats = np.zeros(n)
    beats[::hz // 4] = 1
    yield "clicks", 26000 * np.convolve(beats, np.exp(-np.arange(400) / 25) * np.cos(np.arange(400) * .9))[:n]
    yield "loudest", 32767 * np.sign(np.sin(2 * np.pi * 441 * t))
    yield "quiet", 6 * np.sin(2 * np.pi * 440 * t) + r.standard_normal(n)
    yield "silence", np.zeros(n)


def stereo(name, x):
    y = np.roll(x, 300)
    return np.stack([x, x if name in ("tone", "sweep") else -x if name == "noise" else .3 * y if name == "music" else 0 * x if name == "clicks" else .7 * x + .3 * y], 1).ravel()


# How near it was, in dB, with so many kbit/s: one channel with 48 and 96, two with 128 and more. The encoder may become better, but not worse
NEAR = {"voice": {48: 15.9, 96: 27.0, 128: 20.7, 192: 28.5, 224: 31.7},
        "music": {48: 26.0, 96: 37.9, 128: 29.1, 192: 35.9, 224: 37.8},
        "tone": {48: 41.7, 96: 58.3, 128: 50.5, 192: 62.1, 224: 71.7},
        "sweep": {48: 46.3, 96: 57.1, 128: 61.4, 192: 61.9, 224: 61.9},
        "noise": {48: 5.0, 96: 16.1, 128: 4.3, 192: 10.5, 224: 13.0},
        "clicks": {48: 8.4, 96: 19.7, 128: 18.6, 192: 29.5, 224: 32.5},
        "loudest": {48: 23.2, 96: 31.0, 128: 24.1, 192: 27.0, 224: 27.6},
        "quiet": {48: 18.7, 96: 22.3, 128: 19.1, 192: 20.8, 224: 21.1}}


# ---------- what the decoders say ----------

def words(f):
    """everything that ffmpeg or mpg123 has to say about it"""
    a = subprocess.run(["ffmpeg", "-v", "warning", "-i", f, "-f", "null", "-"], capture_output=True, text=True, errors="replace").stderr
    b = subprocess.run(["mpg123", "-t", f], capture_output=True, text=True, errors="replace")
    return [f"{who}: {l.strip()[:120]}" for who, t in (("ffmpeg", a), ("mpg123", b.stdout + b.stderr)) for l in t.splitlines()
            if l.strip() and (who == "ffmpeg" or re.search("warn|error|note|resync|skip|illegal|invalid", l, re.I))]


def heard(f, channels):
    """by both of them; without any idea of where the sound begins"""
    a = np.frombuffer(subprocess.run(["mpg123", "-q", "-s", "--no-gapless", "-e", "s16", f], capture_output=True).stdout, "<i2").reshape(-1, channels).astype(float)
    b = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-flags2", "+skip_manual", "-i", f, "-f", "s16le", "-"], capture_output=True).stdout, "<i2").reshape(-1, channels).astype(float)
    return a, b


def lasts(f):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", f], capture_output=True, text=True).stdout.strip()
    return float(r) if r else -1


def encode(d, x, hz, channels, kbps, every=0):
    raw, out = d / "in", d / "out.mp3"
    raw.write_bytes(np.clip(np.round(x), -32768, 32767).astype("<i2").tobytes())
    p = subprocess.run([HERE / "encoder", raw, out, str(hz), str(channels), str(kbps), *([str(every)] if every else [])], capture_output=True, text=True)
    assert p.returncode == 0, (p.stderr or p.stdout)[-600:]
    return out


def distance(x, y, channels):
    """dB between the sound and what differs from it. What lies above 11 kHz, or with two channels above 16, is left out on purpose, so also here"""
    x = x.reshape(-1, channels)
    y = y[LATE:][:len(x)]
    a, b = (np.fft.rfft(z[:len(y)], axis=0) for z in (x, y))
    k = len(a) * 10900 // 12000 if channels == 1 else len(a) * 15800 // 24000
    return 10 * np.log10((np.abs(a[:k]) ** 2).sum() / max((np.abs(a[:k] - b[:k]) ** 2).sum(), 1e-9))


# ---------- the tests ----------

def like(name, x, hz, channels, kbps):
    def test(d, r):
        f = encode(d, x, hz, channels, kbps)
        n, frame = len(x) // channels, kbps * 3
        whole = -(-n // (576 * channels)) + 2  # and two of silence behind it
        size = f.stat().st_size
        assert size == (whole + 1) * frame, f"{size / frame - 1} frames instead of {whole}"
        assert not words(f), words(f)[:3]
        assert abs(lasts(f) - whole * .024) < .002, lasts(f)
        a, b = heard(f, channels)
        assert abs(len(a) - len(b)) <= 2 * 1152, (len(a), len(b))
        if name == "silence":
            assert not a.any() and not b.any()
            return ""
        near, least = min(distance(x, y, channels) for y in (a, b)), NEAR[name][kbps] if name in NEAR else 0
        assert near > least - .3, f"{near:.1f} dB instead of {least}"
        return f"{near:.1f} dB"
    return test


def expected(says, frames):
    """what ffmpeg may have to say about a file that was cut off"""
    yield "premature|truncated|shorter|size|Header missing|end of file|less than" if says else "Estimating duration from bitrate, this may be inaccurate$"
    if frames < 7: yield "Format mp3 detected only with low score"


def cut(x, hz, channels, kbps, says):
    """as the power leaves it: all whole frames are there. says: it had already been told how long it is"""
    def test(d, r):
        f = encode(d, x, hz, channels, kbps)
        b, frame = f.read_bytes(), kbps * 3
        if not says:
            b = b[:4] + bytes(frame - 4) + b[frame:]
        for k in range(8):
            n = r.randrange(4 * frame, len(b))
            n -= 0 if k else n % frame  # one of them between two frames
            f.write_bytes(b[:n])
            told = [w for w in words(f) if not any(re.search(known, w, re.I) for known in expected(says, n // frame))]
            assert not told or n % frame and len(told) <= 3, (n / frame, told[:4])  # the piece of a frame at the end: that ffmpeg makes nothing of it takes it three lines
            a, _ = heard(f, channels)
            assert abs(len(a) / hz - n // frame * .024) < .051, (n / frame, len(a) / hz)
            assert says or abs(lasts(f) - n / frame * .024) < .05, (n / frame, lasts(f))
        return ""
    return test


def pauses(x, hz, channels, kbps):
    def test(d, r):
        for every in r.randrange(700, 3000), r.randrange(9000, 30000):
            f = encode(d, x, hz, channels, kbps, every)
            assert not words(f), (every, words(f)[:3])
            a, _ = heard(f, channels)
            assert abs(lasts(f) - len(a) / hz) < .05, (every, lasts(f), len(a) / hz)
            # each piece is there as it was
            quiet, at, i = 34 * 576, LATE, 0
            for i in range(0, len(x) // channels - every, every):
                y, z = a[at:at + every], x.reshape(-1, channels)[i:i + every]
                d2 = 10 * np.log10(max(np.mean(z ** 2), 1) / max(np.mean((z - y) ** 2), 1e-9))
                assert d2 > 3 or np.mean(z ** 2) < 1e5, (every, i, d2)
                per = 576 * channels
                at += (-(-every // per) + 2) * per + (quiet if channels == 1 else 0)
        return ""
    return test


def lengths(hz, channels, kbps):
    def test(d, r):
        for n in 1, 575, 576, 577, 1151, 1152, 1153, r.randrange(2000, 9000):
            f = encode(d, 9000 * np.sin(np.arange(n * channels) * .1), hz, channels, kbps)
            assert f.stat().st_size == (-(-n // (576 * channels)) + 3) * kbps * 3, (n, f.stat().st_size)
            told = [w for w in words(f) if "low score" not in w]  # ffmpeg is not sure what so few frames are
            assert not told, (n, told[:3])
        return ""
    return test


def tests():
    for hz, channels, rates in (24000, 1, (48, 96)), (48000, 2, (128, 192, 224)):
        for name, x in sounds(hz):
            if channels == 2:
                x = stereo(name, x)
            for kbps in rates:
                yield f"{name}, {kbps} kbit/s", like(name, x, hz, channels, kbps)
            if name in ("voice", "music"):
                for says in 0, 1:
                    yield f"{name}, {rates[0]}, cut off anywhere{', as if it were whole' * says}", cut(x, hz, channels, rates[says], says)
                yield f"{name}, {rates[1]}, pauses", pauses(x, hz, channels, rates[1])
        for kbps in rates:
            yield f"any length, {kbps}", lengths(hz, channels, kbps)


def run(job):
    i, (name, test) = job
    with tempfile.TemporaryDirectory() as d:
        try:
            return name, True, test(Path(d), random.Random(SEED * 1000 + i))
        except AssertionError as e:
            return name, False, str(e)[:500]


if __name__ == "__main__":
    bad = 0
    with ThreadPoolExecutor(JOBS) as pool:
        for name, ok, says in pool.map(run, [(i, t) for i, t in enumerate(tests()) if ONLY in t[0]]):
            print("ok   " if ok else "FAIL ", name, f"  {says}" if says else "", flush=True)
            bad += not ok
    sys.exit(bad > 0)
