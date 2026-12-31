#!/usr/bin/env python3
"""The equalizer's program, its rows in Settings and in the options of a song, and the limit of the volume. tone_test.py [name of a test]..."""
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from rows import ENTRY, IN_SONG, ROW, SEL

SIM = Path(__file__).resolve().parent / "sim"
SRC = SIM.parent.parent / "os/src"
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
APP = ENTRY["tone"]
EQ = (SRC / "eq.c").read_text()
NAMES = re.findall(r'"([^"]*)"', re.search(r"tone_name\[.*?\};", EQ)[0])
PRESET = dict(zip(NAMES, [[int(x) for x in t.split(",")] for t in re.findall(r"^\tT\((.*?)\)", EQ, re.M)]))
ORDER = ["Off", "Bass", "Rock", "Pop", "Jazz", "Classical", "Hip hop", "Dance", "Voice", "Clear", "Soft", "My own"]
NOTES = 60, 230, 910, 3600, 14000
MID, END, STEP = 62, 106, 4.95  # the row where nothing is changed, the first below the picture, and what a step of a handle is there

DOWN, UP, NEXT, PREV, PLAY, BACK = (f"{k},wait:120," for k in ("down", "m", "next", "prev", "play", "back"))
OPEN = "wait:600,expect:screen=12,"
MORE = NEXT * 3 + "play,wait:300,expect:screen=11," + NEXT * APP + "play," + OPEN  # all from Home, its first tile highlighted
SETTINGS = NEXT * 5 + "play,wait:300,expect:screen=6,"
SONG = "play,wait:400,play,wait:400,play,wait:900,expect:screen=100,"  # the first of the first folder
OPTIONS = "m,wait:300,expect:screen=8," + DOWN * IN_SONG["tone"] + "next," + OPEN
HOME = "back,wait:300," * 3 + "expect:screen=0,"  # from a song
AWAY = "back,wait:300," * 2 + "expect:screen=0,"  # from a list of Settings
OFF = "power,wait:900,play,wait:3000"
LIMIT = SETTINGS + DOWN * ROW["limit"]


def heard_with(name):
    """What lies in the light is written first, then what Play does: here the sound is on, and Play takes it away. (until: only what has
    been written since it was asked last; a redraw between the press and what it does would write both.)"""
    return f"until:text={name}\n\nWithout$,"


def heard_without(name):
    return f"until:text=Without\n\n{name}$,"


def wav(name, secs, hz=44100, f=None):
    """a stereo song: f(sample) of both channels, or silence"""
    n = secs * hz
    data = struct.pack(f"<{n}h", *[f(i) for i in range(n)]) if f else bytes(2 * n)
    both = bytearray(4 * n)
    for i in range(2):
        both[i::4] = both[i + 2::4] = data[i::2]
    (D / name).write_bytes(b"RIFF" + struct.pack("<I", 4 * n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 2, hz, 4 * hz, 4, 16) + b"data" + struct.pack("<I", 4 * n) + both)
    return D / name


def image(name, *songs, size="100M", sector=512):
    img = D / name
    subprocess.run(["truncate", "-s", size, img], check=True)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", str(sector), img], check=True, stdout=subprocess.DEVNULL)
    for d in sorted({"/".join(p.split("/")[:i]) for _, p in songs for i in range(1, p.count("/") + 1)}):
        subprocess.run(["mmd", "-i", img, "::" + d], check=True, env=ENV)
    for f, p in songs:
        subprocess.run(["mcopy", "-i", img, f, "::" + p], check=True, env=ENV)
    return img


count = iter(range(10 ** 6))


def run(steps, card=None, start=3500, ends=True, **env):
    """on a copy of the card, or, called "own", of the built-in storage; what was printed, and the pictures taken: rows of (r, g, b)"""
    n, img = next(count), "none"
    if card:
        copy = D / f"{n}.img"
        subprocess.run(["cp", "--reflink=auto", D / card, copy], check=True)
        if card == "own":
            env = {"BUILTIN": str(copy), "BUILTIN_WRITE": "0", **env}
        else:
            img = copy
    p = subprocess.run([SIM, img, f"wait:{start}," + re.sub(r"shot:(\w+)", rf"shot:{D}/{n}-\1.ppm", steps).strip(",")], capture_output=True, text=True, env={**ENV, "REDRAW": "1", **env})
    if card:
        copy.unlink()
    out = p.stdout + p.stderr
    assert not p.returncode and "runtime error" not in out, out[-500:]
    assert not ends or "done:" in out, out[-300:]
    pics = {}
    for f in D.glob(f"{n}-*.ppm"):
        b = f.read_bytes()[-128 * 160 * 3:]
        pics[f.stem.split("-")[1]] = [[tuple(b[(y * 128 + x) * 3:][:3]) for x in range(128)] for y in range(160)]
        f.unlink()
    return out, pics


# ---------- ways in and out ----------

def ways(card):
    """from More, from Settings and from the options of a song, and back to where it was opened"""
    run(MORE + "expect:text=Off$," + DOWN + f"expect:text=Bass$,back,wait:300,expect:screen=11,expect:sel={SEL['tone']},back,wait:300,expect:screen=0", card)
    row = "expect:sel={},expect:text=Bass$,"
    run(SETTINGS + DOWN * ROW["tone"] + "next," + OPEN + DOWN + "back,wait:300,expect:screen=6," + row.format(ROW["tone"]) + AWAY, card)
    run(SONG + OPTIONS + DOWN + "back,wait:300,expect:screen=8," + row.format(IN_SONG["tone"]) + "back,wait:300,expect:screen=100,expect:speaker,back,wait:300,expect:screen=1,expect:nent=2,gaps:0", card)
    run(SONG + OPTIONS + PREV + "back,wait:300,back,wait:300,expect:screen=100,play,wait:200,expect:quiet," + OPTIONS + "back,wait:300,expect:screen=8,back,wait:300,expect:screen=100", card)  # while it pauses


def rows():
    """Play in the rows chooses the next sound, heard at once, says how to get further, and has room for the long names"""
    want = "".join(f"play,wait:200,expect:text={n}$," + ("expect:text=EQ$," if n in ("Classical", "Hip hop", "Dance") else "expect:text=Equalizer$,") + "expect:text=\ue003 Edit$," for n in ORDER[1:] + ORDER[:1])
    run(SETTINGS + DOWN * ROW["tone"] + want, "song")
    run(SONG + "m,wait:300," + DOWN * IN_SONG["tone"] + want + "gaps:0", "song")


def unreadable():
    """the program cannot be read: a word about it, and one is where one was"""
    said = "wait:600,expect:text=Can,"
    run(NEXT * 3 + "play,wait:300," + NEXT * APP + "play," + said + f"expect:screen=11,expect:sel={SEL['tone']}", "song", NOPROGRAM="1")
    run(SETTINGS + DOWN * ROW["tone"] + "next," + said + f"expect:screen=6,expect:sel={ROW['tone']}," + AWAY, "song", NOPROGRAM="1")
    run(SONG + "m,wait:300," + DOWN * IN_SONG["tone"] + "next," + said + "expect:screen=8,back,wait:300,expect:screen=100,back,wait:300,expect:screen=1,expect:nent=2,gaps:0", "song", NOPROGRAM="1")


def song_ends():
    """the song is over when one comes back to its options: then there are none, and the list is there again"""
    run(SONG + NEXT + OPTIONS + "wait:12000,expect:quiet," + DOWN + "back,wait:400,expect:screen=1,expect:nent=2,expect:text=short", "song")
    run(SONG + NEXT + HOME + "wait:300,next,wait:120,next,wait:120,play,wait:300,expect:screen=100," + OPTIONS + "wait:12000,expect:quiet,back,wait:400,expect:screen=0", "song")


def card_goes():
    """the card is pulled out, or changed for another, while the program covers its list"""
    pulled = SONG + OPTIONS + "cardout,wait:4000,expect:quiet,expect:text=Card removed," + DOWN + "back,wait:600,expect:screen=1,"
    run(pulled + "expect:text=No music yet", "song")
    run(pulled.replace("back,", "cardin,wait:3500,expect:text=Card ready,back,") + "expect:nent=1,wait:2000,expect:nent=1,play,wait:300,expect:nent=2", "song")
    run(pulled.replace("back,", f"card:{D}/other,wait:3500,back,") + "expect:nent=3", "song")
    run(SETTINGS + DOWN * ROW["tone"] + "next," + OPEN + "cardout,wait:4000," + DOWN + "back,wait:300,expect:screen=6,expect:text=Bass$," + AWAY, "song")
    run(MORE + "err:3," + (DOWN + NEXT + UP) * 6 + "back,wait:300,err:0,expect:screen=11", "song")


def headphones_play():
    """Play on headphones starts a song beside the program, to listen to while choosing"""
    bt = NEXT + "play,wait:8000,expect:bt=5,back,wait:300," + PREV
    over = bt + MORE + DOWN * 2 + "btkey:44,wait:2500,expect:playing=1,expect:headphones,expect:screen=12,"
    over = SONG + NEXT + HOME + "wait:9000,expect:quiet," + over  # nothing plays any more, but the player remembers what did
    run(over.replace("btkey:44", "play,wait:200," + heard_without("Rock") + "btkey:44") + heard_without("Rock"), "song", BTPAIRED="1")
    run(over + "expect:text=Rock$," + DOWN + f"expect:text=Pop$,back,wait:300,expect:screen=11,expect:sel={SEL['tone']},expect:playing=1," + "back,wait:300," + UP + "play,wait:300,expect:screen=100," + OPTIONS
        + "expect:text=Pop$,back,wait:300,expect:screen=8,back,wait:300,expect:screen=100", "song", BTPAIRED="1")


# ---------- keys ----------

def keys():
    """every key in the program does what the screen says"""
    run(MORE + "".join(f"expect:text={n}$," + DOWN for n in ORDER) + "expect:text=Off$," + "".join(UP + f"expect:text={n}$," for n in ORDER[::-1]), "song")
    bands = "Deep bass", "Warmth", "Voices", "Clarity", "Sparkle"
    run(MORE + DOWN * 2 + "".join(NEXT + f"expect:text={b}$,expect:text={v}$," for b, v in zip(bands, ("+4.5", "+1.5", "-3.0", "+3.0", "+4.5"))) + NEXT + "expect:text=Voices$,expect:notext=+,expect:text=Rock$,"
        + "".join(PREV + f"expect:text={b}$," for b in bands[::-1]) + PREV + "expect:text=Bass$,expect:text=Treble$", "song")
    # a handle: it makes the sound the listener's own, begins where it was, and stops at both ends
    run(MORE + DOWN * 2 + NEXT * 3 + "expect:text=Rock$," + UP + "expect:text=My own$,expect:text=-1.5$," + UP + "expect:text=0.0$," + UP * 9 + "expect:text=+10.5$," + DOWN * 16 + "expect:text=-10.5$," + UP
        + "expect:text=-9.0$," + PREV + "expect:text=Warmth$,expect:text=+1.5$," + NEXT * 3 + "expect:text=Sparkle$,expect:text=+4.5$", "song")
    # comparing: only when there is something to compare; any change ends it
    run(MORE + "play,wait:200,expect:text=Choose a sound first,expect:text=Off$,expect:notext=Without," + DOWN * 2 + heard_with("Rock") + "play,wait:200," + heard_without("Rock") + "play,wait:200," + heard_with("Rock") + "play,wait:200,"
        + DOWN + heard_with("Pop") + "play,wait:200," + heard_without("Pop") + NEXT + "expect:text=Without$,expect:text=Deep bass$,play,wait:200,expect:text=Pop$,play,wait:200,expect:text=Without$," + UP + "expect:text=My own$,expect:text=+4.5$", "song")
    run(MORE + DOWN * 2 + "play,wait:200," + heard_without("Rock") + "back,wait:300,play," + OPEN + heard_with("Rock"), "song")  # not for ever
    for held in "ladder:290,", "ladder:400,", "ladder:40,":  # held keys repeat, and nothing gets stuck
        run(SONG + OPTIONS + NEXT + held + "wait:3000,ladder:837,wait:300," + held + "wait:900,ladder:837,wait:300,expect:screen=12,back,wait:300,expect:screen=8,gaps:0", "song")


def helps():
    """the lowest line has the buttons, and whoever changes something and hears nothing of it is told why"""
    idle, air, title = "Play a song to hear it", "Not for the radio", "Equalizer"
    run(MORE + f"expect:text=Edit$,expect:notext=Without,expect:text={title}$," + DOWN + f"expect:text=Edit$,expect:text=Without$,expect:text={idle}$,wait:2500,expect:text={title}$,"
        + NEXT + f"expect:text=Move$,expect:text=Next$,expect:notext=Edit,expect:notext=Without,expect:notext={idle}," + UP + f"expect:text={idle}$,wait:2500,play,wait:200,expect:text={idle}$", "song")
    run(SONG + OPTIONS + f"expect:text={title}$," + (DOWN + f"expect:notext={idle},") * 2 + "play,wait:200," + heard_without("Rock") + f"expect:notext={idle}," + NEXT + UP + f"expect:text=Move$,expect:notext={idle}", "song")
    radio = NEXT * 4 + "play,wait:2500,expect:screen=10,expect:air=3,back,wait:300,expect:screen=0,expect:sel=2," + NEXT
    tuned = "ladder:700,wait:1500," + radio + "play,wait:300,expect:screen=11," + NEXT * APP + "play," + OPEN + f"expect:notext={air}," + DOWN + f"expect:text={air}$,"
    run(tuned + "volup,wait:200,expect:text=13$,expect:screen=12,back,wait:300,expect:screen=11,back,wait:300,expect:air=3", "song")


# ---------- the sound ----------

def level(s, f, hz=44100):
    c = sum(x * complex(math.cos(2 * math.pi * f * i / hz), math.sin(2 * math.pi * f * i / hz)) for i, x in enumerate(s))
    return 20 * math.log10(abs(c) / len(s) + 1e-9)


def last(steps, secs=.25):
    """the left channel at the end of what was played"""
    pcm = D / f"{next(count)}.pcm"
    run(SONG + OPTIONS + steps + "wait:1500,gaps:0,expect:speaker", "notes", PCM=str(pcm))
    b = pcm.read_bytes()[-4 * int(44100 * secs):]
    pcm.unlink()
    return b, struct.unpack(f"<{len(b) // 2}h", b)[::2]


def heard(name, steps=None, bands=None):
    """what is chosen on the screen is what comes out: five notes, each as loud against the others as its handle says"""
    s = last(DOWN * ORDER.index(name) if steps is None else steps)[1]
    got = [level(s, f) for f in NOTES]
    want = [1.5 * x for x in bands or PRESET[name]]
    off = [g - w for g, w in zip(got, want)]
    assert max(off) - min(off) < .5, [round(x - off[2], 2) for x in off]


def untouched():
    """Off, and comparing: every sample as it is in the file"""
    song = (D / "notes.wav").read_bytes()
    for steps in "", DOWN * 2 + PLAY, DOWN * 11 + NEXT * 2, DOWN * 3 + PLAY + PREV:
        b = last(steps)[0]
        assert song.find(b[:400]) >= 0 and b in song, steps
    assert last(DOWN * 2 + PLAY * 2)[0] not in song


# ---------- what is kept ----------

def kept(card, own, writes):
    """a sound of one's own and the limit are there again after switching off: in a file, or in the clock's registers"""
    n = next(count)
    env = {"KEPT": str(D / f"{n}.kept"), "BTPAIRED": "0"}
    if own:
        subprocess.run(["cp", "--reflink=auto", D / "own", D / f"{n}.own"], check=True)
        env |= {"BUILTIN": str(D / f"{n}.own")} | ({"BUILTIN_WRITE": "0"} if writes else {})
    img = D / f"{n}.card" if card else "none"
    if card:
        subprocess.run(["cp", "--reflink=auto", D / "song", img], check=True)

    def on(steps, off=False):
        p = subprocess.run([SIM, img, "wait:3500," + steps.strip(",")], capture_output=True, text=True, env={**ENV, **env})
        assert not p.returncode and ("POWER OFF" in p.stdout) == off, (p.stdout + p.stderr)[-400:]
    on(LIMIT + PLAY * 2 + AWAY + PREV * 5 + MORE + DOWN * 2 + NEXT + UP * 9 + NEXT + DOWN * 12 + NEXT + UP * 2 + NEXT * 2 + DOWN * 3 + OFF, True)  # switched off right there
    look = MORE + "expect:text=My own$," + "".join(NEXT + f"expect:text={v}$," for v in ("+10.5", "-10.5", "0.0", "+3.0", "0.0"))
    on(look + "back,wait:300,back,wait:300," + PREV * 3 + LIMIT + "expect:text=20$," + "back,wait:300," + OFF, True)
    on(MORE + DOWN * 3 + "expect:text=Rock$,back,wait:1500")  # the power goes away after it was left
    if card or writes:  # ..and the battery was empty: only the file knows
        (D / f"{n}.kept").write_bytes(bytes(16))
    on(MORE + "expect:text=Rock$")


# ---------- the limit of the volume ----------

def limit():
    """the player's own volume: goes down at once, no further up, also at the next start; and none again"""
    high, up = "volup," * 20 + "wait:200,", "volup," * 9 + "wait:200,"
    run(high + "expect:text=30$," + LIMIT + "expect:text=Vol. limit$,expect:text=Off$," + "".join(PLAY + f"expect:text=Not louder than {n}$,expect:text={n}$," + up + f"expect:text={n}$," for n in (25, 20, 15))
        + "voldn,wait:200,expect:text=14$," + PLAY + "expect:text=No limit$," + up + "expect:text=23$", "song")
    run(SONG + high + HOME + LIMIT + PLAY * 3 + AWAY + "back,wait:300,expect:screen=100," + "m,m,m,wait:200,expect:text=15$,down,wait:200,expect:text=14$,gaps:0", "song", NOVOL="1")  # M and Down are the volume there
    kept = str(D / f"{next(count)}.kept")
    run(high + LIMIT + PLAY * 3 + "back,wait:300," + OFF, ends=False, KEPT=kept)
    run("volup,wait:200,expect:text=15$,voldn,wait:200,expect:text=14$", KEPT=kept)
    kept = str(D / f"{next(count)}.kept")
    run(high + LIMIT + PLAY * 4 + "expect:text=No limit$,back,wait:300," + OFF, ends=False, KEPT=kept)
    run("volup,wait:200,expect:text=16$", KEPT=kept)  # it does not come back as loud as it was before the limit
    _, p = run(LIMIT + PLAY * 3 + "wait:2500," + up + "shot:full," + "voldn," * 9 + "wait:200,shot:low")
    bar = [[p[k][8][x] for x in range(24, 104)] for k in ("full", "low")]
    assert bar[0][0] == bar[0][36] == bar[0][41] == bar[1][0] != bar[1][36], "the bar does not end at the limit"
    lit, dark, behind = bar[0][0], bar[1][36], [b[38:40] + b[42:] for b in bar]  # behind it is the picture under the list, and the mark at the limit
    assert behind[0] == behind[1] and dark != lit and not {dark, lit} & set(behind[0]), "there is something behind it"


def headphones(steps, tell, most):
    """headphones with a volume of their own, 0 to 127: those that know every step, only a few, or do as they like"""
    up = "volup,wait:60," * 9
    bt = PREV * 5 + NEXT + "play,wait:8000,expect:bt=5,back,wait:300,expect:screen=0,"
    set_ = LIMIT + PLAY * 2 + "expect:text=20$," + AWAY
    env = {"BTPAIRED": "1"} | ({"BTSTEPS": str(steps)} if steps is not None else {})
    calm = f"wait:6000,expect:own={most},wait:3000,expect:own={most},"
    run(set_ + bt + "expect:own=64," + f"btvol:{tell}," + calm + up + calm + f"btvol:{tell},wait:300,expect:own={most},btvol:40,wait:2000,expect:own=40", "song", **env)
    run(bt.replace(PREV * 5, "") + f"btvol:{tell},wait:1500,expect:own={tell},wait:2000,expect:own={tell}," + PREV + set_ + calm, "song", **env)  # set while they are connected


def odd_headphones():
    """some do not listen, and are left alone; some have no volume of their own; and those that come louder go down"""
    bt = PREV * 5 + NEXT + "play,wait:8000,expect:bt=5,back,wait:300,expect:screen=0,"
    set_ = LIMIT + PLAY * 2 + AWAY
    out, _ = run(set_ + bt + "btvol:127,wait:20000", "song", BTPAIRED="1", BTSTEPS="0", BTLOG="1")
    asked = len(re.findall(r"bt cmd 26", out))
    assert 5 < asked < 9, asked
    run("volup," * 20 + set_ + bt + "volup,wait:200,expect:text=20$,voldn,wait:200,expect:text=19$", "song", BTPAIRED="1", BTNOABS="1")
    lost = "btdrop,wait:200,"
    run(set_ + bt + "btvol:127,wait:4000,expect:own=84," + lost + "wait:300,volup,wait:200,expect:text=13$", "song", BTPAIRED="1")  # the player's own again


# ---------- the picture ----------

BRIGHT = (.299, .587, .114)


def light(c):
    return sum(a * b for a, b in zip(c, BRIGHT))


def themes(n):
    """in every style, and in one's own, the curve, the handles and the words stand out"""
    custom = {9: b"title = Loud\naccent = #ff8800\naccent2 = #00ff88\n", 10: b"background = #ffffff\nbackground2 = #e8f0f4\npanel = #dde6ee\ntext = #202020\ndim = #607080\naccent = #0060c0\naccent2 = #c06000\naccent text = #ffffff\n"}
    card = "song"
    if n in custom:
        (D / f"theme{n}.txt").write_bytes(custom[n])
        card = image(f"theme{n}", (D / "short.wav", "Music/A/short.wav"), (D / f"theme{n}.txt", "Style/theme.txt"), size="40M").name
    style = SETTINGS + DOWN * ROW["style"] + "play,wait:300,expect:screen=5," + DOWN * min(n, 9) + "play,wait:300,back,wait:300," + AWAY + PREV * 5 + SETTINGS + DOWN * ROW["tone"] + "next," + OPEN
    _, p = run(style + "wait:900,shot:flat," + DOWN * 2 + "wait:900,shot:rock," + NEXT * 3 + "wait:900,shot:one", card)
    flat, rock, one = p["flat"], p["rock"], p["one"]
    for x in (4, 26, 52, 77, 102, 124):  # beside the handles: the line, and the page above and below it
        there, far = light(flat[MID][x]), light(flat[MID - 20][x])
        assert abs(there - far) > 60, (n, x, there, far)
        assert abs(light(flat[MID + 23][x]) - far) < 25, (n, x, "below")
    for i, steps in enumerate(PRESET["Rock"]):  # the handles, at their places
        y = round(MID - STEP * steps)
        assert abs(light(rock[y][14 + 25 * i]) - light(rock[24][14 + 25 * i])) > 60, (n, i)
    big = [sum(abs(light(one[y][x]) - light(one[y][64])) > 60 for x in range(56, 73)) for y in (MID + 4, MID + 16)]
    assert [sum(p["one"][y][x] != p["rock"][y][x] for y in range(MID + 2, MID + 18) for x in range(56, 73)) > 20][0], (n, "the chosen handle looks like the others", big)
    for y, w in ((END, "the captions"), (END + 16, "the name"), (END + 36, "the buttons")):
        assert max(light(c) for r in flat[y:y + 15] for c in r) - min(light(c) for r in flat[y:y + 15] for c in r) > 60, (n, w)


def curve():
    """the line goes through all handles that do something at this rate; the others are pale, and so are all of them while comparing"""
    for hz, bands in ((8000, 3), (16000, 4), (22050, 5), (48000, 5)):
        _, p = run(SONG + "play,wait:200," + OPTIONS + DOWN * 2 + "wait:1500,shot:on,play,wait:1500,shot:off", f"r{hz}")
        shown = [max(light(c) for r in p["on"][y - 1:y + 2] for c in r[x - 1:x + 2]) for x, y in ((14 + 25 * i, round(MID - STEP * s)) for i, s in enumerate(PRESET["Rock"]))]
        assert all((a > 200) == (i < bands) for i, a in enumerate(shown)), (hz, shown)
        def line(pic, x):
            return max(range(22, END - 2), key=lambda y: light(p[pic][y][x]))
        assert all(abs(line("off", x) - MID) <= 1 for x in (26, 52, 77, 102)), hz
        beside = [abs(line("on", 14 + 25 * i + d) - (MID - STEP * s)) for i, s in enumerate(PRESET["Rock"][:bands]) for d in (-5, 5)]
        assert max(beside) < 6, (hz, beside)


def lit():
    """what M and VOL change lies in the light: the sound, or the handle, its name and its value, which are below it"""
    _, p = run(MORE + DOWN * 2 + "wait:2500,shot:0," + "".join(NEXT + f"wait:900,shot:{i + 1}," for i in range(5)), "song")
    for i in range(6):
        there = [(x, y) for y in range(END, 141) for x in range(128) if light(p[str(i)][y][x]) > 100 and light(p[str(i)][y][x - 1]) > 100]
        rows = [y for y in range(END, 141) if sum(b == y for _, b in there) > 30]
        first, last = min(x for x, y in there if y in rows), max(x for x, y in there if y in rows)
        assert (rows[0], len(rows)) == (END if i else END + 16, 17) and (not i or first < 14 + 25 * (i - 1) < last), (i, rows, first, last)


def quiet():
    """without music the picture comes to rest, and is the same again after the power menu, a message and a dark screen"""
    rest = "wait:900,shot:{},"
    for way in "", NEXT:
        _, p = run(MORE + DOWN * 6 + way + rest.format("a") + "power,wait:900,back,wait:900,shot:b,volup,wait:3000,shot:c,wait:34000,expect:dark,m,wait:900,expect:light,expect:text=Hip hop$,shot:d", "song")
        for k in "bcd":
            assert p["a"][19:] == p[k][19:], (way, k)
    out = [int(run(MORE + DOWN + f"wait:{w}", "song")[0].split(" blits")[0].split()[-1]) for w in (2700, 6000)]  # the message has gone
    assert out[1] == out[0], ("drawn though nothing moves", out)


def smooth():
    """pictures a second with the cost of a strip and of a piece of MP3 as they are on the player: how often a row is drawn that each one has"""
    for name, keys, least in ("only the music moves", "wait:240,", 30), ("the curve moves as well", "down,wait:240,", 22):
        out, _ = run(SONG + OPTIONS + DOWN * 2 + "wait:900,sent:100," + keys * 40 + "sent:100,gaps:0", "mp3", REDRAW="", DRAW="1900", DECODE="8600")
        (a, n), (b, m) = ((int(x) for x in t) for t in re.findall(r"^(\d+) ms: row 100 was sent (\d+)", out, re.M))
        rate = 1000 * (m - n) / (b - a)
        assert rate > least, (name, rate)
        print(f"      {name}: {rate:.0f} pictures a second")


# ---------- anything at any time ----------

def gapless(card, seed, **env):
    """the music goes on whatever is pressed, also with songs that take most of the time, slow drawing and a slow card"""
    menu = SONG + "m,until:screen=8,"  # the card may be slow
    run(menu + DOWN * IN_SONG["tone"] + "next," + OPEN + "rand:120,wait:500,gaps:0,expect:speaker", card, SEED=str(seed), CARD="0", KEYS="1,2,3,4,6,3,4,4,8,9", **env)
    run(menu + DOWN * IN_SONG["tone"] + ("next," + OPEN + "down,wait:90,m,wait:40,back,wait:500,play,wait:90,") * 6 + "gaps:0,expect:speaker", card, **env)


def monkey(seed, keys, card="song"):
    """random keys, with the card, headphones, battery and power changing; it may end switched off"""
    out, _ = run((SONG + OPTIONS if seed % 2 else MORE) + "rand:350,wait:3000", card, ends=False, SEED=str(seed), EVENTS="1", BTPAIRED=str(seed % 3), KEYS=keys)
    assert re.search(r"done:|POWER OFF|REBOOT|USB", out), out[-300:]


def switched_off():
    """switching off from the program, also while comparing and with a key pressed just before"""
    for steps in "", DOWN + PLAY, "down,wait:20,", NEXT + "m,wait:10,":
        out, _ = run(SONG + OPTIONS + steps + OFF, "song", ends=False)
        assert "POWER OFF" in out, (steps, out[-200:])
    run(SONG + OPTIONS + "power,wait:900,down,wait:200,play,wait:900,expect:screen=12,back,wait:2600,expect:screen=12,expect:speaker,gaps:0", "song")  # the buttons locked: they do nothing


INSIDE, ANY = "1,2,3,4,6,3,4,1,2,3,4,7,8,9", "1,2,3,4,6,3,4,1,2,3,4,5,6,6,1,4"
tests = [(ways, "song"), (ways, "own"), (rows,), (unreadable,), (song_ends,), (card_goes,), (headphones_play,), (keys,), (helps,), *((heard, n) for n in ORDER[:-1]),
         (heard, "My own", DOWN * 11 + NEXT + UP * 4 + NEXT + DOWN * 3 + NEXT * 2 + UP * 2 + NEXT + DOWN * 5, (4, -3, 0, 2, -5)), (untouched,),
         (kept, 1, 0, 0), (kept, 0, 1, 0), (kept, 0, 1, 1), (kept, 1, 1, 1), (kept, 0, 0, 0), (limit,), (odd_headphones,),
         (headphones, None, 127, 84), (headphones, 127, 127, 84), (headphones, 16, 127, 79), (headphones, 15, 127, 84), (headphones, 8, 127, 79), (headphones, 4, 127, 63),
         *((themes, n) for n in range(11)), (curve,), (lit,), (quiet,), (smooth,), (switched_off,),
         *((monkey, s, INSIDE if s % 4 < 2 else ANY) for s in range(8)), *((monkey, s, INSIDE if s < 10 else ANY, "own") for s in range(8, 12))]
tests += [(gapless, c, s, e) for s, (c, e) in enumerate((c, e) for c in ("mp3", "flac") for e in ({}, {"DRAW": "14000"}, {"SECTOR": "4000"}))]


def songs():
    """what the tests above play"""
    note = [2 * math.pi * f / 44100 for f in NOTES]
    wav("notes.wav", 14, f=lambda i: int(sum(1600 * math.sin(w * i) for w in note)))
    wav("long.wav", 60, 22050), wav("short.wav", 8, 22050)
    image("song", (D / "long.wav", "Music/Test/long.wav"), (D / "short.wav", "Music/Test/short.wav"))
    image("own", (D / "long.wav", "Music/Test/long.wav"), (D / "short.wav", "Music/Test/short.wav"), sector=1024)
    image("notes", (D / "notes.wav", "Music/Test/notes.wav"), size="40M")
    image("other", *((D / "short.wav", f"Music/{a}/x.wav") for a in "ABC"), size="40M")
    for hz in 8000, 16000, 22050, 48000:
        image(f"r{hz}", (wav(f"{hz}.wav", 20, hz), "Music/Test/x.wav"), size="40M")
    for k, src in ("mp3", "anoisesrc=seed=1:d=90:a=0.4:r=48000"), ("flac", "anoisesrc=seed=1:d=90:a=0.004:r=96000:c=white"):
        more = ["-b:a", "320k"] if k == "mp3" else ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", src, "-ac", "2", *more, D / f"long.{k}"], check=True)
        image(k, (D / f"long.{k}", f"Music/Test/long.{k}"), size="150M")


def one(t):
    try:
        t[0](*[a for a in t[1:] if not isinstance(a, dict)], **next((a for a in t[1:] if isinstance(a, dict)), {}))
    except Exception as e:  # noqa: BLE001
        return t, f"{type(e).__name__} {str(e)[-420:]}"
    return t, ""


bad = 0
songs()
with ThreadPoolExecutor(int(os.environ.get("JOBS", 6))) as ex:
    for t, e in ex.map(one, [t for t in tests if len(sys.argv) < 2 or t[0].__name__ in sys.argv[1:]]):
        bad += bool(e)
        print("FAIL " if e else "ok   ", t[0].__name__, *(str(a)[:24] for a in t[1:]), e, flush=True)
sys.exit(bad > 0)
