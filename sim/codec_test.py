#!/usr/bin/env python3
"""Every kind of sound through the player's own decoders: must sound as ffmpeg decodes it, bit for bit where nothing is lost;
show the right length and names; and begin exactly where it is told to, sounding there like the whole song does.
codec_test.py [part of a file name]"""
import array, math, os, random, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ape, edges, id3, mp2, mp4, oggs
HERE = Path(__file__).resolve().parent
ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
SECS = 7
NAMES = ("Ünï — Title", "Some Artist")
TAG = ["-metadata", f"title={NAMES[0]}", "-metadata", f"artist={NAMES[1]}"]
SOUND = "0.4*sin(440*2*PI*t)*(1+0.5*sin(3*t))+0.2*sin(5000*t*(1+t/9))+0.1*random(0)*lt(mod(t\\,0.5)\\,0.1)|0.4*sin(443*2*PI*t)+0.3*sin(90*t)*random(1)*lt(mod(t\\,0.7)\\,0.05)"
LIGHT = "-aac_pns 0"
LOWEST = "-c:a libvorbis -flags:a +qscale -global_quality:a -118"  # quality -1, which -q:a does not know
# file: rate, settings, and how far a sample may be off: 0 = bit for bit, "rms" = rounding only, "noise" = the encoder leaves out
# noise and only says how much there was, so it never is the same. Behind a |: for ape.py, which packs what ffmpeg cannot
FILES = {
    "cd.wav": (44100, "", 0), "mono8.wav": (8000, "-ac 1 -c:a pcm_u8", 0), "bits24.wav": (48000, "-c:a pcm_s24le", 1), "bits32.wav": (96000, "-c:a pcm_s32le", 2.5),
    "float.wav": (44100, "-c:a pcm_f32le", .51),
    "cd.flac": (44100, "-sample_fmt s16", 0), "best.flac": (44100, "-sample_fmt s16 -compression_level 12", 0), "fast.flac": (32000, "-sample_fmt s16 -compression_level 0", 0), "mono.flac": (22050, "-sample_fmt s16 -ac 1", 0),
    "left.flac": (44100, "-sample_fmt s16 -ch_mode left_side", 0), "right.flac": (44100, "-sample_fmt s16 -ch_mode right_side", 0), "middle.flac": (48000, "-sample_fmt s16 -ch_mode mid_side", 0),
    "order.flac": (44100, "-sample_fmt s16 -lpc_type cholesky -min_prediction_order 20 -max_prediction_order 32 -strict -2", 0), "small.flac": (44100, "-sample_fmt s16 -frame_size 192", 0),
    "bits24.flac": (96000, "-sample_fmt s32", 1.1), **{f"{m[:3]}24.flac": (48000, f"-sample_fmt s32 -ch_mode {m}", .51) for m in ("left_side", "right_side", "mid_side", "indep")},
    "good.m4a": (44100, f"-b:a 256k {LIGHT}", "rms"), "front.m4a": (48000, f"-b:a 128k {LIGHT} -movflags +faststart", "rms"), "mono.m4a": (22050, f"-ac 1 -b:a 48k {LIGHT}", "rms"),
    "fast.m4a": (96000, f"-b:a 256k {LIGHT}", "rms"), "slow.m4a": (8000, "-b:a 16k", "rms"), "low.m4a": (44100, f"-b:a 48k {LIGHT} -aac_is 1", "rms"),
    "plain.m4a": (32000, f"-b:a 128k {LIGHT} -aac_tns 0 -aac_ms 0 -aac_is 0", "rms"), "noise.m4a": (44100, "-b:a 64k", "noise"),
    "stream.aac": (44100, f"-b:a 160k {LIGHT}", "rms"), "mono.aac": (16000, f"-ac 1 -b:a 32k {LIGHT}", "rms"),
    "good.wma": (44100, "-c:a wmav2 -b:a 128k", "rms"), "best.wma": (48000, "-c:a wmav2 -b:a 320k", "rms"), "mono.wma": (22050, "-ac 1 -c:a wmav2 -b:a 32k", "rms"),
    "old.wma": (44100, "-c:a wmav1 -b:a 96k", "rms"), "slow.wma": (8000, "-ac 1 -c:a wmav1 -b:a 24k", "rms"),
    "good.mp3": (44100, "-b:a 256k", "mp3"), "low.mp3": (22050, "-ac 1 -b:a 40k", "mp3"),
    "radio.mp2": (48000, "-c:a mp2 -b:a 256k", "rms"), "good.mp2": (44100, "-c:a mp2 -b:a 128k", "rms"), "mono.mp2": (32000, "-ac 1 -c:a mp2 -b:a 48k", "rms"), "low.mp2": (22050, "-c:a mp2 -b:a 64k", "rms"),
    "video.mp4": (48000, f"-b:a 128k {LIGHT} -c:v mpeg4 -shortest", "rms"),
    "good.ogg": (44100, "-c:a libvorbis -q:a 5", "rms"), "best.ogg": (48000, "-c:a libvorbis -q:a 10", "rms"), "low.ogg": (44100, LOWEST, "rms"), "lowmono.ogg": (48000, f"-ac 1 {LOWEST}", "rms"),
    "mono.oga": (22050, "-ac 1 -c:a libvorbis -q:a 2", "rms"), "slow.ogg": (8000, "-c:a libvorbis -q:a 0", "rms"), "steady.ogg": (44100, "-c:a libvorbis -b:a 128k -minrate 128k -maxrate 128k", "rms"),
    "fast.ogg": (96000, "-af aresample=44100:filter_size=128,aresample=96000:filter_size=128 -c:a libvorbis -q:a 4", "rms"), "other.ogg": (32000, "-c:a vorbis -strict -2 -q:a 5", "rms"),
    "fast.ape": (44100, "-c:a pcm_s16le | level=1000", 0), "normal.ape": (44100, "-c:a pcm_s16le | level=2000", 0), "high.ape": (32000, "-c:a pcm_s16le | level=3000", 0),
    "extra.ape": (24000, "-c:a pcm_s16le | level=4000", 0), "mono.ape": (32000, "-ac 1 -c:a pcm_s16le | level=3000", 0), "bits8.ape": (22050, "-c:a pcm_u8 | level=2000", 0),
    "bits24.ape": (24000, "-c:a pcm_s24le | level=2000", 1), "rate96.ape": (96000, "-c:a pcm_s24le | level=1000", 2.5), "old.ape": (22050, "-c:a pcm_s16le | level=2000 version=3970", 0),
    "older.ape": (22050, "-c:a pcm_s16le | level=3000 version=3930", 0),
}
fails = 0
subprocess.run(["make", "-s", "-C", HERE, "fuzz"], check=True)


def pcm(d, f, start=None, places=None, before=None, **more):
    """What the player makes of it: stereo, 16 bits. The rest is as fuzz.c has it, in small letters"""
    out = d / f"{f.name}.{start}.pcm"
    env = {**os.environ, "PCM": str(out), "ASAN_OPTIONS": "detect_leaks=0"} | ({"FROM": str(start)} if start else {}) | ({"PLACES": " ".join(map(str, places))} if places else {}) | ({"BEFORE": str(before)} if before else {}) | {k.upper(): str(v) for k, v in more.items()}
    r = subprocess.run([HERE / "fuzz", "0", "1", f], env=env, capture_output=True, text=True, errors="replace")
    return array.array("h", out.read_bytes() if out.exists() else b""), r.stdout.splitlines()[0] if not r.returncode and r.stdout else (r.stdout + r.stderr)[-400:]


def halved(x, channels):
    """Above 64 kHz the player halves the rate: eq.c, written down once more"""
    def chain(x, ks):
        for k in ks:
            was = y = 0.0
            out = []
            for v in x:
                y = (v - y) * k + was
                was = v
                out.append(y)
            x = out
        return x
    x = [max(-32768, min(32767, round(v * 32768))) for v in x]
    out = array.array("f", bytes(len(x) // channels // 2 * channels * 4))
    for c in range(channels):
        pairs = zip(chain(x[c::2 * channels], (.22111324, .6510295)), chain(x[c + channels::2 * channels], (.06110633, .43053378, .8766859)))
        out[c::channels] = array.array("f", [(p + q) / 65536 for p, q in pairs])
    return out


def between(f, hz, channels):
    """In Vorbis files it is halved by leaving out the upper half of the spectrum: what is heard lies in the middle of each pair of samples"""
    x = array.array("f", subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-af", f"aresample={2 * hz}:filter_size=256:phase_shift=1:cutoff=0.9995:internal_sample_fmt=fltp", "-f", "f32le", "-"], capture_output=True).stdout)
    return array.array("f", [x[i + c] for i in range(channels, len(x), 4 * channels) for c in range(channels)])


def pack(source, f, how):
    subprocess.run(["nice", sys.executable, HERE / "ape.py", source, f, *how], check=True)


def check(d, name):
    hz, how, off = FILES[name]
    vorbis = name.endswith((".ogg", ".oga"))
    how, _, packed = how.partition("|")
    f = d / name
    source = d / f"{name}.wav" if packed else f
    picture = ["-f", "lavfi", "-i", f"testsrc=d={SECS}:s=64x64"] if name.endswith("mp4") else []
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc={SOUND}:d={SECS}:s={hz}", *picture, *how.split(), *([] if name.endswith((".wav", ".aac")) else TAG), source], check=True)
    if name.endswith(".mp2"):
        f.write_bytes(id3.tag(3, "TIT2", id3.utf16(NAMES[0]), "TPE1", id3.latin(NAMES[1])) + f.read_bytes())
    if packed:
        pack(source, f, packed.split())
        f.write_bytes(f.read_bytes() + ape.names(*NAMES, 3000))
    lines, a = [], None

    def ok(good, what):
        lines.append(("ok   " if good else "FAIL ") + f"{name}: {what}")
    a, said = pcm(d, f)
    channels = 1 if "-ac 1" in how else 2
    raw = subprocess.run(["ffmpeg", "-v", "error", *([] if vorbis else ["-flags2", "+skip_manual"]), *(["-ignore_editlist", "1"] if name.endswith(("m4a", "mp4")) else ["-c:a", "mp2float"] if name.endswith("mp2") else []), "-i", f, "-vn", "-f", "f32le", "-"], capture_output=True).stdout
    b, less = array.array("f", raw), 0
    if name.endswith(".wma"):  # there is one frame more, which only fades in; and the length is written in whole ms
        b, less = b[(512 if hz <= 16000 else 1024 if hz <= 22050 else 2048) * channels:], hz * channels // 1000
    if name.endswith(("m4a", "mp4")):  # the file says how much at both ends is no music: that is left out, to the sample
        b = b[1024 * channels:(1024 + SECS * hz) * channels]
    if hz > 64000:
        b, hz = between(f, hz, channels) if vorbis else halved(b, channels), hz // 2
    b = edges.slope([32768 * y for y in b], channels=channels)
    if channels == 1:
        ok(a[0::2] == a[1::2], "the same on both sides")
        a = a[0::2]
    if off == "mp3":  # compared by minimp3's own tests; here only that it is all there
        ok(abs(len(a) - len(b)) <= 3 * 1152 * channels, f"{len(a) // channels} samples of about {len(b) // channels}")
    else:
        n = min(len(a), len(b))
        d2 = [x - max(-32768, min(32767, y)) for x, y in zip(a, b)]
        if vorbis and FILES[name][0] > 64000:  # before and behind the sound ffmpeg takes it for silence
            d2 = d2[1000:-1000]
        most, rms = max(map(abs, d2), default=99), math.sqrt(sum(x * x for x in d2) / max(n, 1))
        if off == "noise":
            loud = [10 * math.log10(sum(float(x) ** 2 for x in v[:n]) / n + 1e-9) for v in (a, b)]
            good, what = abs(loud[0] - loud[1]) < .1, f"as loud within {abs(loud[0] - loud[1]):.2f} dB"
        elif off == "rms":
            good, what = rms < .35 and most <= (2 if FILES[name][0] > 64000 else 1), f"off by {rms:.2f} steps, {most:.1f} at most"  # halved: rounded twice
        else:
            good, what = most <= off, "bit for bit" if not off and not most else f"off by {most:.1f} steps at most"
        ok(good and 0 <= len(b) - len(a) <= less, f"{what}, {len(a) // channels} of {len(b) // channels} samples")
    ok(f"of {SECS} s" in said or f"of {SECS + 1} s" in said, f"length: {said.split(', ')[2] if said.count(', ') > 2 else said}")
    if not name.endswith((".wav", ".aac")):
        ok(f'"{NAMES[0]}" by "{NAMES[1]}"' in said, "title and artist")
    if off not in ("mp3", "noise") and not name.endswith(".aac"):
        whole, starts, fast = pcm(d, f)[0], [], FILES[name][0] > 64000
        for t in (1, 4):
            part = pcm(d, f, t)[0]
            skip = 0 if vorbis or name.endswith(".wma") else 2 * (2100 if off == "rms" else 1100 if fast else 0)  # AAC: each block needs the one before; halving: its filter too
            want = edges.slope(whole[len(whole) - len(part):])
            at = (len(whole) - len(part)) / 2 / hz
            starts.append(at)
            if vorbis and at != t or not (t - 1.05 <= at <= t + .01 and at > t - (1.05 if hz < 16000 else .3)) or \
                    max(abs(x - y) for x, y in zip(part[skip:], want[skip:])) > (fast and not vorbis):
                break
        else:
            t = 0
        ok(not t, "goes on from 1 s and 4 s: at " + " and ".join(f"{x:.2f}" for x in starts))
    return lines


def tones(d):
    """The equalizer: how much louder each of its settings leaves a low and a high note than one in the middle, in dB"""
    f = d / "notes.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*t*(60*lt(t\\,1)+910*between(t\\,1\\,2)+12000*gt(t\\,2))):d=3:s=44100", "-ac", "2", f], check=True)
    want = {"Off": (0, 0), "Bass": (9, 3), "Rock": (7, 7), "Voice": (-10, -4), "Clear": (0, 6), "Soft": (1, -7), "Pop": (1, 1), "Jazz": (4, 4), "Classical": (3, 3), "Hip hop": (9, 4), "Dance": (9, 9)}
    got = {}
    for t, name in enumerate(want):
        os.environ["TONE"] = str(t)
        a = pcm(d, f)[0][0::2]
        low, mid, high = (10 * math.log10(sum(x * x for x in a[k * 44100 + 9000:(k + 1) * 44100 - 9000]) / 26100 + 1e-9) for k in range(3))
        got[name] = round(low - mid, 1), round(high - mid, 1)
    del os.environ["TONE"]
    good = all(abs(x - y) < 1 for n in want for x, y in zip(want[n], got[n]))
    lines = [("ok   " if good else "FAIL ") + f"equalizer, low and high notes against those in the middle: {got}"]
    f, loud = d / "high.wav", []  # what halving the rate leaves of notes it has to keep, and of those that would come out as others
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.9*sin(2*PI*t*(1000*lt(t\\,1)+20000*between(t\\,1\\,2)+29000*between(t\\,2\\,3)+40000*gt(t\\,3))):d=4:s=96000", f], check=True)
    a = pcm(d, f)[0][0::2]
    for k in range(4):
        loud.append(round(10 * math.log10(sum(x * x for x in a[k * 48000 + 9000:(k + 1) * 48000 - 9000]) / 30000 / (.9 * 32768) ** 2 * 2 + 1e-9), 1))
    return lines + [("ok   " if max(map(abs, loud[:2])) < .1 and max(loud[2:]) < -75 else "FAIL ") + f"halved rate, 1, 20, 29 and 40 kHz: {loud} dB"]


def odd(d):
    """M4A files as other programs write them. All have the same blocks in them, and must sound as the .aac file does."""
    sound = mp4.adts((d / "stream.aac").read_bytes())
    want, (_, rate, channels) = pcm(d, d / "stream.aac")[0], sound
    said, zero = mp4.names(*NAMES), mp4.box("udta", mp4.box("name", b"abc"), bytes(4))
    high, settings = (mp4.high(sound[0]), rate, channels), int(f"{5:05b}{rate:04b}{channels:04b}{rate - 3:04b}{2:05b}" + "0" * 10, 2).to_bytes(4, "big")
    kind = mp4.described(rate, channels)
    for what, k in {
        "as iTunes does it": {}, "the tables behind the sound": {"first": False}, "64-bit sizes and places": {"big": True, "wide": True},
        "places before sizes": {"order": ("stsd", "stts", "stco", "stsc", "stsz")}, "the description last": {"order": ("stts", "stsc", "stsz", "stco", "stsd")},
        "the kind of track last": {"mdia": ("mdhd", "minf", "hdlr")}, "short numbers": {"kinds": [mp4.described(rate, channels, short=True)]},
        "two descriptions": {"kinds": [kind, kind]}, "QuickTime's description": {"kinds": [mp4.described(rate, channels, quicktime=True)]},
        "QuickTime's names": {"said": mp4.names(*NAMES, meta=mp4.box)}, "a zero at the end of a list": {"more": zero},
        "chunks of 1, 7 and 3 blocks": {"chunks": (1, 7, 3), "gap": 100}, "each block far from the next": {"chunks": (1,), "gap": 9000}, "pictures between the chunks": {"chunks": (5,), "gap": 20000},
        "names of the track too": {"after": mp4.box("free", bytes(100)), "more": mp4.names("Something", "else")},
        "HE-AAC, its high tones left out": {"sound": high, "kinds": [mp4.described(rate, channels, settings)]}, "HE-AAC that does not say so": {"sound": high},
        "chapters first": {"before": mp4.other("text")}, "chapters last": {"after": mp4.other("text")}, "pictures first": {"before": mp4.other("vide", zero), "first": False},
    }.items():
        (d / "odd.m4a").write_bytes(mp4.m4a(**{"sound": sound, "said": said, **k}))
        a, told = pcm(d, d / "odd.m4a")
        good = a == want and f'"{NAMES[0]}" by "{NAMES[1]}"' in told and (f"of {SECS} s" in told or f"of {SECS + 1} s" in told)
        yield ("ok   " if good else "FAIL ") + f"M4A, {what}: " + ("the same sound, names and length" if good else f"{len(a)} of {len(want)} samples; {told}")
    subprocess.run(["ffmpeg", "-v", "error", "-i", d / "good.m4a", "-c", "copy", "-movflags", "frag_every_frame", d / "pieces.m4a"], check=True)
    told = pcm(d, d / "pieces.m4a")[1]
    yield ("ok   " if "refused" in told else "FAIL ") + f"M4A in pieces with tables of their own: refused, not cut short{'' if 'refused' in told else '; ' + told}"


def named(d):
    """MP3 files with their names written in all the ways there are"""
    plain = subprocess.run(["ffmpeg", "-v", "error", "-i", d / "good.mp3", "-map_metadata", "-1", "-id3v2_version", "0", "-c", "copy", "-f", "mp3", "-"], check=True, capture_output=True).stdout
    (d / "named.mp3").write_bytes(plain)
    want, (title, artist) = pcm(d, d / "named.mp3")[0], ("Straße nach Süden", "Müller")
    for v, a, b, picture, encodings in ((2, "TT2", "TP1", "PIC", (id3.latin, id3.utf16)), (3, "TIT2", "TPE1", "APIC", (id3.latin, id3.utf16)), (4, "TIT2", "TPE1", "APIC", (id3.latin, id3.utf16, id3.utf16be, id3.utf8))):
        ways = {}
        for e in encodings:
            both = (a, e(title), b, e(artist))
            ways |= {e.__name__: id3.tag(v, *both), f"{e.__name__} with zeros put in": id3.tag(v, *both, zeros=True), f"{e.__name__} behind a cover": id3.tag(v, picture, id3.cover(300000), *both, pad=99)}
        ways |= {"a small cover first, zeros put in": id3.tag(v, picture, id3.cover(900), *both, zeros=True), "forty short frames first": id3.tag(v, *("TXXX"[:len(a)], id3.latin("x" * 300)) * 40, *both),
                 "two tags": id3.tag(v, a, encodings[0](title)) + id3.tag(v, b, encodings[0](artist))}
        if v == 3:
            ways["more about the tag"] = id3.tag(3, *both, more=struct.pack(">IHI", 6, 0, 0))
        if v == 4:
            ways |= {"more about the tag": id3.tag(4, *both, more=b"\0\0\0\x06\x01\0"), "with a footer": id3.tag(4, *both, footer=True), "sizes as in version 3": id3.tag(4, "COMM", b"\0eng\0" + b"x" * 300, *both, plain=True),
                     "sizes twice": id3.tag(4, a, id3.size7(len(title) + 1) + id3.latin(title), b, id3.size7(len(artist) + 1) + id3.latin(artist), bits=1), "two artists": id3.tag(4, a, id3.utf8(title), b, id3.utf8(artist + "\0Meier"))}
        bad = []
        for what, data in ways.items():
            (d / "named.mp3").write_bytes(data + plain)
            x, told = pcm(d, d / "named.mp3")
            if x != want or f'"{title}" by "{artist}"' not in told:
                bad.append(f"{what}: {'the same sound' if x == want else 'another sound'}, {told.split(' s, ')[-1]}")
        yield ("FAIL " if bad else "ok   ") + f"MP3, names in a tag of version 2.{v}, {len(ways)} ways" + "".join(f"; {b}" for b in bad)
    for what, data, said in (("in packed form: none is better than garbage", id3.tag(4, "TIT2", b"\0\0\0\x10x\x9c\xf3H", bits=9), '"" by ""'), ("with an emoji", id3.tag(3, "TIT2", id3.utf16("One 🎵 song")), '"One 🎵 song" by ""')):
        (d / "named.mp3").write_bytes(data + plain)
        x, told = pcm(d, d / "named.mp3")
        yield ("ok   " if x == want and said in told else "FAIL ") + f"MP3, a name {what}: {told.split(' s, ')[-1]}"


def places(d):
    """Back and forth in an M4A file with thousands of runs of chunks: always to the right block, and soon"""
    f = d / "long.aac"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.3*sin(300*t*(1+t/99))+0.1*random(0):d=240:s=44100", "-ac", "1", "-b:a", "48k", *LIGHT.split(), f], check=True)
    sound, whole, r = mp4.adts(f.read_bytes()), pcm(d, f)[0], random.Random(1)
    for what, k in {"chunks of 1, 2, 2, 1 and 2 blocks": {"chunks": (1, 2, 2, 1, 2), "gap": 300, "first": False}, "of 22": {}, "of 1 and 400": {"chunks": (1, 400)}, "all in one": {"chunks": (99999,)}}.items():
        (d / "long.m4a").write_bytes(mp4.m4a(sound, **k))
        to = [239, 0, 239, 238, 100, 101, 102, 101, 100] + [r.randrange(240) for _ in range(40)]
        to += [t for a in to[-20:] for t in (a, max(a - 5, 0), max(a - 10, 0))]
        to = [t for was, t in zip([0, *to], to) if t != was]  # where it is already it does not go
        a, told = pcm(d, d / "long.m4a", places=to)
        wrong = []
        for i, t in enumerate([0, *to]):
            at, n = (t * 44100 // 1024 + 1) * 2048, min(3 * 2048, len(whole))  # the first block still fades in
            if a[i * 8192 + 2048:(i + 1) * 8192] != whole[at:at + n]:
                wrong.append(t)
        reads = int(told.split()[0]) if told.endswith("reads") else 10 ** 9
        good = not wrong and len(a) == 8192 * (len(to) + 1) and reads < 25 * len(to)
        yield ("ok   " if good else "FAIL ") + f"M4A, {what}: {len(to)} places in it, {len(wrong)} wrong {wrong[:5] or ''}, {reads / len(to):.1f} reads for each"


def short(d):
    """Songs of a few samples, and those whose last piece has only one: all of them come out, with an equalizer too"""
    f, bad, tries = d / "short.wav", [], 0
    for hz in 44100, 96000:
        for n in 1, 2, 3, 1151, 1152, 1153, 2303, 2304, 2305, 2306, 4609, 6913:
            for channels, kind in ((1, "wav"), (2, "wav"), (2, "flac")):
                x = array.array("h", [i % 300 * 50 for i in range(n * channels)]).tobytes()
                f.write_bytes(b"RIFF" + struct.pack("<I", len(x) + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, hz, hz * channels * 2, channels * 2, 16) + b"data" + struct.pack("<I", len(x)) + x)
                if kind == "flac":
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f, "-frame_size", "1152", d / "short.flac"], check=True)
                for tone in "0", "1":
                    os.environ["TONE"] = tone
                    a, told = pcm(d, d / f"short.{kind}")
                    want, tries = n // (1 + (hz > 64000)), tries + 1
                    if len(a) != 2 * want or ("played" if want else "refused") not in told:
                        bad.append(f"{kind}, {channels} channels, {hz} Hz, tone {tone}: {len(a) // 2} of {want} samples; {told[:60]!r}")
    del os.environ["TONE"]
    yield ("FAIL " if bad else "ok   ") + f"songs of 1 to 6913 samples, {tries} of them" + "".join(f"; {b}" for b in bad[:3])


def flac(size, samples, *blocks, channels=2, bps=16, more=()):
    """A file of blocks: the head of each without its check sum, and its bits. more: what lies before them, without heads"""
    out = b"fLaC\0\0\0\x22" + struct.pack(">HH", size, size) + bytes(6) + (44100 << 44 | channels - 1 << 41 | bps - 1 << 36 | samples).to_bytes(8, "big") + bytes(16)
    out += b"".join(b"\1" + len(m).to_bytes(3, "big") + m for m in more) + b"\x81\0\0\0"
    for head, bits in blocks:
        crc = 0
        for byte in head:
            crc ^= byte
            for _ in range(8):
                crc = crc << 1 ^ (0x107 if crc & 128 else 0)
        out += head + bytes([crc]) + int(bits + "0" * (-len(bits) % 8), 2).to_bytes((len(bits) + 7) // 8, "big") + b"\0\0"  # nobody looks at the last two
    return out


def depths(d):
    """FLAC with 4 to 24 bits and each way to combine the channels, up to the loudest samples: exact, or right to half a step"""
    r, f, bad, tries = random.Random(1), d / "depth.flac", [], 0
    for bps, size in [(b, 577) for b in range(4, 25)] + [(24, 9216)]:
        low, high = -1 << bps - 1, (1 << bps - 1) - 1
        for modes in ((0, 0), (0, 2)), ((1, 0), (8, 0), (9, 0), (10, 0), (8, 2), (9, 1), (10, 2)):
            sound, blocks = [], []
            for n, (mode, wasted) in enumerate(modes):
                a, b = ([r.choice((r.randint(low, high), r.randint(low, high) // 9, low, high, 0, -1)) >> wasted << wasted for _ in range(size)] for _ in "lr")
                sound += [v for ab in zip(a, b) for v in ab] if mode else a
                side = [x - y for x, y in zip(a, b)]
                parts = {0: [a], 1: [a, b], 8: [a, side], 9: [side, b], 10: [[x + y >> 1 for x, y in zip(a, b)], side]}[mode]
                bits = ""
                for k, values in enumerate(parts):
                    none = wasted if all(v % (1 << wasted) == 0 for v in values) else 0
                    wide = bps + (mode in (8, 10) and k == 1 or mode == 9 and k == 0) - none
                    bits += "0000001" + (f"1{1:0{none}b}" if none else "0") + "".join(f"{v >> none & (1 << wide) - 1:0{wide}b}" for v in values)
                blocks.append((bytes([0xff, 0xf8, 0x79, mode << 4, n, size - 1 >> 8, size - 1 & 255]), bits))
            channels = 2 if modes[0][0] else 1
            f.write_bytes(flac(size, len(sound) // channels, *blocks, channels=channels, bps=bps))
            a, told = pcm(d, f)
            a, scale, tries = a if channels == 2 else a[::2], 2.0 ** (16 - bps), tries + 1
            most = max((abs(x - min(32767, y * scale)) for x, y in zip(a, sound)), default=9)
            if len(a) != len(sound) or most > (.5 if bps > 16 else 0):
                bad.append(f"{bps} bits, {channels} channels, blocks of {size}: off by {most:.2f}, {len(a)} of {len(sound)}; {told[:80]!r}")
    yield ("FAIL " if bad else "ok   ") + f"FLAC with 4 to 24 bits, {tries} files" + "".join(f"; {b}" for b in bad[:9])


def left(d):
    """Of a loud song that was left in its middle nothing is heard in the next one, and nothing of a loud place where it is wound to"""
    bad, kinds = [], {"wav": "", "flac": "-sample_fmt s16", "mp3": "-b:a 192k", "mp2": "-b:a 192k", "aac": "-b:a 128k", "m4a": "-b:a 128k", "wma": "-c:a wmav2 -b:a 128k", "ogg": "-c:a libvorbis", "ape": None}
    for kind, how in kinds.items():
        for name, sound in ("loud", "0.9*cos(6000*t)"), ("still", "0.9*cos(6000*t)*gt(t\\,1)"):
            f = d / f"{name}.{kind}"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc={sound}:d=3:s=44100", "-ac", "2", *(how or "").split(), f if how is not None else f"{f}.wav"], check=True)
            if how is None:
                pack(f"{f}.wav", f, ["level=2000"])
        a = pcm(d, d / f"still.{kind}", places=[2, 0], before=d / f"loud.{kind}")[0]  # four pieces of silence, four loud ones, and four of silence
        loud = [i // 2 for i, x in enumerate(a) if x]
        if max(a, default=0) < 20000 or min(loud[0], len(a) // 2 - 1 - loud[-1]) < 3 * 882:  # the shortest piece; some of the first one may be left out
            bad.append(f"{kind}: {loud[:1]} to {loud[-1:]} of {len(a) // 2} are not silent")
    yield ("FAIL " if bad else "ok   ") + f"silence after a loud song and after a loud place, {len(kinds)} kinds" + "".join(f"; {b}" for b in bad)
    # one channel, one band in use, a pulse in it, and all of that 0
    block = "000 0000 10010110 0 00 0 000001 0 0001 00001 0 1 00 000000 00000 0000 0 0 0 111".replace(" ", "").ljust(64, "0")
    (d / "pulse.aac").write_bytes((b"\xff\xf1\x50\x40\x01\xff\xfc" + int(block, 2).to_bytes(8, "big")) * 200)
    a, told = pcm(d, d / "pulse.aac")
    yield ("ok   " if len(a) == 200 * 2048 and not any(a) else "FAIL ") + f"AAC with pulses of height 0 where there is nothing: up to {max(map(abs, a), default=0)} in {len(a) // 2} samples"


def behind(d):
    """MP3 files with more behind the last frame: it must be heard all the same"""
    plain, tag = (d / "good.mp3").read_bytes(), b"TAG" + bytes(125)
    want = pcm(d, d / "good.mp3")[0]
    for what, more in {"ID3v1": tag, "APE": id3.ape(1), "APE without a header": id3.ape(1, False), "Lyrics3": b"LYRICSBEGININD0000200LYR00020[00:01]Hello world000047LYRICS200" + tag,
                       "a cover of 30 KB": id3.ape(30000), "a cover larger than the song, and ID3v1": id3.ape(900000) + tag, "ID3v1 before APE": tag + id3.ape(5000), "two bytes": b"\xff\0"}.items():
        (d / "behind.mp3").write_bytes(plain + more)
        a, told = pcm(d, d / "behind.mp3")
        # The encoder works in whole frames and is late by 576 samples, the decoder by 529. What it has added at the end is only left out if that is sure to be the last frame
        added = -(len(want) // 2 + 576 + 529) % 1152 if what in ("Lyrics3", "two bytes") else 0
        good = a[:len(want)] == want and len(a) == len(want) + 2 * added and (f"of {SECS} s" in told or f"of {SECS + 1} s" in told)
        yield ("ok   " if good else "FAIL ") + f"MP3 with {what} behind it: {(len(a) - len(want)) // 2:+} samples{'' if good else '; ' + told}"
    (d / "mixed.mp3").write_bytes(plain * 2)
    a = pcm(d, d / "mixed.mp3")[0]  # what its first frame says is not about all of it: so nothing is left out
    yield ("ok   " if a[2 * (576 + 529):][:len(want)] == want and len(a) >= 2 * len(want) else "FAIL ") + f"MP3 twice in one file: {(len(a) - 2 * len(want)) // 2:+} samples"


def damaged(d):
    """Some bytes in the middle are wrong: only what is in them may be missing, and the rest must be as it was"""
    for name, blocks in {"cd.flac": 2, "bits24.flac": 2, "good.mp3": 3, "stream.aac": 3, "good.m4a": 30, "good.wma": 7, "good.ogg": 50, "normal.ape": 1, "good.mp2": 3}.items():  # a page of Vorbis is a second
        whole = pcm(d, d / name)[0]
        data = (d / name).read_bytes()
        wholes = [whole]
        if FILES[name][0] > 64000:  # when an odd number of samples is missing, the other half of the rest is heard
            subprocess.run(["ffmpeg", "-v", "error", "-i", d / name, "-af", "atrim=start_sample=1", "-sample_fmt", "s32", d / "other.flac"], check=True)
            wholes.append(pcm(d, d / "other.flac")[0])
        lost = []
        for k in range(8):
            at = len(data) * (30 + 5 * k) // 100
            f = d / f"damaged{Path(name).suffix}"
            f.write_bytes(data[:at] + bytes(b ^ 0x55 for b in data[at:at + 5 * k + 1]) + data[at + 5 * k + 1:])
            a, told = pcm(d, f)
            n = min(len(a), len(whole))
            head = next((i for i in range(n) if a[i] != whole[i]), n)
            tail = max(next((i for i in range(min(n, len(w))) if a[-1 - i] != w[-1 - i]), n) for w in wholes)
            lost.append((len(whole) - head - tail) // 2 if "played" in told else 10 ** 9)
        most = blocks * {".flac": 4608 * (2 if "24" in name else 1), ".mp3": 1152, ".mp2": 1152, ".wma": 2048, ".ape": 73728}.get(Path(name).suffix, 1024)
        yield ("ok   " if max(lost) <= most else "FAIL ") + f"{name}, damaged at 8 places: {max(lost)} samples are missing or different at most"
    for kind, how in {"mp2": "", "mp3": "-write_xing 0 -id3v2_version 0"}.items():  # a deep note; some frames have no header, some say there is more in them than there is
        f, n, places = d / f"gaps.{kind}", 192, range(20, 200, 20)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.8*sin(1343*t):d=5:s=48000", "-ac", "1", "-b:a", "64k", *how.split(), f], check=True)
        data = bytearray(f.read_bytes())
        for k in places:
            data[k * n:(k + 1) * n] = bytes(n) if k % 40 else data[k * n:k * n + 4] + b"\xff" * (n - 4)
        f.write_bytes(data)
        a = pcm(d, f)[0][0::2]
        step, lost = max(abs(x - y) for x, y in zip(a[5000:-5000], a[5001:])), len(data) // n - len(a) / 1152
        yield ("ok   " if step < 3000 and len(places) <= lost < 6 * len(places) else "FAIL ") + f"{kind.upper()}, {len(places)} damaged frames are left out without a click: steps of {step} at most, {lost:.1f} frames are missing"
        f, r = d / f"torn.{kind}", random.Random(1)  # a quiet note; behind the header of some frames 20 bytes are missing, or there are 20 too many: decoded, they are as loud as can be
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.02*sin(1343*t):d=20:s=48000", "-ac", "1", "-b:a", "64k", *how.split(), f], check=True)
        data = bytearray(f.read_bytes())
        for k in reversed(range(20, 800, 20)):
            at = k * n + r.randrange(4, 24)
            data[at:at + (20 if k % 40 else 0)] = b"" if k % 40 else r.randbytes(20)
        f.write_bytes(data)
        a = pcm(d, f)[0]
        lost = 20 * 48000 / 1152 - len(a) / 2 / 1152
        yield ("ok   " if max(map(abs, a)) < 2000 and lost < 6 * 39 else "FAIL ") + f"{kind.upper()}, a quiet note in 39 torn frames: {max(map(abs, a))} at most, {lost:.1f} frames are missing"


def worst(d):
    """Files made to hold the player up, or to lead it astray. fuzz.c fails where a button waits for more than two seconds, and
    on whatever C leaves undefined"""
    def heard(name, data, **more):
        (d / name).write_bytes(data)
        a, told = pcm(d, d / name, **more)
        (d / name).unlink()
        return a, told

    def line(what, good, told): return ("ok   " if good else "FAIL ") + f"{what}: {told.split(': ', 1)[-1][-300:]}"
    odd = {float("nan"): 0, float("inf"): 32767, float("-inf"): -32768, 1e38: 32767, -1e38: -32768, .5: 16384, -.5: -16384, 1.0: 32767, -1.0: -32768, 0.0: 0}
    numbers = struct.pack("<10f", *odd) * 1000
    a, told = heard("odd.wav", b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, 44100, 176400, 4, 32) + b"data" + struct.pack("<I", len(numbers)) + numbers)
    yield line("WAV with numbers that are none, or far too large", a.tolist() == [v for v in odd.values() for _ in (0, 1)] * 1000, told)

    def number(v):  # in 1 to 7 bytes, as UTF-8 would go on
        n = next(n for n in range(1, 8) if v < 1 << (7 if n == 1 else 5 * n + 1))
        return bytes([v]) if n == 1 else bytes([0xff00 >> n & 255 | v >> 6 * (n - 1)]) + bytes(0x80 | v >> 6 * i & 63 for i in range(n - 2, -1, -1))

    def block(at, second): return b"\xff\xf9\x70\x80" + number(at) + struct.pack(">H", 575), "00000010" + f"{0x1234:016b}" * 576 + second
    same, none = "00000000" + f"{0:017b}", "00000011" + f"{1:016b}" + "01" * 288  # the difference between the channels: 0, or 16 of its 17 bits do not count
    for what, name, data in (("that says no bit of a channel counts", "shift.flac", flac(576, 5760, *[block(576 * i, none if i == 5 else same) for i in range(10)])),
                             ("without a length, with a time of nearly 2^32 samples", "mixed.flac", flac(576, 0, *[block(576 * i if i < 5 else 2 ** 32 - 576 * (10 - i), same) for i in range(10)])),
                             ("with 90 blocks of nothing before the sound", "before.flac", flac(576, 5760, *[block(576 * i, same) for i in range(10)], more=[bytes(5000)] * 90)),
                             ("with 990 of them", "refused.flac", flac(576, 5760, *[block(576 * i, same) for i in range(10)], more=[bytes(5000)] * 990))):
        a, told = heard(name, data, step=1000)
        yield line(f"FLAC {what}", "refused" in told if "refused" in name else "played" in told and len(a) >= 9 * 1152 and a == edges.slope(array.array("h", [0x1234]) * len(a)), told)

    data = (d / "good.ogg").read_bytes()
    first, _, *rest = oggs.packets(data)
    whole, told = heard("mixed.ogg", b"".join(oggs.stream([first, b"\3vorbis" + bytes(8) + b"\1", *rest])))
    a, told = heard("comments.ogg", b"".join(oggs.stream([first, b"\3vorbis" + struct.pack("<II", 0, 0xffffffff) + bytes(3000000) + b"\1", *rest])))
    yield line("Ogg with 750,000 empty comments", "played" in told and a == whole, told)
    a, told = heard("mixed.ogg", data[:len(data) // 2] + bytes(60 << 20), step=1000)
    third = len(whole) // 3
    yield line("Ogg, half of it and 60 MB of zeros", "played" in told and a[:third] == whole[:third], told)
    many = b"".join(x for i in range(40) for x in oggs.stream([first, _, *rest[:60]], i + 1)) + bytes(250000)
    a, told = heard("mixed.ogg", many)
    at = len(a) // 88200 - 1
    b, reads = heard("mixed.ogg", many, places=[0, at], step=1000)  # on to the last but one. Each song on the way has to be opened, and meanwhile the buttons are asked
    there = b[len(b) // 3 * 2:]
    yield line("Ogg with 40 songs, one after the other, and something else behind them", "played" in told and "reads" in reads and at > 9 and len(there) > 1000 and there == a[at * 88200:][:len(there)], f"{told}, second {at}: {reads}")

    sound = mp4.adts((d / "stream.aac").read_bytes())
    plain, u32 = mp4.m4a(sound), mp4.u32
    whole = heard("plain.m4a", plain)[0]
    a, told = heard("boxes.m4a", (u32(5000) + b"free" + bytes(4992)) * 4900 + plain)
    yield line("M4A behind 4900 empty boxes", "refused" in told, told)
    at = plain.index(b"mdat")
    short = plain[:at - 4] + u32(8 + 20000) + plain[at:at + 4 + 20000] + bytes(60000)
    (a, told), (_, reads) = heard("mixed.m4a", short), heard("mixed.m4a", short, places=[0])
    yield line("M4A that says it has less sound, with zeros behind that", "played" in told and a[:20000] == whole[:20000] and int(reads.split()[0]) < 1500, f"{told}, {reads}")
    at, n = plain.index(b"stsc"), 1500000
    a, told = heard("runs.m4a", plain[:at] + b"skip" + plain[at + 4:] + u32(16 + 12 * (n + 1)) + b"stsc" + u32(0, n + 1) + u32(1, 22, 1) * n + plain[at + 12:at + 24])
    yield line("M4A with 1.5 million entries that say nothing", "played" in told, told)
    blocks = len(sound[0])  # three parts with sound, 300,000 without, and the rest
    n, places = 300000, plain.index(b"stco") + 12
    parts = struct.unpack_from(f">{-(-blocks // 22)}I", plain, places)
    empty = b"skip".join(plain.replace(b"stsc", b"stco").split(b"stco"))
    empty += u32(16 + 12 * 3) + b"stsc" + u32(0, 3) + u32(1, 22, 1, 4, 0, 1, n + 4, 22, 1) + u32(16 + 4 * (n + len(parts))) + b"stco" + u32(0, n + len(parts)) + u32(*parts[:3]) + u32(parts[2]) * n + u32(*parts[3:])
    a, told = heard("empty.m4a", empty, step=1000)
    yield line("M4A with 300,000 parts without sound in the middle", "played" in told and a == whole, told)
    a, told = heard("huge.m4a", plain, bytes=2 ** 32 + len(plain) // 2)
    yield line("M4A in a file of 4 GB and a little more", "played" in told and a == whole, told)
    far = bytearray(mp4.m4a(sound, wide=True))
    far[far.index(b"co64") + 12 + 8 * 5 + 3] = 1
    a, told = heard("mixed.m4a", bytes(far), bytes=5 << 30)
    yield line("M4A of which the sixth part lies beyond 4 GB: it ends there", a == whole[:5 * 22 * 2048], told)


def layers(d):
    """MPEG audio, layers 1 and 2: whatever the frames can say, it sounds as ffmpeg decodes it"""
    kinds = [(version, layer, hz, mode) for version in (1, 2) for layer in (1, 2) for hz in range(3) for mode in range(4)]

    def one(k):
        r, (version, layer, hz, mode) = random.Random(repr(k)), k
        f, may = d / f"any{version}{layer}{hz}{mode}.mp{layer}", mp2.rates(version, layer, mode)
        f.write_bytes(b"".join(mp2.frame(r, version, layer, hz, mode, r.choice(may)) for _ in range(50)))
        a, told = pcm(d, f)
        want = array.array("f", subprocess.run(["ffmpeg", "-v", "error", "-c:a", f"mp{layer}float", "-f", "mp3", "-i", f, "-f", "f32le", "-"], check=True, capture_output=True).stdout)
        if mode == mp2.MONO:
            want = array.array("f", [y for y in want for _ in (0, 1)])
        off = max((abs(x - max(-32768, min(32767, y * 32768))) for x, y in zip(a, want)), default=99)
        loud = max(map(abs, a), default=0)
        good = len(a) == len(want) == 2 * 50 * (384 if layer == 1 else 1152) and off <= .6 and loud > 1000
        return "" if good else f"; {mp2.HZ[hz] // version} Hz, layer {layer}, mode {mode}: {len(a)} of {len(want)} samples, off by {off:.1f}, {told}"
    bad = "".join(pool.map(one, kinds))
    yield ("FAIL " if bad else "ok   ") + f"MPEG audio, layers 1 and 2, {len(kinds)} kinds of files with any numbers in them{bad}"


def misnamed(d):
    """The end of a name says little: what is in the file counts"""
    tag = id3.tag(3, "TIT2", id3.utf16(NAMES[0]), "APIC", id3.cover(5000))
    songs, bad = {"good.mp3": 0, "good.mp2": 0, "stream.aac": 0, "good.m4a": 0, "good.wma": 0, "cd.flac": 0, "cd.wav": 0, "normal.ape": 0}, ""
    for name in songs:
        data, want = (d / name).read_bytes(), pcm(d, d / name)[0]
        for end in ("mp3", "wma", "m4a", "ogg", "flac", "wav", "mp2", "ape", "aac"):
            for what, more in {"": b"", " behind a tag": tag}.items():
                if more and name not in ("good.mp3", "good.mp2", "cd.flac", "stream.aac"):
                    continue
                f = d / f"named.{end}"
                f.write_bytes(more + data)
                a, told = pcm(d, f)
                if a != want or not a:
                    bad += f"; {name}{what} as .{end}: {told}"
    yield ("FAIL " if bad else "ok   ") + f"{len(songs)} songs with the names of other kinds{bad}"


def uneven(d):
    """A FLAC file that hardly takes any room at first and much later on: finding a time in it must not become a guess"""
    f = d / "uneven.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.5*random(0)*between(t\\,100\\,130)+0.001*random(1)*between(t\\,60\\,61):d=200:s=44100", "-ac", "2", "-sample_fmt", "s16", f], check=True)
    long, off = len(pcm(d, f)[0]) // 2, []
    for t in (1, 30, 60, 61, 99, 100, 101, 115, 129, 130, 131, 180, 199):
        off.append(t - (long - len(pcm(d, f, t)[0]) // 2) / 44100)
    yield ("ok   " if 0 <= min(off) and max(off) < .3 else "FAIL ") + f"places in an uneven FLAC file: {min(off):.2f} to {max(off):.2f} s early"


def lossless(d):
    """Monkey's Audio at all levels, as its versions have written it: what went in comes out, to the bit"""
    n, r = 2304, random.Random(2)
    a = [int(9000 * math.sin(i / 9) + r.uniform(-1, 1) * 8000 * (i % 3000 < 900)) for i in range(n)]
    b = [int(9000 * math.sin(i / 11 + 1) + 5000 * math.sin(i * i / 9e4)) for i in range(n)]
    zero = [0] * n
    sound = [v for left, right in ((zero, zero), (a, b), (a, a), (zero, b), (b, a)) for pair in zip(left, right) for v in pair][:-900]  # all that a frame can say
    kinds = {f"level {level}, version {version}": (2, 16, dict(level=level, version=version)) for level in (1000, 2000, 3000, 4000) for version in (3930, 3940, 3950, 3970, 3980, 3990)}
    kinds |= {f"{bits} bits, {'one channel' if channels == 1 else 'two channels'}, level {level}": (channels, bits, dict(level=level)) for level in (1000, 4000) for channels in (1, 2) for bits in (8, 16, 24)}
    kinds |= {f"{bits} bits, version {version}": (2, bits, dict(version=version)) for bits in (8, 24) for version in (3940, 3970)}
    kinds |= {f"24 bits, loud, sums of {64 if wide else 32} bits, level {level}": (2, 25, dict(level=level, wide=wide)) for level in (1000, 4000) for wide in (False, True)}
    kinds |= {"one channel, nothing said of silence": (1, 16, dict(plain=True)), "nothing said of silence": (2, 16, dict(plain=True)), "longer headers": (2, 16, dict(long=12)),
              "as it was in a WAV file": (2, 16, dict(header=b"RIFF" + bytes(95), more=b"LIST" + bytes(3000), spare=5)), "the same, version 3950": (2, 16, dict(version=3950, header=b"RIFF" + bytes(95), more=b"LIST" + bytes(3000), spare=5))}

    def one(k):
        i, (what, (channels, bits, how)) = k
        if bits == 25:  # as loud as it goes
            bits, x = 24, [max(-1 << 23, min((1 << 23) - 1, v * 700)) for v in sound]
        else:
            x = [v >> 8 if bits == 8 else v * 256 + v % 251 if bits == 24 else v for v in sound]
        f = d / f"lossless{i}.ape"
        (d / f"lossless{i}.wav").write_bytes(ape.wave(x, 44100, channels, bits) + ape.raw(x, bits))
        pack(d / f"lossless{i}.wav", f, [f"{k}={v!r}" for k, v in {"per": n, **how}.items()])
        got, told = pcm(d, f)
        want = [v * 256 if bits == 8 else min(32767, v + 128 >> 8) if bits == 24 else v for v in x]
        good = got == array.array("h", want if channels == 2 else [v for v in want for _ in (0, 1)])
        return "" if good else f"; {what}: {len(got) // 2} of {len(x) // channels} samples, {told.split(': ')[-1]}"
    bad = "".join(pool.map(one, enumerate(kinds.items())))
    yield ("FAIL " if bad else "ok   ") + f"APE, {len(kinds)} kinds of files to the bit{bad}"


def around(d):
    """What lies in front of a Monkey's Audio song, behind it, and in its headers"""
    plain, tag, r = (d / "bits8.ape").read_bytes(), ape.names(*NAMES, 3000), random.Random(3)
    plain, want = plain[:-len(tag)], pcm(d, d / "bits8.ape")[0]
    table, frames = 76, len(want) // 2 // 73728 + 1

    def one(k):
        i, (what, data, said) = k
        f = d / f"around{i}.ape"
        f.write_bytes(data)
        a, told = pcm(d, f)
        if said in ("refused", "played"):
            good = (said == "refused") == ("refused" in told)
        elif said == "winds":  # where the table does not help it plays from the beginning, or stays where it is
            good = a == want and pcm(d, f, 4)[0] == want and len(pcm(d, f, places=[4, 1, 3])[0]) > 4 * 4 * 1152
        else:
            good = a == want and '"{}" by "{}"'.format(*said) in told
        return "" if good else f"; {what}: {len(a)} of {len(want)} samples, {told.split(': ')[-1]}"
    none = ("", "")
    names = [("with a cover last", plain + ape.names(*NAMES, 300000, first=False), NAMES), ("with a cover first", plain + ape.names(*NAMES, 300000), NAMES),
             ("without a header", plain + ape.names(*NAMES, header=False), NAMES), ("old", plain + ape.id3v1(*NAMES), ("Ünï ? Title", NAMES[1])),
             ("and an old one behind it", plain + tag + ape.id3v1("Another", "One"), NAMES), ("without its beginning", plain + tag[-900:], none), ("without its end", plain + tag[:900], none),
             ("in front", id3.tag(3, "TIT2", id3.utf16(NAMES[0]), "TPE1", id3.latin(NAMES[1])) + plain, NAMES), ("no tag, but zeros in front", bytes(9000) + plain, none),
             ("in front, with a cover, and zeros behind it", id3.tag(4, "TIT2", id3.utf8(NAMES[0]), "APIC", id3.cover(90000)) + bytes(700) + plain, (NAMES[0], ""))]
    tables = [(what, plain[:table] + struct.pack(f"<{frames}I", *places) + plain[table + 4 * frames:], "winds") for what, places in
              (("zeros", [0] * frames), ("nonsense", [r.getrandbits(32) for _ in range(frames)]), ("its own beginning", [table + 4 * frames] * frames), ("places behind the end", [len(plain) + 5] * frames))]
    more = [table + 4 * frames + 8, 0, 0, 0, table + 5000]
    tables.append(("places for more frames than there are", plain[:16] + struct.pack("<I", 4 * len(more)) + plain[20:table] + struct.pack("<5I", *more) + plain[table + 4 * frames:], "winds"))
    odd = [(what, plain[:at] + new + plain[at + len(new):], "refused") for what, at, new in
           (("insane", 52, struct.pack("<H", 5000)), ("level 2500", 52, struct.pack("<H", 2500)), ("float", 0, b"MACF"), ("version 3.92", 4, struct.pack("<H", 3920)), ("version 4.00", 4, struct.pack("<H", 4000)),
            ("three channels", 70, b"\3"), ("32 bits", 68, b"\x20"), ("no samples in a frame", 56, bytes(4)), ("no frames", 64, bytes(4)), ("too many frames", 64, b"\xff" * 4), ("a last frame too long", 60, struct.pack("<I", 73729)),
            ("a rate of 0", 72, bytes(4)), ("12345 Hz", 72, struct.pack("<I", 12345)), ("a header far away", 8, b"\xff\xff\xff\x7f"), ("a table without an end", 16, b"\xff" * 4))]
    work = [(f"level {level} with {hz} Hz and {bits} bits", ape.ape([v % 100 for v in range(2000)], hz, bits=bits, level=level), said)
            for said, cases in {"played": ((1000, 96000, 24), (2000, 96000, 24), (3000, 96000, 24), (4000, 48000, 24), (4000, 88200, 24), (4000, 96000, 16)),
                                "refused": ((4000, 96000, 24), (4000, 96000, 8), (1000, 176400, 16), (1000, 192000, 16))}.items() for level, hz, bits in cases]
    for what, cases in {"tags": names, "tables that are wrong": tables, "headers that are refused": odd, "levels and rates, up to what the processor can do": work}.items():
        bad = "".join(pool.map(one, enumerate(cases)))
        yield ("FAIL " if bad else "ok   ") + f"APE, {len(cases)} {what}{bad}"


def far(d):
    """At the highest level it takes too long to unpack a frame up to any place in it. Then it goes to where a frame begins, never the
    wrong way, and says what time it is there."""
    f, hz, per, starts, bad = d / "extra.ape", FILES["extra.ape"][0], 73728, [], []
    whole = pcm(d, f)[0]
    for t in range(1, SECS - 1):
        part, told = pcm(d, f, t)
        at = (len(whole) - len(part)) // 2
        starts.append(f"{at / hz:.2f}")
        if part != edges.slope(whole[2 * at:]) or not (at == t * hz or at % per == 0 and t * hz - per < at < t * hz) or f"shown {SECS}" not in told:
            bad.append(t)
    yield ("FAIL " if bad else "ok   ") + f"APE at the highest level, from {', '.join(map(str, range(1, SECS - 1)))} s: at {', '.join(starts)}"
    to = [3, 1, 6, 5, 2, 1, 5, 6, 0, 4, 3]
    a, now, at, went = pcm(d, f, places=to)[0], 0, 0, []
    for i, t in enumerate([0, *to]):  # four pieces from each place, of which the first can be shorter
        found = [k for k in {t * hz, now, *range(0, len(whole) // 2, per)} if a[at:at + 8000] == whole[2 * k:2 * k + 8000]]
        k = min(found, key=lambda k: abs(k - t * hz), default=-1)
        if k < 0 or k != now and k != t * hz and i and (k < now) != (t * hz < now):
            bad.append(t)
            break
        n = 0
        while n < 8 * 1152 and a[at + n:at + n + 2] == whole[2 * k + n:2 * k + n + 2]:
            n += 2
        went.append(f"{k / hz:.2f}")
        now, at = k + n // 2, at + n
    yield ("FAIL " if bad else "ok   ") + f"and winding to {to} s: at {', '.join(went[1:])}"


with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(6) as pool:
    for lines in pool.map(lambda n: check(Path(d), n), [n for n in FILES if ONLY in n]):
        print(*lines, sep="\n", flush=True)
        fails += sum(x.startswith("FAIL") for x in lines)
    if not ONLY or ONLY in "equalizer":
        lines = tones(Path(d))
        print(*lines, sep="\n")
        fails += sum(x.startswith("FAIL") for x in lines)
    if not ONLY:  # named for something else than it is, and without its length
        d = Path(d)
        for name, data in {"wrong.mp3": (d / "good.m4a").read_bytes(), "wrong.m4a": (d / "cd.flac").read_bytes(), "wrong.flac": (d / "cd.wav").read_bytes(), "vorbis.mp3": (d / "good.ogg").read_bytes(),
                           "stream.flac": (lambda b: b[:21] + bytes([b[21] & 0xf0, 0, 0, 0, 0]) + b[26:])((d / "cd.flac").read_bytes())}.items():
            (d / name).write_bytes(data)
            said = pcm(d, d / name)[1]
            good = "played" in said and (f"of {SECS} s" in said or f"of {SECS + 1} s" in said)
            fails += not good
            print("ok   " if good else "FAIL ", name, ": ", said.split(": ")[-1], sep="")
        b = (d / "cd.flac").read_bytes()
        (d / "tiny.flac").write_bytes(b[:4] + bytes([b[4] & 0x7f]) + b[5:42] + b"\1\0\0\0" * 200000 + b"\x81\0\0\0" + b[42:])
        said = pcm(d, d / "tiny.flac")[1]
        fails += "refused" not in said
        print("ok   " if "refused" in said else "FAIL ", "FLAC with 200,000 empty blocks before the sound: ", said.split(": ")[-1], sep="")
        for line in (line for part in (short, depths, left, odd, named, places, behind, damaged, worst, uneven, lossless, around, far, layers, misnamed) for line in part(d)):
            print(line, flush=True)
            fails += line.startswith("FAIL")
print(f"codec test: {'%d FAILED' % fails if fails else 'all passed'}")
sys.exit(fails > 0)
