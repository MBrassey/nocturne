#!/usr/bin/env python3
"""Ogg Vorbis files as all kinds of programs write them, cut, joined and mixed with others; streams that hold everything the format
allows, though no usual encoder makes it; and what is no Vorbis. (codec_test.py compares the usual ones with ffmpeg.)
ogg_test.py [part of what it says]"""
import array, base64, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path
import edges, id3, oggs
HERE = Path(__file__).resolve().parent
ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
SOUND = "0.4*sin(440*2*PI*t)*(1+0.5*sin(3*t))+0.1*random(0)*lt(mod(t\\,0.5)\\,0.1)|0.4*sin(443*2*PI*t)+0.3*sin(90*t)*random(1)*lt(mod(t\\,0.7)\\,0.05)"
OTHER = "0.3*sin(700*t*(1+t/9))|0.2*random(0)"
subprocess.run(["make", "-s", "-C", HERE, "fuzz"], check=True)
number = count()


def made(secs, how="-c:a libvorbis -q:a 3", hz=44100, sound=SOUND, samples=None):
    """What ffmpeg makes of a sound"""
    return subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc={sound}:d={secs}:s={hz}", *(["-af", f"atrim=end_sample={samples}"] if samples else []), *how.split(), "-f", "ogg", "-"],
                          check=True, capture_output=True).stdout


def play(data, start=None, places=None, name=""):
    """How the player plays it: the samples of both sides as one number each, and what it says"""
    f = D / f"{name}{next(number)}.ogg"
    f.write_bytes(data if isinstance(data, bytes) else b"".join(data))
    env = {**os.environ, "PCM": f"{f}.pcm", "ASAN_OPTIONS": "detect_leaks=0"} | ({"FROM": str(start)} if start else {}) | ({"PLACES": " ".join(map(str, places))} if places else {})
    r = subprocess.run([HERE / "fuzz", "0", "1", f], env=env, capture_output=True, text=True, errors="replace")
    said = r.stdout.splitlines()[0].split(": ", 1)[-1] if not r.returncode and r.stdout else (r.stdout + r.stderr)[-400:]
    sound = array.array("i", Path(f"{f}.pcm").read_bytes() if Path(f"{f}.pcm").exists() else b"")
    for x in (f, Path(f"{f}.pcm")):
        x.unlink(missing_ok=True)
    return sound, said


def begun(sound):
    """A song that is cut to begin in the middle of a wave: the player makes a slope of that step"""
    s = edges.slope(array.array("h", sound.tobytes()))
    return array.array("i", s.tobytes())


def shown(said):
    return int(said.split(" of ")[1].split()[0]) if " of " in said else -1


def layouts():
    """The same packets, laid out in all sorts of ways"""
    want = play(oggs.stream(A))[0]
    for what, pages in {
        "each packet in a page of its own": oggs.stream(A, per_page=1), "the headers, too": oggs.stream(A, headers_apart=True), "pages of 255 bytes": oggs.stream(A, pieces=1), "of 510": oggs.stream(A, pieces=2),
        "as large as they may be": oggs.stream(A, most=65025), "no sign of the end": oggs.stream(A, last=0), "beginning at 6 hours": oggs.stream(A, start=6 * 3600 * 44100), "beginning at 2^33 samples": oggs.stream(A, start=1 << 33),
        "an ID3 tag in front": [id3.tag(3, "TIT2", id3.latin("Not this one")), *oggs.stream(A)], "an ID3v1 tag behind": [*oggs.stream(A), b"TAG" + bytes(125)], "a picture of 300 KB behind": [*oggs.stream(A), id3.ape(300000)],
        "9 KB of something in front": [b"OggS nothing" * 750, *oggs.stream(A)], "zeros behind": [*oggs.stream(A), bytes(70000)],
        "something between the pages": [x for i, p in enumerate(oggs.stream(A)) for x in (p, b"OggO" * (i % 3))],
    }.items():
        a, said = play(pages)
        late = play(pages, start=3)[0] == want[3 * 44100:]
        yield a == want and late and shown(said) == 5, f"{what}: {'the same sound' if a == want else f'{len(a)} of {len(want)} samples'}{'' if late else ', but not from 3 s on'}, {said}"


def ends():
    """The times on the pages cut the sound to the sample"""
    whole = play(oggs.stream(A))[0]
    for start, end in ((1, 0), (100, 7), (1500, 500), (0, 1), (0, 1000), (0, 3000), (30000, 0)):
        a, said = play(oggs.stream(A, most=20000, start=-start, end=end))
        want = begun(whole[start:len(whole) - end])
        yield a == want, f"{start} samples cut at the beginning, {end} at the end: {'to the sample' if a == want else f'{len(a) - len(want):+} samples; {said}'}"


def short():
    """The shortest sounds there are"""
    lengths = (1, 63, 64, 500, 575, 576, 577, 1023, 1024, 1025, 3000)
    got = [len(play(made(1, samples=n))[0]) for n in lengths]
    yield got == list(lengths), f"sounds of {lengths} samples: {got}"
    empty = play(oggs.stream(oggs.Packets(A[:3])))
    yield "refused" in empty[1], f"no sound at all: {empty[1]}"


def joined():
    """Song after song, as in recordings of internet radio"""
    a, b, m = (play(oggs.stream(x))[0] for x in (A, B, M))
    ab, between = oggs.stream(A) + oggs.stream(B, 2), id3.tag(3, "TIT2", id3.latin("Not this one"))
    late = [x for i, x in enumerate(oggs.stream(A)) if i > 4]
    for what, data, want, secs in (
            ("two", ab, a + b, 9), ("mono after stereo", oggs.stream(A) + oggs.stream(M, 2), a + m, 8), ("ten", [x for i in range(10) for x in oggs.stream((A, B)[i % 2], i)], (a + b) * 5, 45),
            ("two, a tag between them", oggs.stream(A) + [between, bytes(5000)] + oggs.stream(B, 2), a + b, 9), ("the second begins at 6 hours", oggs.stream(A) + oggs.stream(B, 2, start=6 * 3600 * 44100), a + b, 9),
            ("another rate after it", oggs.stream(A) + oggs.stream(R, 2), a, 5), ("something else after it", oggs.stream(A) + other(b"OpusHead", 2, 9), a, 5), ("the same number twice", oggs.stream(A) + oggs.stream(B), a + b, 9),
            ("the first from its middle on", late + oggs.stream(B, 2), b, 4)):
        x, said = play(data, name="mixed")  # the length of many is only estimated
        yield x == want and abs(shown(said) - secs) <= (1 if secs < 10 else secs // 9), f"joined: {what}: {'all of it' if x == want else f'{len(x)} of {len(want)} samples'}, {said}"
    many = [x for i in range(40) for x in oggs.stream((A, B)[i % 2], i)]
    whole, wrong = (a + b) * 20, []
    for t in (1, 4, 5, 8, 9, 10, 44, 100, 179):
        x, _ = play(many, start=t, name="mixed")
        if x != begun(whole[t * 44100:]):
            wrong.append(t)
    yield not wrong, f"joined: places in forty songs, {'to the sample' if not wrong else f'wrong at {wrong}'}"


def other(first, serial, n, size=5000):
    """A stream of another kind"""
    return [oggs.page(serial, 0, 0, 2, [len(first)], first)] + [oggs.page(serial, i + 1, i * 1000, 0, [255] * (size // 255) + [size % 255], random.Random(i).randbytes(size)) for i in range(n)]


def beside():
    """Pages of other streams between those with the sound"""
    want, ours = play(oggs.stream(A))[0], oggs.stream(A, 7)
    video, text, second = other(b"\x80theora" + bytes(35), 8, 40), other(b"fishead\0" + bytes(56), 9, 1, 200), oggs.stream(B, 6)
    for what, data in {
        "pictures": mingled(video, ours), "pictures after it": mingled(ours, video), "large pictures": mingled(ours, other(b"\x80theora" + bytes(35), 8, 60, 65000)), "a small one": mingled(text, ours),
        "both": mingled(text, video, ours), "another sound": mingled(ours, second), "a sound of another kind": mingled(other(b"OpusHead" + bytes(11), 3, 50, 300), ours),
    }.items():
        a, said = play(data)
        yield a == want and shown(said) == 5, f"beside {what}: {'the same sound' if a == want else f'{len(a)} of {len(want)} samples'}, {said}"
        x, _ = play(data, start=3)
        yield x == want[3 * 44100:], f"beside {what}, from 3 s on"
    for size in (5862, 5863, 7000, 8300, 70000):  # with nothing behind what is needed of them, but the longer ones find no room
        long = [*A[:3], *(p.ljust(size, b"\0") if i % 5 == 1 else p for i, p in enumerate(A[3:]))]
        for pieces in (13, 26, 255):
            a, said = play(mingled(video, oggs.stream(long, pieces=pieces)))
            good = a == want if size == 5862 else len(want) // 2 < len(a) < len(want) and shown(said) == 5
            yield good, f"beside pictures, packets of {size} bytes on pages of {255 * pieces}: {'the same sound' if a == want else f'{len(a)} of {len(want)} samples'}, {said}"


def mingled(*streams):
    """The first pages of all, then the others by turns"""
    rest = [s[1:] for s in streams]
    most = max(map(len, rest))
    return [s[0] for s in streams] + [x for i in range(most) for s in rest for x in s[i * len(s) // most:(i + 1) * len(s) // most]]


def named():
    """Title and artist, among whatever else is there"""
    picture = b"METADATA_BLOCK_PICTURE=" + base64.b64encode(random.Random(1).randbytes(600000))
    want, title, artist = play(oggs.stream(A))[0], "Straße nach Süden", "Müller"
    many = [f"KEY{i}={'x' * (i % 300)}" for i in range(3000)]
    for what, said, shown_as in (
            ("plain", (f"TITLE={title}", f"ARTIST={artist}"), (title, artist)), ("small letters", (f"artist={artist}", f"Title={title}"), (title, artist)), ("a picture of 800 KB first", (picture, f"title={title}", f"artist={artist}"), (title, artist)),
            ("two pictures", (picture, f"title={title}", picture, f"artist={artist}"), (title, artist)), ("3000 others first", (*many, f"title={title}", f"artist={artist}"), (title, artist)), ("two titles", ("TITLE=One", "TITLE=Two"), ("One", "")),
            ("none", (), ("", "")), ("odd ones", (b"", b"=", b"TITLE", b"XTITLE=no", b"ARTIST=", b"TITLE=\xff\xfe\x80", f"ARTIST={artist}"), None), ("a very long one", ("TITLE=" + "ä" * 5000, f"ARTIST={artist}"), ("ä" * 63, artist))):
        p = oggs.Packets([A[0], oggs.comments(*said), *A[2:]])
        p.kinds = oggs.sizes(A)
        a, told = play(oggs.stream(p))
        good = a == want and (not shown_as or '"%s" by "%s"' % shown_as in told)
        yield good, f"names, {what}: {told.split(' s, ')[-1][:80]}"
        if picture in said:
            reads = int(play(oggs.stream(p), places=[0])[1].split()[0])
            yield reads < 60, f"names, {what}: {reads} reads to begin"


def follow_one_another(x, whole, at):
    """Whether x is made of the sounds that begin at these samples of the whole, a few thousand of each. Else the first that is not there"""
    i = 0
    for t in at:
        want = whole[t:t + 4 * 1152]
        i = next((k for k in range(max(0, i - 9), i + 1) if x[k:k + 1000] == want[:1000]), None)  # by chance the one before may seem to go on for a few more
        if i is None:
            return t
        n = next((k for k, (a, b) in enumerate(zip(x[i:i + len(want)], want)) if a != b), min(len(x) - i, len(want)))
        if n < min(2000, len(want)):
            return t
        i += n
    return None if i == len(x) else at[-1]


def places():
    """Back and forth in long files, hardly larger for quiet parts and much for loud ones: always to the very sample, and soon"""
    r, hz = random.Random(1), 44100
    sound = "0.3*sin(300*t*(1+t/99))*between(t\\,20\\,150)+0.3*random(0)*between(t\\,60\\,90)+0.01*sin(3000*t)"
    a, low = (oggs.packets(made(200, how, sound=sound)) for how in ("-ac 1 -c:a libvorbis -q:a 4", "-ac 1 -c:a libvorbis -flags:a +qscale -global_quality:a -118"))
    for what, data, times in (("4 KB pages", oggs.stream(a), 1), ("a packet in each", oggs.stream(a, per_page=1), 1), ("pages of up to 3 s", oggs.stream(a, most=65025, per_page=120), 1), ("the longest blocks", oggs.stream(low), 1),
                              ("three songs in one", oggs.stream(a) + oggs.stream(a, 2) + oggs.stream(a, 3), 3), ("pictures between them", mingled(other(b"\x80theora", 9, 900), oggs.stream(a)), 1)):
        whole = play(data)[0]
        to = [199 * times, 0, 199, 198, 100, 101, 102, 101, 100, 59, 60, 61, 89, 90, 20] + [r.randrange(200 * times) for _ in range(30)]
        to = [t for was, t in zip([0, *to], to) if t != was]  # where it is already it does not go
        x, told = play(data, places=to)
        wrong = follow_one_another(x, whole, [t * hz for t in [0, *to]])
        reads = int(told.split()[0]) if told.endswith("reads") else 10 ** 9
        yield wrong is None and reads < 40 * len(to), f"{len(to)} places, {what}: {'to the sample' if wrong is None else f'wrong at {wrong / hz} s'}, {reads / len(to):.1f} reads for each"


def cut_off():
    """Only a part of a file: all that is there is heard, and a page that is missing does no harm to the others"""
    data, whole = b"".join(oggs.stream(A)), play(oggs.stream(A))[0]
    short, r = [], random.Random(2)
    for n in [len(data) * k // 16 for k in range(1, 16)]:
        x, said = play(data[:n])
        there = max([ends for _, ends, _, lengths, body in oggs.pages(data[:n]) if len(body) == sum(lengths)], default=0)
        if x != whole[:len(x)] or len(x) < there or there and "played" not in said:
            short.append((n, len(x), there, said))
    yield not short, f"cut off at 15 places: {'everything before is heard' if not short else short[0]}"
    x, said = play(data[len(data) // 3:])
    yield "refused" in said, f"without its beginning: {said}"
    pages, lost = oggs.stream(A), []
    for k in range(8):
        i, n = r.randrange(3, len(pages) - 6), r.randint(1, 3)
        x, said = play(pages[:i] + pages[i + n:], name="mixed")  # shorter than its end says
        gone = sum(1 for a, b in zip(oggs.pages(pages[i - 1]), oggs.pages(pages[i + n - 1])) for _ in range(b[1] - a[1]))
        head = next((j for j, (u, v) in enumerate(zip(x, whole)) if u != v), len(x))
        tail = next((j for j, (u, v) in enumerate(zip(reversed(x), reversed(whole))) if u != v), len(x))
        lost.append(len(whole) - head - tail - gone if shown(said) == 5 else 10 ** 9)
    yield max(lost) <= 2048, f"one to three pages missing, 8 times: {max(lost)} samples more are missing or different at most"


def anything():
    """Streams made by chance, of all that the format allows: must sound as ffmpeg decodes them"""
    def one(seed):
        p = oggs.strange(seed, room=2500)
        f = D / f"any{seed}.ogg"
        f.write_bytes(b"".join(oggs.stream(p)))
        want = array.array("f", subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-f", "f32le", "-"], capture_output=True).stdout)
        x, said = play(f.read_bytes())
        x = array.array("h", x.tobytes())
        if p[0][11] == 1:
            x = x[0::2]
        all_of_it = oggs.times(p)[-1] * p[0][11]
        known = len(want) == all_of_it
        most = max((abs(u - max(-32768, min(32767, v * 32768))) for u, v in zip(x, want)), default=0) if known else 0
        return seed, most, len(x) - all_of_it, known, said
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(one, range(40)))
    known, bad = sum(x[3] for x in found), [x for x in found if x[1] > 1.1 or x[2] or "refused" in x[4]]
    yield not bad and known > 30, f"40 streams made by chance: ffmpeg's decoder can play {known} of them, {len(bad)} sound different {bad[:3] or ''}"


def listed():
    """Books whose values are listed one by one: the same as when they are combinations of a few"""
    bad = []
    for seed in range(12):
        a, b = (play(oggs.stream(oggs.strange(seed, listed=k, entries=81, room=2500)))[0] for k in (False, True))
        if a != b or not a:
            bad.append(seed)
    yield not bad, f"12 streams with listed values: {len(bad)} sound different {bad or ''}"


def refused():
    """What cannot be played is refused at once"""
    six = made(1, "-ac 6 -c:a libvorbis")
    for what, data in {"Opus": other(b"OpusHead\1\2" + bytes(9), 1, 200), "FLAC": other(b"\x7fFLAC\1\0\0\1fLaC" + bytes(38), 1, 200), "Speex": other(b"Speex   1.2" + bytes(69), 1, 200),
                       "pictures only": other(b"\x80theora" + bytes(35), 1, 200, 20000), "six channels": six, "nothing": b"", "four letters": b"OggS", "zeros": bytes(300000),
                       "only a head": oggs.stream(A)[0], "only heads": oggs.stream(A)[:2], "a head of zeros": oggs.page(1, 0, 0, 2, [30], b"\1vorbis" + bytes(23))}.items():
        said = play(data)[1]
        reads = int(play(data, places=[0])[1].split()[0])
        yield "refused" in said and reads < 30, f"refused: {what}: {said}, {reads} reads"


fails = 0
with tempfile.TemporaryDirectory() as d:
    D = Path(d)
    A, B, M, R = (oggs.packets(made(*k)) for k in ((5,), (4, "-c:a libvorbis -q:a 3", 44100, OTHER), (3, "-ac 1 -c:a libvorbis -q:a 1"), (2, "-c:a libvorbis", 48000)))
    parts = [x for x in (layouts, ends, short, joined, beside, named, places, cut_off, anything, listed, refused) if ONLY in x.__name__]
    with ThreadPoolExecutor(4) as pool:
        for lines in pool.map(lambda part: list(part()), parts):
            for good, what in lines:
                fails += not good
                print("ok   " if good else "FAIL ", what, sep="", flush=True)
print(f"ogg test: {'%d FAILED' % fails if fails else 'all passed'}")
sys.exit(fails > 0)
