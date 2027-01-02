#!/usr/bin/env python3
"""What a listener waits for with a very large card: 2 TB, 200,000 songs of 6,000 artists, 20,000 songs in one folder, 50,000 photos.
big_test.py [NAME=VALUE]... [part of a scene's name]...
card=FILE = this one, made by big.py with the same numbers, instead of a new one (a new one is small, unless FULL is set: that needs 1.1 GB and
a quarter of a minute), sim=FILE = another simulator, clock=48 = a card that is as quick as most, each=N = for each thing that it has to
write it needs so many microseconds more than the one that was measured (1500), limits=0 = only the table, times=0 = no card takes any time.

Each scene is what somebody does with the buttons. "after" is how long it took until what was asked for was there, "still" the longest time in
which the player worked and neither looked at its buttons nor changed anything on the display: that may not be half a second. A song plays
meanwhile where it says so, and may not have a gap."""
import functools, os, re, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock
import big
import fat
from drive_test import OPEN
from rows import ENTRY, IN_SONG

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "tools"))
import card_notes
import player
OPT = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
ONLY = [a for a in sys.argv[1:] if "=" not in a]
FULL = "FULL" in os.environ
SIM = OPT.get("sim", HERE / "sim")
if "sim" not in OPT:
    subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
SIZES = dict(songs=200000, albums=15000, artists=6000, one=20000) if FULL else dict(songs=16000, albums=2500, artists=1800, one=4000)
for name in ("songs", "albums", "artists", "one"):
    SIZES[name] = int(OPT.get(name, SIZES[name]))
PHOTOS = int(OPT.get("photos", 50000 if FULL else 6000))
STILL = 500  # ms: longer than that nothing may stand still without a sign
# Microseconds until a card has found something, and for each sector then, as measured on the player: with a clock of 48 MHz, and with the 24 for those that
# cannot do that. CPU: the time of the player's processor (sim.c)
CLOCK = {"24": ("285", "44"), "48": ("225", "23")}[OPT.get("clock", "24")]
TIMES = dict(SECTOR=CLOCK[0], SECTORS=CLOCK[1], WRITE="60", EACH=OPT.get("each", "1500"), CPU="140") if OPT.get("times", "1") == "1" else {}
W = "wait:150,"
SINGLES = "All my singles"


PLUGGED = "ladder:700,until:light,until:text=Nocturne$,wait:3000,"  # with headphones in


def start(page="music"):
    """From switching on to a page that is reached from Home, with nothing remembered yet"""
    s = PLUGGED
    if page == "home":
        return s
    if page == "music":
        return s + "play,until:text=Music$,wait:1500,"
    return s + ("next," + W) * 3 + "play,wait:300,expect:screen=11," + ("next," + W) * ENTRY[page] + "play,wait:300,expect:screen=12,"


def scenes(card):
    """name: (steps from "forget" on it counts, does a song play meanwhile, the marks for what the simulator shows)"""
    long = [p for p in card if p.endswith(".wav") and SINGLES not in p and card[p][5]]
    far = long[len(long) * 2 // 3]
    last = max(p for p in long if p.rsplit("/", 1)[0] != far.rsplit("/", 1)[0] and card.get(p) and p == max(q for q in long if q.rsplit("/", 1)[0] == p.rsplit("/", 1)[0])) if len(long) < 3000 else long[-1]
    order = lambda p: [(0, int(x), "") if x.isdigit() else (1, 0, x.upper()) for x in re.split(r"(\d+)", p) if x]
    near = sorted((p for p in card if SINGLES in p), key=order)
    one = next(a for a, b, c in zip(near, near[1:], near[2:]) if all(p.endswith(".wav") and p.isascii() for p in (a, b, c)))  # three in a row that have some sound
    play = lambda path: f"queue:0={path},until:wired,wait:1500,"
    to_menu = "m,until:screen=8,wait:300,"
    menu = to_menu + ("down," + W) * IN_SONG["folder"]
    here = lambda path: play(path) + menu + "play,until:screen=1,wait:4000,"
    beside_it = lambda path, d: here(path) + d + ",wait:300,play,wait:9000,"  # no queue any more: now its folder plays
    page = lambda name: start("home") + ("next," + W) * 3 + "play,wait:300,expect:screen=11," + ("next," + W) * ENTRY[name]
    beside = play(far) + "back,wait:1500,"
    singles = f"play,until:text={SINGLES}$,"
    row = lambda n: "next,wait:300," + ("down," + W) * n + "play,"
    into = start("files") + "play,until:text=Music$,wait:2000,"  # the card's own folder in Files
    card_page = start("home") + ("next," + W) * 5 + "play,wait:300," + ("next," + W) * 3 + "play,wait:300,down,wait:150,play,wait:3000,"
    return {
        "switched on: Home": ("forget,until:light,until:text=Nocturne$,took:Home,wait:2500,", 0),
        "switched on: the last song goes on": (start("home") + here(one) + "play,until:wired,wait:14000,power,wait:900,play,wait:9000,off:5,until:light,until:text=Nocturne$,wait:1500,forget,play,until:speaker,took:sound,wait:3000,", 0),
        "Music": (start("home") + "forget,play,until:text=Music$,took:open,wait:2500,", 0),
        "..its last row": (start() + "forget,m,wait:4000,", 0),
        "..the next letter": (start() + "forget," + "next,wait:2500," * 4, 0),
        "Music, beside a song": (start("home") + beside + "back,wait:1500,forget,play,wait:3000,m,wait:4000,m,wait:4000,", 1),
        "an artist, tiles with covers": (start("home") + play(far) + menu + "play,until:screen=1,wait:2000,forget,back,until:covers,took:all covers,wait:500,", 1),
        f"a folder of {SIZES['one']} songs": (start() + "forget," + singles + "took:open,wait:2500,", 0),
        "..to its last row": (start() + singles + "wait:4000,forget,m,wait:9000,", 0),
        "..the first sound of a song": (start() + singles + "wait:4000,forget,play,until:wired,took:sound,", 0),
        "..Next: silence until the next song": (start("home") + beside_it(one, "down") + "forget,next,wait:300,until:wired,took:sound,", 0),
        "..Previous": (start("home") + beside_it(one, "down") + "prev,wait:300,until:wired,forget,prev,wait:300,until:wired,took:sound,", 0),
        "..Next, shuffled": (start("home") + beside_it(one, "down") + "m,until:screen=8,wait:300,play,wait:300,back,wait:300,forget,next,wait:300,until:wired,took:sound,", 0),
        "..Back to its list": (start("home") + beside_it(one, "down") + "forget,back,wait:9000,", 0),
        "Next at the end of an album": (start("home") + beside_it(last, "volup") + "next,wait:6000,forget,next,wait:300,until:wired,took:sound,", 0),
        "Show in folder": (start("home") + play(far) + menu + "forget,play,until:screen=1,took:there,wait:3000,", 1),
        "M: the song's menu": (start("home") + play(far) + "wait:6000,forget,m,until:screen=8,took:menu,wait:3000,", 1),
        "a favorite": (start("home") + play(far) + to_menu + ("down," + W) * IN_SONG["favourite"] + "forget,play,wait:6000,", 1),
        "Files: Music": (into + "forget,play,wait:9000,m,wait:9000,", 0),
        f"Files: a folder of {SIZES['one']} songs": (into + "play,wait:9000,forget,play,wait:9000,m,wait:9000,", 0),
        "Files: both, beside a song": (into + play(far) + "back,wait:3000,forget,play,wait:9000,play,wait:9000,m,wait:9000,", 1),
        "Files: what is in Music": (into + "forget," + row(5) + "wait:60000,texts,", 0),
        "Files: a copy of a song from there": (into + "play,wait:9000,play,wait:9000," + row(1) + "wait:600,play,wait:9000,back,wait:9000,back,wait:9000,m,wait:300,forget,play,until:text=Copied,took:copied,wait:500,", 0),
        "Files: a new name for a song, beside another": (into + play(far) + "back,wait:3000,play,wait:9000,play,wait:9000," + row(3) + "until:text=New name$,m,wait:150," + "next,wait:150," * 7 + "play,wait:300," + "down,wait:150," * 3
                                                         + "forget,play,until:text=Menu$,took:named,wait:6000,", 1),
        "Files: a song from there is deleted": (into + "play,wait:9000,play,wait:9000," + row(4) + "until:text=Keep it$,wait:200,down,wait:200,forget,play,until:text=Deleted,took:gone,wait:6000,", 0),
        "Photos": (page("photos") + "forget,play,wait:9000,", 0),
        "Photos, beside a song": (page("photos") + "play,wait:3000," + play(far) + "back,wait:3000,forget,play,wait:9000,down,wait:3000,m,wait:3000,", 1),
        "Videos": (page("videos") + "forget,play,wait:9000,", 0),
        "Books": (page("books") + "forget,play,wait:9000,", 0),
        "Find music": (page("library") + "forget,play,wait:9000,", 0),
        "Find music, beside a song": (page("library") + play(far) + "back,wait:3000,forget,play,wait:60000,", 1),
        "Check card": (card_page + "down,wait:300,forget,play,until:text=The card is,took:checked,", 0),
        "Format card": (card_page + "down,wait:300,down,wait:300,play,wait:600,down,wait:300,forget,play,until:text=Formatted,took:formatted,", 0),
        "the first seconds of a song": (start("home") + play(far).replace("wait:1500", "forget,wait:6000"), 1),
        f"a playlist of {SIZES['songs'] // 10} songs": (start() + "m,wait:4000,m,wait:400,m,wait:400,forget,play,until:text=Everything$,took:open,wait:4000,", 0),
        "..to its last page": (start() + "m,wait:4000,m,wait:400,m,wait:400,play,until:text=Everything$,wait:4000,forget,m,wait:9000,", 0),
        "..the first sound of a song in it": (start() + "m,wait:4000,m,wait:400,m,wait:400,play,until:text=Everything$,wait:4000,m,wait:9000,m,wait:300,m,wait:300,m,wait:300,forget,play,until:wired,took:sound,", 0),
        "..Next: silence until the next song in it": (start() + "m,wait:4000,m,wait:400,m,wait:400,play,until:text=Everything$,wait:4000,m,wait:9000,m,wait:300,m,wait:300,m,wait:300,play,until:wired,forget,next,wait:300,until:wired,took:sound,", 0),
        f"a playlist of all {SIZES['songs']} songs": (start() + "m,wait:4000,m,wait:400,m,wait:400,m,wait:400,forget,play,until:text=All of it$,took:open,wait:4000,", 0),
    }


def run(img, name, steps, env):
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
        t = time.time()
        r = subprocess.run([str(SIM), str(img), steps + "forget,state"], capture_output=True, text=True, errors="replace",
                           env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "STARE": "1", "GAPLOG": "1", "OVER": f"{d}/over", **TIMES, **env})
        return name, r.returncode, r.stdout + r.stderr, time.time() - t


def chosen_of(all_):
    return {n: v for n, v in all_.items() if not ONLY or any(o in n for o in ONLY)}


def other_cards(d):
    """Cards of other kinds. Nobody may have to wait for long, and a song that plays goes on:
    - From Home to a song, and on to the next one twelve seconds later: then at the latest the player writes for the first time since it was switched on. What is
      free says only the card's table, and that is long. FAT32 has a note where to look, but not every device keeps it in order: there may be none, or one from the
      time when the card was empty. exFAT has a short one, which is gone through twice here: to count what is free, and to find something.
    - A photo becomes the wallpaper, which needs a folder that is not there yet. A new one has to be wiped, and with clusters of 512 KB that are a thousand sectors.
    - Copy files makes four of them on an empty card. The note of that may be from the time when it was full."""
    bad = 0
    first = ("the first write", start("home") + "forget,play,until:text=Music$,wait:1500,play,until:text=Alpha$,wait:1500,play,until:wired,wait:12000,next,wait:300,until:wired,took:sound,wait:6000,", 0, 1000)
    folder = ("a new folder", start("photos") + "queue:0=/Music/An album/Alpha.wav,until:wired,wait:1500,back,wait:3000,play,wait:3000,m,wait:600," + ("down," + W) * 5
              + "forget,play,until:text=On$,took:set,wait:3000,", 1, 2000)
    cable = ("Copy files", "wait:3500," + "forget,play,".join(OPEN.rsplit("play,", 1)) + "until:screen=12,took:there,wait:1000,", 0, 5000, {"USB": "1"})
    for card, (fs, size, cluster, percent, *scene) in {
            "FAT32 2 TB, half full": ("fat32", 2000, 32, 50, *first), "FAT32 2 TB, nearly full": ("fat32", 2000, 32, 99, *first),
            "FAT32 512 GB, half full": ("fat32", 512, 32, 50, *first), "exFAT 2 TB, nearly full": ("exfat", 2000, 128, 99, *first[:3], 2000),
            "exFAT 2 TB, as it is sold": ("exfat", 2000, 512, 1, *folder), "exFAT 2 TB, empty": ("exfat", 2000, 512, 0, *cable),
            "exFAT 512 GB, empty": ("exfat", 512, 256, 0, *cable), "FAT32 2 TB, empty": ("fat32", 2000, 32, 0, *cable), "FAT32 512 GB, empty": ("fat32", 512, 32, 0, *cable)}.items():
        what, *scene = scene
        names = chosen_of({f"{card}{note}: {what}": note for note in ("", ", without a note", ", with a wrong note")[:3 if fs == "fat32" else 1]})
        if not names:
            continue
        c = big.Card(f"{d}/other.img", size * 10**9, cluster, fs, 8192)
        big.others(c, c.sectors * 512 * percent // 100)  # first of all, so that the songs, too, lie behind 2^31 sectors
        if percent:
            for i, name in enumerate(("Alpha", "Bravo"), 1):
                c.add(f"/Music/An album/{name}.wav", lambda i=i, name=name: big.song(0, name, "Somebody", "", "An album", "", i, 0))
            c.add("/Photos/A.jpg", big.picture(64, 48))
        c.write()
        for name, note in names.items():
            if fs == "fat32":  # how many clusters are free, and which one was taken last
                with open(c.path, "r+b") as f:
                    f.seek((c.first + 1) * 512 + 488)
                    f.write(struct.pack("<II", *{"": (c.free // c.csize, c.next - 1), ", without a note": (0xFFFFFFFF, 0xFFFFFFFF)}.get(note, (c.free // c.csize, 2) if percent else (0, c.clusters + 1))))
            bad += table(c.path, {name: scene})
        c.path.unlink()
    return bad


# ---------- tools/player.py try card: the player measures the card that is in it ----------

ASKED = {  # what the player says when it is asked before that; whether this computer has its drives; what somebody answers; what comes of it
    "yes": ({}, 0, "yes", ""), "only Enter": ({}, 0, "", "Nothing was done"), "an older version": ({"card": 0}, 0, "yes", "too old"),
    "no card": ({"mount": 2, "sectors": 0}, 0, "yes", "no card"), "one that is locked": ({"mount": 1}, 0, "yes", "locked"),
    "its drives are here": ({}, 2, "yes", "drives")}


class Runs:
    """a player that runs, with a card of 2 TB in it"""
    def __init__(self, is_): self.is_ = {"magic": 0x4E4F4354, "card": 77, "sectors": 3907029167, "mount": 1 << 16 | 1, **is_}
    def words(self, at, n): return [self.is_.get(f, 0) for f in player.FIELDS]
    def close(self): pass


def asks():
    """somebody has to say first that it is the right card, and with one that the player would refuse nothing even begins"""
    bad = 0
    for name, (is_, drives, answer, says) in ASKED.items():
        with (mock.patch.object(player, "running", lambda: Runs(is_)), mock.patch.object(player.usb, "shows", lambda: drives),
              mock.patch("builtins.input", lambda _: answer), mock.patch("builtins.print")):
            try:
                got = player.asked()
            except player.Problem as e:
                got = str(e)
        good = says in got if says else got == (77, 3907029167)
        bad += not good
        print(f"{'ok  ' if good else 'FAIL'}  measured: asked first, {name}" + ("" if good else f": {got}"), flush=True)
    return bad


EMPTY = {"/Music/A.wav": b"a" * 9000}
USED = {**EMPTY, "/Other.bin": (1 << 32) - 1}
OURS = {"/A02TRY.TMP": b"x" * 9000, "/A02TRY/A02TRY.TMP": b"y" * 99000}  # of a trial that was cut short
MEASURED = {  # kind, GB and sectors in a cluster; what is on it; what the player says if not that all went well; what happens before
    "exFAT 2 TB": (("exfat", 2000, 512), EMPTY, ""), "exFAT 64 GB": (("exfat", 64, 256), USED, ""),
    "FAT32 512 GB": (("fat32", 512, 64), USED, ""), "FAT32 16 GB": (("fat32", 16, 64), EMPTY, ""),
    "one that was cut short before": (("exfat", 64, 256), {**EMPTY, **OURS}, ""),
    "a folder of that name": (("exfat", 64, 256), {**EMPTY, **OURS, "/A02TRY/Mine.txt": b"mine"}, "not from a trial"),
    "a file of that name": (("fat32", 16, 64), {**EMPTY, "/A02TRY": b"mine"}, "not from a trial"),
    "another card": (("exfat", 64, 256), EMPTY, "not the card"), "a locked card": (("exfat", 64, 256), EMPTY, "locked", "readonly:2,"),
    "a computer had the drives until then": (("exfat", 64, 256), EMPTY, "", OPEN),
    "pulled out in the middle": (("exfat", 64, 256), EMPTY, "IT FAILED", "pull:40,")}


def measure(d, c, other=0, before=""):
    """what the computer prints afterwards. other: it is not the card that was in when somebody was asked"""
    steps, words, _ = player.trial(["card", "20" if before == OPEN else "3"])
    number = functools.reduce(lambda n, letter: (n * 31 + ord(letter)) & 0xFFFFFFFF, str(c.path), 0)  # sd_id in sim.c
    last = struct.unpack("<4H", struct.pack("<2I", number ^ other, c.sectors))
    listed = ",".join(map(str, (0, *steps, *[0] * (player.STEPS - len(steps) - 4), *last)))
    notes = Path(f"{d}/notes")
    notes.unlink(missing_ok=True)
    r = subprocess.run([str(SIM), str(c.path), before + "usb:1,wait:90000"], capture_output=True, text=True, errors="replace",
                       env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "TRIAL": listed, "STORES": str(words), "NOTES": str(notes), "USB": "1", **TIMES})
    memory = notes.read_bytes() if notes.exists() else b""
    raw = card_notes.fetch(lambda at, n: memory[at - card_notes.FROM:][:n])
    return card_notes.text(raw) if raw else (r.stdout + r.stderr)[-400:]


def measured(d):
    """It takes away again what it has put there, and counts the same free space. Nothing at all is done with a card that is not the one it was asked for, or
    may not be written, and nothing is lost that has the same name"""
    bad = 0
    for name, ((kind, size, cluster), files, says, *before) in MEASURED.items():
        if ONLY and not any(o in f"measured: {name}" for o in ONLY):
            continue
        c = big.Card(f"{d}/measured.img", size * 10**9, cluster, kind, 8192)
        for path, is_ in files.items():
            c.add(path, is_) if isinstance(is_, bytes) else c.add(path, size=is_)
        c.write()
        volume = lambda: fat.Volume(fat.opened(c.path))
        there = lambda: {e.path: (e.size, e.time) for e in volume().tree() if not e.path.startswith(("/A02OS", "/A02BK"))}
        was = there()
        text = measure(d, c, name == "another card", *before)
        now, others = there(), lambda files: {k: v for k, v in files.items() if k not in {*OURS, "/A02TRY"}}
        good = others(now) == others(was) and says in text
        if "FAILED" not in says:  # one that was pulled out may have our files, and clusters that are nobody's
            good = good and not OURS.keys() & now.keys() and ("/A02TRY" in now) == ("not from" in says) and not volume().check()
            good = good and ("NOTHING WAS DONE" in text if says else "as before" in text and "nothing of it is left" in text)
        bad += not good
        print(f"{'ok  ' if good else 'FAIL'}  measured: {name}", flush=True)
        if not good or "SHOW" in os.environ:
            print(text, sorted(was.items()), sorted(now.items()), volume().check()[:5], sep="\n", flush=True)
        c.path.unlink()
    return bad


def table(img, chosen):
    """chosen: as in scenes(); how long it may work in a row, if that counts; and what else the simulator has to know"""
    bad = 0
    marked = lambda steps: "forget,took:MARK,".join(steps.rsplit("forget,", 1))
    with ThreadPoolExecutor(int(os.environ.get("TESTS", "2"))) as pool:
        for name, code, out, took in pool.map(lambda n: run(img, n, marked(chosen[n][0]), *(chosen[n][3:] or [{}])), chosen):
            out_of = out.rpartition("MARK: ")[2]
            after = [int(m) for m in re.findall(r"^[^:\n]+: (\d+) ms$", out_of, re.M)]
            seen = [(int(a), int(b)) for a, b in re.findall(r"^\w+: busy for (\d+) ms, nothing to be seen for (\d+) ms$", out_of, re.M)]
            silent = [int(m) for m in re.findall(r"^silent for (\d+) ms$", out_of, re.M)]
            if "MARK: 0 ms" not in out:  # what is told first is about the time before
                seen = seen[1:]
            still, busy = max((s for _, s in seen), default=0), max((b for b, _ in seen), default=0)
            most = chosen[name][2] if len(chosen[name]) > 2 else 1 << 30
            wrong = code or (chosen[name][1] and silent) or (OPT.get("limits", "1") == "1" and (still >= STILL or busy >= most))
            bad += bool(wrong)
            col = lambda ms: f"{ms / 1000:8.2f}s" if ms else " " * 9
            print(f"{'FAIL' if wrong else 'ok  '}  {name:55}{col(after and after[-1])}{col(still)}{col(busy)}{col(max(silent, default=0))}" + (f"   {len(silent)} times" if len(silent) > 1 else "")
                  + (f"   {took:.0f} s here" if took > 20 else "") + ("\n      " + "\n      ".join(out.strip().splitlines()[-3:]) if code or "SHOW" in os.environ else ""), flush=True)
    return bad


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
        img = OPT.get("card", f"{d}/card.img")
        chosen = chosen_of(scenes({p + big.ending(is_[-1]): is_ for p, *is_ in big.collection(**SIZES)}))
        if chosen and "card" not in OPT:
            big.whole(big.Card(img, cluster=512), PHOTOS, other=0 if FULL else 1300 * 10**9, **SIZES)  # as a card of 2 TB is sold, and more than half full
        print(f"{'':61}{'after':>9}{'still':>9}{'busy':>9}{'silent':>9}")
        wrong = table(img, chosen) + other_cards(d) + (asks() if not ONLY or any(o in "measured: " for o in ONLY) else 0) + measured(d)
    print(f"{wrong} FAILED" if wrong else "all as it should be")
    sys.exit(bool(wrong))
