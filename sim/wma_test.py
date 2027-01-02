#!/usr/bin/env python3
"""WMA files as no encoder at hand makes them (asf.py), through the player's own decoder with memory checks on: every kind of stream
must sound as ffmpeg decodes it, and the same in whatever way the file is put together; each place must be found exactly, damage
must only be heard where it is, and what cannot be played be refused.   wma_test.py [part of a name]"""
import array, math, os, random, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import asf, edges
HERE = Path(__file__).resolve().parent
ONLY, JOBS = sys.argv[1] if len(sys.argv) > 1 else "", int(os.environ.get("JOBS", 4))
NAMES = ("Ünï — 🎵 Title", "Some Artist")
DATA = "75B22636-668E-11CF-A6D9-00AA0062CE6C"
subprocess.run(["make", "-s", "-C", HERE, "fuzz"], check=True)


def pcm(f, start=None, places=None):
    """What the player makes of it: stereo, 16 bits; and what it says"""
    out = f.with_suffix(".pcm")
    env = {**os.environ, "PCM": str(out), "ASAN_OPTIONS": "detect_leaks=0"} | ({"FROM": str(start)} if start else {}) | ({"PLACES": " ".join(map(str, places))} if places else {})
    r = subprocess.run([HERE / "fuzz", "0", "1", f], env=env, capture_output=True, text=True, errors="replace", cwd=f.parent)
    sound = array.array("h", out.read_bytes() if out.exists() else b"")
    out.unlink(missing_ok=True)
    if r.returncode:
        print(f"     {f.name}: {' | '.join((r.stdout + r.stderr)[:300].split(chr(10)))}", flush=True)  # damaged on purpose, most of the time
    return sound, r.stdout.splitlines()[0].removeprefix(f"{f}: ") if not r.returncode and r.stdout else (r.stdout + r.stderr)[-400:]


def ffmpeg(f, sound, which=0):
    """What ffmpeg does: stereo, unlimited, without what fades in before the first sample"""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-flags2", "+skip_manual", "-i", f, "-map", f"0:a:{which}", "-f", "f32le", "-"], capture_output=True).stdout
    x = array.array("f", raw)[sound.lines * sound.channels:]
    return [32768 * v for v in x] if sound.channels == 2 else [32768 * v for v in x for _ in (0, 1)]


def same(a, b):
    """How many samples are the same from the beginning"""
    k, n = 0, min(len(a), len(b))
    while k < n:
        m = (k + n + 1) // 2
        if a[k:m] == b[k:m]:
            k = m
        else:
            n = m - 1
    return k // 2


def about(sound):
    return f"WMA {sound.version}, {sound.hz} Hz, {'stereo' if sound.channels == 2 else 'mono'}, {sound.rate / 1000:g} kbit/s, {sound.sizes} size{'s' * (sound.sizes > 1)} of blocks" \
        f"{'' if sound.options & 1 else ', loudness as a curve'}{', noise' if sound.noise else ''}{', reservoir' if sound.reservoir else ''}"


def result(good, what): return ("ok   " if good else "FAIL ") + what


def streams(d, f, k):
    """Everything there can be in a stream"""
    sound = asf.Sound(*k)
    f.write_bytes(asf.asf(sound.units(1.6, k[3]), sound, per=1 if sound.reservoir else 1 + k[3] % 5))
    a, said = pcm(f)
    b = edges.slope(ffmpeg(f, sound))
    n = len(b)
    off = [x - max(-32768, min(32767, y)) for x, y in zip(a, b)]
    peak = max(map(abs, b), default=0) * (1 if sound.options & 1 else 50)  # a curve has sharp points, where the last digit counts
    most, rms = max(map(abs, off), default=99), math.sqrt(sum(x * x for x in off) / max(n, 1))
    # with a reservoir ffmpeg leaves out the last frame, a silent one
    good = n and rms < .35 + peak * 2e-7 and most <= 1 + peak * 2e-6 and len(a) - n == 2 * sound.lines * sound.reservoir and not any(a[n:]) and max(a) > 100 and "played" in said
    yield result(good, f"{about(sound)}: off by {rms:.2f} steps, {most:.1f} at most, {len(a) // 2} samples" + ("" if good else f" of {n // 2}; {said}"))


STREAMS = [  # version, rate, channels, bits a second, options: as asf.Sound() takes them
    (1, 8000, 1, 8000, 0), (1, 11025, 1, 10000, 1), (1, 16000, 1, 16000, 0), (1, 16000, 1, 12000, 1), (1, 22050, 2, 32000, 1), (1, 22050, 2, 20000, 0), (1, 32000, 2, 64000, 1),
    (1, 32000, 1, 32000, 0), (1, 44100, 2, 64000, 1), (1, 44100, 2, 128000, 1), (1, 48000, 2, 160000, 0), (1, 44100, 1, 48000, 3), (1, 32000, 2, 40000, 3), (1, 22050, 2, 32000, 2),
    (2, 8000, 1, 5000, 1), (2, 8000, 1, 5600, 0), (2, 8000, 1, 8000, 0), (2, 8000, 2, 12000, 15), (2, 11025, 1, 10000, 0), (2, 11025, 2, 20000, 15), (2, 16000, 1, 16000, 14), (2, 16000, 1, 7000, 1),
    (2, 22050, 1, 20000, 14), (2, 22050, 2, 22000, 15), (2, 22050, 2, 40000, 23), (2, 22050, 2, 20000, 30), (2, 24000, 2, 48000, 31), (2, 32000, 2, 32000, 23), (2, 32000, 1, 20000, 15),
    (2, 32000, 2, 20000, 15), (2, 44100, 2, 32000, 31), (2, 44100, 1, 32000, 15), (2, 44100, 2, 48000, 23), (2, 44100, 2, 64000, 15), (2, 44100, 2, 64000, 5), (2, 44100, 2, 96000, 29), (2, 44100, 2, 96000, 13),
    (2, 44100, 2, 192000, 31), (2, 44100, 2, 48000, 22), (2, 48000, 1, 64000, 6), (2, 48000, 2, 320000, 23), (2, 44100, 2, 320000, 2)]


def files(d, f, k):
    """The same stream in files of all kinds"""
    sound = asf.Sound(*k)
    units, want, other = sound.units(3.03), None, None
    secs, said, unknown = sum(n for _, n in units) * sound.lines // sound.hz, asf.names(*NAMES), asf.obj("86D15240-311D-11D0-A3A4-00A0C90348F6", bytes(170))
    script_parts = (2, [(ms, asf.wide("URL") + asf.wide("http://example.com/" + "x" * (ms % 70))) for ms in range(0, 3000, 170)])
    video_parts = (3, [(ms, random.Random(ms).randbytes(3000 + ms * 7 % 9000)) for ms in range(0, 3000, 66)])
    video, script = asf.stream(3, asf.VIDEO, bytes(51)), asf.stream(2, asf.SCRIPT, b"")
    index = asf.obj("33000890-E5B1-11CF-89F4-00A0C90349CB", bytes(16), struct.pack("<QII", 10 ** 7, 3, 4), bytes(24))
    for what, more in ({
        "": {}, "one piece in each packet": {"single": True}, "packets smaller than the units": {"size": 400}, "large packets": {"size": 16000}, "packets without a mark": {"marked": False},
        "packets that tell their length": {"told": 2, "short": 100}, "long numbers": {"told": 3, "pad": 3, "sequence": 3, "numbers": 3, "lengths": 3}, "short numbers": {"pad": 1, "sequence": 1, "offsets": 2, "lengths": 1},
        "three units in an object": {"per": 3}, "three units in an object, small packets": {"per": 3, "size": 500}, "much about each object": {"about": 60, "size": 1000}, "a number for each packet": {"sequence": 1, "numbers": 2},
        "commands between": {"others": [script_parts], "after": script}, "a video between": {"others": [script_parts, video_parts], "before": video, "after": script, "size": 1400},
        "another sound that is only announced": {"before": asf.stream(9, asf.AUDIO, asf.sort(asf.Sound(2, 44100, 2, 128000, 23)))}, "the sixth stream": {"own": 6, "others": [video_parts], "before": video},
        "described in the extension": {"described": asf.extension(unknown, asf.extended(1, asf.stream(1, asf.AUDIO, asf.sort(sound)), ("German", ""), (b"", bytes(22))))},
        "unknown objects before": {"before": unknown * 3 + asf.extension(unknown)}, "a broadcast": {"broadcast": True}, "an index behind": {"behind": index}, "a broadcast with an index": {"broadcast": True, "behind": index},
        "times without delay": {"late": 0}, "without a lead": {"preroll": 0}, "with a long lead": {"preroll": 12345},
    } if sound.reservoir else {
        "": {}, "several objects behind one head": {"small": True}, "several objects behind one head, one piece in each packet": {"small": True, "single": True, "size": 700}, "five units in an object": {"per": 5},
        "one-byte places": {"offsets": 1, "lengths": 1, "pad": 1}, "mixed units": {"per": 12, "mix": (4, 192, 64)}, "mixed parts of units, one piece in each packet": {"per": 24, "mix": (6, 256, 32), "single": True, "size": 400},
        "mixed units with a video between": {"per": 12, "mix": (4, 192, 64), "others": [video_parts], "before": video, "size": 1200}}).items():
        f.write_bytes(asf.asf(units, sound, said=said, **more))
        a, told = pcm(f)
        b = ffmpeg(f, sound, int("only announced" in what))
        want, other = want or a, other or b
        good = a == want and len(a) == 2 * sound.lines * sum(n for _, n in units) and f'"{NAMES[0]}" by "{NAMES[1]}"' in told and f"of {secs} s" in told
        fine = b[:len(other)] == other[:len(b)] and len(other) - len(b) <= 2 * sound.lines
        yield result(good, f"{sound.align}-byte units{', ' * bool(what)}{what}: " + ("the same sound, names and length" if good else f"{len(a)} of {len(want)} samples; {told}") + ("" if fine else ". ffmpeg does not play all of it"))


def ends(d, f, k):
    """Files whose length does not fall on the end of a frame"""
    sound = asf.Sound(*k)
    units = sound.units(2)
    n = sum(n for _, n in units) * sound.lines
    f.write_bytes(asf.asf(units, sound))
    whole = pcm(f)[0]
    for less in (0, 1, 700, sound.lines, 2 * sound.lines + 5):
        f.write_bytes(asf.asf(units, sound, length=n - less))
        a = pcm(f)[0]
        yield result(a == whole[:2 * (n - less)] and len(whole) == 2 * n, f"{sound.hz} Hz, ends {less} samples before its last frame: {len(a) // 2} of {n - less} samples")


def refused(d, f, k):
    """What cannot be played, and what no file should be like"""
    sound = asf.Sound(*k)
    units, usual = sound.units(1), asf.sort(sound)

    def changed(at, how, v): return {"described": asf.stream(1, asf.AUDIO, usual[:at] + struct.pack(how, v) + usual[at + struct.calcsize(how):])}
    data = asf.asf(units, sound)
    for what, more in {
        "WMA Pro": changed(0, "<H", 0x162), "WMA Lossless": changed(0, "<H", 0x163), "WMA Voice": changed(0, "<H", 10), "MP3 in a WMA file": changed(0, "<H", 0x55),
        **{f"a file in cipher, kind {i + 1}": {"after": asf.obj(c, bytes(90))} for i, c in enumerate(asf.CIPHERS)}, "a stream in cipher": {"described": asf.stream(1, asf.AUDIO, usual, flags=0x8000)},
        "only a video": {"described": asf.stream(3, asf.VIDEO, bytes(51))},
        "no channel": changed(2, "<H", 0), "six channels": changed(2, "<H", 6), "96 kHz": changed(4, "<I", 96000), "0 Hz": changed(4, "<I", 0), "no rate": changed(8, "<I", 0),
        "units of no bytes": changed(12, "<H", 0), "units of three bytes": changed(12, "<H", 3),
        "only a header": data[:data.index(asf.guid(DATA))], "30 bytes": data[:30], "no packet": data[:data.index(b"\x82\0\0")], "zeros in the place of the packets": data[:data.index(b"\x82\0\0")] + bytes(50000),
    }.items():
        f.write_bytes(more if isinstance(more, bytes) else asf.asf(units, sound, **more))
        told = pcm(f)[1]
        yield result("refused" in told, f"{what}: {told.split(',')[0]}")


def named(d, f, k):
    """Who sings: the album's artist only if the file does not say more; and names of all lengths"""
    sound = asf.Sound(*k)
    units, long = sound.units(1), "ÄÖ🎵ü" * 60
    album = asf.more_names(Picture=bytes(3000), AlbumArtist="The Band", Year="1999")
    for what, said, title, artist in (
            ("both", asf.names(*NAMES) + album, *NAMES), ("the other way round", album + asf.names(*NAMES), *NAMES), ("no artist", asf.names("A") + album, "A", "The Band"),
            ("no artist, the other way round", album + asf.names("A"), "A", "The Band"), ("only the list", album, "", "The Band"), ("none", b"", "", ""), ("empty ones", asf.names(), "", ""),
            ("long ones", asf.names(long, long), long, long)):
        f.write_bytes(asf.asf(units, sound, said=said))
        told = pcm(f)[1].split(' s, "')[-1][:-1].split('" by "')
        good = len(told) == 2 and all(a == b[:len(a)] and (a == b or len(a.encode()) > room - 5) for a, b, room in zip(told, (title, artist), (128, 40)))
        yield result(good, f"names, {what}: " + (f"{told[0][:20]!r} by {told[1][:20]!r}, {len(told[0])} and {len(told[1])} characters" if len(told) == 2 else str(told)))


def places(d, f, k):
    """Back and forth in long files: always to the very sample, and soon"""
    what, k, secs, more = k
    sound = asf.Sound(*k)
    if "video" in what:
        more = {"others": [(3, [(ms, random.Random(ms).randbytes(1500 + ms * 7 % 9000)) for ms in range(0, 1000 * secs, 100)])], "before": asf.stream(3, asf.VIDEO, bytes(51))}
    f.write_bytes(asf.asf(sound.units(secs, 3), sound, **more))
    whole, r, roughly = pcm(f)[0], random.Random(1), "roughly" in what
    secs -= 5 * roughly
    to = [secs - 1, 0, secs - 1, secs - 2, 1, 2, 1] + [r.randrange(secs) for _ in range(40)]
    to += [t for a in to[-10:] for t in (a, max(a - 5, 0), max(a - 10, 0))]
    to = [t for was, t in zip([0, *to], to) if t != was]  # where it is already it does not go
    a, told = pcm(f, places=to)
    off, whole_bytes = [], whole.tobytes()  # by how many samples; with rough times the first frame may still fade in
    for i, t in enumerate([0, *to]):
        at, lead = 4 * t * sound.hz, 4 * sound.lines * roughly
        k = whole_bytes.find(a[i * 9216:(i + 1) * 9216].tobytes()[lead:], max(0, at + lead - 6 * sound.hz * roughly), at + 6 * sound.hz * roughly + 18432)
        off.append(abs(k - lead - at) // 4 if k >= 0 else 10 ** 9)
    reads, t = int(told.split()[0]) if told.endswith("reads") else 10 ** 9, to[9]
    good = max(off) <= 1.5 * sound.hz * roughly and len(a) == 9216 * (len(to) + 1) and reads < 40 * len(to) and (roughly or pcm(f, t)[0] == edges.slope(whole[2 * t * sound.hz:]))
    yield result(good, f"{what}: {len(to)} places in {secs} s, off by {max(off)} samples at most, {reads / len(to):.1f} reads for each")


PLACES = [("frames across units, blocks of all sizes", (2, 44100, 2, 64000, 31), 150, {}), ("the same, loudness as a curve", (2, 22050, 2, 32000, 30), 150, {"per": 2}), ("noise", (2, 32000, 2, 32000, 23), 150, {"size": 1500}),
          ("a frame in a unit", (1, 44100, 2, 64000, 1), 150, {}), ("a frame in a unit, five units in an object", (2, 11025, 1, 10000, 0), 300, {"per": 5}), ("small objects behind one head", (2, 8000, 1, 8000, 0), 400, {"small": True}),
          ("a video between", (2, 44100, 2, 48000, 23), 100, {}), ("mixed units", (1, 16000, 1, 16000, 1), 200, {"per": 12, "mix": (4, 192, 64), "size": 900}), ("a broadcast", (2, 44100, 1, 32000, 15), 150, {"broadcast": True}),
          ("times that only say roughly how much has passed", (2, 44100, 2, 64000, 7), 150, {"late": None})]


def damaged(d, f, k):
    """Something in the middle is wrong or missing: only what is near may be different, and the rest must be as it was"""
    r, (k, more) = random.Random(1), k
    sound, size = asf.Sound(*k), 1400
    units = sound.units(20, 2)
    data = asf.asf(units, sound, size=size, **more)
    f.write_bytes(data)
    whole, begin = pcm(f)[0], data.index(b"\x82\0\0")
    lost = {"wrong bytes": [], "bytes left out": [], "bytes put in": [], "packets left out": [], "cut off": []}
    for what, all_of_them in lost.items():
        for _ in range(6):
            at, n = r.randrange(begin + len(data) // 5, len(data) * 3 // 4), r.randrange(1, 30)
            if what == "packets left out":
                at, n = at - (at - begin) % size, r.randrange(1, 4) * size
            new = {"wrong bytes": bytes(b ^ 0x55 for b in data[at:at + n]), "bytes put in": bytes(range(n % 256))}.get(what, b"")
            f.write_bytes(data[:at] + new + (b"" if what == "cut off" else data[at + n * (what != "bytes put in"):]))
            a, told = pcm(f)
            missing = len(whole) // 2 - same(a, whole) - same(a[::-1], whole[::-1])
            if what == "cut off":  # what is there has to be heard
                missing = (at - begin) / (len(data) - begin) * len(whole) / 2 - same(a, whole)
            all_of_them.append(missing / sound.hz if "played" in told else 1e9)
    packet = (size + sound.align * more.get("per", 1)) / (sound.rate / 8)
    good = all(max(v) < (4 if what == "packets left out" else 2) * packet + .5 for what, v in lost.items())
    yield result(good, f"{about(sound)}: " + ", ".join(f"{what} {max(v):.2f} s" for what, v in lost.items()) + f" are missing or different at most, a packet has {packet:.2f} s")
    at, n = data.index(units[0][0][:20]), begin + size  # only the first head is left of the beginning
    f.write_bytes(data[:at] + bytes(n - at) + data[n + 8 * size:])
    a, usual = pcm(f)[0], max(map(abs, whole))
    other = a[:len(a) - 2 * same(a[::-1], whole[::-1])]
    loud = max(map(abs, other), default=0)
    yield result(a and loud < 1.1 * usual and (sound.noise or len(other) < sound.hz), f"{about(sound)}, without a beginning: {len(a) // 2} samples, no sound louder than {loud} of {usual}")


DAMAGED = [((2, 44100, 2, 64000, 31), {}), ((2, 22050, 2, 20000, 15), {"per": 2}), ((1, 32000, 2, 64000, 1), {}), ((2, 16000, 1, 16000, 0), {"per": 4}),
           ((2, 8000, 1, 8000, 0), {"small": True}), ((1, 16000, 1, 16000, 1), {"per": 12, "mix": (4, 192, 64)})]
large, small = (2, 44100, 2, 64000, 23), (2, 16000, 1, 16000, 0)
fails, parts = 0, [(places, PLACES), (damaged, DAMAGED), (streams, STREAMS), (files, [large, small]), (ends, [large, (1, 16000, 1, 16000, 1)]), (refused, [large]), (named, [small])]
with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(JOBS) as pool:
    jobs = [(part, Path(d) / f"{part.__name__}{i}.wma", k) for part, all_of_them in parts for i, k in enumerate(all_of_them) if ONLY in part.__name__]
    for lines in pool.map(lambda j: list(j[0](Path(d), *j[1:])), jobs):
        print(*lines, sep="\n", flush=True)
        fails += sum(x.startswith("FAIL") for x in lines)
print(f"wma test: {'%d FAILED' % fails if fails else 'all passed'}")
sys.exit(fails > 0)
