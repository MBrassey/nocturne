#!/usr/bin/env python3
"""The look and feel of all menus: any key shows at once, the highlight slides, stays in sight and comes to rest in the right
picture; tiles take every key; no theme is hard to read; the sound does not suffer. design_test.py [name of a test]..."""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

from rows import ENTRY, MAIN, ROW, SEL, SRC
from wakes import chip

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "REDRAW": "1", "HOURS": "24", "BUILTIN": str(D / "own.img")}
SEED = int(os.environ.get("SEED", 1))
WALL = (SRC.parent / "art/wallpaper.art").read_bytes()
FAST = {"DRAW": "1500"}  # what a strip of the display takes on the player; the usual 9000 is there to find gaps in the sound
number = count()


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, stdout=subprocess.DEVNULL, env=ENV)


def wav(name, secs):
    n = 22050 * 2 * secs
    (D / name).write_bytes(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
    return D / name


def cover(n):
    px = bytes((x * 5 + y * 3 * n + c * 70) & 255 for y in range(96) for x in range(96) for c in range(3))
    (D / f"{n}.bmp").write_bytes(b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(px), 0, 54, 40, 96, 96, 1, 24, 0, len(px), 0, 0, 0, 0) + px)
    return D / f"{n}.bmp"


def junk(name, size, then=b""):
    """nothing that a decoder could take for the beginning of a sound, and then perhaps something"""
    rnd = random.Random(size)
    (D / name).write_bytes(bytes(rnd.choices(range(0xE0), k=size)) + then)
    return D / name


def storages():
    """folders with and without a picture on both storages, a long one, and songs of three kinds; and a card with songs that have no sound, or not at once"""
    long, short, mp3, flac = wav("long.wav", 90), wav("short.wav", 1), D / "song.mp3", D / "song.flac"
    for song in mp3, flac:
        sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2765*t)+0.1*random(0):d=90:s=44100", "-ac", "2", song)
    card = [(long, "Amber/One.wav"), (short, "Amber/Two.wav"), (cover(1), "Amber/cover.bmp"), (long, "Birch/One.wav"), (cover(2), "Birch/cover.bmp"), (long, "Coral/One.wav"),
            (mp3, "Dune/One.mp3"), (flac, "Ember/One.flac"), (cover(3), "Ember/cover.bmp")] + [(short, f"Fern/Leaf {i:02}.wav") for i in range(1, 31)]
    broken, silent = junk("broken.wav", 700), junk("silent.mp3", 2_500_000)
    trouble = [(short, "Broken/00.wav")] + [(broken, f"Broken/{i:02} with a name that is too long for its row.wav") for i in range(1, 41)] + [(junk("late.mp3", 1_500_000, mp3.read_bytes()), "Late/Late.mp3")]
    trouble += [(broken, "Mixed/1.wav"), (broken, "Mixed/2.wav"), (long, "Mixed/3.wav"), (short, "Short/1.wav"), (silent, "Short/2.mp3"), (silent, "Short/3.mp3"), (silent, "Short/4.mp3")]
    for img, sector, files in (D / "card.img", 512, card), (D / "trouble.img", 512, trouble), (D / "own.img", 1024, [(long, "Grove/One.wav"), (cover(4), "Grove/cover.bmp")]):
        sh("truncate", "-s", "100M", img)
        sh("mkfs.fat", "-F", "32", "-S", sector, "-s", "1", img)
        sh("mmd", "-i", img, "::Music", *sorted({"::Music/" + p.split("/")[0] for _, p in files}))
        for src, dst in files:
            sh("mcopy", "-i", img, src, "::Music/" + dst)


def run(steps, card="card", **env):
    """what the simulator printed, and the pictures it took, by their names; a variable that is None is not set"""
    d = D / str(next(number))
    d.mkdir()
    if card:
        sh("cp", "--sparse=always", D / f"{card}.img", d / "card.img")
    p = subprocess.run([SIM, d / "card.img" if card else "none", "wait:3500," + re.sub(r"(shot|film):(\w+)", lambda m: f"{m[1]}:{d}/{m[2]}" + ".ppm" * (m[1] == "shot"), steps)],
                       capture_output=True, text=True, env={k: v for k, v in {**ENV, **env}.items() if v is not None})
    assert not p.returncode, (p.stdout + p.stderr)[-400:]
    pics = {f.stem: f.read_bytes()[-128 * 160 * 3:] for f in d.glob("*.ppm")}
    sh("rm", "-rf", d)
    return p.stdout, pics


def film(before, key):
    """what the display holds every 2 ms after a key"""
    pics = run(f"{before}film:f:2:150,{key},wait:400", REDRAW=None, SIGNS="1", **FAST)[1]
    return [pics[k] for k in sorted(pics)]


NEXT, DOWN, UP, BACK, OPEN = "next,wait:120,", "down,wait:300,", "m,wait:300,", "back,wait:300,", "play,wait:300,"
TILES = re.findall(r'&i_\w+, "([\w ]+)" }', re.search(r"struct tile group_tile\[\w+\] = .*?;", MAIN, re.S)[0])  # of Settings; what has no sign there is no tile
SETTINGS, MORE = NEXT * 5 + OPEN + "expect:screen=6,", NEXT * 3 + OPEN + "expect:screen=11,"
FOLDERS = "play,wait:3500,expect:screen=1,expect:nent=7,"  # with time for the pictures
SONGS = FOLDERS + NEXT * 5 + "play,wait:900,expect:nent=30,"

SAME_SCREEN = {  # where a key is pressed, and which
    "Home, next": ("", "next"), "Home, previous": (NEXT * 4, "prev"), "Home, down": ("", "down"), "Home, up": (NEXT * 4, "m"), "Home, around": ("", "prev"),
    "Settings, next": (SETTINGS, "next"), "Settings, down": (SETTINGS, "down"), "Settings, around": (SETTINGS, "m"), "More, next": (MORE, "next"),
    "list, down": (SETTINGS + OPEN, "down"), "list, around": (SETTINGS + OPEN, "m"), "folders, next": (FOLDERS, "next"), "folders, down": (FOLDERS, "down"), "songs, down": (SONGS, "down"),
}
OTHER_SCREEN = {
    "open Settings": (NEXT * 5, "play"), "leave Settings": (SETTINGS, "back"), "open a list": (SETTINGS, "play"), "leave a list": (SETTINGS + OPEN + DOWN, "back"),
    "open More": (NEXT * 3, "play"), "leave More": (MORE, "back"), "open Style": (SETTINGS + DOWN * ROW["style"], "play"), "open a folder": (FOLDERS + NEXT * 5, "play"), "leave Music": (FOLDERS, "back"),
    "Style, down": (SETTINGS + DOWN * ROW["style"] + OPEN, "down"), "Style, around": (SETTINGS + DOWN * ROW["style"] + OPEN, "m"), "songs, around": (SONGS, "m"), "songs, one further": (SONGS + DOWN * 5, "down"),
}
READING = {"open Music": ("", "play"), "leave a folder": (SONGS, "back"), "play a song": (SONGS, "play")}


def colours(n):
    """those of a theme, by their names in ui.h"""
    field = re.sub(r"/\*.*?\*/|uint16_t|const char \*name;|[,;\n]", " ", re.search(r"struct theme \{(.*?)\};", (SRC / "ui.h").read_text(), re.S)[1]).split()
    themes = re.findall(r'\{ "(\w+)", (RGB.*?) \}', (SRC / "ui.c").read_text())
    assert len(themes) == 9 and field[0] == "bg", (themes, field)
    return dict(zip(field, [[int(v, 16) for v in m] for m in re.findall(r"RGB\((\w+), (\w+), (\w+)\)", themes[n][1])]))


def tones(n):
    """the colours of the light in a theme: a bar is brighter above than below, and the ring on Home and on tiles is as bright as it gets (g_lit())"""
    def mix(a, b, k):
        return [x * (16 - k) + y * k >> 4 for x, y in zip(a, b)]
    c = [v >> s for v, s in zip(colours(n)["sel"], (3, 2, 3))]
    bar = [mix(mix(c, (31, 63, 31), 5), mix(c, (0, 0, 0), 1), k) for k in range(17)]
    return {bytes((r * 255 // 31, g * 255 // 63, b * 255 // 31)) for r, g, b in [c, *bar]}


def lit(p):
    """how many pixels of the light are there"""
    return sum(p[i:i + 3] in TONES for i in range(0, len(p), 3))


def in_the_dark(p, light):
    """the rows below the title line in which there is neither the highlight nor its shine, 6 pixels around it"""
    bar = [y for y in range(160) if sum(p[i:i + 3] in light for i in range(y * 384, y * 384 + 384, 3)) > 40]
    return [y for y in range(19, 160) if not any(abs(y - b) <= 6 for b in bar)]


def key(name):
    """it shows within 6 ms, and 110 ms later all is at rest"""
    pics = film(*{**SAME_SCREEN, **OTHER_SCREEN, **READING}[name])
    first = next((2 * i for i, p in enumerate(pics) if p != pics[0]), 999)
    assert first <= 6, f"nothing to see for {first} ms"
    if name in READING:
        return
    last = next(2 * i for i in range(len(pics)) if all(p == pics[-1] for p in pics[i:]))
    assert last <= 110, f"it moves for {last} ms"
    if name in SAME_SCREEN:
        size = [lit(p) for p in pics]  # its old place and the new one are drawn in one piece, from above to below: less of it is there meanwhile
        rest = min(size[0], size[-1])
        less = 2 * max(len(x) for x in "".join("-" if n < .55 * rest else " " for n in size).split(" "))
        assert min(size) > .15 * rest and less <= 8, f"no highlight after {2 * size.index(min(size))} ms: {min(size)} pixels of it, {rest} at rest; less than half of it for {less} ms"


WAYS = {
    "Home": ("", NEXT * 4, "prev,wait:120," * 4), "Home, around": ("", "prev,", "next,"), "Settings": (SETTINGS, "next,down,next,", "prev,m,prev,"), "a list": (SETTINGS + OPEN, DOWN * 2, UP * 2),
    "a list and out": (SETTINGS + "next,", OPEN + DOWN, "back,"), "More": (MORE, "next,down,", "m,prev,"), "folders": (FOLDERS, "next,", "prev,"), "more folders": (FOLDERS, DOWN * 2, UP * 2),
    "songs": (SONGS, DOWN * 7, UP * 7), "Music": ("", "play,wait:3000,", "back,"), "a folder": (FOLDERS + "next,", "play,wait:900,", "back,"),
}


def there_and_back(name):
    """after some way and back the screen is the same, to the pixel"""
    before, there, back = WAYS[name]
    _, pics = run(f"{before}wait:900,shot:a,{there}wait:900,shot:b,{back}wait:1500,shot:c", **FAST)
    a, c = pics["a"], pics["c"]
    assert a != pics["b"], "nothing has changed"
    bad = [i // 3 for i in range(0, len(a), 3) if a[i:i + 3] != c[i:i + 3]]
    assert not bad, f"{len(bad)} pixels differ, from {bad[0] % 128},{bad[0] // 128} on"


def tiles(name):
    """every key on every tile, by a walk at random; Previous on the first tile leads out, and so does Back"""
    before, n, out = {"Settings": (SETTINGS, len(TILES), 5), "More": (MORE, len(ENTRY) + 1, 3), "folders": (FOLDERS, 7, 0)}[name]
    out = f"wait:200,expect:screen=0,expect:sel={out}"
    rows = [[*range(i, min(i + 2, n))] for i in range(0, n, 2)] + [[n + n % 2]] * (name == "folders")  # below the folders there is a bar
    if name == "More":  # the first one has its row for itself
        rows[0] = [0]
    rnd, sel, steps, order = random.Random(SEED), 0, before, sum(rows, [])
    for _ in range(30 * n):
        k = rnd.choice(["next", "prev", "down", "m"])
        if k == "prev" and not sel:
            steps += f"prev,{out},play,wait:300,expect:sel=0,"
            continue
        d, row = 1 if k in ("next", "down") else -1, next(i for i, r in enumerate(rows) if sel in r)
        if k in ("next", "prev"):
            sel = order[(order.index(sel) + d) % len(order)]
        else:
            to = rows[(row + d) % len(rows)]
            sel = to[min(rows[row].index(sel), len(to) - 1)]
        steps += f"{k},expect:sel={sel},"
    run(steps + "back," + out)


def lists_of_settings():
    """each has the name of its tile as its title; Back leads to the tile, and then to Home"""
    steps = SETTINGS
    for i, name in enumerate(TILES):
        steps += f"expect:sel={i},expect:text={name}$,{OPEN}expect:text={name}$,expect:sel=0,{BACK}expect:screen=6,expect:sel={i},next,wait:300,"
    run(steps + f"expect:sel=0,{BACK}expect:screen=0,expect:sel=5")


def out_of_programs():
    """whatever is opened in More, Back leads to its tile"""
    steps = MORE
    for i in SEL.values():
        steps += f"expect:sel={i},play,wait:300,forget,wait:1700,expect:notext=More$,back,wait:900,expect:screen=11,expect:sel={i},next,wait:300,"
    run(steps + f"expect:sel=0,{BACK}expect:screen=0,expect:sel=3")


def quick_keys(draw):
    """keys that come while the highlight still moves: none is lost"""
    row = "".join(f"{k},expect:sel={sel}," for k, sel in (("down", 1), ("down", 2), ("m", 1), ("down", 2), ("down", 3), ("m", 2), ("m", 1), ("m", 0)))
    tile = "".join(f"{k},expect:sel={sel}," for k, sel in (("next", 1), ("down", 3), ("next", 4), ("m", 2), ("prev", 1), ("prev", 0)))
    run(SETTINGS + tile * 6 + OPEN + row * 6 + f"wait:300,{BACK}{BACK}expect:screen=0", DRAW=str(draw))


PLAYING = "play,wait:2000,expect:screen=100," + BACK * 3
SOUND = {  # how it starts, the tile of Home where that ends, what is still true at the end
    "WAV": (FOLDERS + "play,wait:900," + PLAYING, 0, "expect:speaker", {}), "MP3": (FOLDERS + NEXT * 3 + "play,wait:900," + PLAYING, 0, "expect:speaker", {}),
    "FLAC": (FOLDERS + NEXT * 4 + "play,wait:900," + PLAYING, 0, "expect:speaker", {}), "radio": ("ladder:700," + NEXT * 4 + "play,wait:16000,expect:air=3," + BACK, 2, "expect:air=3,expect:wired", {}),
    "Bluetooth": (NEXT + "play,wait:4500,expect:bt=5," + BACK + "prev,wait:200," + FOLDERS + NEXT * 4 + "play,wait:900," + PLAYING, 0, "expect:headphones", {"BTPAIRED": "1"}),
}


def sound(name):
    """all menus while something plays, on a display that is slow to draw: it goes on without a gap"""
    before, sel, after, env = SOUND[name]
    walk = "next,down,m,down,next,m,wait:300," * 3
    run(f"{before}expect:screen=0,expect:sel={sel}," + NEXT * (3 - sel) + OPEN + "expect:screen=11," + walk + BACK + NEXT * 2 + OPEN + "expect:screen=6," + walk
        + (OPEN + "down,down,m,wait:200," + BACK + "next,") * 6 + f"wait:300,{BACK}expect:screen=0,{after},gaps:0", **env)


IN_THE_MIDDLE = {"menu": "down,power,wait:200,down,back,wait:300,", "lock": "down,power,wait:200,down,play,wait:100,expect:text=Hold \ue001 to unlock$,down,next,power,wait:200,expect:text=Unlocked,down,",
                 "dark": "down,wait:34000,expect:dark,down,next,", "card out": "down,cardout,down,wait:2500,next,cardin,down,wait:2500,", "volume": "down,volup,voldn,down,volup,wait:1500,"}


def in_the_middle(name):
    """something else while the highlight moves, on every kind of screen; what is on show is compared with a full redraw"""
    for before in ("", SETTINGS, SETTINGS + OPEN, MORE, FOLDERS, SONGS):
        run(before + IN_THE_MIDDLE[name] + "next,wait:600", **FAST)


ENDS = {"off at once": "power,wait:900,play,wait:3000", "off a little later": "wait:20,power,wait:900,play,wait:3000", "no more power": "wait:250"}


def saved(end, card):
    """a changed setting is kept, however soon after Back the player is switched off, or the battery is empty"""
    kept = D / f"kept {end} {card}"
    way = SETTINGS + DOWN * ROW["repeat"]
    out, _ = run(way + f"expect:notext=All$,{OPEN}expect:text=All$,back,{ENDS[end]}", card, KEPT=str(kept))
    assert ("POWER OFF" in out) == ("off" in end), out[-300:]
    run(way + "expect:text=All$", "", KEPT=str(kept))


def broken_songs():
    """one after another is tried: the list stays whole meanwhile, and says what is the matter"""
    _, pics = run("play,wait:900,play,wait:900,expect:nent=41,down,wait:300,film:f:4:350,play,wait:9000,expect:screen=1,expect:sel=1,expect:text=Can't play file", "trouble", BUILTIN=None, SIGNS="1", **FAST)
    pics = [pics[k] for k in sorted(pics)]
    size = [lit(p) for p in pics]
    assert min(size) > .55 * size[0], f"no highlight after {4 * size.index(min(size))} ms"
    line = [[p[y * 384:][:384] for y in range(160)] for p in pics]
    same = in_the_dark(pics[0], TONES)
    assert len(same) > 100, same
    for i, rows in enumerate(line):  # but for the title line and the highlight
        assert all(rows[y] == line[0][y] for y in same), f"something else is in the list after {4 * i} ms"


OPEN_LATE = "play,wait:900," + NEXT + "play,wait:900,expect:nent=1,"
HARD_TO_PLAY = {  # what is pressed, and what is on show in the end
    "good after two broken ones": ("play,wait:900," + NEXT * 2 + "play,wait:900,expect:nent=3,play,wait:900,expect:screen=100,expect:speaker"),
    "late": OPEN_LATE + "play,wait:2000,expect:screen=100,expect:speaker", "late, left": OPEN_LATE + "play,back,expect:nent=4,next,wait:2000,expect:screen=1,expect:sel=2,expect:speaker",
    "late, louder": OPEN_LATE + "play,volup,volup,wait:2000,expect:screen=100,expect:speaker", "late, menu": OPEN_LATE + "play,power,wait:300,back,wait:2500,expect:screen=100,expect:speaker",
    "late, twice": OPEN_LATE + "play,play,wait:60,expect:screen=100,wait:2000,expect:screen=100,expect:speaker",
    "broken ones follow, list": "play,wait:900,play,wait:900,play,wait:400,expect:screen=100,back,expect:screen=1,wait:9000,expect:screen=1,expect:nent=41",
    "silent ones follow, list": "play,wait:900," + NEXT * 3 + "play,wait:900,expect:nent=4,play,wait:400,expect:screen=100,back,expect:screen=1,wait:9000,expect:screen=1,expect:nent=4",
    "silent ones follow": "play,wait:900," + NEXT * 3 + "play,wait:900,expect:nent=4,play,wait:9000,expect:screen=1,expect:nent=4",
}


def hard_to_play(name):
    """the song's screen opens with its sound, unless one has moved on; what is on show belongs to the song that plays, or to none"""
    run(HARD_TO_PLAY[name], "trouble", BUILTIN=None, **FAST)


def at_rest(name):
    """nothing is drawn where nothing changes"""
    blits = [re.search(r"(\d+) blits", run({"Home": "", "Settings": SETTINGS, "More": MORE, "folders": FOLDERS, "songs": SONGS}[name] + f"down,m,wait:{ms}", REDRAW=None)[0])[1] for ms in (3000, 9000)]
    assert blits[0] == blits[1], f"{blits} pieces drawn after 3 and 9 seconds"


def light(c):
    r, g, b = [x / 255 / 12.92 if x <= 10 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * r + .7152 * g + .0722 * b


def readable():
    """how clearly texts and signs stand out from what they are drawn on, in each theme (contrast as in WCAG)"""
    pages = int(re.search(r"i == page \? T->accent : g_mix\(T->bg2, T->dim, (\d+)\)", (SRC / "clockapp.c").read_text())[1])
    for name in range(9):
        n, c = name, colours(name)
        c["low"] = [v * 15 / 16 for v in c["sel"]]  # the lower end of the light (g_lit())
        c["glass"], c["above"] = ([a + (b - a) * k for a, b in zip(c["bg2"], c["sel"])] for k in (.42, .5))  # on Home and on tiles: where words are, and signs
        c["red"], c["white"] = c["accent"] if c["rec"][1] & 128 else c["rec"], [255] * 3  # ui_rec()
        c["page"] = [(a * (16 - pages) + b * pages) / 16 for a, b in zip(c["bg2"], c["dim"])]  # the sign of another page in the clock
        raw, c = c, {k: light(v) for k, v in c.items()}
        c["calm"] = max(light([v * 255 / m for v, m in zip(p, (31, 63, 31))]) for p in {calm(n, x, y) for y in range(160) for x in range(128)})
        most = int(re.search(r"\(k > (\d+) \? \1 : k\) >> 5\)", (SRC / "style.c").read_text())[1]) / 32  # the brightest dot of the waves under the lists of programs
        c["waves"] = max(light([a + (b - a) * most for a, b in zip(ground, raw["accent"])]) for ground in (raw["bg"], raw["bg2"]))
        for fore, back, least in (("text", "bg", 10), ("text", "bg2", 10), ("text", "surface", 7), ("dim", "bg", 4.5), ("dim", "bg2", 4.5), ("dim", "surface", 4.5),
                                  ("text", "calm", 10), ("dim", "calm", 4.5), ("text", "waves", 10), ("dim", "waves", 4.5), ("rec", "waves", 3), ("sel_text", "sel", 4.5), ("sel_text", "low", 4.5),
                                  ("sel_text", "accent", 4.5), ("text", "glass", 4.5), ("text", "above", 4), ("accent", "bg", 3), ("accent", "bg2", 3), ("accent", "surface", 3),
                                  ("rec", "bg", 4.5), ("rec", "bg2", 4.5), ("rec", "calm", 3),
                                  ("red", "bg", 4.5), ("red", "bg2", 4.5), ("white", "red", 3), ("page", "bg2", 3)):
            a, b = sorted((c[fore], c[back]))
            assert (b + .05) / (a + .05) >= least, f"{name}: {fore} on {back} {(b + .05) / (a + .05):.2f}"


def calm(n, x, y):
    """the picture that lies under all lists: the wallpaper in the colours of this theme, but darker ones (struct wall in style.c)"""
    b = WALL[8 + 9 * 32 + 16 + y * 64 + x // 2]
    i = b >> 4 if x & 1 else b & 15
    c, = struct.unpack_from("<H", WALL, 8 + 32 * n + 2 * max(i - 1, 0) if i < 5 else 8 + 9 * 32 + 16 + 64 * 160 + 22 * n + 2 * (i - 5))
    return c >> 11, c >> 5 & 63, c & 31


def theme(n):
    """all screens in this theme: what is drawn bit by bit is compared with a full redraw, and lists keep off the edges"""
    steps, lists = f"{SETTINGS}{DOWN * ROW['style']}{OPEN}{DOWN * n}expect:sel={n},{OPEN}{BACK}{BACK}", ["songs", "song"]
    for i in range(len(TILES)):  # from the tile of Style on
        steps += f"{OPEN}shot:list{i}," + "down,wait:120," * 5 + BACK + "next,wait:200,"
        lists.append(f"list{i}")
    steps += BACK + NEXT * 2 + "play,wait:3000,next,down,wait:900,play,wait:600,shot:songs,play,wait:1500,expect:screen=100,m,wait:400,expect:screen=8,shot:song," + BACK * 4
    steps += "expect:screen=0,next,play,wait:400,expect:screen=2,m,wait:300," + BACK + NEXT * 7 + "power,wait:400,down,wait:300,back,wait:400"
    _, pics = run(steps, **FAST)
    for name in lists:
        rows = in_the_dark(pics[name], tones(n))
        assert len(rows) > 90, (name, rows)
        for x, y in ((x, y) for y in rows for x in (1, 125)):
            r, g, b = pics[name][(y * 128 + x) * 3:][:3]
            assert (r >> 3, g >> 2, b >> 3) == calm(n, x, y), f"{name}: something at the edge in row {y}"


def alarm():
    """its time is a row, too: chosen, it lies in the light, and the figures are as bright as words, also am and pm; otherwise there is no light around it"""
    half = "play,wait:400,next,wait:120,next,wait:120,down,wait:300,play,wait:300,play,wait:600,"  # am and pm instead of 24 hours
    _, pics = run(MORE + NEXT * ENTRY["clock"] + "play,wait:900," + half + BACK + NEXT + "play,wait:900,expect:text=7:00$,expect:text=am$,next,wait:600,expect:text=Fade in$,shot:time,down,wait:300,shot:row", CLOCK="2026-12-29 22:08:24" + chip("2026-12-30 07:00"))
    row, time = ([p[(y * 128 + x) * 3:][:3] for y in range(20, 61) for x in range(3, 125)] for p in (pics["row"], pics["time"]))
    am = [c for i, c in enumerate(time) if 87 <= i % 122 < 107 and 15 <= i // 122 < 33]
    assert not any(c in TONES for c in row), "light around the time, though a row below is chosen"
    assert sum(c in TONES for c in time) > 250, "no light"
    assert sum(light(c) > .75 for c in time) > 400 and sum(light(c) > .75 for c in am) > 20, "weak figures"


def small_signs():
    """a box with square corners has its whole color: the bars of the stations, each two pixels wide, and the note in front of a song in Files"""
    sh("truncate", "-s", "100M", D / "signs.img")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "signs.img")
    sh("mmd", "-i", D / "signs.img", "::Music")
    (D / "Radio.txt").write_bytes(b"Radio stations (America). * = favorite\r\n88.3 +++ WAVE 88\r\n90.2 ++ HARBOR\r\n93.7 ++++ LANTERN\r\n96.8 + TIDE\r\n")
    for there in "Radio.txt", "Music/One.wav", "Music/Two.wav":
        sh("mcopy", "-i", D / "signs.img", D / (there if there == "Radio.txt" else "short.wav"), f"::{there}")
    stations = NEXT * 4 + "ladder:700,play,wait:4500,expect:screen=10,down,wait:400,expect:text=LANTERN$,down,wait:400,shot:stations"
    files = MORE + NEXT * ENTRY["files"] + "play,wait:900," + OPEN * 2 + "expect:text=Two.wav$,wait:400,shot:files"
    accent = light(colours(0)["accent"])
    for name, steps, top, whole in ("stations", stations, 66, 64), ("files", files, 43, 40):  # below the row that is chosen
        pic = run(steps, "signs", BUILTIN=None, **FAST)[1][name]
        dots = [light(pic[(y * 128 + x) * 3:][:3]) / accent for y in range(top, 110 if name == "stations" else 62) for x in range(8, 24)]
        bright, half = sum(k > .6 for k in dots), sum(.12 < k < .4 for k in dots)
        assert bright >= whole and half <= bright // 4, f"{name}: {bright} pixels as bright as their color, and {half} half as bright"


def shelf():
    """from one book to the next: its solid dawns, and does not flash up with the name before that"""
    sh("truncate", "-s", "100M", D / "books.img")
    sh("mkfs.fat", "-F", "32", "-s", "1", D / "books.img")
    sh("mmd", "-i", D / "books.img", "::Books")
    for n in "AB":
        (D / f"{n}.txt").write_text(f"The book {n}\n\n" + "A few words of it. " * 90)
        sh("mcopy", "-i", D / "books.img", D / f"{n}.txt", "::Books")
    _, pics = run(MORE + NEXT * ENTRY["books"] + "play,wait:4500,film:f:2:150,down,wait:900,shot:end", "books", REDRAW=None, **FAST)
    bright = {k: max(max(p[y * 384:y * 384 + 360]) for y in range(30, 100)) for k, p in pics.items()}  # without the bar at the edge
    film = [k for k in sorted(pics) if k != "end"]
    named = next(k for k in film if pics[k][112 * 384:] != pics[film[0]][112 * 384:])
    assert bright[film[0]] > 200 and bright["end"] > 200, f"no solids: {bright[film[0]]}, {bright['end']}"
    assert bright[named] < 60, f"{bright[named]} of 255 with the name, {2 * film.index(named)} ms after the key"


def keys_at_random(seed):
    """at the speed of the player, with both storages, pictures and things that happen beside"""
    out, _ = run("rand:260,wait:3000,expect:light", SEED=str(seed), EVENTS="1", BTPAIRED=str(seed % 3), KEPT=str(D / f"random{seed}"), **FAST)
    assert re.match(r"done:|POWER OFF|REBOOT|USB", out.splitlines()[-1]), out[-300:]


tests = [(key, k) for k in {**SAME_SCREEN, **OTHER_SCREEN, **READING}] + [(there_and_back, k) for k in WAYS] + [(tiles, k) for k in ("Settings", "More", "folders")]
tests += [(lists_of_settings,), (out_of_programs,), (quick_keys, 1500), (quick_keys, 9000)] + [(sound, k) for k in SOUND] + [(in_the_middle, k) for k in IN_THE_MIDDLE] + [(broken_songs,)]
tests += [(hard_to_play, k) for k in HARD_TO_PLAY] + [(saved, end, card) for end in ENDS for card in ("card", "")] + [(at_rest, k) for k in ("Home", "Settings", "More", "folders", "songs")]
tests += [(readable,), (alarm,), (small_signs,), (shelf,)] + [(theme, n) for n in range(9)] + [(keys_at_random, SEED * 100 + n) for n in range(12)]
bad = 0


def one(t):
    try:
        t[0](*t[1:])
    except Exception as e:  # noqa: BLE001
        return t, f"{type(e).__name__} {str(e)[-420:]}"
    return t, ""


storages()
TONES = tones(0)
with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as ex:
    for t, e in ex.map(one, [t for t in tests if len(sys.argv) < 2 or t[0].__name__ in sys.argv[1:]]):
        bad += bool(e)
        print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e, flush=True)
sys.exit(bad > 0)
