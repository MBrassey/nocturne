#!/usr/bin/env python3
"""Test of nocturne add (tools/send.py and what it uses): films, songs, photos and books of every kind go into a folder, from there onto a
card and onto the player's own storage, and the simulator plays every one of them to its end, and shows it upright; storages that are full,
worn out or pulled out; broken off before every single step, and gone on with.
Usage: tools/test_send.py [part of a check's name]     JOBS=N (4), SEED=N (1)"""
import array
import base64
import colorsys
import contextlib
import errno
import hashlib
import itertools
import math
import os
import random
import re
import resource
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "sim")]
import ape  # noqa: E402
import fat  # noqa: E402
import photo  # noqa: E402
import storage  # noqa: E402
import video  # noqa: E402
import videos_test as sim  # noqa: E402
from rows import ENTRY  # noqa: E402
from usb import Problem  # noqa: E402

SEED, JOBS = int(os.environ.get("SEED", 1)), min(8, int(os.environ.get("JOBS", 4)))
X264 = "-c:v libx264 -preset ultrafast -pix_fmt yuv420p"
RATE = 25


# ---- films with a colour and a tone of their own, so that each can be told from the others ----

COLOURS = 12


def tone(i):
    return 400 + 90 * i


def film(f, i, how=f"{X264} -c:a aac", secs=2, size="320x180", rate=RATE, n=1):
    """n colours one after the other, from the i-th on, each for so many seconds, something white that moves, and the tone of each.
    how: options of ffmpeg, before them filters for the pictures and a | if there are any"""
    a, (filters, how) = [], (["null"] + how.split("|"))[-2:]
    for k in range(i, i + n):
        colour = "0x" + "".join(f"{round(c * 255):02x}" for c in colorsys.hsv_to_rgb(k % COLOURS / COLOURS, 1, 1))
        a += ["-f", "lavfi", "-i", f"color={colour}:s={size}:r={rate}:d={secs}[a];color=white:s=30x60:r={rate}:d={secs}[b];[a][b]overlay=x='mod(t*150,250)':y=60,setsar=1"]
        a += ["-f", "lavfi", "-i", f"sine={tone(k % COLOURS)}:r=44100:d={secs}"]
    join = ["-filter_complex", "".join(f"[{2 * k}:v][{2 * k + 1}:a]" for k in range(n)) + f"concat=n={n}:v=1:a=1[v][a];[v]{filters},format=yuv420p[w]", "-map", "[w]", "-map", "[a]"]
    f.parent.mkdir(parents=True, exist_ok=True)
    sim.ffmpeg(*a, *join, *how.split(), f)
    return f


def hue(picture):
    """Which of the colours most of a picture on the display has"""
    seen = {}
    for y in range(8, 160, 8):
        for x in range(8, 128, 8):
            p = picture[y][x]
            r, g, b = (p >> 11) / 31, (p >> 5 & 63) / 63, (p & 31) / 31
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            if s > .5 and v > .5:
                k = round(h * COLOURS) % COLOURS
                seen[k] = seen.get(k, 0) + 1
    return max(seen, key=seen.get) if seen else None


def played(d, root, seconds):
    """What the simulator shows and plays when the first film there is opened, on a card and without one: for each the pictures of a
    colour in a row, [colour, how many, how many of them differ from the one before], and the same for the tones, [tone, seconds]"""
    files = [(f, "/" + str(f.relative_to(root))) for f in sorted(root.rglob("*")) if f.is_file()]
    for where in ("card", "no card"):
        img, env = sim.put(d, where, files)
        r, said = sim.run(img, sim.OPEN + f"wait:{seconds * 1000:.0f},gaps:0", BLITLOG=d / "film", PCM=d / "pcm", **env, **sim.FAST)
        pictures, tones, last = [], [], None
        for _, now in sim.shown(d / "film", 0):
            k, now = hue(now), b"".join(line.tobytes() for line in now)
            if not pictures or pictures[-1][0] != k:
                pictures.append([k, 0, 0])
            pictures[-1][1] += 1
            pictures[-1][2] += now != last
            last = now
        pcm = array.array("h", (d / "pcm").read_bytes())[::2]
        for at in range(0, len(pcm) - 2205, 2205):  # 50 ms
            x = pcm[at:at + 2205]
            if max(x) < 500:
                continue
            f = sum(a < 0 <= b for a, b in zip(x, x[1:])) * 20
            off, k, n = min((abs(n * tone(k) - f), k, n) for k in range(COLOURS) for n in (1, 2))  # the sound of the AMV file has half as many samples
            if off > 25:  # half a tone and half silence, as between two films
                continue
            if not tones or tones[-1][0] != k:
                tones.append([k, 0])
            tones[-1][1] += .05 * n
        yield where, r, said, in_row(pictures, 3), in_row(tones, .3)


def in_row(seen, least):
    """Without what was there for a moment only, as between two films"""
    row = []
    for what, *n in seen:
        if n[0] > least:
            if row and row[-1][0] == what:
                row[-1] = [what, *map(sum, zip(row[-1][1:], n))]
            else:
                row.append([what, *n])
    return row


def all_played(d, root, want, secs, rate=RATE):
    """Did the player show and play these colours, one after the other, each for so many seconds? Returns what is wrong."""
    wrong = []
    for where, r, said, pictures, tones in played(d, root, len(want) * (secs + 1.5) + 2):
        if r:
            wrong.append(f"{where}: {said}")
        if tones and tones[0][0] != want[0] and tones[0][1] < 1:
            del tones[0]  # the player says hello
        if [p[0] for p in pictures] != want or any(p[1] < .9 * secs * rate or p[2] < .6 * min(p[1], secs * rate) for p in pictures):  # those of the AMV file count in pieces
            wrong.append(f"{where}, pictures: {pictures}")
        if [t[0] for t in tones] != want or any(t[1] < secs - .4 for t in tones):
            wrong.append(f"{where}, tones: {tones}")
    return wrong


# ---- the command ----

def alone(d):
    """No test may find a player or a drive of this computer: it has only those that are in d"""
    return f"""
import contextlib, places, usb
from pathlib import Path
d = Path({str(d)!r})
places.SYS, places.MOUNTS, places.WAIT = d / "sys", d / "mounts", 1
def nothing(*a):
    raise SystemExit("it went to the player")
usb.Usb = usb.Running = usb.drives = nothing
usb.plugged = lambda: None
"""


def add(d, *args, before="", **env):
    """tools/send.py with a cache in d; before: what happens before it starts"""
    return subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(HERE)!r}); import send, storage, video\n{alone(d)}\n{before}\nsend.main()", *map(str, args)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            env={**os.environ, "XDG_CACHE_HOME": str(d / "cache"), **env}, start_new_session=True,
                            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # a shell takes it away from what it starts in the background


def added(d, *args, **more):
    """(what it returned, what it said)"""
    p = add(d, *args, **more)
    return p.communicate(timeout=900)[0], p.returncode


def tree(root):
    return sorted(str(f.relative_to(root)) for f in root.rglob("*") if f.is_file())


def cached(d):
    return [f for f in tree(d / "cache") if not f.endswith(("/lock", "/books", "/playlist"))]


def summed(files):
    return {f: (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns, f.stat().st_ino) for f in files}


KINDS = {  # what is in them, as people have them
    "phone.mp4": f"{X264} -c:a aac",
    "camera.mov": f"{X264} -c:a pcm_s16le",
    "film.mkv": "-c:v libx265 -preset ultrafast -x265-params log-level=none -c:a ac3",
    "web.webm": "-c:v libvpx -deadline realtime -cpu-used 8 -c:a libvorbis",
    "new.webm": "-c:v libvpx-vp9 -deadline realtime -cpu-used 8 -c:a libopus",
    "old.avi": "-c:v mpeg4 -c:a libmp3lame",
    "windows.wmv": "-c:v wmv2 -c:a wmav2",
    "flash.flv": "-c:v flv1 -c:a libmp3lame",
    "disc.vob": "-c:v mpeg2video -c:a ac3 -f vob",
    "television.ts": "-c:v mpeg2video -c:a mp2",
    "small.amv": "scale=160:128|-r 25 -c:v amv -pix_fmt yuvj420p -c:a adpcm_ima_amv -ar 22050 -ac 1 -block_size 882",
    "ready.avi": "scale=160:90|-c:v mjpeg -huffman default -pix_fmt yuvj420p -c:a adpcm_ima_wav",
}
MORE_KINDS = {
    "first.mpg": "-c:v mpeg1video -c:a mp2",
    "film.ogv": "-c:v libtheora -c:a libvorbis",
    "tape.dv": "scale=720:576,setsar=16/15|-c:v dvvideo -ar 48000 -ac 2",
    "studio.mov": "-c:v prores -c:a pcm_s24le",
    "disc.m2ts": f"{X264} -c:a ac3",
    "ancient.3gp": "scale=176:144|-c:v h263 -c:a libopencore_amrnb -ar 8000 -ac 1 -b:a 12.2k",
    "part.f4v": f"{X264} -c:a aac -f mp4 -movflags +frag_keyframe",
    "no ending": f"{X264} -c:a aac -f matroska",
}


def kinds(d, which):
    """Every kind arrives, and is played to its end on a card and without one; the sources stay as they were, and nothing is done twice"""
    names = [f"{i:02} {name}" for i, name in enumerate(which)]
    with ThreadPoolExecutor(3) as several:
        files = list(several.map(lambda x: film(d / "from" / x[1], x[0], which[x[1][3:]]), enumerate(names)))
    before = summed(files)
    (d / "to").mkdir()
    said, code = added(d, *files, "--to", d / "to")
    want = sorted(f"Videos/{Path(n).stem}{'.amv' if n.endswith('.amv') else '.avi'}" for n in names)
    if code or tree(d / "to") != want or f"{len(files)} films are in" not in said or cached(d) or summed(files) != before:
        return False, f"{code}: {said}\n{tree(d / 'to')}, left: {cached(d)}"
    if not all(video.ready(d / "to" / f) for f in want):
        return False, "not ready: " + str([f for f in want if not video.ready(d / "to" / f)])
    there = summed(d / "to" / f for f in want)
    said, code = added(d, *files, "--to", d / "to")
    if code or summed(d / "to" / f for f in want) != there or tree(d / "to") != want or f"{len(files)} films are there already: Videos" not in said:
        return False, f"again, {code}: {said}\n{tree(d / 'to')}"
    wrong = all_played(d, d / "to", list(range(len(files))), 2)
    return not wrong, f"{len(files)} kinds" + "".join(f"\n  {w}" for w in wrong)


def parts(d, full=400000):
    """A film that is too long for one file becomes several, which the player shows as one; broken off between them, only the rest is copied"""
    f = film(d / "long.mp4", 0, secs=2, n=5)
    film_ = video.look(f)
    one, _ = video.make(film_, d)
    small = f"video.MOST = {full}"
    (d / "to").mkdir()
    cut = small + """
real, done = storage.Storage.rename, []
def rename(self, *a):
    if done:
        raise KeyboardInterrupt  # in the thread that copies: as good as a fault
    done.append(a)
    return real(self, *a)
storage.Storage.rename = rename
real_do = send.Work.do
def do(self, film, what):
    try:
        real_do(self, film, what)
    except KeyboardInterrupt:
        send.os._exit(9)
send.Work.do = do"""
    said, code = added(d, f, "--to", d / "to", before=cut)
    first = [n for n in tree(d / "to") if not Path(n).name.startswith(".")]
    if code != 9 or first != ["Videos/long part 1.avi"] or "It becomes" not in said:
        return False, f"broken off: {code}, {first}, {said}"
    before, made = summed([d / "to" / first[0]]), summed(d / "cache" / n for n in cached(d) if n.endswith(".avi"))
    said, code = added(d, f, "--to", d / "to", before=small + "\ndef never(*a): raise SystemExit('converted twice')\nvideo.make = never")
    there = tree(d / "to")
    n = len(there)
    if code or n < 3 or there != [f"Videos/long part {i + 1}.avi" for i in range(n)] or summed([d / "to" / first[0]]) != before or len(made) != n or cached(d):
        return False, f"gone on: {code}, {there}, {cached(d)}, {said}"
    marks = [video.mark_of((d / "to" / x).read_bytes()[:video.HEAD])[1:] for x in there]
    pictures = [sum(x[0] == b"00dc" for x in chunks(d / "to" / x)) for x in there]
    if marks != [(i + 1, i + 1 == n) for i in range(n)] or sum(pictures) != sum(x[0] == b"00dc" for x in chunks(one[0])) or max(pictures) > 1.5 * min(pictures):
        return False, f"{marks}, {pictures} pictures"
    said, code = added(d, f, "--to", d / "to", before=small)
    if code or tree(d / "to") != there or "is there already" not in said:
        return False, f"again: {code}, {said}"
    wrong = all_played(d, d / "to", list(range(5)), 2)
    return not wrong, f"{n} parts with {pictures} pictures" + "".join(f"\n  {w}" for w in wrong)


def chunks(f):
    b = f.read_bytes()
    at = b.index(b"movi") + 4
    end = at - 4 + struct.unpack_from("<I", b, at - 8)[0]
    while at < end:
        name, n = struct.unpack_from("<4sI", b, at)
        yield name, b[at + 8:at + 8 + n]
        at += 8 + n + n % 2


def players(d, root):
    """A player with these files on a card, and one that has them itself: (which, card, what the simulator needs besides)"""
    files = [(f, "/" + str(f.relative_to(root))) for f in sorted(root.rglob("*")) if f.is_file()]
    yield "card", sim.card(d / "card.img", files, "200M", ("-F", "32")), {}
    img = d / "own.img"
    with open(img, "wb") as f:
        f.truncate(200 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", img], check=True, stdout=subprocess.DEVNULL)
    fat.copy(root, img)
    yield "no card", "none", {"BUILTIN": img, "BUILTIN_WRITE": 0}


# ---- songs ----

PIECE = 2205  # of what is played so many samples are looked at together: the song number i has 20 + 5 * i waves in them, whatever its rate is
SONGS = {  # how it is made, and what becomes of it: its ending, the rate it is played with, and whether it is the same file
    "mp3.mp3": ("-c:a libmp3lame -b:a 192k -ar 44100", ".mp3", 44100, True),
    "slow.mp3": ("-c:a libmp3lame -ar 22050 -ac 1 -b:a 32k", ".mp3", 22050, True),
    "layer.mp2": ("-c:a mp2 -ar 48000", ".mp2", 48000, True),
    "fine.flac": ("-c:a flac -ar 96000 -sample_fmt s32 -bits_per_raw_sample 24", ".flac", 48000, True),
    "vorbis.ogg": ("-c:a libvorbis -ar 48000 -ac 2", ".ogg", 48000, True),
    "plain.wav": ("-c:a pcm_s16le -ar 44100", ".wav", 44100, True),
    "apple.m4a": ("-c:a aac -ar 44100", ".m4a", 44100, True),
    "radio.aac": ("-c:a aac -ar 44100", ".aac", 44100, True),
    "windows.wma": ("-c:a wmav2 -ac 2 -ar 44100", ".wma", 44100, True),
    "monkey.ape": ("ape", ".ape", 11025, True),
    "voice.opus": ("-c:a libopus", ".mp3", 48000, False),
    "lossless.m4a": ("-c:a alac -ar 44100", ".flac", 44100, False),
    "disc.aiff": ("-c:a pcm_s16be -ar 44100", ".flac", 44100, False),
}
MORE_SONGS = {
    "studio.flac": ("-c:a flac -ar 192000", ".flac", 48000, False),
    "exact.wav": ("-c:a pcm_f64le -ar 44100", ".flac", 44100, False),
    "six.flac": ("-c:a flac -ac 6 -ar 44100", ".flac", 44100, False),
    "pack.wv": ("-c:a wavpack -ar 44100", ".flac", 44100, False),
    "true.tta": ("-c:a tta -ar 44100", ".flac", 44100, False),
    "disc.ac3": ("-c:a ac3 -ac 2 -ar 44100", ".mp3", 44100, False),
    "phone.amr": ("-c:a libopencore_amrnb -ar 8000 -ac 1 -b:a 12.2k", ".mp3", 8000, False),
    "flac.oga": ("-c:a flac -ar 44100 -f ogg", ".flac", 44100, False),
    "web.webm": ("-c:a libvorbis -ar 44100", ".ogg", 44100, False),
    "pieces.m4a": ("-c:a aac -ar 44100 -movflags +frag_keyframe+empty_moov -f mp4", ".m4a", 44100, False),
    "wrapped.wav": ("-c:a libmp3lame -ar 44100", ".mp3", 44100, False),
    "cinema.dts": ("-c:a dca -strict -2 -ar 48000 -ac 2", ".mp3", 48000, False),
    "studio.dsf": ("dsd", ".flac", 44100, False),
    "no ending": ("-c:a libmp3lame -ar 44100 -f mp3", ".mp3", 44100, True),
}


def dsd(f, hz):
    """Sound as a studio has it for the SACD: 2.8 million bits in a second, whose mean follows it. ffmpeg only reads that"""
    rate, sums, last, bits = 2822400, 0, 0, []
    for i in range(rate // 20):  # in this time every tone comes back to where it was
        sums += .5 * math.sin(2 * math.pi * hz * i / rate) - last
        last = 1 if sums >= 0 else -1
        bits.append(last > 0)
    data = bytes(sum(bit << k for k, bit in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8)) * 60
    data = b"".join(data[i:i + 4096].ljust(4096, b"\x69") * 2 for i in range(0, len(data), 4096))
    f.write_bytes(b"DSD " + struct.pack("<3Q", 28, 92 + len(data), 0) + b"fmt " + struct.pack("<Q6IQ2I", 52, 1, 0, 2, 2, rate, 1, 3 * rate, 4096, 0) + b"data" + struct.pack("<Q", 12 + len(data)) + data)


def heard(pcm, rates):
    """For how long the songs with these rates are heard, one after the other: [seconds]"""
    waves = [sum(a < 0 <= b for a, b in zip(x, x[1:])) if max(x) > 500 else 0 for x in (pcm[i:i + PIECE] for i in range(0, len(pcm) - PIECE, PIECE))]
    seconds, at = [], 0
    for i, r in enumerate(rates):
        fits = [abs(n - 20 - 5 * i) < 2 for n in waves[at:]]
        first = next((i for i in range(len(fits) - 3) if all(fits[i:i + 3])), len(fits))
        last = next((i for i in range(first, len(fits)) if not any(fits[i:i + 3])), len(fits))
        seconds.append((last - first) * PIECE / r)
        at += last if first < len(fits) else 0
    return seconds


def songs(d, which):
    """Every kind arrives, is played to its end on a card and without one, and keeps its title and cover; nothing is done twice"""
    names, album = [f"{i:02} {name}" for i, name in enumerate(which)], d / "from/Evenings"
    album.mkdir(parents=True)
    sim.ffmpeg("-f", "lavfi", "-i", "color=red:s=900x900:d=1", "-frames:v", 1, d / "cover.png")

    def made(x):
        i, name = x
        how, hz = which[name[3:]][0].split(), (20 + 5 * i) * which[name[3:]][2] / PIECE
        if how == ["dsd"]:
            dsd(album / name, hz)
        if how == ["ape"]:
            (album / name).write_bytes(ape.ape([round(9000 * math.sin(2 * math.pi * hz * n / 11025)) for n in range(3 * 11025)], 11025, channels=1))
        if len(how) == 1:
            return album / name
        picture = ["-i", d / "cover.png", "-map", 0, "-map", 1, "-c:v", "copy", "-disposition:v:0", "attached_pic"] if name.endswith((".mp3", ".m4a")) and "-f" not in how else []
        sim.ffmpeg("-f", "lavfi", "-i", f"sine={hz}:r=48000:d=3,volume=3", *picture, "-metadata", f"title=Title {i}", "-metadata", "artist=The Lamps", *how, album / name)
        return album / name
    with ThreadPoolExecutor(3) as several:
        files = list(several.map(made, enumerate(names)))
    (d / "to").mkdir()
    before = summed(files)
    said, code = added(d, album, "--to", d / "to")
    want = [f"Music/Evenings/{Path(n).stem}{which[n[3:]][1]}" for n in names]
    if code or tree(d / "to") != sorted(want) or f"{len(names)} songs -> Music/Evenings" not in said or f"{len(names)} songs are in" not in said or cached(d) or summed(files) != before:
        return False, f"{code}: {said}\n{tree(d / 'to')}, left: {cached(d)}"
    same = [(f.name, which[f.name[3:]][3]) for f, to in zip(files, want) if (f.read_bytes() == (d / "to" / to).read_bytes()) != which[f.name[3:]][3]]
    lost = [to for i, to in enumerate(want) if not which[names[i][3:]][3] and to[-5:] != ".aac" and f"Title {i}" not in str(json_of(d / "to" / to)) and names[i][3:] not in ("phone.amr", "disc.ac3", "cinema.dts", "studio.dsf")]  # these have no place for it
    covers = [to for i, to in enumerate(want) if names[i].endswith((".mp3", "lossless.m4a")) and "attached_pic': 1" not in str(json_of(d / "to" / to))]
    if same or lost or covers:
        return False, f"the same file, or not: {same}; without title: {lost}; without cover: {covers}"
    there = summed(d / "to" / f for f in want)
    said, code = added(d, album, "--to", d / "to")
    if code or summed(d / "to" / f for f in want) != there or tree(d / "to") != sorted(want) or f"{len(names)} songs are there already: Music/Evenings" not in said:
        return False, f"again, {code}: {said}"
    wrong = []
    for where, img, env in players(d, d / "to"):
        r, said = sim.run(img, f"wait:3500,play,wait:600,play,wait:600,play,wait:{len(names) * 4000 + 2000}", PCM=d / "pcm", SONGS=1, **env)
        seconds = heard(array.array("h", (d / "pcm").read_bytes())[::2], [which[n[3:]][2] for n in names])
        if r or any(not 2.6 < s < 3.4 for s in seconds):
            wrong.append(f"{where}: {[(n, round(s, 1)) for n, s in zip(names, seconds) if not 2.6 < s < 3.4]} {said if r else ''}")
    return not wrong, f"{len(files)} kinds" + "".join(f"\n  {w}" for w in wrong)


def json_of(f):
    import json
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", f], capture_output=True).stdout)


# ---- photos: red at the top left, green at the top right, blue at the bottom left, yellow at the bottom right ----

CORNERS = (220, 30, 30), (30, 180, 30), (30, 30, 220), (230, 220, 30)
HELD = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90,
        7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}  # what the camera has done to it, by the number that it notes


def corners(w, h):
    im = Image.new("RGB", (w, h))
    for i, c in enumerate(CORNERS):
        im.paste(c, (i % 2 * (w // 2), i // 2 * (h // 2), w, h))
    return im


def in_corners(im):
    """Which of the colours is in each corner of a picture"""
    seen = [im.getpixel((im.width * (1 + 2 * (i % 2)) // 4, im.height * (1 + 2 * (i // 2)) // 4)) for i in range(4)]
    return [min(range(4), key=lambda k: sum(abs(a - b) for a, b in zip(CORNERS[k], p[:3]))) for p in seen]


def exif(held, day="2021:07:12 15:30:00"):
    e = Image.Exif()
    e[0x112] = held
    e[0x132] = "2022:01:01 00:00:00"
    e.get_ifd(0x8769)[0x9003] = day
    return e


SMALL = {  # made with heif-enc of libheif, which not every computer has: 256 x 192, turned to the right; the first one is in four pieces, as from an iPhone
    "iphone.heic":
        "0000SW^{RQXk}?*00000ZE0pPXk}?*ZE0a<0007HZDn*}000000000XXk=`10000000000aA{+7000000000000000000005NTv#bN~PW0RaF2zyJUMbZKmFV*vmF07O6l1pom60RR91000000RR91"
        "000002mk^A0000000M{r0RR9100000H~<3x0000000O`O0RR9100000IsgO!0000000Q~|0RR9100000EdT`o0000000Sog0RR9100000EdT%jcWG&EW&i*H000F5000$fZf0cy000000RRAJa%p4$"
        "0000LX>Mj^0ssI300IC2Xm(>U000006=`l}WdZ;I0RRI40BCk&F#rGn02OI&W@Q2Z00965003xqV=({#000$fZf0cy000311pokOc4ILB0000EaA|aH00000009610S;+!a&Q0u0Mlu3V{ZTe02FC+"
        "aAg1h000000RR910KfnM0C#A1V?zN0Z~y=RkN^Mx0018F0Q~*<_y7P817H9F02n|43<3ZD18@KU0|1Z!00RI30{|Yn0zhE^0RSpO0RaPW00093kN^M!000939-t5)AX#ptlA7k=A)vs3000bt00093"
        "gkk^z00%??!E&%7KmY&$6Ju{|a&BX6cmM$a4FCp!0000KX>)L8000000001h0001h0000GaA|mH000000|*ER00009X>xCL0{{R3Gih*bVE_OC000001pomA0fhsG00IPp0|W&C0|bHt1O)&D1cCzu"
        "1poyEf&&Bv0000WX>w&|000000000KWNB?@0096500IC500aO90002gZDe6|0000qC;_in`3{m_|M8x`|6)=@=C`9886)sNT!?S~_1o2d06#zLlhZK3kaL2-F#CEg9%^*l0000sC;_in`3{m_|H0?~"
        "=dyqOeq6@JNc<1iE6wl!f*05N(d~aa)R~3^gPauzE}@;q5+a<coi_jg04XQ|uUPpGl3)M#_PmeH>VNePjBI3&!2XDT|B|n-`rxj;i*^*K=s%zU001c{0k2s34w7FN_i11M&YdJUhKy`vkHG$jfB)nV"
        "^<S?q&*e8^N{)m2",
    "tiny.avif":
        "0000SW^{RQVRmU|00000ZE0pPVRmU|ZE0a<0002=ZDn*}000000000XXk=`10000000000aA{+700000000000000000000B57=IV*mgE07O6l0RRC2000017ytnP00000003M7001LtX>Mi!00000"
        "0RR916=`l}WdZ;I000310AY48F#rGn01j|zbZr0t000010001VX>f9I0000~X>en20000CVRkV?fdC8u0000JV{dG7ZewhC0096E00w{n000zeb8uw<0000000961006)M000nhX?SS>000032nYxO"
        "000STa&L440000OX>e^}0000000001009Mo0s{nv0001FZDe6|5&#Mc7#;ub+8`mI(10>b60zaocykOez@b0@&&nysltN;#e+OvMB4#!EPY1<<>Ny$JftkMyoii3+nJi9gG|FbY4e9RccWxlC!(lEX"
        ";ux6%<$%<F27v^O",
}


def raw(f, preview):
    """What a camera writes: a table like that of a TIFF file, a small picture, and one that is large enough"""
    small, day = f.with_suffix(".small"), b"2021:07:12 15:30:00\0"
    corners(160, 120).save(small, "JPEG")
    small, large = small.read_bytes(), preview.read_bytes()
    entries = [(0x112, 3, 1, 6), (0x132, 2, 20, 8 + 2 + 5 * 12 + 4), (0x111, 4, 1, 4000), (0x117, 4, 1, len(small)), (0x103, 4, 1, 6)]
    head = b"II*\0\x08\0\0\0" + struct.pack("<H", len(entries)) + b"".join(struct.pack("<HHII", *e) for e in entries) + bytes(4) + day
    f.write_bytes(head.ljust(4000, b"\0") + small + b"\xff\xd9" * 50 + large + os.urandom(20000))


def photoshop(f, im):
    """As Photoshop writes it: one color after the other, each line packed by itself"""
    rows = []
    for color in im.split():
        for y in range(im.height):
            row = b""
            for value, same in itertools.groupby(color.crop((0, y, im.width, y + 1)).tobytes()):
                for n in range(len(list(same)), 0, -128):
                    row += bytes([(257 - min(n, 128)) & 255, value])
            rows.append(row)
    f.write_bytes(b"8BPS\0\1" + bytes(6) + struct.pack(">HIIHH", 3, im.height, im.width, 8, 3) + bytes(12) + b"\0\1" + b"".join(struct.pack(">H", len(r)) for r in rows) + b"".join(rows))


def make_photos(d):
    """Photos of every kind that this computer can make: {name: is it wide?}"""
    d.mkdir(parents=True)
    wide, high = corners(1200, 900), corners(900, 1200)
    for n, turn in HELD.items():
        im = wide if n % 2 else high
        (im.transpose(turn) if turn is not None else im).save(d / f"held {n}.jpg", quality=92, exif=exif(n))
    wide.save(d / "DSC01234.jpg", exif=exif(1))
    wide.save(d / "progressive.jpg", progressive=True, quality=92)
    wide.convert("CMYK").save(d / "print.jpg", quality=95)
    corners(320, 240).save(d / "small.jpg", quality=95)
    high.save(d / "screen.png")
    clear = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
    clear.paste(corners(600, 400), (100, 100))
    clear.save(d / "clear.png")
    high.transpose(HELD[6]).save(d / "web.webp", quality=90, exif=exif(6).tobytes())
    wide.save(d / "scan.tif")
    wide.save(d / "old.bmp")
    wide.quantize(16).save(d / "still.gif")
    frames = [Image.blend(corners(480, 360), Image.new("RGB", (480, 360), "white"), .1 * n).quantize(16) for n in range(4)]
    frames[0].save(d / "moves.gif", save_all=True, append_images=frames[1:], duration=200, loop=0)
    corners(4000, 500).save(d / "strip.jpg", quality=90)
    photoshop(d / "layers.psd", wide)
    sim.ffmpeg("-i", d / "old.bmp", "-c:v", "jpeg2000", "-pix_fmt", "rgb24", d / "archive.jp2")
    high.transpose(HELD[6]).save(d / "camera.tmp", "JPEG", quality=90)
    raw(d / "camera.dng", d / "camera.tmp")
    for tmp in d.glob("camera.[ts]m*"):
        tmp.unlink()
    for name, text in SMALL.items():
        (d / name).write_bytes(base64.b85decode(text))
    lacks = []
    if shutil.which("heif-enc"):
        wide.save(d / "wide.png")
        for name, how in (("phone.heic", ["--cut-tiles", "512"]), ("turned.heic", ["--cut-tiles", "256", "--rotate-cw", "90"]), ("mirror.heic", ["--flip-h"]), ("new.avif", ["-A"])):
            subprocess.run(["heif-enc", "-q", "85", *how, d / "wide.png", "-o", d / name], check=True, capture_output=True)
        (d / "wide.png").unlink()
    else:
        lacks.append("larger ones of HEIC and AVIF (no heif-enc)")
    if shutil.which("cjxl"):
        wide.save(d / "x.png")
        subprocess.run(["cjxl", d / "x.png", d / "next.jxl"], check=True, capture_output=True)
        (d / "x.png").unlink()
    else:
        lacks.append("JPEG XL (no cjxl)")
    return lacks


def photos(d):
    """Every kind arrives, upright, not larger than it can be seen, with its day and a small picture inside; and the player shows each"""
    lacks, wrong = make_photos(d / "from/Trip"), []
    files = sorted((d / "from/Trip").iterdir())
    for f in files:
        os.utime(f, (1600000000, 1600000000))  # 13 Sep 2020
    (d / "to").mkdir()
    said, code = added(d, d / "from/Trip", "--to", d / "to")
    want = {f"Photos/Trip/{f.stem}{'.gif' if f.name == 'moves.gif' else '.jpg'}": f.name for f in files}
    if code or tree(d / "to") != sorted(want) or f"{len(files)} photos -> Photos/Trip" not in said or cached(d):
        return False, f"{code}: {said}\n{sorted(set(want) ^ set(tree(d / 'to')))}, left: {cached(d)}"
    order = {**dict.fromkeys(["turned.heic", *SMALL], [2, 0, 3, 1]), "mirror.heic": [1, 0, 3, 2]}
    for to, name in want.items():
        im = Image.open(d / "to" / to)
        long, b, e = max(im.size), (d / "to" / to).read_bytes(), im.getexif()
        if name == "moves.gif":
            good = long == 240 and im.n_frames == 4 and photo.mark_of(b[:1024])
        else:
            inner = e.get_ifd(0x8769)
            taken = "2021:07:12 15:30:00" if name.startswith(("held", "DSC")) or name in ("web.webp", "camera.dng") else "2020:09:13"
            at = b.index(b"\xff\xd8\xff", 2)
            (d / "tiny.jpg").write_bytes(b[at:at + 9000])
            tiny = Image.open(d / "tiny.jpg")
            n = {"strip.jpg": (1600, 200), "small.jpg": (320, 240), "clear.png": (640, 480), **dict.fromkeys(SMALL, (192, 256))}.get(name, (640, 480) if im.width > im.height else (480, 640))
            good = im.size == n and photo.jpeg(b)[2:] == (0, 3) and im.layer[0][1:3] == (2, 2) and e.get(0x112) == 1 and inner.get(0x9003, "").startswith(taken) and len(b) < 130000 \
                and max(tiny.size) == (320 if name == "strip.jpg" else 160) and abs(tiny.width / tiny.height / im.width * im.height - 1) < .02 and in_corners(tiny.convert("RGB")) == in_corners(im) \
                and "NOCT" not in str(e)
        if not good or name != "clear.png" and in_corners(im.convert("RGB")) != order.get(name, [0, 1, 2, 3]) or name == "clear.png" and min(im.getpixel((5, 5))) < 245 \
                or abs((d / "to" / to).stat().st_mtime - 1600000000) > 2:
            wrong.append((name, im.size, len(b), in_corners(im.convert("RGB")), dict(e), e.get_ifd(0x8769)))
    if wrong:
        return False, "".join(f"\n  {w}" for w in wrong)
    there = summed(d / "to" / f for f in want)
    said, code = added(d, d / "from/Trip", "--to", d / "to")
    if code or summed(d / "to" / f for f in want) != there or tree(d / "to") != sorted(want) or f"{len(files)} photos are there already: Photos/Trip" not in said:
        return False, f"again, {code}: {said}"
    show = "wait:3500,next,next,next,play,wait:300," + "next,wait:120," * ENTRY["photos"] + "play,wait:900,play,wait:6500,"  # the only folder is open at once
    sorted_ = sorted(want, key=lambda x: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", x.lower())])
    for where, img, env in players(d, d / "to"):
        steps = ["expect:text=12 Jul 2021$," * ("DSC" in to) + f"shot:{d}/{i:02}.ppm," for i, to in enumerate(sorted_)]  # where the name says nothing, the player shows the day
        r, said = sim.run(img, show + "next,wait:6500,".join(steps) + "wait:10", **env)
        if r:
            wrong.append(f"{where}: {said}")
            continue
        for i, to in enumerate(sorted_):
            shot, im = Image.open(d / f"{i:02}.ppm").convert("RGB"), Image.open(d / "to" / to)
            by = min(shot.width / im.width, shot.height / im.height)
            w, h = round(im.width * by), round(im.height * by)
            x, y = (shot.width - w) // 2, (shot.height - h) // 2
            if want[to] not in ("clear.png", "strip.jpg") and in_corners(shot.crop((x, y, x + w, y + h))) != order.get(want[to], [0, 1, 2, 3]):
                wrong.append(f"{where}: {to}")
    return not wrong, f"{len(files)} kinds" + "".join(f", without {x}" for x in lacks) + "".join(f"\n  {w}" for w in wrong)


# ---- books ----

STORY = "The lamp burned low, and nobody spoke. Rain ran down the windows of the old house by the sea. "


def make_books(d):
    d.mkdir(parents=True)
    chapters = [(f"Chapter {i}", [STORY * 3] * 12) for i in (1, 2, 3)]
    html = "".join(f"<h2>{t}</h2>" + "".join(f"<p>{p}</p>" for p in ps) for t, ps in chapters)
    page = f"<html><head><title>{{}}</title><meta name='author' content='Ann Author'></head><body><h1>{{}}</h1>{html}</body></html>"
    (d / "page.html").write_text(page.format("The Web", "The Web"))
    (d / "Wrapped.txt").write_text("WRAPPED\n\nby Ann Author\n\n\n" + "\n\n\n".join(f"{t}\n\n" + "\n\n".join(ps) for t, ps in chapters))
    (d / "russian.fb2").write_text("<?xml version='1.0' encoding='windows-1251'?><FictionBook><description><title-info><author><first-name>Ann</first-name><last-name>Author</last-name></author>"
                                   "<book-title>Лампа</book-title></title-info></description><body>" + "".join(f"<section><title><p>{t}</p></title>" + "".join(f"<p>{p}</p>" for p in ps) + "</section>" for t, ps in chapters)
                                   + "</body></FictionBook>", encoding="cp1251")
    with zipfile.ZipFile(d / "real.epub", "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", "<container><rootfiles><rootfile full-path='a.opf' media-type='application/oebps-package+xml'/></rootfiles></container>")
        z.writestr("a.opf", "<package xmlns:dc='http://purl.org/dc/elements/1.1/'><metadata><dc:title>The Epub</dc:title><dc:creator>Ann Author</dc:creator></metadata><manifest><item id='a' href='a.xhtml' "
                   "media-type='application/xhtml+xml'/></manifest><spine><itemref idref='a'/></spine></package>")
        z.writestr("a.xhtml", page.format("The Epub", "The Epub"))
    with zipfile.ZipFile(d / "packed.fb2.zip", "w") as z:
        z.writestr("b.fb2", (d / "russian.fb2").read_bytes().replace("Лампа".encode("cp1251"), "Дождь".encode("cp1251")))
    if shutil.which("pdftotext"):
        import test_book
        shutil.rmtree(test_book.DIR)  # it makes that for itself
        lines = [(60, 790 - 16 * i, 10, "The lamp burned low, and nobody spoke. Rain ran down.") for i in range(40)]
        (d / "print.pdf").write_bytes(test_book.pdf([[(100, 600, 24, "The Print"), (150, 500, 14, "by Ann Author")]] + [[(60, 810, 18, f"Chapter {n}"), *lines] for n in (1, 2, 3)]))
    return ["The Web - Ann Author", "Wrapped - Ann Author", "Лампа - Ann Author", "The Epub - Ann Author", "Дождь - Ann Author"] + ["The Print - Ann Author"] * (d / "print.pdf").exists()


def books(d):
    """Every kind arrives as a text with its title, and the player opens each; the same book is not converted twice"""
    want = sorted(f"Books/Shelf/{x}.txt" for x in make_books(d / "from/Shelf"))
    (d / "to").mkdir()
    (d / "from/Shelf/kindle.azw3").write_bytes(b"x" * 60 + b"BOOKMOBI" + bytes(100))
    said, code = added(d, d / "from/Shelf", "--to", d / "to")
    if code != 1 or tree(d / "to") != want or "Not added: kindle.azw3: Kindle books can't be read here" not in said or f"{len(want)} books are in" not in said or cached(d):
        return False, f"{code}: {said}\n{tree(d / 'to')}, {want}"
    (d / "from/Shelf/kindle.azw3").unlink()
    never = "import things\ndef never(*a): raise SystemExit('converted twice')\nthings.Book.make = never"
    said, code = added(d, d / "from/Shelf", "--to", d / "to", before=never)
    if code or tree(d / "to") != want or f"{len(want)} books are there already: Books/Shelf" not in said:
        return False, f"again: {code}: {said}"
    (d / "cache/nocturne/add/books").unlink()
    said, code = added(d, d / "from/Shelf", "--to", d / "to")  # on another computer it has to be converted, and is found to be the same
    if code or tree(d / "to") != want or said.count("It was there already.") != len(want):
        return False, f"without its notes: {code}: {tree(d / 'to')}: {said}"
    show = "wait:3500,next,next,next,play,wait:300," + "next,wait:120," * ENTRY["books"] + "play,wait:900,"
    wrong = []
    for where, img, env in players(d, d / "to"):
        for i, to in enumerate(want):  # in the list of chapters an invisible sign stands before each
            r, said = sim.run(img, show + "down,wait:200," * i + "play,wait:2500,expect:screen=12,next,wait:900,play,wait:300,down,wait:200,expect:text=Chapters$,play,wait:2500,"
                              + f"expect:text=\u034f{Path(to).stem.split(' - ')[0]}$,expect:text=\u034fChapter 3$", **env)
            wrong += [f"{where}, book {i}: {said}"] if r else []
    return not wrong, f"{len(want)} kinds" + "".join(f"\n  {w}" for w in wrong)


SLOW = """
import time
storage.BLOCK, storage.SETTLE = 1 << 16, 1 << 17
real = storage.Storage.write
def write(self, f, data):
    time.sleep(.04)
    real(self, f, data)
storage.Storage.write = write"""
TELLS = """
import things
def noted(make):
    def made(self, *a):
        self.new = True
        return make(self, *a)
    return made
for kind in things.Film, things.Song, things.Photo, things.Cover, things.Book:
    kind.make = noted(kind.make)
convert = things.Thing.convert
def told(self, *a):
    convert(self, *a)
    if vars(self).pop("new", None):
        print(f"converted {self.path.name}.", flush=True)
things.Thing.convert = told
print("begun", flush=True)"""


def stopped(d, seed, how):
    """Ended again and again at any moment: nothing half ever has a name, each is converted once, and at last all are there"""
    rnd, base = random.Random(f"{SEED} {seed}"), d / "from"
    for i, x in enumerate("ab"):
        film(base / f"Films/{x}.mp4", i, secs=5)
    for i, name in enumerate(("Songs/c.opus", "Songs/d.m4a", "Songs/e.mp3")):
        (base / name).parent.mkdir(exist_ok=True)
        sim.ffmpeg("-f", "lavfi", "-i", f"sine={tone(i)}:d=30", "-c:a", ("libopus", "alac", "libmp3lame")[i], base / name)
    for i, name in enumerate(("Songs/cover.webp", "Trip/f.png", "Trip/g.jpg", "Trip/h.jpg")):
        (base / name).parent.mkdir(exist_ok=True)
        corners(1200, 900 + i).save(base / name)
    shelf = [x for x in make_books(base / "Shelf") if not x.startswith(("The Web", "Wrapped"))]  # texts and pages stay out of this mixture
    (base / "all.m3u").write_text("Songs/c.opus\nSongs/d.m4a\nSongs/e.mp3\n")
    want = sorted(["Videos/from/Films/a.avi", "Videos/from/Films/b.avi", "Music/from/Songs/c.mp3", "Music/from/Songs/d.flac", "Music/from/Songs/e.mp3", "Music/from/Songs/cover.jpg", "Music/from/all.m3u8",
                   *(f"Photos/from/Trip/{x}.jpg" for x in "fgh"), *(f"Books/from/Shelf/{x}.txt" for x in shelf)])
    (d / "to").mkdir()
    said, runs, seen = "", 0, {}
    while True:
        runs += 1
        p, lines, begun = add(d, base, "--to", d / "to", before=SLOW + TELLS), [], threading.Event()

        def read():
            for line in p.stdout:
                lines.append(line)
                if line == "begun\n":
                    begun.set()
        reader = threading.Thread(target=read)
        reader.start()
        begun.wait(900)
        if runs < 14:
            time.sleep(rnd.uniform(0, .5) if runs == 1 else rnd.choice((rnd.uniform(0, .5), rnd.uniform(0, 3))))  # no computer is through after half a second: SLOW
            sent = p.poll() is None
            if sent and how == signal.SIGINT:
                os.killpg(p.pid, how)  # as Ctrl+C does it
            elif sent:
                p.send_signal(how)
        p.wait(900)
        reader.join()
        out = "".join(lines)
        finished = f"and {len(shelf)} books are in" in out  # it can also have come too late
        if runs < 14 and sent and how != signal.SIGKILL and not finished and (p.returncode != 1 or "goes on where it was" not in out):
            return False, f"{how.name}: {p.returncode}, {out[-500:]}"
        said += out
        for f, now in summed(f for f in (d / "to").rglob("*") if f.is_file() and not f.name.startswith(".")).items():
            if seen.setdefault(f, now) != now:
                return False, f"it had its name before it was whole: {f}"
        if finished:
            break
        if runs > 14:
            return False, f"it does not come to an end: {out[-800:]}"
    twice = [line for line in said.splitlines() if line.startswith("converted") and said.count(line) > 1]
    spoilt = [f for f in want if f.startswith("Videos") and not video.ready(d / "to" / f)] if tree(d / "to") == want else ["?"]
    for f in want if spoilt == [] else ():
        if f.startswith("Photos"):
            Image.open(d / "to" / f).load()
        elif f.startswith("Music") and not f.endswith("m3u8"):
            sim.ffmpeg("-xerror", "-i", d / "to" / f, "-f", "null", "-")
    ok = runs > 1 and not spoilt and not cached(d) and not twice and said.count("converted") == 8 + len(shelf)
    return ok, f"{runs} runs" + ("" if ok else f", twice: {twice}, spoilt: {spoilt}, {said.count('converted')} converted, {sorted(set(tree(d / 'to')) ^ set(want))}, {cached(d)}, {said[-600:]}")


def at_once(d):
    """Ended before it has looked at anything: the same words, and no list of places in the program"""
    for how in (signal.SIGINT, signal.SIGTERM):
        said, code = added(d, film(d / "a.mp4", 1, secs=1, size="64x36"), "--to", d, before=f"import os\nos.nice = lambda n: os.kill(os.getpid(), {int(how)}) or 0")
        if code != 1 or said.strip() != "Stopped. The same command goes on where it was.":
            return False, f"{how.name}: {code}, {said}"
    return True, "two ways"


def folders(d):
    """Folders keep their names, as far as the player and its card can have them; what is no film stays out; links that lead back do no harm"""
    a = film(d / "a.mp4", 1, secs=1, size="64x36")
    b, trip = film(d / "b.mp4", 2, secs=1, size="64x36").read_bytes(), d / "Trip: 2026?"
    long = "ä" * 120
    for i, name in enumerate(("Day 1/Beach.mp4", "Day 1/beach.MKV", "Day 10/x.mp4", "Day 2/con.mp4", "Day 2/u\u0308ber.mp4", f"{long}/{long}.mp4", "1/2/3/4/5/6/7/8/9/10/deep.mp4", "Day 2/ .mp4")):
        f = trip / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b + bytes([i]))  # none is the same as another
    for name, text in (("readme.txt", "a text"), ("film.nfo", "General\n"), ("Day 2/film.srt", "1\n00:00:01,000 --> 00:00:02,000\nHello\n"), (".hidden.mp4", "x"), ("Thumbs.db", "x")):
        (trip / name).write_text(text)
    (trip / "Day 1/back").symlink_to(trip)
    (trip / "Day 1/nowhere.mp4").symlink_to(d / "nowhere")
    os.mkfifo(trip / "Day 1/pipe.mp4")
    (d / "to/VIDEOS/trip_ 2026_").mkdir(parents=True)
    (d / "to/VIDEOS/trip_ 2026_/Day 1").write_text("a file where a folder should be")
    said, code = added(d, trip, a, trip / "Day 1/Beach.mp4", "--to", d / "to")
    there, top = tree(d / "to"), "VIDEOS/trip_ 2026_"
    two = [f"{top}/Day 1 (2)/{x}.avi" for x in (("Beach", "beach (2)") if f"{top}/Day 1 (2)/Beach.avi" in there else ("beach", "Beach (2)"))]  # whichever was ready first
    want = sorted(["VIDEOS/a.avi", f"{top}/Day 1", *two, f"{top}/Day 10/x.avi", f"{top}/Day 2/con_.avi", f"{top}/Day 2/Film.avi",
                   f"{top}/Day 2/\u00fcber.avi", f"{top}/1/2/3/4/5/6/7/deep.avi"])
    odd = [f for f in there if f not in want]
    ok = not code and [f for f in want if f not in there] == [] and len(odd) == 1 and re.fullmatch(f"{top}/ä+/ä+[.]avi", odd[0]) and len(odd[0].encode()) < 290 and "3 other files" in said
    return bool(ok), f"{len(there)} files" + ("" if ok else f": missing {[f for f in want if f not in there]}, more {odd}, {code}: {said}")


def wrong(d):
    """What can't be done is said, with the reason, and the others arrive"""
    good, w = film(d / "good.mp4", 1, secs=1, size="64x36"), d / "w"
    w.mkdir()
    sim.ffmpeg("-i", good, "-c", "copy", "-encryption_scheme", "cenc-aes-ctr", "-encryption_key", "00" * 16, "-encryption_kid", "11" * 16, w / "shop.mp4")
    sim.ffmpeg("-i", good, "-vn", "-c", "copy", "-f", "mp4", "-encryption_scheme", "cenc-aes-ctr", "-encryption_key", "00" * 16, "-encryption_kid", "11" * 16, w / "shop.m4a")
    sim.ffmpeg("-i", good, "-vn", d / "song.mp3")
    corners(640, 480).save(d / "photo.jpg")
    (d / "tale.txt").write_text(STORY * 20)
    (w / "empty.mkv").touch()
    (w / "text.avi").write_text("Dear all,\n" * 500)
    (w / "cut.mp4").write_bytes(good.read_bytes()[:3000])
    (w / "cut.jpg").write_bytes((d / "photo.jpg").read_bytes()[:300])
    (w / "noise.mp3").write_bytes(random.Random(SEED).randbytes(5000))
    (w / "noise.heic").write_bytes(b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + random.Random(SEED).randbytes(5000))
    (w / "script.avs").write_text("Version()\n")
    (w / "letter.nfo").write_text("General\nComplete name : film.mkv\n")
    (w / "lies.mp4").write_bytes(struct.pack(">I4sQ", 1, b"ftyp", 0) + struct.pack(">I4sQ", 1, b"free", 2**63) + bytes(100))
    (w / "old.doc").write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + bytes(600))
    with zipfile.ZipFile(w / "songs.zip", "w") as z:
        z.write(d / "song.mp3", "a.mp3")
        z.write(d / "song.mp3", "b.mp3")
    nothing = "is no film, song, photo or book, or it is damaged"
    want = {"shop.mp4": "is protected against copying", "shop.m4a": "is protected against copying", "empty.mkv": "is empty", "text.avi": nothing, "cut.mp4": "its end is missing", "cut.jpg": "damaged",
            "noise.mp3": nothing, "noise.heic": "damaged", "script.avs": nothing, "letter.nfo": nothing, "lies.mp4": "its end is missing", "old.doc": "This is an old Word file", "songs.zip": "is an archive. Unpack it",
            "gone.mp4": "There is no file"}
    (d / "to").mkdir()
    fine, there = (good, d / "song.mp3", d / "photo.jpg", d / "tale.txt"), ["Books/tale.txt", "Music/Songs/song.mp3", "Photos/photo.jpg", "Videos/good.avi"]
    said, code = added(d, *(w / n for n in want), *fine, "--to", d / "to")
    bad = [n for n, text in want.items() if not re.search(f"Not added: .*{re.escape(n)}.*{text}|Not added: {text}.*{re.escape(n)}", said)]
    if code != 1 or bad or tree(d / "to") != there or f"{len(want)} files were not added" not in said or "1 film, 1 song, 1 photo and 1 book are in" not in said:
        return False, f"{code}, not said: {bad}, {tree(d / 'to')}: {said}"
    said, code = added(d, w, "--to", d / "to")  # of a folder only those are told one by one that claim to be something
    if code != 1 or said.count("Not added:") != 10 or "3 other files" not in said or tree(d / "to") != there:
        return False, f"the folder: {code}: {said}"
    (d / "nothing").mkdir()
    said, code = added(d, d / "nothing", "--to", d / "to")
    if code != 1 or said != "There is nothing for the player in it.\n":
        return False, f"nothing: {code}: {said}"
    said, code = added(d, *fine, "--to", d / "to", PATH=str(d))
    if code != 1 or said.count("Something is missing on this computer") != 1 or "Not added" in said:
        return False, f"without ffmpeg: {code}: {said}"
    shutil.rmtree(d / "to/Books")
    said, code = added(d, d / "song.mp3", d / "tale.txt", "--to", d / "to", PATH=str(d))  # for these it is not needed
    if code or tree(d / "to") != there:
        return False, f"what needs no ffmpeg: {code}: {said}"
    return True, f"{len(want) + 3} reasons"


def belongs(d):
    """Songs keep their folder, their cover and their lyrics; a single one gets a folder; what lies beside them stays out; playlists lead to
    the songs, whatever these are called by now"""
    base, seen = d / "from/Mixed", {}

    def song(name, i, how="-c:a libmp3lame", **tags):
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        sim.ffmpeg("-f", "lavfi", "-i", f"sine={tone(i)}:d=1", *(x for k, v in tags.items() for x in ("-metadata", f"{k}={v}")), *how.split(), base / name)
    song("Evenings: 1/01 one.opus", 1, "-c:a libopus")
    song("Evenings: 1/02 two.mp3", 2)
    song("Loose/three.mp3", 3)
    song("Download/four.mp3", 4)
    song("../alone.flac", 5, "-c:a flac", album="Blue: Hour", artist="The Lamps")
    song("../nameless.mp3", 6)
    song("../elsewhere/listed.mp3", 7, artist="The Lamps")
    song("Clip.mp4", 8, "-c:a aac")
    for name in ("Evenings: 1/back.jpg", "Evenings: 1/Scans/1.jpg", "Evenings: 1/Scans/2.jpg", "Loose/x.png", "Download/a.jpg", "Download/b.jpg", "Download/c.jpg", "Trip/poster.jpg", "Trip/IMG_1.jpg", "Trip/IMG_2.jpg",
                 "Evenings: 1/Folder.webp"):
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        corners(1200, 900 + len(seen)).save(base / name)
        seen[name] = 1
    for name in "Trip/a.jpg", "Evenings: 2/Folder.webp", "Trip/again.jpg":  # the same in another folder, and once more in the same one
        (base / name).parent.mkdir(exist_ok=True)
        shutil.copy(base / {"Folder.webp": "Evenings: 1/Folder.webp"}.get(Path(name).name, "Download/a.jpg"), base / name)
    for name in "Evenings: 2/one.opus", "Evenings: 2/twin.opus":
        shutil.copy(base / "Evenings: 1/01 one.opus", base / name)
    film(base / "Trip/film.mp4", 1, secs=5, size="64x36")
    film(base / "Trip/IMG_1.MOV", 2, secs=2, size="64x36")
    (base / "Evenings: 1/01 one.lrc").write_text("[00:00.10]Hello")
    (d / "from/alone.LRC").write_text("[00:00.10]Alone")
    for name in ("Evenings: 1/info.txt", "Trip/notes.txt", "Reading/story.txt", "Evenings: 1/album.cue"):
        (base / name).parent.mkdir(exist_ok=True)
        (base / name).write_text(STORY)
    (base / "Evenings: 1/booklet.pdf").write_bytes(b"%PDF-1.4\n")
    make_books(d / "shelf")
    shutil.copy(d / "shelf/real.epub", base / "Reading")
    (base / "party.m3u").write_text("#EXTM3U\n#EXTINF:1,One\nEvenings: 1/01 one.opus\nC:\\Music\\Loose\\three.mp3\nEvenings: 2/twin.opus\n../elsewhere/listed.mp3\nhttp://radio.example/x.mp3\n../../shelf/Wrapped.txt\nnot%20there.mp3\n")
    (d / "from/all.pls").write_text(f"[playlist]\nFile1=file://{str(base).replace(' ', '%20')}/Evenings:%201/02%20two.mp3\nTitle1=Two\nFile2=alone.flac\nNumberOfEntries=2\n")
    (d / "to").mkdir()
    everything = base, base / "Download/four.mp3", d / "from/alone.flac", d / "from/nameless.mp3", d / "from/all.pls"
    said, code = added(d, *everything, "--to", d / "to")
    want = sorted("Books/Mixed/Reading/The Epub - Ann Author.txt|Music/Blue_ Hour/alone.flac|Music/Blue_ Hour/alone.lrc|Music/Mixed/Clip.m4a|Music/Mixed/Download/four.mp3|Music/Mixed/Evenings_ 1/01 one.lrc|"
                  "Music/Mixed/Evenings_ 1/01 one.mp3|Music/Mixed/Evenings_ 1/02 two.mp3|Music/Mixed/Evenings_ 1/cover.jpg|Music/Mixed/Evenings_ 2/one.mp3|Music/Mixed/Evenings_ 2/cover.jpg|Music/Mixed/Loose/cover.jpg|Music/Mixed/Loose/three.mp3|Music/Mixed/party.m3u8|"
                  "Music/Songs/nameless.mp3|Music/The Lamps/listed.mp3|Music/all.m3u8|Photos/Mixed/Download/a.jpg|Photos/Mixed/Download/b.jpg|Photos/Mixed/Download/c.jpg|Photos/Mixed/Trip/IMG_1.jpg|"
                  "Photos/Mixed/Trip/IMG_2.jpg|Photos/Mixed/Trip/a.jpg|Videos/Mixed/Trip/film.avi".split("|"))
    if code or tree(d / "to") != want or "10 other files in the folders will stay out" not in said or "3 of its songs are not on this computer" not in said or "1 film, 9 songs, 6 photos and 1 book are in" not in said \
            or "again.jpg is the same photo as a.jpg" not in said or "twin.opus is the same song as one.opus" not in said:
        return False, f"{code}: missing {sorted(set(want) - set(tree(d / 'to')))}, more {sorted(set(tree(d / 'to')) - set(want))}: {said}"
    there = summed(d / "to" / f for f in want)
    said, code = added(d, *everything, "--to", d / "to")
    if code or tree(d / "to") != want or summed(d / "to" / f for f in want) != there or "->" in said:
        return False, f"again: {code}: {said}"
    (d / "to/Music/Mixed/Evenings_ 1/01 one.lrc").unlink()
    said, code = added(d, *everything, "--to", d / "to")
    if code or tree(d / "to") != want or said.count("->") != 1:
        return False, f"only the lyrics: {code}: {said}"
    wrong, x = [], "/Music/"
    lists = {"/Music": f"list all.m3u8\n{x}Mixed/Evenings_ 1/02 two.mp3\n{x}Blue_ Hour/alone.flac\n",
             "/Music/Mixed": f"list party.m3u8\n{x}Mixed/Evenings_ 1/01 one.mp3\n{x}Mixed/Loose/three.mp3\n{x}Mixed/Evenings_ 2/one.mp3\n{x}The Lamps/listed.mp3\n"}
    for where, img, env in players(d, d / "to"):
        for folder, says in lists.items():
            r = subprocess.run(["./sim", img, "lists", folder if where == "card" else "1:" + folder], cwd=sim.HERE, env={**sim.ENV, **{k: str(v) for k, v in env.items()}}, capture_output=True, text=True, errors="replace")
            found = "".join(line + "\n" for line in r.stdout.splitlines() if line and not line.startswith("- ") and not line.endswith(".m4a"))  # it takes every file there for a playlist
            wrong += [f"{where}, {folder}: {r.returncode}, {r.stdout}{r.stderr[-300:]}"] if r.returncode or found != says.replace(x, x if where == "card" else "1:" + x) else []
    small = [f for f in want if f.endswith("cover.jpg") and max(Image.open(d / "to" / f).size) != 500]
    return not wrong and not small, f"{len(want)} files" + "".join(f"\n  {w}" for w in wrong + small)


def thousands(d, n=4000):
    """Thousands of files take no longer for each than a few do, even if they are as long as each other and differ only in a number"""
    base = d / "from/Music"
    sim.ffmpeg("-f", "lavfi", "-i", "sine=500:d=1", "-c:a", "libmp3lame", "-b:a", "32k", d / "a.mp3")
    song = (d / "a.mp3").read_bytes()
    for i in range(n):
        f = base / ("All" if i % 2 else f"Artist {i % 60}/Album {i % 400}") / f"Track ({i}).mp3"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(song + b"%06d" % i)
    (d / "to").mkdir()
    took = []
    for says in f"{n // 2} songs -> Music/All", f"{n // 2} songs are there already: Music/All":
        begun = sum(resource.getrusage(resource.RUSAGE_CHILDREN)[:2])  # of the processor: how long it takes depends on what else the computer does
        said, code = added(d, base, "--to", d / "to")
        took.append(sum(resource.getrusage(resource.RUSAGE_CHILDREN)[:2]) - begun)
        if code or tree(d / "to") != [f"Music/{f}" for f in tree(base)] or says not in said or f"{n} songs are in" not in said or len(said.splitlines()) > 620:
            return False, f"{code}: {len(tree(d / 'to'))} files, {said[-600:]}"
    return max(took) < 60, f"{n} files: {took[0]:.0f} s of the processor, and again: {took[1]:.0f} s"


def numbers(d, n=80):
    """Many photos with a number behind their name, as Windows gives it, are found again without looking into each for each other"""
    base = d / "from/Trip"
    base.mkdir(parents=True)
    for i in range(n):
        im = Image.new("RGB", (32, 24), (i % 256, i // 256, 99))
        im.save(base / f"Holiday ({i + 1}).png")
    (d / "to").mkdir()
    count = "import storage\npiece, n = storage.Storage.piece, []\nstorage.Storage.piece = lambda *a: n.append(1) or piece(*a)\nimport atexit\natexit.register(lambda: print(len(n), 'looks'))"
    for says in f"{n} photos -> Photos/Trip", f"{n} photos are there already: Photos/Trip":
        said, code = added(d, base, "--to", d / "to", before=count)
        looks = int(re.search(r"(\d+) looks", said)[1])
        if code or len(tree(d / "to")) != n or says not in said or looks > n:
            return False, f"{code}: {len(tree(d / 'to'))} files, {said[-600:]}"
    return True, f"{n} photos"


def where(d):
    """Films go into the folder Videos of what is named, or right into it if that is what was named"""
    f = film(d / "a.mp4", 1, secs=1, size="64x36")
    for to, comes in (("card", "card/Videos/a.avi"), ("own/Videos", "own/Videos/a.avi"), ("caps/VIDEOS", "caps/VIDEOS/a.avi"), ("own/Videos/Holiday/Sea", "own/Videos/Holiday/Sea/a.avi")):
        (d / to).mkdir(parents=True, exist_ok=True)
        said, code = added(d, f, "--to", d / to)
        elsewhere = to.endswith("Sea")  # it is in Videos already
        if code or (d / comes).exists() == elsewhere or elsewhere != ("is there already" in said):
            return False, f"{to}: {code}: {said}"
    shutil.rmtree(d / "own/Videos")
    (d / "own/Videos/Holiday/Sea").mkdir(parents=True)
    said, code = added(d, f, "--to", d / "own/Videos/Holiday/Sea")
    if code or tree(d / "own") != ["Videos/Holiday/Sea/a.avi"]:
        return False, f"a folder in it: {code}: {said}"
    said, code = added(d, f, "--to", d / "none")
    if code != 1 or "There is no folder" not in said:
        return False, f"no such folder: {code}: {said}"
    (d / "shut").mkdir(mode=0o555)
    said, code = added(d, f, "--to", d / "shut")
    if os.getuid() and (code != 1 or "does not let you write" not in said):
        return False, f"not to be written: {code}: {said}"
    return True, "7 places"


UDISKSCTL = """#!/bin/sh
# mount or unmount --no-user-interaction -b DEVICE
cd "$COMPUTER" && echo "$1 $4" >> asked
case $1 in
mount)
	[ ! -e locked ] || { echo "Error mounting $4: Not authorized to perform operation"; exit 1; }
	echo "$4 $PWD/media/$(basename $4)\\\\040A vfat ${OPTIONS-rw},nosuid,nodev 0 0" >> mounts ;;
unmount)
	[ ! -s busy ] || { sed -i 1d busy; echo "Error unmounting $4: target is busy"; exit 1; }
	grep -v "^$4 " mounts > rest; mv rest mounts ;;
esac"""


def computer(d, version, storage=1, card=1):
    """This computer with a player: a device tree, a list of what is mounted, and the program that mounts"""
    for name in ("bin", "media/sdx1 A", "media/sdy A"):
        (d / name).mkdir(parents=True, exist_ok=True)
    (d / "mounts").write_text(f"/dev/root / btrfs rw 0 0\n/dev/stick {d}/media/stick vfat rw 0 0\n")
    (d / "bin/udisksctl").write_text(UDISKSCTL)
    (d / "bin/udisksctl").chmod(0o755)
    shutil.rmtree(d / "sys", ignore_errors=True)
    for at, vendor, product, bcd, drives in (("1-2", "10d6", "1101", version, (("sdx", storage), ("sdy", card))), ("1-3", "0781", "5567", "0100", (("sdz", 1),))):
        device = d / "sys/bus/usb/devices" / at
        for i, (name, size) in enumerate(drives):
            block = device / f"{at}:1.0/host6/target6:0:0/6:0:0:{i}/block" / name
            block.mkdir(parents=True)
            (block / "size").write_text(f"{size}\n")
            if name == "sdx":  # this one has a table of partitions
                (block / "sdx1").mkdir()
                (block / "sdx1/partition").write_text("1\n")
            (d / "sys/class/block").mkdir(parents=True, exist_ok=True)
            (d / "sys/class/block" / name).symlink_to(block)
        for name, text in (("idVendor", vendor), ("idProduct", product), ("bcdDevice", bcd)):
            (device / name).write_text(f"{text}\n")
    return {"PATH": f"{d / 'bin'}:{os.environ['PATH']}", "COMPUTER": str(d)}


NOCTURNE = """
usb.plugged = lambda: usb.RUNNING
@contextlib.contextmanager
def drives():
    print("drives on", flush=True)
    try:
        yield [usb.Drive("storage", "/dev/sdx", 1 << 36, 1024, {own})] + [usb.Drive("card", "/dev/sdy", 1 << 33, 512, True)] * {card}
    finally:
        print("drives off,", len(places.mounts()), "mounted", flush=True)
usb.drives = drives"""


def to_player(d):
    """Without --to: the player with its original system, a Nocturne that shows its drives, a card in this computer; and always unmounted"""
    f, own, card, stick = film(d / "a.mp4", 1, secs=1, size="64x36"), d / "media/sdx1 A", d / "media/sdy A", d / "media/stick"
    stick.mkdir(parents=True)
    wrong, back = [], "Switch it off and on, and Nocturne is back."
    asked = lambda: (d / "asked").read_text().split("\n")[:-1] if (d / "asked").exists() else []

    def check(what, options, at, says, code=0, asks=None, **more):
        """at: where the film arrives; asks: what is mounted and unmounted"""
        said, r = added(d, f, *options, **more)
        came = [x for x in (own, card, stick) if tree(x)]
        left = [line for line in (d / "mounts").read_text().split("\n") if "/dev/sd" in line]
        if r != code or says not in said or came != ([at] if at else []) or at and tree(at) != ["Videos/a.avi"] or left or asks is not None and asked() != asks:
            wrong.append((what, r, came, left, asked(), said))
        for x in (own, card, stick):
            shutil.rmtree(x, ignore_errors=True)
            x.mkdir()
        (d / "asked").unlink(missing_ok=True)

    env = computer(d, "0100")
    x, y = ["mount /dev/sdx1", "unmount /dev/sdx1"], ["mount /dev/sdy", "unmount /dev/sdy"]
    check("original", (), own, f"1 film is on the player. You can unplug it. {back}", asks=[x[0], *y, x[1]], **env)
    check("original, --card", ("--card",), card, f"1 film is on the card in the player. You can unplug the player. {back}", asks=y, **env)
    check("original, --player", ("--player",), own, " KB, for the player. That may take 1 s.", asks=x, **env)
    with open(d / "mounts", "a") as m:
        m.write(f"/dev/sdx1 {str(own).replace(' ', chr(92) + '040')} vfat rw 0 0\n")
    check("mounted already", (), own, "You can unplug it.", asks=y + x[1:], **env)
    (d / "busy").write_text("1\n2\n")
    check("in use for a moment", (), own, "You can unplug it.", asks=[x[0], *y, y[1], y[1], x[1]], **env)
    (d / "locked").touch()
    check("not allowed", (), None, "Problem: This computer does not open the player (Error mounting /dev/sdx1: Not authorized to perform operation). Open it in the file window", 1, x[:1] * 3 + y[:1] * 3, **env)
    (d / "locked").unlink()
    check("can't be changed", (), None, "Problem: This computer can only read the player, not write to it.", 1, x + y, OPTIONS="ro", **env)
    env = computer(d, "0100", card=0)
    check("without a card", ("--card",), None, "There is no memory card of a player in this computer.", 1, [], **env)
    check("without a card, original", (), own, "1 film is on the player.", asks=x, **env)
    env = computer(d, "0100", 0, 0)
    check("no drives", (), None, "This computer does not find the player's drives.", 1, [], **env)

    env = computer(d, "0913")
    check("Nocturne", (), own, "drives off, 2 mounted\n1 film is on the player. You can unplug the player.", asks=[x[0], *y, x[1]], before=NOCTURNE.format(own=True, card=1), **env)
    check("Nocturne, only the card can be written", (), card, "drives off, 2 mounted\n1 film is on the card in the player. You can unplug the player.", asks=y, before=NOCTURNE.format(own=False, card=1), **env)
    check("Nocturne, no card", (), None, "Nocturne cannot write to the player's built-in storage over the cable yet. These ways work:", 1, [], before=NOCTURNE.format(own=False, card=0), **env)
    check("Nocturne, --player", ("--player",), None, "Original system", 1, [], before=NOCTURNE.format(own=False, card=1), **env)
    check("Nocturne, --card without one", ("--card",), None, "There is no memory card in the player, or it is locked.", 1, [], before=NOCTURNE.format(own=False, card=0), **env)
    check("not now", (), None, "Problem: An alarm rings", 1, [], before=NOCTURNE.format(own=True, card=1) + "\ndef drives(): raise usb.Problem('An alarm rings on the player.')\nusb.drives = drives", **env)
    check("recovery", (), None, "The player is in USB recovery.", 1, [], before="usb.plugged = lambda: usb.RECOVERY", **env)

    shutil.rmtree(d / "sys")
    check("nothing", (), None, "Problem: There is no player at this computer.", 1, [], **env)
    check("nothing to ask with", (), None, "Problem: Something is missing", 1, [], before="def plugged(): raise usb.Problem('Something is missing')\nusb.plugged = plugged", **env)
    (stick / "A02OS.CFG").write_text("x")
    said, r = added(d, f, "--card", **env)
    if r or tree(stick) != ["A02OS.CFG", "Videos/a.avi"] or "1 film is on the card stick. You can take it out." not in said or asked() != ["unmount /dev/stick"]:
        wrong.append(("card in this computer", r, tree(stick), asked(), said))
    return not wrong, f"{20 - len(wrong)} ways" + "".join(f"\n  {w}" for w in wrong)


def chosen(d):
    """--whole and --sound do what they do in tools/video.py, and make another film of it"""
    f = d / "a.mkv"
    sim.ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:d=2", "-f", "lavfi", "-i", "sine=500:d=2", "-f", "lavfi", "-i", "sine=1000:d=2", "-map", 0, "-map", 1, "-map", 2, "-metadata:s:a:0", "language=eng",
               "-metadata:s:a:1", "language=ger", "-c:v", "libx264", "-c:a", "flac", f)
    (d / "to").mkdir()
    wrong, n = [], 0
    for options, name, size, hz in (((), "a.avi", (160, 128), 500), (("--whole",), "a (2).avi", (160, 90), 500), (("--sound", "ger"), "a (3).avi", (160, 128), 1000), (("--fill",), None, None, 0),
                                    (("--sound", "2"), None, None, 0), (("--sound", "fre"), None, None, 0)):
        said, code = added(d, f, *options, "--to", d / "to")
        there = tree(d / "to")
        if name:
            n += 1
            v = video.look(d / "to/Videos" / name)
            pcm = array.array("h", sim.ffmpeg("-i", d / "to/Videos" / name, "-map", "0:a", "-ac", 1, "-ar", 44100, "-f", "s16le", "-"))[22050:66150]
            heard = sum(a < 0 <= b for a, b in zip(pcm, pcm[1:]))
            wrong += [(options, v["size"], heard, said)] if code or v["size"] != size or abs(heard - hz) > 20 else []
        elif ("is there already" not in said or code) if options[-1] != "fre" else ("It has 1 (eng), 2 (ger)" not in said or code != 1):
            wrong.append((options, code, said))
        if len(there) != n:
            wrong.append((options, there))
    return not wrong, f"{n} films" + (f", {wrong}" if wrong else "")


def in_terminal(d, *args, before="", during=lambda said, fd: None, **env):
    """The same in a window of 60 letters: (what it returned, all that it wrote). during: is told again and again what that is so far"""
    import pty
    pid, fd = pty.fork()
    if not pid:
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # it may be ignored here, as above
        os.environ.update(XDG_CACHE_HOME=str(d / "cache"), COLUMNS="60", PYTHONPATH=str(HERE), **env)
        os.execv(sys.executable, [sys.executable, "-c", f"import send, storage, video\n{alone(d)}\n{before}\nsend.main()", *map(str, args)])
    said = b""
    with contextlib.suppress(OSError):  # that is how it ends
        while True:
            said += os.read(fd, 4096)
            during(said.decode("utf-8", "replace"), fd)
    return os.waitpid(pid, 0)[1], said.decode()


def in_window(d):
    """In a window there is one line that moves; two commands at once do not get in each other's way"""
    f, second = film(d / "Ein Film — 日本語.mp4", 1, secs=8), []
    (d / "to").mkdir()
    code, said = in_terminal(d, f, "--to", d / "to", before=SLOW + "\nsend.Screen.due = lambda self: True", during=lambda said, fd: "%" in said and not second and second.extend(added(d, f, "--to", d / "to")))
    lines = [x for x in re.split("\r|\n", said) if "%" in x]
    done = [int(re.search(r"(\d+)%", x)[1]) for x in lines]
    wide = [x for x in lines if sum(2 if c > "\u2fff" else 1 for c in re.sub("\x1b.K", "", x)) > 59]
    ok = not code and any(0 < n < 100 for n in done) and done == sorted(done) and not wide and "1 film is in" in said and second and second[1] == 1 and "in another window" in second[0]
    return bool(ok), f"{len(lines)} times moved" + ("" if ok else f": {code}, {done}, {wide}, {second}, {said[-900:]}")


def waits(d):
    """In a window it waits for the player, and goes on by itself; Ctrl+C ends that. For what has been forgotten it says what to do, once"""
    f, own, env = film(d / "a.mp4", 1, secs=1, size="64x36"), d / "media/sdx1 A", computer(d, "0100")
    (d / "sys").rename(d / "later")
    code, said = in_terminal(d, f, during=lambda said, fd: "Waiting." in said and "^C" not in said and os.write(fd, b"\x03"), **env)  # each one empties the window
    if not code or "Stopped. The same command goes on where it was." not in said or tree(own):
        return False, f"Ctrl+C: {code}: {said}"
    code, said = in_terminal(d, f, during=lambda said, fd: "Waiting." in said and (d / "later").exists() and (d / "later").rename(d / "sys"), **env)
    steps = "There is no player at this computer.\r\n  1. Connect it to this computer with its cable.\r\n  2. Switch it on.\r\nThen it goes on by itself."
    if code or said.count(steps) != 1 or "1 film is on the player. You can unplug it." not in said or tree(own) != ["Videos/a.avi"]:
        return False, f"{code}: {said}"
    return True, "for the player"


def while_looking(d, n=400):
    """Ctrl+C while it still finds out what the files are: it ends at once, and says so"""
    sim.ffmpeg("-f", "lavfi", "-i", "sine=500:d=1", "-c:a", "libopus", d / "a.opus")
    song = (d / "a.opus").read_bytes()
    (d / "from").mkdir()
    (d / "to").mkdir()
    for i in range(n):
        (d / f"from/{i}.opus").write_bytes(song + b"%d" % i)
    looks = "import things\nseen = things.seen\ndef told(f, *a):\n    print('looked', flush=True)\n    return seen(f, *a)\nthings.seen = told"
    code, said = in_terminal(d, d / "from", "--to", d / "to", before=looks, during=lambda said, fd: said.count("looked") == 1 and "^C" not in said and os.write(fd, b"\x03"))
    ok = code and "Stopped. The same command goes on where it was." in said and "Traceback" not in said and said.count("looked") < n / 2 and not tree(d / "to")
    return bool(ok), f"after {said.count('looked')} of {n} files" + ("" if ok else f": {code}, {said[-900:]}")


def which_drive(d):
    """The player's storage comes first, but if there is not enough room for everything, the card takes it all; what is on one of the two is there"""
    own, card, env = d / "media/sdx1 A", d / "media/sdy A", computer(d, "0100")
    a, b = film(d / "a.mp4", 1, secs=4), film(d / "b.mp4", 2, secs=2)

    def go(*files, room, says, there, code=0):
        said, r = added(d, *files, before="storage.SPARE = send.SPARE = 0\nroom = %r\nstorage.Storage.room = lambda self: room['card' in self.name]" % (room,), **env)
        return "" if r == code and says in said and [tree(own), tree(card)] == there else f"{says}: {r}, {tree(own)}, {tree(card)}: {said}\n"
    wrong = go(a, b, room=(10**6, 10**8), says="2 films are on the card in the player. You can unplug the player.", there=[[], ["Videos/a.avi", "Videos/b.avi"]])
    wrong = wrong or go(a, b, room=(10**8, 10**8), says="a.mp4 is there already: Videos/a.avi", there=[[], ["Videos/a.avi", "Videos/b.avi"]])
    (card / "Videos/b.avi").unlink(missing_ok=True)
    wrong = wrong or go(a, b, room=(10**8, 10**8), says="1 film is on the player.\n1 film is on the card in the player. You can unplug the player. Switch", there=[["Videos/b.avi"], ["Videos/a.avi"]])
    for x in own, card:
        shutil.rmtree(x / "Videos", ignore_errors=True)
    wrong = wrong or go(a, b, room=(10**5, 10**6), says="Not added: a.mp4 needs about", there=[[], ["Videos/b.avi"]], code=1)
    return not wrong, wrong or "4 times"


def full(d):
    """Too little room is said before it begins, with how much is missing; what fits is added"""
    files = [film(d / f"{x}.mp4", i, secs=s) for i, (x, s) in enumerate((("small", 2), ("large", 9), ("little", 3)))]
    (d / "to").mkdir()
    limit = "room, storage.SPARE, send.SPARE = [2000000], 0, 0\nstorage.Storage.room = lambda self: room[0] - sum(f.stat().st_size for f in self.root.rglob('*') if f.is_file())"
    said, code = added(d, *files, "--to", d / "to", before=limit)
    if code != 1 or tree(d / "to") != ["Videos/little.avi", "Videos/small.avi"] or not re.search("Not added: large.mp4 needs about 3 MB, and there is no room for it", said) or "more would have to be free" not in said:
        return False, f"{code}: {tree(d / 'to')}, {said}"
    # and it can be less than it said: then nothing half is left, and what was converted waits
    most = (d / "to/Videos/small.avi").stat().st_size + 100000
    shutil.rmtree(d / "to/Videos")
    lies = f"""
written = [0]
real = storage.Storage.write
def write(self, f, data):
    written[0] += len(data)
    if written[0] > {most}:
        raise OSError(28, "full")
    real(self, f, data)
def told(self, f, data):
    with self.trouble():
        write(self, f, data)
storage.Storage.write = told"""
    said, code = added(d, files[0], files[1], "--to", d / "to", before=lies)
    if code != 1 or tree(d / "to") != ["Videos/small.avi"] or "Not added: large.mp4: There is no more room for it" not in said or len(cached(d)) != 2:
        return False, f"it lied: {code}: {tree(d / 'to')}, {cached(d)}, {said}"
    said, code = added(d, files[1], "--to", d / "to", before="def never(*a): raise SystemExit('converted twice')\nvideo.make = never")
    return not code and tree(d / "to") == ["Videos/large.avi", "Videos/small.avi"] and not cached(d), f"{code}: {tree(d / 'to')}, {cached(d)}, {said}" if code else "said before and meanwhile"


def pulled(d):
    """The player is unplugged in the middle: it says so, and the same command goes on"""
    files = [film(d / f"{x}.mp4", i, secs=4) for i, x in enumerate("ab")]
    (d / "to").mkdir()
    gone = SLOW + """
n = [0]
def pulled(self, f, data):
    n[0] += 1
    with self.trouble():
        if n[0] > 13:
            raise OSError(5, "Input/output error")
        write(self, f, data)
storage.Storage.write = pulled"""
    said, code = added(d, *files, "--to", d / "to", before=gone)
    there = [f for f in tree(d / "to") if not Path(f).name.startswith(".")]
    if code != 1 or said.count("This computer has lost") != 1 or "it goes on from there" not in said or not all(video.ready(d / "to" / f) for f in there):
        return False, f"{code}: {there}: {said}"
    said, code = added(d, *files, "--to", d / "to")
    return not code and tree(d / "to") == ["Videos/a.avi", "Videos/b.avi"] and not cached(d), "it goes on" if not code else f"{code}: {tree(d / 'to')}: {said}"


# ---- the storage alone ----

class Broken(BaseException):
    """The computer goes off."""


class Shaky(storage.Storage):
    """A storage that counts what is done to it. fault(self, what) may do anything before each action."""

    def __init__(self, root, fault=lambda self, what: None):
        super().__init__(root)
        self.fault, self.n, self.written, self.sure = fault, 0, 0, {}

    def act(self, what):
        self.n += 1
        with self.trouble():
            self.fault(self, what)

    def begin(self, path, at):
        self.act("begin")
        self.sure[self.root / path] = at
        return super().begin(path, at)

    def write(self, f, data):
        self.act("write")
        self.written += len(data)
        super().write(f, data)

    def settle(self, f):
        self.act("settle")
        super().settle(f)
        self.sure[Path(f.name)] = os.fstat(f.fileno()).st_size
        self.act("settled")

    def read(self, path, at):
        for data in super().read(path, at):
            self.act("read")
            yield data

    def off(self):
        """What has not been settled is lost when the computer goes off: of the file there is only its length."""
        for f, n in self.sure.items():
            if f.exists():
                size = f.stat().st_size
                with open(f, "r+b") as o:
                    o.seek(n)
                    o.write(bytes(size - n))


for _name in ("room", "names", "size", "piece", "make", "rename", "remove"):
    def _action(self, *a, _real=getattr(storage.Storage, _name), _name=_name):
        self.act(_name)
        return _real(self, *a)
    setattr(Shaky, _name, _action)


def small_pieces():
    storage.BLOCK, storage.SETTLE, storage.SPARE = 1 << 16, 1 << 18, 0


def nobody(done):
    pass


def every_step(d):
    """Broken off before every single thing that is done to the storage: nothing half has a name, and what had arrived is not written again"""
    small_pieces()
    source, rnd = d / "a.avi", random.Random(SEED)
    data = rnd.randbytes(1300123)
    source.write_bytes(data)
    (d / "0").mkdir()
    whole, how_far = Shaky(d / "0"), []
    to = whole.put(source, Path("Videos/x"), "a.avi", "key-1", how_far.append)
    if (d / "0" / to).read_bytes() != data or how_far != sorted(how_far) or how_far[-1] != 1 or whole.written != len(data):
        return False, f"{to}, {whole.written} written, {how_far}"
    for n in range(1, whole.n + 1):
        root = d / str(n)
        root.mkdir()

        def fault(self, what):
            if self.n == n:
                raise Broken()
        s = Shaky(root, fault)
        with contextlib.suppress(Broken):
            s.put(source, Path("Videos/x"), "a.avi", "key-1", nobody)
        s.off()
        if [f for f in tree(root) if not Path(f).name.startswith(".")]:
            return False, f"broken off before action {n}: {tree(root)}"
        sure, again = max(s.sure.values(), default=0), Shaky(root)
        to = again.put(source, Path("Videos/x"), "a.avi", "key-1", nobody)
        if tree(root) != ["Videos/x/a.avi"] or (root / to).read_bytes() != data or again.written > len(data) - sure + storage.BLOCK:
            return False, f"gone on after action {n}: {tree(root)}, {again.written} written of {len(data)}, {sure} were there"
        shutil.rmtree(root)
    return True, f"{whole.n} steps"


def worn(d):
    """A storage that keeps other bytes than it was given is found out: what is wrong is written again, and if that does not help, it is said"""
    small_pieces()
    source, rnd, said = d / "a.avi", random.Random(SEED), []
    data = rnd.randbytes(900001)
    source.write_bytes(data)
    for times in (1, 3, 7, 1000):
        root, left = d / str(times), [times]
        root.mkdir()

        def fault(self, what):
            if what == "settled" and left[0]:  # one bit is not what was written
                left[0] -= 1
                f = next(root.rglob(".*"))
                with open(f, "r+b") as o:
                    at = rnd.randrange(f.stat().st_size)
                    o.seek(at)
                    b = o.read(1)[0]
                    o.seek(at)
                    o.write(bytes([b ^ 1 << rnd.randrange(8)]))
                    os.fsync(o.fileno())
        try:
            to = Shaky(root, fault).put(source, Path("Videos"), "a.avi", "key-1", nobody)
            said.append((root / to).read_bytes() == data)
        except storage.Lost as e:
            said.append(str(e))
            if [f for f in tree(root) if not Path(f).name.startswith(".")]:
                return False, f"it has a name: {tree(root)}"
    return said[0] is True and False not in said and "worn out" in str(said[3]), f"after 1, 3, 7 and 1000 wrong bits: {said}"


def no_room(d):
    """A storage that is full at any moment: nothing is left of the file that does not fit, and a smaller one does"""
    small_pieces()
    source, little = d / "a.avi", d / "b.avi"
    source.write_bytes(random.Random(SEED).randbytes(1000000))
    little.write_bytes(b"b" * 100000)
    for n in range(0, 1000000, 100000):
        root = d / str(n)
        root.mkdir()

        def fault(self, what):
            if what == "write" and self.written >= n + 100000 * (n == 0) - 65536 and self.written + 65536 > n and source_now[0] == source:
                raise OSError(errno.ENOSPC, "full")
        s, source_now = Shaky(root, fault), [source]
        try:
            s.put(source, Path("Videos"), "a.avi", "a-1", nobody)
            return False, f"{n}: it did not find out"
        except storage.Full:
            pass
        if tree(root):
            return False, f"{n}: left are {tree(root)}"
        source_now[0] = little
        s.put(little, Path("Videos"), "b.avi", "b-1", nobody)
        if tree(root) != ["Videos/b.avi"]:
            return False, f"{n}: {tree(root)}"
    return True, "at 10 places"


def unplugged(d):
    """A storage that is gone at any moment and comes back: it is said in words, and the rest arrives"""
    small_pieces()
    source, errors = d / "a.avi", (errno.EIO, errno.ENODEV, errno.ENXIO, errno.ENOTCONN, errno.EROFS, errno.EACCES)
    data = random.Random(SEED).randbytes(700000)
    source.write_bytes(data)
    (d / "0").mkdir()
    whole = Shaky(d / "0")
    whole.put(source, Path("Videos"), "a.avi", "a-1", nobody)
    words = set()
    for n in range(1, whole.n + 1):
        root = d / str(n)
        root.mkdir()

        def fault(self, what):
            if self.n >= n:
                raise OSError(errors[n % len(errors)], os.strerror(errors[n % len(errors)]))
        try:
            Shaky(root, fault).put(source, Path("Videos"), "a.avi", "a-1", nobody)
            return False, f"{n}: it did not find out"
        except storage.Lost as e:
            words.add(str(e).replace(str(root), "X"))
        if [f for f in tree(root) if not Path(f).name.startswith(".")]:
            return False, f"{n}: {tree(root)}"
        to = Shaky(root).put(source, Path("Videos"), "a.avi", "a-1", nobody)
        if tree(root) != ["Videos/a.avi"] or (root / to).read_bytes() != data:
            return False, f"{n}, back again: {tree(root)}"
    return len(words) == len(errors), f"{whole.n} steps, {len(words)} sentences" + ("" if len(words) == len(errors) else f": {words}")


def names(d):
    """No file is written over, also not one that differs only in capital letters, or that comes meanwhile; and the names are possible"""
    small_pieces()
    source, wrong = d / "a.avi", []
    source.write_bytes(b"new" * 1000)
    root = d / "to"
    (root / "Videos").mkdir(parents=True)
    for name in ("FILM.AVI", "Film (2).avi", "Stra\u00dfe.avi", "u\u0308ber.avi"):
        (root / "Videos" / name).write_text("old")

    def fault(self, what):
        if what == "rename" and not (root / "Videos/late.avi").exists():
            (root / "Videos/late.avi").write_text("old")
    s = Shaky(root, fault)
    for name, want in (("film.avi", "film (3).avi"), ("late.avi", "late (2).avi"), ("late.avi", "late (3).avi"), ("\u00fcber.avi", "\u00fcber (2).avi"), ("a.b.avi", "a.b.avi")):
        to = s.put(source, Path("Videos"), name, "k-1", nobody)
        wrong += [(name, to.name)] if to.name != want or (root / to).read_bytes() != source.read_bytes() else []
    wrong += [f.name for f in (root / "Videos").iterdir() if f.name in ("FILM.AVI", "Film (2).avi", "late.avi") and f.read_text() != "old"]
    for name, want in {"12:30 a?b": "12_30 a_b", "u\u0308": "\u00fc", " . .": "", "CON": "CON_", "con.x": "con_.x", "Console": "Console", "x" * 300: "x" * 110, "\u00e4" * 99: "\u00e4" * 55, "a. ": "a", "\udcff": "_", "a\x1b[31m": "a_[31m"}.items():
        wrong += [(name, storage.legal(name))] if storage.legal(name) != want else []
    deep = storage.legal_folders(["a" * 300, "b", "\u00e4" * 300] + ["c"] * 20)
    if len(deep) != 8 or sum(len(x.encode()) + 1 for x in deep) > 150 or deep[1] != "b":
        wrong.append(deep)
    return not wrong, f"wrong: {wrong}"


def changed(d):
    """A file that is still being written while it is copied is not taken for whole"""
    small_pieces()
    source, root = d / "a.avi", d / "to"
    source.write_bytes(bytes(500000))
    root.mkdir()

    def fault(self, what):
        if what == "settle":
            with open(source, "r+b") as f:
                f.write(os.urandom(9))
    try:
        return False, str(Shaky(root, fault).put(source, Path("Videos"), "a.avi", "k-1", nobody))
    except Problem as e:
        return "changed while it was copied" in str(e) and not [f for f in tree(root) if not Path(f).name.startswith(".")], str(e)


# ---- the converter ----

def spoilt(d):
    """ready() lets nothing pass that is not whole, and nothing makes it fall over"""
    f, rnd = film(d / "a.mp4", 3, secs=2), random.Random(SEED)
    good = video.make(video.look(f), d, mark=b"m" * 16)[0][0]
    data, seconds = good.read_bytes(), video.ready(good)
    begins, listed = data.index(b"movi"), data.rindex(b"idx1")
    x, wrong = d / "x.avi", []
    if abs(seconds - 2) > .2 or video.mark_of(data[:video.HEAD]) != (b"m" * 16, 1, 1):
        return False, f"{seconds} s, {video.mark_of(data[:video.HEAD])}"

    def passes(b):
        x.write_bytes(b)
        return video.ready(x)
    for i in range(400):
        b = bytearray(data)
        what = i % 4
        if what == 0:  # cut off
            del b[rnd.randrange(len(b)):]
        elif what == 1:  # something else in the list or in the lengths
            at = rnd.choice((4, 5, 6, begins - 4, begins - 3, rnd.randrange(listed + 8, len(b))))
            b[at] ^= 1 << rnd.randrange(8)
        elif what == 2:  # a piece is missing
            at = rnd.randrange(begins + 4, listed)
            del b[at:at + rnd.choice((1, 2, 512, 4096))]
        else:  # anything at all: it may pass, as nobody can see a wrong bit within a picture
            for _ in range(rnd.choice((1, 10, 1000))):
                b[rnd.randrange(len(b))] = rnd.randrange(256)
            passes(b)
            video.mark_of(bytes(b[:video.HEAD]))
            continue
        if passes(b):
            wrong.append((i, what))
    return not wrong, f"400 files, passed: {wrong}"


def called(d):
    """nocturne add leads here, and does not look for a player"""
    code = f"""
import sys
sys.path.insert(0, {str(HERE)!r})
import nocturne, send
def never(*a, **b): raise SystemExit("it went to the player")
nocturne.Usb = nocturne.plugged = nocturne.allow = never
send.main = lambda a: print("send", a)
sys.argv = ["nocturne", "add", "a b.mp4", "--to", "x"]
nocturne.main()
sys.argv = ["nocturne", "help"]
nocturne.main()"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if k != "SUDO_USER"}, "NOCTURNE_HOME": str(d)})
    return r.stdout == "send ['a b.mp4', '--to', 'x']\n" and "nocturne add FILE" in r.stderr, (r.stdout + r.stderr)[-300:].strip().split("\n")[0]


CHECKS = {
    "every kind of film, 1": (kinds, KINDS),
    "every kind of film, 2": (kinds, MORE_KINDS),
    "a film in parts": (parts,),
    "every kind of song, 1": (songs, SONGS),
    "every kind of song, 2": (songs, MORE_SONGS),
    "every kind of photo": (photos,),
    "every kind of book": (books,),
    "ended at once": (at_once,),
    **{f"ended at any moment, {how.name}": (stopped, i, how) for i, how in enumerate((signal.SIGINT, signal.SIGTERM, signal.SIGKILL))},
    "folders": (folders,),
    "what belongs together": (belongs,),
    "thousands of files": (thousands,),
    "names with numbers": (numbers,),
    "reasons": (wrong,),
    "where to": (where,),
    "to the player": (to_player,),
    "options": (chosen,),
    "in a window": (in_window,),
    "waiting": (waits,),
    "ended while it looks": (while_looking,),
    "storage or card": (which_drive,),
    "not enough room": (full,),
    "unplugged": (pulled,),
    "storage: broken off before every step": (every_step,),
    "storage: worn out": (worn,),
    "storage: full": (no_room,),
    "storage: gone": (unplugged,),
    "storage: names": (names,),
    "storage: changed meanwhile": (changed,),
    "what is ready": (spoilt,),
    "the command": (called,),
}


def one(name):
    f, *a = CHECKS[name]
    with tempfile.TemporaryDirectory() as d:
        try:
            good, text = f(Path(d), *a)
        except Exception as e:
            import traceback
            good, text = False, f"{e!r}\n{traceback.format_exc()[-900:]}"
        for f in Path(d).rglob("*"):
            if f.is_dir() and not f.is_symlink():
                f.chmod(0o755)
    print(f"{'ok   ' if good else 'FAIL '} {name:40} {text}", flush=True)
    return not good


def main():
    if sys.argv[1:2] == ["--one"]:
        return one(sys.argv[2])
    if not shutil.which("ffmpeg"):
        print("skip: needs ffmpeg")
        return 0
    subprocess.run(["make", "-s", "-C", HERE.parent / "sim", "sim"], check=True, stdout=subprocess.DEVNULL)
    only = sys.argv[1] if len(sys.argv) > 1 else ""

    def run(name):  # each in a process of its own: some of them change the programs
        r = subprocess.run([sys.executable, __file__, "--one", name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        print(r.stdout if re.match("ok|FAIL", r.stdout) else f"FAIL  {name}: {r.stdout[-900:]}\n", end="", flush=True)
        return r.returncode
    with ThreadPoolExecutor(JOBS) as several:
        failed = sum(map(bool, several.map(run, [n for n in CHECKS if only in n])))
    print("all passed" if not failed else f"{failed} failed")
    return failed > 0


if __name__ == "__main__":
    sys.exit(main())
