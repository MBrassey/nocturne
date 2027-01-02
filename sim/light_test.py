#!/usr/bin/env python3
"""The start in light (docs/dev/start.md), from the picture that the maker's program leaves on the display to Home: at the speed of the player, picture by picture.
light_test.py [name of a test]..."""
import os
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

from cards import D, ENV, SIM, own
from wakes import chip
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bootlogo
import kept

HEART = (64, 86)
EVERY = 20  # ms from one picture of a film to the next
CALM = 22 / 32  # so bright is the picture between two rings
NAME = range(65, 80)  # the rows of its name
number = count()


def registers(theme, light=10, **more):
    return struct.pack("<4I", *kept.pack({"look": theme * kept.LEVELS + light, "vol": 12, "jack_guard": 1, "alone": 1, **more}))


def dots(ppm):
    b = ppm.read_bytes()[-128 * 160 * 3:]
    return [b[i] >> 3 << 11 | b[i + 1] >> 2 << 5 | b[i + 2] >> 3 for i in range(0, len(b), 3)]


def picture(theme):
    return list(struct.unpack(">20480H", bootlogo.picture(theme)))


def bright(pic):
    return sum((c >> 11) * 2 + (c >> 5 & 63) + (c & 31) * 2 for c in pic)


class Film:
    """The first seconds: every picture, when Home is there, and how bright the light was meanwhile: [(level, ms)]"""

    def __init__(self, words=registers(0), steps="wait:3400,", storage=None, pictures=170, **env):
        with tempfile.TemporaryDirectory(dir=D.here.folder) as d:
            d = Path(d)
            (d / "kept").write_bytes(words)
            env = {**ENV, "DRAW": "1500", "REDRAW": "1", "LIGHTS": "1", "KEPT": str(d / "kept"), **{k: str(v) for k, v in env.items()}, **({"BUILTIN": str(storage)} if storage else {})}
            p = subprocess.run([SIM, "none", f"film:{d}/a:{EVERY}:{pictures},{steps}shot:{d}/last.ppm"], capture_output=True, text=True, env=env)
            self.out = p.stdout + p.stderr
            assert not p.returncode, self.out[-500:]
            self.all, self.last = [dots(f) for f in sorted(d.glob("a*.ppm"))], dots(d / "last.ppm")
        self.lights = [(int(a[1]), int(a[3])) for a in (line.split() for line in self.out.splitlines() if line.startswith("light "))]

    def moves(self, still):
        """from the first picture that is not `still` any more to the first one that is Home"""
        first = next(i for i, p in enumerate(self.all) if p != still)
        assert self.last in self.all, "Home is another one in the end"
        return first, self.all.index(self.last)


def steady(film, still, ours, first, home):
    """It never stands still for two pictures, gets dark or jumps, and the light behind the display neither. Until the last ring begins the picture keeps two thirds of
    its brightness: it wakes up, and does not flicker. That one is quick: it uncovers the bright sign on Home"""
    assert first > 20, f"it begins after {first * EVERY} ms: that is not all of the picture before"
    one = min(bright(still), bright(ours), bright(film.last))
    for i in range(first, home + 1):
        now, was = film.all[i], film.all[i - 1]
        assert now != was or was != film.all[i - 2], f"it stands still for {2 * EVERY} ms, {(i - first) * EVERY} ms after its beginning"
        least = .5 * one if (home - i) * EVERY < 240 else .63 * min(bright(still), bright(ours))  # whole numbers make it a little darker
        assert bright(now) > least, f"dark {(i - first) * EVERY} ms after its beginning: {bright(now) / one:.2f}"
        most = .5 if (home - i) * EVERY < 200 else .25
        assert abs(bright(now) - bright(was)) < most * max(bright(now), bright(was)), f"it jumps {(i - first) * EVERY} ms after its beginning"
    levels = [level for level, _ in film.lights]
    assert all(levels) and all(abs(a - b) <= 1 for a, b in zip([7] + levels, levels)), f"the light behind it: {film.lights}"


def drawn(now, ours):
    """the dots of the triangles beside their lines in the picture: the rings leave what is black as it is"""
    return [divmod(k, 128) for k, c in enumerate(now) if c and not ours[k]]


def theme(n):
    """From the maker's picture, which may be in the colours of another theme, to Home. The colours come with the first ring: it is round, and nothing changes before it.
    In every place there is the picture itself, brighter or darker: what is black stays so, but for the triangles, until Home is there"""
    theirs, ours = (n + 4) % 9 if n % 3 else n, picture(n)
    still = picture(theirs)
    film = Film(registers(n), MAKER=theirs)
    first, home = film.moves(still)
    assert (home - first) * EVERY <= 1240, f"Home after {(home - first) * EVERY} ms"
    assert home * EVERY <= 2000, f"Home {home * EVERY} ms after the start"
    steady(film, still, ours, first, home)
    assert film.lights[-1][0] == 10, film.lights
    far = [((x - HEART[0]) ** 2 + (y - HEART[1]) ** 2) ** .5 for y in range(160) for x in range(128)]
    for i in range(first, first + 14):
        reach = 144 * (i + 1 - first) * EVERY / 384 + 8
        wrong = [k for k, c in enumerate(film.all[i]) if far[k] > reach and c != still[k]]
        assert not wrong, f"{(i - first) * EVERY} ms after the beginning something has changed at {wrong[0] % 128},{wrong[0] // 128}, before the light is there"
    calm = film.all[first + 18]  # the first ring is over, and the others have not begun
    assert all(y not in NAME and 45 < y < 120 and abs(x - HEART[0]) < 30 for y, x in drawn(calm, ours)), "something else than the triangles is drawn over the picture"
    assert bright(calm) < .75 * bright(ours), "it is not calm"
    lit = [bright(film.all[first + i][:20 * 128]) for i in range(18, 45)]  # the rings run through the uppermost rows, too
    peaks = sum(a < b >= c and b > 1.1 * lit[0] for a, b, c in zip(lit, lit[1:], lit[2:]))
    assert peaks >= 2, f"{peaks} rings: {lit}"


def triangles(n):
    """The two triangles of the picture turn in from the depth as lines of light: they grow all the time, stay clear of the name, and lock into their places with
    the third ring. There they stay until the last one takes them away"""
    ours = picture(n)
    film = Film(registers(n), MAKER=n)
    first, home = film.moves(ours)
    there = [drawn(film.all[i], ours) for i in range(first, first + 960 // EVERY - 2)]
    assert not any(there[:120 // EVERY]), "they are there too early"
    assert not any(y in NAME for dots in there for y, _ in dots), "they run through the name"
    box = [(min(y for y, _ in dots), max(y for y, _ in dots), max(abs(x - HEART[0]) for _, x in dots)) for dots in there if len(dots) > 9]
    assert len(box) > 20, f"they are to be seen in {len(box)} pictures"
    assert all(b[0] <= a[0] + 2 and b[1] >= a[1] - 2 for a, b in zip(box, box[1:])), f"they do not come nearer all the time: {box}"  # they flash up, and calm down again
    assert any(high - low > 70 and wide < 10 for low, high, wide in box), f"they do not turn: nobody sees them from the side: {box}"
    for i in range(first + 820 // EVERY, first + 940 // EVERY):  # each side is lit all along
        for (y, x), (v, u) in ((22, 64), (109, 19)), ((22, 64), (109, 109)), ((109, 19), (109, 109)), ((109, 49), (136, 64)), ((109, 79), (136, 64)):
            for k in range(1, 40):
                a, b = round(y + (v - y) * k / 40), round(x + (u - x) * k / 40)
                near = max(bright([film.all[i][a * 128 + b + j]]) for j in (-1, 0, 1))
                assert 57 < a < 87 or near > 84, f"no light at {b},{a}, {(i - first) * EVERY} ms after the beginning: {near}"


def listeners(colours):
    """the player's own storage with such a picture for the start"""
    rows = [colours[y * 128:][:128] for y in range(159, -1, -1)]
    bmp = b"BM" + struct.pack("<IIIIIIHHIIIIII", 54 + 61440, 0, 54, 40, 128, 160, 1, 24, 0, 61440, 0, 0, 0, 0) + b"".join(bytes((b, g, r)) for row in rows for r, g, b in row)
    return own(D / f"own{next(number)}.img", {"1:/Style/boot.bmp": bmp})


def black_picture():
    """The listener's own, all black: so it stays until the last ring comes. The triangles belong to ours"""
    film = Film(storage=listeners([(0, 0, 0)] * 20480), MAKER=0)
    first, home = film.moves(picture(0))
    assert not any(map(any, film.all[first + 420 // EVERY:first + 940 // EVERY])) and home > first + 960 // EVERY, "something is drawn over it"


def picture_of_the_listener():
    """boot.bmp: the light works with any picture"""
    colours = [(x * 2, 255 - y, (x ^ y) & 127) for y in range(160) for x in range(128)]
    film = Film(storage=listeners(colours), MAKER=0)
    still = picture(0)
    first, home = film.moves(still)
    assert (home - first) * EVERY <= 1240, f"Home after {(home - first) * EVERY} ms"
    steady(film, still, still, first, home)
    calm, wrong = film.all[first + 19], 0  # the first ring is over in the farthest corner, too
    for y in range(4, 40):
        for x in range(4, 124):
            r, g, b = colours[y * 128 + x]
            c = calm[y * 128 + x]
            wrong += abs((c >> 11) - (r >> 3) * CALM) > 2 or abs((c >> 5 & 63) - (g >> 2) * CALM) > 2 or abs((c & 31) - (b >> 3) * CALM) > 2
    assert not wrong, f"another picture: {wrong} dots"


def own_colours(accent, ground):
    """theme.txt: the startup picture is there in the listener's colours, too, dark even if their ground is a light one"""
    text = f"background = #{ground:06x}\naccent = #{accent:06x}\n".encode()
    film = Film(registers(9), storage=own(D / "own.img", {"1:/Style/theme.txt": text}), MAKER=0)
    first, home = film.moves(picture(0))
    assert (home - first) * EVERY <= 1240, f"Home after {(home - first) * EVERY} ms"
    calm, grey, most = film.all[first + 18], picture(8), (accent >> 19, accent >> 10 & 63, accent >> 3 & 31)
    assert all(y not in NAME and 45 < y < 120 and abs(x - HEART[0]) < 30 for y, x in drawn(calm, grey)), "something else than the triangles is drawn over the picture"
    for k, c in enumerate(calm[:50 * 128]):  # above the triangles and the line, which has just been lit
        if 4 < (grey[k] & 31) < 16:  # as bright as the grey picture, in the accent's colour
            is_, want = (c >> 11, c >> 5 & 63, c & 31), [v * (grey[k] & 31) / 16 * CALM for v in most]
            assert all(abs(a - b) < 3 for a, b in zip(is_, want)), f"{is_} and not {want} at {k % 128},{k // 128}"


def damaged_picture():
    """The system has no startup picture: the light runs through the mark that is drawn instead"""
    film = Film(MAKER=0, NOART=1)
    first, home = film.moves(film.all[0])  # the simulator has none to begin with, either
    assert first > 20 and (home - first) * EVERY <= 1240, f"from {first * EVERY} to {home * EVERY} ms"
    assert all(0 < bright(p) < bright(picture(0)) for p in film.all[first + 1:first + 40]), "nothing instead of it"


def without_a_sound():
    """The sound is switched off, or the volume is 0: the same light, by the clock"""
    want = Film(MAKER=0)
    for words in registers(0, chime_off=1), registers(0, vol=0):
        film = Film(words, MAKER=0)
        assert " 0 audio buffers" in film.out, film.out[-200:]
        (a, b), (c, d) = want.moves(picture(0)), film.moves(picture(0))
        assert abs((b - a) - (d - c)) < 2, (a, b, c, d)
        steady(film, picture(0), picture(0), c, d)


def after_an_installation():
    """It has a sound of its own, and the same rings"""
    film = Film(MAKER=0, LASTHOW=6)
    first, home = film.moves(picture(0))
    assert 600 <= (home - first) * EVERY <= 1000, f"Home after {(home - first) * EVERY} ms"
    steady(film, picture(0), picture(0), first, home)


def cannot_be_read(theirs, theme=1):
    """The light is a part of the system that is read for it. Without that the picture stands still until Home comes; with the sound. It has the right colours in the
    first three themes, whose colours lie with it. Those of the others come with the light: without it they are the ones of the first"""
    ours = picture(theme if theme < 3 else 0)
    film = Film(registers(theme), MAKER=theirs, NOPART="LIGHT")
    there = film.all.index(ours)
    ends = next(i for i in range(there, len(film.all)) if film.all[i] != ours)
    assert there * EVERY < 900 and 2000 <= ends * EVERY <= 3000, f"it is there from {there * EVERY} to {ends * EVERY} ms"
    assert all(p == picture(theirs) for p in film.all[:max(there - 1, 0)]) and film.last in film.all[ends:ends + 6], "something else is on show"
    assert " 0 audio buffers" not in film.out, "no sound"


def pressed(ms):
    """A button in the middle of it: Home is there at once, and does what the button wants"""
    still = picture(0)
    film = Film(steps=f"wait:{ms},next,wait:300,expect:screen=0,expect:sel=1,wait:1500,", MAKER=0)
    first, home = film.moves(still)
    assert home * EVERY < ms + 260, f"pressed after {ms} ms, there after {home * EVERY}"
    Film(steps=f"wait:{ms},play,wait:400,expect:screen=1,wait:1500,", MAKER=0)


def slow(us):
    """A storage that needs its time: the picture stands until then, and Home comes no later because of the light"""
    film = Film(storage=own(D / "own.img", {f"1:/Music/{i}/a.txt": b"x" for i in range(20)}), steps="wait:9000,", pictures=450, MAKER=0, SECTOR=us)
    first, home = film.moves(picture(0))
    assert home * EVERY <= 3000 or home - first <= 2, f"the light begins after {first * EVERY} ms, and Home is there after {home * EVERY}"


def much_to_put_in_order(n):
    """The power had gone away in the middle of copying, and the storage has to put that in order. Nobody waits long for a second. From then on a line of light grows in
    the picture until all is done, and nothing else of it changes. Then the light comes as ever"""
    still, (left, right, top) = picture(n), (24, 104, 148)
    film = Film(registers(n), MAKER=n, ORDER=400, steps="wait:6400,", pictures=330)
    begins = next(i for i, p in enumerate(film.all) if p != still)
    line = [p[top * 128 + left:top * 128 + right] for p in film.all]
    ends = next(i for i in range(begins, len(line)) if line[i][-1] == 0xffff or bright(line[i][-1:]) > 120)  # its bright tip is there
    assert 1150 <= begins * EVERY <= 1400 and ends * EVERY > 3000, f"a line from {begins * EVERY} to {ends * EVERY} ms"
    dim = line[begins][-1]
    far = [sum(c != dim for c in row) for row in line[begins:ends + 1]]
    assert all(0 <= b - a <= 3 for a, b in zip(far, far[1:])) and far[-1] == right - left, f"it does not grow all the time: {far}"
    for p in film.all[begins:ends + 1]:
        assert all(a == b or (k // 128 in (top, top + 1) and left <= k % 128 < right) for k, (a, b) in enumerate(zip(p, still))), "something else changes"
    home = film.all.index(film.last)
    assert ends < home < ends + 2400 // EVERY, f"Home comes {(home - ends) * EVERY} ms after that"


def in_the_dark(at, secs):
    """An alarm has switched the player on: the maker's picture goes, and nothing shines before the page of the alarm is there. In the minute before it rings the light begins with its lowest
    step and rises by one after the other, so nothing flashes, and is full when it rings, after `secs`. If it rings already, that is at once"""
    film = Film(steps="wait:66000,expect:rings=1,expect:light,", MAKER=0, WOKEN=0x10, CLOCK=f"2026-12-29 {at}" + chip("2026-12-29 07:00"))
    (off, when), (_, then), *_ = film.lights
    levels, times = zip(*film.lights[1:])
    assert not off and when < 60 and then > 700, film.lights
    assert levels == (tuple(range(1, 11)) if secs else (1, 10)) and abs(times[-1] - max(1000 * secs, then)) < 100, film.lights
    assert not secs or min(b - a for a, b in zip(times, times[1:])) > 2500, film.lights
    shown = film.all[then // EVERY:]
    assert picture(0) not in shown and bright(shown[0]) > .5 * bright(shown[-1]), "the light shows something else than the alarm"


def a_trial(what):
    """What a trial of the storage has noted during the start (tools/player.py try dry) lies where the light would hold its picture. So that stands still, and all of the notes are there when
    the trial itself begins, and when the tables are copied behind them: sim.c looks for that"""
    storage = str(own(D / f"{what}.img", {"1:/Music/a/a.txt": b"x"}))
    for lit in {"MAKER": "0"}, {}:
        p = subprocess.run([SIM, "none", "usb:1,wait:9000"], capture_output=True, text=True, env={**ENV, "BUILTIN": storage, "TRIAL": "0", "STORES": str(what), **lit})
        assert "trial 1 after 0 buttons: USB RECOVERY" in p.stdout, (p.stdout + p.stderr)[-300:]


tests = [(theme, n) for n in range(9)] + [(triangles, 0), (triangles, 5), (black_picture,)] + [(own_colours, 0xff8800, 0x102030), (own_colours, 0xb8430a, 0xf6f2ea)] + [(picture_of_the_listener,), (damaged_picture,), (without_a_sound,), (after_an_installation,), (in_the_dark, "06:59:03", 57), (in_the_dark, "07:00:01", 0)]
tests += [(cannot_be_read, 3), (cannot_be_read, 0), (cannot_be_read, 3, 5)]
tests += [(much_to_put_in_order, 0), (much_to_put_in_order, 4)]
tests += [(a_trial, what) for what in (4, 16, 32, 64)] + [(pressed, ms) for ms in (720, 900, 1250, 1700)] + [(slow, us) for us in (3000, 12000, 40000)]


def one(t):
    with tempfile.TemporaryDirectory() as d:
        D.here.folder = Path(d)
        try:
            t[0](*t[1:])
        except Exception as e:  # noqa: BLE001
            return t, f"{type(e).__name__} {str(e)[-420:]}"
    return t, ""


if __name__ == "__main__":
    bad = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as ex:
        for t, e in ex.map(one, [t for t in tests if len(sys.argv) < 2 or t[0].__name__ in sys.argv[1:]]):
            bad += bool(e)
            print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e, flush=True)
    sys.exit(bad > 0)
