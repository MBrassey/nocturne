#!/usr/bin/env python3
"""Long recordings go on where they were left. First places.c alone (places_fuzz.c); then the player as a whole: which ones, from
where, what is said, and what is still known after anything that can happen to the file with the places.
places_test.py [part of a name]...   JOBS=4"""
import array
import os
import random
import re
import struct
import subprocess
import device
import fat
from device import D, ENV, HERE, OPTIONS, PART, Player, check, pack, pitch, sh
from device import SPEED as ROW
from edges import one_by_one, without_silence

WAKE = "voldn,volup,wait:200,"
OFF = WAKE + "power,wait:900,play,wait:3000"


def sound(name, secs, f=0, rise=0, hz=8000, **how):
    """silent, or a tone of f Hz that rises by so much every second"""
    p = D.common / f"{'-'.join(map(str, (secs, f, rise, hz, *how.values())))}-{name}".replace("/", "")
    if not p.exists():
        new = p.with_name(f"{os.getpid()}-{p.name}")  # the other checks may want it at the same time
        made = new.with_suffix(".wav") if name.endswith("ape") else new
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc=0.4*sin(2*PI*({f}*t+{rise / 2}*t*t)):d={secs}:s={hz}",
                        *(["-c:a", "pcm_u8"] if name.endswith("wav") else []), *sum((["-" + a.replace("_", ":"), v] for a, v in how.items()), []), made], check=True)
        if made != new:
            pack(made, new, "level=1000").with_suffix(".wav").unlink()
        new.rename(p)
    return p


def song(folders=1, again=0):
    """from Home to the first song in the first folder in the first.. Again, when the second one was the last that played"""
    return "m,wait:200," * again + "play,wait:400," * (folders + 1) + "m,wait:200," * again + "play,wait:600,expect:screen=100,"


def folder(to):
    """from a song in a folder to the one song that is in another"""
    return WAKE + f"back,wait:300,back,wait:300,{to},wait:200,play,wait:400,play,wait:600,expect:screen=100,"


def on_by(secs):
    return "fwd,wait:60," * (secs // 5)


def times(out):
    """what `state` said: the second of the song"""
    return [int(a) for a in re.findall(r"^\d+ ms: .*?(\d+) of \d+ s", out, re.M)]


# ---------- the file ----------

def fnv(b):
    h = 2166136261
    for x in b:
        h = (h ^ x) * 16777619 & 0xffffffff
    return h


def place(name, size, own, secs, part=0, speed=0):
    """as places.c has it"""
    return struct.pack("<II", (fnv(name.encode()) + size * 2 + own) << 4 & 0xffffffff | speed, secs | part << 18)


def table(places):
    b = b"".join(places).ljust(504, b"\0")
    return (b + bytes(4) + struct.pack("<I", fnv(b))) * 2


def read(storage, path):
    if storage.suffix == ".own":  # its sectors are larger than those of a card
        return subprocess.run(["mcopy", "-i", storage, "::" + path, "-"], env=ENV, capture_output=True).stdout
    return subprocess.run([HERE / "sim", storage, "get", path], env=ENV, capture_output=True).stdout


def written(storage):
    """the places in the file, None = no good one"""
    b = read(storage, "/A02OS.PLC")
    for t in b[:512], b[512:1024]:
        if len(t) == 512 and struct.unpack("<I", t[508:])[0] == fnv(t[:504]):
            return [t[i:i + 8] for i in range(0, 504, 8) if t[i:i + 4] != bytes(4)]
    return None


def write(storage, data):
    (D / f"{storage.name}.plc").write_bytes(data)
    device.put(storage, {"/A02OS.PLC": D / f"{storage.name}.plc"})


def secs_of(p):
    return struct.unpack("<I", p[4:])[0] & 0x3ffff


# ---------- places.c alone ----------

for seed in range(1, 4):
    @check(f"against a plain list, {seed}")
    def alone(seed=seed):
        r = subprocess.run([HERE / "places_fuzz", "8", str(seed)], capture_output=True, text=True, env=ENV)
        assert not r.returncode, (r.stdout + r.stderr)[-500:]
        return r.stdout.split(", ", 1)[1].strip()


# ---------- which ones, and from where ----------

SHORT = "short.wav", 100
AWAY = "next,wait:2200,expect:text=2 / 2$,"  # to the other song in the folder; a message about this one has to be gone from the title line..
BACK = WAKE + "back,wait:300,m,wait:200,play,wait:600,expect:screen=100,"  # ..and the first one chosen in the list again


def comes_back(p, secs, folders=1):
    """whether it goes on where it was left: at once, and after a new start"""
    out = p.on(song(folders) + on_by(secs) + "wait:2000,state," + AWAY + BACK + "state," + AWAY + OFF)
    left, again = times(out)
    assert abs(left - secs) < 4 and (again < 2 or 0 <= again - left <= 2) and "POWER OFF" in out, out
    later, = times(p.on(song(folders, 1) + "state,expect:" + (f"text=From {left // 60}:{left // 10 % 6}" if again > 1 else "notext=From")))
    assert abs(later - again) <= 2, (left, again, later)
    return again > 1


@check("which ones")
def which():
    yes, no = [], []
    for path, secs, want in (("A/1.wav", 890, 0), ("A/1.wav", 905, 1), ("Audiobooks/1.wav", 100, 1), ("Talk/My PodCasts 2/1.wav", 100, 1), ("AUDIOBOOK/Part 1/1.wav", 100, 1),
                             ("Meine AUDIO-Books/1.wav", 100, 1), ("Audio/1.wav", 100, 0), ("Audio/Books_1/1.wav", 100, 0), ("The audio_book/1.wav", 100, 1), ("A/1.m4b", 100, 1), ("A/1.M4B", 100, 1), ("A/1.m4a", 100, 0), ("A/Podcast.wav", 100, 1)):
        s = sound(path[-3:].lower().replace("m4b", "m4a").join(["x.", ""]), secs, movflags="+faststart") if path[-3] in "mM" else sound("x.wav", secs)
        folder = path[:path.rindex("/")]
        p = Player("which" + re.sub(r"\W", "", path) + str(secs), own={f"/Music/{path}": s, f"/Music/{folder}/zz.wav": sound(*SHORT)})
        got = comes_back(p, 50, 1 + folder.count("/"))
        assert bool(got) == bool(want), (path, secs, got)
        (yes if got else no).append(path)
    return f"{len(yes)} come back, {len(no)} begin anew"


# the tone rises by 4 Hz every second, and so tells the place
KINDS = {"steady.mp3": {"b_a": "48k"}, "varying.mp3": {"q_a": "0"}, "old.mp2": {"b_a": "48k"}, "voice.flac": {}, "book.m4b": {"b_a": "48k"}, "raw.aac": {"b_a": "48k"}, "free.ogg": {"q_a": "1"}, "old.wma": {"b_a": "48k"}, "small.ape": {}, "plain.wav": {}}
RATE = 22050

for kind, how in KINDS.items():
    @check(f"from the right place, {kind}")
    def right(kind=kind, how=how):
        """the clock tells the truth, also after it was left and opened a dozen times"""
        p = Player("right-" + kind, own={"/Music/Podcast/1" + kind[kind.index("."):]: sound(kind, 300, 400, 4, RATE, **how), "/Music/Podcast/zz.wav": sound(*SHORT, hz=RATE)})
        def on(steps):
            pcm = D / f"right{kind}.pcm"
            at = times(p.forget().on(song() + on_by(120) + "wait:4000," + steps + "state", PCM=str(pcm)))
            heard = array.array("h", pcm.read_bytes()[-RATE:])[::2]  # the last quarter of a second
            pcm.unlink()
            return at, (pitch(heard, RATE) - 400) / 4 - at[-1]

        (_,), before = on("")  # after winding to it: where its data are is not known better than this
        at, after = on(("state," + AWAY + BACK + "wait:1500,") * 12)
        steps = [b - a for a, b in zip(at, at[1:])]
        assert 120 <= at[0] <= 126 and min(steps) >= 1 and max(steps) <= 3 and abs(after - before) < 2, (at, before, after)  # the first frames of an MP3 lack what was before them
        return f"{before:+.1f} s when it was left, {after:+.1f} s at the end"


@check("from the beginning")
def beginning():
    size = sound("x.wav", 905).stat().st_size
    p = Player("beginning", own={"/Music/A/1.wav": sound("x.wav", 905), "/Music/A/zz.wav": sound(*SHORT)})
    # Prev, as always; and from then on that is its place
    a, b, c, d = times(p.on(song() + on_by(60) + "wait:1000," + AWAY + BACK + "state,wait:3000,prev,wait:600,expect:notext=From,state,wait:35000,state," + AWAY + BACK + "expect:text=From 0:3,state"))
    assert a >= 60 and b <= 1 and 34 <= c <= 37 and c <= d <= c + 2, (a, b, c, d)
    # not even half a minute was heard: nothing to remember
    p.forget()
    a, b = times(p.on(song() + "wait:20000,state," + AWAY + BACK + "expect:notext=From,state"))
    assert a >= 20 and b <= 1, (a, b)
    # heard to its end, or almost
    for secs, away in (890, "wait:17000,expect:text=2 / 2$,"), (872, "wait:6000,state," + AWAY):
        write(p.forget().own, table([place("1.wav", size, 1, secs, round(secs / 905 * 16384))]))
        *_, a, b = [0] + times(p.on(song() + f"expect:text=From {secs // 60}:{secs % 60:02}," + away + BACK + "expect:notext=From,state"))
        assert b <= 1, (secs, a, b)
    return "Prev, less than half a minute heard, or all but the last half"


@check("only what is chosen")
def chosen():
    """what follows by itself begins at its beginning; its place is kept until half a minute of it was heard"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    p = Player("chosen", own={"/Music/A/1.wav": zz, "/Music/A/2.wav": x})
    known = table([place("2.wav", x.stat().st_size, 1, 300, 5431)])
    follows = song() + on_by(90) + "expect:text=1 / 2$,wait:13000,expect:text=2 / 2$,expect:notext=From,state,"
    again = "next,wait:900,expect:text=1 / 2$,next,wait:900,"
    for wait, want in (5, "From 5:0"), (40, "From 0:4"):
        write(p.forget().own, known)
        a, b, c = times(p.on(follows + f"wait:{wait * 1000},state," + again + f"expect:text={want},state,wait:1500,expect:text=2 / 2$"))
        assert a <= 8 and wait <= b <= wait + 9 and (300 <= c <= 302 if wait < 30 else b <= c <= b + 2), (wait, a, b, c)
    write(p.forget().own, known)
    a, = times(p.on(song() + "next,wait:900,expect:text=From 5:0,state,wait:1500,expect:text=2 / 2$"))
    assert 300 <= a <= 302, a


@check("wound while it paused")
def paused():
    """the place that is on show then is the one that counts, though nothing was heard of it"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    p = Player("paused", own={"/Music/A/1.wav": x, "/Music/A/2.wav": zz})
    for wound, by in ("fwd,wait:200," * 4, 20), ("rwd,wait:200," * 6, -30):
        a, b = times(p.forget().on(song() + on_by(100) + "wait:1000,play,wait:400,state," + wound + "state," + OFF))
        assert b == a + by, (a, b, by)
        c, = times(p.on("m,wait:200," + song() + f"expect:text=From {b // 60}:{b % 60 // 10},state"))
        assert b <= c <= b + 2, (b, c)


@check("told apart")
def apart():
    """the same name with another size, and the same file in the other storage"""
    same, other = sound("x.wav", 905), sound("x.wav", 950)
    p = Player("apart", card={"/Music/A/1.wav": same}, own={"/Music/B/1.wav": same, "/Music/C/1.wav": other})
    at = times(p.on(song() + on_by(100) + "wait:1000,state," + folder("next") + on_by(200) + "wait:1000,state," + folder("next") + on_by(300) + "wait:1000,state,"
                    + folder("prev") + "state," + folder("prev") + "state," + folder("next,wait:200,next") + "state"))
    a, b, c, *again = at
    assert a >= 100 and b >= 200 and c >= 300 and all(2 <= y - x <= 5 for x, y in zip((b, a, c), again)), at  # it plays on while the other one is looked for
    return " ".join(f"{s} s" for s in (a, b, c))


@check("moved to another folder")
def moved():
    p = Player("moved", own={"/Music/A/A talk.wav": sound("x.wav", 905)})
    a, = times(p.on(song() + on_by(100) + "wait:1000,state," + OFF))
    sh("mmd", "-i", p.own, "::Music/B")
    sh("mmove", "-i", p.own, "::Music/A/A talk.wav", "::Music/B/")
    sh("mdeltree", "-i", p.own, "::Music/A")
    b, = times(p.on("expect:screen=0,expect:text=Choose a song$," + song() + "expect:text=From 1:4,state"))  # Home does not offer it where it was
    assert 0 <= b - a <= 2, (a, b)


@check("with its speed")
def speed():
    """a book is heard faster, the music in between is not"""
    p = Player("speed", own={"/Music/A/1.wav": sound("x.wav", 905), "/Music/B/1.wav": sound(*SHORT)})
    p.on(song() + on_by(60) + OPTIONS + ROW + "play,wait:300," * 2 + "back,wait:500,expect:text=1.5x$,wait:2000," + folder("next") + "expect:notext=x$," + folder("prev") + "expect:text=1.5x$," + folder("next") + OFF)
    p.on("expect:screen=0,m,wait:200,play,wait:400,prev,wait:200,play,wait:400,play,wait:600,expect:text=From 1:,expect:text=1.5x$")


@check("sixty-three of them")
def full():
    size = {k: sound("x.wav", k).stat().st_size for k in (905, 950)}
    others = [place(f"other {i}.mp3", 12345678 + i, i % 2, 100 + i, i) for i in range(62)]
    p = Player("full", own={"/Music/A/1.wav": sound("x.wav", 905), "/Music/B/2.wav": sound("x.wav", 950)})
    write(p.own, table(others + [place("1.wav", size[905], 1, 100, 1810)]))
    assert "POWER OFF" in p.on(song() + "expect:text=From 1:40,wait:3000," + folder("next") + "expect:notext=From," + on_by(50) + "wait:2000," + OFF)
    got = written(p.own)
    mine = [place("2.wav", size[950], 1, 0)[:4], place("1.wav", size[905], 1, 0)[:4]]
    assert [g[:4] for g in got[:2]] == mine and got[2:] == others[:61], [g.hex() for g in got]
    return "the oldest makes room"


# ---------- the file, whatever happens ----------

def names(b):
    return [x[:4] for x in b or []]


@check("where they are kept")
def kept():
    """in the player itself; if that cannot be written, on the card; else for as long as the player is on"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    own, card = {"/Music/A/1.wav": x, "/Music/A/zz.wav": zz}, {"/x/y.wav": zz}
    left = song() + on_by(60) + "wait:1000," + AWAY + BACK + "expect:text=From 1:0," + AWAY + OFF
    known, mine = song(again=1) + "expect:text=From 1:0," + AWAY + OFF, place("1.wav", x.stat().st_size, 1, 0)[:4]
    p = Player("kept", card=card, own=own)
    p.on(left)
    assert names(written(p.own)) == [mine] and written(p.card) is None
    p.on(known)
    q = Player("kept2", card=card, own=own, writes=False)
    q.on(left)
    assert names(written(q.card)) == [mine] and written(q.own) is None
    q.on(known)
    # nowhere: it is said again until the player is switched off, and the last one goes on even then
    r = Player("kept3", own=own, writes=False)
    r.on(left[:-len(AWAY + OFF)] + OFF)
    assert written(r.own) is None
    r.on("expect:text=1$,play,wait:1500,expect:screen=100,expect:text=1:0,expect:text=1 / 2$")
    # a locked card: what it knows counts, and nothing is written, nor said about that
    s = Player("kept4", card=card, own=own, writes=False)
    write(s.card, table([place("1.wav", x.stat().st_size, 1, 100, 5)]))
    was, log = read(s.card, "/A02OS.PLC"), D / "locked.log"
    s.on("readonly:2,cardout,wait:2500,cardin,wait:4000," + song() + "expect:text=From 1:40," + on_by(60) + AWAY + "expect:notext=Can," + BACK + "expect:text=From 2:4," + OFF, WLOG=str(log))
    assert read(s.card, "/A02OS.PLC") == was and not log.exists()


@check("songs that need much of the card")
def much():
    """nothing is written while one plays; so when the power goes away in the fourth, after two that only followed, the third is known"""
    x = device.wav(D / "much.wav", bytes(176400 * 13), 44100)
    p = Player("much", card={f"/Music/A/{i}.wav": x for i in range(1, 6)}, own=None)
    for writes in "1000", "60000":
        secs, = times(p.forget().on(song() + "wait:43500,state,gaps:0", WRITE=writes))
        p.kept.unlink()
        assert 1 <= secs <= 9, secs
        p.on("play,wait:900,expect:text=3 / 5$,gaps:0")


@check("a card that comes later")
def later():
    """what is kept on it goes behind what is known already, and nothing is lost"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    size = x.stat().st_size
    p = Player("later", card={"/Music/C/1.wav": x, "/Music/C/2.wav": zz}, own={"/Music/A/1.wav": x, "/Music/A/zz.wav": zz}, writes=False)
    write(p.card, table([place("1.wav", size, 1, 777, 5), place("1.wav", size, 0, 555, 5), place("9.wav", 9, 0, 99)]))
    card, p.card = p.card, "none"
    out = p.on(song() + on_by(100) + f"wait:1000,state,back,wait:300,back,wait:300,card:{card},wait:3000,expect:text=Card ready," + OFF)
    got, (secs,) = written(card), times(out)
    assert names(got) == [place(n, s, o, 0)[:4] for n, s, o in (("1.wav", size, 1), ("1.wav", size, 0), ("9.wav", 9, 0))], [g.hex() for g in got]
    assert secs <= secs_of(got[0]) <= secs + 8 and [secs_of(g) for g in got[1:]] == [555, 99], (secs, [secs_of(g) for g in got])


@check("a storage that closes")
def closes():
    """something could not be written: the player knows the old places at least, whether it is switched off then, or left alone until it starts anew by itself"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    p = Player("closes", own={"/Music/A/1.wav": x, "/Music/A/zz.wav": zz})
    p.on(song() + on_by(60) + "wait:1000," + AWAY + OFF)
    good, was, log = p.own.read_bytes(), written(p.own), D / "closes.log"
    steps, last = song(again=1) + "expect:text=From 1:0,wait:9000," + AWAY + "wait:11000,", (OFF, "wait:90000,")
    restarts, n, writes = 0, 0, 0
    while n <= writes:  # the first time all of them succeed
        p.own.write_bytes(good)
        p.kept.unlink()
        out = p.on(steps + last[n % 2], BUILTIN_WRITE=str(n), NANDLOG=str(log))
        steps = re.sub("expect:[^,]*,", "", steps)  # it may be about to start again, and says so
        writes = writes if n else log.stat().st_size // 1032
        got = written(p.own)
        restarts += "for the storage, in the dark" in out
        assert names(got) == names(was) and secs_of(was[0]) <= secs_of(got[0]) <= secs_of(was[0]) + 20, (n, got)
        if n % 3 == 1:
            sh("mdel", "-i", p.own, "::A02OS.CFG")
            p.kept.unlink()
            p.on(song() + "expect:text=From 1:")
        n += 1
    assert restarts > 3, (restarts, writes)
    return f"at each of {writes} writes; {restarts} new starts"


def after_each(storage, log, size):
    """the storage as it is after each sector that was written"""
    w = log.read_bytes()
    with open(storage, "r+b") as f:
        for i in range(0, len(w), 516 * size):
            for k in range(i, i + 516 * size, 516):
                f.seek(struct.unpack_from("<I", w, k)[0] * 512)
                f.write(w[k + 4:k + 516])
            f.flush()
            yield i // (516 * size) + 1


for where in "itself", "card", "exfat":
    @check(f"the power goes away at any write, {where}")
    def cut(where=where):
        """the places are the old ones or the new ones, and all else is as it was"""
        x, zz, log = sound("x.wav", 905), sound(*SHORT), D / f"cut-{where}.log"
        songs, kind = {"/Music/A/1.wav": x, "/Music/A/zz.wav": zz}, "own" if where == "itself" else "card"
        p, then = (Player(f"cut-{where}{n}", **{kind: {} if where == "exfat" else songs}) for n in (1, 2))
        if where == "exfat":
            sh("mkfs.exfat", "-c", "4K", p.card)
            sh(HERE / "sim", p.card, "put", x, "/Music/A/1.wav", zz, "/Music/A/zz.wav")
        storage, copy = (getattr(q, kind) for q in (p, then))
        sh("cp", "--sparse=always", storage, copy)
        p.on(song() + on_by(60) + "wait:3000," + AWAY + "wait:21000," + BACK + "wait:11000," + AWAY + "wait:1000," + OFF, **{"NANDLOG" if p.own else "WLOG": str(log)})
        last, seen, n = secs_of(written(storage)[0]), [], 0
        sh("cp", "--sparse=always", copy, storage)
        for n in after_each(storage, log, 2 if p.own else 1):
            now = written(storage)
            assert now or not seen, f"lost after write {n}: {seen}"
            if now and seen[-1:] != [secs_of(now[0])]:
                seen.append(secs_of(now[0]))
                for path, f in songs.items():
                    assert read(storage, path) == f.read_bytes(), (n, path)
                sh("cp", "--sparse=always", storage, copy)
                then.kept.unlink(missing_ok=True)
                then.on("m,wait:200,next,wait:200,state")
        assert seen == sorted(seen) and len(seen) >= 2 and seen[-1] == last, (seen, last)
        return f"{n} writes; the place was at {', '.join(map(str, seen))} s"


@check("a card that fails, is pulled out or exchanged")
def trouble():
    """at each of its transfers while the places are saved: they are not lost, and another card's are not touched"""
    x, zz = sound("x.wav", 905), sound(*SHORT)
    songs, theirs = {"/Music/A/1.wav": x, "/Music/A/zz.wav": zz}, table([place("theirs.mp3", 5, 0, 500)])
    p = Player("trouble", card=songs)
    start = song() + on_by(60) + "wait:3000,"
    for n in range(1, 13):
        p.forget().on(start + f"once:{n}," + AWAY + "wait:11000," + BACK + "expect:text=From 1:0," + AWAY + OFF)
        assert secs_of(written(p.card)[0]) >= 60, n
    for ms in range(0, 60, 12):  # pulled out while they are saved, and put in again
        p.forget().on(start + f"next,wait:{ms + 1},cardout,wait:4000,cardin,wait:3000," + OFF)
        q = written(p.card)
        assert q and secs_of(q[0]) >= 60, (ms, q)
    other = Player("theirs", card={"/Music/B/2.wav": zz})
    for n in range(1, 13, 2):
        write(other.card, theirs)
        out = p.forget().on(start + f"swap:{n}={other.card}," + AWAY.replace("expect:text=2 / 2$,", "") + "wait:6000," + OFF)
        got = written(other.card)
        assert "POWER OFF" in out and place("theirs.mp3", 5, 0, 500) in got, (n, got)


@check("without a gap")
def gaps():
    """they are saved before a song that was chosen, but ten seconds into one that only follows, and every five minutes; when that
    could take long, not before nobody listens"""
    x, zz = sound("x.wav", 905, hz=44100), sound(*SHORT, hz=44100)
    songs, slow = {"/Music/A/1.wav": x, "/Music/A/zz.wav": zz}, {"NANDWRITE": "10000"}
    p = Player("gaps", own=songs)
    for due, last in ("9999", 760), ("400", 460):  # seconds
        p.forget().on(song() + on_by(200) + "wait:650000,expect:speaker,gaps:0", 11000, DUE="2000", DUE_AT=due, **slow)
        secs = secs_of(written(p.own)[0])
        assert last <= secs <= last + 70, (due, secs)
    over_the_end = song() + on_by(700) + "wait:240000,expect:speaker,gaps:0"
    p.forget().on(over_the_end, DUE="2000", DUE_AT="20", **slow)
    assert not written(p.own)
    p.forget().on(over_the_end + ",play,wait:90000", DUE="2000", DUE_AT="20", **slow)
    assert not secs_of(written(p.own)[0])  # heard to its end
    Player("gapscard", card=songs).on(song() + "wait:620000,gaps:0", WRITE="8000", DECODE="4000")
    # nor with the most demanding ones, from the first time on, when the files are made: 20 ms for each page of the flash
    for kind, hz, decode, how in ("wav", 48000, 700, []), ("m4a", 48000, 8100, ["-b:a", "256k"]), ("flac", 96000, 7500, ["-sample_fmt", "s32"]):  # decode: as on the player
        f = D / f"noise.{kind}"
        sh("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"anoisesrc=seed=1:a=0.3:r={hz}:d=45,aformat=channel_layouts=stereo", *how, f)
        Player(f"hard{kind}", own={f"/Music/Podcasts/{i}.{kind}": f for i in range(1, 5)}).on(song() + "wait:170000,gaps:0", DECODE=str(decode), NANDWRITE="5000")
    # and not between two songs either, nor when one begins again, or a part of it that goes on to its end (the last three: the
    # first time nothing was heard before, or a screen is just being drawn)
    p, most = Player("mixes", own={f"/Music/Podcasts/{i}.wav": sound("mix.wav", 45, hz=44100) for i in range(1, 5)}), 0
    for how in "", OPTIONS + "down,wait:200,play,wait:300,play,wait:300,expect:text=One$,back,wait:500,", OPTIONS + PART + "play," + ("wait:9000," + WAKE) * 4 + "until:text=0:44$,m,wait:300,expect:text=Repeat to here$,play,wait:300,":
        silent = [int(ms or 0) for ms in re.findall(r"^(?:silent for (\d+) ms|joined)", p.forget().on(song() + how + "wait:170000,gaps:0", 11000, GAPLOG="1", **slow), re.M)]
        assert len(silent) > 3 and max(silent[-3:]) < 30, (how, silent)
        most = max(most, *silent[-3:])
    return f"in the player itself and on a card; {most} ms between two songs"


CARDS = [(fs, cluster, mb, "wav") for fs, cluster, mb in (("fat16", 512, 31), ("fat16", 32768, 200), ("fat32", 512, 60), ("fat32", 32768, 2200), ("exfat", 512, 60),
         ("exfat", 32768, 200))] + [("fat32", 512, 60, "m4a"), ("exfat", 512, 60, "flac"), ("fat16", 512, 31, "ogg")]

for fs, cluster, mb, kind in CARDS:
    @check(f"onto the card the song comes from, {fs}, {cluster}, {kind}")
    def same_card(fs=fs, cluster=cluster, mb=mb, kind=kind):
        """the song is read on between the sectors that are written, and has to look for its next cluster again and again: what is
        heard, the file, the songs and all the rest of the card are right"""
        name, rnd, songs, want = f"same-{fs}{cluster}{kind}", random.Random(cluster), {}, []
        card, pcm, one = (D / f"{name}.{x}" for x in ("card", "pcm", "one." + kind))
        with open(card, "wb") as f:
            f.truncate(mb << 20)
        sh(*(["mkfs.exfat", "-c", cluster] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", cluster // 512]), card)
        v = fat.Volume(fat.opened(card))
        for folder in "/Music", "/Music/Podcasts":
            v.add(folder)
        for i in range(1, 5):
            made = device.wav(D / f"{name}.wav", rnd.randbytes(44100 * 4 * 32), 44100)
            sh("ffmpeg", "-v", "error", "-y", "-i", made, *(["-b:a", "256k"] if kind == "m4a" else []), one) if kind != "wav" else made.rename(one)
            sh(HERE / "fuzz", 0, 1, one, PCM=str(pcm))  # the same player, but nothing is in its way
            want.append(pcm.read_bytes())
            songs[f"/Music/Podcasts/{i}.{kind}"], v.next_free = one.read_bytes(), 2
            v.add(f"/Music/Podcasts/{i}.{kind}", one.read_bytes(), scattered=4)
        v.settle()
        p = Player(name)
        p.card = card
        out = p.on(song() + "wait:135000,gaps:0,expect:quiet", PCM=str(pcm), DECODE="1000", SECTOR="400", WRITE="3000")
        got = without_silence(pcm.read_bytes())  # the player's first sound comes before the songs
        assert one_by_one(got, *want)[-1] * 4 + len(want[-1]) == len(got)
        writes, known = int(re.search(r"(\d+) card writes", out)[1]), [secs_of(x) for x in written(card)]
        r = subprocess.run([f"fsck.{'exfat' if fs == 'exfat' else 'fat'}", "-n", card], capture_output=True, text=True)
        assert len(known) == 4 and writes >= 8 and not r.returncode, (known, writes, r.stdout)
        assert not fat.Volume(fat.opened(card)).check() and all(read(card, path) == b for path, b in songs.items())
        for f in card, pcm, one:
            f.unlink()
        return f"{writes} sectors"


HOSTILE = (2**18 - 1, 2**14 - 1, 15), (0, 0, 0), (0, 9, 9), (1, 2**14 - 1, 4), (299, 1, 6), (300, 2**13, 5), (2**17, 0, 0), (77, 0, 1), (100, 5461, 3)

for kind, how in KINDS.items():
    @check(f"anything at all in the file, {kind}")
    def hostile(kind=kind, how=how):
        """with a right sum, and for this very song"""
        s, end = sound(kind, 300, 400, 4, RATE, **how), kind[kind.index("."):]
        p = Player("hostile-" + kind, own={"/Music/A/1" + end: s, "/Music/A/zz.wav": sound(*SHORT)})
        for secs, part, fast in HOSTILE:
            write(p.forget().own, table([place("1" + end, s.stat().st_size, 1, secs, part, fast), place("zz.wav", sound(*SHORT).stat().st_size, 1, part, part, fast)]))
            p.on(song() + "wait:2000,expect:speaker,fwd,wait:300,rwd,wait:300,prev,wait:900,next,wait:12000,gaps:0")
            assert written(p.own)


for seed in range(1, 4):
    @check(f"any key at any moment, {seed}")
    def keys(seed=seed):
        """with cards that come and go"""
        def songs(where):
            return {f"/Music/{where} podcasts/{kind}": sound(kind, 300, 400, 4, RATE, **how) for kind, how in KINDS.items()}

        p = Player(f"keys{seed}", own=songs("My") if seed != 2 else {}, card=songs("Other") if seed != 1 else None)
        for again in range(3):
            p.on("rand:700,wait:3000", SEED=str(seed * 10 + again), EVENTS="1", KEYS="3,3,3,3,1,1,2,4,5,6,6,7,8,9,10,11")
        got = written(p.own if seed != 2 else p.card)
        return f"{len(got or [])} places"


if __name__ == "__main__":
    device.run("sim", "fuzz", "places_fuzz")
