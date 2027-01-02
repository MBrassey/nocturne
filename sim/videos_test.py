#!/usr/bin/env python3
"""Videos, in the whole system: every picture as ffmpeg decodes it, the sound sample by sample, both at the same time within
40 ms over long films and after every jump, on slow cards and with slow drawing; thousands of damaged files; the card pulled out;
every way the sound can take; and what tools/video.py makes of videos of all kinds.
videos_test.py [part of a check's name]     JOBS=N (4), SEED=N (1)"""
import array, atexit, errno, io, json, mmap, os, random, re, resource, shutil, signal, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from PIL import Image, ImageChops, ImageStat
from rows import APP, ENTRY, ROW, UNCOUNTED, after
from wakes import chip

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import video
ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
SEED = int(os.environ.get("SEED", 1))
JOBS = min(8, int(os.environ.get("JOBS", 4)))
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
LIST = "wait:3500,next,next,next,play,wait:300," + "next,wait:120," * ENTRY["videos"] + "play,wait:500,"  # Home > More > Videos: the shelf (shelf.c)
OPEN = LIST + "play,"
AT = {word: f":app={APP[which]}" for word, which in ((":shelf", "shelf"), (":film", "videos"))}  # expect:shelf, until:film, unless:shelf ..
OVERLAY = 5700  # ms: what lies over the picture at its beginning has gone after this time
FAST = {"DRAW": 100, "WORK": 1, "SECTOR": 100}  # a player so fast that every picture is shown


def ffmpeg(*a, stdin=None):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], input=stdin, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode()[-500:])
    return r.stdout


SHARED, LOCK = Path(tempfile.mkdtemp()), threading.Lock()


def knowing(f, films=()):
    """What films leave behind (film_head.h). Its listener has turned the player for one before: nothing shows how, and a wide film begins at once"""
    rest, sum_ = struct.pack("<II", 1, 4) + b"".join(struct.pack("<4I", *x) for x in films).ljust(15 * 16, b"\0"), 0
    for word, in struct.iter_unpack("<I", rest):
        sum_ = (sum_ ^ word) * 16777619 + 1 & 0xffffffff
    f.write_bytes((struct.pack("<I", sum_) + rest).ljust(1024, b"\0"))
    return f


KNOWS = [(knowing(SHARED / "known"), "/A02OS.VID")]


def card(f, files, size="2G", how=("-F", "32", "-s", "32"), knows=KNOWS):
    f.unlink(missing_ok=True)
    with open(f, "wb") as o:
        o.truncate(int(size[:-1]) << {"M": 20, "G": 30}[size[-1]])
    subprocess.run(["mkfs.fat", *how, f], check=True, stdout=subprocess.DEVNULL)
    a = [str(x) for name, to in (*files, *knows) for x in (name, to)]
    for i in range(0, len(a), 400):
        subprocess.run(["./sim", f, "put", *a[i:i + 400]], cwd=HERE, env=ENV, check=True, stdout=subprocess.DEVNULL)
    return f


def own(f, files, knows=KNOWS):
    """The same for the player's own storage, formatted as the maker does it"""
    f.unlink(missing_ok=True)
    with open(f, "wb") as o:
        o.truncate(200 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", f], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["mmd", "-i", f, "::Videos", "::Music"], check=True, env=ENV)
    for name, to in (*files, *knows):
        subprocess.run(["mcopy", "-i", f, name, "::" + to], check=True, env=ENV)
    return {"BUILTIN": f, "BUILTIN_WRITE": 0}


def put(d, where, files, knows=KNOWS):
    """A player with these files there: (the card, what else it needs)"""
    return (card(d / "card.img", files, "200M", ("-F", "32"), knows), {}) if where == "card" else ("none", own(d / "own.img", files, knows))


def once(name, make):
    """The file of this name, made once for all checks by make(path)"""
    with LOCK:
        f = SHARED / name
        if not f.exists():
            make(f)
        return f


def copy(f, d):
    subprocess.run(["cp", "--sparse=always", f, d], check=True)
    return d / f.name


def names(img):
    r = subprocess.run(["mdir", "-b", "-i", img, "::Videos"], env=ENV, capture_output=True, text=True)
    return sorted(x.split("/")[-1] for x in r.stdout.splitlines() if x)


def player(img, steps, **env):
    """0 if the simulator had nothing to complain about, and all that it said"""
    steps = re.sub(":(shelf|film)\\b", lambda word: AT[word[0]], steps)
    r = subprocess.run(["nice", "./sim", img, steps], cwd=HERE, env={**ENV, **{k: str(v) for k, v in env.items()}},
                       capture_output=True, text=True, errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()


def run(img, steps, **env):
    """The same, but only the end of it, or what was wrong"""
    r, said = player(img, steps, **env)
    found = [said.find(w) for w in ("runtime error", "ERROR: ", "FAILED") if w in said]
    return r, said[max(0, min(found) - 60):][:700] if r and found else said[-500:]


# ---- films ----
SOUND = "0.4*sin(440*2*PI*t)*(1+0.5*sin(3*t))+0.1*random(0)|0.4*sin(554*2*PI*t)+0.3*sin(90*t)*random(1)"
MOVING = "testsrc2=s=320x240:r={fps},hue=s=1.3,noise=alls=12:allf=t"
PLAIN = "testsrc2=s=160x128:r={fps}"


def film(f, size, fps, video, sound, secs=8.5, picture=MOVING):
    w, h = size
    ffmpeg("-f", "lavfi", "-i", f"{picture.format(fps=fps)},scale={w}:{h}:flags=lanczos", "-f", "lavfi", "-i", f"aevalsrc={SOUND}:s=44100",
           "-t", secs, *video.split(), *sound.split(), f)
    return f


MJPEG = "-c:v mjpeg -huffman default -pix_fmt yuvj420p -q:v 3"
FILMS = {  # size, pictures in a second, how they and the sound are made, how large they are shown, turned
    "wide.avi": ((160, 128), 25, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", (160, 128), 1),
    "upright.avi": ((128, 160), 25, MJPEG, "-c:a pcm_s16le -ar 22050 -ac 1", (128, 160), 0),
    "camera.avi": ((320, 240), 15, MJPEG.replace("420", "422"), "-c:a pcm_u8 -ar 11025 -ac 1", (160, 120), 1),
    "large.avi": ((640, 480), 8, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", (160, 120), 1),
    "old.amv": ((160, 128), 18, "-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1225", (160, 128), 1),
    "small.amv": ((128, 96), 14, "-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1575", (160, 120), 1),
    "own codes.avi": ((160, 112), 30, MJPEG.replace("default", "optimal").replace("420", "444"), "-c:a adpcm_ima_wav -ar 22050 -ac 1", (160, 112), 1),
    "marks.avi": ((160, 128), 15, MJPEG + " -slices 8", "-c:a pcm_u8 -ar 16000 -ac 1", (160, 128), 1),  # in each picture, as webcams set them
    "grey.avi": ((160, 90), 24, "-c:v mjpeg -vf format=gray,format=yuvj422p -q:v 4", "-c:a pcm_s16le -ar 48000 -ac 2", (160, 90), 1),
    "cinema.avi": ((160, 96), "24000/1001", MJPEG, "-c:a pcm_u8 -ar 32000 -ac 2", (160, 96), 1),
}
BARS = 16  # a picture's number, in black and white bars side by side


RAMP = 20  # seconds


def numbered(f, hz, secs, fps, codec="pcm_s16le", noisy=True, video="mjpeg -q:v 4 -huffman default", h=128):
    """Sound that tells the time: with PCM each sample has its number, 15 bits to the left and the rest to the right; otherwise it
    rises evenly for so many seconds, and again. Pictures with their number in bars, and noise below, for them to be as large as
    those of films."""
    n, few, w = int(hz * secs), array.array("h", range(-32768, 0)), 160
    if codec.startswith("pcm"):
        sound = array.array("h", bytes(4 * n))
        for k in range(0, n, 32768):
            m = min(32768, n - k)
            sound[2 * k:2 * (k + m):2] = few[:m]
            sound[2 * k + 1:2 * (k + m):2] = array.array("h", [(k >> 15) + 1]) * m
    else:
        sound = array.array("h", [v for i in range(hz * RAMP) for v in (i * 60000 // (hz * RAMP) - 30000,) * 2]) * (secs // RAMP + 1)
        del sound[2 * n:]
    pcm = f.with_suffix(".pcm")
    pcm.write_bytes(sound.tobytes())
    noise, wide = random.Random(SEED).randbytes(w * h * 2) if noisy else bytes(w * h * 2), w // BARS
    pictures = b"".join(b"".join((b"\xf0" if i >> b & 1 else b"\x10") * wide for b in range(BARS)) * (h - h // 4) + noise[i % h * w:(i % h + h // 4) * w]
                        for i in range(int(secs * fps)))
    ffmpeg("-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", fps, "-i", "-", "-f", "s16le", "-ar", hz, "-ac", 2, "-i", pcm,
           "-pix_fmt", "yuvj420p", "-c:v", *video.split(), "-c:a", *codec.split(), f, stdin=pictures)
    pcm.unlink()
    return f


def without_list(f, to):
    """As if the camera had been switched off in the middle: no list, and no lengths"""
    b = bytearray(f.read_bytes())
    at = b.index(b"movi")
    b[4:8] = b[at - 4:at] = bytes(4)
    del b[b.rindex(b"idx1"):]
    to.write_bytes(b)
    return to


def rebuilt(f, to, change):
    """The film with every chunk as change(name, contents, how many of these before it) makes it: some bytes, or None. Without a list"""
    b, seen, out = f.read_bytes(), {}, []
    at, end = b.index(b"movi") + 4, b.rindex(b"idx1")
    out.append(b[:at])
    while at < end:
        name, n = struct.unpack_from("<4sI", b, at)
        new = change(name, b[at + 8:at + 8 + n], seen.setdefault(name, 0))
        seen[name] += 1
        if new is not None:
            out.append(name + struct.pack("<I", len(new)) + new + bytes(len(new) & 1))
        at += 8 + n + (n & 1)
    to.write_bytes(b"".join(out))
    return to


def in_two(f, to):
    """As files above one gigabyte are: another RIFF follows the first, and the list knows only that"""
    b = f.read_bytes()
    movi, end = b.index(b"movi"), b.rindex(b"idx1")
    n = struct.unpack_from("<I", b, end + 4)[0] // 32
    half = movi + struct.unpack_from("<I", b, end + 8 + 16 * n + 8)[0]
    part = lambda name, data: name + struct.pack("<I", len(data)) + data
    first, second = part(b"LIST", b[movi:half]), part(b"LIST", b"movi" + b[half:end])
    to.write_bytes(part(b"RIFF", b[8:movi - 8] + first + part(b"idx1", b[end + 8:][:16 * n])) + part(b"RIFF", b"AVIX" + second))
    return to


def sound_elsewhere(f, to):
    """The list is right about the pictures, and wrong about where the sound is"""
    b = bytearray(f.read_bytes())
    at = b.rindex(b"idx1")
    for i in range(at + 8, at + 8 + struct.unpack_from("<I", b, at + 4)[0], 16):
        if b[i + 2:i + 4] == b"wb":
            struct.pack_into("<I", b, i + 8, struct.unpack_from("<I", b, i + 8)[0] + 1002)
    to.write_bytes(b)
    return to


def four_gb(f, img, to, cluster=32768, beside=()):
    """A card with the film as a file of 4 GB, which takes no room here: after its first quarter comes a chunk with nothing in it. Other files may lie before it"""
    b = f.read_bytes()
    movi, end = b.index(b"movi"), b.rindex(b"idx1")
    places = list(struct.iter_unpack("<4sIII", b[end + 8:end + 8 + struct.unpack_from("<I", b, end + 4)[0]]))
    cut = movi + places[len(places) // 4][2]
    after = 0xffff0000 // cluster * cluster - (len(b) - cut + cluster - 1) // cluster * cluster  # so far the rest goes back
    hole = after - cut - 8
    places = b"".join(struct.pack("<4sIII", name, flags, at + (8 + hole if movi + at >= cut else 0), size) for name, flags, at, size in places)
    size = len(b) + 8 + hole
    first = b"RIFF" + struct.pack("<I", size - 8) + b[8:movi - 4] + struct.pack("<I", end - movi + 8 + hole) + b[movi:cut] + b"JUNK" + struct.pack("<I", hole)
    f.write_bytes(first)
    with open(card(img, [*beside, (f, to)], "5G", ("-F", "32", "-s", str(cluster // 512))), "r+b") as o:  # FatFs has put it in one piece: its clusters go on
        def there(at, n):
            o.seek(at)
            return o.read(n)

        def put(at, what):
            o.seek(at)
            o.write(what)
        reserved, tables, n = struct.unpack("<H", there(14, 2))[0], there(16, 1)[0], struct.unpack("<I", there(36, 4))[0] * 512
        data = reserved * 512 + tables * n
        entry = data + there(data, 4 * cluster).index(b"A       AVI")
        high, low = struct.unpack("<20xH4xH4x", there(entry, 32))
        c, many = high << 16 | low, (size + cluster - 1) // cluster
        for i in range(tables):
            put(reserved * 512 + i * n + 4 * c, array.array("I", [*range(c + 1, c + many), 0x0fffffff]).tobytes())
        put(entry + 28, struct.pack("<I", size))
        put(data + (c - 2) * cluster + after, b[cut:end] + b"idx1" + struct.pack("<I", len(places)) + places)
    return img


def as_converted(f, to, whole=None, sound=("-map", "0:a?")):
    """The same film as tools/video.py writes it: the sound a little earlier, and the pictures of the film `whole` beside the others"""
    more, too = (["-i", whole], ["-map", "1:v"]) if whole else ([], [])
    with subprocess.Popen(["ffmpeg", "-v", "error", "-i", f, *more, "-map", "0:v", *sound, *too, "-c", "copy", "-audio_preload", "200000", "-f", "avi", "pipe:1"], stdout=subprocess.PIPE) as p, open(to, "wb") as o:
        video.put_together(p.stdout, o, lambda n: None)
    return to


def with_both(f, sizes, *how):
    """A film that fills the display, and has the whole pictures, too: these are of the second size"""
    first, whole = (film(f.with_name(f"{f.stem} {w} x {h}.avi"), (w, h), *how) for w, h in sizes)
    return as_converted(first, f, whole)


# ---- what the simulator has seen and heard ----
def sent(f):
    """The pieces sent to the display: ms since the film was opened, x, y, w, h, the sample heard (left, right) or None, pixels"""
    d, at = f.read_bytes(), 0
    begun = struct.unpack_from("<Q", d)[0]
    while at < len(d):
        t, x, y, w, h, on, left, right = struct.unpack_from("<Q4hi2h", d, at)
        yield (t - begun) / 1000, x, y, w, h, (left, right) if on else None, array.array("H", d[at + 24:at + 24 + 2 * w * h])
        at += 24 + 2 * w * h


def sync(f, hz, fps, ramp=False, amv=False, after=0, whole=False):
    """For each picture of a numbered film: when it began to appear, its number, and how far the sound heard then is ahead, in ms.
    whole: only of those that are 90 lines high, otherwise only of those that fill the display"""
    out, begun, first, clear = [], None, 0 if amv else 92 if whole else 112, 60 if whole else 80
    for t, x, y, w, h, s, px in sent(f):
        if w != 16 or h != 160 or t < after:
            continue
        if x == first:
            begun = t, s, None
        if x == clear and begun:  # nothing lies over this part of it
            begun = *begun[:2], sum((px[(2 * b + 1) * h // (2 * BARS) * w] >> 5 & 63 > 31) << b for b in range(BARS))
        if x == (112 if amv else clear) and begun and begun[1] and (ramp or begun[1][1]):
            t, (left, right), i = begun
            if ramp:
                at = i * 1000 / fps
                off = ((left + 30000) * RAMP / 60 - at + RAMP * 500) % (RAMP * 1000) - RAMP * 500
                if out and abs(off) > 40 and (at + 40) % (RAMP * 1000) < 80:  # it begins again just now, and ADPCM needs some samples to get there
                    off = out[-1][2]
            else:
                off = (left + right * 32768) * 1000 / hz - i * 1000 / fps
            out.append((t, i, off))
    return out


def shown(f, after, amv=False):
    """Each picture of a film on the display once it is complete, as lines of pixels, and when it began to appear. Those of AMV
    files begin at the bottom."""
    fb, begun, last = [array.array("H", bytes(256)) for _ in range(160)], 0, None
    for t, x, y, w, h, s, px in sent(f):
        if not s:
            continue
        here = (x if amv else -x, y)
        if last is None or here <= last:
            if begun >= after:
                yield begun, fb
            begun = t
        last = here
        for j in range(h):
            fb[y + j][x:x + w] = px[j * w:(j + 1) * w]
    if begun >= after:
        yield begun, fb


def off_by(fb, want, step=1):
    """How far the display is off a picture in 24 bits, the means of two by two pixels: on average, and at most"""
    total = most = n = 0
    for y in range(0, 160, 2 * step):
        a, b, rows = fb[y], fb[y + 1], want[y * 384:(y + 2) * 384]
        for x in range(0, 128, 2 * step):
            p, q, r, s, i, k = a[x], a[x + 1], b[x], b[x + 1], 3 * x, 3 * x + 384
            for c, (shift, bits) in enumerate(((11, 31), (5, 63), (0, 31))):
                e = abs(((p >> shift & bits) + (q >> shift & bits) + (r >> shift & bits) + (s >> shift & bits)) * 255 / bits -
                        rows[i + c] - rows[i + 3 + c] - rows[k + c] - rows[k + 3 + c]) / 4
                total += e
                most = max(most, e)
                n += 1
    return total / n, most


# ---- checks ----
TO_WHOLE, TO_FULL = (f"m,wait:300,expect:text={now}$,down,play,wait:200,expect:notext=Turn," for now in ("Whole film", "Full screen"))  # for films with both


def exact(d, name, where="card", whole=None):
    """Pictures and sound as ffmpeg decodes them. whole: the film has both kinds of pictures, and is watched so (1) or on the full screen (0)"""
    size, fps, video, sound, (w, h), turned = FILMS[name]
    f = film(d / name, size, fps, video, sound)
    if whole is not None:
        f = as_converted(f, d / "both.avi", film(d / "whole.avi", (160, 90), fps, video, sound))
    log, pcm = d / "film", d / "pcm"
    img, env = put(d, where, [(f, f"/Videos/{name}")])
    if whole:  # chosen before, for the sound to be heard in one piece
        size = w, h = 160, 90
        r, said = run(img, OPEN + "wait:1000," + TO_WHOLE + "back,wait:500,expect:shelf", **env)
        if r:
            return False, said
    r, said = run(img, OPEN + "wait:9000,gaps:0", BLITLOG=log, PCM=pcm, **FAST, **env)
    if r:
        return False, said
    want = array.array("h", ffmpeg("-i", f, "-f", "s16le", "-"))
    if "-ac 1" in sound:
        want = array.array("h", [v for v in want for _ in (0, 1)])
    want, heard = want.tobytes(), pcm.read_bytes()
    at = heard.find(want[:4096])
    if at < 0 or heard[at:at + len(want)] != want:
        n = next((i for i in range(0, len(want), 4) if heard[at + i:at + i + 4] != want[i:i + 4]), -1) // 4 if at >= 0 else 0
        return False, f"the sound differs from sample {n} of {len(want) // 4} on"
    how = "neighbor" if size == (w, h) else "area+accurate_rnd" if size > (w, h) else "bicubic"
    look = f"scale={w}:{h}:flags={how},format=rgb24{',transpose=clock' if turned else ''},pad=128:160:trunc((ow-iw)/4)*2:trunc((oh-ih)/4)*2"
    raw = ffmpeg("-i", f, "-map", f"0:v:{whole or 0}", "-vf", look, "-f", "rawvideo", "-")
    frames, ms = [raw[i:i + 61440] for i in range(0, len(raw), 61440)], 1000 / float(Fraction(fps))
    seen, worst, mean, start = [], 0, 0, None
    for t, fb in shown(log, OVERLAY, name.endswith("amv")):
        if start is None:  # which one is it?
            start = t - ms * min(range(len(frames)), key=lambda i: off_by(fb, frames[i], 8)[0])
        guess = round((t - start) / ms)
        k = min(range(max(guess - 1, 0), min(guess + 2, len(frames))), key=lambda i: off_by(fb, frames[i], 5)[0], default=-1)
        if k < 0:
            return False, f"at {t:.0f} ms a picture that is not in the film"
        if len(seen) % 6 == 0:
            m, e = off_by(fb, frames[k])
            mean, worst = max(mean, m), max(worst, e)
        seen.append(k)
    missing = sorted(set(range(seen[0], len(frames))) - set(seen)) if seen else [-1]
    most = 90 if size != (w, h) or "444" in video else 45 if "amv" in video else 16  # hard edges between bright colours
    return len(seen) > 20 and not missing and mean < 3 and worst < most, \
        f"{len(want) // 4} samples the same, {len(seen)} pictures: off by {mean:.1f} of 255 on average, {worst:.0f} at most" + (f", missing {missing[:20]}" if missing else "")


def spread(v, share=100):
    v = sorted(v)
    return v[len(v) * (100 - share) // 200], v[len(v) - 1 - len(v) * (100 - share) // 200]


def together(d, hz, secs, fps, most, pictures, slow={}, noisy=True, whole=None):
    """The sound that is heard while a picture appears belongs to it; no more pictures are left out than there is no time for"""
    if whole is None:
        f = numbered(d / "a.avi", hz, secs, fps, noisy=noisy)
    else:  # as the converter makes them, but with larger pictures
        two = [numbered(d / f"{h}.avi", hz, secs, fps, "adpcm_ima_wav", noisy, h=h) for h in (128, 90)]
        f = as_converted(two[0], d / "a.avi", two[1])
    there = [(f, "/Videos/a.avi")]
    img, env = ("none", own(d / "own.img", there)) if "NANDPAGE" in slow else (card(d / "card.img", there), {})
    r, said = run(img, OPEN + (TO_WHOLE if whole else "") + f"wait:{(secs - 1 - bool(whole)) * 1000},gaps:0", BLITLOG=d / "film", **env, **slow)
    if r:
        return False, said
    v = sync(d / "film", hz, fps, whole is not None, after=OVERLAY, whole=whole)
    # where the sound that tells its time falls back to its beginning it says nothing for a moment
    low, high = spread([o for _, i, o in v if whole is None or 50 < i * 1000 / fps % (RAMP * 1000) < RAMP * 1000 - 50])
    share = len({i for _, i, _ in v}) / (v[-1][1] - v[0][1] + 1)
    ends = [round(sum(o for _, _, o in x) / len(x)) for x in (v[:50], v[-50:])]
    return low >= -most and high <= most and share >= pictures, \
        f"sound {low:.0f} to {high:+.0f} ms ahead in {secs} s, at the beginning {ends[0]}, in the end {ends[1]}; {share:.0%} of the pictures shown"


def come_and_go(d, where, most, slow, fps=22, every=3000, name="a.avi", few=0):
    """No picture is left out or late for what lies over the film, when that comes and when it goes. If a picture is drawn once more for it, there is time for that. Until
    the next one these are 45 ms apart: a little longer than what comes and goes would wait. With 2400 it is there all the time, over
    pictures as large as those of films. few: may be missing, where several readings fall together. One that is a
    little late is shown all the same, since the film catches up"""
    a = as_converted(numbered(d / "x.avi", 44100, 40, fps, "adpcm_ima_wav", every < 3000, "mjpeg -q:v 2 -huffman default"), d / "a.avi")
    img, env = put(d, where, [(a, "/Videos/" + name)])
    r, said = run(img, OPEN + f"wait:{8000 if every == 3000 else 2000}," + f"volup,wait:{every}," * (24000 // every) + "gaps:0", BLITLOG=d / "log", **slow, **env)
    if r:
        return False, said
    seen = {}
    for t, x, _, w, h, _, px in sent(d / "log"):
        if w == 16 and h == 160 and x == 80:
            seen.setdefault(sum((px[(2 * b + 1) * h // (2 * BARS) * w] >> 5 & 63 > 31) << b for b in range(BARS)), t)
    wanted = range(fps // 3, max(seen))  # it has begun by then
    missing = sorted(set(wanted) - set(seen))
    late = [seen[i] - i * 1000 / fps for i in wanted if i in seen]
    return max(seen) > 600 and len(missing) <= few and max(late) - min(late) < most, f"{len(seen)} pictures, missing {missing}; {max(late) - min(late):.0f} ms late at most"


def in_time_again(d):
    """The first pictures after the menu, a pause and a jump are no further from the sound than all others"""
    f = numbered(d / "a.avi", 44100, 60, 25, "adpcm_ima_wav", False)
    steps = "wait:3000,m,wait:900,back,wait:2000,play,wait:900,play,wait:2000,next,wait:2000,down,wait:2000," + "m,wait:300,play,wait:2000,gaps:0"
    r, said = run(card(d / "card.img", [(f, "/Videos/a.avi")]), OPEN + steps, BLITLOG=d / "film")
    if r:
        return False, said
    low, high = spread([o for _, _, o in sync(d / "film", 44100, 25, True)])
    return low > -32 and high < 40, f"sound {low:.0f} to {high:+.0f} ms ahead, from the first picture on"


def goes_on(d):
    """After the menu a film without a list goes on with the same picture, too: nothing is guessed from sizes, which are much larger in the
    beginning here. The sound comes back after 0.2 s, as it lies before its pictures in the file"""
    f = as_converted(numbered(d / "a.avi", 44100, 40, 25, "adpcm_ima_wav", False), d / "b.avi")
    f = rebuilt(f, d / "c.avi", lambda name, data, i: data + bytes(15000) if name == b"00dc" and i < 50 else data)
    r, said = run(card(d / "card.img", [(f, "/Videos/a.avi")]), OPEN + "wait:700," + "m,wait:900,back,wait:3100," * 5 + "gaps:0", BLITLOG=d / "film")
    if r:
        return False, said
    seen = sync(d / "film", 44100, 25, True)
    low, high = spread([o for _, _, o in seen])
    gone = [b[1] - a[1] for a, b in zip(seen, seen[1:])]
    return low > -32 and high < 40 and 0 < min(gone) <= max(gone) < 7, f"{len(seen)} pictures, from one to the next {min(gone)} to {max(gone)}; sound {low:.0f} to {high:+.0f} ms ahead"


def longest(f, after):
    """The longest time in which nothing was drawn"""
    t = [after] + [x[0] for x in sent(f) if x[0] > after]
    return max(b - a for a, b in zip(t, t[1:]))


def apart(d, how, listed, slow={}):
    """Sound and pictures that do not lie beside each other in the file. The film goes on whatever comes when, the keys are answered,
    and where there is both, they belong together"""
    hz, fps, secs = 22050, 25, 40
    f = numbered(d / "a.avi", hz, secs, fps, noisy=False, video="mjpeg -q:v 4 -huffman default")
    b = f.read_bytes()
    at, end, chunks = b.index(b"movi") + 4, b.rindex(b"idx1"), {b"00dc": [], b"01wb": []}
    out, each = [b[:at]], hz * 4 // fps
    while at < end:
        name, n = struct.unpack_from("<4sI", b, at)
        chunks[name].append(b[at + 8:at + 8 + n])
        at += 8 + n + (n & 1)
    pictures, sound, places, at = chunks[b"00dc"], b"".join(chunks[b"01wb"]), [], 4
    sound = [sound[i:i + each] for i in range(0, len(sound), each)]  # as much as belongs to a picture

    def add(name, data):
        nonlocal at
        places.append((name, 16, at, len(data)))
        out.append(name + struct.pack("<I", len(data)) + data + bytes(len(data) & 1))
        at += len(out[-1])
    for i, p in enumerate(pictures):
        if how == "by the second" and i % fps == 0:
            add(b"01wb", b"".join(sound[i:i + fps]))
        elif how == "sound ends" and i < 8 * fps:
            add(b"01wb", sound[i])
        elif how == "sound pauses" and not 8 * fps <= i < 31 * fps:  # longer than it is looked for ahead
            add(b"01wb", b"".join(sound[8 * fps:i + 1]) if i == 31 * fps else sound[i])
        elif how == "empty sound":
            for x in range(50):
                add(b"01wb", b"")
            add(b"01wb", sound[i])
        elif how == "pictures end":
            add(b"01wb", sound[i])
        if how != "pictures end" or i < 8 * fps:
            add(b"00dc", p)
    if listed:
        out.append(b"idx1" + struct.pack("<I", 16 * len(places)) + b"".join(struct.pack("<4sIII", *x) for x in places))
    (d / "b.avi").write_bytes(b"".join(out))
    r, said = run(card(d / "card.img", [(d / "b.avi", "/Videos/a.avi")], "200M", ("-F", "32")), OPEN + f"wait:{(secs - 2) * 1000},gaps:0", BLITLOG=d / "film", PCM=d / "pcm", **slow)
    if r:
        return False, said
    v = sync(d / "film", hz, fps, after=OVERLAY)
    low, high = spread([o for _, _, o in v])
    heard = array.array("h", (d / "pcm").read_bytes())
    numbers = [a + b * 32768 for a, b in zip(heard[::2], heard[1::2]) if b]
    del numbers[:next((i for i in range(len(numbers) - 1000) if numbers[i + 1000] == numbers[i] + 1000), 0)]  # the startup sound
    lost = sum(b != a + 1 for a, b in zip(numbers, numbers[1:]))
    begun = {}  # of all pictures, heard or not
    for t, x, y, w, h, _, px in sent(d / "film"):
        if t > OVERLAY and w == 16 and h == 160 and x == 80:
            begun.setdefault(sum((px[(2 * b + 1) * h // (2 * BARS) * w] >> 5 & 63 > 31) << b for b in range(BARS)), t)
    late = [t - i * 1000 / fps for i, t in begun.items()]
    until = (8 if how == "pictures end" else secs - 3) * fps
    still = longest(d / "film", OVERLAY) if how != "pictures end" else 0
    share = sum(OVERLAY / 1000 * fps < i < until for i in begun) / (until - OVERLAY / 1000 * fps)
    sounds = numbers[-1] / hz if numbers else 0
    good = low > -60 and high < (110 if slow else 60) and max(late) - min(late) < 200 and still < 260 and share > (.45 if slow else .9)
    good &= {"sound ends": 7.9 < sounds < 8.1 and not lost, "sound pauses": sounds > 34 and lost == 1}.get(how, sounds > 34 and not lost)
    return good, f"sound {low:.0f} to {high:+.0f} ms ahead, up to {sounds:.1f} s, {lost} times interrupted; pictures {max(late) - min(late):.0f} ms late at most, {share:.0%} shown, {still:.0f} ms without any"


def dirt(d, listed):
    """Garbage between the chunks: every picture that is shown is whole"""
    still = "testsrc2=s=640x480:r=15:d=1,select=eq(n\\,0),loop=-1:1"
    f = d / "a.avi"
    ffmpeg("-f", "lavfi", "-i", still, "-f", "lavfi", "-i", "sine=440:r=44100", "-t", 20, *MJPEG.split(), "-c:a", "pcm_s16le", "-ac", 2, f)
    b, rnd = f.read_bytes(), random.Random(SEED)
    at, end, n = b.index(b"movi") + 4, b.rindex(b"idx1"), 0
    out = [b[:at]]
    while at < end:
        size = struct.unpack_from("<I", b, at + 4)[0]
        size += 8 + (size & 1)
        out.append(b[at:at + size])
        at, n = at + size, n + 1
        if n > 100 and n % 7 == 0:
            out.append(bytes(rnd.randrange(128, 256) for _ in range(rnd.randrange(100, 5000))))
    f.write_bytes(b"".join(out) + (b[end:] if listed else b""))
    r, said = run(card(d / "card.img", [(f, "/Videos/a.avi")], "200M", ("-F", "32")), OPEN + "wait:19000", BLITLOG=d / "film")
    if r:
        return False, said
    seen = {b"".join(x.tobytes() for x in fb) for _, fb in shown(d / "film", OVERLAY + 1500)}
    return len(seen) == 1 and longest(d / "film", OVERLAY) < 400, f"{len(seen)} different pictures of one, {longest(d / 'film', OVERLAY):.0f} ms without any at most"


def jumps(d, name, hz, fps, codec, change=None, coder="mjpeg -q:v 4 -huffman default", most=50, whole=None, behind=0):
    """After each jump the same sound belongs to a picture as before it, and it is as far as it should be. behind: ffmpeg writes ADPCM that does
    not quite follow this sound, so within a block it is more and more behind, by so many ms at the end"""
    amv, ramp = name.endswith("amv"), not codec.startswith("pcm")
    listed = not amv and change not in (without_list, in_two, sound_elsewhere)
    f, img = numbered(d / name, hz, 170, fps, codec, False, coder), d / "card.img"
    if whole is not None:
        f = as_converted(f, d / "both.avi", numbered(d / "whole.avi", hz, 170, fps, codec, False, coder, 90))
    if change is four_gb:
        four_gb(f, img, "/Videos/" + name)
    else:
        card(img, [(change(f, d / "b.avi") if change else f, "/Videos/" + name)])
    keys = [("next", 10)] * 3 + [("prev", -10)] * 2 + [("fwd", 10)] * 5 + [("rwd", -10)] * 3 + [("next", 10), ("prev", -10)]
    steps = OPEN + (TO_WHOLE if whole else "") + "wait:6000," + "".join(f"{k},wait:2500," for k, _ in keys)
    r, said = run(img, steps + "gaps:0", BLITLOG=d / "film")
    if r:
        return False, said
    v, far = sync(d / "film", hz, fps, ramp, amv, whole=whole), []
    low, high = spread([o for _, _, o in v], 99 if ramp else 100)
    was = v[0]
    for x in v[1:]:  # in film time, less the time that went by
        gone = (x[1] - was[1]) / fps - (x[0] - was[0]) / 1000
        if abs(gone) > 1:
            far.append(round(gone, 1))
        was = x
    good = len(far) == len(keys) and all(abs(a - b) < (.7 if listed else 2.5 if amv or behind else 1.5) for a, (_, b) in zip(far, keys))
    return good and low > -most - behind and high < most, f"{len(keys)} jumps: {far} s; sound {low:.0f} to {high:+.0f} ms ahead"


def left(d, name, listed=True, where="card", kept=True):
    """A film goes on where it was left: in the list, after switching off (if that can be kept), from the beginning if that is wanted"""
    hz, fps = 22050, 20
    f = numbered(d / "a.avi", hz, 60, fps, noisy=False)
    if not listed:
        f = without_list(f, d / "b.avi")
    img, env = put(d, where, [(f, "/Videos/" + name)])
    if not kept:
        env.pop("BUILTIN_WRITE")
    a = run(img, OPEN + "wait:25000,back,wait:500,expect:shelf,play,wait:3000,gaps:0,power,wait:500,play,wait:3000", BLITLOG=d / "1", **env)
    b = run(img, OPEN + ("wait:1000,expect:text=Start over,wait:1000,prev,wait:3000,gaps:0" if kept else "wait:1000,expect:notext=Start over,wait:3000,gaps:0"), BLITLOG=d / "2", **env)
    if a[0] not in (0, 3) or b[0]:
        return False, a[1] + b[1]
    v, w = sync(d / "1", hz, fps), sync(d / "2", hz, fps)
    first = next(i for i, x in enumerate(v) if i and x[1] < v[i - 1][1] - 20)  # opened again
    again = v[first][1] - v[first - 1][1]
    if not kept:
        return -4.2 < again / fps < -1.5 and w[0][1] < 5, f"goes on {again / fps:.1f} s from there in the list, after switching off from {w[0][1] / fps:.1f} s"
    off, over = w[0][1] - v[-1][1], next(x[1] for i, x in enumerate(w) if i and x[1] < w[i - 1][1] - 20)
    good = all(-4.2 < x / fps < -1.5 for x in (again, off)) and over < 5
    return good, f"goes on {again / fps:.1f} s from there in the list, {off / fps:.1f} s after switching off, then from {over / fps:.1f} s"


def at_once(d):
    """What M and Play do is seen before the place in the film is saved, which takes this card half a second. It is saved then, without
    closing the film. And while it would be busy with that, no press is lost: Play twice, with less than a second between, and the film goes on"""
    f, took = numbered(d / "a.avi", 22050, 40, 15, noisy=False), []
    for k in ("m", "play"):
        img = card(d / "card.img", [(f, "/Videos/a.avi")])
        run(img, OPEN + f"wait:15000,{k},wait:2000", BLITLOG=d / k, WRITE=80000)
        t = [(ms, heard) for ms, *_, heard, _ in sent(d / k)]
        rests = max(i for i, (_, heard) in enumerate(t) if heard)
        took.append(t[rests + 24][0] - t[rests][0])  # three pictures, in which it gets as bright as it will be
        run(img, OPEN + "wait:500,expect:text=Start over$")
    lost = []
    for ms in range(200, 1000, 60):
        run(img, OPEN + f"wait:9000,playflag:80,wait:{ms},playflag:80,wait:1500", BLITLOG=d / "twice", WRITE=80000)
        if not [*sent(d / "twice")][-1][-2]:
            lost.append(ms)
    return max(took) < 250 and not lost, f"the menu is there within {took[0]:.0f} ms, the sign within {took[1]:.0f} ms; Play is lost after {lost} ms"


def left_as_both(d, silent):
    """The place where a film was left is right for both kinds of its pictures: it goes on there, whichever is chosen by then"""
    fps = 20
    two = [numbered(d / f"{h}.avi", 22050, 70, fps, "adpcm_ima_wav", False, h=h) for h in (128, 90)]
    f = as_converted(two[0], d / "a.avi", two[1], () if silent else ("-map", "0:a"))
    img = card(d / "card.img", [(f, "/Videos/a.avi")], "200M", ("-F", "32"))
    a = run(img, OPEN + "wait:20000," + TO_WHOLE + "wait:5000,back,wait:500,expect:shelf,play,wait:7000," + TO_FULL + "wait:4000,gaps:0,power,wait:500,play,wait:3000", BLITLOG=d / "1")
    b = run(img, OPEN + "wait:1000,expect:text=Start over$,wait:3000," + TO_WHOLE + "wait:3000,gaps:0", BLITLOG=d / "2")
    if a[0] not in (0, 3) or b[0]:
        return False, a[1] + b[1]
    v, w = (sorted((*x[:2], kind) for kind in (0, 1) for x in sync(d / log, 22050, fps, True, whole=kind)) for log in "12")
    far = [round((y[1] - x[1]) / fps - (y[0] - x[0]) / 1000, 1) for v in (v, w) for x, y in zip(v, v[1:])]
    back = [x for x in far if abs(x) > 1]  # opened again: three seconds before that place, and the time in the list
    kinds = ["".join("FW"[k] for i, (_, _, k) in enumerate(v) if not i or v[i - 1][2] != k) for v in (v, w)]
    off = (w[0][1] - v[-1][1]) / fps
    return len(back) == 1 and -5 < back[0] < -2.5 and -4.2 < off < -1.5 and kinds == ["FWF", "FW"], \
        f"goes on {back} s from there in the list, {off:.1f} s after switching off; {' and '.join(kinds)}"


def size_of(f):
    """How large the film was on the display at last"""
    s = [x[1:5] for x in sent(f) if x[5]][-30:]
    return max(x + w for x, _, w, _ in s) - min(x for x, _, _, _ in s), max(y + h for _, y, _, h in s) - min(y for _, y, _, _ in s)


def choice(d, where):
    """Full screen or the whole film: that counts for all films that have both, also after switching off. The others have no such row"""
    how = 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 20, PLAIN
    films = [(with_both(d / "1.avi", ((160, 128), (160, 90)), *how), "/Videos/1.avi"), (film(d / "2.avi", (160, 128), *how), "/Videos/2.avi"), (with_both(d / "3.avi", ((128, 160), (90, 160)), *how), "/Videos/3.avi")]
    img, env = put(d, where, films)
    disk, down = env.get("BUILTIN", img), "m,wait:300," + "down," * 4 + "wait:200,"
    steps = [OPEN + "wait:7000,gaps:0",
             OPEN + "wait:1000," + TO_WHOLE + "back,wait:500,down,play,wait:1000,m,wait:300,expect:notext=Whole film,expect:notext=Full screen,back,wait:300,back,wait:500,down,play,wait:7000,gaps:0,power,wait:500,play,wait:3000",
             OPEN + "wait:7000,gaps:0", OPEN + "wait:1000," + TO_FULL + "wait:7000,gaps:0",
             LIST + "expect:text=3$,down,wait:300,expect:text=1$,play,wait:1000," + down + "play,wait:300,expect:text=Are you sure?$,play,wait:300,expect:text=Start over$,play,wait:300,expect:text=Are you sure?$,down,play,wait:2500,expect:shelf,expect:text=2$,down,wait:200,expect:text=3$,down,wait:200,expect:text=2$"]
    runs = [run(img, s, BLITLOG=d / str(i), **env) for i, s in enumerate(steps)]
    sizes = [size_of(d / str(i)) for i in range(4)]
    good = [r for r, _ in runs] in ([0, 3, 0, 0, 0], [0] * 5) and sizes == [(128, 160), (90, 160), (90, 160), (128, 160)] and names(disk) == ["2.avi", "3.avi"]
    return good, f"on the display {sizes}, then {names(disk)}" + "".join(f"; {said}" for r, said in runs if r not in (0, 3))


COLOURS = [(n, c) for n in range(2) for c in ("black", "lime", "magenta", "white")]  # wide films, then upright ones, as the list has them


def coloured(f):
    ffmpeg("-f", "lavfi", "-i", "sine=d=2", f.parent / "song.wav")
    card(f, [(f.parent / "song.wav", f"/Music/{i}.wav") for i in range(4)] + [(film(f.parent / f"{n}{c}.avi", ((160, 128), (128, 160))[n], 5, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 9, f"color={c}:r={{fps}}"), f"/Videos/{n}{c}.avi") for n, c in COLOURS], "200M", ("-F", "32"))


def style(theme, first=""):
    """From the first moment to the shelf of videos, in this theme. first: before that, with Music chosen at Home, and back to it"""
    return ("wait:3500," + "next,wait:120," * 5 + "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["style"] + "play,wait:300,expect:screen=5,m,wait:120," + "down,wait:120," * theme
            + "play,wait:900,back,wait:300,back,wait:300,back,wait:300," + "prev,wait:120," * 5 + first + LIST.removeprefix("wait:3500,") + "expect:shelf,wait:300,")


SONGS = "play,wait:600,play,wait:900,expect:screen=1,"  # from there to the list of all songs


def page(f, way):
    """What the display showed, as somebody sees it who holds it so: 0 buttons to the right, 1 to the left, 2 upright"""
    im = Image.frombytes("RGB", (128, 160), f.read_bytes()[-128 * 160 * 3:])
    im = im if way == 2 else im.transpose((Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270)[way])
    px = im.load()
    return [[px[x, y] for x in range(im.width)] for y in range(im.height)]


def contrast(a, b):
    """How well one colour is told from the other, 1 to 21, as the rules for web pages count it"""
    a, b = sorted(sum(w * (v / 255 / 12.92 if v < 11 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c)) for c in (a, b))
    return (b + .05) / (a + .05)


def readable(d, theme):
    """The name and the times of a film can be read whatever it shows, however the player is held: each line of them has at least 7 to 1
    against what is behind it"""
    films, steps = [(n, c) for n, c in COLOURS if c in ("white", "black")], style(theme)
    for n, c in COLOURS:
        if (n, c) in films:
            steps += "play,wait:900,expect:film," + "".join(f"prev,wait:700,expect:text=0:00$,shot:{d}/{n}{c}{turned},m,wait:300,expect:text=Turn$,play,wait:300,back,wait:300," for turned in range(3)) + "back,wait:600,expect:shelf,"
        steps += "down,wait:200,"
    r, said = run(copy(once("colours", coloured), d), steps + "gaps:0")
    if r:
        return False, said
    worst = []
    for n, c in films:
        for turned in range(3):
            way = (turned + 2 * n) % 3
            p = page(d / f"{n}{c}{turned}", way)
            for what, lines in ("name", p[2:18]), ("times", p[len(p) - 30:len(p) - 14]):
                behind = [max(set(line), key=line.count) for line in lines]
                ink = max((x for line in lines for x in line), key=lambda x: contrast(x, behind[8]))
                worst.append((min(contrast(ink, b) for b, line in zip(behind, lines) if len(set(line)) > 1), f"{what} on {c}, {('buttons right', 'buttons left', 'upright')[way]}"))
    return min(worst)[0] >= 7, f"{len(worst)} lines of text, the hardest to read has {min(worst)[0]:.1f}: {min(worst)[1]}"


def sign(d):
    """Between the times is the sign for what Play does next, as everywhere: two bars while the film plays, an arrow while it rests"""
    keys, are = ("play,wait:500", "play", "next", "prev", "play", "prev"), ""  # Next leads to its last seconds
    r, said = run(copy(once("colours", coloured), d), LIST + "".join(f"{k},wait:400,shot:{d}/{i}," for i, k in enumerate(keys)) + "gaps:0")
    if r:
        return False, said
    for i in range(len(keys)):
        p = page(d / f"{i}", 0)  # the first film is black
        across = p[len(p) - 21][len(p[0]) // 2 - 6:][:12]
        are += "arrow " if contrast(across[5], (0, 0, 0)) > 7 else "bars " if any(contrast(c, (0, 0, 0)) > 7 for c in across) else "nothing "
    return are.split() == ["bars", "arrow", "arrow", "arrow", "bars", "bars"], are


def way_in(d):
    """Over a film stands the button that opens its menu: M in a ring, at the upper right. Not where M does something else: in the menu, and while
    the film plays on a player without volume buttons. The name does not move when the menu opens"""
    rings, names, steps = [], set(), "".join(f"{k},wait:500,shot:{d}/{i}," for i, k in enumerate(("play", "play", "m")))
    for env in {}, {"NOVOL": 1}:
        r, said = run(copy(once("colours", coloured), d), LIST + steps + "gaps:0", **env)
        if r:
            return False, said
        for p in (page(d / f"{i}", 0) for i in range(3)):  # the first film is black
            lit = [(x, y) for y in range(20) for x in range(136, 160) if contrast(p[y][x], (0, 0, 0)) > 4]
            rings.append((min(lit), max(lit)) if lit else None)
            names.add(str([line[:60] for line in p[:15]]))  # below is the glow of the first row
    here = (137, 7), (153, 11)
    return rings == [here, here, None, None, here, None] and len(names) == 1, f"{rings}, {len(names)} pictures of the name"


def over(f, tall):
    """When something lay over a black film, and how its name moved: [from, until, [(ms from there, pixels), ..], (its left and its right end at last)], .."""
    fb, out, was = [array.array("H", bytes(256)) for _ in range(160)], [], None
    for t, x, y, w, h, _, px in sent(f):
        for j in range(h):
            fb[y + j][x:x + w] = px[j * w:(j + 1) * w]
        if not (y <= 17 < y + h if tall else x <= 110 < x + w):  # the last line of the name
            continue
        lines = [[p >> 5 & 63 for p in (fb[i] if tall else [fb[u][127 - i] for u in range(160)])[:-24]] for i in range(2, 18)]  # behind that is the sign of M
        most = max(map(max, lines))
        now = [[2 * p > most for p in line] for line in lines] if most > 12 else None
        if now:
            if not was:
                out.append([t, t, [], None])
            elif now != was:
                out[-1][2].append((t - out[-1][0], min(range(9), key=lambda k: sum(a[k + i] != b[i] for a, b in zip(was, now) for i in range(len(a) - 8)))))
            seen = [i for i, column in enumerate(zip(*now)) if any(column)]
            out[-1][1], out[-1][3] = t, (seen[0], seen[-1])
        was = now
    return out


def long_name(d, name, tall=False, fits=False):
    """The name stands over the beginning of a film for five seconds, and for three after a button. Nothing moves then: one that is too long
    runs while the film rests, a pixel at a time"""
    size = (128, 160) if tall else (160, 128)
    a = film(d / "a.avi", size, 24, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 60, "color=black:r={fps}")
    r, said = run(card(d / "card.img", [(a, f"/Videos/{name}.avi")], "200M", ("-F", "32")), OPEN + "wait:12000,next,wait:5000,play,wait:6000,play,wait:5000,back,wait:900,play,wait:7000,gaps:0", BLITLOG=d / "log")
    if r:
        return False, said
    first, button, rest, goes_on = over(d / "log", tall)
    long_, moved = [x[1] - x[0] for x in (first, button, goes_on)], [any(300 < t < end for t, _ in x[2]) for x, end in ((first, 4700), (button, 2700))]
    ran = [t for t, k in rest[2] if k == 1]
    good = 4900 < long_[0] < 5400 and 2900 < long_[1] < 3400 and 4900 < long_[2] < 5400 and first[3] == button[3] == rest[3] == goes_on[3]  # it ends where it begins
    good &= not any(moved) and not any(4300 < t < 4700 for t, _ in goes_on[2])  # until then there is what Previous does
    good &= not ran if fits else len(ran) > 70 and 1800 < ran[0] < 2600
    return good, f"{long_[0]:.0f} ms at the beginning, {long_[1]:.0f} after a button, {long_[2]:.0f} where it goes on; {len(ran)} pixels while it rests; ends at {first[3]}"


FREE = 104  # a column where neither the names nor the values of a row have letters


def light(p, y):
    """The light on a row, line by line, and the colour that is least like it: of the letters"""
    return [p[y + i][FREE:FREE + 2] for i in range(21)], max((c for i in range(4, 17) for c in p[y + i][14:-14]), key=lambda c: contrast(c, p[y + 10][FREE]))


def solid(d, theme):
    """The row that is chosen in a film's menu lies in the light of every list, whatever the film shows: the same colours in each of its
    lines, the same letters, and the same glow around it, also at its ends"""
    steps = style(theme, SONGS + "".join(f"shot:{d}/list{k},down,wait:300," for k in range(4)) + "back,wait:300," * 2 + "expect:screen=0,")
    for n, c in COLOURS:
        steps += "play,wait:900,expect:film,m,wait:600," + "".join(f"shot:{d}/{n}{c}{k},down,wait:300," for k in range(4)) + "back,wait:300,back,wait:600,expect:shelf,down,wait:200,"
    r, said = run(copy(once("colours", coloured), d), steps + "gaps:0", NOART=1)
    if r:
        return False, said

    def glow(p, y):
        """How much of it gets to the six lines below, and to the three pixels beside each of its ends, in 16ths: of two pixels each time, as they take turns"""
        below = [p[y + i][FREE:FREE + 2] for i in range(20, 29)]
        two = [[sum(c) / 2 for c in zip(*pair)] for pair in below + [(p[y + 10][x], p[y + 11][x]) for x in (0, 1, 2, -1, -2, -3)]]
        most, none = two[0], two[8]
        k = max(range(3), key=lambda k: most[k] - none[k])
        return [16 * (c[k] - none[k]) / (most[k] - none[k] or 1) for c in two[1:7] + two[9:]]
    lists, bad = [page(d / f"list{k}", 2) for k in range(4)], []
    want, beside = [light(p, 21 + 23 * k) for k, p in enumerate(lists)], [glow(p, 21 + 23 * k) for k, p in enumerate(lists)]
    for b in beside:
        b[-3:] = b[-6:-3]  # at the right edge of the list is the scroll bar
    for n, c in COLOURS:
        for k in range(4):
            p, y = page(d / f"{n}{c}{k}", 2 if n else 0), 21 + 23 * k
            if light(p, y) != want[k]:
                bad.append(f"{c} {k}: the light")
            if [line[14:-14] for line in p[y:y + 21]] != [line[14:-14] for line in page(d / f"{n}lime{k}", 2 if n else 0)[y:y + 21]]:
                bad.append(f"{c} {k}: the film is seen through it")
            if c == "black" and max(abs(a - b) * (1 + (i == 5)) for i, (a, b) in enumerate(zip(glow(p, y), beside[k]))) > .8:  # it has no edge at its end
                bad.append(f"{c} {k}: glow {[round(x, 1) for x in glow(p, y)]}")
    return not bad, f"{len(COLOURS)} films, 4 rows, letters #{bytes(want[0][1]).hex()}, glow {[round(x, 1) for x in beside[0]]}" + f"; wrong: {bad[:4]}" * bool(bad)


def five(d, theme):
    """A film with a choice has a row more in its menu: all are in sight, however the player is held, and in the light of the lists"""
    films = [(with_both(d / f"{n}.avi", sizes, 5, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 9), f"/Videos/{n}.avi") for n, sizes in enumerate((((160, 128), (160, 90)), ((128, 160), (90, 160))))]
    ffmpeg("-f", "lavfi", "-i", "sine=d=2", d / "song.wav")
    steps = style(theme, SONGS + f"shot:{d}/list0,down,wait:300,shot:{d}/list1," + "back,wait:300," * 2 + "expect:screen=0,")
    for n in range(2):
        steps += "play,wait:900,expect:film,m,wait:600," + "".join(f"shot:{d}/{n}{k},down,wait:300," for k in range(5)) + "back,wait:300,back,wait:600,expect:shelf,down,wait:200,"
    r, said = run(card(d / "card.img", films + [(d / "song.wav", f"/Music/{i}.wav") for i in range(4)], "200M", ("-F", "32")), steps + "gaps:0", NOART=1)
    if r:
        return False, said
    want = [light(page(d / f"list{k}", 2), 21 + 23 * k) for k in range(2)]
    bad = [(n, k) for n in range(2) for k in range(5) if light(page(d / f"{n}{k}", 2 if n else 0), 21 + (23 if n else 21) * k) != want[k % 2]]
    return not bad, f"wrong (upright?, row): {bad}" if bad else "both ways, all five"


def phones(d):
    """Films as phones make them are on the shelf, too. They say that they can't be played, and what to do with them"""
    names = "Clip.mov", "Old.3gp", "Phone.mp4"
    for n in names:
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=176x144:d=2", "-f", "lavfi", "-i", "sine=d=2", "-c:v", "mpeg4", "-c:a", "aac", d / n)
    says = "play,wait:900,expect:film,expect:text=Can't play this$,expect:text=Make it ready on the computer first$,expect:text=Delete$,back,wait:600,expect:shelf,"
    r, said = run(card(d / "card.img", [(d / n, "/Videos/" + n) for n in names], "200M", ("-F", "32")),
                  LIST + "".join(f"expect:text={n.split('.')[0]}$,expect:text=Can't play this$," + says + "down,wait:300," for n in names) + "expect:text=Clip$")
    return not r, said


def held_so(f):
    """Which way round the display is held, by the order in which the film's strips came last"""
    x = [x for _, x, _, w, h, _, _ in sent(f) if w == 16 and h == 160][-40:]
    return "left" if sum(b == a - 16 for a, b in zip(x, x[1:])) > 20 else "right" if sum(b == a + 16 for a, b in zip(x, x[1:])) > 20 else "?"


def other_way(d, where):
    """Turned once, the other films are shown so, too, and after switching off"""
    a = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 10, PLAIN)
    img, env = put(d, where, [(a, "/Videos/a.avi"), (a, "/Videos/b.avi")])
    steps = OPEN + "wait:2000,m,wait:300,play,wait:300,back,wait:300,back,wait:500,down,play,wait:3000,power,wait:500,play,wait:3000", OPEN + "wait:3000,gaps:0"
    runs = [run(img, s, BLITLOG=d / str(i), **env) for i, s in enumerate((OPEN + "wait:3000", *steps))]
    held = [held_so(d / str(i)) for i in range(3)]
    return [r for r, _ in runs] in ([0, 3, 0], [0, 0, 0]) and held == ["left", "right", "right"], f"{held}, {runs[2][1]}"


MENU = "m,wait:300,expect:text=Turn$,"
DELETE = MENU + "down,down,down,wait:200,expect:text=Delete$,play,wait:300,expect:text=Are you sure?$,"
THREE = ("Another one.avi", "Der große Ausflug — 日本語 Привет.avi", "Zebra.amv")


def three(d, where):
    a = film(d / "a.avi", (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 22050 -ac 1", 30, PLAIN)
    b = film(d / "b.amv", (160, 128), 18, "-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1225", 30, PLAIN)
    return put(d, where, [(a, "/Videos/" + THREE[0]), (a, "/Videos/" + THREE[1]), (b, "/Videos/" + THREE[2])])


def erase(d, where):
    """The menu's Delete: nothing goes without the question; then the film, and only that, and its room is free again"""
    img, env = three(d, where)
    disk = env.get("BUILTIN", img)
    steps = LIST + "down,play,wait:3000," + DELETE
    r, said = run(img, steps + "play,wait:300,expect:text=Turn$,back,wait:2000,expect:speaker," + DELETE + "back,wait:300,back,wait:1500,gaps:0,expect:speaker", **env)
    if r or names(disk) != sorted(THREE):
        return False, f"called off: {said} {names(disk)}"
    r, said = run(img, steps + "down,wait:200,play,wait:2500,expect:shelf,expect:text=Zebra$,play,wait:2000,expect:film,expect:text=Zebra$,gaps:0", **env)
    if r or names(disk) != sorted((THREE[0], THREE[2])):
        return False, f"{said} {names(disk)}"
    r, said = run(img, LIST + "play,wait:3000," + DELETE + "down,play,wait:2500,expect:shelf,play,wait:2000," + DELETE + "down,play,wait:2500,expect:screen=11,play,wait:1000,expect:screen=1,expect:text=No videos yet", **env)
    whole = subprocess.run(["fsck.fat", "-n", disk], capture_output=True, text=True)
    return not r and not names(disk) and not whole.returncode, f"{said} {names(disk)} {whole.stdout.splitlines()[-1].split(': ')[-1]}"


def not_erased(d):
    """Where nothing can be written there is no Delete, or it says that it did not work"""
    img, env = three(d, "card")
    r, said = run(img, LIST + "play,wait:3000,readonly:1," + DELETE + "down,play,wait:300,expect:text=Can't delete it$,wait:3000,expect:speaker,gaps:0", **env)
    if r or names(img) != sorted(THREE):
        return False, f"{said} {names(img)}"
    _, env = three(d, "own")
    env.pop("BUILTIN_WRITE")
    r, said = run("none", LIST + "play,wait:3000," + MENU + "expect:notext=Delete,down,down,down,wait:200,expect:notext=Delete,play,wait:300,back,wait:2000,expect:speaker,gaps:0", **env)
    return not r, said


# What may happen while a film plays: each with a card, and without one
IN, OUT, W = "ladder:700,wait:900,", "ladder:837,wait:900,", "wait:900,"
FILM, SHELF, SPEAKER, WIRED, QUIET = "expect:film,", "expect:shelf,", "expect:speaker,", "expect:wired,", "expect:quiet,"
AIR, PAIRED = "expect:headphones,", {"BTPAIRED": 1}
NEXT_IS = "expect:text=Next$,expect:text="  # what the shelf says at the end of a film
FROM_HOME = LIST.replace("wait:3500,", "") + "play,wait:1000," + FILM
BLUETOOTH = "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:200," + FROM_HOME.replace("next,", "", 1) + AIR
SONG = "wait:3500,play,wait:400,play,wait:400,play,wait:900,expect:screen=100,expect:speaker,back,wait:300,back,wait:300,back,wait:300,expect:screen=0," + LIST.removeprefix("wait:3500,")
A_SONG = SONG + "play,wait:1000," + FILM + SPEAKER
RADIO = "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:6000,expect:screen=10," + WIRED + "back,wait:300,expect:screen=0," + FROM_HOME.replace("next,", "", 2) + "expect:air=0," + WIRED
SLEEP = "wait:3500," + "next,wait:120," * 5 + "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["sleep"] + "play,wait:300,expect:on=15 min$,back,wait:300,back,wait:850000,back,wait:300," \
    + FROM_HOME.replace("next,next,next,", "prev,prev,")
PLAYS_ON = "wait:3500," + "next,wait:120," * 5 + "play,wait:300,expect:screen=6," + "down,wait:120," * ROW["guard"] + "play,wait:300,expect:text=Unplug: it plays on$,back,wait:300,back,wait:300," \
    + FROM_HOME.replace("next,next,next,", "prev,prev,")
SCENES = {
    "Play": ({}, W + SPEAKER + "play," + W + QUIET + "wait:3000," + QUIET + "play," + W + SPEAKER),
    "headphones in, and out": ({}, IN + WIRED + OUT + QUIET + "wait:3000," + QUIET + "play," + W + SPEAKER),
    "out while it rests": ({}, IN + WIRED + "play,wait:300," + OUT + "wait:3000," + QUIET + "play," + W + SPEAKER),
    "out under the menu": ({}, IN + WIRED + "m," + W + QUIET + OUT + "back,wait:2500," + QUIET + FILM + "play," + W + SPEAKER),
    "out while it winds": ({}, IN + WIRED + "fwd," * 6 + "ladder:837," + "fwd," * 3 + "wait:2500," + QUIET + "play," + W + SPEAKER),
    "out under the power menu": ({}, IN + WIRED + "power," + W + QUIET + OUT + "back,wait:2500," + QUIET + FILM + "play," + W + SPEAKER),
    "the power menu, and back": ({}, "power," + W + QUIET + "back," + W + FILM + SPEAKER + "play,wait:300,power," + W + "back,wait:2000," + FILM + QUIET),
    "switched off in the menu": ({}, "m," + W + "power," + W + "play,wait:3000"),
    "buttons locked": ({}, "power,wait:300,down,play," + W + SPEAKER + "m,wait:300,expect:text=Hold \ue001 to unlock$,expect:notext=Turn,back," + W + FILM + SPEAKER),
    "no buttons for the volume": ({"NOVOL": 1}, "m," * 3 + "wait:200,expect:loud>112," + "down," * 15 + "wait:200,expect:loud<60," + SPEAKER + "play," + W + "m," + W + "expect:text=Turn$,back," + W + QUIET + "play," + W + SPEAKER),
    "the screen while it plays": ({}, "wait:75000,expect:light," + SPEAKER),
    "the screen while it rests": ({}, "play,wait:75000,expect:dark,play," + W + "expect:light," + QUIET + "play," + W + SPEAKER),
    "to the end, and on": ({}, "back," + W + "down,play,wait:19500," + FILM + SPEAKER + "wait:2200," + SHELF + NEXT_IS + "3 Short$,wait:2500," + QUIET + SHELF + "wait:2500," + FILM + SPEAKER
        + "expect:text=3 Short$,wait:4000," + SHELF + NEXT_IS + "5 Last$,wait:6000," + FILM + SPEAKER + "expect:text=5 Last$,wait:3500,forget,wait:1500," + SHELF + "expect:text=5 Last$,expect:notext=Next,wait:9000," + SHELF + QUIET),
    "to the end, and stay": ({}, "back," + W + "down,play,wait:22000," + SHELF + NEXT_IS + "3 Short$,back,wait:300," + SHELF + "expect:text=Videos$,expect:text=3 Short$,wait:9000," + SHELF + QUIET + "play," + W + FILM + SPEAKER),
    "to the end, and on at once": ({}, "back," + W + "down,play,wait:22000," + SHELF + NEXT_IS + "3 Short$,play," + W + FILM + SPEAKER + "expect:text=3 Short$"),
    "to the end, and another one": ({}, "back," + W + "down,play,wait:22000," + SHELF + NEXT_IS + "3 Short$,m,wait:300," + SHELF + "expect:text=Videos$,expect:text=2 Upright$,wait:9000," + SHELF + QUIET),
    "to the end, and headphones out": ({}, IN + "back," + W + "down,play,wait:22000," + SHELF + OUT + "wait:7000," + FILM + QUIET + "play," + W + SPEAKER),
    "to the end, headphones out, and the volume": ({}, IN + "back," + W + "down,play,wait:22000," + SHELF + OUT + "voldn,wait:7000," + FILM + QUIET + "play," + W + SPEAKER),
    "to the end, headphones out, and Play": ({}, IN + "back," + W + "down,play,wait:22000," + SHELF + OUT + "voldn,wait:300,play," + W + FILM + SPEAKER),
    "headphones out, it plays on unheard, and so does what follows": ({}, IN + "back," + W + "down,play,wait:3000," + OUT + FILM + "expect:amp=0,wait:18000," + SHELF + NEXT_IS + "3 Short$,wait:6000," + FILM + "expect:amp=0,"
        + "play," + W + "play," + W + SPEAKER, PLAYS_ON),
    "it cannot be shown": ({}, "back," + W + "down,down,down,wait:300,expect:text=4 Phone$,expect:text=Can't play this$,play," + W + FILM + "expect:text=4 Phone$,expect:text=Can't play this$," + QUIET + "next," + W + FILM + "expect:notext=4 Wrong,"
        "back," + W + SHELF + "down,wait:300,expect:text=4 Wrong$,expect:text=Can't play this$,play," + W + FILM + "expect:text=4 Wrong$,expect:text=Can't play this$," + QUIET + "back," + W + SHELF + "down,play,wait:1200," + FILM + SPEAKER + "expect:text=5 Last$"),
    "its last seconds": ({}, "back," + W + "down,play,wait:3000,next,wait:500,fwd,wait:500," + SPEAKER + "wait:4000," + SHELF + NEXT_IS + "3 Short$"),
    "turned": ({}, "m,wait:300," + "play,wait:300," * 4 + "back," + W + SPEAKER + "back," + W + "play," + W + SPEAKER),
    "a long message over an upright one": ({}, "back," + W + "down,play," + W + FILM + "playflag:2400,wait:2600,expect:text=Hold \ue001 to switch off$," + FILM),
    "after a song": ({}, "back," + W + SHELF + QUIET + "back," + W + "back," + W + "expect:screen=0,expect:playing=0," + QUIET + "play," + W + SPEAKER, A_SONG),
    "after the radio": ({}, OUT + QUIET, RADIO),
    "the radio after it, and again": ({}, IN + "back," + W + "back," + W + "back," + W + "expect:screen=0,next," + W + "play,wait:6000,expect:screen=10,expect:air=3," + WIRED + "back,wait:300,expect:sel=2,"
        "next,wait:300,play,wait:300,play,wait:500,play,wait:1000,expect:air=0," + FILM + WIRED),
    "an alarm in between": ({"CLOCK": "2026-12-29 06:59:50" + chip("2026-12-29 07:00", 0)}, "wait:8000,expect:rings=1,expect:screen=12,m,wait:9000,expect:rings=0," + FILM + QUIET + "play," + W + SPEAKER),
    "the sleep timer, and a key": ({}, "wait:28500,expect:text=Any button: stay on$,wait:6000,expect:loud<120,down,wait:300,expect:loud>139,wait:30000," + FILM + SPEAKER, SLEEP),
    "the sleep timer, off": ({}, "wait:55000,off:5," + LIST + "play,wait:1000,expect:text=Start over$," + FILM + SPEAKER, SLEEP),
    "it cannot be read": ({"NOPROGRAM": 1}, "expect:screen=11,expect:text=Can't open: try again$," + QUIET + "set:NOPROGRAM=,play," + W + SHELF + "play," + W + FILM + SPEAKER, LIST),
    "it cannot be read, but the shelf": ({}, f"set:NOPROGRAM={10 + APP['videos']},play," + W + SHELF + "expect:text=Can't open: try again$," + QUIET + "set:NOPROGRAM=,play," + W + FILM + SPEAKER, LIST),
    "the shelf, an alarm": ({"CLOCK": "2026-12-29 06:59:50 07:00 2"}, "down,wait:9000,expect:rings=1,expect:screen=12,m,wait:9000,expect:rings=0," + SHELF + "expect:text=2 Upright$," + QUIET + "play," + W + FILM + SPEAKER, LIST),
    "what follows, an alarm": ({"CLOCK": "2026-12-29 06:59:47 07:00 2"}, "down,wait:200,down,wait:200,play,until:shelf," + NEXT_IS + "5 Last$,until:rings=1,expect:screen=12,wait:1500,m,wait:9000,expect:rings=0," + SHELF + "expect:text=5 Last$,"
        "expect:notext=Next," + QUIET + "play," + W + FILM + SPEAKER, LIST),
    "the shelf, Now playing over it": ({"REDRAW": 1}, "playflag:1300,wait:2400,back," + W + SHELF + "expect:text=Videos$,wait:4000,", SONG),
    "the shelf in the dark": ({}, "down,wait:75000,expect:dark,down,wait:300,expect:light," + SHELF + "expect:text=2 Upright$,wait:900,down,wait:300,expect:text=3 Short$,play," + W + FILM + SPEAKER, LIST),
    "the shelf, the power menu": ({}, "down," + W + "power," + W + "expect:text=Power off$,back," + W + SHELF + "expect:text=2 Upright$,wait:3000,play," + W + FILM + SPEAKER, LIST),
    "the shelf, buttons locked": ({}, "down," + W + "power,wait:300,down,play," + W + SHELF + "down,wait:300,expect:text=Hold \ue001 to unlock$," + SHELF + "expect:text=2 Upright$", LIST),
    "the shelf, headphones away": (PAIRED, "back," + W + SHELF + "btaway:1,wait:4000," + SHELF + QUIET + "play," + W + FILM + QUIET + "play," + W + "expect:screen=7,back," + W + FILM + "back," + W + SHELF + "down,wait:300,expect:text=2 Upright$"),
    "a part of the shelf cannot be read": ({}, "set:NOPART=1,down," + W + "expect:screen=11,expect:text=Can't open: try again$,set:NOPART=,play," + W + SHELF + "play," + W + FILM + SPEAKER, LIST),
    "its decoder cannot be read": ({"NOPART": "FILM"}, SHELF + "expect:text=Can't show this file$," + QUIET + "set:NOPART=,play,wait:1000," + FILM + SPEAKER, LIST + "play,wait:900,"),
    "Bluetooth": (PAIRED, AIR + "volup,wait:300," + AIR + "btkey:46,wait:400," + QUIET + "btkey:44,wait:600," + AIR + "btkey:4b,wait:900," + AIR + "btkey:4c,wait:900," + AIR + FILM),
    "Bluetooth, lost and back": (PAIRED, "btdrop,wait:300," + QUIET + "expect:text=Connection lost$,wait:2500,expect:text=Reconnecting$,wait:4000,expect:bt=5," + AIR + FILM),
    "Bluetooth, lost while it rests": (PAIRED, "play,wait:300,btdrop,wait:6000,expect:bt=5," + QUIET + "play," + W + AIR),
    "Bluetooth, lost under the menu": (PAIRED, "m,wait:300,btdrop,wait:6000,expect:bt=5,back,wait:1500," + AIR),
    "Bluetooth, away under the menu": (PAIRED, "m,wait:300,btaway:1," + W + "back,wait:2500," + QUIET + "btaway:0,wait:30000,expect:bt=5," + AIR),
    "Bluetooth, away: the speaker": (PAIRED, "btaway:1," + W + QUIET + "play," + W + "expect:screen=7,down,play,wait:1200," + FILM + SPEAKER),
    "Bluetooth, away: Back": (PAIRED, "btaway:1," + W + "play," + W + "expect:screen=7,expect:text=The video waits$,back," + W + FILM + QUIET + "back," + W + SHELF + "btaway:0,wait:9000," + QUIET),
    "Bluetooth, away for good": (PAIRED, "btaway:1,wait:580000," + QUIET + "expect:screen=7,down,play,wait:1200," + FILM + SPEAKER),
}


def scene(d, name, where):
    """What happens to a film that plays"""
    env, steps, *begin = SCENES[name]

    def make(f):
        wide, up, short = (film(d / f"{i}.avi", size, 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", secs, PLAIN) for i, (size, secs) in enumerate((((160, 128), 130), ((128, 160), 20), ((160, 120), 4))))
        wrong, song = d / "3.avi", d / "song.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=d=60", song)
        ffmpeg("-f", "lavfi", "-i", "testsrc2=d=1:s=160x120", "-c:v", "mpeg4", wrong)
        files = [(wide, "/Videos/1 Wide film.avi"), (up, "/Videos/2 Upright.avi"), (short, "/Videos/3 Short.avi"), (wrong, "/Videos/4 Phone.mkv"), (wrong, "/Videos/4 Wrong.avi"), (short, "/Videos/5 Last.avi"),
                 (song, "/Music/Song.wav")]
        card(f, files, "200M", ("-F", "32")) if where == "card" else own(f, files)
    f = copy(once("scene " + where, make), d)
    img, more = (f, {}) if where == "card" else ("none", {"BUILTIN": f, "BUILTIN_WRITE": 0})
    begin = begin[0] if begin else BLUETOOTH if "BTPAIRED" in env else OPEN + "wait:1000," + FILM
    r, said = run(img, begin + steps.strip(",") + ("" if "off" in name else ",gaps:0"), **more, **env)
    return not r and (name != "switched off in the menu" or "POWER OFF" in said), said


def trouble(d, seed, runs=14):
    """The card pulled out, exchanged, slow, or failing, at any moment of a film that is long enough: however far it is wound here, it does not end"""
    rnd = random.Random(SEED * 1000 + seed)
    a = once("long.avi", lambda f: film(f, (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 130, PLAIN))
    b = once("b.amv", lambda f: film(f, (160, 128), 18, "-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1225", 20, PLAIN))
    both = once("long both.avi", lambda f: with_both(f, ((160, 128), (160, 90)), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 130, PLAIN))
    # half of the cards have clusters of 32 KB, as those in shops: then much is read at once, and nothing below FatFs tries that a second time
    clusters = (("-F", "32"), ("-F", "16", "-s", "64"))[seed // 2 % 2]
    first = once(f"first {seed % 4}", lambda f: card(f, [((a, both)[seed % 2], "/Videos/A.avi"), (b, "/Videos/B.amv")], "200M", clusters))
    other = copy(once("other", lambda f: card(f, [(b, "/Videos/Another.amv")], "200M", ("-F", "32"))), d)
    keys, off = ("next", "prev", "play,wait:200,play", "fwd,fwd,fwd", "m,wait:100,back", "down"), "power,wait:900,play,wait:3000"
    again = "unless:shelf,play,wait:900,expect:shelf,play,wait:2500,expect:film,expect:speaker"  # Videos, the film
    for i in range(runs):
        img = copy(first, d)
        steps = OPEN + (TO_WHOLE if seed % 4 == 1 else "") + f"wait:{rnd.randrange(3000)}," + "".join(f"{rnd.choice(keys)},wait:{rnd.randrange(700)}," for _ in range(rnd.randrange(4)))
        what, env = rnd.randrange(7), {"SECTOR": rnd.choice((300, 1000, 3000)), "STALL": rnd.choice((0, 0, 250))}
        if what == 0:  # out for long: said in the list; back in: it plays again
            steps += f"cardout,wait:{rnd.randrange(4000, 9000)},expect:screen=11,expect:quiet,cardin,wait:5000," + again
        elif what == 1:
            steps += f"cardout,wait:{rnd.randrange(1500)},cardin,wait:5000"
        elif what == 2:
            steps += f"card:{other},wait:9000," + again
        elif what == 3:  # a single error: it goes on
            steps += f"once:{rnd.randrange(1, 12)},wait:6000,expect:film"
        elif what == 4:
            steps += f"err:{rnd.randrange(5, 60)},wait:{rnd.randrange(12000)},err:0,wait:3000"
        elif what == 5:
            steps += "err:1,wait:12000,expect:screen=11,err:0,wait:3000"
        else:
            steps += "".join(f"cardout,wait:{rnd.randrange(900)},{rnd.choice(keys)},cardin,wait:{rnd.randrange(900)}," for _ in range(5)) + "wait:5000"
        r, said = run(img, steps + "," + off, **env)
        if r or not ("POWER OFF" in said or "REBOOT STOCK" in said):  # Play twice where there are no videos: it is ready for copying
            return False, f"{steps[len(OPEN):]} {env}: {said}"
    return True, f"{runs} times"


def shortened(f, to, pictures, listed, full):
    """The film up to this picture, with a list that ends before that one. full: with nothing behind it, the file stays as long as it was"""
    b = f.read_bytes()
    movi, end = b.index(b"movi"), b.rindex(b"idx1")
    places = list(struct.iter_unpack("<4sIII", b[end + 8:]))
    at = [i for i, x in enumerate(places) if x[0] == b"00dc"]
    stop = movi + places[at[pictures]][2]
    part = lambda name, data: name + struct.pack("<I", len(data)) + data
    new = b[8:movi - 8] + part(b"LIST", b[movi:stop]) + part(b"idx1", b[end + 8:][:16 * at[listed]])
    to.write_bytes(part(b"RIFF", new + part(b"JUNK", bytes(len(b) - len(new) - 16)) if full else new))
    return to


OTHERS = {  # what the other card has under the name of the film: pictures, how many of them are in the list, as long as the first
    "3 s": (60, 60, False), "no picture": (0, 0, False), "1 picture": (1, 1, False), "2 pictures": (2, 2, False),
    "no picture, as long": (0, 0, True), "1 picture, as long": (1, 1, True), "2 pictures, as long": (2, 2, True),
    "its list ends early": (780, 40, True), "a longer one": None, "an empty file": b"", "nothing": 0,
}


def another(d, what, runs=9):
    """The card exchanged at once, at any moment, for one that has another film under this name"""
    rnd = random.Random(SEED)
    a = once("a.avi", lambda f: film(f, (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 40, PLAIN))
    first, other, b = once("a card", lambda f: card(f, [(a, "/Videos/a.avi")], "200M", ("-F", "32"))), OTHERS[what], d / "b.avi"
    if other is None:
        film(b, (160, 90), 25, MJPEG, "-c:a pcm_s16le -ar 22050 -ac 2", 60, PLAIN)
    elif other:
        shortened(a, b, *other)
        assert (b.stat().st_size == a.stat().st_size) == other[2], "its size"
    else:
        b.write_bytes(b"")
    (d / "other").mkdir()
    img = card(d / "b", [(b, "/Videos/a.avi" if other != 0 else "/Videos/b.avi")], "200M", ("-F", "32"))
    ways = ("wait:10714,{now},m,wait:129,play,wait:2958,play", "wait:{a},{now},{k[0]},wait:{b},{k[1]},wait:{c},{k[2]}",
            # saved is 1 s after the last key, and what lies over the picture is drawn again after 1 s, too
            "wait:{a},m,wait:{c},{now},down", "wait:{a},m,wait:{c},down,wait:{b},{now}", "wait:{a},play,wait:{c},{now},m", "wait:{a},swap:1={other},m,wait:{b},down")
    for i in range(runs):
        way, to, ms = ways[i % len(ways)], copy(img, d / "other"), rnd.randrange
        steps = way.format(now=f"card:{to}", other=to, a=3500 + ms(4000), b=ms(300), c=600 + ms(900), k=rnd.choices(("play", "m", "next", "prev", "fwd,fwd", "power"), k=3))
        steps += ",wait:5000,"
        if "k[" not in way and not (other and other[2]):  # it is seen that this is another one
            steps += "unless:shelf,back,wait:900,expect:shelf,play,wait:2500,"
        # Back and then M lock the buttons, and so does the power menu if it is left open there: then the next time unlocks them, and the one after it switches off
        r, said = run(copy(first, d), OPEN + steps + "power,wait:900,play,wait:3000," * 3)
        if r or "POWER OFF" not in said:
            return False, f"{steps}: {said}"
    return True, f"{runs} times"


def noticed(d):
    """The card is pulled out while one of its files is on show, and card_tick() is not the first to notice: a button asks for another film of
    the folder, or a song that lies on it is next. The program is closed all the same, and all is there again with the card"""
    bad, photo = d / "bad.avi", d / "p.jpg"
    bad.write_bytes(b"RIFF" + bytes(3000))
    ffmpeg("-f", "lavfi", "-i", "testsrc2=d=1:s=320x240", "-frames:v", "1", photo)
    for name, secs in ("A", 14), ("B", 20):
        ffmpeg("-f", "lavfi", "-i", f"sine=d={secs}:r=22050", d / f"{name}.wav")
    (d / "new").mkdir()
    img = card(d / "new/card", [(bad, "/Videos/a.avi"), (bad, "/Videos/b.avi"), (photo, "/Photos/p.jpg"), (photo, "/Photos/q.jpg"),
                            (d / "B.wav", "/Music/B.wav")], "200M", ("-F", "32"))
    env, out = own(d / "new/own", [(d / "A.wav", "/Music/A.wav")]), "cardout,"
    song = "wait:3500,play,wait:400,play,wait:400,play,wait:900,expect:playing=1," + "back,wait:200," * 3
    photos = LIST.removeprefix("wait:3500,").replace("next,wait:120," * ENTRY["videos"], "next,wait:120," * ENTRY["photos"])
    back = "wait:2800,expect:screen=11,cardin,wait:4000,play,wait:600,expect:shelf,expect:text=a$,down,wait:200,expect:text=b$"
    scenes = [OPEN + f"wait:900,expect:film,{out}{key}{back}" for key in ("", "next,", "prev,", "m,", "back,")]
    scenes += [LIST + f"wait:{ms},expect:shelf,{out}{key}{back}" for key in ("", "play,", "down,", "m,", "next,") for ms in (0, 900)]
    scenes += [song + photos + f"play,wait:{t},expect:screen=12,{out}wait:4500,expect:screen=1" for t in range(9400, 11200, 200)]  # until the second song
    for steps in scenes:  # each with storages on which nothing is kept yet
        r, said = run(copy(img, d), steps, REDRAW=1, **{**env, "BUILTIN": copy(env["BUILTIN"], d)})
        if r:
            return False, f"{steps}: {said}"
    return True, f"{len(scenes)} scenes"


def grey(d):
    """Pictures without colours may say what they like about how these are packed: nothing is worked out anew for each"""
    def one_part(packed):
        def change(name, data, n):
            if name != b"00dc":
                return data
            o = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("L").save(o, "JPEG", quality=85)
            return o.getvalue().replace(b"\1\1\x11\0\xff", b"\1\1" + packed + b"\0\xff", 1)
        return change
    a, sizes = film(d / "a.avi", *FILMS["grey.avi"][:4], 12), []
    for packed in (b"\x11", b"\x22"):
        b = rebuilt(a, d / "b.avi", one_part(packed))
        r, said = run(card(d / "card.img", [(b, "/Videos/a.avi")], "200M", ("-F", "32")), OPEN + "wait:11000,gaps:0", BLITLOG=d / "film", **FAST)
        if r or b"\1\1" + packed + b"\0\xff" not in b.read_bytes():
            return False, said
        sizes.append((d / "film").stat().st_size)
    return sizes[0] == sizes[1] > 1000000, f"{sizes[0]} and {sizes[1]} bytes to the display"


def monkey(d, seed, n=500):
    """Any key at any moment, films deleted, headphones in and out, Bluetooth lost, battery and USB; every other time without a card"""
    rnd = random.Random(SEED * 1000 + seed)
    kinds = [once(f"kind {i}.{'amv' if 'amv' in v else 'avi'}", lambda f: film(f, size, fps, v, s, secs, PLAIN)) for i, (size, fps, v, s, secs) in enumerate((
        ((160, 128), 25, MJPEG, "-c:a adpcm_ima_wav -ac 2", 20), ((128, 160), 15, MJPEG, "-c:a pcm_s16le -ar 22050 -ac 1", 3), ((320, 240), 15, MJPEG, "-c:a pcm_u8 -ar 11025 -ac 1", 6),
        ((160, 120), 18, "-c:v amv -pix_fmt yuvj420p -strict -1", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1225", 9)))]
    kinds.append(once("kind 4.avi", lambda f: without_list(kinds[0], f)))
    kinds += [once("kind 5.avi", lambda f: with_both(f, ((160, 128), (160, 90)), 24, MJPEG, "-c:a adpcm_ima_wav -ac 2", 15, PLAIN))] * 3
    (d / "5.avi").write_bytes(b"RIFF" + rnd.randbytes(3000))
    files = [(f, f"/Videos/{i:02} {'Ein langer Name — 日本語 ' * (i % 4)}{f.suffix}") for i in range(24) for f in [rnd.choice(kinds + [d / "5.avi"])]]
    img, env = put(d, "own" if seed % 2 else "card", files)
    keys = "1,1,2,2,3,3,3,4,4,4,4,6,6,6,6,8,9,10,10,11,11,5,5" + ",7" * (seed % 3 == 0)
    r, said = run(img, OPEN + f"rand:{n},wait:3000,expect:light", SEED=SEED * 1000 + seed, KEYS=keys, EVENTS=1, REDRAW=1, BTPAIRED=seed % 3, NOVOL=int(seed % 5 == 0), KEPT=d / "kept", **env)
    return not r or any(x in said for x in ("POWER OFF", "REBOOT", "USB")) and "FAILED" not in said and "ERROR" not in said, said


# ---- the shelf ----
def nearest(shot, f, rows=(34, 84), way=2):
    """The picture of a film on the shelf: which of the film's pictures it is, as ffmpeg decodes them, as large as the display and cut off at two
    sides: how far into the film, 0 to 1, and how far its colors are off, on average. rows: where nothing lies over it; way: as for page()"""
    im = Image.frombytes("RGB", (128, 160), Path(shot).read_bytes()[-128 * 160 * 3:])
    im = im if way == 2 else im.transpose((Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270)[way])
    (w, h), high, size = im.size, rows[1] - rows[0], 3 * im.width * (rows[1] - rows[0])
    is_ = im.crop((0, rows[0], w, rows[1]))
    look = f"scale=trunc(max({w}\\,{h}*iw/ih)/2)*2:trunc(max({h}\\,{w}*ih/iw)/2)*2:flags=bicubic,crop={w}:{h},crop={w}:{high}:0:{rows[0]}"
    raw = ffmpeg("-i", f, "-map", "0:v:0", "-vf", look, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    off = [sum(ImageStat.Stat(ImageChops.difference(is_, Image.frombytes("RGB", (w, high), raw[i:i + size]))).mean) / 3 for i in range(0, len(raw), size)]
    best = off.index(min(off))
    return best / len(off), off[best]


def on_shelf(d, where):
    """A film is its picture, whatever made it: something from behind its first tenth, as large as the display, upright and in its colors. And how long it is"""
    films = [(name, lambda f, k=k: film(f, *k[:4], 12)) for name, k in FILMS.items()] + [
        ("both kinds.avi", lambda f: with_both(f, ((160, 128), (160, 90)), 24, MJPEG, "-c:a adpcm_ima_wav -ac 2", 12)),
        ("no list.avi", lambda f: without_list(film(d / "x.avi", (160, 128), 25, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12), f))]
    worst = 0, ""
    for name, make in films:
        make(d / name)
        img, env = put(d, where, [(d / name, "/Videos/" + name)])
        r, said = run(img, LIST + f"wait:400,expect:shelf,expect:text=0:{11 if '.amv' in name else 12}$,shot:{d / 'shot'}", **env)
        at, off = (0, 0) if r else nearest(d / "shot", d / name)
        if r or not (.09 < at < .2 and off < 9):
            return False, f"{name}: a picture from {at:.0%} of the film, {off:.1f} off {said}"
        worst = max(worst, (off, name))
    return True, f"{len(films)} films, at most {worst[0]:.1f} off ({worst[1]})"


def moves(d):
    """Who looks at a film for more than a second sees it move, as fast as it plays, for eight seconds; then it is as before. A key is answered at once
    meanwhile. Nothing moves beside a song, nor if the card is so slow that keys would have to wait for it"""
    secs = 60
    a, b = (film(d / f"{x}.avi", (160, 128), 20, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", secs) for x in "ab")
    ffmpeg("-f", "lavfi", "-i", "sine=d=60", d / "song.wav")
    img, said = card(d / "card.img", [(a, "/Videos/a.avi"), (b, "/Videos/b.avi"), (d / "song.wav", "/Music/song.wav")], "200M", ("-F", "32")), []
    for n, (begin, env) in enumerate(((LIST, {}), ("wait:3000," + LIST, {"SECTOR": 4000}), (SONG, {}))):  # with a slow card the start takes longer, too
        steps = "".join(f"wait:{ms},shot:{d}/{i}," for i, ms in enumerate((600, 2000, 2000, 2000, 6000)))
        r, out = run(img, begin + steps + "down,wait:3000,forget,m,wait:200,expect:text=a$,expect:prompt<100,gaps:0", **env)
        if r:
            return False, f"{n}: {out}"
        said.append([round(at * secs, 1) for at, off in (nearest(d / str(i), a) for i in range(5)) if off < 9])
    (still, one, two, three, after), *others = said
    good = still == after and .7 < one - still < 2 and all(1.9 < y - x < 2.25 for x, y in ((one, two), (two, three))) and all(len(x) == 5 and len(set(x)) == 1 for x in others)
    return good, f"seconds of the film: {said[0]}; from a slow card {said[1]}; beside a song {said[2]}"


def left_there(d, where):
    """A film that was left says from where it goes on, and how long it is, and its picture is from there; and it does go on there. It is what is chosen when
    Videos is opened again"""
    fps, secs = 20, 60
    a, b = numbered(d / "a.avi", 22050, secs, fps), film(d / "b.avi", (160, 128), fps, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 20)
    name = "C" if where == "card" else "C " + "Видео из отпуска " * 7
    img, env = put(d, where, [(b, "/Videos/B.avi"), (a, f"/Videos/{name}.avi"), (b, "/Videos/D.avi")])
    r, said = player(img, LIST + f"expect:text=B$,down,wait:300,expect:text=C,play,wait:25000,back,wait:900,texts,shot:{d / 'a'},back,wait:500,expect:screen=11,play,wait:900,expect:text=C,texts,"
                     "down,wait:900,expect:text=D$,texts,m,wait:900,play,wait:2000,gaps:0", BLITLOG=d / "log", **env)
    if r:
        return False, said[-700:]
    words = [re.findall(r"\|(\d+:\d\d(?: of \d+:\d\d)?)(?=\|)", t)[-1:] for t in re.findall("^texts (.*)", said, re.M)]
    v = sync(d / "log", 22050, fps)
    goes_on = next(y[1] for x, y in zip(v, v[1:]) if y[1] < x[1] - 20) / fps
    to = words[0] and re.fullmatch("(.*):(.*) of 1:00", words[0][0])
    at, off = nearest(d / "a", a, (34, 60))
    good = to and words == [words[0], words[0], ["0:20"]] and -.1 < goes_on - int(to[1]) * 60 - int(to[2]) < 1.1 and off < 12 and 2 < at * secs - goes_on < 4
    return bool(good), f"{words}, it goes on at {goes_on:.1f} s; the picture is from {at * secs:.1f} s, {off:.1f} off"


def left_in_a_long_one(d):
    """A film of two hours that was left after more than one: its line has room for both times"""
    f = d / "a.avi"
    ffmpeg("-f", "lavfi", "-i", "testsrc=s=48x32:r=1", "-t", 2 * 3600 + 3 * 60 + 4, *MJPEG.split(), "-an", f)
    r, said = run(card(d / "card.img", [(f, "/Videos/A long film.avi")]), OPEN + "wait:900," + "next,wait:25," * 503 + "wait:2500,back,wait:1500,texts")
    line = re.search(r"\|(1:2\d:\d\d\W+2:03:04)\|", said)
    return not r and bool(line), line[1] if line else said


def each_card(d):
    """If nothing can be written in the player, each card knows its own films. What it says counts as soon as that card is in, also while the shelf is on show or a
    film of the player's own plays. And it goes on to know them, though the card before it has fifteen that were watched"""
    f = film(d / "a.avi", (160, 128), 5, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 30, PLAIN)
    full = [(knowing(d / "full", [(1001 + i, 4096, 60, 90000) for i in range(15)]), "/A02OS.VID")]
    mine = {"BUILTIN": own(d / "own.img", [(f, "/Videos/M.avi")], ())["BUILTIN"]}
    one, two = card(d / "one", [(f, "/Videos/A.avi")], "200M", ("-F", "32"), full), card(d / "two", [(f, f"/Videos/B{i}.avi") for i in range(4)], "200M", ("-F", "32"))
    now, said = d / "now", []
    now.mkdir()

    def known(img):
        b = subprocess.run(["./sim", img, "get", "/A02OS.VID"], cwd=HERE, env=ENV, check=True, capture_output=True).stdout
        return {x for x in struct.unpack_from("<60I", max((b[:512], b[512:]), key=lambda s: struct.unpack_from("<2I", s)[1]), 12)[::4] if x}
    r, out = run(two, LIST + "wait:900,play,wait:14000,back,wait:900," + "down,wait:900,play,wait:14000,back,wait:900," * 2 + "gaps:0")
    if r or len(known(two)) != 3:
        return False, f"{known(two)}: {out}"
    for what, env, steps in (
            ("while the shelf is on show", mine, LIST + "wait:900,{other}expect:text=B0$,expect:text=* of 0:30$," + "down,wait:900," * 3 + "expect:text=B3$,play,wait:14000,back,wait:900,"),
            ("from More", {}, LIST + "wait:900,back,wait:500,{other}play,wait:900,expect:text=B2$,expect:text=* of 0:30$,down,wait:900,play,wait:14000,back,wait:900,"),
            ("while another film plays", mine, LIST + "wait:900,down,wait:900,expect:text=M$,play,wait:5000,{other}wait:3000,back,wait:900,")):
        copy(two, now)
        r, out = run(copy(one, now), steps.format(other=f"card:{now / 'two'},wait:6000,") + "texts,gaps:0", **env)
        lost = known(two) - known(now / "two")
        said.append(f"{what}: {out if r else ''}{f' {len(lost)} of 3 forgotten' if lost else ''}" if r or lost else "")
    return not any(said), "; ".join(x for x in said if x) or "all that they know is there, and stays"


def unanswered(d):
    """The file with the places does not answer while the shelf and a film are opened: what it knows is not replaced by what little is known without it"""
    f, old = film(d / "a.avi", (160, 128), 5, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 90, PLAIN), d / "fifteen"
    knowing(old, [(1001 + i, 4096, 60, 90000) for i in range(15)])
    img, now, said = card(d / "unanswered", [(f, "/Videos/A.avi")], "200M", ("-F", "32"), [(old, "/A02OS.VID")]), d / "now", []
    now.mkdir()
    with open(img, "rb") as i, mmap.mmap(i.fileno(), 0, access=mmap.ACCESS_READ) as m:
        at = m.find(old.read_bytes()[:512]) // 512
    for what, again, left in ("for a moment", "badsector:0,", 14), ("for good", "", 15):
        one = copy(img, now)
        r, out = run(one, f"badsector:{at}," + OPEN + "wait:5000," + again + "wait:55000,back,wait:900,texts,gaps:0")
        b = subprocess.run(["./sim", one, "get", "/A02OS.VID"], cwd=HERE, env=ENV, check=True, capture_output=True).stdout
        known = struct.unpack_from("<60I", max((b[:512], b[512:]), key=lambda s: struct.unpack_from("<2I", s)[1]), 12)[::4]
        there = len({1001 + i for i in range(15)} & set(known))
        said.append(f"{what}: {out if r else ''} {there} of 15 are left" if r or there != left else "")
    return not any(said), "; ".join(x for x in said if x) or "all that it knows is there, and stays"


def dark(d, where):
    """The film is black behind its first tenth, and where it was left: its picture is what comes after that, once it is light. One that stays black
    has that, and it does not take long to find out"""
    secs, fps, usual = 60, 20, "mjpeg -q:v 4 -huffman default -vf "
    a = numbered(d / "a.avi", 8000, secs, fps, "pcm_u8", video=usual + r"fade=out:st=2:d=1:enable='lt(t\,9)',fade=in:st=22:d=1:enable='gt(t\,9)'")
    b = numbered(d / "b.avi", 8000, secs, fps, "pcm_u8", video=usual + "fade=out:st=1:d=1")
    seen = []
    for f, again in (a, ""), (a, "play,wait:15000,back,wait:500,expect:text=0:12 of 1:00$,"), (b, ""):
        img, env = put(d, where, [(f, "/Videos/a.avi")])
        r, out = run(img, LIST + f"{again}wait:600,expect:shelf,shot:{d / 'shot'},gaps:0", **env)
        if r:
            return False, out
        seen.append(nearest(d / "shot", f))
    return all(23 < at * secs < 24.5 and off < 12 for at, off in seen[:2]) and seen[2][1] < 2, f"pictures from {[round(at * secs, 1) for at, _ in seen]} s, {[round(off, 1) for _, off in seen]} off"


def piles(d):
    """A folder is a pile, and on it lies the film that goes on there. What was said of a film is not said of a folder. The only folder is not worth a page"""
    a, b = numbered(d / "a.avi", 8000, 40, 10, "pcm_u8", False), film(d / "b.avi", (160, 128), 20, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12)
    img, _ = put(d, "card", [(b, "/Videos/one/a.avi"), (a, "/Videos/one/b.avi")] + [(b, f"/Videos/two/{x}.avi") for x in "cde"])
    one, two = "expect:text=one$,expect:text=2 videos$,expect:notext=0:,", "expect:text=two$,expect:text=3 videos$,expect:notext=0:,"
    r, said = run(img, LIST + f"wait:500,{one}shot:{d / '0'},down,wait:500,{two}down,wait:300,{one}play,wait:500,expect:text=one$,expect:text=a$,expect:text=0:12$,down,play,wait:20400,back,wait:500,"
                  f"expect:text=one$,expect:text=b$,expect:text=0:17 of 0:40$,back,wait:500,{one}shot:{d / '1'},down,wait:500,{two}m,wait:300,play,wait:500,expect:text=b$,expect:text=0:17 of 0:40$,"
                  "back,wait:300,back,wait:300,expect:screen=11,gaps:0")
    if r:
        return False, said
    seen = [nearest(d / str(i), f, (40, 84)) for i, f in enumerate((b, a))]
    img, _ = put(d, "card", [(b, "/Videos/one/a.avi"), (b, "/Videos/one/b.avi")])
    r, said = run(img, LIST + "expect:text=one$,expect:text=a$,down,wait:300,expect:text=b$,play,wait:900,expect:film,back,wait:500,expect:shelf,expect:text=b$,back,wait:500,expect:screen=11,play,wait:900,expect:text=b$,gaps:0")
    return not r and .09 < seen[0][0] < .2 and 19 < seen[1][0] * 40 < 22 and max(off for _, off in seen) < 12, f"pictures from {seen[0][0]:.0%} and {seen[1][0] * 40:.1f} s, {[round(off, 1) for _, off in seen]} off; {said}"


def hollow(d):
    """Folders with nothing in them say so, and stay where they are whatever is pressed, also if there is no other one"""
    a = film(d / "a.avi", (160, 128), 20, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12)
    empty, still = "expect:shelf,expect:text=0 videos$,", "expect:shelf,expect:prompt<100,"
    ways = {("Videos/Only",): f"{empty}expect:text=Only$,play,wait:500,{empty}expect:text=Only$,wait:3000,play,wait:500,{still}{empty}back,wait:500,expect:screen=11",
            ("Videos/A", "Videos/C", "Videos/D/Deep"): f"{empty}down,wait:500,expect:text=1 video$,down,play,wait:500,{empty}expect:text=C$,down,wait:500,expect:text=D$,expect:notext= video,"
                                                       f"play,wait:500,{empty}expect:text=Deep$,play,wait:500,{still}{empty}expect:text=Deep$,back,wait:500,expect:text=D$,back,wait:500,expect:screen=11"}
    for folders, steps in ways.items():
        img, _ = put(d, "card", [(a, "/Videos/B/a.avi")] if len(folders) > 1 else [(a, "/Music/a.avi")])
        for x in ("Videos",) * (len(folders) == 1) + folders:
            for part in [x.rsplit("/", 1)[0]] * x.count("/Deep") + [x]:
                subprocess.run(["mmd", "-i", img, "::" + part], check=True, env=ENV)
        r, said = run(img, LIST + steps + ",gaps:0")
        if r:
            return False, f"{folders}: {said}"
    return True, said


def flying(d, us, soon):
    """A held button flies past sixty films: each says its name and its number at once, and has its picture as soon as nothing is held. Next and
    Previous lead to where another letter begins"""
    a = film(d / "a.avi", (160, 128), 20, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12)
    names = [f"{c}{n} {'with a name that needs two lines' * (n % 3 == 1)}".strip() for c in "ABCDEF" for n in range(10)]
    img = card(d / "card.img", [(a, f"/Videos/{x}.avi") for x in names])
    fly = lambda key, ms: f"forget,ladder:{key},wait:{ms},expect:prompt<{soon},expect:text="
    steps = "wait:3000," + LIST + "expect:text=A0$,wait:500," + fly(400, 1000) + f"7 of 60$,expect:text=A6$,shot:{d / 'flies'},ladder:837,wait:900,shot:{d / 'rests'},m,wait:300,"
    steps += "prev,wait:300,expect:text=A0$,"
    steps += "".join(f"next,wait:400,expect:text={c}0$,expect:prompt<{soon + 100}," for c in "BCDEFA") + "prev,wait:400,expect:text=F9$," + "".join(f"prev,wait:400,expect:text={c}0$," for c in "FEDCBA")
    steps += "prev,wait:300,m,wait:300,expect:text=F8$,prev,wait:300,expect:text=F0$," + "m,wait:300," * 3 + "expect:text=E7,prev,wait:300,expect:text=E0$,"
    steps += "forget,ladder:300,until:text=1 of 60$,ladder:837,wait:900,gaps:0"  # with larger steps after a while. It stops there once
    r, said = run(img, steps, SECTOR=us)
    if r:
        return False, said
    at, off = nearest(d / "rests", a)
    return .09 < at < .2 and off < 9, f"the picture is from {at:.0%}, {off:.1f} off; {said}"


def passing(d, us, soon, many=0):
    """While the picture of a film is looked for, each key is answered at once, wherever that search has got to, and a song from the same card goes on.
    One film has 4 GB and nothing where its picture should be, the beginning of another one never ends. Many files may lie beside the folders"""
    rnd, a = random.Random(SEED), film(d / "a.avi", (160, 128), 25, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12)
    ffmpeg("-f", "lavfi", "-i", "sine=d=200", d / "song.wav")
    (d / "c.avi").write_bytes(b"RIFF" + bytes(4) + b"AVI " + (b"JUNK" + struct.pack("<I", 9000) + bytes(9000)) * 700)
    (d / "b.avi").write_bytes(a.read_bytes())
    (d / "x").write_bytes(b"")
    img = four_gb(a, d / "card.img", "/Videos/A.AVI", 4096, [(d / "b.avi", "/Videos/B.avi"), (d / "c.avi", "/Videos/C.avi"), (d / "song.wav", "/Music/Song.wav"),
                                                              *((d / "x", f"/{i} {'with a long name ' * 3}.txt") for i in range(many))])
    steps, at = SONG + "until:text=A$,back,wait:900,play,wait:250,forget,back,wait:600,expect:screen=11,expect:prompt<300,play,until:text=A$," * (many > 0) + "wait:900,gaps:new,forget,", 0  # Back while the folder is still read
    for _ in range(90):
        k = rnd.choice(("down", "m")) if at == 1 else ("down", "m")[at // 2]
        at += 1 if k == "down" else -1
        steps += f"{k},wait:{rnd.choice((0, 900, 2500, *range(200, 460, 20)))},"
    r, said = run(img, steps + f"wait:900,gaps:0,expect:speaker,expect:text={'ABC'[at]}$,expect:slowest<{soon}", SECTOR=us)
    return not r, said


def beside_heavy(d):
    """A song of 24 bits and 96 kHz has no gap, whatever is pressed on the shelf meanwhile, with a card and a processor as they were measured"""
    rnd, small, large = random.Random(SEED), film(d / "a.avi", (160, 128), 25, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 12), film(d / "b.avi", (640, 480), 12, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 6)
    ffmpeg("-f", "lavfi", "-i", ";".join(f"anoisesrc=seed={SEED + i}:d=110:a=0.004:r=96000[{i}]" for i in (0, 1)) + ";[0][1]amerge=inputs=2", *"-ac 2 -sample_fmt s32 -bits_per_raw_sample 24".split(), d / "song.flac")
    img = card(d / "card.img", [(d / "song.flac", "/Music/Song.flac")] + [((small, large)[i % 2], f"/Videos/{i:02}.avi") for i in range(12)])
    steps = SONG + "until:shelf,wait:900,gaps:new,forget,"
    for _ in range(55):
        k = rnd.choice(("down", "down", "down", "m", "m", "next", "prev", "ladder:400", "ladder:300"))  # the last two are held
        steps += k + (f",wait:{rnd.choice((700, 1500, 2600))},ladder:837" if k[0] == "l" else "") + f",wait:{rnd.choice((0, 30, 120, 300, 600, 1500, 2500))},"
    r, said = run(img, steps + "wait:900,gaps:0,expect:speaker,expect:shelf,expect:slowest<100", SECTOR=225, SECTORS=26, WRITE=60, EACH=500, CPU=140)
    return not r, said


def damaged_there(d, seed, folders=60):
    """Damaged films, three in each folder: their pictures are looked for and shown, while a song plays from the same card"""
    rnd = random.Random(SEED * 1000 + seed)
    whole, others = to_spoil(d, rnd)
    ffmpeg("-f", "lavfi", "-i", "sine=d=400", d / "song.wav")
    files, steps = [(d / "song.wav", "/Music/Song.wav")], SONG
    (d / "x").mkdir()
    for i in range(folders):
        for x in "abc":
            k = rnd.randrange(len(whole))
            f = d / "x" / f"{i:02}{x}.{'amv' if k == 2 else 'avi'}"
            f.write_bytes(rnd.choice(others) if not rnd.randrange(40) else spoil(whole[k], rnd, others + whole))
            files.append((f, f"/Videos/{i:02}/{f.name}"))
        steps += "play," + "".join(f"wait:{rnd.choice((100, 700, 1500))},{k}," for k in ("down", "down", "back")) + "wait:200,down,wait:100,"
    r, said = run(card(d / "card.img", files), steps + "gaps:0,expect:speaker,expect:shelf")
    return not r, f"{3 * folders} files, {said[said.rfind('done'):] if not r else said}"


def chunks(b):
    """Where the chunks of a film begin that one after the other lead through it: those of its head, and those with pictures and sound"""
    amv, at, head, data, inside = b[8:12] == b"AMV ", 12, [], [], False
    while at + 8 <= len(b) and b[at:at + 4] not in (b"idx1", b"AMV_"):
        size, = struct.unpack_from("<I", b, at + 4)
        if b[at:at + 4] == b"LIST":
            inside |= b[at + 8:at + 12] == b"movi"
            at += 12
            continue
        (data if inside else head).append(at)
        at += 8 + size + (size & 1 and not amv)
    return head, data


def four_gb_away(d):
    """A damaged length in any place that is followed, in the head, before the first picture and between the others, so that the next place lies in
    the last bytes below 4 GB, where place and length together are a small number again; or further back, round and round. On the shelf, with its
    preview, and as a film: nothing is read from anywhere else, and no search goes on for ever. With dark pictures all of them are passed"""
    kinds = (MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", "avi"), ("-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1470", "amv")
    files, on = [], []
    (d / "x").mkdir()
    for coder, sound, end in kinds:
        bright = film(d / f"bright.{end}", (64, 48), 15, coder, sound, 1.5).read_bytes()
        dark = film(d / f"dark.{end}", (64, 48), 15, coder, sound, 1.5, "color=black:s=64x48:r={fps}").read_bytes()
        for name, b in (("bright", bright), ("dark", dark)):
            head, data = chunks(b)
            first = data[0]
            b = b[:first] + b"01wb" + struct.pack("<I", 4) + bytes(4) + b[first:]  # some sound comes before the first picture
            places = [*(head if name == "bright" else ()), first, 12 + data[len(data) * 2 // 3]]
            for at in places:
                for left in (1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 13, 16, 31, 32, 60, 62, 63, 64, 65, 72):
                    size = -left - at - 8 & 0xffffffff
                    if size & 1 and end == "avi":  # a byte more follows it
                        continue
                    files.append((end, b[:at + 4] + struct.pack("<I", size) + b[at + 8:]))
                for to in (first, at, 12):  # back
                    size = to - at - 8 & 0xffffffff
                    files.append((end, b[:at + 4] + struct.pack("<I", size - (size & 1)) + b[at + 8:]))
    for i, (end, b) in enumerate(files):
        f = d / "x" / f"{i:03}.{end}"
        f.write_bytes(b)
        on.append((f, f"/Videos/{i:03}.{end}"))
    img = card(d / "card.img", on)
    see = run(img, LIST + "wait:900,still:200," + "down,wait:900,still:200," * (len(on) - 1) + "wait:2000,expect:shelf")
    play = run(img, LIST + "wait:300," + "play,wait:500,unless:shelf,back,wait:200,expect:shelf,down,wait:100," * len(on) + "expect:shelf")
    for what, (r, said) in (("on the shelf", see), ("as a film", play)):
        if r:
            return False, f"{len(on)} films, {what}: {said}"
    return True, f"{len(on)} films, each on the shelf and opened"


def every_number(d, end):
    """Each number in the head, and in entries of the list, is 0, 1, or around the half or the end of 32 bits. Whatever that makes of the film: it is on
    the shelf, and its picture is found or given up; it opens, or cannot be played; it can be wound and left, and then the shelf is there again"""
    coder, sound = {"avi": (MJPEG.replace("v 3", "v 30"), "-c:a adpcm_ima_wav -ar 8000 -ac 1"), "amv": ("-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 4410")}[end]
    b = film(d / f"film.{end}", (48, 32), 5, coder, sound, 14).read_bytes()
    places, on, strf = [], [], 0
    for at in chunks(b)[0]:
        name, size = struct.unpack_from("<4sI", b, at)
        strf += name == b"strf"
        if name in (b"avih", b"amvh", b"strh") or (name == b"strf" and strf == 2):
            places += [(i, 4) for i in range(at + 8, at + 8 + size - 3, 4)]
        if name == b"strf" and strf == 2:  # the sound's: some are numbers of 16 bits
            places += [(i, 2) for i in range(at + 8, at + 8 + size - 1, 2)]
    if end == "avi":
        at = b.rindex(b"idx1")
        n = struct.unpack_from("<I", b, at + 4)[0] // 16
        places += [(at + 8 + 16 * i + j, 4) for i in (0, 1, n // 2, n // 2 + 1, n - 2, n - 1) for j in (0, 4, 8, 12)] + [(at + 4, 4)]
    (d / "x").mkdir()
    for at, size in places:
        for v in (0, 1, (1 << 8 * size - 1) - 1, 1 << 8 * size - 1, (1 << 8 * size) - 1):
            f = d / "x" / f"{len(on):04}.{end}"
            f.write_bytes(b[:at] + v.to_bytes(size, "little") + b[at + size:])
            on.append((f, f"/Videos/{f.name}"))
    img = card(d / "card.img", on)
    shutil.rmtree(d / "x")
    keys = "".join(f"unless:shelf,{key},wait:250," for key in ("next", "prev", "fwd", "m", "back", "back"))
    after = "expect:shelf,wait:400,unless:text=Videos$,prev,wait:60,down,"  # one that has ended is left for the next one already
    r, said = run(img, LIST + ("wait:900,still:200,play,wait:500," + keys + after) * len(on) + "expect:shelf,gaps:0")
    return not r, f"{len(on)} films: {said}"


def gone_there(d, seed, runs=14):
    """The card pulled out, exchanged, slow, or failing, while the picture of a film is looked for, shown, or moves: afterwards all is as before"""
    rnd = random.Random(SEED * 1000 + seed)
    a = once("a.avi", lambda f: film(f, (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 40, PLAIN))
    first = once("three", lambda f: card(f, [(a, f"/Videos/{x}.avi") for x in "ABC"], "200M", ("-F", "32")))
    (d / "other").mkdir()
    other, again = copy(first, d / "other"), "wait:5000,unless:shelf,play,wait:900,expect:shelf,"  # Videos
    for i in range(runs):
        steps = LIST.removesuffix("wait:500,") + f"wait:{rnd.choice((rnd.randrange(300, 420), rnd.randrange(300, 4000)))}," + "".join(f"{rnd.choice(('down', 'm'))},wait:{rnd.randrange(300, 420)}," for _ in range(rnd.randrange(3)))
        quick = "".join(f"cardout,wait:{rnd.randrange(900)},cardin,wait:{rnd.randrange(900)}," for _ in range(3))
        steps += rnd.choice((rnd.choice(("", quick)) + f"cardout,wait:{rnd.randrange(2000, 4000)},cardin," + again, f"card:{other}," + again,
                             f"once:{rnd.randrange(1, 12)},down,wait:900,", f"err:{rnd.randrange(1, 9)},wait:3000,err:0,wait:6000,unless:shelf,play,wait:900,"))
        r, said = run(copy(first, d), steps + f"down,wait:900,m,wait:900,down,wait:900,expect:shelf,expect:text=0:40$,shot:{d / 'shot'},gaps:0", SECTOR=rnd.choice((300, 1000, 3000)), STALL=rnd.choice((0, 0, 250)))
        if r or nearest(d / "shot", a)[1] > 9:
            return False, f"{steps[len(LIST):]}: {said}"
    return True, f"{runs} times"


def heard(d):
    """Nothing could be read for a while, or cannot just now: the button after that does what it always does. If that was long the shelf may be left"""
    a = once("a.avi", lambda f: film(f, (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 40, PLAIN))
    img, rnd, leads = once("three", lambda f: card(f, [(a, f"/Videos/{x}.avi") for x in "ABC"], "200M", ("-F", "32"))), random.Random(SEED), {"down": "B", "next": "B", "m": "C", "prev": "C"}
    troubles = [f"err:1,wait:{rnd.randrange(1500, 4000)},err:0,wait:{rnd.randrange(900)}," for _ in range(12)] + [f"once:{rnd.choice((1, 1, 2, 3))}:{n}," for n in (1, 2, 4, 7, 11)]
    for trouble in troubles:
        ms, button = rnd.choice((200, 400, 700, 1000, 1600, 4000)), rnd.choice(list(leads))
        r, said = run(copy(img, d), LIST + f"wait:{ms},{trouble}unless:shelf,play,unless:shelf,wait:1500,forget,{button},wait:4000,expect:shelf,expect:text={leads[button]}$,gaps:0")
        if r:
            return False, f"{button} after {ms} ms and {trouble} {said}"
    return True, f"{len(troubles)} times"


FOUR = "color=c=red:s=160x128:r={fps}" + "".join(f",drawbox=x={x}:y={y}:w=80:h=64:color={c}:t=fill" for x, y, c in ((80, 0, "lime"), (0, 64, "blue"), (80, 64, "white"))) + ",noise=alls=12:allf=t"
LYING = "buttons right", "buttons left", "upright"


def crowd(d, way):
    """The folders of thirty artists at the top of a card, as many have them there: none of them is on the shelf, but each folder that has films in it or in
    those inside it, whether it comes first or last, and also behind one that has very many others in it. And with 130 series, each in a folder of its own and
    none beside another, all of them are; and so it is with folders by chance. Play counts also if it comes before all that is read: it goes on with the film that was on last"""
    a, song = numbered(d / "a.avi", 8000, 40, 10, "pcm_u8", False), d / "1.mp3"
    song.write_bytes(b"")

    def made(name, files):
        if way == "FAT":
            return card(d / name, files, "400M", ("-F", "32"))
        with open(d / name, "wb") as o:
            o.truncate(400 << 20)
        subprocess.run(["mkfs.exfat", d / name], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["./sim", d / name, "put", *(str(x) for f in (*files, *KNOWS) for x in f)], cwd=HERE, env=ENV, check=True, stdout=subprocess.DEVNULL)
        return d / name
    films, shelf = [(a, "/Films/Series/First/a.avi"), (a, "/Clips/a.avi"), (a, "/Videos/One.avi")], LIST + "wait:900,"
    heaps = made("heaps", [(song, f"/{n}/{i:03}/1.mp3") for n in ("Backup", "My Music") for i in range(130)] + films)
    r, said = run(heaps, shelf + "expect:text=Clips$,down,wait:500,expect:text=Films$,down,wait:500,expect:text=One$,down,wait:500,expect:text=Clips$,gaps:0")
    if r:
        return False, f"behind folders with 130 others in each: {said}"
    img = made("artists", [(song, f"/Artist {i:02}/Album {j}/1.mp3") for i in range(30) for j in range(3)] + films)
    r, said = run(img, shelf + "expect:text=Clips$,expect:text=1 video$,down,wait:500,expect:text=Films$,down,wait:500,expect:text=One$,play,wait:12000,back,wait:900,expect:text=0:0,down,wait:500,expect:text=Clips$,gaps:0")
    if r:
        return False, said
    for late in 20, 200, 500, 900:
        r, said = run(img, LIST.removesuffix("wait:500,") + f"wait:{late},play,wait:3500,expect:film,expect:speaker,expect:text=One$,gaps:0", SECTOR=3000)
        if r:
            return False, f"Play after {late} ms: {said}"
    b, rnd = film(d / "b.avi", (160, 128), 5, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 2, PLAIN), random.Random(SEED)
    cards = [[f"/Folder {i:03}/Season/b.avi" for i in range(130)]]
    for _ in range(6):  # so many at the top; what is in each of them, and in those inside it, down to one that is too deep
        cards.append([f"/Folder {i:03}" + "".join(f"/{rnd.randrange(3)}" for _ in range(rnd.choice((0, 0, 1, 1, 1, 2, 3)))) + "/" + rnd.choice(("b.avi", "1.mp3", "2.mp3", "x.jpg", "y.txt"))
                      for i in range(rnd.randrange(20, 60)) for _ in range(rnd.randrange(1, 4))])
    for paths in cards:
        want = sorted({x.split("/")[1] for x in paths if x.endswith("avi") and x.count("/") < 5})
        img = made("chance", [(b if x.endswith("avi") else song, x) for x in dict.fromkeys(paths)] + [(b, "/Videos/Zero.avi")])
        r, said = player(img, LIST + "wait:3000," + "down,wait:900,texts," * (len(want) + 1) + "gaps:0")
        there = [(x[-1:] or ["?"])[0] for x in (re.findall(r"Folder \d+|Zero", t) for t in re.findall(r"^texts (.*)", said, re.M))]
        if r or there != [*want[1:], "Zero", want[0]]:
            return False, f"{len(there)} there, missing {sorted({*want} - {*there})}, too many {sorted({*there} - {*want, 'Zero'})}; {said[-200:]}"
    return True, said[-100:]


def asleep(d):
    """Nobody has pressed a button for two hours when a film ends: the next one is chosen, but does not begin. The light goes out, and the player switches itself off"""
    long, b = d / "a.avi", film(d / "b.avi", (160, 128), 10, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 12, PLAIN)
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=160x128:r=1", "-t", 7230, *MJPEG.split(), long)
    img, _ = put(d, "card", [(long, "/Videos/a.avi"), (b, "/Videos/b.avi")])
    r, said = run(img, LIST + "play,wait:7220000,expect:film,until:shelf,wait:900,expect:text=b$,wait:9000,expect:shelf,expect:text=Videos$,expect:notext=0:0,wait:75000,expect:dark,wait:1900000")
    return "POWER OFF" in said, said


def held(shot):
    """Which way round this film is on the display: its upper left is red, its upper right green"""
    for way in range(3):
        p = page(Path(shot), way)
        (r, g, b), (s, h, c) = p[45][len(p[0]) // 4], p[45][len(p[0]) * 3 // 4]
        if r > 2 * g + 2 * b and h > 2 * s + 2 * c:
            return LYING[way]
    return "?"


def how_to_hold(d, where):
    """Before the first wide film a little player shows for two seconds, without a word, how to hold this one. Back: the film does not begin; any other
    button: at once. Not for an upright film, and never again once one was watched for a while"""
    wide = film(d / "wide.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 60, FOUR)
    up = film(d / "up.avi", (128, 160), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 20, PLAIN)
    img, env = put(d, where, [(up, "/Videos/1.avi"), (wide, "/Videos/2.avi"), (wide, "/Videos/3.avi")], ())
    waits, plays = "wait:1000,expect:shelf,expect:quiet,", "expect:film,expect:speaker,"
    r, said = run(img, LIST + "play,wait:600," + plays + "back,wait:500,down,wait:500,play," + waits + "wait:1500," + plays + "back,wait:500,play," + waits + "back,wait:3000,expect:shelf,expect:quiet,"
                  "play," + waits + "down,wait:600," + plays + "wait:22000,back,wait:500,play,wait:600," + plays + "back,wait:500,down,wait:500,play,wait:600," + plays + "back,wait:300,power,wait:900,play,wait:3000", **env)
    if not (r in (0, 3) and ("POWER OFF" in said or not r)):
        return False, said
    r, said = run(img, LIST + "play,wait:600," + plays + "gaps:0", **env)
    if r:
        return False, said
    # There are no words below it, so nothing is to be seen of what makes them legible: over one gray no row is lighter or darker than the next
    img, env = put(d, where, [(film(d / "gray.avi", (160, 128), 10, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1", 20, "color=c=gray:s=160x128:r={fps}"), "/Videos/1.avi")], ())
    r, said = run(img, LIST + f"wait:600,play,wait:1600,expect:shelf,shot:{d / 'turns'}", **env)
    if r:
        return False, said
    rows = [sum(map(sum, row[:16])) / 48 for row in page(d / "turns", 2)]
    edge, y = max((abs(a - b), y) for y, (a, b) in enumerate(zip(rows[18:], rows[19:]), 19))
    return edge < 3, f"an edge of {edge:.1f} of 255 in row {y}; {said}"


def turning(d):
    """What is on show turns with the player after half a second, whether that is the shelf or a film. Flat, askew or on its head changes nothing, nor does it
    for somebody who lies on their side. Turn in the menu counts until the film is left"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 60, FOUR)
    img, want, steps = card(d / "card.img", [(f, "/Videos/a.avi"), (f, "/Videos/b.avi")], "200M", ("-F", "32")), [], ""

    def see(so, more):
        nonlocal steps
        steps += f"{more},shot:{d}/{len(want)},"
        want.append(LYING[so])
    see(2, "hold:0,wait:900," + LIST.removeprefix("wait:3500,") + "wait:400")
    see(2, "hold:90,wait:300")  # not yet
    see(1, "wait:900")
    see(0, "hold:-90,wait:1200")
    for way in "flat", "45", "180", "-60":
        see(0, f"hold:{way},wait:1200")
    see(2, "hold:0,wait:1200")
    see(0, "play,wait:900,expect:film")  # a wide film lies, however it is held
    see(1, "hold:90,wait:1200")
    see(0, "hold:-90,wait:1200")
    see(2, "hold:0,wait:1200")
    see(1, "hold:90,wait:1200,expect:speaker")
    see(2, "m,wait:300,play,wait:300,back,wait:900")  # Turn
    see(2, "hold:-90,wait:1500")
    see(0, "back,wait:900,expect:shelf")
    see(0, "down,wait:900,play,wait:900,expect:film")
    see(1, "hold:90,wait:1200")
    see(1, "back,wait:900,expect:shelf")
    runs = [run(img, "wait:3500," + steps + "gaps:0", WALK=1)]
    are = [held(d / str(i)) for i in range(len(want))]
    # on their side from the beginning: the shelf stands as they see it
    runs.append(run(img, f"wait:3500,hold:90,wait:900,{LIST.removeprefix('wait:3500,')}wait:1500,expect:shelf,shot:{d}/side,play,wait:1500,expect:film,shot:{d}/film,gaps:0", WALK=1))
    side = [held(d / x) for x in ("side", "film")]
    # and without a sensor only Turn turns
    runs.append(run(img, f"wait:3500,hold:0,wait:900,{LIST.removeprefix('wait:3500,')}hold:90,wait:1500,shot:{d}/off,gaps:0"))
    # nobody counts steps: then the sensor is awake only for these pages
    runs.append(player(img, "hold:0,wait:3500," + UNCOUNTED + "steps," + after("steps", "videos") + f"play,wait:900,hold:90,wait:1500,expect:shelf,shot:{d}/lent,play,wait:1500,expect:film,shot:{d}/film2,steps,"
                    f"back,wait:900,expect:shelf,hold:0,wait:1500,shot:{d}/back,back,wait:600,expect:screen=11,steps,gaps:0", WALK=1))
    lent = [held(d / x) for x in ("lent", "film2", "back")], re.findall(r"there (\d), mode (\w\w)", runs[-1][1])
    wrong = [(i, a, b) for i, (a, b) in enumerate(zip(are, want)) if a != b]
    return not any(r for r, _ in runs) and not wrong and side[0] == held(d / "off") == "upright" and side[1] != "upright" \
        and lent == ([LYING[1], LYING[1], LYING[2]], [("2", "9e"), ("3", "1c"), ("2", "9e")]), f"{len(want)} positions, wrong: {wrong}; from the side {side}; lent {lent}; {[said[-500:] for r, said in runs if r]}"


def next_lies(d):
    """What follows a film is shown as that lay on the display, so nobody has to turn the player; after Back from a film the shelf stands upright"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 5, FOUR)
    are = []
    for turned in "", "m,wait:300,play,wait:300,back,", "m,wait:300,play,wait:200,play,wait:300,back,":
        img = card(d / "card.img", [(f, f"/Videos/{x}.avi") for x in "abc"], "200M", ("-F", "32"))
        r, said = run(img, OPEN + turned + f"wait:7000,expect:shelf,expect:text=Next$,shot:{d / '0'},wait:5500,expect:film,shot:{d / '1'},back,wait:900,expect:shelf,shot:{d / '2'},gaps:0")
        if r:
            return False, said
        are.append([held(d / str(i)) for i in range(3)])
    return are == [["buttons right"] * 2 + ["upright"], ["buttons left"] * 2 + ["upright"], ["upright", "buttons left", "upright"]], f"{are}"


def same_moment(d):
    """The next film begins by itself, and an alarm comes in the same turn of the loop: it rings all the same, and the film rests behind it. That moment is searched for"""
    short = film(d / "a.avi", (160, 120), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 4, PLAIN)
    img, before, after = card(d / "card.img", [(short, f"/Videos/{x}.avi") for x in "ab"], "200M", ("-F", "32")), 0, 5000
    (d / "one").mkdir()

    def rings(ms, over):
        return run(copy(img, d / "one"), LIST + f"wait:{ms},play,until:clock=07:00,wait:2500,expect:rings=1,expect:text=Any button: later$,m,wait:9000,expect:rings=0,expect:{over}", CLOCK="2026-12-29 06:59:42 07:00 2")
    for ms, over in (before, "film"), (after, "shelf"):
        r, said = rings(ms, over)
        if r:
            return False, f"{ms} ms: {said}"
    while after - before > 1:  # until then it is the film that the alarm interrupts, and from there on the shelf
        half = (before + after) // 2
        if not rings(half, "film")[0]:
            before = half
        elif (r := rings(half, "shelf"))[0]:
            return False, f"{half} ms: {r[1]}"
        else:
            after = half
    return True, f"{after} ms"


def as_it_ends(d):
    """Who leaves a film at the very moment when it ends has pressed Back once: that leads to the shelf, never out of it, and nothing begins there by itself"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 3, PLAIN)
    img, places, wrong = card(d / "card.img", [(f, f"/Videos/{x}.avi") for x in "abc"], "200M", ("-F", "32")), {}, []
    (d / "x").mkdir()

    def back(late):
        r, said = run(copy(img, d / "x"), OPEN + f"wait:{2800 + late},back,wait:900,expect:shelf,wait:6500,expect:shelf,texts,gaps:0")
        places[late] = "b" if "|b|" in said else "a"
        wrong.extend([f"{late} ms: {said}"] if r else [])

    for late in range(0, 640, 40):  # from the film's last pictures until the next one is on show
        back(late)
    if {*places.values()} == {"a", "b"}:
        before, after = max(t for t, x in places.items() if x == "a"), min(t for t, x in places.items() if x == "b")
        while after - before > 1 and not wrong:  # and the millisecond in between
            back(half := (before + after) // 2)
            before, after = (half, after) if places[half] == "a" else (before, half)
    seen = "".join(places[t] for t in sorted(places))
    return not wrong and seen == "".join(sorted(seen)) and {*seen} == {"a", "b"}, (wrong or [seen])[0]


def none_follows(d):
    """Nothing behind a film can be played, be that two files or more than the shelf has the places of: no ring closes around them. What has ended is on show again"""
    f, phone = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 4, PLAIN), d / "phone.mp4"
    phone.write_bytes(b"\0\0\0\x18ftypmp42" + bytes(5000))
    for n in 2, 60:
        img = card(d / "card.img", [(f, "/Videos/1 Film.avi"), *((phone, f"/Videos/{i + 2} Phone.mp4") for i in range(n))], "200M", ("-F", "32"))
        r, said = run(img, OPEN + f"until:shelf,wait:2500,forget,wait:3000,{SHELF}expect:text=Videos$,expect:text=1 Film$,expect:notext=Next,expect:notext=Phone,"
                      f"wait:6000,{SHELF}{QUIET}expect:notext=Phone,play,wait:1200,{FILM}{SPEAKER}gaps:0")
        if r:
            return False, f"{n} of them: {said}"
    return True, "it rests"


def from_files(d):
    """A film that was opened from Files ends there, too: nothing follows it"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 5, PLAIN)
    img = card(d / "card.img", [(f, f"/Films/{x}.avi") for x in "ab"], "200M", ("-F", "32"))
    files = LIST[:LIST.index("play,") + len("play,wait:300,")] + "next,wait:120," * ENTRY["files"] + f"play,wait:600,expect:app={APP['files']},"
    r, said = run(img, files + "play,wait:600,expect:text=Films$,play,wait:600,expect:text=a.avi$,play,wait:900," + f"unless:film,play,wait:900,expect:film,wait:8000,expect:app={APP['files']},expect:text=a.avi$,expect:quiet,wait:6000,expect:app={APP['files']},gaps:0")
    return not r, said


def list_to_nowhere(d):
    """The list is wrong about the sound, or ends with a wrong place and knows nothing of the later sound; that place may lie in the last bytes below
    4 GB, where a few more are a small number again. After a jump the film ends all the same, and its last picture does not stay for ever"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a pcm_u8 -ar 11025 -ac 1", 14, PLAIN)
    b, seen = f.read_bytes(), 0
    at, movi = b.rindex(b"idx1"), b.index(b"movi")
    entries = [[b[i:i + 4], *struct.unpack_from("<3I", b, i + 4)] for i in range(at + 8, at + 8 + struct.unpack_from("<I", b, at + 4)[0], 16)]
    for left in (1, 4, 7, 8, 9, 16, 1 << 31):
        place = (1 << 32) - left - movi
        wrong = [[name, flags, place if name.endswith(b"wb") else to, n] for name, flags, to, n in entries]
        short = [e for i, e in enumerate(entries) if i < len(entries) // 2 or not e[0].endswith(b"wb")]
        short[-1] = [*short[-1][:2], place, short[-1][3]]
        for what, some in (("wrong about the sound", wrong), ("its end", short)):
            f.write_bytes(b[:at + 4] + struct.pack("<I", 16 * len(some)) + b"".join(struct.pack("<4s3I", *e) for e in some))
            r, said = run(card(d / "card.img", [(f, "/Videos/a.avi")]), OPEN + "wait:1500,next,wait:1000," + FILM + "wait:6000," + SHELF + "gaps:0")
            if r:
                return False, f"{what}, {left} bytes below 4 GB: {said}"
            seen += 1
    return True, f"{seen} lists"


def exchanged(d):
    """What follows a film begins by itself. But not from a card that has just been put in, be it another one or the same again: that one is there to choose from"""
    f = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 5, PLAIN)
    img, other = (card(d / name, [(f, f"/Videos/{x}.avi") for x in films], "200M", ("-F", "32")) for name, films in (("card.img", "abc"), ("other", "bcd")))
    now = d / "now"
    now.mkdir()
    another, away = f"card:{now / 'other'},wait:12000,{SHELF}expect:text=Videos$,", "cardout,wait:600,cardin,wait:12000,expect:screen=11,play,wait:900," + SHELF  # without films there is no shelf
    for what, ms in ((another, 0), (another, 2600), (away, 0), (away, 1300)):
        copy(other, now)
        r, said = run(copy(img, now), OPEN + f"until:shelf,{NEXT_IS}b$,wait:{ms},{what}{QUIET}play,wait:1200,{FILM}{SPEAKER}gaps:0")
        if r:
            return False, f"{what}, {ms} ms: {said}"
    return True, "it waits for Play"


FAILS_ONCE = {  # what is on the display, and what is done then. After an error a picture on the shelf begins to move once more, so it takes long until it rests
    "the shelf opens": (LIST.removesuffix("play,wait:500,"), "play,wait:16000," + SHELF + "expect:text=A$"),
    "another film is chosen": (LIST + "down,wait:900,", "down,wait:16000," + SHELF + "expect:text=A$"),
    "its picture moves": (LIST + "wait:2500,", "wait:16000," + SHELF + "expect:text=A$"),
    "a folder is chosen": (LIST + "wait:900,down,wait:900,", "m,wait:3000," + SHELF + "expect:text=C$,expect:text=2 videos$"),
    "a folder opens where somebody was": (LIST + "wait:900,play,wait:900,down,wait:900,play,wait:6000," + FILM + "back,wait:900,back,wait:900,",
                                          "play,wait:16000," + SHELF + "expect:text=B$"),
    "a film begins": (LIST + "wait:900,", "play,wait:3000," + FILM + SPEAKER),
    "it begins at once": (LIST, "play,wait:4000," + FILM + SPEAKER),
}


def fails_once(d, way, runs=7):
    """A single reading that fails, one of the first 24 from there on, as it may happen with any card: nobody is told that this file is none, it plays, and
    the shelf shows in the end what it shows without that. The card has clusters of 32 KB, as others have: what is read in pieces of one sector is read
    twice before that counts as an error (disk_read())"""
    rnd, (before, then), shots = random.Random(f"{SEED}{way}"), FAILS_ONCE[way], set()
    a = once("a.avi", lambda f: film(f, (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 44100 -ac 2", 40, PLAIN))
    inside, beside = ("C/", [(a, "/Videos/D.avi")]) if "folder" in way else ("", [])
    img = card(d / "card.img", [(a, f"/Videos/{inside}A.avi"), (a, f"/Videos/{inside}B.avi"), *beside], "200M", ("-F", "16", "-s", "64"))
    (d / "now").mkdir()
    for k in [0, *rnd.sample(range(1, 25), runs)]:
        r, said = run(copy(img, d / "now"), f"{before}{f'once:{k},' if k else ''}{then}expect:notext=Can't play this$,shot:{d}/shot", SECTOR=300)
        if r:
            return False, f"the {k}th: {said}"
        shots.add((d / "shot").read_bytes() if SHELF in then else 0)
    return len(shots) == 1, f"{runs} times" if len(shots) == 1 else f"{len(shots)} different pictures"


def legible(d, theme):
    """What is said on the shelf can be read whatever the film shows: each line of it has at least 7 to 1 against what is behind it, the smaller words 4.5"""
    steps, films = style(theme), [(n, c) for n, c in COLOURS if c in ("white", "black")]
    for n, c in COLOURS:
        steps += f"wait:700,expect:text={n}{c}$,shot:{d}/{n}{c},down,"
    r, said = run(copy(once("colours", coloured), d), steps + "gaps:0")
    if r:
        return False, said
    worst = []
    for n, c in films:
        p = page(d / f"{n}{c}", 2)
        for what, lines, least in ("title", p[2:18], 4.5), ("name", p[120:137], 7), ("how long", p[139:155], 4.5):
            lines = [line[:100] for line in lines]  # behind that are the sign of Play and the bar
            behind = [max(set(line), key=line.count) for line in lines]
            ink = max((x for line in lines for x in line), key=lambda x: contrast(x, behind[8]))
            worst.append((min(contrast(ink, b) for b, line in zip(behind, lines) if len(set(line)) > 1) / least, f"{what} on {c}"))
    return min(worst)[0] >= 1, f"{len(worst)} lines of text, the hardest to read has {min(worst)[0]:.1f} of what it needs: {min(worst)[1]}"


def joined(d, draw):
    """Bluetooth headphones that connect by themselves while a film sounds from the speaker have all of it at once: not a piece more goes to the speaker,
    however far the drawing of a picture has got (the simulator stops otherwise). Thirty times, each time a little later"""
    f = film(d / "a.avi", (160, 128), 20, MJPEG, "-c:a adpcm_ima_wav -ar 22050 -ac 1", 240, PLAIN)
    img = card(d / "card.img", [(f, "/Videos/a.avi")], "200M", ("-F", "32"))
    r, said = run(img, BLUETOOTH + "".join(f"btaway:1,wait:700,play,wait:700,expect:screen=7,down,play,wait:900,expect:film,expect:speaker,wait:{late},btcall,wait:900,expect:bt=5,expect:film,expect:headphones,"
                                           for late in range(0, 60, 2)) + "gaps:0", BTPAIRED=1, DRAW=draw)
    return not r, said


def codes_missing(d):
    """Pictures that bring only some of their four tables of codes, or a damaged one: the film goes on"""
    def without(gone, first, broken):
        def change(name, data, n):
            if name != b"00dc" or (first and n):
                return data
            at = data.index(b"\xff\xc4")
            size, out = struct.unpack_from(">H", data, at + 2)[0], b""
            rest, after = data[at + 4:at + 2 + size], data[at + 2 + size:]
            while rest:
                n = 17 + sum(rest[1:17])
                table = rest[:n] if rest[0] not in gone else rest[:1] + b"\xff" + rest[2:n] if broken else b""
                out += table and b"\xff\xc4" + struct.pack(">H", 2 + n) + table
                rest = rest[n:]
            return data[:at] + out + after
        return change
    a = film(d / "a.avi", (160, 128), 10, MJPEG, "-c:a adpcm_ima_wav -ar 11025 -ac 1", 2, PLAIN)
    for gone in ((0,), (1,), (16,), (17,), (16, 17), (0, 1, 16)):
        for first in (True, False):
            for broken in (True, False):
                b = rebuilt(a, d / "b.avi", without(gone, first, broken))
                r, said = run(card(d / "card.img", [(b, "/Videos/a.avi")], "200M", ("-F", "32")), OPEN + "wait:1000,back,wait:300,expect:shelf,gaps:0")
                if r:
                    return False, f"{gone} {first} {broken}: {said}"
    return True, "all of them"


ODD = [0, 1, 2, 3, 7, 8, 100, 255, 256, 4095, 4096, 65535, 65536, 0xffffff, 0x7fffffff, 0x80000000, 0xfffffff0, 0xffffffff]
WORDS = [b"RIFF", b"avih", b"amvh", b"strh", b"strf", b"movi", b"00dc", b"01wb", b"idx1", b"\xff\xdb", b"\xff\xc4", b"\xff\xc0", b"\xff\xda", b"\xff\xdd"]


def spoil(b, rnd, others):
    """One of many ways to damage a film"""
    b = bytearray(b)
    if not rnd.randrange(5):  # it ends early, or its beginning is missing
        b = b[:rnd.randrange(len(b) + 1)] if rnd.randrange(3) else b[rnd.randrange(len(b)):]
    if not rnd.randrange(8):  # something is in between, twice, or gone
        at, n = rnd.randrange(len(b) + 1), rnd.randrange(1, 3000)
        b[at:at + rnd.choice((0, n))] = rnd.choice((rnd.randbytes(n), bytes(n), b[at:at + n] * 2, b"\xff" * n, rnd.choice(others)[:20000]))
    places = [m for w in rnd.sample(WORDS, 4) for m in (b.find(w), b.find(w, rnd.randrange(len(b) + 1))) if m >= 0]
    for _ in range(rnd.choice((0, 1, 1, 2, 4, 20))):
        at = rnd.choice(places) + 4 * rnd.randrange(14) if places and rnd.randrange(4) else rnd.randrange(len(b) + 1)
        what = rnd.randrange(5)
        if what < 2:
            b[at:at + 4] = struct.pack("<I", rnd.choice(ODD))
        elif what == 2:
            b[at:at + 1] = rnd.randbytes(1)
        elif what == 3:
            b[at:at + 2] = struct.pack(">H", rnd.choice(ODD) & 65535)
        elif at < len(b):
            b[at] ^= 1 << rnd.randrange(8)
    return bytes(b)


KEYS = ("next", "prev", "play", "down", "fwd", "rwd", "m,wait:150,prev", "m,wait:60,play,wait:100,prev", "m,wait:200,m,wait:60,prev")  # the menu is closed again, and nothing leads away from the shelf


def to_spoil(d, rnd):
    """Short films of every kind, the third one an AMV; and other things that may be found in their place"""
    whole = []
    for i, (size, fps, coder, sound) in enumerate((((160, 128), 25, MJPEG, "-c:a adpcm_ima_wav -ac 2"), ((64, 48), 10, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1"),
                                                   ((160, 128), 18, "-c:v amv -pix_fmt yuvj420p", "-c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 1225"),
                                                   ((320, 240), 15, MJPEG.replace("420", "422").replace("default", "optimal"), "-c:a pcm_s16le -ar 22050 -ac 2"),
                                                   ((160, 128), 12, MJPEG + " -slices 8", "-c:a pcm_u8 -ar 16000 -ac 1"), ((640, 480), 5, MJPEG, "-c:a pcm_u8 -ar 8000 -ac 1"))):
        whole.append(film(d / f"{i}.{'amv' if 'amv' in coder else 'avi'}", size, fps, coder, sound, rnd.choice((.4, 1, 2))).read_bytes())
    whole.append(without_list(d / "0.avi", d / "without.avi").read_bytes())
    first = with_both(d / "first.avi", ((160, 128), (160, 90)), 24, MJPEG, "-c:a adpcm_ima_wav -ac 2", 1)
    whole += [first.read_bytes(), without_list(first, d / "6.avi").read_bytes()]
    others = [b"", b"RIFF", rnd.randbytes(5000), ffmpeg("-f", "lavfi", "-i", "sine=d=1", "-f", "mp3", "-"), ffmpeg("-f", "lavfi", "-i", "testsrc2=d=1:s=160x120", "-c:v", "mpeg4", "-f", "avi", "-"),
              ffmpeg("-f", "lavfi", "-i", "testsrc2=d=0.1:s=160x120", "-frames:v", 1, "-c:v", "mjpeg", "-f", "mjpeg", "-")]
    return whole, others


def damaged(d, seed, count=200):
    """Films damaged in every way, each opened, wound, paused and left. Every other time those with both kinds of pictures show the whole film"""
    rnd = random.Random(SEED * 1000 + seed)
    whole, others = to_spoil(d, rnd)
    first = d / "first.avi"
    files, steps = [(first, "/Videos/(first).avi")], LIST + "play,wait:200," + TO_WHOLE * (seed % 2) + "back,wait:300,expect:shelf,down,wait:60,"
    (d / "x").mkdir()
    for i in range(count):
        k = rnd.randrange(len(whole))
        b = rnd.choice(others) if not rnd.randrange(40) else spoil(whole[k], rnd, others + whole)
        name = f"{i:03}.{('avi', 'amv')[(k == 2) != (not rnd.randrange(30))]}"
        (d / "x" / name).write_bytes(b)
        files.append((d / "x" / name, "/Videos/" + name))
        steps += "play,wait:%d," % rnd.choice((60, 200, 500)) + "".join(f"{rnd.choice(KEYS)},wait:{rnd.choice((0, 60, 150, 300))}," for _ in range(rnd.randrange(4)))
        steps += "wait:250,unless:shelf,back,wait:250,unless:shelf,back,wait:250,expect:shelf,down,wait:60,"  # once more: a film that was just being opened. After one that has ended the next one waits there
    files.append((numbered(d / "long.avi", 8000, 300, 5, "pcm_u8", False), "/Videos/999.avi"))  # this one does not end
    r, said = run(card(d / "card.img", files), steps + "gaps:0,cardout,wait:500,cardin,wait:3000")
    if r and os.environ.get("KEEP"):  # a directory for the cards and keys of those that fail
        subprocess.run(["cp", "--sparse=always", d / "card.img", Path(os.environ["KEEP"]) / f"{seed}.img"], check=True)
        (Path(os.environ["KEEP"]) / f"{seed}.steps").write_text(steps)
    return not r, f"{count} files, {said[said.rfind('done'):] if not r else said}"


# ---- the converter ----
def test_film(size, rate, more="", secs=4, sound="sine=440", to="-c:v libx264 -preset ultrafast -c:a aac", kind="mkv"):
    silent = not sound
    return ["-f", "lavfi", "-i", f"testsrc2=s={size}:r={rate}:d={secs}{more}", *([] if silent else ["-f", "lavfi", "-i", f"{sound}:d={secs}"]), *to.split()], kind, rate, secs, silent


UNEVEN = "-pix_fmt yuv420p -c:v ffv1 -c:a flac"  # two lines share their colors, and the last one has nobody. Neither testsrc2 nor x264 make such pictures, but others do
HDR = "-c:v ffv1 -color_primaries bt2020 -color_trc {} -colorspace bt2020nc -c:a flac"
SOURCES = {  # the video, how it is converted, and the sizes that must come out: the full display, and the whole film if much of it was cut off
    "wide": (test_film("640x360", 25), {}, (160, 128), (160, 90)),
    "wide, all of it": (test_film("640x360", 25), {"how": "whole"}, (160, 90)),
    "wide, as it was called": (test_film("640x360", 24), {"how": "fill"}, (160, 128), (160, 90)),
    "a photo camera": (test_film("480x320", 24), {}, (160, 128), (160, 106)),
    "old TV": (test_film("320x240", "30000/1001"), {}, (160, 128)),
    "cinema in black": (test_film("640x268", "24000/1001", ",pad=640:360:0:46"), {}, (160, 128), (160, 68)),
    "upright in black": (test_film("202x360", 30, ",pad=640:360:218:0"), {}, (128, 160), (90, 160)),
    "square, no sound": (test_film("300x300", 10, sound="", to="-c:v gif", kind="gif"), {}, (128, 160), (128, 128)),
    "interlaced DVD": (test_film("720x576", 50, ",setsar=64/45,interlace", to="-c:v mpeg2video -flags +ilme+ildct -c:a mp2", kind="mpg"), {}, (160, 128), (160, 90)),
    "60 a second, six sounds": (test_film("640x360", 60, to="-c:v libx264 -preset ultrafast -af aformat=channel_layouts=5.1 -c:a ac3"), {}, (160, 128), (160, 90)),
    "some missing": (test_film("640x360", 30, ",select=mod(n\\,7)", to="-fps_mode vfr -c:v libx264 -preset ultrafast -c:a aac"), {}, (160, 128), (160, 90)),
    "HDR": (test_film("640x360", 24, ",format=yuv420p10le", to=HDR.format("smpte2084")), {}, (160, 128), (160, 90)),
    "HDR of TV": (test_film("640x360", 25, ",format=yuv420p10le", to=HDR.format("arib-std-b67")), {}, (160, 128), (160, 90)),
    "very small": (test_film("32x24", 15), {}, (160, 128)),
    "an odd height": (test_film("640x360", 24, ",scale=640:359", to=UNEVEN), {}, (160, 128), (160, 90)),
    "an odd width": (test_film("426x240", 25, ",scale=427:240", to=UNEVEN), {}, (160, 128), (160, 90)),
    "both odd, in black": (test_film("640x268", 24, ",pad=640:360:0:46,scale=639:359", to=UNEVEN), {}, (160, 128), (160, 66)),
    "a strip": (test_film("1000x100", 25), {}, (160, 128), (160, 16)),
    "turned": (test_film("360x640", 25), {}, (160, 128), (160, 90)),
}


def probed(f):
    """What ffprobe says of the pictures, one or two kinds of them, and of the sound"""
    r = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_streams", "-of", "json", f], capture_output=True).stdout)["streams"]
    return [s for s in r if s["codec_type"] == "video"], next((s for s in r if s["codec_type"] == "audio"), None)


def in_order(f):
    """Lengths and list of a file agree with what is in it, and both pictures of a moment lie side by side. Returns how far the sound is
    ahead, in seconds: at least and at most"""
    b, last = f.read_bytes(), None
    whole = b"%02ddc" % (1 + (b"auds" in b[:4000])) if b[:4000].count(b"vids") > 1 else None
    at = begins = b.index(b"movi")
    size = struct.unpack_from("<I", b, begins - 4)[0]
    n = struct.unpack_from("<I", b, begins + size + 4)[0] // 16
    assert b[begins + size:][:4] == b"idx1" and begins + size + 8 + 16 * n == len(b) == struct.unpack_from("<I", b, 4)[0] + 8, "lengths"
    scale, rate, sound, pictures, ahead = *struct.unpack_from("<II", b, b.index(b"vids") + 20), 0, 0, []
    at += 4
    for i in range(n):
        name, _, place, length = struct.unpack_from("<4sIII", b, begins + size + 8 + 16 * i)
        assert (place + begins, name, length) == (at, b[at:at + 4], struct.unpack_from("<I", b, at + 4)[0]), f"entry {i} of the list"
        at += 8 + length + (length & 1)
        assert (name == whole) == (whole is not None and last == b"00dc"), f"{name} behind {last}"
        last = name
        if name == b"01wb":
            sound += length
        elif name == b"00dc":
            ahead.append(sound / 1024 * 1017 / 44100 - pictures * scale / rate)
            pictures += 1
    assert at == begins + size, "the end"
    return min(ahead), max(ahead)


def make(d, what):
    a, kind, rate, secs, silent = what
    f = d / f"a.{kind}"
    ffmpeg(*a, f)
    return f


def converted(d, name):
    """What comes out is as it should be, and the player plays it (one of each size)"""
    what, how, *sizes = SOURCES[name]
    f, rate, secs = make(d, what), Fraction(what[2]), what[3]
    if name == "turned":  # as a telephone does it
        ffmpeg("-display_rotation", 90, "-i", f, "-c", "copy", d / "b.mp4")
        f = d / "b.mp4"
    done = []
    new = video.convert(f, d / "new", done.append, **how)
    kinds, s = probed(new)
    rate = rate / 2 if rate > 30 else rate
    is_, want = [(v["width"], v["height"], Fraction(v["r_frame_rate"])) for v in kinds], [(*size, rate) for size in sizes]
    many = [int(v["nb_read_packets"]) for v in kinds]
    if is_ != want or len(set(many)) > 1 or abs(many[0] - secs * rate) > 3:
        return False, f"{is_}, {many} pictures instead of {want}, {secs * rate}"
    if bool(s) == what[4] or done[0] or done[-1] != 1 or done != sorted(done) or os.listdir(d / "new") != [new.name]:
        return False, f"sound {s}, progress {done[:3]}..{done[-3:]}, {os.listdir(d / 'new')}"
    low, high = in_order(new)
    for i, (w, h) in enumerate(sizes):  # those of the first size are what other programs show unless somebody asks for the others
        raw = ffmpeg("-xerror", "-i", new, *(["-map", "0:v:1"] if i else []), "-vf", "format=gray", "-f", "rawvideo", "-")
        if len(raw) != many[i] * w * h:
            return False, f"not {w} x {h}"
        raw = raw[5 * w * h:][:w * h]
        if min(max(e) for e in (raw[:w], raw[-w:], raw[::w], raw[w - 1::w])) < 40:
            return False, "there is a black bar"
    if name in ("wide", "upright in black", "square, no sound", "a strip"):
        r, said = run(card(d / "card.img", [(new, "/Videos/a.avi")], "200M", ("-F", "32")), OPEN + "wait:3000,gaps:0", BLITLOG=d / "film", **FAST)
        seen = sum(1 for t, _ in shown(d / "film", 500) if t < 2500)
        if r or seen < 1.85 * rate:
            return False, f"{seen} pictures seen in two seconds; {said}"
    return True, f"{' and '.join(f'{w}x{h}' for w, h in sizes)}, {float(rate):.2f} pictures a second" + ("" if what[4] else f", sound {low * 1000:.0f} to {high * 1000:+.0f} ms ahead in the file")


def colours(d, size, matrix, reach, tagged):
    """They are the same after all the conversions"""
    want = [(16, 16, 16), (235, 235, 235), (200, 30, 30), (30, 180, 40), (40, 50, 200), (190, 180, 40), (180, 130, 100), (128, 128, 128)]
    w, h = map(int, size.split("x"))
    row = b"".join(bytes(c) * (w // 4) for c in want[:4]) * (h // 2) + b"".join(bytes(c) * (w // 4) for c in want[4:]) * (h // 2)
    names = ["-color_range", reach, "-colorspace", matrix] if tagged else []
    ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-r", 25, "-i", "-", "-vf", f"scale=out_color_matrix={matrix}:out_range={reach},format=yuv420p", *names, "-c:v", "libx264", "-preset", "ultrafast", "-qp", 4,
           "-bsf:v", "null" if tagged else "h264_metadata=matrix_coefficients=2", d / "a.mkv", stdin=row * 10)
    new = video.convert(d / "a.mkv", d, how="whole")
    raw = ffmpeg("-i", new, "-vf", "scale=in_color_matrix=bt601:in_range=pc,format=rgb24", "-frames:v", 1, "-f", "rawvideo", "-")
    rows = len(raw) // 480
    got = [tuple(raw[3 * (160 * (rows // 4 + rows // 2 * (i // 4)) + 20 + 40 * (i % 4)):][:3]) for i in range(8)]
    most = max(abs(a - b) for c, e in zip(want, got) for a, b in zip(c, e))
    return most < 6, f"off by {most} of 255 at most" + (f": {got}" if most >= 6 else "")


def loudness(d):
    """As loud as songs are, whatever it was"""
    said = []
    for a in (.01, .9):
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x120:r=5:d=12", "-f", "lavfi", "-i", f"anoisesrc=seed={SEED}:c=pink:a={a}:d=12", "-c:v", "libx264", "-c:a", "flac", d / "a.mkv")
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", video.convert(d / "a.mkv", d), "-af", "ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True).stderr
        said.append(float(r[r.rindex(" I:") + 3:].split()[0]))
    return all(abs(l + 14) < 1.5 for l in said), f"{said} LUFS"


def too_large(d):
    """If a file gets too large with both kinds of pictures, it has only those that fill the display. If that is too large, too, it becomes several"""
    f = make(d, test_film("640x360", 25, ",noise=alls=60:allf=t", 8, to="-c:v libx264 -preset ultrafast -qp 12 -c:a aac"))
    film, both = video.look(f), video.convert(f, d).stat().st_size
    one = both - sum(int(s["size"]) for s in json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:1", "-show_packets", "-of", "json", d / "a.avi"], capture_output=True).stdout)["packets"])
    room = [round(video.room(film, sizes)) for sizes in (None, [(160, 128)])]
    said = []
    for most in (both + 1000, both - 1000, one // 2):  # room for both; it turns out that there is none; not even for one
        code = "import sys, video; video.MOST = int(sys.argv[1]); print(len(video.convert(sys.argv[2], sys.argv[3]).read_bytes()[:4000].split(b'vids')) - 1)"
        r = subprocess.run([sys.executable, "-c", code, str(most), f, d / f"new {most}"], cwd=HERE.parent / "tools", capture_output=True, text=True)
        said.append(r.stdout.strip() or r.stderr.strip().splitlines()[-1])
    left = [sorted(os.listdir(d / f"new {most}")) for most in (both + 1000, both - 1000, one // 2)]
    return said == ["2", "1", "1"] and left[0] == left[1] == ["a.avi"] and left[2] == [f"a part {i + 1}.avi" for i in range(len(left[2]))] and 2 <= len(left[2]) <= 4 and room[0] < both, \
        f"{both} bytes, {one} without the whole film; thought {room}; {said}, files {left}"


def new_names(d):
    """Every name becomes one that a card can take and the display can show, and no file is written over. One that is too long loses its middle"""
    want = {"Film.mkv": "Film.avi", "12:30 a?b.mp4": "12_30 a_b.avi", "u\u0308ber.mp4": "\u00fcber.avi", "日本語 Привет.webm": "日本語 Привет.avi", " . .mov": "Video.avi", "x\udcff.avi": "x_.avi",
            "ä" * 120 + ".mp4": "ä" * 42 + ".." + "ä" * 12 + ".avi", "a.b.c.mp4": "a.b.c.avi", "\x07.mp4": "_.avi", "Con.mkv": "Con_.avi"}
    wrong = [(a, video.new_file(Path(a), d).name) for a, b in want.items() if video.new_file(Path(a), d).name != b]
    a = make(d, test_film("64x48", 10, secs=1))

    def on_a_card(path, *how):
        """It refuses names like these, also for files that are gone in the end"""
        if Path(path).parent == d / "new" and re.search(r'[\x00-\x1f*?<>|":\\\ud800-\udfff]', Path(path).name):
            raise OSError(errno.EINVAL, "Invalid argument", str(path))
        return open(path, *how)
    video.open = on_a_card
    for f in ("-dash.mkv", "12:30.mkv", "%03d.mkv", "é ' \" ; $(x).mkv", "who?.mkv", "A.mkv"):
        shutil.copy(a, d / f)
        try:
            wrong += [f] if not in_order(video.convert(d / f, d / "new")) else []
        except OSError as e:
            wrong += [video.reason(e)]
    again = [video.convert(a, d / "new").name for _ in range(3)]
    del video.open
    return not wrong and again == ["a (2).avi", "a (3).avi", "a (4).avi"], f"{len(want)} names, wrong: {wrong}; again: {again}"


def wrong_files(d):
    """What cannot be converted is explained, and leaves nothing behind"""
    a = make(d, test_film("320x240", 25))
    ffmpeg("-i", a, "-vn", d / "song.mp3")
    ffmpeg("-i", a, "-frames:v", 1, d / "photo.jpg")
    (d / "empty.mp4").touch()
    (d / "letter.mp4").write_text("Dear all,\n" * 500)
    (d / "half.mp4").write_bytes(ffmpeg("-i", a, "-f", "mp4", "-movflags", "+frag_keyframe", "-")[:900])
    want = {"song.mp3": "no picture", "photo.jpg": "is a photo", "empty.mp4": "ffmpeg can't read", "letter.mp4": "ffmpeg can't read", "half.mp4": "ffmpeg can't read", "nothing.mp4": "There is no file", ".": "is a folder"}
    wrong = []

    def fails(text, *args, **more):
        try:
            video.convert(*args, **more)
        except (video.Problem, OSError) as e:
            if text in video.reason(e) and not ((d / "new").exists() and os.listdir(d / "new")):
                return
            text = video.reason(e)
        wrong.append((args, text))
    for name, text in want.items():
        fails(text, d / name, d / "new")
    fails("There is no folder", a, d / "not" / "there")
    fails("It has 1 (?)", a, d / "new", sound="2")
    (d / "locked").mkdir(mode=0o555)
    if os.getuid():
        fails("Permission denied", a, d / "locked")
    b = d / "b.mkv"
    b.write_bytes(a.read_bytes()[:-20000])  # its end is missing: what is there is converted
    (v, *_), _ = probed(video.convert(b, d / "rest"))
    if not 20 < int(v["nb_read_packets"]) < 100:
        wrong.append((b, v["nb_read_packets"]))
    said = subprocess.run([sys.executable, video.__file__, a, "-o", d / "new"], capture_output=True, text=True, env={**os.environ, "PATH": str(d)})
    if said.returncode != 1 or "Something is missing on this computer" not in said.stderr:
        wrong.append(("no ffmpeg", said.stderr[-300:]))
    small = subprocess.run([sys.executable, video.__file__, a, "-o", d / "new"], capture_output=True, text=True, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (30000, 30000)))
    if small.returncode != 1 or "File too large" not in small.stderr or os.listdir(d / "new"):
        wrong.append(("no room", small.stderr[-300:], os.listdir(d / "new")))
    return not wrong, f"{len(want) + 6} reasons, wrong: {wrong}"


def stopped(d):
    """Ctrl+C in the middle: nothing is left"""
    a = make(d, test_film("640x360", 25, secs=40, to="-c:v mjpeg -c:a flac"))
    p = subprocess.Popen([sys.executable, video.__file__, a, "-o", d / "new"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
                         preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # what a script runs in the background would not hear of it
    for _ in range(6000):  # the computer may be slow, or busy
        time.sleep(.05)
        there = os.listdir(d / "new") if (d / "new").exists() else []
        if there and (d / "new" / there[0]).stat().st_size > 50000:
            break
    os.killpg(p.pid, signal.SIGINT)
    said = p.communicate(timeout=300)
    return p.returncode == 1 and "Stopped." in said[1] and len(there) == 1 and not os.listdir(d / "new"), f"{there}, then {os.listdir(d / 'new')}; {said[1].strip()[-200:]}"


BOTH = {"both kinds": 0, "the whole film": 1}  # a film with two kinds of pictures: which are watched
CHECKS = {
    **{f"exact, {n}": (exact, n) for n in FILMS},
    "together": (together, 44100, 30, 25, 40, .98),
    "together, 5 minutes": (together, 8000, 300, 10, 40, 1, {}, False),
    "codes missing": (codes_missing,),
    **{f"apart, {how}{'' if listed else ', no list'}": (apart, how, listed) for how in ("by the second", "sound ends", "sound pauses", "empty sound", "pictures end") for listed in (True, False)},
    "apart, by the second, slow card": (apart, "by the second", False, {"SECTOR": 4000}),
    "grey, packed as colours are": (grey,),
    "garbage in between": (dirt, True),
    "garbage in between, no list": (dirt, False),
    "together, slow drawing": (together, 44100, 30, 25, 40, .7, {"WORK": 220}),
    "together, slow card": (together, 44100, 30, 25, 40, .95, {"SECTOR": 4000, "WRITE": 60000}),
    "together, slow sound": (together, 44100, 30, 25, 40, .95, {"DECODE": 40000}),
    "together, card stalls": (together, 22050, 150, 20, 40, .95, {"STALL": 250}),
    "together, 48 kHz": (together, 48000, 30, 30, 40, .95),
    **{f"together, {n}{told}": (together, 44100, 30, 30, 40, most, slow, True, whole) for n, whole in BOTH.items()
       for told, most, slow in (("", .95, {}), (", slow card", .95, {"SECTOR": 4000, "WRITE": 60000}), (", own storage", .98, {"NANDPAGE": 6800}))},  # as long as a player takes for a page
    "jumps": (jumps, "a.avi", 22050, 20, "pcm_s16le"),
    "jumps, ADPCM": (jumps, "a.avi", 44100, 25, "adpcm_ima_wav"),
    "jumps, no list": (jumps, "a.avi", 22050, 20, "pcm_s16le", without_list),
    "jumps, no list, blocks of 2 s": (jumps, "a.avi", 8000, 25, "adpcm_ima_wav -ac 1 -block_size 8192", without_list, "mjpeg -q:v 4 -huffman default", 50, None, 1000),
    "jumps, AMV": (jumps, "a.amv", 22050, 18, "adpcm_ima_amv -ac 1 -block_size 1225", None, "amv"),
    "jumps, converted": (jumps, "a.avi", 44100, 25, "adpcm_ima_wav", as_converted),
    **{f"jumps, {n}": (jumps, "a.avi", 44100, 25, "adpcm_ima_wav", None, "mjpeg -q:v 4 -huffman default", 50, whole) for n, whole in BOTH.items()},
    "in time again": (in_time_again,),
    "in time after the menu, no list": (goes_on,),
    "in time while something comes and goes": (come_and_go, "card", 28, {}),
    "in time while something comes and goes, own storage": (come_and_go, "own", 45, {"NANDPAGE": 6800}),
    "in time with 30 pictures a second and all that lies over them": (come_and_go, "card", 34, {}, 30, 2400),
    "in time with 30 pictures a second and all that lies over them, own storage": (come_and_go, "own", 50, {"NANDPAGE": 6800}, 30, 2400, "a.avi", 1),
    "in time with 30 pictures a second and all that lies over them, only 96 MHz": (come_and_go, "own", 60, {"NANDPAGE": 6800, "LASTHOW": "0:0:3"}, 30, 2400, "a.avi", 2),
    **{f"jumps, {n}, no list": (jumps, "a.avi", 44100, 25, "adpcm_ima_wav", without_list, "mjpeg -q:v 4 -huffman default", 50, whole) for n, whole in BOTH.items()},
    "jumps, a list of the first half": (jumps, "a.avi", 22050, 20, "pcm_s16le", in_two),
    "jumps, a list that is wrong about the sound": (jumps, "a.avi", 22050, 20, "pcm_s16le", sound_elsewhere),
    "jumps, 4 GB": (jumps, "a.avi", 22050, 20, "pcm_s16le", four_gb),
    **{f"the chosen row, theme {i + 1}": (solid, i) for i in range(9)}, **{f"can be read, theme {i + 1}": (readable, i) for i in (0, 1, 7)},
    **{f"five rows, theme {i + 1}": (five, i) for i in (0, 1, 5)},
    "the sign between the times": (sign,),
    "the way to the menu": (way_in,),
    "a name that fits": (long_name, "Big Buck Bunny", False, True),
    "a name a little too long": (long_name, "Big Buck Bunny at the lake (2)"),
    "a long name": (long_name, "Big Buck Bunny 2008 1080p at the lake"),
    "a long name, upright": (long_name, "Big Buck Bunny 2008 at the lake", True),
    "a very long name": (long_name, "The very long name of a film that somebody has made in the holidays in the year 2024 at the sea"),
    "films of phones": (phones,),
    "goes on": (left, "A long name with ünïcödé — 日本語.avi"),
    "goes on, no list": (left, "a.avi", False),
    "goes on, no card": (left, "Видео из отпуска.avi", True, "own"),
    "first the display, then the card": (at_once,),
    "on the shelf, on a card": (on_shelf, "card"),
    "on the shelf, no card": (on_shelf, "own"),
    "on the shelf it moves": (moves,),
    "on the shelf, left there": (left_there, "card"),
    "on the shelf, left there, no card": (left_there, "own"),
    "on the shelf, it is dark there": (dark, "card"),
    "on the shelf, it is dark there, no card": (dark, "own"),
    "on the shelf, folders": (piles,),
    "on the shelf, nothing in a folder": (hollow,),
    "on the shelf, many": (flying, 1000, 130),
    "on the shelf, many, slow card": (flying, 4000, 250),
    "on the shelf, keys": (passing, 1000, 70),
    "on the shelf, keys, slow card": (passing, 4000, 130),
    "on the shelf, keys, many files": (passing, 1000, 70, 1000),
    "on the shelf, beside a heavy song": (beside_heavy,),
    "on the shelf, left in a long film": (left_in_a_long_one,),
    "each card knows its films": (each_card,), "places that did not answer are not replaced": (unanswered,),
    **{f"on the shelf, damaged {i}": (damaged_there, i) for i in range(4)},
    "lengths to 4 GB and back": (four_gb_away,),
    "a list that leads to nowhere": (list_to_nowhere,),
    **{f"every number, {end}": (every_number, end) for end in ("avi", "amv")},
    **{f"on the shelf, trouble {i}": (gone_there, i) for i in range(4)},
    "on the shelf, a button after nothing could be read": (heard,),
    **{f"on the shelf, legible, theme {i + 1}": (legible, i) for i in range(9)},
    "how to hold it, on a card": (how_to_hold, "card"),
    "how to hold it, no card": (how_to_hold, "own"),
    "it turns with the player": (turning,),
    "what follows lies as the film did": (next_lies,),
    "what follows, and an alarm in the same moment": (same_moment,),
    **{f"on the shelf, a crowd of others, {way}": (crowd, way) for way in ("FAT", "exFAT")}, "two hours without a button": (asleep,),
    "nothing behind it can be played": (none_follows,), "from Files": (from_files,), "Back as it ends": (as_it_ends,), "another card as it ends": (exchanged,),
    **{f"Bluetooth comes while the speaker sounds, {draw} us for a strip": (joined, draw) for draw in (1300, 5000, 9000, 14000)},
    "goes on, both kinds": (left_as_both, False),
    "goes on, both kinds, no sound": (left_as_both, True),
    "goes on, nothing can be written": (left, "a.avi", True, "own", False),
    "the other way round, on a card": (other_way, "card"),
    "the other way round, no card": (other_way, "own"),
    "exact, no card": (exact, "wide.avi", "own"),
    **{f"exact, {n}": (exact, "wide.avi", "card", whole) for n, whole in BOTH.items()},
    "full screen or whole, on a card": (choice, "card"),
    "full screen or whole, no card": (choice, "own"),
    "delete, on a card": (erase, "card"),
    "delete, no card": (erase, "own"),
    "delete, not possible": (not_erased,),
    **{f"{n}, {w}": (scene, n, w) for n in SCENES for w in ("card", "no card")},
    **{f"any keys, {i}": (monkey, i) for i in range(6)},
    **{f"trouble, {i}": (trouble, i) for i in range(8)},
    **{f"another film of that name, {n}": (another, n) for n in OTHERS},
    **{f"one reading fails: {way}": (fails_once, way) for way in FAILS_ONCE},
    "the card is out, and somebody has noticed it": (noticed,),
    **{f"damaged, {i}": (damaged, i) for i in range(12)},
    **{f"converted, {n}": (converted, n) for n in SOURCES},
    **{f"converted, colours {n}": (colours, *a) for n, a in {"of HD": ("1280x720", "bt709", "tv", 1), "of HD, unnamed": ("1280x720", "bt709", "tv", 0),
                                                              "of TV": ("640x480", "smpte170m", "tv", 0), "of cameras": ("640x480", "smpte170m", "pc", 1)}.items()},
    "converted, loud and quiet": (loudness,),
    "converted, too large": (too_large,),
    "converted, names": (new_names,),
    "converted, wrong files": (wrong_files,),
    "converted, stopped": (stopped,),
}


def main():
    atexit.register(shutil.rmtree, SHARED)
    if not shutil.which("ffmpeg"):
        print("skip: needs ffmpeg")
        return 0
    subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True, stdout=subprocess.DEVNULL)

    def one(name):
        f, *a = CHECKS[name]
        with tempfile.TemporaryDirectory() as d:
            try:
                good, text = f(Path(d), *a)
            except Exception as e:
                good, text = False, repr(e)[:800]
        return good, f"{'ok   ' if good else 'FAIL '} {name:28} {text}"
    fails = 0
    with ThreadPoolExecutor(JOBS) as pool:
        for good, text in pool.map(one, [n for n in CHECKS if ONLY in n]):
            fails += not good
            print(text, flush=True)
    return fails > 0


if __name__ == "__main__":
    sys.exit(main())
