#!/usr/bin/env python3
"""The list of the Recorder in the simulator: what was recorded on both storages is there, the newest on top, with its day, time and
length; it plays, from mark to mark, and leads back; it is deleted, and all else on the storage stays as it is; and only Play records.
With thousands of recordings, damaged ones, odd names, cards that fail, are slow or pulled out, and power that goes away at any moment.
memos_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import array
import os
import random
import re
import shutil
import struct
import subprocess

import fat
from cards import D, ENV, SEED, SIM, Broken, every, hard, settings, sh, song
from rows import ENTRY, IN_SONG, RECORDER, ROW
from wakes import chip

RATE, HEAD = 24000, 16384
GOOD, SMALL, WAV, TO_PLAYER = 0, 1, 2, 4  # how to record, and where (os/src/settings.h). If a test does not say it: WAV, for that shows every sample
NOW = "2026-12-30 14:32:10"
HOME = "wait:3500,down,wait:120,down,wait:120,"  # More is highlighted
LIST = HOME + RECORDER + "wait:900,expect:screen=12,"
DOWN, UP = "down,wait:200,", "m,wait:200,"
ASK = "next,wait:200,expect:text=New name$,m,wait:100,play,"  # the menu of a recording: Delete is the last row, and the first is another voice (voices_test.py)
DELETE = ASK + "wait:300,expect:text=Are you sure?$,down,wait:200,play,"
AT_DISC = "expect:notext=Menu$,"  # the button to record is highlighted, and there is nothing to delete
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

# ---------- storages with recordings ----------


def day(s):
    """"2026-12-29 18:07" as a folder has it; "" = the clock was not set, as fs.c writes it then"""
    y, mo, d, h, mi = map(int, re.split("[- :]", s or "2025-01-01 00:00"))
    return ((y - 1980) << 9 | mo << 5 | d) << 16 | h << 11 | mi << 5


def wav(secs, channels=1, head=HEAD, cut=False, only_head=False):
    """a recording: of this version, or with a header of 4096 or 44 bytes, as the older ones; cut: as the power left it"""
    n = int(secs * RATE) * 2 * channels
    said, whole = (0xFFF00000, HEAD - 8 + 0xFFF00000 & 0xFFFFFFFF) if cut else (n, n + head - 8)
    junk = b"JUNK" + struct.pack("<I", head - 52) + bytes(head - 52) if head > 44 else b""
    b = b"RIFF" + struct.pack("<I", whole) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, RATE, RATE * 2 * channels, 2 * channels, 16) + junk
    return b + b"data" + struct.pack("<I", said) + (b"" if only_head else (b"\x10\x20\x30\x40" * (n // 4 + 1))[:n])


RATES = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)  # kbit/s of MPEG 2; those of MPEG 1 are
RATES_1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)


def mp3(secs, kbps=96, stereo=False, cut=False, only_head=False):
    """The same as MP3, 24 ms in each frame: 24 kHz and one channel, for the radio 48 kHz and two. Nothing is to be heard in it. kbps: or several, in turn, as in
    one with more bytes for what is loud. cut: its first frame does not say how many there are"""
    rates, n = kbps if isinstance(kbps, tuple) else (kbps,), round(secs / .024)
    begins = [bytes([255, 251 if stereo else 243, (RATES_1 if stereo else RATES).index(k) << 4 | 4, 68 if stereo else 196]) for k in rates]
    frames = [b.ljust(k * 3, b"\0") for b, k in zip(begins, rates)]
    sound = b"" if only_head else (b"".join(frames) * (n // len(rates) + 1))[:sum(len(frames[i % len(rates)]) for i in range(n))]
    says = b"" if cut else bytes(32 if stereo else 9) + b"Info" + struct.pack(">III", 3, n, len(frames[0]) + (len(sound) or n * rates[0] * 3))
    size = HEAD - 10 - len(frames[0])
    return b"ID3\3" + bytes(4) + bytes([size >> 7, size & 127]) + bytes(size) + (begins[0] + says).ljust(len(frames[0]), b"\0") + sound


class Rec:
    """One of them: a WAV file, or an MP3 file of kbps. bare, or a long one: only its header is written, and there is room for the rest"""

    def __init__(self, name, date="", secs=2.0, channels=1, head=HEAD, cut=False, marks=None, data=None, attr=None, store=0, bare=False, kbps=0):
        self.name, self.date, self.secs, self.channels, self.marks, self.attr, self.store = name, date, secs, channels, marks, attr, store
        self.size = (HEAD + round(secs / .024) * kbps * 3 if kbps else head + int(secs * RATE) * 2 * channels) if data is None and (bare or secs >= 60) else None
        self.data = data if data is not None else mp3(secs, kbps, channels > 1, cut, self.size is not None) if kbps else wav(secs, channels, head, cut, self.size is not None)

    def title(self):
        m = re.match(r"(?:MEMO|LECT)(\d{4})\.", self.name)
        return f"Memo {m[1].lstrip('0')}" if m else self.name.rsplit(".", 1)[0]


def storage(name, files=(), mb=None, own=False, kind="fat32", others=()):
    """others: (path, contents) in other folders"""
    img = D / name
    img.unlink(missing_ok=True)
    room = sum((f.size or len(f.data)) for f in files) + sum(len(b) for _, b in others)
    mb = mb or (60 if kind == "fat16" else 300) + (room * 5 // 4 >> 20)
    cluster = 512 << own
    while cluster < 32768 and mb << 20 > cluster * (30000 if kind == "fat16" else 150000):
        cluster *= 2
    sh("truncate", "-s", f"{mb}M", img)
    sh(*(["mkfs.exfat", "-c", cluster] if kind == "exfat" else ["mkfs.fat", "-F", kind[3:], *(["-S", "1024"] if own else []), "-s", cluster >> 9 >> own]), img)
    v = fat.Volume(fat.Sparse(img))
    if files:
        v.add("/REC")
    for f in files:
        v.add(f"/REC/{f.name}", f.data, time=day(f.date), size=f.size, attr=f.attr)
        if f.marks is not None:
            v.add(f"/REC/{f.name[:-4]}.MRK", f.marks, time=day(f.date))
    for path, b in others:
        up = path.split("/")[1:-1]
        for i in range(len(up)):
            try:
                v.find("/" + "/".join(up[:i + 1]))
            except KeyError:
                v.add("/" + "/".join(up[:i + 1]))
        v.add(path, b)
    v.settle()
    return img


def marks(*secs, end=b"\n"):
    return b"\n".join(b"%d:%02d:%02d MARK %d" % (s // 3600, s // 60 % 60, s % 60, i + 1) for i, s in enumerate(secs)) + end


def small(img, but=()):
    """what is in the folder with the recordings: name -> contents"""
    v = fat.Volume(fat.Sparse(img))
    return {e.path[5:]: v.read(e, 1 << 20) for e in v.tree() if e.path.startswith("/REC/") and not e.attr & fat.DIR and e.path[5:] not in but}


def in_order(img, but=()):
    """the file system has no mistakes"""
    v = fat.Volume(fat.Sparse(img))
    wrong = [w for w in v.check() if not any(b in w for b in but)]
    assert not wrong, f"{img.name}: {wrong[:4]}"


def room(img, own=False, second=RATE * 2):
    """for how long there is room on it, as it is said below the button to record; second: the bytes for one"""
    v = fat.Volume(fat.Sparse(img))
    v.check()  # counts it
    n = (v.free * v.size - (8 << 20) * own >> 10) // (second * 60 // 1024 + 1)
    return f"{n} min free" if n < 120 else f"{n // 60} hours free"


def forget(img):
    """what the player knew when it was last on: Home begins on another tile when there is a song to go on with"""
    v = fat.Volume(fat.Sparse(img))
    try:
        start, _, size = v.find("/A02OS.CFG")
    except KeyError:
        return
    if start:
        v.put(v.at(start), bytes(min(size, v.size)))


def run(img, steps, own=None, writable=True, known=False, **env):
    """the simulator's output; an error if it stops"""
    for i in filter(None, (img, own)) if not known else ():
        forget(i)
    env = {"SONGS": 1, "CLOCK": NOW, "HOURS": 24, "QUALITY": WAV, **({"BUILTIN": own} if own else {}), **({"BUILTIN_WRITE": 0} if own and writable else {}), **env}
    steps = re.sub(r"\b(m|down|next|prev)\*(\d+)", lambda m: ",".join([m[1], "wait:170"] * int(m[2])), steps).strip(",")
    p = subprocess.run(["nice", SIM, str(img or "none"), steps], capture_output=True, text=True, errors="replace", env={**ENV, **{k: str(v) for k, v in env.items() if v is not None}})
    if p.returncode or not re.search("^(done:|POWER OFF|RESTART)", p.stdout, re.M):
        raise Broken((p.stdout + p.stderr)[-int(os.environ.get("TAIL", 900)):])
    return p.stdout


def said(out):
    """what each "texts" has listed, without the time that is part of a day"""
    pages = [l[6:].strip("|").replace("||", "|").split("|") for l in out.splitlines() if l.startswith("texts ")]
    return [[w for w in p if ":" not in w or not any(len(v) > len(w) and re.match(r"[A-Z0-9]", v) and v.removesuffix("am").removesuffix("pm").endswith(" " + w) for v in p)] for p in pages]


# ---------- what is in the list ----------


def expected(files, places):
    """Their order: by date; one without a date belongs behind the one made before it, which its number says, or for the radio its place"""
    def key(f):
        m = re.match(r"(?:MEMO|LECT)(\d{4})", f.name, re.I)
        return (1, int(m[1]), f.store, places[f.store][f.name]) if m else (0, 0, f.store, places[f.store][f.name])
    newest, out = {}, []
    for f in sorted(files, key=key):
        kind = key(f)[0]
        if f.date:
            newest[kind] = max(newest.get(kind, 0), day(f.date))
        out.append((day(f.date) if f.date else newest.get(kind, 0), key(f), f))
    return [f for *_, f in sorted(out, key=lambda x: x[:2], reverse=True)]


def places(img):
    v = fat.Volume(fat.Sparse(img))
    return {e.path[5:]: e.place for e in v.tree() if e.path.startswith("/REC/")}


def day_of(page):
    """the second line of the row that is highlighted, and its place on the page: its length and its name stand before it"""
    return next((i, w) for i, w in enumerate(page) if re.match(r"(Today|Yesterday|[A-Z][a-z][a-z] \d+,?) \d|(In the player|On the SD card|Just now)$", w))


def walk(img, titles, **env):
    """the names in the list, from its top to its end: each one while it is highlighted"""
    pages = said(run(img, LIST + "texts," + "down,wait:200,texts," * len(titles), **env))
    assert [t for t in pages[0] if t in titles] == titles[:3], pages[0]
    return [[t for t in p[:day_of(p)[0]] if t in titles][-1] for p in pages[1:]]


def newest_first(seed):
    """many at once, of all kinds, on both storages, in any order in their folders"""
    r = random.Random(SEED * 1000 + seed)
    dates = ["", "", "2025-03-04 05:06"] + [f"{y}-{mo:02}-{d:02} {h:02}:{mi:02}" for y, mo, d, h, mi in ((r.choice((2026, 2026, 2027)), r.randint(1, 12), r.randint(1, 28), r.randint(0, 23), r.randint(0, 59)) for _ in range(9))]
    names = [f"MEMO{n:04}.WAV" for n in r.sample(range(1, 400), 14)] + [f"LECT{n:04}.WAV" for n in r.sample(range(400, 800), 4)] + [f"Station {n} 1.WAV" for n in r.sample(range(1, 99), 12)]
    r.shuffle(names)
    files = [Rec(n, r.choice(dates), 1 + r.random(), 2 if n[0] == "S" else 1, r.choice((HEAD, 4096, 44)), r.random() < .3, store=r.random() < .4) for n in names]
    files = [f if n % 3 or f.name[0] == "L" else Rec(f.name[:-3] + "MP3", f.date, f.secs, f.channels, cut=n % 2, store=f.store, kbps=128 if f.channels > 1 else 48) for n, f in enumerate(files)]
    imgs = [storage(f"{s}.img", [f for f in files if f.store == s], own=s) for s in (0, 1)]
    for f in files:  # one from a year before the clock could be set says nothing
        f.date = "" if f.date.startswith("2025") else f.date
    want = [f.title() for f in expected(files, [places(i) for i in imgs])]
    got = walk(imgs[0], want, own=imgs[1], CLOCK=r.choice([NOW, "2027-05-05 05:05:05", None]))
    assert got == want, f"{got}\ninstead of {want}"


def rows():
    """name and length of each; of the one that is highlighted the day and the marks, and what can be done; and how much room there is"""
    files = [Rec("MEMO0001.WAV", "2025-12-24 09:05", 754), Rec("MEMO0002.WAV", "2026-12-28 18:07", 36), Rec("WAVE 88 (2).WAV", "2026-12-29 20:15", 3730, 2),
             Rec("MEMO0003.WAV", "2026-12-29 22:59", 62.4), Rec("MEMO0004.WAV", "2026-12-30 07:45", 5025, marks=marks(5)), Rec("MEMO0005.WAV", "2026-12-30 14:30", 12, marks=marks(1, 2, 3)),
             Rec("LECT0006.WAV", "2026-11-03 00:00", 61, head=44), Rec("Old one.wav", "2026-02-01 12:30", 95, head=4096, cut=True)]
    img = storage("a.img", files)
    first, *steps = said(run(img, LIST + "texts," + "down,wait:900,texts," * 8 + "down,wait:900,texts"))
    assert first[first.index(room(img)):] == [room(img), "0:12", "Memo 5", "1:23:45", "Memo 4", "1:02", "Memo 3"], first
    # one of a year in which the clock was never set has no day
    want = [("0:12", "Memo 5", "Today 14:30", "3"), ("1:23:45", "Memo 4", "Today 7:45", "1"), ("1:02", "Memo 3", "Yesterday 22:59"), ("1:02:10", "WAVE 88 (2)", "Yesterday 20:15"),
            ("0:36", "Memo 2", "Dec 28 18:07"), ("1:01", "Memo 6", "Nov 3 0:00"), ("1:35", "Old one", "Feb 1 12:30"), ("12:34", "Memo 1", "On the SD card")]
    for page, (secs, name, day, *n) in zip(steps, want):
        i, said_day = day_of(page)
        assert page[i - 2:i] == [secs, name] and said_day == day and [w for w in page if w.isdigit()] == n and page.index("Play") < page.index("Menu"), f"{page}\ninstead of {secs} {name} {day} {n}"
    assert "Menu" not in steps[8] and room(img) in steps[8], steps[8]  # once around


def mp3_rows():
    """The length of an MP3 file is what its first frame says, or else what its size does, as after a cut; the sign of both kinds of files stands beside the disc"""
    files = [Rec("MEMO0001.MP3", "2026-12-24 09:05", 754, kbps=96), Rec("MEMO0002.MP3", "2026-12-28 18:07", 36, kbps=48, cut=True), Rec("WAVE 88.MP3", "2026-12-29 20:15", 3730, 2, kbps=192),
             Rec("WAVE 88 (2).MP3", "2026-12-29 21:15", 62.4, 2, kbps=128, cut=True), Rec("MEMO0004.MP3", "2026-12-30 07:45", 5025, kbps=48, marks=marks(5)), Rec("MEMO0005.WAV", "2026-12-30 14:30", 12)]
    img = storage("a.img", files)
    want = [("0:12", "Memo 5"), ("1:23:45", "Memo 4"), ("1:02", "WAVE 88 (2)"), ("1:02:10", "WAVE 88"), ("0:36", "Memo 2"), ("12:34", "Memo 1")]
    for how, second in (GOOD, 12000), (SMALL, 6000), (WAV, 48000):
        first, *steps = said(run(img, LIST + "texts," + "down,wait:900,texts," * 6, QUALITY=how))
        assert room(img, second=second) in first and ("WAV" if how == WAV else "MP3") in first, first
        for page, (secs, name) in zip(steps, want):
            i, _ = day_of(page)
            assert page[i - 2:i] == [secs, name], f"{page}\ninstead of {secs} {name}"


def mp3_plays():
    """from mark to mark, to its end, beside a cut one, and is deleted with its marks"""
    img = storage("a.img", [Rec("MEMO0001.MP3", "2026-12-28 09:05", 8, kbps=96, cut=True), Rec("MEMO0002.MP3", "2026-12-28 18:07", 20, kbps=48, marks=marks(4, 9, 15)), Rec("MEMO0003.WAV", "2026-12-30 09:05", 6)])
    out = run(img, LIST + "down*2,wait:900,expect:text=3$,play,wait:900," + ON + "expect:text=0:20$,next,wait:300,expect:text=Mark 1$,wait:300,state,next,wait:300,expect:text=Mark 2$,wait:300,state,"
              "prev,wait:300,expect:text=Mark 1$,wait:300,state,wait:17000," + OFF + "down,wait:300,play,wait:900," + ON + "expect:text=Memo 1$,expect:text=0:0,wait:9000," + OFF, QUALITY=GOOD)
    at = [int(x) for x in re.findall(r"(\d+) of 20 s", out)]
    assert len(at) == 3 and all(a <= b <= a + 1 for a, b in zip((4, 9, 4), at)), at
    run(img, LIST + "down*2,wait:300,expect:text=Memo 2$," + DELETE + "wait:900,expect:text=Deleted$,expect:notext=Memo 2$", QUALITY=GOOD)
    assert sorted(small(img)) == ["MEMO0001.MP3", "MEMO0003.WAV"], small(img).keys()
    in_order(img)


def days():
    """how a day is said: with another clock, without one, in another year"""
    files = [Rec("MEMO0001.WAV", "2026-12-31 00:10"), Rec("MEMO0002.WAV", "2027-01-01 12:00"), Rec("MEMO0003.WAV", "2027-01-01 23:59")]
    img = storage("a.img", files)
    for clock, want in (("2027-01-01 23:59:00", ["Today 23:59", "Today 12:00", "Yesterday 0:10"]), ("2027-01-02 00:00:00", ["Yesterday 23:59", "Yesterday 12:00", "Dec 31, 2026"]),
                        ("2027-02-03 10:00:00", ["Jan 1 23:59", "Jan 1 12:00", "Dec 31, 2026"]), (None, ["Jan 1, 2027"] * 2 + ["Dec 31, 2026"]), ("2026-06-06 06:06:06", ["Jan 1, 2027"] * 2 + ["Dec 31 0:10"])):
        got = [day_of(p)[1] for p in said(run(img, LIST + "down,wait:200,texts," * 3, CLOCK=clock))]
        assert got == want, f"at {clock}: {got}"
    # midnight comes while it is open
    run(img, LIST + "down,wait:200,expect:text=Today 23:59$,wait:7000,expect:text=Yesterday 23:59$,m,wait:200,down,wait:300,expect:text=Yesterday 23:59$,expect:notext=Today", CLOCK="2027-01-01 23:59:50")


def just_now():
    """Without a clock the one that was just saved has no day either. That it is the one is said for five minutes, then where it is"""
    for own in 0, 1:
        img = storage("a.img", [Rec("MEMO0001.WAV", "", 5)], own=own)
        there = "In the player" if own else "On the SD card"
        run(None if own else img, LIST + BEGIN + "wait:1500," + SAVED + f"expect:text=Memo 2$,expect:text=Just now$,down,wait:300,expect:text={there}$,expect:notext=Just now,m,wait:300,expect:text=Just now$,"
            f"wait:310000,voldn,wait:300,down,wait:300,m,wait:300,expect:text=Memo 2$,expect:text={there}$,expect:notext=Just now,"
            f"back,wait:300,play,wait:900,down,wait:300,expect:text=Memo 2$,expect:text={there}$,expect:notext=Just now", CLOCK=None, **({"own": img} if own else {}))


# the list, with a clock that says am and pm: this is chosen where it is set. CLOCK=None
IN_12_HOURS = HOME + "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["clock"] + "play,wait:500,play,wait:400,expect:text=Set the time$,next,next,wait:200,expect:text=24 hours$,m,wait:200," \
    f"expect:text=12 hours$,play,wait:400,play,wait:400,back,wait:400,back,wait:400,clock:{NOW},wait:200,play,wait:300,prev,wait:200,play,wait:900,expect:text=Recorder$,"


def twelve_hours():
    """with am and pm; there is no room for "Yesterday" then, and in the widest date of all none for the space before them"""
    img = storage("a.img", [Rec("MEMO0005.WAV", "2026-05-31 12:58"), Rec("MEMO0001.WAV", "2026-12-28 00:05"), Rec("MEMO0002.WAV", "2026-12-29 12:32"), Rec("MEMO0003.WAV", "2026-12-30 11:59"),
                            Rec("MEMO0004.WAV", "2026-12-30 23:01")])
    out = run(img, IN_12_HOURS + "down,wait:200,texts," * 5, CLOCK=None)
    got = [day_of(p)[1] for p in said(out)]
    assert got == ["Today 11:01 pm", "Today 11:59 am", "Dec 29 12:32 pm", "Dec 28 12:05 am", "May 31 12:58pm"], got


def a_name_that_fits():
    """A name for which there is room between the edges stands still in the menu of its recording, and a longer one runs through"""
    img = storage("a.img", [Rec("Home by Dawn.WAV", "2026-12-29 12:32"), Rec("Home by Dawn at last.WAV", "2026-12-28 12:32")])
    for i, name in (1, "Home by Dawn"), (2, "Home by Dawn at last"):
        run(img, LIST + f"down*{i},wait:300,next,wait:300,expect:text=New name$,expect:text={name}$,shot:{D / 'a'},wait:2500,shot:{D / 'b'}")
        a, b = (rows_of(x, 50, 20) for x in "ab")
        assert (a == b) == (i == 1), f"{name}: {'moves' if a != b else 'stands still'}"


def rows_of(pic, y, h):
    return (D / pic).read_bytes()[-128 * 160 * 3:][128 * 3 * y:128 * 3 * (y + h)]


def second_line(pic):
    """of the row that lies in light: how many of the 11 pixels are dark in each column from its text to its edge"""
    b = (D / pic).read_bytes()[-128 * 160 * 3:]
    green = lambda x, y: b[(128 * y + x) * 3 + 1]  # noqa: E731
    light = [y for y in range(18, 141) if green(5, y) > 190]
    y = (light[0] + light[-1] + 1) // 2 - 18
    return [sum(green(x, k) < 90 for k in range(y + 19, y + 30)) for x in range(11, 121)]


def flag_and_number():
    """Its marks are told by a flag and their number. At least three pixels stay empty between the day and the flag, or the number is left out"""
    many = lambda n: marks(*range(n))  # noqa: E731
    files = [Rec(f"MEMO000{i}.WAV", f"2026-12-{when}", 9, marks=many(n) if n else None) for i, (when, n) in enumerate((
        ("30 12:00", 139), ("29 22:44", 3), ("29 09:05", 3), ("29 08:05", 12), ("28 20:44", 12), ("28 20:43", 139), ("28 20:42", 1), ("28 20:41", 0)), 1)]
    img = storage("a.img", files)
    for half, want in ((0, "139 - 3 - 12 139 1 0"), (1, "- - 3 - - - 1 0")):  # am and pm take some of the room
        out = run(img, (IN_12_HOURS if half else LIST) + "".join(f"down,wait:900,texts,shot:{D / str(i)}," for i in range(8)), **({"CLOCK": None} if half else {}))
        for i, (page, n) in enumerate(zip(said(out), want.split())):
            assert [w for w in page if w.isdigit()] == [n] * n.isdigit() * (n != "0"), f"{half}, {i}, {n}: {page}"
            flag_stands_free(str(i), n != "0")
    for i, n in ((1, 0), (2, "-"), (4, "-"), (6, "1")):  # beside the sign that it plays; with the longest day there is no room for the flag
        page = said(run(img, LIST + "down,wait:300," * (i + 1) + f"play,wait:900,back,wait:900,expect:speaker,texts,shot:{D / 'a'}"))[0]
        assert [w for w in page if w.isdigit()] == [n] * (n == "1"), f"plays, {i}, {n}: {page}"
        flag_stands_free("a", n != 0)
        assert not any(second_line("a")[92:95]), f"plays, {i}: {second_line('a')}"


def flag_stands_free(pic, there):
    line = second_line(pic)
    pole = [x for x, dark in enumerate(line) if dark == 11]
    assert len(pole) == there and all(line[x - 3:x] == [0] * 3 for x in pole) and not any(line[107:]), f"{pic}: {line}"


def odd_ones():
    """names that no memo has, and what is no recording"""
    long, wide, tail = "L" * 251, "\U0001f3b5" * 62, "ß" * 125
    files = [Rec(f"{long}.wav", "2026-12-20 10:00"), Rec(f"{wide}.WAV", "2026-12-19 10:00"), Rec(f"{tail}.WaV", "2026-12-18 10:00"), Rec("memo0007.wav", "2026-12-17 10:00"), Rec("MEMO12.WAV", "2026-12-16 10:00"),
             Rec("MEMO0008x.WAV", "2026-12-15 10:00"), Rec("07 - Song.wav", "2026-12-14 10:00"), Rec("a.b.c.wav", "2026-12-13 10:00"), Rec("%s%n.wav", "2026-12-12 10:00"),
             Rec("x.mp3", "2026-12-11 10:00", kbps=96)]
    no = [Rec("MEMO0001.WAV", "2026-12-30 10:00", data=b""), Rec("MEMO0002.WAV", "2026-12-30 10:00", data=wav(0)), Rec(".hidden.wav", "2026-12-30 10:00"), Rec("Hidden.wav", "2026-12-30 10:00", attr=fat.HID | fat.ARC),
          Rec("System.wav", "2026-12-30 10:00", attr=fat.SYS | fat.ARC), Rec("MEMO0003.TXT", "2026-12-30 10:00"), Rec("MEMO0004", "2026-12-30 10:00"), Rec("wav", "2026-12-30 10:00"), Rec("x.ogg", "2026-12-30 10:00"),
          Rec("MEMO0005.MP3", "2026-12-30 10:00", data=b""), Rec("MEMO0006.MP3", "2026-12-30 10:00", data=mp3(0, cut=True))]
    img = storage("a.img", no[:5] + files + no[5:])
    fat.Volume(fat.Sparse(img)).add("/REC/Folder.WAV")
    want = [long[:83], wide[:20], tail[:41], "memo0007", "MEMO12", "MEMO0008x", "Song", "a.b.c", "%s%n", "x"]
    assert walk(img, want) == want
    # each of them plays, and the longest name can be read whole while its row is highlighted
    run(img, LIST + "".join(f"down,wait:300,play,wait:900,expect:screen=100,expect:text={w[:40]},back,wait:300,expect:screen=12," for w in want))


# ---------- playing ----------

def three(when="2026-12-29 18:07", **more):
    return storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 8), Rec("MEMO0002.WAV", when, 20, **more), Rec("Radio 7 1.WAV", "2026-12-30 08:15", 9, 2), Rec("MEMO0003.WAV", "2026-12-30 09:05", 6)],
                   others=[(f"/Music/{n}.mp3", song(n)) for n in (1, 2, 3)])


ON = "expect:screen=100,expect:speaker,"
OFF = "expect:screen=12,expect:quiet,"


def plays_and_leads_back():
    out = run(three(), LIST + "down*3,play,wait:900," + ON + "expect:text=Memo 2$,expect:text=3 / 4$,expect:text=0:20$,wait:3000,"
              "back,wait:400,expect:screen=12,expect:speaker,expect:text=Memo 2$,"  # it goes on, and its row is highlighted
              "wait:2000,play,wait:400," + ON + "expect:text=Memo 2$,expect:text=0:0,"  # Play there shows it again
              "wait:15000," + OFF + "wait:9000," + OFF + "wait:200,"  # at its end the list is there again, and nothing follows
              "play,wait:900," + ON + "play,wait:300,expect:quiet,expect:text=Memo 2$,wait:9000,expect:quiet,back,wait:300,expect:screen=12,expect:text=Memo 2$,back,wait:300,expect:screen=11")
    assert out.count("song ") == 2, out


def its_menu_stays_below(own):
    """The small menu of a recording is open when Play is held: Now playing lies over it, and what is opened from there is all that is on show"""
    img = three()
    run(None if own else img, LIST + "down*3,play,wait:900," + ON + "back,wait:300,expect:screen=12,next,wait:200,expect:text=New name$,playflag:900,wait:1700," + ON
        + "m,wait:300,expect:screen=8," + "down,wait:120," * IN_SONG["tone"] + "next,wait:700,expect:text=Off$,back,wait:400,expect:screen=8,back,wait:400," + ON
        + "back,wait:400,expect:screen=11", REDRAW=1, **({"own": img} if own else {}))


def what_the_buttons_do():
    """is said below the list: Play, or Show for the one that plays. What was said about Next in Now playing is over with it, for here it deletes"""
    here, disc = "expect:text=Play$,expect:text=Menu$,expect:notext=Show,", "expect:notext=Play$,expect:notext=Menu$,expect:notext=Show,"
    shows, title = "expect:text=Show$,expect:text=Menu$,expect:notext=Play$,", "expect:text=Recorder$,"
    run(three(marks=marks(4)), LIST + disc + "down*2,wait:300," + here + "down,wait:300," + here + "play,wait:500,back,wait:200," + title + shows
        + "down,wait:300," + here + "m,wait:300," + shows + "play,wait:900," + ON + "play,wait:300,expect:quiet,back,wait:300," + title + shows + "m*3,wait:300," + disc)


def after_switching_off():
    """The memo that played goes on from Home as it would have gone on: with its list, so with its marks, and Next leads on in that. Nothing
    follows after its end. One that is gone meanwhile is not offered: Home begins at Music."""
    names = ["Memo 3", "Radio 7 1", "Memo 2", "Memo 1"]
    at = lambda i: ON + f"expect:text={names[i % 4]}$,expect:text={i % 4 + 1} / 4$,"  # noqa: E731
    again = "wait:3500,expect:screen=0,play,wait:1800,"
    img = three(marks=marks(4, 9, 15))
    one, other = (LIST + f"down*{n},play,wait:{ms}," + ON + "power,wait:300,play,wait:9000" for n, ms in ((3, 6500), (4, 2500)))
    run(img, one)
    out = run(img, again + at(2) + "state,next,wait:300,expect:text=Mark 2$,back,wait:300,expect:screen=12,expect:text=Memo 2$,expect:text=Show$,play,wait:300,next,wait:900,next,wait:1500," + at(3)
              + "back,wait:9000," + OFF + "back,wait:300,expect:screen=11,back,wait:300,expect:screen=0", known=True)
    assert 5 <= int(re.search(r"(\d+) of 20 s", out)[1]) <= 8, out
    run(img, other)
    run(img, again + at(3) + "next,wait:1500," + at(0) + "wait:9000," + OFF, known=True)
    # a song is on its way as ever, and has no list below it
    run(img, "wait:3500,play,wait:300,play,wait:300,play,wait:2500,expect:screen=100,expect:text=1$,power,wait:300,play,wait:9000")
    run(img, again + ON + "expect:text=1$,back,wait:300,expect:screen=0", known=True)
    img = three()
    fat.Volume(fat.Sparse(img)).add("/A02OS.CFG", settings(1, "/REC/MEMO0007.WAV", secs=3))
    run(img, "wait:3500,expect:screen=0,expect:text=Choose a song$,play,wait:1800,expect:screen=1,expect:quiet", known=True)


def in_the_order_of_the_list():
    """Next and Prev without marks: the one below, the one above, and around the ends; the first press of Prev leads to its beginning"""
    names = ["Memo 3", "Radio 7 1", "Memo 2", "Memo 1"]
    at = lambda i: ON + f"expect:text={names[i % 4]}$,expect:text={i % 4 + 1} / 4$,"  # noqa: E731
    steps = LIST + "down,wait:200,play,wait:900," + at(0) + "".join("next,wait:900," + at(i) for i in range(1, 6)) + "".join("prev,wait:900," + at(i) for i in range(4, -2, -1))
    run(three(), steps + "wait:3500,prev,wait:900," + ON + "expect:text=Memo 1$,expect:text=0:00$,back,wait:400,expect:screen=12,down,wait:300," + AT_DISC + "expect:text=Memo 3$")


def the_song_before():
    """A long song had been playing. After a memo it is the one to go on with again, where it was, and also after a new start"""
    img = three()
    first = "wait:3500,play,wait:300,play,wait:300,play,wait:9000,expect:screen=100,expect:text=1$,back,wait:300,back,wait:300,back,wait:300,expect:screen=0,down,wait:120,down,wait:120,"
    out = run(img, first + RECORDER + "wait:900,down*3,state,play,wait:900," + ON + "expect:text=Memo 2$,back,wait:300,expect:screen=12,wait:20000,expect:quiet,"
              "volup,wait:200,back,wait:400,expect:screen=11,expect:notext=Continue your song?,back,wait:400,expect:screen=0,expect:text=Continue your song?$,play,wait:900,expect:notext=Continue," + ON + "expect:text=1$,state,wait:20000,expect:text=2$,power,wait:300,play,wait:9000")
    left, again = [int(x) for x in re.findall(r"ms: 1 (\d+) of 20 s", out)]
    assert left - 1 <= again <= left + 1, out
    # the memo still plays: it goes on without the list, ends, and leads to no other
    out = run(three(), first + RECORDER + "wait:900,down*3,play,wait:900,back,wait:300,back,wait:300,back,wait:300,expect:screen=0,expect:speaker,expect:text=Memo 2$,wait:20000,expect:quiet,wait:3000,expect:quiet")
    assert out.count("song ") == 2, out


def more_than_an_hour():
    """Its times have the hour then, in the list and where it plays. That needs the room of all signs between them but the one of Play"""
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 3755, marks=marks(3594, 3602)), Rec("MEMO0002.WAV", "2026-12-28 08:05", 36153, marks=marks(36100)), Rec("MEMO0003.WAV", "2026-12-28 07:05", 3599)])
    shot = "wait:2000,shot:%s,"
    run(img, LIST + "expect:text=1:02:35$,expect:text=10:02:33$,expect:text=59:59$,down,wait:300,play,wait:900," + ON + "expect:text=1:02:35$,expect:text=0:00$,next,wait:300,expect:text=59:54$," + shot % (D / "long")
        + "wait:4000,expect:text=59:59$,expect:text=1:00:00$,expect:notext=60:,next,wait:300,next,wait:900,expect:text=Memo 2$,expect:text=10:02:33$,next,wait:300,expect:text=10:01:40$,next,wait:900,"
          "expect:text=Memo 3$,expect:text=59:59$," + shot % (D / "short") + "back,wait:300")
    for name, signs in ("long", 1), ("short", 3):
        pic = (D / name).read_bytes()[-128 * 160 * 3:]
        lit = "".join(" x"[any(pic[(128 * y + x) * 3 + 1] > 100 for y in range(146, 157))] for x in range(38, 82))
        assert len(re.findall("x( {0,4}x)*", lit)) == signs, f"{name}: {lit}"


def with_repeat():
    """repeat one is what somebody has chosen for all that plays; repeat all is not meant for one memo"""
    for byte, times in ((2, 3), (1, 1), (4, 1), (3, 1)):
        img = three()
        fat.Volume(fat.Sparse(img)).add("/A02OS.CFG", settings(byte))
        out = run(img, LIST + "down*4,play,wait:20000", known=True)
        assert out.count("song ") == times, f"{byte}: {out}"


def in_headphones():
    """their buttons do the same in the dark, and nothing there begins a recording"""
    img = three(marks=marks(5, 12))
    out = run(img, "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,down,wait:200,down,wait:200," + RECORDER + "wait:900,down*3,play,wait:1500,expect:headphones,wait:65000,expect:dark,"
              "btkey:44,wait:900,expect:dark,expect:headphones,state,btkey:4b,wait:900,expect:headphones,state,btkey:4b,wait:900,state,btkey:4c,wait:900,state,btkey:46,wait:500,expect:quiet,expect:dark", BTPAIRED=1)
    assert not [f for f in small(img) if f not in ("MEMO0001.WAV", "MEMO0002.WAV", "MEMO0002.MRK", "MEMO0003.WAV", "Radio 7 1.WAV")], small(img).keys()
    return " ".join(re.findall(r"ms: \S* ?(\d+ of \d+) s", out))


def beside_another_song():
    """What plays from elsewhere has nothing to do with the list: Next leads on in its own folder, and that may have the longest name
    that there can be"""
    far = "/Music/" + "D" * 90 + "/" + "E" * 90
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 8), Rec("MEMO0002.WAV", "2026-12-29 18:07", 20, marks=marks(4))], others=[(f"{far}/{c * 251}.mp3", song(n)) for n, c in ((1, "a"), (2, "b"), (3, "c"))])
    out = run(img, "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,play,wait:900,play,wait:900,play,wait:900,play,wait:1500,expect:playing=1,expect:headphones," + "back,wait:300," * 4
              + "expect:screen=0,down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,down,wait:300,btkey:4b,wait:1500,expect:playing=1,expect:screen=12,btkey:4b,wait:1500,expect:playing=1,"
              "wait:4000,btkey:4c,wait:1500,expect:playing=1,expect:headphones,expect:screen=12,expect:text=Memo 2$", BTPAIRED=1)
    return re.findall(r"^song .*", out, re.M)


def asked_and_overtaken(own):
    """It is asked whether to delete the one that plays, and Next on the headphones goes on to another one: then nobody asks any more. To a mark
    in the same one, or if it is a song from elsewhere that plays, the question stays. What is deleted is always what it was about"""
    air = "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,"
    opens = "down,wait:200,down,wait:200," + RECORDER + "wait:900,expect:screen=12,down*3,"
    asked = "wait:500,expect:screen=12,expect:text=Memo 2$," + ASK + "wait:300,expect:screen=9,expect:text=Memo 2$,expect:text=Are you sure?$,"
    plays, yes = "play,wait:2600,expect:headphones,back,", "expect:screen=9,down,wait:200,play,wait:2500,expect:screen=12,expect:text=Deleted$,"
    leads_to = lambda name: f"wait:900,expect:screen=100,expect:headphones,expect:text={name}$,back,wait:500,expect:screen=12,expect:notext=Are you sure,expect:text={name}$,"  # noqa: E731
    for steps, gone, more in (
            (opens + plays + asked + "btkey:4b," + leads_to("Memo 1") + DELETE + "wait:2500,expect:text=Deleted$", ["MEMO0001.WAV"], {}),
            (opens + plays + asked + "btkey:4c,wait:500,expect:screen=9,btkey:4c," + leads_to("Radio 7 1"), [], {}),  # first to its beginning
            (opens + plays + asked + "btkey:4b,wait:500,expect:headphones," + yes, ["MEMO0002.MRK", "MEMO0002.WAV"], {"marks": marks(9)}),
            ("play,wait:900,play,wait:900,play,wait:1500,expect:headphones," + "back,wait:300," * 3 + "expect:screen=0," + opens + asked + "btkey:4b,wait:900,expect:headphones," + yes, ["MEMO0002.WAV"], {}),
            (opens + plays + asked + "wait:62000,expect:dark,btkey:4b,wait:1500,expect:dark,expect:headphones,voldn," + leads_to("Memo 1"), [], {"secs": 90})):
        secs = more.pop("secs", 20)
        img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", secs), Rec("MEMO0002.WAV", "2026-12-29 18:07", secs, **more), Rec("Radio 7 1.WAV", "2026-12-30 08:15", 9, 2), Rec("MEMO0003.WAV", "2026-12-30 09:05", 6)],
                      own=own, others=[(f"/Music/{n}.mp3", song(n)) for n in (1, 2, 3)])
        before = set(small(img))
        run(None if own else img, air + steps, BTPAIRED=1, **({"own": img} if own else {}))
        assert sorted(before - set(small(img))) == gone and set(small(img)) <= before, f"{gone}: {sorted(small(img))}"
        in_order(img)


def its_menu_goes_with_it(own):
    """Next on the headphones in the menu of the one that plays: it is that of the next one then, as with any song. Back leads out of it, and nobody
    is left there when that has ended. The same if it was just asked there whether to delete it"""
    opens = "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,down,wait:200,down,wait:200," + RECORDER + "wait:900,expect:screen=12,"
    menu, ask = opens + "down*3,play,wait:900,expect:text=Memo 2$,m,wait:300,expect:screen=8,", "m,wait:200,play,wait:400,expect:screen=9,expect:text=Are you sure?$,"
    goes = "btkey:4b,wait:900,expect:headphones,expect:screen=8,expect:text=Memo 1$,"
    out = "back,wait:500,expect:screen=100,expect:text=Memo 1$,back,wait:500,expect:screen=12,expect:text=Memo 1$,back,wait:500,expect:screen=11"
    ends = "until:quiet,wait:900,expect:screen=12,expect:text=Memo 1$,back,wait:500,expect:screen=11"
    img = three()
    before = small(img)
    for steps in (goes + out, goes + ends, ask + goes + out, ask + goes + ends, goes + "back,wait:500,expect:screen=100,m,wait:300,expect:screen=8,back,wait:300,expect:screen=100," + ends):
        run(None if own else img, menu + steps, BTPAIRED=1, **({"own": img} if own else {}))
    assert small(img).keys() == before.keys()


# ---------- marks ----------

def from_mark_to_mark():
    img = three("2026-12-28 18:07", marks=marks(4, 9, 15))
    where = "wait:300,state,"
    out = run(img, LIST + "down*3,wait:900,expect:text=3$,play,wait:500,wait:1000,"
              "next,wait:200,expect:text=Mark 1$," + where + "next,wait:200,expect:text=Mark 2$," + where + "next,wait:200,expect:text=Mark 3$," + where +
              "prev,wait:200,expect:text=Mark 2$," + where + "prev,wait:200,expect:text=Mark 1$," + where + "prev,wait:200,expect:text=Beginning$," + where +
              "expect:text=Memo 2$,forget,wait:200,expect:notext=Mark,prev,wait:900,expect:text=Radio 7 1$")
    at = [int(x) for x in re.findall(r"(\d+) of 20 s", out)]
    assert len(at) == 6 and all(a <= b <= a + 1 for a, b in zip((4, 9, 15, 9, 4, 0), at)), at
    # behind the last one Next leads on, as in any other
    run(three(marks=marks(4, 9, 15)), LIST + "down*3,play,wait:900,next*3,wait:300,next,wait:900,expect:text=Memo 1$," + ON)


def the_end_under_a_button():
    """A memo ends just while somebody presses a button: that was for its page. The list, which nobody has seen yet, does not take it. Back would lead out of
    the Recorder, Play begin the memo again, Next open its menu. A moment later they do"""
    img, ends = three(), LIST + "down*4,wait:300,expect:text=Dec 28 9:05$,play,wait:900," + ON + "until:screen=12,wait:{},{},wait:300,"
    above = "m,wait:300,expect:screen=12,expect:text=Yesterday 18:07$,"  # so the last one was highlighted before
    for late in (0, 150, 400):
        for key in ("back", "play", "next", "m", "down"):
            run(img, ends.format(late, key) + OFF + "wait:300," + above)
    for key, then in ("back", "expect:screen=11"), ("play", ON), ("next", "expect:text=New name$"), ("m", "expect:text=Yesterday 18:07$"):
        run(img, ends.format(600, key) + then)
    # not when the list was there all the time, or only a question has gone
    run(img, LIST + "down*4,play,wait:900,back,wait:300,expect:speaker,until:quiet," + above)
    run(img, LIST + "down*4," + ASK + "wait:900,play,wait:60," + above)


def marks_while_it_is_paused():
    """seen at once, and heard with Play"""
    out = run(three(marks=marks(4, 9, 15)), LIST + "down*3,play,wait:1500,play,wait:300,expect:quiet,next,wait:300,expect:text=0:04$,expect:text=Mark 1$,expect:quiet,next,wait:300,expect:text=0:09$,"
              "prev,wait:300,expect:text=0:04$,expect:quiet,state,play,wait:900,expect:speaker,state")
    at = [int(x) for x in re.findall(r"(\d+) of 20 s", out)]
    assert at[0] == 4 and at[1] in (4, 5), at


def odd_marks():
    """The file with them may have been cut off, or changed on a computer"""
    for text, n in ((marks(4, end=b""), 1), (marks(4, 9, end=b"")[:-12], 1), (marks(4, 9).replace(b"\n", b"\r\n"), 2), (b"", 0), (b"\0" * 5000, 0), (b"0:00:04 MARK", 1), (b"9:59:59 MARK 1\n", 1),
                    (b"99999999999:99999999:9999999999 MARK 1\n", 0), (b"999999:999999:999999 MARK 1\n", 0), (b"99999:99999:99999 MARK 1\n", 1), (b":::::: \n1:2:3\n: : :\n", 0), (b"0:00:04 MARK 1\n" * 3000, 3000)):
        img = storage("a.img", [Rec("MEMO0002.WAV", "2026-12-30 01:07", 20, marks=text)])
        out = run(img, LIST + "down,wait:900,texts,play,wait:900,expect:screen=100," + "next,wait:700," * 3)
        assert [w for w in said(out)[0] if w.isdigit()] == [str(n)] * (n > 0), f"{text[:40]}: {said(out)[0]}"


def marks_of_another():
    """a memo was deleted on a computer, and its marks were left there: the next one does not get them, whether it has some or not"""
    for steps, own in ("", None), ("m,wait:700,", 1):
        img = storage("a.img", [Rec("MEMO0004.WAV", "2026-12-28 09:05")], others=[("/REC/MEMO0005.MRK", marks(1, 2, 3))])
        run(img, LIST + BEGIN + f"expect:text=Memo 6$,wait:1500,{steps}" + SAVED + f"expect:text=Memo 6$,wait:900,expect:notext=3$,expect:{'text' if own else 'notext'}=1$")
        got = small(img)
        assert got["MEMO0005.MRK"] == marks(1, 2, 3) and ("MEMO0006.MRK" in got) == bool(own), got.keys()


def spoiled_marks(seed):
    """hundreds of damaged ones, one after the other"""
    r = random.Random(SEED * 1000 + seed)
    files = []
    for n in range(1, 251):
        b = bytearray(marks(*sorted(r.sample(range(30000), r.randint(1, 40)))))
        for _ in range(r.randint(1, 8)):
            k = r.randrange(len(b) + 1)
            b[k:k + r.choice((0, 1, 30))] = r.choice((bytes([r.randrange(256)]), r.randbytes(r.randrange(90)), b"9" * r.randrange(200), b":" * r.randrange(9), b"\n" * r.randrange(70), b""))
        files.append(Rec(f"MEMO{n:04}.WAV", "2026-12-28 09:05", 1, marks=bytes(b[:r.choice((None, None, r.randrange(len(b) + 1)))])))
    run(storage("a.img", files), LIST + "down,wait:500," * 250)
    run(storage("a.img", files), LIST + "".join("down,wait:60,play,wait:400,next,wait:200,prev,wait:200,back,wait:200," for _ in range(60)))


# ---------- a new one ----------

EMPTY = "expect:text=Record$,"  # then for how long there is room
BEGIN = "play,wait:400,expect:screen=4,expect:text=Save$,expect:text=Mark$,"
SAVED = "back,wait:700,expect:screen=12,expect:text=Saved$,"


def lit(*names):
    """Is there light on the disc in these pictures? Looked at between its edge and the microphone, where a ring leaves everything dark"""
    column = [[(D / n).read_bytes()[-128 * 160 * 3:][(128 * y + 41) * 3:][:3] for y in range(16, 120)] for n in names]
    return [sum(green > 190 and red < 120 for red, green, _ in c) > 12 for c in column]


def light_says_it_records():
    """The disc is a pale ring as long as nothing can be recorded. A card that comes in gives it its light again, and is not called a locked one
    before it is known"""
    for img in storage("none.img"), three():
        free = f"expect:text={room(img)}$,"
        run(img, LIST + free + f"shot:{D / 'a'},cardout,wait:1500,expect:text=Insert an SD card$,shot:{D / 'b'},forget,cardin,until:text={room(img)}$,expect:notext=Card is locked,wait:900,shot:{D / 'c'},"
            f"readonly:2,cardout,wait:1500,cardin,wait:2500,expect:text=Card is locked$,shot:{D / 'd'},play,wait:900,expect:screen=12,readonly:0,cardout,wait:1500,forget,cardin,wait:2500,{free}shot:{D / 'e'}", REDRAW=1)
        assert lit(*"abcde") == [True, False, True, False, True], lit(*"abcde")
        in_order(img)


def only_play_records():
    """somebody who only looks around leaves nothing behind"""
    for look in (EMPTY, "expect:text=Memo 3$,expect:notext=Press Play,"):
        img = storage("a.img") if look == EMPTY else three()
        had = small(img)
        run(img, LIST + look + HOW + "wait:900,back,wait:900,expect:screen=12," + look + "fwd,wait:300,rwd,wait:300,volup,wait:300,voldn,wait:300,m,wait:900,down,wait:900,expect:screen=12,power,wait:500,back,wait:500,expect:screen=12,"
                 "prev,wait:600,expect:screen=11,play,wait:900,expect:screen=12,back,wait:600,expect:screen=11,back,wait:300,expect:screen=0")
        assert small(img) == had, small(img).keys()
        in_order(img)


def begins_plays_and_goes(where, how=WAV):
    """the whole way of a memo, without its name and without Files"""
    card, own = (None if where == "own" else storage("a.img")), (storage("own.img", own=True) if where != "card" else None)
    run(card, LIST + EMPTY + BEGIN + "expect:text=Memo 1$,wait:2500,m,wait:2900," + SAVED + "expect:text=Memo 1$,expect:text=Today 14:32$,expect:text=0:05$,"
        "wait:900,expect:text=1$,play,wait:900," + ON + "expect:text=Memo 1$,expect:notext=Recording,wait:3000,expect:text=1 / 1$,wait:4000," + OFF
        + DELETE + "wait:900,expect:text=Deleted$," + EMPTY + "back,wait:300,expect:screen=11,play,wait:900," + EMPTY + "down,wait:200,expect:sel=0", own=own, QUALITY=how)
    for img in filter(None, (card, own)):
        assert not small(img), small(img).keys()
        in_order(img)


def one_decoder_after_another(slow):
    """An MP3, the first recording, which needs the memory of all decoders, that memo with the very next press, and the MP3 again: without a gap, also with a slow
    card. The microphone hears a number that rises with every sample, and all of them are heard again"""
    img = storage("a.img", [], others=[("/Music/1.mp3", song(1))])
    run(img, "wait:3500,play,wait:300,play,wait:300,play,wait:4000," + ON + "back,wait:300,back,wait:300,back,wait:300,expect:screen=0,down,wait:120,down,wait:120," + RECORDER + "wait:2500,"
        + BEGIN + "wait:6000,back,wait:60,play,until:speaker,wait:500,expect:screen=100,expect:text=Memo 1$,wait:9000," + OFF
        + "back,wait:400,back,wait:400,expect:text=Continue your song?$,play,wait:900," + ON + "expect:text=1$,gaps:0", MIC=1, PCM=D / "pcm", **({"SECTOR": 1500, "WRITE": 7000, "STALL": 300} if slow else {}))
    heard, longest, n = array.array("h", (D / "pcm").read_bytes())[::2], 0, 1
    for a, b in zip(heard, heard[1:]):
        n = n + 1 if (b - a) & 0xffff == 1 else 1
        longest = max(longest, n)
    size = held(img)["/REC/MEMO0001.WAV"][0]
    assert longest == (size - HEAD) // 2 > 6 * RATE, f"{longest} of {(size - HEAD) // 2}"


def its_decoder_cannot_be_read():
    """It comes with the one for MP2. That is said, the list stays as it is, and the next Play tries again"""
    run(three(), LIST + "down*4,wait:300,expect:text=Dec 28 9:05$,set:NOPART=MP2,play,wait:300,expect:text=Can't open: try again$," + OFF + "wait:2500,set:NOPART=,play,wait:900," + ON + "expect:text=Memo 1$")


def too_short():
    """less than a second is nothing: it is not kept, nor are its marks, and its number is free again. A pause does not count."""
    img = storage("a.img", [Rec("MEMO0004.WAV", "2026-12-28 09:05")])
    had = small(img)
    gone = "down,wait:300,expect:text=Memo 4$,expect:notext=Memo 5,m,wait:300," + AT_DISC  # a key, as its own screen may have been drawn once more after Back
    run(img, LIST + "play,wait:300,back,wait:700,expect:screen=12,expect:text=Too short," + gone + "play,wait:100,m,wait:200,back,wait:700,expect:text=Too short,"
             "play,wait:500,play,wait:9000,expect:text=Paused$,back,wait:700,expect:text=Too short," + gone)
    assert small(img) == had, small(img).keys()
    in_order(img)
    run(img, LIST + "play,wait:1500,expect:text=Memo 5$," + SAVED + "expect:text=Memo 5$," + "play,wait:500,play,wait:3000,play,wait:400," + "back,wait:700,expect:screen=12")
    assert "MEMO0005.WAV" in small(img)


def the_new_one_is_highlighted():
    """whatever the clock said when it was made: the next key can already play it"""
    for clock, before in ((NOW, "2026-12-28 09:05"), (None, "2026-12-28 09:05"), ("2026-06-01 12:00:00", "2026-12-28 09:05"), (None, "")):
        img = storage("a.img", [Rec(f"MEMO{n:04}.WAV", before) for n in (3, 1, 2, 8, 7)] + [Rec("Radio 1.WAV", "2026-12-29 10:00", 5, 2)])
        run(img, LIST + BEGIN + "wait:1500," + SAVED + "expect:text=Memo 9$,play,wait:600," + ON + "expect:text=Memo 9$,back,wait:300," + ASK + "wait:300,expect:text=Are you sure?$,expect:text=Memo 9$", CLOCK=clock)


def where_it_goes():
    """the card if it can be written, else the player itself, else nowhere, and what is missing is said"""
    card, own = storage("a.img"), storage("own.img", own=True, mb=200)
    on, in_it = f"expect:text={room(card)}$,", f"expect:text={room(own, True)}$,"
    assert on != in_it
    run(card, LIST + on + "cardout,wait:2500," + in_it + BEGIN + "wait:1500," + SAVED + "expect:text=Memo 1$,cardin,wait:2500,m,wait:300," + on + BEGIN + "expect:text=Memo 2$,wait:1500," + SAVED, own=own)
    assert list(small(own)) == ["MEMO0001.WAV"] and list(small(card)) == ["MEMO0002.WAV"], (small(own).keys(), small(card).keys())
    run(card, "readonly:2,cardout,wait:900,cardin,wait:900," + LIST + f"expect:text={room(own, True)}$," + BEGIN + "wait:1500," + SAVED.replace("Saved", "Saved in the player") + "expect:text=Memo 3$", own=own)
    assert "MEMO0003.WAV" in small(own)
    for img, how, says, cure in ((None, {}, "Insert an SD card$", "Insert an SD card$"), (None, {"own": own, "writable": False}, "Insert an SD card$", "Insert an SD card$"),
                                 (card, {"own": own, "writable": False}, "Card is locked$", "Try another card$")):
        run(img, "readonly:2,cardout,wait:900,cardin,wait:900," * bool(img) + LIST + f"expect:text={says},play,wait:500,expect:screen=12,expect:text={cure},play,wait:500,expect:screen=12", **how)


HOW = "next,wait:600,expect:text=Quality$,expect:text=Save to$,"  # from the disc
FREE = "expect:text=%s$,"


def how_it_is_recorded():
    """How good it is to sound and where it goes: that counts for the next recording, and is still there after a new start, whatever the clock has kept"""
    card, own, kept = storage("a.img"), storage("own.img", own=True, mb=200), D / "kept"
    kept.unlink(missing_ok=True)
    run(card, LIST + FREE % room(card, second=12000) + "expect:text=MP3$," + HOW + "expect:text=Good$,expect:text=43 MB an hour$,expect:text=SD card$,"
        "play,wait:300,expect:text=Best$,expect:text=173 MB an hour$,expect:text=WAV$,next,wait:300,expect:text=Small$,expect:text=22 MB an hour$,expect:text=MP3$,next,wait:300,expect:text=Good$,"
        "prev,wait:300,expect:text=Small$,back,wait:900,expect:screen=12," + AT_DISC + FREE % room(card, second=6000) + BEGIN + "expect:text=MP3$,wait:1500," + SAVED, own=own, QUALITY=None, KEPT=kept)
    assert list(small(card)) == ["MEMO0001.MP3"] and mp3(1, 48)[HEAD:HEAD + 4] == small(card)["MEMO0001.MP3"][HEAD:HEAD + 4], small(card).keys()
    for more in {"KEPT": kept}, {}:
        run(card, LIST + HOW + "expect:text=Small$,expect:text=SD card$", own=own, known=True, QUALITY=None, **more)
    small_card, small_own = room(card, second=6000), room(own, True, 6000)
    assert small_card != small_own
    run(card, LIST + HOW + "down,wait:300," + FREE % small_card + "play,wait:300,expect:text=Player$," + FREE % small_own + "back,wait:900," + AT_DISC + FREE % small_own + BEGIN + "wait:1500," + SAVED
        + "expect:text=Memo 2$,expect:text=Today 14:32$", own=own, known=True, QUALITY=None)
    assert list(small(own)) == ["MEMO0002.MP3"] and list(small(card)) == ["MEMO0001.MP3"], (small(own).keys(), small(card).keys())
    run(card, LIST + HOW + "expect:text=Player$,down,wait:300,play,wait:300,expect:text=SD card$,m,wait:300,play,wait:300,expect:text=Good$", own=own, known=True, QUALITY=None)
    for img in card, own:
        in_order(img)


def the_noise_filter():
    """It is off at first. What is chosen counts from the next recording on, and is still there after a new start"""
    for own in None, storage("own.img", own=True, mb=200):
        card, heard, at = own or storage("a.img"), D / "heard", LIST + HOW + "m,wait:300,expect:text=Noise filter$,"
        off, on = "expect:text=Off$,expect:text=All sounds stay$,", "expect:text=On$,expect:text=Voices stand out$,"
        def record(steps, **env):
            for f in heard.parent.glob("heard*"): f.unlink()
            run(None if own else card, at + steps + "back,wait:900," + AT_DISC + BEGIN + "wait:2500," + SAVED, own=own, QUALITY=None, HEARD=heard, **env)
            return heard.with_name("heard0.raw").exists()
        assert not record(off), "it was at work"
        assert record(off + "play,wait:300," + on, known=True), "it was not at work"
        assert record(on, known=True), "it was not at work after a new start"
        assert not record(on + "next,wait:300," + off, known=True), "it was still at work"
        assert list(small(card)) == [f"MEMO000{n}.MP3" for n in range(1, 5)], small(card).keys()
        in_order(card)


def where_it_could_go():
    """The card is pulled out and comes back while that page is open; and there is nothing to choose, or nothing at all: then it says what is missing, and stays as it was"""
    card, own = storage("a.img"), storage("own.img", own=True, mb=200)
    on, in_it, again = FREE % room(card, second=12000), FREE % room(own, True, 12000), "wait:2500,m,wait:200,down,wait:300,"  # what was said has gone, and all is written once more
    run(card, LIST + HOW + "down,wait:300,expect:text=SD card$," + on + "cardout,wait:2500,expect:text=Player$," + in_it + "play,wait:300,expect:text=Insert an SD card$," + again + "expect:text=Player$,"
        "cardin,wait:2500,expect:text=SD card$," + on + "play,wait:300,expect:text=Player$," + in_it + "play,wait:300,expect:text=SD card$", own=own, QUALITY=GOOD)
    run(card, LIST + HOW + "down,wait:300," + on + "next,wait:300,expect:text=Can't save there$," + again + "expect:text=SD card$," + on, own=own, writable=False, QUALITY=GOOD)
    run(card, LIST + HOW + "down,wait:300,expect:text=SD card$," + on, own=own, writable=False, QUALITY=TO_PLAYER)  # as it was wished, but not possible any more
    run(None, LIST + HOW + "down,wait:300,expect:text=SD card$,expect:text=No card$,play,wait:300,expect:text=Insert an SD card$," + again + "expect:text=SD card$,expect:text=No card$", QUALITY=GOOD)
    run(None, LIST + HOW + "down,wait:300,expect:text=Player$," + in_it, own=own, QUALITY=GOOD)
    run(card, LIST + HOW + "wait:2500,down,wait:900,play,wait:900,m,wait:900,play,wait:900,cardout,wait:2500,m,wait:900,back,wait:900,expect:screen=12", own=own, QUALITY=GOOD, REDRAW=1)


def pressed_on_the_way(where):
    """Play comes while the light is still on its way to a row, and to write takes long: what has changed is seen first and written then. And whatever is pressed how
    quickly, no line lies over another one as long as that takes (the simulator says so)"""
    img, own = storage("a.img", own=where == "own", mb=200), where == "own"
    there = dict(own=img if own else None, QUALITY=GOOD)
    slow = "set:NANDWRITE=250000," if own else "set:WRITE=150000,"
    for first, at in ("", 0), ("down,", 1), ("m,", 2):
        for k, d in ("m", -1), ("down", 1):
            film, top = D / f"{at}{k}", 73 + (at + d) % 3 * 21
            run(None if own else img, LIST + HOW + f"{first}wait:2500,{slow}film:{film}:40:60,{k},play,wait:3000", **there)
            shots = [(D / f"{at}{k}{n:03}.ppm").read_bytes()[-160 * 384:] for n in range(60)]
            light = [[b[y * 384 + 18:y * 384 + 366] for y in range(top + 3, top + 33)] for b in shots]  # what is in the highlighted row
            since = light.index(light[-1]) * 40
            assert since < 500, f"{first}{k}, play: what is new was only to be seen after {since} ms"
    run(None if own else img, LIST + HOW + f"wait:2500,{slow}rand:600,wait:900,expect:screen=12", CARD=0, KEYS="3,4,6,3,4,1", DRAW=5000, SEED=SEED, **there)


def each_press_counts(where):
    """To write takes half a second, and no button is noticed meanwhile: so it is done a second after the last one, or when the page is left"""
    own, slow = where == "own", "set:NANDWRITE=150000," if where == "own" else "set:WRITE=80000,"
    for after, then in (60, "wait:2500"), (150, "back,wait:2500"), (240, "wait:2500"):
        img = storage("a.img", own=own, mb=200)
        there = dict(own=img if own else None)
        run(None if own else img, LIST + HOW + f"wait:2500,{slow}playflag:100@{after},play,wait:900,expect:text=Small$,{then}", QUALITY=GOOD, **there)
        run(None if own else img, LIST + HOW + "expect:text=Small$", QUALITY=None, known=True, **there)


def marks_while_recording():
    """One is set at once, also while the recording is paused, but only one in the same place, and one as long as M stays down. They are where they were set."""
    img = storage("a.img")
    run(img, LIST + BEGIN + "wait:2500,m,wait:2000,play,wait:300,expect:text=Paused$,m,wait:300,m,wait:3000,m,wait:300,play,wait:300,expect:notext=Paused,wait:2000,m,wait:900,"
        + "ladder:300,wait:3000,ladder:837,wait:900,m,wait:900," + SAVED + "wait:900,expect:text=5$")
    at = [int(x) for x in re.findall(rb"^0:00:(\d+) MARK \d$", small(img)["MEMO0001.MRK"], re.M)]
    assert len(at) == 5 and all(a <= b <= a + 1 for a, b in zip((2, 5, 7, 8, 12), at)), at


# ---------- deleting ----------

KINDS = (("fat16", None), ("fat32", None), ("exfat", None), ("fat32", 70), ("exfat", 70), ("fat32", 6000), ("own", None))  # with 70 MB its clusters have 512 bytes, with 6000 MB 32 KB


def some(kind, mb=None, **more):
    """five recordings with much between them, and songs; on a card with small clusters, or with large ones"""
    files = [Rec("MEMO0001.WAV", "2026-12-26 09:05", 7, marks=marks(2)), Rec("LECT0002.WAV", "2026-12-27 09:05", 300, marks=marks(4, 200)), Rec("Radio 1 1.WAV", "2026-12-28 09:05", 9, 2),
             Rec("Ein sehr langer Name für eine Aufnahme aus dem Radio, der nie endet 12.wav", "2026-12-29 09:05", 5, 2, marks=marks(1)), Rec("MEMO0005.WAV", "2026-12-30 09:05", 6)]
    return storage("a.img", files, own=kind == "own", kind=kind if kind != "own" else "fat32", mb=mb, **more)


def held(img):
    """whatever is on the storage, the recordings too: path -> size and the first 100 KB"""
    v = fat.Volume(fat.Sparse(img))
    return {e.path: (e.size, bytes(v.read(e, 100000))) for e in v.tree() if not e.attr & fat.DIR and "A02OS" not in e.path}


def deletes(kind, mb):
    """each of them, one after the other, in any order: both its files are gone, all else is as it was, and the table is in order"""
    img = some(kind, mb, others=[("/Music/1.mp3", song(1)), ("/Music/2.mp3", song(2)), ("/REC/notes.txt", b"mine")])
    names = [["MEMO0005.WAV"], ["Ein sehr langer Name für eine Aufnahme aus dem Radio, der nie endet 12.wav", "Ein sehr langer Name für eine Aufnahme aus dem Radio, der nie endet 12.MRK"], ["Radio 1 1.WAV"], ["LECT0002.WAV", "LECT0002.MRK"], ["MEMO0001.WAV", "MEMO0001.MRK"]]
    where = {"own": img} if kind == "own" else {}
    left = held(img)
    for i in random.Random(SEED + len(kind)).sample(range(5), 5):
        at = 1 + i - sum(f"/REC/{n[0]}" not in left for n in names[:i])
        run(None if where else img, LIST + f"down*{at}," + DELETE + "wait:2500,expect:screen=12,expect:text=Deleted$,wait:300", **where)
        for n in names[i]:
            left.pop(f"/REC/{n}")
        assert held(img) == left, f"{names[i]}: {sorted(set(left) ^ set(held(img)))}"
        in_order(img)
    run(None if where else img, LIST + EMPTY, **where)


def deletes_beside_a_song(kind, mb):
    """a long one, while a song from the same storage plays that needs much of it: not a moment without music, and nothing is damaged"""
    for what, name in ((song(1, 60), "1.mp3"), (hard("flac"), "2.flac"), (hard("mp3"), "3.mp3")):
        img = some(kind, mb, others=[(f"/Music/{name}", what)])
        left = held(img)
        where = {"own": img} if kind == "own" else {}
        out = run(None if where else img, "wait:3500,play,wait:300,play,wait:300,play,wait:900,expect:screen=100,back,wait:300,back,wait:300,back,wait:300,expect:screen=0,down,wait:120,down,wait:120," + RECORDER
                  + "wait:900,down*4,wait:900,expect:text=2$," + DELETE + ("wait:6500," if mb == 70 else "wait:2500,") + "expect:text=Deleted$,wait:1500," + ("" if where else "expect:speaker,gaps:0"), SECTOR=1200, WRITE=2500, REDRAW=1, **where)
        assert out.count("song ") == 1, out
        for n in ("LECT0002.WAV", "LECT0002.MRK"):
            left.pop(f"/REC/{n}")
        assert held(img) == left, f"{name}: {sorted(set(left) ^ set(held(img)))}"
        in_order(img)


def deletes_what_plays():
    """the sound ends first; and nobody is asked later whether to go on with it"""
    for how in ("back,wait:300,", "play,wait:300,expect:quiet,back,wait:300,", "back,wait:300,back,wait:300,play,wait:900,expect:text=Memo 2$,"):  # it plays, waits, or the list has been left
        img = three(marks=marks(4))
        run(img, LIST + "down*3,play,wait:1500," + how + DELETE + "wait:900,expect:quiet,expect:text=Deleted$,expect:text=Memo 1$,back,wait:300,expect:screen=11,expect:notext=Continue your song?,wait:6000,expect:quiet,back,wait:300,expect:screen=0,expect:notext=Continue your song?,expect:notext=Memo 2,expect:text=Choose a song$,back,wait:300,expect:screen=0,expect:notext=Memo 2")
        assert "MEMO0002.WAV" not in small(img) and "MEMO0002.MRK" not in small(img) and len(small(img)) == 3, small(img).keys()
        in_order(img)


def chosen_in_haste():
    """Play while the light is still on its way from the disc to the row: Now playing lies over that, and leads back to a list that stands, without the words of the disc"""
    for ms in (10, 20, 40):
        run(three(), LIST + f"down,wait:{ms},play,wait:900," + ON + "m,wait:300,m,wait:300,expect:text=Delete memo$,play,wait:300,expect:text=Are you sure?$,down,wait:200,play,wait:1500,expect:text=Deleted$,expect:text=Radio 7 1$,expect:notext=WAV$", DRAW=100)


def deletes_from_its_menu():
    """in Now playing: it is called what it is, whatever its name, and has the sign of that; its marks go as well, and those of another one, or of a song, stay"""
    menu = "wait:900," + ON + "m,wait:300,expect:screen=8,m,wait:300,expect:text={}$,"
    yes = "play,wait:300,expect:text=Are you sure?$,down,wait:200,play,wait:1500,expect:text=Deleted$,"
    memo, other, fine = "Delete memo", "Delete it", bytearray(wav(9, 2))
    fine[24:32] = struct.pack("<II", 44100, 176400)  # of Pulse
    kinds = [("MEMO0001.WAV", memo, {}), ("Lecture.WAV", memo, {}), ("Memo 1 Hall.WAV", memo, {"channels": 2}), ("Talk.MP3", memo, {"kbps": 96}), ("Small talk.MP3", memo, {"kbps": 48}),
             *((f"Radio 7 {k}.MP3", other, {"channels": 2, "kbps": k}) for k in (128, 192, 224)), ("Beat.WAV", other, {"data": fine})]
    files = [Rec(name, f"2026-12-28 {20 - i:02}:05", 9, marks=marks(i + 1), **how) for i, (name, _, how) in enumerate([*kinds, ("MEMO0004.WAV", memo, {})])]
    img = storage("a.img", files, others=[(f"/Music/{n}.mp3", song(n)) for n in (1, 2)] + [("/Music/1.MRK", b"another")])
    left, sign, rows = held(img), {}, slice(24 * 384, 56 * 384)
    for name, says, _ in kinds:
        run(img, LIST + "down,wait:200,play," + menu.format(says) + yes.replace("down,", f"shot:{D / 'asked'},down,") + "expect:screen=12,wait:900,expect:quiet,expect:notext=Continue")
        sign.setdefault(name.split()[0] if says == other else memo, set()).add((D / "asked").read_bytes()[-3 * 128 * 160:][rows])
        for end in name[-4:], ".MRK":
            left.pop(f"/REC/{name[:-4]}{end}")
        assert held(img) == left, f"{name}: {sorted(set(left) ^ set(held(img)))}"
        in_order(img)
    assert len(sign) == len(set.union(*sign.values())) == 3, {k: len(v) for k, v in sign.items()}  # one each, and no two the same
    run(img, "wait:3500," + "play,wait:600," * 3 + menu.format("Delete song") + yes + "expect:speaker")
    left.pop("/Music/1.mp3")
    assert held(img) == left, sorted(set(left) ^ set(held(img)))


def keeps():
    """every other answer"""
    img = three(marks=marks(4))
    had = small(img)
    ask = ASK + "wait:300,expect:text=Are you sure?$,expect:text=Memo 2$,expect:text=Keep it$,expect:text=Delete it$,"
    run(img, LIST + "down*3," + "".join(ask + no + "wait:700,expect:screen=12,expect:text=Memo 2$,expect:text=Radio 7 1$,expect:notext=Deleted," for no in
                                        ("play,", "back,", "prev,", "down,wait:150,back,", "down,wait:150,prev,", "down,wait:150,m,wait:150,play,", "down,wait:150,down,wait:150,play,", "m,wait:150,m,wait:150,play,"))
        + ask + "next,wait:300,next,wait:300,volup,wait:300,power,wait:600,back,wait:600,expect:text=Are you sure?$,down,wait:200,power,wait:600,back,wait:600,expect:text=Are you sure?$,"
        "wait:65000,expect:dark,play,wait:300,expect:light,down,wait:200,expect:text=Delete it$,back,wait:500,expect:text=Radio 7 1$")
    assert small(img) == had, small(img).keys()


def where_nothing_can_be_deleted():
    """a locked card, one that refuses to be written, and a storage that only a computer can write"""
    img = three()
    had = small(img)
    run(img, "readonly:2,cardout,wait:900,cardin,wait:900," + LIST + "down*2,next,wait:500,expect:text=Card is locked$,expect:notext=New name,play,wait:900," + ON)
    run(img, LIST + "down*2,readonly:1," + DELETE + "wait:2500,expect:screen=12,expect:text=Can't delete it$,expect:text=Memo 3$,expect:text=Radio 7 1$,expect:text=Memo 2$,wait:900,play,wait:900," + ON + "expect:text=Radio 7 1$,back,wait:300,"
             "readonly:0," + DELETE + "wait:2500,expect:text=Deleted$")
    had.pop("Radio 7 1.WAV")
    assert small(img) == had, small(img).keys()
    in_order(img)
    img = storage("own.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 8)], own=True)
    run(None, LIST + "down,wait:200,next,wait:500,expect:text=Needs a computer$,expect:notext=New name,play,wait:900," + ON, own=img, writable=False)


def cut_off_at_any_write(kind):
    """The power goes away while one is deleted. The others are whole after each single write, and what is there of it can be seen and deleted again."""
    img = some(kind, others=[("/Music/1.mp3", song(1))])
    base = img.rename(D / "base.img")
    shutil.copy(base, img)
    run(img, LIST + "down*4," + DELETE + "wait:2500,expect:text=Deleted$,wait:200", WLOG=D / "log")
    gone = {"/REC/LECT0002.WAV", "/REC/LECT0002.MRK"}
    first, log = held(base), (D / "log").read_bytes()
    n, there = len(log) // 516, []
    with open(base, "r+b") as f:
        for i in range(n):
            f.seek(struct.unpack_from("<I", log, i * 516)[0] * 512)
            f.write(log[i * 516 + 4:i * 516 + 516])
            f.flush()
            now = held(base)
            there.append(sum(g in now for g in gone))
            assert {k: v for k, v in now.items() if k not in gone} == {k: v for k, v in first.items() if k not in gone}, f"after write {i + 1} of {n}"
            in_order(base, but=("belong to nothing", "the two tables differ", "free: ", "LECT0002", "in use"))
            if i % (n // 6 + 1) == 0 or 0 < there[-1] < 2 and there[-2:-1] != [there[-1]]:
                again = D / "again.img"
                shutil.copy(base, again)
                run(again, LIST + "down*4,wait:900," + (DELETE + "wait:2500,expect:text=Deleted$," if "/REC/LECT0002.WAV" in now else "expect:text=Memo 1$,") + "m*4,wait:200," + "play,wait:1500,expect:screen=4," + SAVED)
                after = held(again)
                assert "/REC/LECT0002.WAV" not in after and "/REC/MEMO0006.WAV" in after, after.keys()
    assert there[-1] == 0, there
    return f"{n} writes"


def beside_many_signs():
    """Bluetooth, the sleep timer and the battery stand in the title line as well. There a new memo is only called by its number, and a pause has
    a sign instead of its word. (The simulator stops when a text is too wide.)"""
    img = storage("a.img", [Rec("MEMO1232.WAV", "2026-12-28 09:05", 30), Rec("MEMO1233.WAV", "2026-12-29 09:05", 30)])
    signs = "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300," + "next,wait:120," * 4 + "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["sleep"] + "play,wait:200," * 3 + "expect:on=60 min$,back,wait:300,back,wait:300,"
    run(img, signs + "prev,wait:120,prev,wait:120," + RECORDER + "wait:2500,expect:screen=12,expect:text=60m$,expect:text=Recorder$," + BEGIN + "expect:text=1234$,expect:notext=Memo 1234,wait:2500,m,wait:900,"
             "play,wait:900,power,wait:300,back,wait:300,expect:screen=4,expect:text=60m$,expect:notext=1234,expect:notext=Paused,play,wait:900,expect:text=1234$," + SAVED + "wait:2500,expect:text=Memo 1234$,"
             "down,wait:300,play,wait:1500,expect:headphones,back,wait:300," + ASK + "wait:300,expect:text=Memo 1233$,down,wait:200,play,wait:2500,expect:screen=12,expect:text=Memo 1232$", BTPAIRED=1, REDRAW=1)
    assert "MEMO1233.WAV" not in small(img), small(img).keys()


def it_gets_ready():
    """The player's own storage may have to be put in order, two seconds at a time. Meanwhile the disc is not lit, and what is pressed is done
    afterwards. Beside a song nothing of this happens"""
    own = storage("own.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 8)], own=True, others=[("/Music/1.mp3", song(1))])
    opens, ready = HOME + RECORDER + "wait:150,expect:screen=12,", f"down,wait:900,m,wait:900,expect:notext=Getting ready,expect:text={room(own, True)}$,"
    run(None, opens + "expect:text=Getting ready$,wait:9000," + ready, own=own, NANDDUE=3, REDRAW=1)
    new = storage("new.img", own=True)
    run(None, opens + EMPTY + f"expect:text=Getting ready$,shot:{D / 'a'},wait:9000,forget,power,wait:300,back,wait:900,expect:notext=Getting ready,{EMPTY}expect:text={room(new, True)}$,shot:{D / 'b'}", own=new, NANDDUE=3, REDRAW=1)
    assert lit("a", "b") == [False, True], lit("a", "b")
    run(None, opens + "tap:900,wait:3000,expect:screen=11", own=own, NANDDUE=2, REDRAW=1)
    run(None, opens + "playflag:120@900,wait:7000,expect:screen=4,expect:text=Memo 2$," + SAVED, own=own, NANDDUE=2, REDRAW=1)
    run(None, "wait:3500,play,wait:300,play,wait:300,play,wait:900,expect:screen=100,back,wait:300,back,wait:300,back,wait:300,expect:screen=0,down,wait:120,down,wait:120," + RECORDER
        + "wait:900,expect:speaker," + ready + "wait:4000,expect:speaker," + ready + "until:text=Getting ready$,expect:quiet,wait:9000," + ready, own=own, NANDDUE=3, REDRAW=1)


def it_gets_ready_while_a_drop_sounds():
    """The sound of something that is plugged in is made in the memory where the list looks for a place: first the one, then the other"""
    own = storage("own.img", own=True)
    for ms in 150, 250, 350:
        run(None, HOME + RECORDER + f"wait:{ms},usb:1,wait:1500,expect:screen=12", own=own)


def every_number_is_taken():
    """9999 memos: there cannot be another. One is deleted, and the next one gets its number"""
    img = storage("a.img", [Rec("MEMO0001.WAV", "", 1)], mb=400)
    v = fat.Volume(fat.Sparse(img))
    for n in range(2, 10000):
        v.add(f"/REC/MEMO{n:04}.WAV", b"", size=20000)
    v.settle()
    had = set(small(img))
    run(img, LIST + "play,wait:2500,expect:screen=4,expect:text=Too many$,expect:text=recordings$,expect:text=Delete old ones$,expect:notext=Recording stopped,wait:20000,expect:screen=4,back,wait:2500,expect:screen=12,expect:text=Memo 9999$")
    assert set(small(img)) == had, had ^ set(small(img))
    run(img, LIST + "down*2,expect:text=Memo 9998$," + DELETE + "wait:2500,expect:text=Memo 9997$,m*2," + AT_DISC + "play,wait:2500,expect:screen=4,expect:text=Memo 9998$,wait:3000," + SAVED + "expect:text=Memo 9998$")
    assert set(small(img)) == had, had ^ set(small(img))
    in_order(img)


# ---------- what can go wrong with a storage ----------

def out_and_in():
    """the card is pulled out with the list open, and put in again: only what is there is on show, and the memo that plays stays highlighted"""
    card, own = three(), storage("own.img", [Rec("MEMO0004.WAV", "2026-12-29 20:00", 15)], own=True)
    run(card, LIST + "down*4,expect:text=Memo 2$,cardout,wait:1500,expect:text=Memo 4$,m,wait:300,m,wait:300,m,wait:900," + AT_DISC + f"expect:text={room(own, True)}$," + "expect:notext=Memo 2,expect:notext=Memo 3,down,wait:300,play,wait:900," + ON + "expect:text=Memo 4$,expect:text=1 / 1$,back,wait:300,"
        "cardin,wait:2500,expect:speaker,down,wait:200,expect:text=Memo 2$,m,wait:300,play,wait:300,expect:screen=100,expect:text=Memo 4$", own=own)
    run(card, LIST + "down*2,expect:text=Radio 7 1$,cardout,wait:1500,expect:text=Insert an SD card$,expect:notext=Press Play," + f"cardin,wait:2500,expect:text={room(card)}$," + "down*2,expect:notext=Press Play,play,wait:900," + ON + "expect:text=Radio 7 1$")
    # while the question is on show, or what has just been answered: nothing is deleted, here or there
    for img, steps in ((card, ASK + "wait:300,down,wait:200,cardout,wait:1500,play,wait:900,expect:notext=Deleted"), (card, ASK + "wait:300,down,wait:200,cardout,play,wait:1500,expect:notext=Deleted,cardin,wait:2500,expect:text=Memo 2$")):
        had = small(img)
        run(img, LIST + "down*3," + steps)
        assert small(img) == had, small(img).keys()
        in_order(img)


def another_card():
    """with the very same names on it, at the same places: what was asked about the one is not done to the other"""
    first = three(marks=marks(4))
    first = first.rename(D / "first.img")
    a, b, had = D / "a.img", D / "second.img", small(first)
    for steps in (ASK + "wait:300,down,wait:200,card:{},play,wait:2500,expect:notext=Deleted", DELETE + "card:{},wait:2500", "play,wait:900,back,wait:200," + DELETE + "card:{},wait:2500",
                  ASK + "wait:300,card:{},wait:1500,expect:screen=12,expect:text=Memo 3$,m,wait:300,expect:notext=Keep it,play,wait:900"):
        shutil.copy(first, a)
        shutil.copy(first, b)
        run(a, LIST + "down*3," + steps.format(b))
        assert small(b) == had, f"{steps}: {small(b).keys()}"
        for img in (a, b):
            in_order(img, but=("free: ", "belong to nothing"))


def bad_contact(n):
    """every so many-th transfer fails: the list is whole, and what does not work then works afterwards. Or only one, wherever that is: nobody notices"""
    img = three("2026-12-28 18:07", marks=marks(4, 9))
    all_three = "".join(f"expect:text={t}$," for t in ("Memo 3", "Radio 7 1", "Memo 2"))
    if n < 100:
        run(img, f"err:{n}," + LIST + all_three + "down,wait:900," + ("play,wait:2500," + ON + "back,wait:300,") * (n > 9) + "down," + ASK.replace("expect:text=New name$,", "") + "wait:300,down,wait:200,play,wait:2500,expect:screen=12,err:0,wait:1500,back,wait:500,play,wait:900,expect:screen=12,expect:text=Memo 3$,"
                 + "down,wait:200," * (n < 9) + "play,wait:900," + ON + "expect:text=Memo 3$")  # what has played is highlighted
    else:
        for i in range(n % 100, 60, 10):
            run(img, HOME + RECORDER.rsplit("play", 1)[0] + f"once:{i + 1},play,wait:1500,expect:screen=12," + all_three + "down*3,wait:900,expect:text=2$,play,wait:900," + ON)
    in_order(img, but=("free: ", "belong to nothing", "the two tables differ"))


def full():
    """there is no room for a new one: it says so, and deleting makes some. With little room it records until that is used up"""
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 50)], mb=40)
    v = fat.Volume(fat.Sparse(img))
    v.settle()
    v.add("/fill.bin", b"", size=(v.free - 2) * v.size)
    v.settle()
    run(img, LIST + f"wait:900,expect:text=The card is full$,shot:{D / 'a'},play,wait:900,expect:screen=12,expect:text=Delete some first$,down,wait:200," + DELETE + "wait:900," + EMPTY + f"expect:text=Less than 1 min free$,shot:{D / 'b'},"
             + BEGIN + "wait:3000," + SAVED + "expect:text=Memo 1$,m,wait:900,play,wait:60000,expect:screen=4,power,wait:300,back,wait:300,expect:text=Card full$,expect:text=Memo 2 is saved$,back,wait:900,expect:screen=12,"
             "expect:text=Memo 2$,expect:text=Memo 1$,m,wait:300,expect:text=The card is full$")
    assert lit("a", "b") == [False, True], lit("a", "b")
    secs = {n: (size - HEAD) / RATE / 2 for n, (size, _) in held(img).items()}
    assert 2.5 < secs["/REC/MEMO0001.WAV"] < 4 and 45 < secs["/REC/MEMO0002.WAV"] < 48, secs
    in_order(img)


def says_it_is_full(own, says):
    """a FAT32 storage has a number for what is free. It was full, a computer has deleted songs since then, and was not told to let go of it: nobody believes that"""
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 50)], mb=400, own=own)
    v = fat.Volume(fat.Sparse(img))
    v.put(v.ss + 488, struct.pack("<I", says))
    v.strict = False
    there = room(img, own)
    run(None if own else img, LIST + f"wait:3000,expect:text={there}$,{BEGIN}wait:20000,{SAVED}expect:text=Memo 2$,expect:text=0:20$", **({"own": img} if own else {}))
    assert 19 < (held(img)["/REC/MEMO0002.WAV"][0] - HEAD) / RATE / 2 < 21
    in_order(img)  # the right number is there, too


def says_too_little():
    """..and with a number that seems to be possible it does not end there"""
    img = storage("a.img", mb=400)
    v = fat.Volume(fat.Sparse(img))
    v.put(v.ss + 488, struct.pack("<I", (33 << 20) // v.size))
    run(img, LIST + f"wait:900,expect:text=12 min free$,{BEGIN}wait:1000000,m,wait:300,{SAVED}expect:text=Memo 1$")
    assert 999 < (held(img)["/REC/MEMO0001.WAV"][0] - HEAD) / RATE / 2 < 1002
    in_order(img)


def brimful(kind):
    """not even a folder for recordings has room: it is full, and nothing is wrong with the card"""
    img = storage("a.img", mb=60, kind=kind)
    v = fat.Volume(fat.Sparse(img))
    v.settle()
    v.check()
    v.add("/fill.bin", b"", size=(v.free - 1) * v.size)
    v.check()
    if v.free:
        v.add("/rest.bin", b"", size=v.free * v.size)
    v.settle()
    for says in ((0xFFFFFFFF, 0) if kind == "fat32" else (0,)):
        if kind == "fat32":
            v.put(v.ss + 488, struct.pack("<I", says))
        run(img, LIST + "wait:3000,expect:text=The card is full$,play,wait:900,expect:screen=12,expect:text=Delete some first$")
        run(img, LIST.replace("wait:900,expect:screen=12,", "") + "play,wait:3000,expect:notext=Can't,expect:notext=Try another card," + ("expect:text=Card full$" if kind == "fat32" else "expect:text=The card is full$"))  # before it has been counted
        in_order(img)


def thousands(n, own):
    """the newest 1300 are there, quickly, and a song goes on meanwhile"""
    r = random.Random(SEED + n)
    files = [Rec(f"MEMO{i:04}.WAV", f"{2026 + i // 5000}-{1 + i // 200 % 12:02}-{1 + i // 10 % 28:02} {i % 24:02}:{i % 60:02}", 1 + i % 3, bare=True) for i in range(1, n + 1)]
    r.shuffle(files)
    img = storage("a.img", files, own=own, others=[("/Music/1.mp3", song(1, 60))])
    want = [f.title() for f in expected(files, [places(img)] * 2)]
    m = min(n, 1300 if n <= 1300 else n)
    where = {"own": img, "writable": False} if own else {}
    first = f"wait:3500,play,wait:300,play,wait:300,play,wait:2000,expect:screen=100,back,wait:300,back,wait:300,back,wait:300,down,wait:120,down,wait:120,{RECORDER}"
    out = run(None if own else img, first + "wait:4000,expect:screen=12," + "".join(f"expect:text={t}$," for t in want[:3]) + "down*7,texts,ladder:400,wait:45000,ladder:837,wait:500,m,wait:300,down,wait:900,texts," + ("expect:text=Older ones," if n > 1300 else "expect:notext=Older ones,") + "down,wait:300," + AT_DISC + f"expect:text={want[0]}$,expect:speaker,gaps:0", **where)
    assert want[6] in said(out)[0], said(out)[0]
    if n <= 1300:
        assert want[-1] in said(out)[1], said(out)[1]
    else:  # the newest part of them
        assert {t for t in said(out)[1] if t.startswith("Memo ")} <= set(want[600:1300]), said(out)[1]
    return f"{m} of {n}"


def spoiled_recordings(seed):
    """damaged ones: whatever they say about themselves, they are only names in the list, play or do not, and can be deleted"""
    r = random.Random(SEED * 1000 + seed)
    files = []
    for n in range(1, 401):
        coded = n % 4 == 1
        b = bytearray(mp3(r.random() * .1, r.choice((48, 96)), False, r.random() < .5) if coded else wav(r.random() * .1, r.choice((1, 2)), r.choice((44, 4096, HEAD)), r.random() < .5))
        for _ in range(r.randint(1, 6)):
            k = r.randrange(min(len(b), 60)) if not coded or r.random() < .3 else HEAD - 288 + r.randrange(60)
            b[k:k + 4] = r.choice((r.randbytes(4), b"\0\0\0\0", b"\xff\xff\xff\xff", struct.pack("<I", 0x7FFFFFFF), struct.pack("<I", r.randrange(1 << 17)), b"JUNK", b"data", b"Info", b"\xff\xf3\xa4\xc4", b""))
        files.append(Rec((f"MEMO{n:04}." if n % 3 else f"Radio {n}.") + ("mp3" if coded else "WAV"), "2026-12-28 09:05", data=bytes(b[:r.choice((None, None, None, r.randrange(1, 60)))])))
    img = storage("a.img", files)
    run(img, LIST + "down,wait:60," * 400, SECTOR=100)
    run(img, LIST + f"down*{seed + 1}," + "down,wait:60,play,wait:1300,expect:screen=12," * 50, SECTOR=100)
    run(img, LIST + "down,wait:100," + (DELETE + "wait:900,") * 12 + "expect:screen=12")
    in_order(img)


def spoiled_folder(seed):
    """the folder itself is damaged: it may miss some, but it does no harm to the rest"""
    r = random.Random(SEED * 1000 + seed)
    kind = ("fat32", "exfat", "fat16")[seed % 3]
    for _ in range(12):
        img = some(kind, others=[("/Music/1.mp3", song(1))])
        v = fat.Volume(fat.Sparse(img))
        at = [v.at(e.start) + 32 * i for e in v.tree() if e.path == "/REC" for i in range(60)]
        for _ in range(r.randint(1, 12)):
            k = r.choice(at) + r.randrange(32)
            v.put(k, r.choice((r.randbytes(1), r.randbytes(4), b"\xff" * 4, b"\0" * 4, b"\0" * 32, b"\xe5")))
        run(img, LIST + "down*3,wait:600," + "play,wait:900,back,wait:300," + "down*3," + ASK.replace("expect:text=New name$,", "") + "wait:300,down,wait:200,play,wait:1500,m*2,play,wait:900,back,wait:300,back,wait:300,back,wait:300")


# ---------- with all else that goes on ----------

def drawn_in_parts(which):
    """What is drawn piece by piece is what the whole screen drawn at once gives: the light on its way, the question, the time, the level
    and the marks of a recording, its end, and what is told over it"""
    w = "wait:2600,"  # only what is wrong for up to 2.1 seconds is called wrong
    named = [Rec("Ein sehr langer Name einer Aufnahme 1.wav", "2026-12-20 10:00", 5, 2, marks=marks(1)), Rec("MEMO0009.WAV", "", 5)]
    files, steps, more = {
        "one": ([Rec("MEMO0001.WAV", "2026-12-28 09:05", 8)], f"down,{w}m,{w}down,wait:30,m,{w}down,wait:20,down,{w}next,{w}down,wait:30,m,{w}m,{w}play,{w}down,{w}down,{w}back,{w}play,{w}back,{w}", {}),
        "two": (named, f"down,{w}down,{w}down,{w}m,{w}next,{w}down,wait:30,m,{w}m,{w}play,{w}down,wait:30,m,{w}down,{w}back,{w}down,{w}down,{w}next,{w}{w}back,{w}play,{w}back,{w}", {}),
        "more": (None, f"down,{w}" * 5 + f"m,{w}m,{w}m,{w}next,{w}m,{w}play,{w}down,{w}play,{w}volup,{w}volup,wait:200,down,{w}{w}next,wait:200,volup,wait:200,down,{w}{w}", {}),
        "none": ([], f"{w}play,wait:9000,m,wait:400,m,wait:3000,play,wait:4000,play,wait:3000,back,{w}next,{w}m,{w}play,{w}", {"MIC": 2}),
        "dark": ([], "play,wait:70000,expect:dark,voldn,wait:3000,expect:light,back,wait:900,expect:text=Saved$,", {"MIC": 1}),
        "out": ([], f"play,wait:3500,cardout,wait:4000,expect:text=Card removed$,back,{w}cardin,wait:4000,", {"MIC": 2}),
        "unseen": ([Rec(f"MEMO{n:04}.WAV", f"2026-12-{n + 10} 09:05", 9) for n in range(1, 9)],
                   f"down,wait:200,down,{w}play,wait:900,expect:screen=100,next,wait:700,next,wait:700,prev,wait:700,back,{w}expect:screen=12,", {}),
        "headphones": ([], f"play,{w}play,{w}expect:text=Paused$,btaway:1,{w}{w}expect:away=1,btaway:0,until:bt=2,btcall,until:bt=5,{w}{w}expect:light,play,{w}btaway:1,{w}{w}expect:away=1,btaway:0,until:bt=2,btcall,until:bt=5,{w}{w}expect:light,back,wait:900,expect:text=Saved$,{w}", {"BTPAIRED": 1})}[which]
    first = HOME.replace("wait:3500,", "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:200,") + LIST.removeprefix(HOME) if "BTPAIRED" in more else LIST
    out = run(three(marks=marks(4)) if files is None else storage("a.img", files), first + steps, REDRAW=1, **more)
    return re.search(r"\d+ checks", out)[0]


def comes_to_its_end(what):
    """The light that is on its way from the disc to a recording arrives there, whatever takes its time then: the card, when Play opens that one at once, when it has lost its contact
    just as the player looks for it (a song of it is paused), or when it is read slowly for the song that plays. Nor is the line below the disc ever written over the first
    row: the simulator stops when that stays. And that look still comes when the card is pulled out: as soon as ever while nobody presses anything, and after five seconds at
    most while a button is held"""
    shown = lambda name: (D / name).read_bytes()[-128 * 140 * 3:]  # all but the title line  # noqa: E731
    rest, img = f"down,wait:900,shot:{D / 'rest'},m,wait:900,shot:{D / 'disc'},", three()
    plays = HOME.replace("wait:3500,", "wait:3500,play,wait:300,play,wait:300,play,wait:900,expect:screen=100,=PAUSE" + "back,wait:300," * 3 + "expect:screen=0,") + LIST.removeprefix(HOME)
    if what == "opens":
        for late in range(0, 100, 20):  # sooner after VOL than any thumb: that is told after 6 ms, and the light needs 60
            run(img, LIST + rest + f"set:SECTOR=150000,film:{D / 'f'}:400:2,ladder:400:40@0,wait:{10 + late},play,wait:5000,expect:screen=100")
            assert shown("f001.ppm") == shown("rest"), f"it stands still halfway while the recording is opened, {late} ms later"
    elif what == "looks":
        for late in range(0, 1500, 100):
            run(img, plays.replace("=PAUSE", "play,wait:300,expect:quiet,") + rest + f"wait:{late},film:{D / 'f'}:400:2,knock:649,down,wait:2500,expect:screen=12")
            assert shown("f001.ppm") in (shown("rest"), shown("disc")), f"it stands still halfway while the card is looked for, {late} ms later"
    elif what == "slow":
        img = storage("a.img", [Rec(f"MEMO{n:04}.WAV", f"2026-12-{27 + n} 09:05", 6) for n in (1, 2, 3)], others=[("/Music/1.mp3", song(1, 200))])
        for us in 100000, 200000:
            run(img, plays.replace("=PAUSE", "") + f"wait:900,set:SECTOR={us}," + "down,wait:370,m,wait:430," * 12 + "set:SECTOR=,wait:2500,expect:screen=12,expect:playing=1")
    else:
        took = {}
        for hold, most in ("", 1800), ("ladder:400,", 5300):
            for late in range(0, 1500, 300):
                out = run(img, LIST + f"wait:{1500 + late},{hold}wait:900,cardout,state,until:text=Card removed$,state,ladder:837,wait:900")
                begin, end = map(int, re.findall(r"^(\d+) ms: ", out, re.M)[-2:])
                took[hold, late] = end - begin
                assert end - begin <= most, f"it is noticed only after {end - begin} ms, {hold or 'nobody presses anything'}"
        return " ".join(map(str, took.values())) + " ms"


def its_menu():
    """The menu of what plays has a sign where a cover would be: a memo and one from the radio their own, however many bytes the frame that plays just now has. A
    song has it, too, if the menu lies over a program, which has the memory of the covers. Below a short list in Music all recordings have the one of their folder"""
    menu = ON + "m,wait:2600,expect:screen=8,shot:%s,"
    img = storage("b.img", [Rec("Talk.MP3", "2026-12-28 09:05", 30, kbps=(96,) * 50 + (160,) * 50), Rec("WAVE 88.MP3", "2026-12-20 10:00", 30, 2, kbps=(192,) * 50 + (48,) * 50)])
    run(img, LIST + "".join("down,wait:300,play,wait:900," + menu % (D / n) + "back,wait:300,back,wait:300," for n in ("talk", "waves")), REDRAW=1)
    img = storage("a.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 30), Rec("WAVE 88.MP3", "2026-12-20 10:00", 30, 2, kbps=192)], others=[("/Music/1.mp3", song(1))])
    run(img, LIST + "down,wait:300,play,wait:900," + menu % (D / "memo") + "back,wait:300,back,wait:300,down,wait:300,play,wait:900," + menu % (D / "radio"), REDRAW=1)
    files = "down,wait:120,down,wait:120,play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["files"] + "play,wait:900,expect:screen=12,"
    run(img, "wait:3500," + "play,wait:600," * 3 + menu % (D / "song") + "back,wait:300," * 4 + "expect:screen=0," + files + "playflag:900,wait:1500," + menu % (D / "over"), REDRAW=1)
    run(img, f"wait:3500,play,wait:600,next,wait:200,play,wait:900,expect:text=Memo 1$,expect:text=WAVE 88$,shot:{D / 'first'},down,wait:600,shot:{D / 'second'}")
    seen = {}
    for n, left, down in [(n, 0, 0) for n in ("memo", "talk", "radio", "waves", "song", "over")] + [(n, 37, 89) for n in ("first", "second")]:
        pic = (D / n).read_bytes()[-128 * 160 * 3:]
        at = [(x, y, (128 * (y + down) + x + left) * 3) for y in range(2, 48) for x in range(4, 50)]
        seen[n] = {(x, y) for x, y, i in at if pic[i] < 120 and pic[i + 1] > 170}  # the accent, without its glow
    size = {n: len(s) for n, s in seen.items()}
    assert min(size.values()) > 300 and len(seen["song"] ^ seen["over"]) < 20 < len(seen["memo"] ^ seen["radio"]), size
    assert len(seen["memo"] ^ seen["talk"]) < 20 and len(seen["radio"] ^ seen["waves"]) < 20, size
    assert all(len(seen["memo"] ^ seen[n]) < 20 for n in ("first", "second")), size


def nothing_stops_the_music(kind):
    """opening it, walking, marks and the question, with a song that needs much, and a display that takes its time"""
    files = [Rec(f"MEMO{n:04}.WAV", f"2026-12-{1 + n % 28:02} 10:{n % 60:02}", 60 + n, marks=marks(3, 7, 30)) for n in range(1, 300)]
    img = storage("a.img", files, others=[(f"/Music/1.{kind}", hard(kind))])
    run(img, "wait:3500,play,wait:300,play,wait:300,play,wait:3000,expect:screen=100,back,wait:300,back,wait:300,back,wait:300,down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,"
        + "down,wait:300," * 9 + "ladder:400,wait:4000,ladder:837,wait:900,m,wait:300,m,wait:900," + ASK + "wait:500,down,wait:300,m,wait:300,play,wait:500,back,wait:900,play,wait:1500,expect:screen=12,expect:speaker,gaps:0", DRAW=1500, SECTOR=1000)


def alarms():
    """it comes in the midst of the list, of a memo, of the question, and of a new recording. What it has cut short goes on then"""
    at = {"CLOCK": "2026-12-30 06:59:44" + chip("2026-12-30 07:00", 0)}
    rings = "until:rings=1,wait:3000,back,wait:5000,expect:rings=0,"
    img = three(marks=marks(4))
    had = small(img)
    run(img, LIST + "down*3," + rings + "expect:screen=12," + AT_DISC + "expect:text=Memo 3$", **at)
    run(img, LIST + "down*3,play,wait:900," + ON + rings + "wait:900," + ON + "expect:text=Memo 2$,expect:text=3 / 4$,back,wait:300,expect:screen=12,expect:text=Memo 2$,wait:20000," + OFF.rstrip(","), **at)
    run(img, LIST + "down*3," + ASK + "wait:300,expect:text=Are you sure?$,down,wait:300," + rings + "expect:screen=12,expect:notext=Deleted,down*3,expect:text=Memo 2$", **at)
    assert small(img) == had, small(img).keys()
    run(img, LIST + BEGIN + rings + "wait:1500,expect:screen=4,expect:text=Memo 5$,wait:1500," + SAVED + "expect:text=Memo 5$,down,wait:300,expect:text=Memo 4$", **at)
    assert {"MEMO0004.WAV", "MEMO0005.WAV"} < set(small(img)), small(img).keys()
    in_order(img)


def beside_the_radio():
    """while it records there is no second recording, and nothing is deleted. Its own is in the list afterwards."""
    img = three()
    on = "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:300,expect:screen=10,wait:7000,expect:khz=88300,m,wait:150,down,wait:150,play,wait:1200,expect:text=0:01$,"
    out = run(img, on + "back,wait:500,next,wait:200," + RECORDER + f"wait:900,expect:screen=12,expect:text=Radio is recording$,shot:{D / 'a'},play,wait:300,expect:text=Stop it in Radio$,down*2,next,wait:300,expect:text=Radio is recording$,expect:notext=New name,expect:screen=12,wait:3000,"
        f"m*2,ladder:837,wait:2500,forget,down,wait:300,m,wait:600,expect:notext=Radio is recording,texts,shot:{D / 'b'}")
    assert lit("a", "b") == [False, True], lit("a", "b")
    page = said(out)[0]
    assert re.fullmatch(r"0:[01]\d", page[page.index("WAVE 88") - 1]), page  # its length is drawn before its name
    left = small(img)
    assert len(left) == 5 and "WAVE 88.MP3" in left, left.keys()


def the_radio_before():
    """It had to end for a memo, new or old: at Home one press brings it back, and only there it is asked. Not if it was paused"""
    on = "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:300,expect:screen=10,wait:7000,expect:khz=88300,expect:air=3,"
    lists = "back,wait:500,next,wait:200," + RECORDER + "wait:900,expect:screen=12,expect:air=3,"
    memo, new = "down,wait:300,play,wait:900," + ON.replace("speaker", "wired") + "expect:air=0,back,wait:300,wait:9000,", BEGIN + "expect:air=0,wait:1500," + SAVED
    home = "back,wait:300,expect:screen=11,expect:notext=Continue,back,wait:300,expect:screen=0,"
    for steps in memo, new, memo + "m,wait:300," + new, new + "wait:2500," + memo:
        for img in three(), storage("b.img", [Rec("MEMO0001.WAV", "2026-12-28 09:05", 8)]):  # with songs and without any
            run(img, on + lists + steps + home + "expect:text=Continue the radio?$,play,wait:7000,expect:screen=10,expect:air=3,expect:khz=88300," + "back,wait:300,back,wait:300,expect:notext=Continue")
    run(three(), on + "play,wait:900,expect:air=0,back,wait:500,prev,wait:200," + RECORDER + "wait:900,expect:screen=12," + new + home + "expect:notext=Continue")


def any_key(seed):
    """at any time, with cards that go and come, headphones and alarms"""
    r = random.Random(SEED * 1000 + seed)
    files = [Rec(f"MEMO{n:04}.WAV" if n % 4 else f"Radio {n}.WAV", "2026-12-28 09:05" * (n % 5 > 0), r.randint(1, 9), 1 + (n % 4 == 0), marks=marks(1, 3) if n % 3 == 0 else None) for n in range(1, 12)]
    imgs = [storage(n, files[s::2], own=s, others=[("/Music/1.mp3", song(1))]) for s, n in ((0, "a.img"), (1, "own.img"))]
    keys = "6,6,6,6,4,4,4,3,3,1,1,2,5" if seed % 2 else "6,6,4,4,3,1,1,5,7,8,9,10,11,2"
    card = None if seed % 5 == 4 else imgs[0]
    run(card, LIST + "rand:350,wait:3000", own=imgs[1], writable=seed % 3 > 0, SEED=SEED * 1000 + seed, KEYS=keys, REDRAW=1, KEPT=D / "kept", MIC=1, **({"EVENTS": 1, "BTPAIRED": seed % 3} if seed % 4 == 1 else {"CARD": 0} if seed % 4 == 2 else {}))
    for img in imgs:
        in_order(img, but=("free: ", "belong to nothing", "the two tables differ", "clusters instead of", "in use"))


TESTS = [(newest_first, n) for n in range(6)] + [(rows,), (mp3_rows,), (mp3_plays,), (days,), (just_now,), (twelve_hours,), (a_name_that_fits,), (flag_and_number,), (odd_ones,), (plays_and_leads_back,), (its_menu_stays_below, False), (its_menu_stays_below, True), (what_the_buttons_do,), (more_than_an_hour,), (after_switching_off,), (in_the_order_of_the_list,), (the_song_before,), (with_repeat,), (in_headphones,), (beside_another_song,), (asked_and_overtaken, 0), (asked_and_overtaken, 1), (its_menu_goes_with_it, 0), (its_menu_goes_with_it, 1),
                                                 (from_mark_to_mark,), (the_end_under_a_button,), (marks_while_it_is_paused,), (odd_marks,), (marks_of_another,), (marks_while_recording,), (spoiled_marks, 0), (spoiled_marks, 1),
                                                 (only_play_records,), (how_it_is_recorded,), (where_it_could_go,), (pressed_on_the_way, "card"), (pressed_on_the_way, "own"), (each_press_counts, "card"), (each_press_counts, "own"), (the_noise_filter,), (begins_plays_and_goes, "card"), (begins_plays_and_goes, "own"), (begins_plays_and_goes, "both"), (begins_plays_and_goes, "card", SMALL), (begins_plays_and_goes, "both", GOOD | TO_PLAYER), (one_decoder_after_another, 0), (one_decoder_after_another, 1), (its_decoder_cannot_be_read,), (too_short,), (the_new_one_is_highlighted,), (where_it_goes,), (beside_many_signs,), (it_gets_ready,), (it_gets_ready_while_a_drop_sounds,), (light_says_it_records,), (every_number_is_taken,)] + \
    [(deletes, *k) for k in KINDS] + [(deletes_beside_a_song, *k) for k in KINDS] + [(deletes_what_plays,), (chosen_in_haste,), (deletes_from_its_menu,), (keeps,), (where_nothing_can_be_deleted,)] + [(cut_off_at_any_write, k) for k in ("fat16", "fat32", "exfat")] + \
    [(out_and_in,), (another_card,)] + [(bad_contact, n) for n in (3, 5, 7, 11, *range(100, 110))] + [(full,), (says_too_little,)] + [(says_it_is_full, own, says) for own in (0, 1) for says in (0, 100)] + [(brimful, k) for k in ("fat16", "fat32", "exfat")] + [(thousands, 1300, 0), (thousands, 5000, 0), (thousands, 3000, 1)] + \
    [(spoiled_recordings, n) for n in range(5)] + [(spoiled_folder, n) for n in range(6)] + [(drawn_in_parts, k) for k in ("one", "two", "more", "none", "dark", "out", "unseen", "headphones")] + [(comes_to_its_end, k) for k in ("opens", "looks", "slow", "pulled")] + [(nothing_stops_the_music, k) for k in ("mp3", "flac")] + [(its_menu,), (alarms,), (beside_the_radio,), (the_radio_before,)] + [(any_key, n) for n in range(20)]

if __name__ == "__main__":
    every(TESTS)
