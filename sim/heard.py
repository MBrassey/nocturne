"""Recordings that are cut into songs, and what was heard of them, sample by sample"""
import random
import re
import subprocess

import numpy as np

import mp4
from cards import D, ENV, SEED, card, own, run, sh

# A card as they are, a page of the built-in storage, and the processor: in microseconds
REAL = dict(CARD=0, SECTOR=225, SECTORS=26, WRITE=60, EACH=500, SYSREAD=1800, CPU=140, BOOKS=45000)
START = "wait:3500,play,wait:600,play,wait:600,play,"  # the first song of the first folder

# kind: samples a second, what ffmpeg makes it with, how far from the recording; None = the same
LOSSLESS = {"wav": (44100, ["-c:a", "pcm_s16le"]), "24.wav": (48000, ["-c:a", "pcm_s24le"]), "flac": (44100, []), "short.flac": (44100, ["-frame_size", 192]),
            "hi.flac": (96000, ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]), "ape": (44100, None), "slow.wav": (16000, ["-c:a", "pcm_s16le"])}
AAC = ["-c:a", "aac", "-aac_pns", "0", "-b:a"]  # without the noise that each decoder makes up by itself
LOSSY = {"mp3": (44100, ["-b:a", "192k"]), "vbr.mp3": (48000, ["-q:a", "2"]), "low.mp3": (22050, ["-b:a", "56k"]),
         "mono.mp3": (44100, ["-ac", "1", "-b:a", "96k"]),
         "m4a": (44100, [*AAC, "192k"]), "itunes.m4a": (48000, [*AAC, "192k"]), "list.m4a": (32000, [*AAC, "128k"]),
         "ogg": (44100, ["-c:a", "libvorbis", "-q:a", "5"]), "96.ogg": (96000, ["-c:a", "libvorbis", "-q:a", "5"])}
SILENT = {"aac": (44100, ["-c:a", "aac", "-b:a", "128k"]), "wma": (44100, ["-c:a", "wmav2", "-b:a", "128k"]), "mp2": (48000, ["-c:a", "mp2", "-b:a", "192k"]),
          "bare.mp3": (44100, ["-b:a", "128k", "-write_xing", "0"])}  # these do not say what their encoders have added
NAMES = "Alpha Bravo Charlie Delta Echo".split()


# ---------- songs ----------

def recording(r, hz, secs):
    """two notes that glide, something that rustles, and nothing that comes twice"""
    t, n = np.arange(int(hz * secs)) / hz, int(hz * secs)
    noise = np.random.default_rng(r.randrange(1 << 30)).normal(0, .03, (n, 2))
    left = .3 * np.sin(2 * np.pi * 440 * t) * (1 + .5 * np.sin(3 * t)) + .2 * np.sin(5000 * t * (1 + t / 99))
    right = .3 * np.sin(2 * np.pi * 443 * t) + .2 * np.sin(90 * t)
    return np.stack([left, right], 1) + noise


def sixteen(x):
    return np.clip(np.rint(x * 32767), -32768, 32767).astype("<i2")


def cuts(r, n, parts, least):
    """at any sample, but no part is shorter than that, and none a multiple of 128 long: ffmpeg would leave out the last 128 samples of such an Ogg song"""
    while True:
        at = [0, *sorted(r.sample(range(least, n - least), parts - 1)), n]
        if all(b - a >= least and (b - a) % 128 for a, b in zip(at, at[1:])):
            return at


def file(kind, hz, how, x, title):
    """such a file with these samples"""
    ext = kind.rpartition(".")[2]
    f, wide = D / f"{title}.{ext}", kind in ("24.wav", "hi.flac")
    raw = (np.rint(x * 8388607).astype("<i4") << 8).tobytes() if wide else sixteen(x).tobytes()
    plain = D / f"{title}.plain.wav"
    source = ["-f", "s32le" if wide else "s16le", "-ar", hz, "-ac", 2, "-i", "-"]
    if how is None:
        pipe(["ffmpeg", "-v", "error", "-y", *source, plain], raw)
        sh("python3", "ape.py", plain, f, "level=2000")
    else:
        pipe(["ffmpeg", "-v", "error", "-y", *source, *how, "-metadata", f"title={title}", f], raw)
    if kind in ("itunes.m4a", "list.m4a"):
        f.write_bytes(other_numbers(kind, f, len(x), hz, title))
    return f.read_bytes()


def pipe(a, data):
    subprocess.run([str(x) for x in a], input=data, check=True, env=ENV)


def other_numbers(kind, f, n, hz, title):
    """the same blocks, in a file that says in another way which of their samples are the song: as iTunes does it, or in an edit list alone"""
    aac = f.with_suffix(".aac")
    sh("ffmpeg", "-v", "error", "-y", "-i", f, "-c", "copy", aac)
    sound = mp4.adts(aac.read_bytes())
    added = len(sound[0]) * 1024 - 1024 - n
    said = mp4.names(str(title), "Somebody", smpb=(1024, added, n) if kind == "itunes.m4a" else None)
    edit = b"" if kind == "itunes.m4a" else mp4.box("edts", mp4.full("elst", mp4.u32(1, n, 1024, 1 << 16)))
    return mp4.m4a(sound, said, more=edit, clock=hz if edit else 1000)


def five(kind, secs=1.5, covers=None, folders=False, inside=False, **more):
    """a recording in five files of such a length, give or take a half, on a card or inside the player: its samples, where the cuts are, and that storage"""
    r = random.Random(f"{SEED} five {kind}")
    hz, how = {**LOSSLESS, **LOSSY, **SILENT}[kind]
    x = recording(r, hz, 5 * secs)
    at = cuts(r, len(x), 5, int(hz * secs / 2))
    files = {}
    for i, (name, a, b) in enumerate(zip(NAMES, at, at[1:]), 1):
        folder = f"/Music/{i:02} {name}" if folders else "/Music/An album"
        files[f"{folder}/{i:02} {name}.{kind.rpartition('.')[2]}"] = file(kind, hz, how, x[a:b], name)
        if covers and (folders or i == 1):
            files[f"{folder}/cover.jpg"] = covers[i - 1]
    return x, at, hz, own(D / "own.img", {**files, **more}) if inside else card(D / "c.img", {**files, **more}, "exfat", 100)


def by_name(whole, at):
    """the samples of each of these five by its letter"""
    return {n[0]: whole[a:b] for n, a, b in zip(NAMES, at, at[1:])}


# ---------- what was heard ----------

def listen(img, steps, **env):
    """what the simulator says, all that was heard, and [with which sample each song began, when, its name]"""
    ear, over = D / "ear", D / "over"  # what the player writes to the card is not there the next time
    ear.unlink(missing_ok=True), over.unlink(missing_ok=True)
    out = run(img, steps, EAR=ear, OVER=over, **{**REAL, **env})
    begins = re.findall(r"^begins (\d+) at (\d+): (.*)$", out, re.M)
    return out, np.fromfile(ear, "<i2").reshape(-1, 2).astype(int), [(int(n), int(t), name) for n, t, name in begins]


def begun(begins):
    """which songs were heard, in this order"""
    return "".join(name[3] for *_, name in begins)


EASY = 700  # so many samples a song may take to come to itself when it does not fit to what was heard before


def keys_of(x):
    """each sample together with the next one, as one number"""
    x = x & 65535
    return x[:-1, 0] << 48 | x[:-1, 1] << 32 | x[1:, 0] << 16 | x[1:, 1]


def stops(out):
    """with which samples the sound has been stopped, or has run out, since the player was switched on last"""
    seen = []
    for what, n in re.findall(r"^(begins|stopped) (\d+)", out, re.M):
        if seen and int(n) < seen[-1][1]:
            seen = []
        seen.append((what, int(n)))
    return {n for what, n in seen if what == "stopped"}


def walk(ear, begin, songs, out):
    """All that was heard from this sample on is a part of a song. [(the silence before it, whose, from which sample on, to which one)]: a part goes over
    into another one only from the end of a song to the beginning of one. (That a sound fades out where it is stopped, and in where it goes on, is
    os/host/audio_test.c's to see)"""
    stopped, ear = {n - begin for n in stops(out)}, ear[begin:]
    names, all_, start = list(songs), np.concatenate(list(songs.values())), 0
    first = np.cumsum([0, *map(len, songs.values())])
    keys, parts, at = keys_of(all_), [], 0

    def where(i):
        """which sample of which song this one is"""
        for k in np.flatnonzero(keys == keys_of(ear[i:i + 2])[0]):
            n = int(np.searchsorted(first, k, "right")) - 1
            song, k = songs[names[n]], int(k - first[n])
            m = min(50, len(song) - k, len(ear) - i)
            if (ear[i:i + m] == song[k:k + m]).all():
                return names[n], k
        return None, 0

    while ear[at:].any():
        hushed = int(ear[at:].any(axis=1).argmax())
        at += hushed
        (name, k), easy, loud = where(at), 0, ear[at:at + EASY + 300].any(axis=1)
        if name is None and (short := next((i for i in range(EASY + 50) if not loud[i:i + 200].any()), 0)):
            at, start = at + short, short  # it had just begun when it was stopped
            continue
        if name is None and at + EASY + 50 < len(ear):  # it begins where the last one has ended, and comes to itself
            (name, k), easy = where(at + EASY), EASY
            k -= EASY
            assert name is not None and (-1152 < k < 9 or k == start), f"what is it that is heard from sample {at} on, behind {hushed} silent ones and {parts[-1:]}?"
            if k != start:  # else it had begun before the silence
                at, k = at - k, 0
        if name is None:
            break
        assert hushed or not k or not parts, f"a click at sample {at}: after {parts[-1:]} comes sample {k} of {name}"
        song = songs[name][k:]
        seen = ear[at:at + len(song)]
        other = np.flatnonzero((seen != song[:len(seen)]).any(axis=1))
        other = other[other >= easy]
        n = int(other[0]) if len(other) else len(seen)
        parts.append((hushed, name, 0 if k == start else k, k + n))
        start = 0
        at += n
        if at == len(ear):
            break
        tail = int((~ear[at:].any(axis=1)).argmax())
        if 0 < tail <= EASY and not ear[at + tail:at + 900].any() and np.abs(np.diff(ear[at - 1:at + tail + 1], axis=0)).max() < 700:
            at += tail  # silence follows in the same way
        else:
            ends = f"a click: {name} ends at sample {at} with its sample {k + n} of {len(songs[name])}"
            assert n == len(song) or not tail, ends + ", and something else follows"
            assert tail or at in stopped or np.abs(ear[at - 1]).max() < 500 or ear[at:at + 50].any(), ends + " as if it was cut off"
    return parts


def through(heard, songs):
    """the songs that were heard, one after the other: in capitals those of which nothing is missing, but for a few samples where it paused"""
    got, over = [], 0
    for quiet, name, a, b in heard:
        if a and got and got[-1][0] == name and 0 <= a - over < 200:
            got[-1][2] = b == len(songs[name])
        else:
            if quiet and got and len(songs[got[-1][0]]) - over < 200:  # just where one follows the other
                got[-1][2] = True
            got.append([name, a == 0 or quiet > 0 and a < 200, b == len(songs[name])])
        over = b
    return "".join(name if first and last else name.lower() for name, first, last in got)
