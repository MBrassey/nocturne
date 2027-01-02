#!/usr/bin/env python3
"""Voices and clips in the simulator (os/src/clipapp.c): a recording in another voice, and a part of a song as a recording of its own. What is heard is what the
voice makes of it, from the first sample to the last, and so is what is saved; what it comes from is never changed; and a cut, a full card or none, an alarm, or
headphones that go, leave nothing half done. What each voice does to the sound is measured in voice_test.py.
voices_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import array
import random
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parent.parent / "tools"))
import ape
import fat
import kept
import numpy as np
import oggs
from cards import D, SEED, SIM, every, sh, song
from memos_test import HEAD, LIST, Rec, in_order, mp3, run, said, storage
from rows import IN_SONG
from wakes import chip

NAMES = ["Original", "Deep", "High", "Giant", "Robot", "Whisper", "Alien", "Telephone", "Echo", "Hall"]
DEEP, ROBOT, WHISPER, ECHO = 1, 4, 5, 8
HZ = 24000
FIRST = 8192  # bytes before the sound of what is saved
MENU = "next,wait:200,expect:text=Change voice$,play,"  # from the row of a recording: its menu begins with that
PAGE = LIST + "down,wait:200," + MENU + "wait:900,expect:text=Deep$,"
DONE = "until:text=Saved in Memos$,"
TEAL = "1fe5db"  # its accent
PAPER = {"background": "f6f2ea", "text": "1f1b16", "dim": "6a6052", "panel": "e6dece", "accent": "b8430a", "accent text": "fff8ee"}
FAST = {"WRITE": 250, "SECTOR": 600}  # a card as they are; without it the simulator has one of the slowest

# ---------- recordings, and what is to come of them ----------


def sound(secs, hz=HZ, channels=1, seed=1):
    """about as somebody who speaks without a pause: nothing in it comes twice, and it begins and ends in silence"""
    n = int(secs * hz)
    t, air = np.arange(n) / hz, np.random.default_rng(SEED * 100 + seed).normal(0, .02, n)
    turn = np.cumsum(130 + 40 * np.sin(2 * np.pi * .7 * t)) / hz
    x = sum(np.sin(2 * np.pi * k * turn) / k for k in range(1, 12)) * (.6 + .4 * np.sin(2 * np.pi * 2.3 * t)) * .2 + air
    x *= np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (hz // 200))
    return np.clip(np.rint(np.column_stack([x, x[::-1]])[:, :channels] * 32767), -32768, 32767).astype("<i2")


def wav(x, hz=HZ, head=HEAD):
    """the file of a recording, as the player makes them"""
    b, each = x.astype("<i2").tobytes(), 2 * x.shape[1]
    return (b"RIFF" + struct.pack("<I", len(b) + head - 8) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, x.shape[1], hz, hz * each, each, 16)
            + b"JUNK" + struct.pack("<I", head - 52) + bytes(head - 52) + b"data" + struct.pack("<I", len(b)) + b)


def memo(x, name="MEMO0001.WAV", date="2026-12-28 09:05", hz=HZ, **more):
    return Rec(name, date, data=wav(x, hz), **more)


def spoken(x, which, hz=HZ):
    """what the voice alone makes of it (voices.c): both ears, from the first sample until it has rung out"""
    rings = 2 * hz * (which >= ECHO)
    np.concatenate([np.column_stack([x[:, 0], x[:, -1]]), np.zeros((rings + hz // 10, 2), "<i2")]).astype("<i2").tofile(D / "voice.in")
    late = int(sh(SIM.parent / "voices", which, hz, 1 << 30, D / "voice.in", D / "voice.out"))
    return np.fromfile(D / "voice.out", "<i2").reshape(-1, 2)[late:late + len(x) + rings]


def begun(x, hz=HZ):
    """as it is heard the first time: for 10 ms it comes up from silence"""
    y, most = x.astype(int), hz // 100
    step = -y[0] * np.arange(most, 0, -1)[:, None]
    y[:most] += np.sign(step) * (np.abs(step) // most)
    return np.clip(y, -32768, 32767).astype("<i2")


def to_keep(x, which, hz=HZ):
    """..and as it has to be in the file: the last 10 ms soft, and both ears only if they differ"""
    y, most = spoken(x, which, hz).astype(int), hz // 100
    end = y[-most:] * np.arange(most)[::-1, None]
    y[-most:] = np.sign(end) * (np.abs(end) // most)
    return y if which >= ECHO or (not which and x.shape[1] > 1) else y[:, :1]


def recordings(img, hidden=False):
    """what is in the folder with the recordings, whole: name -> contents. Without those that nobody is to see; or only those"""
    v = fat.Volume(fat.Sparse(img))
    return {e.path[5:]: v.read(e, 1 << 27) for e in v.tree() if e.path.startswith("/REC/") and not e.attr & fat.DIR and bool(e.attr & fat.HID) == hidden}


def samples(b):
    """of a file that it has saved; everything in front of them has to be right"""
    riff, size, wave, sixteen, kind, channels, hz, second, each, bits, junk, skip = struct.unpack_from("<4sI8sIHHIIHH4sI", b)
    assert (riff, wave, junk, b[FIRST - 8:FIRST - 4]) == (b"RIFF", b"WAVEfmt ", b"JUNK", b"data"), b[:60]
    assert (size, skip, struct.unpack_from("<I", b, FIRST - 4)[0]) == (len(b) - 8, FIRST - 52, len(b) - FIRST), (len(b), size, skip)
    assert (sixteen, kind, bits, each, second) == (16, 1, 16, 2 * channels, hz * 2 * channels) and channels in (1, 2), b[20:36]
    return np.frombuffer(b, "<i2", offset=FIRST).reshape(-1, channels), hz


def heard(name="ear"):
    return np.fromfile(D / name, "<i2").reshape(-1, 2)


def places_of(piece, y):
    """at which samples of y it is to be heard"""
    b, p, at, i = y.tobytes(), piece.astype("<i2").tobytes(), [], -1
    while (i := b.find(p, i + 1)) >= 0:
        if i % 4 == 0:
            at.append(i // 4)
    return at


def same(a, b, what):
    assert len(a) == len(b), f"{what}: {len(a)} samples instead of {len(b)}"
    off = np.flatnonzero((a.astype(int) != b).any(1))
    assert not len(off), f"{what}: {len(off)} of {len(a)} samples are others, the first at {off[0]}: {a[off[0]]} and not {b[off[0]]}"


def untouched(img, before, new=(), but=()):
    """all that was there is as it was, nothing else came, nothing lies hidden there, and the file system is right"""
    now = recordings(img)
    assert {k: v for k, v in now.items() if k not in new} == before and {*new} <= {*now}, f"{[*now]}, and not {[*before, *new]}"
    assert not recordings(img, True), f"still there: {[*recordings(img, True)]}"
    in_order(img, but)
    return now


# ---------- what is heard, and what is saved ----------

def to(which):
    """from Deep to this voice"""
    return "next,wait:150," * (which - DEEP)


def heard_and_saved(which, hz, channels):
    """It is opened with the voice of last time: so that one is there from the first sample on. What is heard, and then what is saved, is what the voice alone makes of it"""
    x, name = sound(2.2, hz, channels), NAMES[which]
    img = storage("a.img", [memo(x, hz=hz), memo(sound(1, seed=2), "MEMO0002.WAV", "2026-12-27 09:05")])
    had = recordings(img)
    out = run(img, PAGE + to(which) + f"expect:text={name}$,back,wait:600,expect:screen=12,expect:text=Memo 1$,{MENU}wait:3300,expect:text=Memo 1$,expect:text={name}$,expect:text=Save$,gaps:0,"
              f"play,wait:200,expect:text=Saving...$,expect:text=Stop$,expect:notext=Save$,{DONE}took:saved,wait:600,expect:notext=Save$,expect:speaker,"
              f"back,wait:900,expect:screen=12,expect:text=Memo 1 {name}$,expect:text=Today 14:32$,expect:text=Memo 1$,gaps:0", EAR=D / "ear", **FAST)
    now = untouched(img, had, [f"Memo 1 {name}.WAV"])
    y, rate = samples(now[f"Memo 1 {name}.WAV"])
    assert rate == hz
    same(y, to_keep(x, which, hz), "saved")
    want = spoken(begun(x, hz), which, hz)[:len(x)]
    at = places_of(want[hz // 2:hz // 2 + 999], heard())
    assert at, "it is not to be heard"
    first = at[which == DEEP] - hz // 2  # that one was heard before, too
    soft = hz // 50  # at the very beginning it comes up from silence
    same(heard()[first + soft:first + len(x)], want[soft:], "heard")
    return f"saved after {re.search(r'saved: (.*)', out)[1]}"


def from_voice_to_voice():
    """Another one is heard at once: how long after the button the sound is another, and how long until the new voice itself is there"""
    img, soon, there = storage("a.img", [memo(sound(6))]), [], []
    for which in range(len(NAMES)):
        begin = PAGE + ("m,wait:150," if not which else to(which)) + f"expect:text={NAMES[which]}$,wait:1000,heard,"
        ears = []
        for name, key in ("stays", ""), ("goes", "next,"):
            shutil.copy(img, D / f"{name}.img")
            n = 60 * HZ // 1000 + int(re.search(r"heard (\d+)", run(D / f"{name}.img", begin + key + "wait:700,gaps:0", EAR=D / name, DRAW=1700, **FAST))[1])  # the next step begins 60 ms after that
            ears.append(heard(name))
        least = min(map(len, ears))
        other = int(np.flatnonzero((ears[0][:least] != ears[1][:least]).any(1))[0])
        loud = np.abs(ears[1][other + 20:].astype(int)).max(1) > 300
        assert other >= n - 1, "it knew before the button was pressed"
        soon.append((other - n) * 1000 / HZ)
        there.append(soon[-1] + np.flatnonzero(loud)[0] * 1000 / HZ)
    assert max(soon) < 100 and max(there) < 150, (soon, there)
    return f"it is another sound after at most {max(soon):.0f} ms, and the new voice is there after {max(there):.0f} ms"


def every_press_is_answered(kind):
    """within 80 ms the name of the next voice is there, whatever goes on: most of all where it begins again, which takes longest with some kinds of songs"""
    if kind == "memo":
        begin, img, first = PAGE, storage("a.img", [memo(sound(.9))]), DEEP
    else:
        begin, img, first = SONG + MARKS, songs(kind), 0
    run(img, begin + "".join(f"next,wait:80,expect:text={NAMES[(first + i) % 10]}$,wait:{i * 7 % 40}," for i in range(1, 91)) + "gaps:0", DRAW=1700, **FAST)


def what_the_buttons_do():
    """Next and VOL lead to the voice that follows, M and Prev to the one before, and around the ends. A whole recording as it was is there already: that is not saved"""
    img = storage("a.img", [memo(sound(2))])
    had = recordings(img)
    at = lambda i: f"expect:text={NAMES[i % 10]}$,expect:speaker,"  # noqa: E731
    around = "".join(f"{key},wait:200," + at(DEEP + i) for i, key in zip(range(1, 11), ("next", "down") * 5)) + "".join(f"{key},wait:200," + at(DEEP - i) for i, key in zip(range(1, 11), ("m", "prev") * 5))
    run(img, PAGE + at(DEEP) + around + "m,wait:200," + at(0) + "forget,wait:900," + at(0) + "expect:notext=Save$,play,wait:200,expect:text=Choose a voice first$," + at(0) + "wait:2500,gaps:0,"
        "back,wait:700,expect:screen=12,expect:quiet,expect:text=Memo 1$", REDRAW=1)
    untouched(img, had)
    # without volume buttons M and the one beside it are the volume, as where a song plays
    run(img, PAGE + "next,wait:200,expect:text=High$,m,wait:300,expect:text=13$,expect:notext=Deep$,down,wait:300,expect:text=12$,expect:notext=Giant$,prev,wait:200,expect:text=Deep$", NOVOL=1)
    untouched(img, had)


def kept_twice():
    """A second one of the same voice has a number behind it. What was saved has a sign, and is not saved again by a second press; the page stays as it is"""
    x = sound(1.5)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    save = "play," + DONE + "wait:2600,"
    run(img, PAGE + to(ROBOT) + save + "play,wait:300,expect:text=Saved in Memos$,wait:2600,next,wait:200,expect:text=Save$," + save + "prev,wait:200,expect:notext=Save$,back,wait:900,"
        "expect:text=Memo 1 Whisper$,down,wait:200,expect:text=Memo 1 Robot$,down,wait:200,expect:text=Memo 1$," + MENU + "wait:500,expect:text=Robot$," + save + "back,wait:900,expect:text=Memo 1 Robot 2$,"
        # a clip can have another voice as well
        + MENU + "wait:900,expect:text=Memo 1 Robot 2$,expect:text=Robot$," + "prev,wait:150," * 3 + save + "back,wait:900,expect:text=Memo 1 Robot 2 Deep$", CLOCK="2026-12-30 14:32:10", **FAST)
    new = ["Memo 1 Robot.WAV", "Memo 1 Robot 2.WAV", "Memo 1 Whisper.WAV", "Memo 1 Robot 2 Deep.WAV"]
    now = untouched(img, had, new)
    assert now[new[0]] == now[new[1]], "the second one is another"
    same(samples(now[new[3]])[0], to_keep(samples(now[new[1]])[0], DEEP), "a voice of a voice")


def odd_names():
    """the new name comes from the old one, whatever that is, and is never too long"""
    names = ["L" * 251 + ".wav", "\U0001f3b5" * 62 + ".WAV", "ß" * 125 + ".WaV", "07 - Song.wav", "a.b.c.wav", "%s%n.wav", "x .wav", "Radio 7 1.WAV"]
    want = ["L" * 179 + " Deep", None, None, "Song Deep", "a.b.c Deep", "%s%n Deep", "x  Deep", "Radio 7 1 Deep"]
    x, got = sound(.6), []
    for name in names:
        img = storage("a.img", [memo(x, name)])
        had = recordings(img)
        run(img, PAGE + "play," + DONE + "wait:900,back,wait:900,expect:screen=12,down,wait:300,m,wait:900", **FAST)
        got += recordings(img).keys() - had.keys()
        untouched(img, had, got[-1:])
    for g, w in zip(got, want):
        assert g.endswith(" Deep.WAV") and (not w or g == w + ".WAV") and len(g.encode("utf-16-le")) < 512, (g, w)
    assert len(got) == len(names), got


def in_every_language():
    """the names of the voices become names of files: no sign that these cannot have, and short enough"""
    where, bad = SIM.parent.parent / "lang", []
    for f in sorted(set(where.glob("*.txt")) - {where / "en.txt"}):  # that one has the notes for translators
        lines = f.read_text(encoding="utf-8").splitlines()
        for name in NAMES[1:] + ["clip"]:
            to_ = [b.strip() for a, sep, b in (line.partition("=") for line in lines) if sep and a.strip() == name]
            bad += [(f.name, name, t) for t in to_ if re.search(r'["*:<>?|\\/\x00-\x1f]', t) or t != t.strip() or t.endswith(".") or len(t.encode()) > 60]
    assert not bad, bad


# ---------- a part of a song ----------

# kind: its rate, how it is made, and how long before a whole second a part of it begins at the most: where a block does. 1 = anywhere in that second, as only the place in the file is known
AAC = ["-c:a", "aac", "-aac_pns", "0", "-b:a", "160k"]
KINDS = {"mp3": (44100, ["-b:a", "160k"], 1), "varying.mp3": (48000, ["-q:a", "3"], 1), "mp2": (44100, ["-b:a", "192k"], 1), "wav": (44100, [], 0), "flac": (44100, [], .25), "hi.flac": (96000, ["-sample_fmt", "s32"], .25),
         "m4a": (44100, [*AAC, "-movflags", "+faststart"], .025), "aac": (44100, AAC, 1), "ogg": (44100, ["-c:a", "libvorbis", "-q:a", "5"], 0), "48.ogg": (48000, ["-c:a", "libvorbis"], 0),
         "wma": (44100, ["-c:a", "wmav2", "-b:a", "128k"], 0), "ape": (44100, None, 0), "low.mp3": (22050, ["-ac", "1", "-b:a", "48k"], 1)}
ON = "expect:screen=100,expect:speaker,"
SONG = "wait:3500,play,wait:600,play,wait:600,play,wait:1800," + ON
OPTIONS = "voldn,volup,wait:200,state,m,wait:300,expect:screen=8,"  # a part begins and ends with the second in which this menu was opened
MARKS = ("wait:2000," + OPTIONS + "down,wait:120," * IN_SONG["part"] + "expect:text=Repeat part$,play,wait:700,expect:screen=100,wait:1300," + OPTIONS + "expect:text=Repeat to here$,play,wait:1500,"
         + OPTIONS + "expect:text=Stop repeating$,down,wait:200,expect:text=Save this part$,play,wait:900,expect:text=Original$,")


def music(kind, secs=20):
    """a song of that kind, in both ears something else, and never the same twice"""
    hz, how, _ = KINDS[kind]
    x, f, plain = sound(secs, hz, 2), D / f"song.{kind}", D / "plain.wav"
    if how is None:
        return ape.ape(array.array("h", x.tobytes()), hz)
    plain.write_bytes(wav(x, hz))
    sh("ffmpeg", "-v", "error", "-y", "-i", plain, *how, "-map_metadata", "-1", f)
    return f.read_bytes()


def songs(kind, **more):
    """a storage with such a song, and another one behind it"""
    return storage("a.img", others=[(f"/Music/A/1.{kind.split('.')[-1]}", music(kind)), ("/Music/A/2.mp3", song(2))], **more)


def part_of(kind):
    """It is heard round and round without a seam, each time as long to the sample. What is saved is what the song has there, and the song goes on where the part begins"""
    img = songs(kind)
    out = run(img, SONG + MARKS + "expect:text=1$,wait:11000,gaps:0,play," + DONE + "took:saved,wait:600,gaps:0,back,wait:900," + ON + "expect:text=1$,state,wait:900,gaps:0", EAR=D / "ear", **FAST)
    now = untouched(img, {}, ["1 clip.WAV"])
    y, hz = samples(now["1 clip.WAV"])
    both = np.column_stack([y[:, 0], y[:, -1]])
    assert hz == (48000 if kind == "hi.flac" else KINDS[kind][0]) and y.shape[1] == (1 if kind == "low.mp3" else 2), (hz, y.shape)
    secs, (a, b) = len(y) / hz, [int(t) for t in re.findall(r"(\d+) of (?:19|20|21) s", out)[:2]]  # from that second to the end of the other one; each may end while the button goes down
    assert secs in (b - a, b + 1 - a, b + 2 - a), (secs, a, b)
    ear, begins = heard(), int(re.search(r"begins (\d+) at", out)[1])
    late = hz // 5  # after a jump the decoder may need a while until it makes the same samples again as on the way through
    at = [i - late for i in places_of(both[late:late + 999], ear)]
    assert len(at) >= 7, f"it is heard {len(at)} times"
    song, _, *rounds, _, _ = at  # the song on its way through, and when it repeats the part itself; then this page, once more after it has saved, and the song again
    begins, early = (song - begins) / hz, KINDS[kind][2]
    assert a - .1 <= begins <= a + 1.1, f"it begins at {begins:.3f} s, and {a} s was on show"
    assert early == 1 or -begins % 1 <= early, f"it begins {-begins % 1:.3f} s before a whole second"
    soft, first = hz // 100, rounds[0]
    same(both[late:-late], ear[song + late:song + len(y) - late], "saved, and what the song has there")
    same(both[late:-soft], ear[first + late:first + len(y) - soft], "saved, and what was heard here")
    want = ear[first + len(y) - soft:first + len(y)].astype(int) * np.arange(soft)[::-1, None]
    same(both[-soft:], np.sign(want) * (np.abs(want) // soft), "its end")
    apart, breath = {b - a for a, b in zip(rounds, rounds[1:])}, hz / 2 if kind == "ape" else 0  # that kind may need a while until it has the first sample
    assert all(len(y) <= n <= len(y) + breath for n in apart), f"from one beginning to the next: {apart} samples, and not {len(y)}"
    for a in rounds[1:-1]:
        same(ear[a + late:a + len(y)], ear[first + late:first + len(y)], "the next time")
    if not breath:
        same(ear[rounds[1]:rounds[1] + late], ear[rounds[2]:rounds[2] + late], "how it begins again")
    return f"{secs:.0f} s, heard {len(at)} times, saved after {re.search(r'saved: (.*)', out)[1]}"


def few_at_the_end(kind, n):
    """What is over sooner than a strip of a picture is drawn would be heard twice. So no piece is that short where it begins again: not the last one of a part, whose length
    is a number of seconds, and not the last one of a recording, or of the breath behind it"""
    if kind == "memo":
        img, begin = storage("a.img", [memo(sound(3, 44100)[:1152 * 50 + n], "Beat.WAV", hz=44100)]), PAGE
    else:
        img, begin = songs(kind), SONG + MARKS.replace("wait:1300,", f"wait:{n},")
    run(img, begin + "wait:160000,expect:speaker,gaps:0")


def one_of_many_songs():
    """A long recording of an internet radio has all its songs in one file, and how long each is only shows when it is opened. This page opens the file itself: so it has to
    look for the part behind a hundred of them, for seconds. Meanwhile it is there, and every press is answered"""
    first, names, setup, *rest = oggs.packets(music("ogg", 110))
    each = len(rest) // 150  # 110 short ones, and behind them the one with the part, of half a minute
    ends = [*range(0, 111 * each, each), len(rest)]
    many = b"".join(x for i, (a, b) in enumerate(zip(ends, ends[1:])) for x in oggs.stream([first, names, setup, *rest[a:b]], i + 1))
    img = storage("a.img", others=[("/Music/A/1.ogg", many), ("/Music/A/2.mp3", song(2))])
    far = SONG + "wait:84000," + MARKS.replace("play,wait:900,expect:text=Original$,", "play,wait:250,expect:text=1$,expect:text=Original$,expect:text=Save$,expect:quiet,")
    voices = "".join(f"next,wait:80,expect:text={NAMES[i % 10]}$," for i in range(1, 11))
    run(img, far + voices + "expect:quiet,back,wait:900,expect:screen=100,expect:text=1$,until:speaker,wait:900," + ON, **FAST)
    out = run(img, far + "until:speaker,took:heard,wait:9000,gaps:0,play,wait:80,expect:text=Saving...$,expect:quiet,back,wait:80,expect:text=Stopped$,until:speaker,play," + DONE
              + "took:saved,until:speaker,wait:600,gaps:0,back,until:speaker," + ON, EAR=D / "ear", **FAST)
    y, hz = samples(untouched(img, {}, ["1 clip.WAV"])["1 clip.WAV"])
    ear, late = heard(), hz // 5
    at = [i - late for i in places_of(y[late:late + 999], ear)]
    assert len(at) >= 4, f"it is heard {len(at)} times"
    same(y[late:-late], ear[at[0] + late:at[0] + len(y) - late], "saved, and what the song has there")
    return f"{len(y) / hz:.0f} s, heard {len(at)} times, the first time after {at[0] / hz:.0f} s; {', '.join(re.findall(r'(?:heard|saved): .*', out))}"


def its_row_goes_away(row, stays):
    """Next on the headphones in the menu of that song: the part is over, and so the menu has a row less. What was in the light is so still, or else the one before it"""
    bt = "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200," + SONG.replace("wait:3500,", "", 1).replace("speaker", "headphones")
    marks = MARKS[:MARKS.index("down,wait:200,expect:text=Save this part$")]
    light = [f"down,wait:200,expect:on={t}$," for t in ("Save this part", "Show in folder", "Use as alarm", "Delete song")]
    at = [t for t in light if row in t][0]
    run(songs("mp3"), bt + marks + "".join(light[:light.index(at) + 1]) + f"btkey:4b,wait:900,expect:headphones,expect:screen=8,expect:on={stays}$,back,wait:400,expect:screen=100,expect:text=2$", BTPAIRED=1)


# ---------- when something goes wrong ----------

LEFT = ("belong to nothing", "the two tables differ", "free: ", "in use", "clusters instead of")  # what a cut may leave in the tables of any file system


def own_of(img, own):
    """the card, and which storage is the player's own"""
    return (None, {"own": img}) if own else (img, {})


def look_at(img, had, whole, name):
    """Nobody may ever see less than all of it: on a computer, in Files, or in Music"""
    seen = recordings(img)
    assert {k: v for k, v in seen.items() if k != name} == had, [*seen]
    assert name not in seen or seen[name] == whole, f"{name} is there with {len(seen[name])} of {len(whole)} bytes"
    return name in seen, bool(recordings(img, True))


def cut_at_any_write(kind, which):
    """The power goes at any moment. Then the new one is there, whole, or nothing of it can be seen; and the next time the page is opened what was left is gone, and the room is free again"""
    own, x, name = kind == "own", sound(1.3), f"Memo 1 {NAMES[which]}.WAV"
    img = storage("a.img", [memo(x), Rec("Radio 7 1.WAV", "2026-12-27 08:15", 2, 2)], own=own, kind="fat32" if own else kind)
    base = img.rename(D / "base.img")
    shutil.copy(base, img)
    had = recordings(base)
    card, more = own_of(img, own)
    page = PAGE.replace("down,wait:200,", "down,wait:200,expect:text=Memo 1$,", 1)
    run(card, page + to(which) + "play," + DONE + "wait:900", BOTHLOG=D / "log", **more, **FAST)
    whole, log = recordings(img)[name], (D / "log").read_bytes()
    same(samples(whole)[0], to_keep(x, which), "saved")
    writes, states, tried = len(log) // 516, [], 0
    with open(base, "r+b") as f:
        for i in range(writes):
            at, = struct.unpack_from("<I", log, i * 516)
            assert at >> 31 == own, "it has written to the other storage"
            f.seek((at & 0x7FFFFFFF) * 512)
            f.write(log[i * 516 + 4:i * 516 + 516])
            f.flush()
            states.append(look_at(base, had, whole, name))
            in_order(base, but=LEFT)
            if states[-1] != (states[-2] if i else (False, False)) or i % (writes // 5 + 1) == writes // 10 or (states[-1][1] and i == writes - 2):
                again = D / "again.img"
                shutil.copy(base, again)
                card, more = own_of(again, own)
                run(card, page + "wait:500,back,wait:900,expect:screen=12", **more, **FAST)
                now, hidden = look_at(again, had, whole, name)
                assert now == states[-1][0] and not hidden, f"after write {i + 1} of {writes} the draft is still there"
                in_order(again, but=LEFT)
                tried += 1
    assert states[-1] == (True, False) and (False, True) in states, states[-3:]
    in_order(base)
    return f"{writes} writes, opened again after {tried} of them"


def brim(img, clusters):
    """only so many are free on it"""
    v = fat.Volume(fat.Sparse(img))
    v.settle()
    v.check()
    if v.free > clusters:
        v.add("/fill.bin", b"", size=(v.free - clusters) * v.size)
    v.settle()
    return v


def no_room():
    """It is said at once, all sounds on, and nothing is left behind. What the card has no room for goes to the player's own storage, if that has some"""
    x = sound(3)
    says = "play,until:text=The card is full$,wait:900,expect:text=Save$,expect:speaker,next,wait:200,expect:text=Whisper$,expect:text=Save$,wait:900,gaps:0,back,wait:900,expect:text=Memo 1$"
    for free in 0, 1:
        img = storage("a.img", [memo(x)], mb=60)
        brim(img, free)
        had = recordings(img)
        run(img, PAGE + to(ROBOT) + says, **FAST)
        untouched(img, had)
    own = storage("own.img", own=True)
    run(img, PAGE + to(ROBOT) + "play,until:text=Saved in the player$,took:saved,wait:600,back,wait:900,expect:text=Memo 1 Robot$,expect:text=Memo 1$", own=own, **FAST)
    untouched(img, had)
    same(samples(untouched(own, {}, ["Memo 1 Robot.WAV"])["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "on the other storage")
    brim(own, 1)
    there = recordings(own)
    run(img, PAGE + to(ROBOT) + "play,until:text=The card is full$,wait:900,expect:text=Save$,expect:speaker", own=own, **FAST)
    untouched(img, had)
    untouched(own, there)


def too_long():
    """a WAV file cannot have more than 4 GB: twelve hours and a half with an echo would. That is said, and not that the card is full"""
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 45000)])
    run(img, PAGE + to(ECHO) + "play,until:text=Too long$,wait:900,expect:text=Save$,expect:speaker," + "prev,wait:200," * (ECHO - ROBOT) + "play,until:text=The card is full$,wait:900,expect:text=Save$,back,wait:900,expect:text=Memo 1$", **FAST)
    assert [e.path for e in fat.Volume(fat.Sparse(img)).tree() if e.path.startswith("/REC/")] == ["/REC/MEMO0001.WAV"], "something is left"


def full_on_the_way():
    """the card says that it has room, and has not: it ends in the middle, and all that was written is gone again"""
    img = storage("a.img", [memo(sound(6))], mb=400)
    v = brim(img, 3)
    v.put(v.ss + 488, struct.pack("<I", (200 << 20) // v.size))  # so much is free, says the card
    had = recordings(img)
    run(img, PAGE + to(ROBOT) + "play,until:text=Can't save: is it full?$,wait:900,expect:text=Save$,expect:speaker,gaps:0,back,wait:900,expect:screen=12,expect:text=Memo 1$", **FAST)
    now = recordings(img)
    assert now == had and not recordings(img, True), [*now]
    in_order(img, but=("free: ",))


def card_pulled_out(when):
    """while it is heard, or at that write while it is saved: it says so, and the list is there. Once the card is back nothing is left of it but the recording"""
    x = sound(6)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    out = "cardout,until:text=Card removed$," if not when else f"pull:{when},play,wait:2500,"
    run(img, PAGE + to(ROBOT) + "wait:900," + out + "wait:1500,expect:notext=Saved in Memos$,expect:quiet,cardin,wait:3500," + "back,wait:400," * 3 + "expect:screen=0", **FAST)
    look_at(img, had, b"", "")
    run(img, PAGE + "expect:speaker,wait:500,back,wait:900,expect:screen=12,expect:text=Memo 1$", **FAST)
    assert recordings(img) == had and not recordings(img, True), [*recordings(img)]
    in_order(img, but=LEFT)


def card_of_a_song_pulled_out(before):
    """while a part of it is heard, saved, or has been saved: then comes Music with what there is now, as from Now playing, and not the folder of that song without any in it"""
    run(songs("mp3"), SONG + MARKS + before + "cardout,until:text=Card removed$,wait:900,expect:screen=1,expect:text=Insert an SD card$,expect:notext=No songs here,wait:5000,expect:notext=No songs here,cardin,wait:3500,expect:text=Music$", **FAST)


def card_fails(how):
    """many transfers go wrong, as with a card that wears out. What is heard or saved has nothing missing, or else it says that it could not; and the recordings are as they were"""
    x = sound(4)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    out = run(img, PAGE + to(ROBOT) + f"{how},play,wait:9000,err:0,texts,wait:900,expect:screen=12", **FAST)
    now = recordings(img)
    if "Saved in Memos" in [w for p in said(out) for w in p]:
        same(samples(now["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "saved")
    else:
        assert now == had, [*now]
    assert {k: v for k, v in now.items() if k in had} == had
    run(img, PAGE + "wait:300,back,wait:900", **FAST)
    assert not recordings(img, True)
    in_order(img, but=LEFT)
    return "saved all the same" if len(now) > len(had) else "not saved"


def card_fails_once(n):
    """a single transfer goes wrong, whichever it is: the page stays. If it was one that writes, nothing was saved, it says so, and the next press saves it. With 27 to 30 only one
    of the card's tables knows of the new file by then: as after a cut, its first 16 KB belong to nothing"""
    x = sound(4)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    out = run(img, PAGE + to(ROBOT) + f"once:{n},play,wait:9000,expect:app=30,expect:speaker,texts,play,wait:9000,expect:app=30,expect:speaker,back,wait:900,expect:text=Memo 1 Robot$", **FAST)
    now = untouched(img, had, ["Memo 1 Robot.WAV"], ("free: ", "belong to nothing") if 27 <= n <= 30 else ())
    same(samples(now["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "saved")
    disk = fat.Volume(fat.Sparse(img))
    lost = [int(w.split()[0]) for w in disk.check() if "belong to nothing" in w]
    assert sum(lost) * disk.size <= 16384, lost
    return "at once" if "Saved in Memos" in [w for p in said(out) for w in p] else "the second time"


def card_is_locked():
    """a part of a song is heard all the same. It goes to the player's own storage; and if there is none, it says why it is not saved"""
    img, lock = songs("mp3"), "readonly:2,cardout,wait:900,cardin,wait:900,"
    run(img, lock + SONG + MARKS + "play,wait:500,expect:text=Card is locked$,wait:900,expect:speaker,expect:text=Save$,gaps:0,back,wait:1500," + ON, **FAST)
    untouched(img, {})
    own = storage("own.img", own=True)
    run(img, lock + SONG + MARKS + "play,until:text=Saved in the player$,wait:900,expect:speaker,gaps:0,back,wait:1500," + ON, own=own, **FAST)
    untouched(img, {})
    samples(untouched(own, {}, ["1 clip.WAV"])["1 clip.WAV"])


def spoiled(seed):
    """a file that is not what it says: it is heard as far as it goes, or it says that it cannot be read; what is saved of it is whole in itself"""
    r, x = random.Random(SEED * 1000 + seed), sound(3, seed=seed)
    b = bytearray(wav(x) if seed % 2 else mp3(3, 96))
    for _ in range(r.randint(1, 4)):
        k = r.randrange(HEAD - 300, len(b)) if r.random() < .7 and len(b) > HEAD else r.randrange(60)
        if r.random() < .3:
            b = b[:k + 60]
        else:
            b[k:k + 4] = r.choice((r.randbytes(4), b"\0\0\0\0", b"\xff\xff\xff\xff", b"data", struct.pack("<I", r.randrange(1 << 24))))
    img = storage("a.img", [Rec("MEMO0001." + ("WAV" if seed % 2 else "MP3"), "2026-12-28 09:05", data=bytes(b)), memo(sound(1), "MEMO0002.WAV", "2026-12-27 09:05")])
    had = recordings(img)
    run(img, LIST + "down,wait:200,next,wait:200,play,wait:1500,next,wait:2500,play,wait:6000,back,wait:900,back,wait:400,back,wait:400,back,wait:400,expect:screen=0", **FAST)
    now = recordings(img)
    assert {k: v for k, v in now.items() if k in had} == had and not recordings(img, True)
    for k, v in now.items():
        if k not in had:
            samples(v)
    in_order(img)


def not_to_be_read():
    """It says so, and the list is there, with just this recording in the light"""
    files = [memo(sound(1)), Rec("MEMO0002.MP3", "2026-12-28 09:06", data=b"no sound" * 999), memo(sound(1), "MEMO0003.WAV", "2026-12-28 09:07")]
    img = storage("a.img", files)
    had = recordings(img)
    its_menu = "next,wait:300,expect:text=Change voice$,expect:text=Memo 2$,expect:notext=Memo 1$,expect:notext=Memo 3$,"
    run(img, LIST + "down,wait:200,down,wait:200," + its_menu + "play,wait:2500,expect:screen=12,expect:text=Can't read it$," + its_menu + "back,wait:200,expect:text=Memo 2$")
    untouched(img, had)


# ---------- with all else that goes on ----------

RINGS = "until:rings=1,wait:3000,back,wait:900,until:rings=0,"


def alarm_in_between():
    """It comes first. While something was being saved, that is done from its beginning afterwards; else the page is there again, and waits silently for Play"""
    x = sound(25)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    at = {"CLOCK": "2026-12-30 06:59:44" + chip("2026-12-30 07:00", 0)}  # about 16 s after the start
    run(img, PAGE + to(ROBOT) + RINGS + "wait:900,expect:screen=12,expect:quiet,expect:text=Robot$,expect:text=Play$,next,wait:300,expect:text=Whisper$,expect:quiet,play,wait:300,expect:speaker,expect:text=Save$,back,wait:900,expect:text=Memo 1$", **at, **FAST)
    untouched(img, had)
    run(img, PAGE + to(ROBOT) + "wait:7000,play,wait:200,expect:text=Saving...$," + RINGS + "expect:text=Saving...$," + DONE + "wait:900,expect:text=Robot$,back,wait:900,expect:text=Memo 1 Robot$", **at)
    same(samples(untouched(img, had, ["Memo 1 Robot.WAV"])["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "saved")
    img = songs("mp3")  # and a part of a song: it is still that part, and the song goes on in the end
    run(img, SONG + MARKS + RINGS + "wait:900,expect:screen=12,expect:quiet,expect:text=Original$,play,wait:300,expect:speaker,play," + DONE + "wait:600,back,wait:1500," + ON + "expect:text=1$",
        CLOCK="2026-12-30 06:59:41" + chip("2026-12-30 07:00", 0), **FAST)
    y, hz = samples(untouched(img, {}, ["1 clip.WAV"])["1 clip.WAV"])
    assert len(y) % hz == 0 and 3 < len(y) / hz < 9, len(y) / hz


def headphones_pulled_out():
    """It falls silent, and stays so until Play: no other button lets the loudspeaker sound. Nor does what was being saved meanwhile, nor the song to which Back leads"""
    img = storage("a.img", [memo(sound(6))])
    had = recordings(img)
    into = "ladder:700," + PAGE + "expect:wired,"
    run(img, into + "ladder:837,wait:900,expect:quiet,expect:text=Play$,next,wait:900,expect:quiet,expect:text=High$,m,wait:900,expect:quiet,expect:text=Deep$,play,wait:600,expect:speaker,"
        "expect:text=Save$,back,wait:900,expect:text=Memo 1$", **FAST)
    untouched(img, had)
    run(img, into + "play,wait:300,expect:text=Saving...$,ladder:837," + DONE + "wait:900,expect:quiet,expect:text=Play$,play,wait:600,expect:speaker")
    untouched(img, had, ["Memo 1 Deep.WAV"])
    img = songs("mp3")
    run(img, "ladder:700," + SONG.replace("speaker", "wired") + MARKS.replace("wait:900,expect:text=Original$", "wait:900,expect:wired") + "ladder:837,wait:900,expect:quiet,back,wait:1500,expect:screen=100,expect:quiet,play,wait:900," + ON, **FAST)


def in_bluetooth_headphones():
    """it is heard in them, at once, and when they are lost the loudspeaker stays silent"""
    img = storage("a.img", [memo(sound(6))])
    had = recordings(img)
    into = PAGE.replace("wait:3500,", "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,", 1)
    run(img, into + "wait:600,expect:headphones,next,wait:400,expect:headphones,expect:text=High$,play," + DONE + "wait:900,expect:headphones,gaps:0,btaway:1,wait:2500,expect:quiet,next,wait:900,expect:quiet,"
        "back,wait:900,expect:quiet,expect:screen=12", BTPAIRED=1, **FAST)
    untouched(img, had, ["Memo 1 High.WAV"])


def a_computer_asks(when):
    """A program on a computer wants the storages: then they are its own, silent and with nothing half done in them. What has only just begun to be saved is given up.
    Later the processor runs so fast that a computer does not see the player (speed.c): then the recording is whole before the drives come"""
    x, name = sound(5), "Memo 1 Robot.WAV"
    img = storage("a.img", [memo(x), memo(sound(2), "MEMO0002.WAV", "2026-12-27 09:05")])
    had, whole = recordings(img), when == "saves"
    asks = {"sounds": "wait:400,expect:speaker,pc:show,", "begins": "play,pc:show,", "saves": "play,wait:900,expect:text=Saving...$,pc:show,"}[when]
    run(img, PAGE + to(ROBOT) + asks + "until:text=Connected$,expect:wish=5,expect:drives=1,expect:quiet,wait:2000,pc:done,wait:2500,expect:wish=0,expect:drives=0,expect:screen=12,expect:quiet,"
        f"expect:{'text' if whole else 'notext'}=Memo 1 Robot$,next,wait:300,expect:text=Change voice$,expect:text=Memo 1$,play,wait:900,expect:speaker", USB=1, PC=1, **FAST)
    now = untouched(img, had, [name] if whole else [])
    if whole:
        same(samples(now[name])[0], to_keep(x, ROBOT), "saved")


def left_alone():
    """It sounds for three minutes after the last button, then it waits silently, and the light goes out. What is being saved goes on in the dark"""
    img = storage("a.img", [memo(sound(6))])
    had = recordings(img)
    run(img, PAGE + "wait:170000,expect:speaker,expect:light,wait:20000,expect:quiet,wait:60000,expect:dark,expect:app=30,voldn,wait:900,expect:light,expect:text=Play$,expect:quiet,play,wait:600,expect:speaker,gaps:0", **FAST)
    untouched(img, had)
    x = sound(240)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    run(img, PAGE + to(ROBOT) + "play,wait:65000,expect:dark,until:text=Saved in Memos$,took:saved", WRITE=3000)
    same(samples(untouched(img, had, ["Memo 1 Robot.WAV"])["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "saved")


def power_button():
    """its menu lies over the page, which is silent then and goes on after it; and switched off while it saves it leaves nothing"""
    x = sound(20)
    img = storage("a.img", [memo(x)])
    had = recordings(img)
    run(img, PAGE + "power,wait:600,expect:quiet,back,wait:900,expect:speaker,expect:text=Deep$,next,wait:300,expect:text=High$,expect:speaker,gaps:0", **FAST)
    untouched(img, had)
    run(img, PAGE + to(ROBOT) + "play,wait:600,power,wait:900,back,wait:300,expect:text=Saving...$," + DONE + "wait:900,expect:speaker")
    now = untouched(img, had, ["Memo 1 Robot.WAV"])
    same(samples(now["Memo 1 Robot.WAV"])[0], to_keep(x, ROBOT), "saved")
    run(img, PAGE + to(WHISPER) + "play,wait:600,power,wait:300,play,wait:9000")
    untouched(img, now)


def stopped():
    """Back ends it: nothing is left, and the page is as it was"""
    img = storage("a.img", [memo(sound(20))])
    had = recordings(img)
    run(img, PAGE + to(ROBOT) + "play,wait:900,expect:text=Saving...$,expect:text=Stop$,next,wait:200,play,wait:200,m,wait:200,back,wait:300,expect:text=Stopped$,wait:2500,expect:text=Save$,expect:text=Robot$,expect:speaker,"
        "next,wait:200,expect:text=Whisper$,back,wait:900,expect:text=Memo 1$")
    untouched(img, had)


def part_of_a_memo():
    """from where it plays. Once it is saved, Back leads to the list, and there it is in the light: a recording as any other. Else the memo goes on"""
    x = sound(20)
    img = storage("a.img", [memo(x), memo(sound(2), "MEMO0002.WAV", "2026-12-27 09:05")])
    had = recordings(img)
    begin = LIST + "down,wait:200,play,wait:900," + ON
    run(img, begin + MARKS + "expect:text=Memo 1$,back,wait:1500," + ON + "expect:text=Memo 1$", **FAST)
    untouched(img, had)
    run(img, begin + MARKS + "play," + DONE + "wait:600,back,wait:900,expect:screen=12,expect:quiet,expect:text=Memo 1 clip$,expect:text=Today 14:32$,play,wait:900," + ON + "expect:text=Memo 1 clip$,"
        "back,wait:600,expect:screen=12,expect:text=Memo 1 clip$,back,wait:900,expect:screen=11", **FAST)
    y, hz = samples(untouched(img, had, ["Memo 1 clip.WAV"])["Memo 1 clip.WAV"])
    at = places_of(np.column_stack([y[:, 0]] * 2)[999:5999], np.column_stack([x[:, 0]] * 2))
    assert hz == HZ and len(at) == 1 and (at[0] - 999) % HZ == 0, at
    same(y[999:-240], x[at[0]:at[0] + len(y) - 999 - 240], "the part")


def its_sign():
    """It says what made a recording, and another voice does not change that: with Echo and Hall a memo is in stereo, and still from the microphone. A part of a song
    has the note of Pulse, whatever its rate"""
    img = storage("a.img", [memo(sound(1)), Rec("Radio.MP3", "2026-12-27 09:05", 4, 2, kbps=192), memo(sound(1, 44100, 2), "Beat.WAV", "2026-12-26 09:05", 44100)],
                  others=[("/Music/A/1.mp3", music("varying.mp3"))])  # with 48000 a second, like the radio
    had, names, sign = recordings(img), ["1 clip", "Memo 1 Echo", "Memo 1", "Radio", "Beat"], {}
    run(img, PAGE + to(ECHO) + "play," + DONE, **FAST)
    run(img, SONG + MARKS + "play," + DONE, CLOCK="2026-12-30 15:00:00", **FAST)
    untouched(img, had, ["Memo 1 Echo.WAV", "1 clip.WAV"])
    run(img, LIST + "".join(f"down,wait:400,expect:text={n}$,next,wait:400,expect:text=Change voice$,shot:{D / n},back,wait:400," for n in names))
    for n in names:
        sign[n] = np.frombuffer((D / n).read_bytes()[-3 * 128 * 160:], "u1").reshape(160, 128, 3)[22:51].tobytes()
    assert sign["Memo 1 Echo"] == sign["Memo 1"] and sign["1 clip"] == sign["Beat"], [n for n in names if sign[n] == sign["Memo 1"]]
    assert len({*sign.values()}) == 3, "two of them look the same"


def light(name, accent):
    """the sign in a picture of D: how far each pixel is on the way from the page to the color of light, in red, green and blue"""
    p = np.frombuffer((D / name).read_bytes()[-3 * 128 * 160:], "u1").reshape(160, 128, 3)[20:112].astype(float)
    page = np.median(p.reshape(-1, 3), 0)
    return (p - page) / (np.array([*bytes.fromhex(accent)]) - page)


def the_signs():
    """Each voice has one. What is alike on the left and on the right is so to the pixel. On paper it is as clear as on a dark page, and in its color, also while it is being
    saved. The ring that a steady tone makes has no dent where it closes"""
    own = [("/Style/theme.txt", "".join(f"{k} = #{v}\n" for k, v in PAPER.items()).encode())]
    (D / "own").write_bytes(struct.pack("<4I", *kept.pack({"look": 9 * kept.LEVELS + 7})))

    def pictures(x, steps, names, accent=TEAL):
        files, more = (own, {"KEPT": D / "own"}) if accent != TEAL else ((), {})
        run(storage("a.img", [memo(x)], others=files), PAGE + steps, **more)
        return {n: light(n, accent) for n in names}

    def strong(x):
        return np.sort(np.minimum(x, 1).mean(-1).ravel())[-60:].mean()

    order, still = NAMES[1:] + NAMES[:1], sound(2) * 0
    each = "".join(f"wait:900,shot:{D / n},next," for n in order) + "wait:900"
    dark, paper = pictures(still, each, order), pictures(still, each, order, PAPER["accent"])
    for n in order:
        for x in (dark[n], paper[n]) if n not in ("Deep", "High", "Whisper", "Telephone") else ():
            assert abs(x[:, 65:] - x[:, 63:0:-1]).max() < .3, f"{n}: its two sides are not alike"
        assert strong(paper[n]) > .85 * strong(dark[n]), f"{n}: {strong(paper[n]):.2f} on paper, and {strong(dark[n]):.2f} on a dark page"
    paper |= pictures(still, f"play,wait:700,shot:{D / 'saving'}," + DONE, ["saving"], PAPER["accent"])
    for n, x in paper.items():
        red, green, _ = x.sum((0, 1))
        assert .7 < red / green < 1.25, f"{n}: gray on paper, {red:.0f} and {green:.0f}"
    tone = np.rint(np.sin(np.arange(4 * HZ)[:, None] * 2 * np.pi * 500 / HZ) * 20000).astype("<i2")
    top = (pictures(tone, f"m,wait:1500,shot:{D / 'tone'}", ["tone"])["tone"].mean(-1) > .25).argmax(0)
    assert top[64] - max(top[61], top[67]) < 2, f"a dent in the ring: {top[55:74]}"


def drawn_in_parts(which):
    """what is drawn piece by piece is what the whole screen drawn at once gives"""
    w = "wait:2600,"
    steps, files, more = {
        "voices": (PAGE + w + f"next,{w}" * 9 + f"m,{w}power,wait:900,back,{w}", [memo(sound(2))], {}),
        "saving": (PAGE + to(ROBOT) + "play," + DONE + w + f"next,{w}play,wait:900,back,{w}back,{w}", [memo(sound(12))], {}),
        "names": (PAGE + w + "play," + DONE + w, [memo(sound(2), "Ein sehr langer Name einer Aufnahme von vorgestern.wav")], {}),
        "silent": (PAGE + "ladder:700,wait:900,ladder:837," + w + f"next,{w}play,{w}", [memo(sound(2))], {"NOVOL": 1})}[which]
    out = run(storage("a.img", files), steps, REDRAW=1, **more)
    return re.search(r"\d+ checks", out)[0]


def any_key(seed):
    """at any time, with cards that go and come, headphones and alarms"""
    r = random.Random(SEED * 1000 + seed)
    a, b = ([memo(sound(r.uniform(.3, 5), seed=i), f"MEMO{i:04}.WAV") if i % 3 else Rec(f"Radio {i}.MP3", "2026-12-28 09:05", 4, 2, kbps=96) for i in range(1 + k, 9, 2)] for k in (0, 1))
    img, own = storage("a.img", a, others=[("/Music/A/1.mp3", song(1)), ("/Music/A/2.mp3", song(2))]), storage("own.img", b, own=True)
    had = recordings(img), recordings(own)
    keys = "6,6,6,4,4,4,4,1,1,2,3,3,5" if seed % 2 else "6,6,4,4,4,1,1,2,3,7,8,9,10,11"
    begin = PAGE.replace("expect:text=Deep$,", "") if seed % 3 else SONG + MARKS.replace("expect:text=Original$,", "")
    how = {"EVENTS": 1, "BTPAIRED": seed % 2} if seed % 4 == 1 else {"CARD": 0} if seed % 4 == 2 else {}
    run(img, begin + "rand:300,wait:3000", own=own, SEED=SEED * 1000 + seed, KEYS=keys, REDRAW=1, KEPT=D / "kept", MIC=1, **how, **FAST)
    for i, before in (img, had[0]), (own, had[1]):
        for k, v in recordings(i).items():
            if k not in before and v not in before.values() and k.endswith(".WAV") and not k.startswith(("MEMO", "WAVE")):
                samples(v)  # else one from before has got a new name, or the radio was recorded
        in_order(i, but=LEFT)


TESTS = [(heard_and_saved, w, HZ, 1) for w in range(1, 10)] + [(heard_and_saved, DEEP, 48000, 2), (heard_and_saved, ROBOT, 44100, 2), (heard_and_saved, ECHO, 48000, 2), (from_voice_to_voice,), (what_the_buttons_do,)]
TESTS += [(every_press_is_answered, k) for k in ("memo", "ogg", "wma", "hi.flac")] + [(kept_twice,), (odd_names,), (in_every_language,)] + [(part_of, k) for k in KINDS] + [(few_at_the_end, *x) for x in (("mp3", 300), ("mp3", 7300), ("ogg", 300), ("memo", 1), ("memo", 60), ("memo", 400))] + [(one_of_many_songs,), (part_of_a_memo,)]
TESTS += [(cut_at_any_write, k, w) for k, w in (("fat16", ROBOT), ("fat32", ROBOT), ("exfat", ROBOT), ("own", ROBOT), ("fat32", ECHO))] + [(no_room,), (too_long,), (full_on_the_way,)]
TESTS += [(card_pulled_out, n) for n in (0, 1, 2, 3, 5, 9, 20, 60)] + [(card_of_a_song_pulled_out, b) for b in ("", "play,wait:150,", "play,until:text=Saved in Memos$,wait:3000,")] + [(card_fails, h) for h in ("err:40", "err:7", "badwrite:1", "badwrite:4", "badwrite:30")] + [(card_fails_once, n) for n in (1, 2, 3, 4, 6, 9, 14, 27, 28, 29, 30, 31)] + [(card_is_locked,)] + [(spoiled, n) for n in range(8)]
TESTS += [(its_row_goes_away, *r) for r in (("Save this part", "Repeat part"), ("Show in folder",) * 2, ("Use as alarm",) * 2, ("Delete song",) * 2)]
TESTS += [(not_to_be_read,), (its_sign,), (the_signs,)] + [(a_computer_asks, when) for when in ("sounds", "begins", "saves")]
TESTS += [(alarm_in_between,), (headphones_pulled_out,), (in_bluetooth_headphones,), (left_alone,), (power_button,), (stopped,)]
TESTS += [(drawn_in_parts, k) for k in ("voices", "saving", "names", "silent")] + [(any_key, n) for n in range(12)]

if __name__ == "__main__":
    subprocess.run(["make", "-s", "-C", SIM.parent, "voices"], check=True)
    every(TESTS)
