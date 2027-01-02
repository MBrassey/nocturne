#!/usr/bin/env python3
"""The colours: the startup picture has the chosen ones, here as in the player's boot area. Style shows each at once, on the whole display and
with the picture behind it; Play keeps it, Back returns to the one before, and so does whatever comes in between. The listener's own ones get
their picture, too. themes_test.py: ONLY=words, JOBS=N, SEED=N"""
import random
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(1, str(ROOT / "tools"))
from PIL import Image  # noqa: E402
import bootlogo  # noqa: E402
import kept as keep  # noqa: E402
from cards import D, SEED, card, every, hard, run, song  # noqa: E402
from rows import ENTRY, ROW  # noqa: E402
from wakes import chip  # noqa: E402

THEMES = {n: [int("".join(c), 16) for c in re.findall(r"RGB\(0x(\w+), 0x(\w+), 0x(\w+)\)", row)] for n, row in re.findall(r'\{ "(\w+)", (RGB.*?) \}', (ROOT / "os/src/ui.c").read_text())}
NAMES = list(THEMES)
ART = (ROOT / "os/art/wallpaper.art").read_bytes()
FAST = {"DRAW": 1500, "REDRAW": 1}  # what a strip of the display takes on the player
START, NEXT, DOWN, BACK, OPEN = "wait:3500,", "next,wait:120,", "down,wait:120,", "back,wait:300,", "play,wait:300,"
SETTINGS = NEXT * 5 + OPEN + "expect:screen=6,"
STYLE = SETTINGS + DOWN * ROW["style"] + "shot:{before}," + OPEN + "expect:screen=5,"
OUT = BACK * 3 + "expect:screen=0,"  # from Style to Home
OFF = "power,wait:900,play,wait:3000"
OWN = {"/Style/theme.txt": b"title = Mine\nbackground = #102030\nbackground2 = #001000\naccent = #ff8800\ntext = #ffffff\n"}
LIGHT = {"/Style/theme.txt": b"background = #f6f2ea\ntext = #1f1b16\ndim = #6a6052\npanel = #e6dece\naccent = #b8430a\naccent text = #fff8ee\n"}
SONGS = {"/Music/A/1.mp3": song, "/Music/B/2.mp3": song}


def places(name, files=None):
    """a card, and where its registers and pictures go"""
    d = D / name
    d.mkdir()
    return card(d / "card.img", {p: b(1) if callable(b) else b for p, b in {**SONGS, **(files or {})}.items()}), d


def show(img, d, steps, **env):
    """runs the simulator; {x} in the steps is a picture's place. Returns what it said and the pictures, as RGB565"""
    out = run(img, re.sub(r"\{(\w+)\}", rf"{d}/\1.ppm", steps), **{**FAST, "KEPT": d / "kept", **env})
    pics = {}
    for f in d.glob("*.ppm"):
        b = f.read_bytes()[-128 * 160 * 3:]
        pics[f.stem] = [b[i] >> 3 << 11 | b[i + 1] >> 2 << 5 | b[i + 2] >> 3 for i in range(0, len(b), 3)]
        f.unlink()
    return out, pics


def registers(d):
    return keep.unpack(struct.unpack("<4I", (d / "kept").read_bytes()))[1]["look"] // keep.LEVELS


def mixed(a, b, k):
    """g_mix() of gfx.c"""
    return sum(((a >> s & m) * (16 - k) + (b >> s & m) * k >> 4) << s for s, m in ((11, 31), (5, 63), (0, 31)))


def colours(files, calm=0):
    """the 16 of the wallpaper for a theme.txt; calm: where words lie on it"""
    c = {k.strip(): int(v, 16) for k, v in re.findall(r"([\w ]+)= #(\w{6})", files["/Style/theme.txt"].decode())}
    back, accent = (v >> 19 << 11 | (v >> 10 & 63) << 5 | v >> 3 & 31 for v in (c.get("background2", c["background"]), c["accent"]))
    return [mixed(back, accent, k + 1 >> 1 if calm else k) for k in ART[8 + 288:][:16]]


def is_wall(pic, palette, what):
    """there is nothing but the wallpaper in the middle of the first lines, in the last ones (on Home left of the chosen sign), and in Style
    beside the rows, but for the light in which the chosen one lies, and its shine"""
    def wall(x, y):
        b = ART[8 + 288 + 16 + y * 64 + x // 2]
        return palette[b >> 4 if x & 1 else b & 15]
    style = "Style" in what
    light = [y for y in range(160) if style and sum(pic[y * 128 + x] != wall(x, y) for x in range(3, 125)) > 110]
    assert 21 <= len(light) <= 33 if style else not light, f"{what}: the light is in the rows {light}"
    edges = [(y, (0, 1, 2, 125)) for y in range(20, 158)] if style else []
    for y, xs in [(0, range(70, 100)), (1, range(70, 100)), (158, range(126 if style else 50)), (159, range(126 if style else 50)), *edges]:
        for x in xs:
            assert pic[y * 128 + x] == wall(x, y) or any(abs(y - k) < 7 for k in light), f"{what}: not its wallpaper at {x},{y}"


def palette(n):
    return struct.unpack_from("<16H", ART, 8 + 32 * n)


def calm(n):
    """the same picture where words lie on it: the first five numbers have the colour of the one before, all others have others"""
    return palette(n)[:1] + palette(n)[:4] + struct.unpack_from("<11H", ART, 8 + 288 + 16 + 64 * 160 + 22 * n)


LOOK = {"vol": 12, "jack_guard": 1, "alone": 1}
FIRST = {  # what the registers hold, and the theme of the startup picture
    **{name: (keep.pack({**LOOK, "look": i * keep.LEVELS + 7}), i) for i, name in enumerate(NAMES)}, "the listener's own": (keep.pack({**LOOK, "look": 9 * keep.LEVELS + 7}), 0),
    "nothing": ([0] * 4, 0), "nonsense": ([0xdeadbeef, 0x12345678, 0xaaaaaaaa, 0x55555555], 0), "of version 7": (keep.pack({**LOOK, "theme": 4, "backlight": 8}, 7), 0),
}


def first(name):
    """the display shows the startup picture in the chosen colours from the first moment, pixel by pixel the one of the boot area, and then Home in the same ones"""
    img, d = places("first")
    words, theme = FIRST[name]
    (d / "kept").write_bytes(struct.pack("<4I", *words))
    out, p = show(img, d, "wait:300,shot:{early},wait:1700,shot:{home},wait:200")
    assert p["early"] == list(struct.unpack(">20480H", bootlogo.picture(theme))), name
    is_wall(p["home"], palette(theme), f"Home after {name}")


def same_files():
    """the system has the boot area's picture, in all colours"""
    pic, art, pal = (bootlogo.startup(), *((ROOT / "os/art" / f).read_bytes() for f in ("boot.art", "boot.pal")))
    each = len(pal) // 12  # three themes are in the picture itself, which ends with a full word; six are in the other file
    numbers, colours = art[8:8 + 20480], art[8 + 20480:][:6 * each] + pal
    for n in range(9):
        ours, theirs = struct.unpack_from(f"<{each}H", colours, 2 * each * n), struct.unpack_from("<256H", pic, 512 + 512 * n)
        assert [ours[i] for i in numbers] == [theirs[i] for i in pic[512 * 10:512 * 50]], n
    assert not any(pic[8:512]) and not any(pic[512 * 50:])
    assert (ROOT / "os/parts/light.bin").read_bytes().count(pal) == 1, "the system has other colours: make -C os"
    h = 2166136261
    for w in struct.unpack("<6272I", pic[512:512 * 50]):
        h = (h ^ w) * 16777619 & 0xffffffff
    assert struct.unpack_from("<4sI", pic) == (b"ART2", h)
    for n, (name, colours) in enumerate(THEMES.items()):  # the numbers with a fixed meaning, for words over the picture (startup.h)
        c = struct.unpack_from("<256H", pic, 512 + 512 * n)
        for number, want in (0, 0), (252, colours[1]), (253, colours[3]), (254, colours[4]), (255, colours[2]):  # ui.c: surface, dim, accent, text
            assert all(abs((c[number] >> s & m) - (want >> t & 255) * m / 255) < 1 for s, m, t in ((11, 31, 16), (5, 63, 8), (0, 31, 0))), (name, number)


def each(n):
    """a theme is on the whole display as soon as its row is chosen; Back gives the one before, Play keeps it, also over a new start"""
    img, d = places(f"each{n}")
    start = (n + 4) % 9  # another one to begin with
    (d / "kept").write_bytes(struct.pack("<4I", *keep.pack({"look": start * keep.LEVELS + 7, "vol": 12, "jack_guard": 1, "alone": 1})))
    way = (n - start) % 9
    _, p = show(img, d, START + STYLE + DOWN * (way - 1) + "down,wait:25,shot:{moving},wait:200,shot:{at}," + f"expect:sel={n},expect:text={NAMES[n]}," + BACK + "shot:{after}," + BACK * 2 + "wait:200,shot:{home}," + OFF)
    is_wall(p["at"], palette(n), "Style")
    is_wall(p["moving"], palette(n), "Style, 25 ms after the button")
    assert p["before"] == p["after"], "Back leaves something behind"
    is_wall(p["home"], palette(start), "Home after Back")
    assert registers(d) == start, registers(d)
    _, p = show(img, d, START + STYLE + DOWN * way + OPEN + "shot:{kept}," + OUT + "wait:200,shot:{home}," + OPEN * 2 + "wait:200,shot:{list}," + OFF)
    is_wall(p["kept"], palette(n), "Style after Play")
    is_wall(p["home"], palette(n), "Home after Play")
    is_wall(p["list"], calm(n), "a list")
    assert registers(d) == n, registers(d)
    _, p = show(img, d, START + "shot:{home}," + STYLE + f"expect:sel={n}")
    is_wall(p["home"], palette(n), "Home after a new start")


def music(kind):
    """a song that takes most of the time plays on without a gap, however quickly one goes through the list, on a display that is slow to draw"""
    walk = "down,wait:40," * 20 + "m,wait:90," * 13 + "down,down,down,m,m,wait:300," * 4
    for env in {"DRAW": 9000}, {"DRAW": 1500, "REDRAW": ""}:
        img, d = places(f"music{env['DRAW']}", {"/Music/A/0." + kind: hard(kind)})
        show(img, d, START + OPEN * 3 + "wait:1500,expect:screen=100," + BACK * 3 + "expect:screen=0," + STYLE.replace("shot:{before},", "") + walk + "expect:playing=1," + BACK * 3 + "expect:screen=0,wait:900,gaps:0", **env)


BETWEEN = {  # while Style shows another colour than the one that was chosen: what happens, and what leads back to Home
    "power menu": ("power,wait:900,expect:text=Power off,back,wait:300,expect:screen=5,", BACK * 3),
    "switched off": ("", ""),
    "lock": ("power,wait:300,down,wait:100,play,wait:300,down,wait:300,power,wait:300,", BACK * 3),
    "dark": ("wait:34000,expect:dark,voldn,wait:300,expect:light,expect:screen=5,", BACK * 3),
    "volume": ("volup,wait:200,volup,wait:2500,", BACK * 3),
    "alarm": ("clock:2026-12-29 06:59:58" + chip("2026-12-29 07:00") + ",wait:4000,expect:rings=1,expect:screen=12,ladder:560,wait:2600,ladder:837,wait:3000,expect:rings=0,", "back,wait:900," * 3),
    "headphones": ("btkey:46,wait:300,expect:quiet,expect:screen=5,btkey:44,wait:500,expect:headphones,btdrop,wait:900,expect:quiet,expect:screen=5,wait:6000,expect:bt=5,", BACK * 3),
    "card out and in": ("cardout,wait:3500,expect:screen=5,cardin,wait:3500,expect:screen=5,", BACK * 3),
}
CONNECTED = "next,play,wait:4500,expect:bt=5,back,wait:300,prev,wait:120," + OPEN * 3 + "wait:900,expect:headphones," + BACK * 3 + "expect:screen=0,"


def between(what):
    """nothing that happens meanwhile keeps a colour that was only looked at, or leaves one behind"""
    happens, home = BETWEEN[what]
    for row in 3, 9:  # Pink; and the listener's own
        img, d = places(f"between{row}", OWN)
        (d / "kept").write_bytes(struct.pack("<4I", *keep.pack({"look": 7 * keep.LEVELS + 7, "vol": 12, "jack_guard": 1, "scr_off": 2, "alone": 1})))
        steps = START + (CONNECTED if what == "headphones" else "") + STYLE + "m,wait:120," * ((7 - row) % 10) + f"expect:sel={row}," + happens
        if home:
            steps += home + "wait:300,expect:screen=0,wait:2500,shot:{home},"
        _, p = show(img, d, steps + OFF, CLOCK="2026-12-29 06:30:00", BTPAIRED=1)
        if home:
            is_wall(p["home"], palette(7), f"Home after {what}")
        assert registers(d) == 7, (registers(d), what)


def own(name):
    """the listener's colours: the picture is mixed from them; without their card the default is there, and with it they come back"""
    files = {"dark": OWN, "light": LIGHT}[name]
    img, d = places(f"own{name}", files)
    to = STYLE + "m,wait:120," + "expect:sel=9,expect:text=Custom,"
    out = "cardout,wait:3500,"
    _, p = show(img, d, START + to + "wait:200,shot:{at}," + out + "expect:sel=8,shot:{gone}," + BACK + "expect:text=Teal,cardin,wait:3500,shot:{x}," + OFF)
    is_wall(p["at"], colours(files), "Style")
    is_wall(p["gone"], palette(8), "Style without its card")
    assert registers(d) == 0
    _, p = show(img, d, START + to + OPEN + OUT + "wait:200,shot:{home}," + out + "wait:2500,shot:{gone},cardin,wait:5500,shot:{again}," + OFF)
    is_wall(p["home"], colours(files), "Home")
    is_wall(p["gone"], palette(0), "Home without the card")
    is_wall(p["again"], colours(files), "Home with the card again")
    assert registers(d) == 9
    _, p = show("none", d, START + "shot:{home}," + OFF)
    is_wall(p["home"], palette(0), "Home, switched on without the card")
    assert registers(d) == 9, "the choice is forgotten without the card"
    _, p = show(img, d, START + "shot:{home}," + OFF, NOPART="KEEPS")
    is_wall(p["home"], palette(0), "Home, if the part that reads the file cannot be read")
    assert registers(d) == 9, "the choice is forgotten without that part"
    _, p = show(img, d, START + "shot:{home}," + SETTINGS + OPEN + "shot:{list}," + BACK * 2 + OFF)
    is_wall(p["home"], colours(files), "Home, switched on with it")
    is_wall(p["list"], colours(files, 1), "a list")


def follows(name):
    """lines and bars, for which theme.txt has no name, lie between its panel and its accent, and nothing of the default is left in them"""
    files = {"dark": OWN, "light": LIGHT}[name]
    img, d = places(f"follows{name}", files)
    (d / "kept").write_bytes(struct.pack("<4I", *FIRST["the listener's own"][0]))
    _, p = show(img, d, START + NEXT * 3 + OPEN + NEXT * ENTRY["files"] + "play,wait:1200,expect:text=Files,shot:{files},play,wait:900,next,wait:900,expect:text=Delete,shot:{menu}")
    own = {k.strip(): int(v, 16) for k, v in re.findall(r"([\w ]+)= #(\w{6})", files["/Style/theme.txt"].decode())}
    panel, accent, teal = (v >> 19 << 11 | (v >> 10 & 63) << 5 | v >> 3 & 31 for v in (own.get("panel", THEMES["Teal"][1]), own["accent"], THEMES["Teal"][7]))
    assert p["files"].count(mixed(panel, accent, 3)) > 200, "the rings around what is free have another color"
    assert p["files"].count(teal) < 9, "the rings have the color of Teal"
    red, text = (v >> 19 << 11 | (v >> 10 & 63) << 5 | v >> 3 & 31 for v in (THEMES["Teal"][8], own["text"]))
    assert p["menu"].count(mixed(red, text, 5) if name == "light" else red) > 20, "the sign of Delete has another color"


def behind_words(name):
    """tools/mkstyle.py leaves a picture so much light that the words of Home can be read on it, whether they are light or dark, and whether the colors come along
    or were there before. With --dim it is as somebody wants it; what the player would cut off or mistake is said"""
    d, theme = D / f"behind{name}", {"dark": OWN, "light": LIGHT}[name]["/Style/theme.txt"]
    d.mkdir()
    own = {k.strip(): v for k, v in re.findall(r"([\w ]+)= (#\w{6})", theme.decode())}
    night, snow, sun = (Image.new("RGB", (300, 400), c) for c in ("#0c1420", "#f4f8ff", "#0c1420"))
    sun.paste("#fff6d0", (100, 0, 300, 150))
    light = lambda c: sum(w * (v / 255 / 12.92 if v < 11 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c)) + .05
    words = light(bytes.fromhex(own["text"][1:]))

    def made(out, *more):
        r = subprocess.run([sys.executable, str(ROOT / "tools/mkstyle.py"), str(out), *more], capture_output=True, text=True)
        return r.returncode, r.stderr
    for what, im in ("night", night), ("snow", snow), ("sun", sun):
        im.save(d / f"{what}.png")
        for before in 0, 1:
            out = d / f"{what}{before}"
            (out / "Style").mkdir(parents=True)
            if before:
                (out / "Style/theme.txt").write_bytes(theme)
            assert not made(out, "--wallpaper", str(d / f"{what}.png"), *(x for k, v in own.items() if not before for x in ("--color", f"{k}={v}")))[0]
            b = (out / "Style/wallpaper.bmp").read_bytes()
            clear = sorted(max(a, words) / min(a, words) for a in (light(b[i + 2:i - 1 if i else None:-1]) for i in range(54, 54 + 3 * 128 * 160, 3)))
            assert b[:2] == b"BM" and clear[len(clear) // 16] >= 4.5, (what, before, clear[0], clear[len(clear) // 16])
    assert not made(d / "asked", "--wallpaper", str(d / "snow.png"), "--dim", "0", "--color", "background2=#000000", "--color", "background=#101010", "--title", "Fifteen letters")[0]
    assert (d / "asked/Style/wallpaper.bmp").read_bytes()[54:57] == bytes.fromhex("fff8f4")
    assert (d / "asked/Style/theme.txt").read_text() == "title = Fifteen letters\nbackground = #101010\nbackground2 = #000000\n"
    for wrong, why in (("--title", "Sixteen letters!"), "too long"), (("--dim", "101"), "from 0 to 100"), (("--color", "accent=red"), "bad color"):
        code, said = made(d / "wrong", *wrong)
        assert code and why in said and not (d / "wrong").exists(), (wrong, code, said)


def damaged_picture():
    """a wallpaper that is not whole is not shown: every theme has its gradient then"""
    img, d = places("noart")
    _, p = show(img, d, START + "shot:{home}," + STYLE + DOWN * 2 + "wait:200,shot:{at}", NOART=1)
    assert len(set(p["home"][158 * 128:])) < 6 and p["home"][158 * 128:] != p["at"][158 * 128:]


def at_random(seed):
    """any buttons on the Style page and around it"""
    r = random.Random(SEED * 100 + seed)
    img, d = places(f"random{seed}", OWN)
    steps = "".join(r.choice(["down", "m", "down", "m", "play", "next", "back", "volup", "power", "cardout", "cardin"]) + f",wait:{r.choice([0, 20, 60, 200, 700])}," for _ in range(150))
    out, _ = show(img, d, START + STYLE + steps + "wait:3000", KEPT=d / "kept")
    assert re.search(r"done:|POWER OFF|REBOOT|USB", out), out[-300:]


tests = [(first, n) for n in FIRST] + [(same_files,)] + [(each, n) for n in range(9)] + [(music, k) for k in ("flac", "mp3")] + [(between, k) for k in BETWEEN] + [(way, k) for way in (own, follows, behind_words) for k in ("dark", "light")] + [(damaged_picture,)] + [(at_random, n) for n in range(4)]
if __name__ == "__main__":
    every(tests)
