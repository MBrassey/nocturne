#!/usr/bin/env python3
"""Settings > System: its list, the one behind Other systems, and the page This player (os/src/aboutapp.c): what that says has to be true, and it must not cost
a song anything. What a name begins with leads from Home: SETTINGS.
system_test.py. ONLY=text: just the tests with that in their name, JOBS=N: so many at a time"""
import math
import re
import struct
import sys
from pathlib import Path

from cards import Broken, D, card, every, hard, own, run, sh, song
from rows import ROW
import version_test

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import kept  # noqa: E402

NEXT, PREV, DOWN, UP, BACK, OPEN = "next,wait:120,", "prev,wait:120,", "down,wait:120,", "m,wait:120,", "back,wait:300,", "play,wait:500,"
SETTINGS = NEXT * 5 + "play,wait:300,expect:screen=6,"
LEAVE, ABOUT = SETTINGS + DOWN * ROW["leave"], SETTINGS + DOWN * ROW["about"]
PAGE = ABOUT + "expect:on=This player$,play,wait:1800,expect:screen=12,expect:text=Nocturne ,"
PARTS = "Battery", "Built-in", "SD card", "Processor", "No fault for"
MUSIC = "play,wait:300,play,wait:300,play,wait:900,expect:screen=100," + BACK * 3 + "expect:screen=0,"
TURNS = "wait:900,"  # until the ring has come to rest


def go(img, steps, **env):
    return run(img, "wait:3500," + steps.strip(","), **{k: v for k, v in {"REDRAW": 1, **env}.items() if v is not None})


def storage(name, size, part, sector=512, known=True):
    """An empty one of this size takes hardly any room itself. In its list of what is free stands that so many per cent are in use; or, not known, nothing"""
    img = D / name
    sh("truncate", "-s", str(size), img)
    sh("mkfs.fat", "-F", "32", "-S", sector, "-s", str(max(1, 32768 // sector) if size > 1e10 else 8), img)
    with open(img, "r+b") as f:
        head = f.read(512)
        cluster, before, tables = struct.unpack_from("<BHB", head, 13)
        whole, table = struct.unpack_from("<II", head, 32)
        f.seek(struct.unpack_from("<H", head, 48)[0] * sector + 488)
        f.write(struct.pack("<I", int((whole - before - tables * table) // cluster * (1 - part / 100)) if known else 0xffffffff))
    return img


def said(out):
    """after each step `texts`: what stood there"""
    return [line[6:].strip("|").split("||") for line in out.splitlines() if line.startswith("texts ")]


# ---------- the lists ----------

def leaving():
    """What leaves this system has a list of its own, and that begins with a row that changes nothing. Nobody gets past it by M, by Next, or by one button
    again and again; only VOL leads on, and only Play means yes. Back and Stay here lead to the row that one came from"""
    here = "expect:screen=6,expect:text=Other systems$,"
    there = LEAVE + "expect:on=Other systems$," + OPEN + here + "expect:sel=0,expect:on=Stay here$,"
    back = f"expect:text=System$,expect:sel={int(ROW['leave'])},expect:on=Other systems$,"
    go("none", there + (UP + "expect:sel=0,") * 3 + (NEXT + here + "expect:sel=0,") * 2 + DOWN + "expect:on=Original system$," + (NEXT + here + "expect:sel=1,") * 3 + DOWN + "expect:on=USB recovery$," + (NEXT + here + "expect:sel=2,") * 3
       + DOWN + "expect:sel=0," + UP + "expect:sel=0," + DOWN + UP + "expect:sel=0," + OPEN + back + OPEN + here + "expect:sel=0," + DOWN * 2 + BACK + back + OPEN + here + "expect:sel=0," + PREV + "wait:200," + back
       + (OPEN + UP) * 9 + BACK * 5 + "expect:screen=0,expect:sel=5")


def left(row, ends):
    """Original system and USB recovery do what they say, with one press of Play, and what was set just before is kept"""
    c = card(D / "card.img", {"/Music/A/1.mp3": song(1)})
    try:
        out = run(c, "wait:3500,usb:1,wait:1500," + SETTINGS + "expect:screen=6,play,wait:300,expect:on=Shuffle$,expect:text=Off$,play,wait:200,expect:text=On$," + BACK * 2 + PREV * 5 + LEAVE + OPEN + DOWN * int(ROW[row]) + "play,wait:6000", REDRAW=1)
    except Broken as e:
        out = str(e)
    assert re.search(rf"^{ends}", out, re.M), out[-400:]
    go(c, SETTINGS + "play,wait:300,expect:on=Shuffle$,expect:text=On$")


def without_cable():
    """USB recovery waits for the cable, and says so. Back: nothing has happened"""
    go("none", LEAVE + OPEN + DOWN * 2 + OPEN + "expect:text=Plug it in$,wait:3000," + BACK + "expect:screen=6,expect:text=Other systems$,expect:sel=2," + BACK * 3 + "expect:screen=0")


# ---------- This player ----------

def parts():
    """Five of them. M and VOL, and just as well Previous and Next, lead round, and what is chosen has its words below the ring; Back leads to the row"""
    steps = PAGE
    for key, way in (DOWN, 1), (UP, -1), (NEXT, 1), (PREV, -1):
        steps += "".join(key + TURNS + f"forget,{TURNS}" + "".join(("expect:text=" if n == i * way % 5 else "expect:notext=") + f"{PARTS[n]}," for n in range(5)) for i in range(1, 6))
    go("none", steps + (DOWN.replace("120", "40") * 7) + TURNS + "forget,wait:900,expect:text=SD card$," + BACK + "expect:screen=6,expect:on=This player$", BUILTIN=own(D / "own.img", {}))


def what_turns():
    """M and VOL lead round: for the first two seconds their signs stand on both sides of the chosen part, each time that somebody comes. Then they are gone, and at the first button at once.
    They lie on nothing, and all the rest is as without them"""
    shot, there = lambda name: f"shot:{D / name}.ppm,", PAGE[:PAGE.index("wait:1800,")]
    came = there + "wait:1500," + shot("signs") + "wait:1500," + shot("later")
    go("none", came + OPEN + "wait:900," + BACK.replace("300", "1500") + shot("again") + BACK + "play,wait:700," + shot("soon") + DOWN.replace("120", "20") + shot("turned") + UP.replace("120", "20") + shot("back") + "wait:1500," + shot("rest"),
       BUILTIN=own(D / "own.img", {}))
    rows, boxes = range(NAME, 160), [[(x + i, NAME - 19 + j) for j in range(17) for i in range(17)] for x in (8, 103)]
    beside = [(x, y) for y in range(NAME - 21, NAME - 1) for x in (*range(25), *range(103, 128))]  # where not even the light of the ring reaches

    def seen(name, points):
        pic = (D / f"{name}.ppm").read_bytes()[-128 * 160 * 3:]
        return {(x, y): tuple(pic[(y * 128 + x) * 3:][:3]) for x, y in points}

    empty, signs = seen("rest", beside), {"signs", "again", "soon"}
    assert max(max(c) for c in empty.values()) < 60, "something lies there"
    for name in ("signs", "later", "again", "soon", "turned", "back", "rest"):
        is_ = seen(name, beside)
        there_ = {p for p in is_ if is_[p] != empty[p]}
        assert bool(there_) == (name in signs), f"{name}: {len(there_)} points of them"
        if there_:
            assert not there_ - {p for box in boxes for p in box}, f"{name}: they reach further"
            assert all(max(max(is_[p]) for p in box) > 200 for box in boxes), f"{name}: not both are bright"
    words = [(x, y) for y in rows for x in range(128)]
    assert seen("signs", words) == seen("later", words), "the words below have changed"


NAME = 111  # aboutapp.c: from this row on there are words


def level(cable):
    """The battery in the words of Settings, and the ring says the same: a fifth for each step"""
    levels, words, steps = {650: "0%", 720: "20%", 760: "40%", 778: "60%", 790: "80%", 830: "Full"}, "Charging" if cable else "Battery", ""
    for v, word in levels.items():
        steps += f"battery:{v},{DOWN}wait:4500,{UP}{TURNS}forget,wait:900,expect:text={word}$,expect:text={'Battery' if word == 'Full' else words}$,shot:{D / str(v)}.ppm,"
    go("none", "usb:1," * cable + PAGE + steps)
    got = [lit(D / f"{v}.ppm") for v in levels]
    assert all(abs(is_ - n / 5) < .05 for n, is_ in enumerate(got)), got


def lit(ppm):
    """how much of the chosen part is bright, which has to be all in one piece, from the left end on"""
    pic, on = ppm.read_bytes()[-128 * 160 * 3:], []
    for i in range(80):
        a = (i - 39.5) / 80 * 1.28  # the ends of that part are round
        x, y = round(64 + 42 * math.sin(a) - .5), round(64 + 42 * math.cos(a) - .5)
        on.append(max(pic[(y * 128 + x) * 3:][:3]) > 150)
    assert on == sorted(on, reverse=True), f"not one piece from the left end on: {''.join('.#'[v] for v in on)}"
    return sum(on) / len(on)


SIZES = {"32 GB, a third in use": (32_000_000_000, 33, True), "67 GB, nearly full": (67_000_000_000, 96, True), "4 GB": (4 << 30, 71, True), "0.9 GB": (900_000_000, 50, True),
         "nobody has counted": (8_000_000_000, 40, False), "2 TB": (2_000_000_000_000, 25, True)}


def stores(name):
    """Both storages in the words of Settings, Storage, and the ring shows how much of them is in use. What nobody has counted is not claimed"""
    size, part, known = SIZES[name]
    c, o = storage("card.img", size, part, 512, known), storage("own.img", size, part, 1024, known)
    out = go(c, "".join(SETTINGS + DOWN * ROW[n] + "wait:300,texts," + BACK * 2 + PREV * 5 for n in ("own", "card")) + PAGE + "".join(DOWN + TURNS + f"forget,wait:900,texts,shot:{D / str(i)}.ppm," for i in range(2)), BUILTIN=o)
    *settings, inside, inserted = said(out)
    free = [next((t for t in texts if t.endswith(" free")), None) for texts in settings]
    for i, (row, page) in enumerate((("Built-in", inside), ("SD card", inserted))):
        size_ = next(t for t in settings[i] if re.fullmatch(r"[\d.]+ [GT]B", t))
        want = free[i] or size_
        assert row in page and want in page, (row, want, page)
        assert bool(free[i]) == (known and size >= 1e9), free
        is_ = lit(D / f"{i}.ppm")
        assert abs(is_ - (part / 100 if free[i] else 0)) < .05, f"{row}: {is_:.2f} of the ring, and {part} % are in use"


def nothing_there():
    """No card, one that cannot be read, a built-in storage that does not answer, and one that comes and goes while the page is open: it says so in the words
    of Settings, and that part of the ring is dark"""
    c, dark = storage("card.img", 32_000_000_000, 50), []
    sh("truncate", "-s", "100M", D / "raw.img")
    there = PAGE + (DOWN + TURNS) * 2
    for img, says in ("none", "None"), (D / "raw.img", "Error"):
        go(img, there + f"forget,wait:900,expect:text=SD card$,expect:text={says}$,shot:{D / 'dark'}.ppm," + UP + TURNS + "forget,wait:900,expect:text=Built-in$,expect:text=Error 1$")
        dark.append(lit(D / "dark.ppm"))
    go(c, there + "forget,wait:900,expect:text=16 of 32 GB free$,cardout,wait:4500,expect:screen=12,forget,wait:900,expect:text=SD card$,expect:text=None$,cardin,wait:4500,expect:screen=12,"
       + f"forget,wait:900,expect:text=16 of 32 GB free$,shot:{D / 'back'}.ppm")
    assert dark == [0, 0] and abs(lit(D / "back.ppm") - .5) < .05, (dark, lit(D / "back.ppm"))


def without_fault():
    """For how long it has run, and that nothing went wrong meanwhile. After a restart, whatever the reason was, that begins anew: what was before is not known
    there. An emptied battery is no fault. Once a card or the player's own storage has refused something it only says for how long it runs; and as long as
    a storage cannot be read, or Bluetooth does not answer"""
    there, words, o = PAGE + UP + TURNS + "forget,wait:900,", "expect:text=No fault for$,expect:text={}$,".format, own(D / "own.img", {})
    go = lambda img, steps, **env: globals()["go"](img, steps, **{"BUILTIN": o, **env})
    new = lambda: card(D / "card.img", {f"/Music/A/{i}.mp3": song(i) for i in range(1, 4)})  # it remembers no song that could go on
    go(new(), there + words("0 min") + "wait:20000,play,wait:20000,back,wait:900,forget,wait:900,expect:text=Battery$,down,wait:20000," + "back,wait:300," * 3 + PREV * 5 + PAGE + UP + TURNS + "forget,wait:900," + words("1 min"))
    for up, says in (59 * 60, "59 min"), (60 * 60, "1 h 0 min"), (11520, "3 h 12 min"), (200 * 3600 + 7 * 60, "200 h 7 min"):
        go("none", there + words(says), UPTIME=up * 1000, KEPT=quiet())
    for ends in "reset,wait:3500,", "power,wait:300,play,wait:4000,off:5,wait:3500,", "power,wait:300,play,wait:4000,off:empty,wait:3500,":
        go(new(), "wait:70000," + PREV + there + words("1 min") + BACK * 3 + PREV * 5 + ends + there.replace(PAGE, WHEREVER + PAGE) + words("0 min"))
    since = "expect:notext=No fault,expect:text=Running for$"
    go(new(), "play,wait:300,err:2,play,wait:900,play,wait:3000,err:0,wait:900," + BACK * 3 + there + since)
    for shut, battery, fault in (0, 830, 0), (1, 830, 1), (-2, 830, 1), (0, 740, 0), (1, 740, 0), (-2, 740, 1):  # the player's own storage: closed for this time, for good; or it waits for the battery
        go("none", f"shut:{shut},battery:{battery}," + there + (since if fault else words("0 min")), KEPT=quiet())
    sh("truncate", "-s", "100M", D / "raw.img")
    go(D / "raw.img", there + since + ",cardout,wait:4500," + words("0 min"))
    go("none", there + since, BUILTIN=None)
    go("none", "next,play,wait:9000,expect:bt=6,expect:text=No answer$," + BACK + PREV + there + since, BTDEAD=1)


WHEREVER = PREV * 7  # after a restart Home may show what plays: the first tile, wherever the light was


def quiet():
    """no sound at the start, as that is only allowed when it is one, and nothing that switches it off"""
    (D / "kept").write_bytes(struct.pack("<4I", *kept.pack({"vol": 12, "look": kept.LEVELS - 1, "chime_off": 1, "idle": 2}, kept.NEWEST)))
    return D / "kept"


def told():
    """While a message is told in the title line nothing of these pages is drawn there: it looks as it does above the tiles of Settings"""
    c, tops = card(D / "card.img", {"/Music/A/1.mp3": song(1)}), []
    for i, way in enumerate((SETTINGS, LEAVE, LEAVE + OPEN, PAGE)):
        go(c, way + f"cardout,until:text=Card removed$,wait:60,shot:{D / str(i)}.ppm", NOART=1)
        tops.append((D / f"{i}.ppm").read_bytes()[-128 * 160 * 3:][:128 * 13 * 3])  # the shine of what is below begins there
    assert len(set(tops)) == 1, [t == tops[0] for t in tops]


def works(kind):
    """How much the processor does, and how fast it runs, as far as it is known: the more a song needs the more, and without jumps"""
    c = card(D / "card.img", {"/Music/A/1.mp3": song(1, 60)} if kind == "nothing" else {f"/Music/A/1.{kind}": hard(kind)}, mb=99)
    seen = DOWN * 3 + TURNS + "forget,wait:900,texts," * 12
    got = [re.search(r"\|(\d+)% at (\d+) MHz\|", line) for line in go(c, (MUSIC if kind != "nothing" else "") + PAGE + seen + "gaps:0", DRAW=DRAWS, REDRAW=None).splitlines() if line.startswith("texts ")]
    assert all(got), got
    per, mhz = zip(*((int(m[1]), int(m[2])) for m in got))
    assert all(v in (96, 144, 192) for v in mhz) and 0 < min(per) and max(per) <= 100, (per, mhz)
    return f"{min(per)} to {max(per)} % at {sorted(set(mhz))} MHz"


def new_version():
    """Play leads to the page for new versions, which says to use a computer as long as nothing may be written on the built-in storage; and Back from there to this one.
    As long as there is no new one, nothing speaks of one"""
    there, back = PAGE + "expect:text=Version$,expect:notext=New version," + OPEN, BACK + "wait:900,expect:screen=12,expect:text=Nocturne ,forget,wait:900,expect:text=Battery$," + BACK + "expect:screen=6,expect:on=This player$"
    go("none", there + "until:text=install it with a$," + back)
    sh("truncate", "-s", "32M", D / "places")  # where a new version would be written, in front of the disk: nothing is there yet
    go("none", there + "until:text=copy its file onto the$," + back, BUILTIN=own(D / "own.img", {}), BUILTIN_WRITE=0, PLACES=D / "places")


def waits():
    """While a new version waits, a point of light leads there: beside the sign of the tile System, in the row This player, and at Play on that page, which is called New version then. It is the same
    everywhere to the pixel, in the light or not, and hides nothing. When the card with that version goes, or there is another one, it goes, too. What is said in words, and when: version_test.py"""
    sh("truncate", "-s", "32M", D / "places")
    there = {"BUILTIN": own(D / "own.img", {}), "BUILTIN_WRITE": 0, "PLACES": D / "places"}
    version_test.card_file(D / "new.img", {version_test.FILE: (version_test.update(), 0)})  # somebody was asked about it
    version_test.card_file(D / "old.img", {"x.txt": b"x"})
    shot, places = lambda name: f"wait:900,shot:{D / name}.ppm,", {"tile": (19, 160), "tile lit": (19, 160), "row": (19, 111), "row lit": (19, 111), "Play": (141, 160)}  # rows without what turns
    none = "expect:text=Version$,expect:notext=New version,"
    called = {"new": "expect:text=New version$,", "old": none}
    way = lambda c: (shot(f"{c} tile") + NEXT * 4 + shot(f"{c} tile lit") + OPEN + shot(f"{c} row") + DOWN + shot(f"{c} row lit") + OPEN + "wait:1500," + shot(f"{c} Play")).replace(" ", "_") + called[c]
    go(D / "new.img", SETTINGS + way("new") + "cardout,wait:3600,forget,wait:900," + none + shot("out_Play") + BACK + shot("out_row_lit") + "cardin,wait:4500," + shot("in_row_lit") + OPEN + f"wait:1500,card:{D / 'old.img'},wait:4500,"
       + shot("other_Play") + BACK + shot("other_row_lit"), **there)
    go(D / "old.img", SETTINGS + way("old"), **there)

    def seen(name, place):
        pic, (top, end) = (D / f"{name}_{place.replace(' ', '_')}.ppm").read_bytes()[-128 * 160 * 3:], places[place]
        return {(x, y): tuple(pic[(y * 128 + x) * 3:][:3]) for y in range(top, end) for x in range(128)}

    round_ = [(x, y) for x in range(-7, 7) for y in range(-7, 7) if (2 * x + 1) ** 2 + (2 * y + 1) ** 2 < 144]
    a, b = seen("new", "row"), seen("old", "row")
    changed = [p for p in a if a[p] != b[p]]
    at = [round(sum(p[i] for p in changed) / len(changed) + .5) for i in (0, 1)]
    point = [a[at[0] + x, at[1] + y] for x, y in round_]
    assert max(map(max, point)) > 150 > 60 > min(map(max, point)), "no light in a dark hole"
    for place in places:
        a, b = seen("new", place), seen("old", place)
        is_ = [(x, y) for x, y in a if [a.get((x + i, y + j)) for i, j in round_] == point]
        assert len(is_) == 1, f"{place}: {len(is_)} points of light"
        x, y = is_[0]
        if place != "Play":  # there the words make room
            far = [p for p in a if a[p] != b[p] and max(abs(p[0] + .5 - x), abs(p[1] + .5 - y)) > 10]
            assert not far, f"{place}: something else has changed, {far[:4]}"
        under = [(b if place != "Play" else a)[x + i, y + j] for i, j in round_] if place != "Play" else [a[x - 9, y + j] for j in range(-6, 7)]
        assert all(max(c) - min(c) < 70 for c in zip(*under)), f"{place}: it lies on something"
    for name, place, like in ("out", "Play", "old"), ("out", "row lit", "old"), ("in", "row lit", "new"), ("other", "Play", "old"), ("other", "row lit", "old"):
        assert seen(name, place) == seen(like, place), f"{place}, {name}: not as with the card {like}"


def beside(kind):
    """A song goes on without a gap while the page is open and the ring turns: also one that needs much of the processor, from a slow card, and in headphones"""
    how = {"mp3": {}, "flac": {}, "m4a": {}, "slow card": {"SECTOR": 4000}, "headphones": {"BTPAIRED": 1}}[kind]
    name = kind if kind in ("mp3", "flac", "m4a") else "mp3"
    c = card(D / "card.img", {f"/Music/A/1.{name}": hard(name)}, mb=99)
    start = "next,play,wait:4500,expect:bt=5," + BACK + PREV if kind == "headphones" else ""
    go(c, start + MUSIC + PAGE + (DOWN + "wait:1200,") * 7 + "wait:9000," + OPEN + "wait:900," + BACK + "wait:3000," + BACK * 3 + "expect:playing=1,gaps:0" + (",expect:headphones" if start else ""), DRAW=DRAWS, **how)


DRAWS = 3500  # so many us for 20 rows at 96 MHz: what this page takes on the player, by tools/test_about.py, and a little more

if __name__ == "__main__":
    every([(leaving,), (left, "original", "REBOOT STOCK"), (left, "usb", "USB RECOVERY"), (without_cable,), (parts,), (what_turns,), (level, 0), (level, 1), *((stores, n) for n in SIZES), (nothing_there,), (without_fault,), (told,),
           *((works, k) for k in ("nothing", "mp3", "flac")), (new_version,), (waits,), *((beside, k) for k in ("mp3", "flac", "m4a", "slow card", "headphones"))])
