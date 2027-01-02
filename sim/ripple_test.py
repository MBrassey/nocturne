#!/usr/bin/env python3
"""The rings of light when something is plugged in or out (os/src/shell/ripple.c): that they begin at once and at the right socket, run over every kind of page and are soon over,
and that nothing of them stays; that a button, a song and whatever is not to be disturbed come first; and their sound. ripple_test.py [part of a check's name]..."""
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

from rows import AT_RECORDER, ENTRY, ROW, SRC
from wakes import EVERY as DAILY, alm, wake

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import kept  # noqa: E402
SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "REDRAW": "1", "HOURS": "24"}
FAST = {"DRAW": "1500"}  # what a strip of the display takes on the player; the usual 9000 is there to find gaps in the sound
W, H, EVERY = 128, 160, 2
pool = ThreadPoolExecutor(int(os.environ.get("JOBS", 4)))
number, results = count(), []


def number_of(name):
    return int(re.search(rf"\b{name} = (-?\d+)", (SRC / "tilt.h").read_text())[1])


SOCKET = {"usb": number_of("SOCKET_X"), "jack": number_of("JACK_X")}


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, stdout=subprocess.DEVNULL, env=ENV)


def storage():
    tone = "aevalsrc=0.3*sin(2765*t)+0.1*random(0):d=90:s=44100"
    for name, more in (("one.wav", []), ("two.mp3", ["-b:a", "320k"])):
        sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", tone, "-ac", "2", *more, D / name)
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=90:a=0.004:r=96000:c=white", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", "-ac", "2", D / "three.flac")
    px = bytes((x * 5 + y * 3 + c * 70) & 255 for y in range(96) for x in range(96) for c in range(3))
    (D / "cover.bmp").write_bytes(b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(px), 0, 54, 40, 96, 96, 1, 24, 0, len(px), 0, 0, 0, 0) + px)
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=20:s=128x160:r=12", "-f", "lavfi", "-i", "sine=d=20:r=22050", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-c:a", "pcm_s16le", D / "film.avi")
    sh("truncate", "-s", "200M", D / "card.img")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "card.img")
    sh("mmd", "-i", D / "card.img", "::Music", "::Music/Amber", "::Music/Birch", "::Music/Cedar", "::Videos")
    sh("mcopy", "-i", D / "card.img", D / "film.avi", "::Videos/Film.avi")
    for src, dst in ("one.wav", "Amber/One.wav"), ("one.wav", "Amber/Two.wav"), ("one.wav", "Amber/Three.wav"), ("one.wav", "Amber/Four.wav"), ("cover.bmp", "Amber/cover.bmp"), \
            ("two.mp3", "Birch/One.mp3"), ("cover.bmp", "Birch/cover.bmp"), ("three.flac", "Cedar/One.flac"):
        sh("mcopy", "-i", D / "card.img", D / src, "::Music/" + dst)


def run(steps, **env):
    """the end of what the simulator printed, and the pictures of its film. ALM: the file of the alarms, THEME: the number of one"""
    d, alarms, theme = D / str(next(number)), env.pop("ALM", None), env.pop("THEME", None)
    d.mkdir()
    if theme is not None:
        (d / "kept").write_bytes(struct.pack("<4I", *kept.pack({"look": theme * kept.LEVELS + 8, "vol": 12, "scr_off": 2, "jack_guard": 1, "alone": 1})))
    sh("cp", "--sparse=always", D / "card.img", d / "card.img")
    if alarms:
        (d / "alm").write_bytes(alarms)
        sh("mcopy", "-i", d / "card.img", d / "alm", "::A02OS.ALM")
    p = subprocess.run([SIM, d / "card.img", "wait:3500," + steps.replace("film:", f"film:{d}/f:")], capture_output=True, text=True, env={**ENV, "KEPT": str(d / "kept"), **env})
    text = "".join(x for x in (p.stdout + p.stderr).splitlines(True) if "makecontext" not in x)
    pics = [f.read_bytes()[-W * H * 3:] for f in sorted(d.glob("f*.ppm"))]
    sh("rm", "-rf", d)
    return ("" if not p.returncode else text[-300:] or "it has stopped"), pics


def check(name, steps, look=None, **env):
    """look: is called with the pictures, and says what is wrong with them"""
    if sys.argv[1:] and not any(x in name for x in sys.argv[1:]):
        return

    def one():
        bad, pics = run(steps, **env)
        return bad or (look(pics) if look else "")
    results.append((name, pool.submit(one)))


# ---------- what the pictures tell ----------

def places(a, b):
    """where two pictures differ"""
    return [(i // 3 % W, i // 3 // W) for i in range(0, W * H * 3, 3) if a[i:i + 3] != b[i:i + 3]]


def without_sign(p):
    """the same without the sign of the battery"""
    return b"".join(p[y * W * 3:(y * W + (100 if y < 15 else W)) * 3] + bytes(0 if y >= 15 else 28 * 3) for y in range(H))


def wave(socket, out, still=True):
    """a wave at this socket: the first rings are there within 0.1 s, near it if it has gone in, the last ones near it if it has come out. After 0.72 s all is over. still: nothing else
    moves on the page, so all is as it was, but for the sign of the battery"""
    def look(pics):
        pics = [without_sign(p) for p in pics] if socket == "usb" else pics
        change = [i for i in range(1, len(pics)) if pics[i] != pics[i - 1]]
        if not change:
            return "there were no rings"
        first, last = change[0] * EVERY, change[-1] * EVERY
        whole = [i for i in range(change[0], change[-1]) if pics[i] == pics[i + 1] and pics[i] != pics[i - 1]]
        rate = len(whole) * 1000 / max(1, last - first)
        ends = places(pics[change[-1]], pics[change[-1] - 1]) if out else places(pics[whole[0]], pics[0]) if whole else []
        far = max((math.hypot(x - SOCKET[socket], y - 170) for x, y in ends), default=999)
        wrong = []
        if first > 100:
            wrong.append(f"the first after {first} ms")
        if last > 720 and still:
            wrong.append(f"the last after {last} ms")
        if rate < 30:
            wrong.append(f"only {rate:.0f} pictures a second")
        if far > 75 and still:
            wrong.append(f"{'the last' if out else 'the first'} {far:.0f} pixels from the socket")
        if still and pics[-1] != pics[0]:
            wrong.append(f"{len(places(pics[-1], pics[0]))} pixels are not as they were")
        return ", ".join(wrong)
    return look


NEXT, DOWN, OPEN, BACK = "next,wait:120,", "down,wait:150,", "play,wait:400,", "back,wait:300,"
MUSIC, SETTINGS, MORE = "play,wait:3000,expect:screen=1,", NEXT * 5 + OPEN + "expect:screen=6,", NEXT * 3 + OPEN + "expect:screen=11,"
SONG = MUSIC + OPEN + "play,wait:2500,expect:playing=1,"
STILL = {"Home": "", "a list": MUSIC + OPEN + "wait:800,", "folders": MUSIC, "tiles": SETTINGS, "a list with a picture of its own": SETTINGS + NEXT + OPEN + "wait:300,", "More": MORE}
MOVING = {"Now playing": SONG, "its second look": SONG + "down,wait:2000,", "a list, while a song plays": SONG + BACK + "wait:500,", "the Clock": MORE + NEXT * ENTRY["clock"] + OPEN + "wait:900,",
          "a solid that turns": SETTINGS + DOWN * 2 + OPEN + "wait:300,"}
IN, OUT = {"usb": "usb:1", "jack": "ladder:700"}, {"usb": "usb:0", "jack": "ladder:837"}


def film(n=400):
    return f"wait:300,until:whole,forget,film:{EVERY}:{n},"


def way_to(page):
    return "song" if "play,wait:2500" in {**STILL, **MOVING}[page] else ""


def pages():
    theme = count()
    for page, way in {**STILL, **MOVING}.items():
        for socket in SOCKET:
            for out in 0, 1:
                before, now = (IN[socket] + ",wait:2000,", OUT[socket]) if out else ("", IN[socket])
                if page in MOVING and socket == "jack" and "song" in way_to(page):
                    continue  # that stops then
                check(f"{page}: {socket} {'out' if out else 'in'}", way + before + film() + now + ",wait:900,expect:waves=1,wait:1500", wave(socket, out, page in STILL), THEME=next(theme) % 9, **FAST)
    check("a song, and headphones", SONG + film() + IN["jack"] + ",wait:900,expect:waves=1,play,wait:900,expect:playing=1,forget," + OUT["jack"] + ",wait:1500,expect:waves=1,expect:quiet", **FAST)
    check("nothing at the start: what is in already is no news", "expect:waves=0,wait:1500,expect:waves=0", USB="1")
    check("the part cannot be read: no rings, and the page as it was", film(200) + IN["jack"] + ",wait:900,expect:waves=0", lambda p: "" if len(set(p)) == 1 else "something has changed", NOPART="RIPPL", **FAST)


# ---------- when ----------

def moments():
    def shake(socket, *ms):
        return "".join(f"{(IN, OUT)[i % 2][socket]},wait:{t}," for i, t in enumerate(ms))
    for socket in SOCKET:
        check(f"a contact that bounces gives one wave: {socket}", "forget," + shake(socket, 12, 9, 25, 14, 31, 7, 19, 22, 900) + "expect:waves=1,wait:2500,expect:waves=1", **FAST)
        check(f"out again in the middle: that comes after it, once: {socket}", "forget," + shake(socket, 350, 560) + "expect:waves=1,wait:900,expect:waves=2,wait:2500,expect:waves=2", **FAST)
        check(f"in and out five times in a second: {socket}", "forget," + shake(socket, *[100] * 10) + "wait:1700,expect:waves=2,wait:2500,expect:waves=2", **FAST)  # in, and then that it is out
    check("the other socket in the middle of it has its own afterwards", "forget,usb:1,wait:300,ladder:700,wait:500,expect:waves=1,wait:1200,expect:waves=2,wait:1500,expect:waves=2", **FAST)
    rows = SETTINGS + DOWN + OPEN + "wait:300,"  # Sleep, Auto off, Battery
    for key, then in ("down", "expect:on=Auto off"), ("m", "expect:on=Battery"), ("play", "expect:text=15 min$"), ("back", "expect:screen=6,expect:text=Screen$"):
        check(f"a button in the middle ends it, and counts: {key}", rows + f"forget,ladder:700,wait:220,expect:waves=1,film:{EVERY}:300,{key},wait:130,{then},wait:600,expect:waves=1,expect:prompt<140",
              lambda p: "" if len(set(p[70:])) == 1 else "something still moves 0.14 s later", **FAST)


def dark():
    sleep = "until:dark,wait:1500,forget,"
    for socket in SOCKET:
        check(f"in the dark the display comes on for it: {socket}", sleep + IN[socket] + ",wait:400,expect:light,wait:800,expect:waves=1,wait:1500,expect:waves=1", **FAST)
    loose = f"{OUT['jack']},wait:4000,{IN['jack']},wait:4000,"
    check("..but not again and again for a bad contact in a pocket", sleep + IN["jack"] + ",wait:400,expect:light," + loose * 5 + "expect:dark," + loose * 3 + "expect:dark,wait:11000,forget," + OUT["jack"]
          + ",wait:400,expect:light,wait:800,expect:waves=1", **FAST)


    check("a charger in the dark: no liquid after it, and dark again in the usual time", sleep + "usb:1,wait:400,expect:light,wait:14000,expect:screen=0,expect:light,wait:20000,expect:dark,wait:9000,expect:dark,"
          + "down,wait:900,expect:light,wait:11000,expect:screen=12", **FAST)
    clock = MORE + NEXT * ENTRY["clock"] + OPEN + "wait:900,"
    check("the Clock beside a bed, dim while it charges: the rings are as dim", clock + "usb:1,wait:90000,expect:light,expect:glow<2,forget," + IN["jack"] + ",wait:300,expect:glow<2,wait:900,expect:glow<2,expect:quiet,expect:waves=1", **FAST)
    check("..and dark without the cable: nothing lights it", clock + "wait:90000,expect:dark,forget," + IN["jack"] + ",wait:900,expect:dark,expect:quiet,expect:waves=0", **FAST)


# ---------- beside a song ----------

BIRCH, CEDAR = (MUSIC + NEXT * n + OPEN + "play,wait:2500,expect:playing=1," for n in (1, 2))


def songs():
    def heard(steps, **env):
        pcm = D / f"pcm{next(number)}"
        bad = run(steps, PCM=str(pcm), **env)[0]
        sound = pcm.read_bytes() if pcm.exists() else b""
        pcm.unlink(missing_ok=True)
        return bad, sound

    def same(name, way, more=""):
        """the cable, in and out five times: to the sample what is played without the rings"""
        cable = more + "gaps:new,forget," + "usb:1,wait:1300,usb:0,wait:1300," * 5

        def one():
            bad, there = heard(way + cable + "expect:waves=10,gaps:0,expect:playing=1", **env)
            none, alone = heard(way + cable + "expect:waves=0,gaps:0,expect:playing=1", NOPART="RIPPL", **env)
            n = min(len(there), len(alone))
            return bad or none or ("" if n > 44100 * 4 * 8 and there[:n] == alone[:n] else f"{n} bytes of sound, and not the same")
        env = {"SECTOR": "2000"} if "2 ms" in name else {}
        if not sys.argv[1:] or any(x in name for x in sys.argv[1:]):
            results.append((name, pool.submit(one)))
    for kind, way in ("MP3 with 320 kbit/s", BIRCH), ("FLAC with 24 bits and 96 kHz", CEDAR):
        for look, more in ("the first look", ""), ("the second look", "down,wait:2500,"), ("its list", BACK + "wait:500,"):
            same(f"{kind}, {look}: no gap, and every sample", way, more)
        same(f"{kind}, from a card that takes 2 ms for each command", way)
        check(f"{kind}, and headphones: it stops, and goes on when somebody asks for it", "ladder:700,wait:300," + way + "gaps:new,forget," + "ladder:837,wait:1200,expect:quiet,ladder:700,wait:1200,play,wait:900,expect:playing=1," * 3
              + "expect:waves=6,gaps:0")


# ---------- what it sounds like, and when it is silent ----------

def sounds():
    silent = "expect:quiet,wait:150,expect:quiet,wait:300,expect:quiet,"
    low = 64 + 3 * 191 // 30 + 1  # volume 3 of 30
    check("headphones go in: in them", "forget,ladder:700,wait:200,expect:wired,wait:900,expect:quiet,expect:waves=1", **FAST)
    check("they come out after a while: from the speaker", "ladder:700,wait:12000,forget,ladder:837,wait:200,expect:speaker,wait:900,expect:quiet,expect:amp=0,expect:waves=1", **FAST)
    check("the cable: from the speaker, in and out", "forget,usb:1,wait:250,expect:speaker,wait:900,expect:quiet,expect:amp=0,usb:0,wait:250,expect:speaker,wait:900,expect:quiet,expect:amp=0,expect:waves=2", **FAST)
    check("the cable, with headphones in: in them", "ladder:700,wait:1500,forget,usb:1,wait:250,expect:wired,wait:900,expect:quiet,expect:waves=1", **FAST)
    check("somebody listened, and pulls them out: silence", "ladder:700,wait:300," + SONG + "forget,ladder:837,wait:200," + silent + "wait:800,expect:quiet,expect:waves=1", **FAST)
    check("..and just after that, too", "ladder:700,wait:300," + SONG + "play,wait:300," + BACK * 4 + "forget,ladder:837,wait:200," + silent + "expect:waves=1", **FAST)
    check("a song plays: nothing but the song", SONG + "forget,usb:1,wait:900,expect:playing=1,expect:speaker,expect:waves=1", **FAST)
    check("a song is paused: silence", SONG + "play,wait:1500,expect:quiet,forget,usb:1,wait:200," + silent + "expect:waves=1", **FAST)
    check("the sounds are switched off", SETTINGS + DOWN * ROW["sounds"] + "play,wait:400,forget,usb:1,wait:200," + silent + "expect:waves=1", **FAST)
    check("the volume is 0", "voldn,wait:120," * 14 + "wait:300,forget,usb:1,wait:200," + silent + "expect:waves=1", **FAST)
    check("the volume is low: not louder than a song would be", "voldn,wait:120," * 9 + f"wait:300,forget,usb:1,wait:250,expect:speaker,wait:900,expect:loudest<{low + 1}", **FAST)
    check("the volume is high: no louder than the other sounds", "volup,wait:120," * 18 + "wait:300,forget,usb:1,wait:250,expect:speaker,wait:900,expect:loudest<169", **FAST)
    check("a button in the middle of it: the song begins at once", MUSIC + OPEN + "forget,usb:1,wait:200,expect:speaker,play,wait:900,expect:playing=1,expect:speaker,expect:prompt<140,wait:900,gaps:0", **FAST)


# ---------- what is not disturbed ----------

def not_then():
    both = "forget,usb:1,wait:1200,ladder:700,wait:1200,"
    check("the microphone is recorded", "down,wait:120,down,wait:120," + AT_RECORDER + "play,wait:900,play,wait:2500," + both + "expect:waves=0", MIC="1", **FAST)
    check("an alarm rings", "until:rings=1,wait:900," + both + "expect:rings=1,expect:waves=0", CLOCK="2026-12-29 06:59:55", ALM=alm(wake("7:00", DAILY)), **FAST)
    for ms in 900, 1300:  # it rings 1.5 s after the way has begun
        check(f"an alarm begins {1500 - ms} ms after something has been plugged in", f"wait:{ms},usb:1,wait:{2500 - ms},expect:rings=1,wait:1500,expect:rings=1", CLOCK="2026-12-29 06:59:55",
              ALM=alm(wake("7:00", DAILY)), **FAST)
    check("the liquid", MORE + NEXT * ENTRY["liquid"] + OPEN + "wait:900," + both + "expect:waves=0", **FAST)
    long = "wait:9000,expect:light,forget,usb:1,wait:500,expect:screen=0,expect:waves=1,"  # the liquid is due as soon as the player charges
    check("nobody has pressed a button for long, and the cable goes in: first the rings, then the liquid", long + "wait:900,expect:screen=12,expect:waves=1", **FAST)
    check("..and with a computer at its other end: the question after them", long + "expect:notext=Just charge,until:text=Just charge$,wait:1500,expect:waves=1,down,wait:200,play,wait:1200,expect:screen=12,"
          + "expect:waves=1", PC="1", **FAST)
    for ms in 600, 450, 300, 150, 50:  # it comes ten seconds after the last button. The volume is 0: a sound would put it off
        check(f"the liquid comes by itself, and headphones {ms} ms before that", "voldn,wait:120," * 14 + f"forget,usb:1,wait:{9880 - ms},ladder:700,wait:1500,expect:screen=12,back,wait:900,expect:screen=0", **FAST)
    check("a film plays", MORE + NEXT * ENTRY["videos"] + OPEN + "play,wait:2500," + "forget,usb:1,wait:1500,usb:0,wait:1500,expect:waves=0", **FAST)
    check("the power menu asks: none over it", "power,wait:500," + both + "expect:waves=0", **FAST)
    check("the power menu comes in the middle of it", "forget,usb:1,wait:200,expect:waves=1,power,wait:900,expect:waves=1," + BACK + "expect:screen=0", **FAST)
    check("a computer asks: right after them, and not before", "forget,usb:1,wait:500,expect:waves=1,expect:notext=Just charge,until:text=Just charge$,wait:1500,expect:waves=1", PC="1", **FAST)


storage()
for group in pages, moments, dark, songs, sounds, not_then:
    group()
bad = 0
for name, what in results:
    wrong = what.result()
    bad += bool(wrong)
    print(f"{'FAIL' if wrong else 'ok  '}  {name}{': ' + wrong if wrong else ''}", flush=True)
print(f"{len(results)} checks, {bad} failed")
sys.exit(bool(bad) or not results)
