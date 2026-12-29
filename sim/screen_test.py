#!/usr/bin/env python3
"""What the screens show in rare moments, by comparing pictures from the simulator. screen_test.py [name of a test]"""
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

SIM = Path(__file__).resolve().parent / "sim"
T = tempfile.TemporaryDirectory()
D = Path(T.name)


def wav(secs):
    n = int(22050 * secs) * 2
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


def bmp(w, h, keep=1.0):
    px = bytes([40, 200, 90]) * (w * h)
    return b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(px), 0, 54, 40, w, h, 1, 24, 0, len(px), 0, 0, 0, 0) + px[:int(len(px) * keep)]


def run(steps, files=None, ok=True, first=3500, **env):
    """files: {path on the card: bytes}; pictures: {name: 160 rows of 128 (r, g, b)}; and what was printed"""
    img = "none"
    if files is not None:
        img = D / "card.img"
        img.unlink(missing_ok=True)
        subprocess.run(["truncate", "-s", "100M", img], check=True)
        subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", img], check=True, stdout=subprocess.DEVNULL)
        a = []
        for i, (path, data) in enumerate(files.items()):
            (D / f"f{i}").write_bytes(data)
            a += [D / f"f{i}", path]
        if a:
            subprocess.run([SIM, img, "put", *a], check=True, stdout=subprocess.DEVNULL, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    for p in D.glob("*.ppm"):
        p.unlink()
    p = subprocess.run([SIM, img, f"wait:{first}," + re.sub(r"shot:(\w+)", rf"shot:{D}/\1.ppm", steps)], capture_output=True, text=True, timeout=200,
                       env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", **env} if env.get("REDRAW") != "" else {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    assert not ok or not p.returncode, (p.stdout + p.stderr)[-400:]
    pics = {}
    for f in D.glob("*.ppm"):
        b = f.read_bytes()[-128 * 160 * 3:]
        pics[f.stem] = [[tuple(b[(y * 128 + x) * 3:][:3]) for x in range(128)] for y in range(160)]
    return pics, p.stdout


def part(pic, x, y, w, h):
    return [row[x:x + w] for row in pic[y:y + h]]


DOWN = "down,wait:150,"
SETTINGS = "down,wait:150,down,wait:150,next,wait:150,next,wait:150,play,wait:300,expect:screen=6,"
SONG = {"/Music/A/one.wav": wav(40), "/Music/B/two.wav": wav(1)}
PLAY = "play,wait:300,play,wait:300,play,wait:400,expect:screen=100,"


def battery_row():
    """Settings: the battery's value follows"""
    run(SETTINGS + DOWN * 7 + "wait:500,battery:850,wait:4000,battery:650,wait:4000", SONG)


def bluetooth_tile():
    """Home: a word that does not fit scrolls, and a module that does not answer is not "On" """
    run("next,play,wait:700,back,wait:4000", SONG, BTFAIL="1", BTPAIRED="1")
    dead, _ = run("next,play,wait:20000,expect:bt=6,back,wait:500,shot:a", SONG, BTDEAD="1")
    on, _ = run("next,play,wait:14000,expect:bt=2,back,wait:500,shot:a", SONG)
    assert part(dead["a"], 62, 63, 62, 15) != part(on["a"], 62, 63, 62, 15), "says On"


def broken_pictures():
    """Style: a picture that is cut short is not used"""
    plain, _ = run("shot:home", SONG)
    for keep in (.99, .5, .001):
        cut, _ = run("shot:home", {**SONG, "/Style/wallpaper.bmp": bmp(128, 160, keep), "/Style/boot.bmp": bmp(128, 160, keep)})
        assert cut["home"] == plain["home"], keep
    p, _ = run(",".join(f"wait:90,shot:s{i}" for i in range(38)) + ",wait:90", {**SONG, "/Style/boot.bmp": bmp(128, 160, .5)}, first=0)
    assert not any(c[1] > c[0] + 90 for q in p.values() for row in q for c in row), "half a startup picture"


def wallpaper_lost():
    """Home: a card pulled while the wallpaper is read leaves no mix behind"""
    steps = "next,wait:300,cardout,wait:300,down,wait:4500,shot:a"  # after the message about the card
    want, _ = run(steps, SONG)
    got, _ = run(steps, {**SONG, "/Style/wallpaper.bmp": bmp(128, 160)}, REDRAW="")
    assert got["a"] == want["a"]


def jump_box():
    """the box with the place in a long list goes away with the list"""
    big = {f"/Music/A/{i}.wav": b"x" for i in range(60)}
    p, _ = run("play,wait:300,play,wait:300,ladder:400,wait:2500,ladder:837,wait:20,shot:list,back,wait:200,shot:a,wait:2000,shot:b", {**big, "/Music/B/1.wav": b"x"})
    assert part(p["a"], 0, 60, 128, 40) == part(p["b"], 0, 60, 128, 40)


def scrollbar():
    """the bar stays beside the list at the end of a folder that is read in windows"""
    p, _ = run("play,wait:300,play,wait:500," + "down,wait:250," * 31 + "wait:1500,expect:nent=3,shot:a",
               {**{f"/Music/A/{i:02}{'x' * 230}.wav": b"x" for i in range(32)}, "/Music/B/1.wav": b"x"})
    col = [row[124] for row in p["a"]]
    inside, below = col[21:157], col[157:]
    dim = max(set(inside), key=lambda c: sum(c))
    assert inside.count(dim) >= 12 and dim not in below, (inside.count(dim), below)


def no_card_for_recorder():
    """Home follows when the recorder finds that the card is gone"""
    run("down,down,wait:300,cardout,play,wait:200,play,wait:3000", {"/Music/x.wav": b"x", "/Music/A/one.wav": b"x", **{f"/{i}{'x' * 200}/a": b"" for i in range(40)}})


def low_battery_in_the_dark():
    """the warning is seen"""
    run(PLAY + "wait:33000,expect:dark,battery:650,wait:11000,expect:light", {"/Music/A/one.wav": wav(100), "/Music/B/two.wav": wav(1)})


def sleep_and_recorder():
    """the sleep timer stands still in the recorder instead of switching off on the way out"""
    _, out = run(SETTINGS + DOWN * 2 + "play,wait:300,back,wait:300,prev,wait:200,prev,wait:200,expect:sel=3,play,wait:1000,expect:screen=4,wait:1000000,back,wait:3000,expect:screen=0",
                 SONG)
    assert "POWER" not in out, out
    _, out = run(SETTINGS + DOWN * 2 + "play,wait:300,back,wait:300,prev,wait:200,prev,wait:200,play,wait:1000,wait:100000,back,wait:905000,expect:screen=0", SONG)
    assert "POWER OFF" in out, out


def card_pulled():
    """a card that is pulled out and put back: the song goes on where it was"""
    _, out = run(PLAY + "wait:20000,state,cardout,wait:25000,expect:quiet,cardin,wait:300,back,wait:300,back,wait:300,back,wait:300,expect:screen=0,down,wait:200,play,wait:1500,state",
                 {"/Music/A/one.wav": wav(100), "/Music/B/two.wav": wav(1)})
    at = [int(x) for x in re.findall(r"(\d+) of", out)]
    assert at[1] >= at[0] >= 19, out


def theme_file():
    """theme.txt as different editors write it"""
    want, _ = run("shot:a", {**SONG, "/Style/theme.txt": b"accent = #00ff00\ntitle = X\n"})
    plain, _ = run("shot:a", SONG)
    settings = SETTINGS.replace("next,wait:150,next,", "next,").replace("screen=6", "screen=5") + "m,wait:300,play,wait:300,back,wait:500,shot:a"
    want, _ = run(settings, {**SONG, "/Style/theme.txt": b"accent = #00ff00\ntitle = X\n"})
    for t in (b"\xef\xbb\xbfaccent = #00ff00\r\ntitle = X\r\n", b"  accent\t=\t#00ff00 \r\n\r\n\ttitle=X", b"title = X\naccent=00FF00\nbackground = #12\npanel = blue\n=\n = \n# = #\n"):
        got, _ = run(settings, {**SONG, "/Style/theme.txt": t})
        assert got["a"] == want["a"] != plain["a"], t


def own_second_color():
    """the player's picture uses a theme's second color also when it has the first in common with the theme before"""
    f = {"/Music/A/one.wav": wav(40), "/Style/theme.txt": b"accent2 = #00ff00\ntext = #00ff00\n"}
    style = "back,wait:200,back,wait:200,back,wait:200,down,wait:200,down,wait:200,next,wait:200,play,wait:300,expect:screen=5,m,wait:300,play,wait:300,back,wait:300,back,wait:3000,expect:screen=100,"
    a, _ = run(PLAY + style + "shot:a", f)
    b, _ = run(style.split("back,wait:200,", 3)[3].replace("back,wait:3000,expect:screen=100,", "m,wait:200,m,wait:200," + PLAY) + "wait:3000,shot:a", f)
    bright = [max(c[1] - c[0] for row in part(p["a"], 0, 60, 128, 26) for c in row) for p in (a, b)]
    assert bright[0] == bright[1], bright


def long_folder_name():
    """the end of a long name is not turned into a question mark"""
    base = "e" * 62 + "é"
    pics = []
    for n in (base + "nd", base + "xy"):
        p, _ = run("play,wait:300,play,wait:19000,shot:a", {f"/Music/A/{n}/1.wav": b"x", "/Music/A/2.wav": b"x", "/Music/B/1.wav": b"x"})
        pics.append(p)
    p, _ = run("play,wait:300,play,wait:300" + "".join(f",wait:400,shot:s{i}" for i in range(45)), {f"/Music/A/{base}ndgut/1.wav": b"x", "/Music/A/2.wav": b"x", "/Music/B/1.wav": b"x"})
    q, _ = run("play,wait:300,play,wait:300" + "".join(f",wait:400,shot:s{i}" for i in range(45)), {f"/Music/A/{base}xxxxx/1.wav": b"x", "/Music/A/2.wav": b"x", "/Music/B/1.wav": b"x"})
    assert any(p[k] != q[k] for k in p), "the end is not shown"


def long_song():
    """the times of a song of two hours stay clear of the signs between them"""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=7300:r=8000", "-b:a", "8k", D / "long.mp3"], check=True)
    seen = []
    for song in ({"/Music/A/x.wav": wav(40)}, {"/Music/A/x.mp3": (D / "long.mp3").read_bytes()}):
        p, _ = run(PLAY + "fwd,wait:20," * 700 * len(seen) + "play,wait:500,shot:a", song)
        seen.append([part(p["a"], x, 145, 1, 13) for x in (40, 41, 87)])
    assert seen[0] == seen[1]


tests = [battery_row, bluetooth_tile, broken_pictures, wallpaper_lost, jump_box, scrollbar, no_card_for_recorder, low_battery_in_the_dark,
         sleep_and_recorder, card_pulled, theme_file, own_second_color, long_folder_name, long_song]
bad = 0
for t in tests:
    if len(sys.argv) > 1 and t.__name__ not in sys.argv[1:]:
        continue
    try:
        t()
        print("ok   ", t.__name__, flush=True)
    except Exception as e:  # noqa: BLE001
        bad = 1
        print("FAIL ", t.__name__, type(e).__name__, str(e)[-300:], flush=True)
sys.exit(bad)
