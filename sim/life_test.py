#!/usr/bin/env python3
"""Everything at once: what a family does with the player, in any order and for weeks. Its card and its built-in storage have a little of
everything: songs of every kind, covers, lyrics, lists, photos, films, books, recordings, and alarms that ring whatever is on the screen
then. A guide goes from one place to the next, by the keys that lead there (those of onebutton_test.py), and there somebody presses whatever
comes to hand. Meanwhile headphones, cables, computers and the battery come and go, cards are pulled out and exchanged, and in some lives the
storages are slow, or fail now and then. Whoever switches the player off switches it on again some time later. Every other one of them reads
another language.

What must never happen: a sanitizer, the watchdog or a check of the simulator has something to say (those of the shell are in shell/main.c:
the light is in its list and in sight, nothing sounds by itself, and more). It records, or starts anew, though nobody wanted that. A storage
is not in order afterwards. A song, a photo, a book or a recording is gone or another one, though nobody has said yes to that. What was
chosen last is forgotten. And every screen and every program has to be reached.

life_test.py [N]...   only these lives; without, all of them
  CUT=1         looks for the shortest script with the same failure, writes it into a file, and says how to run that
  SCRIPT=FILE   does only what stands in that file         SHOW=1     only tells what somebody does in this life
  PART=1/4      a quarter of all                           LIVES=240  so many; ROUNDS=N: N times as many
  SEED=N        others                                     JOBS=N     so many at a time
  KEEP=DIR      leaves there what each said, and its storages
  STORAGES=DIR  what is on the storages at first is kept there, for the next time
Each step stands in the script of its life, so a failure comes back with its number and its SEED."""
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from collections import Counter, namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fat
import onebutton_test as one
from cards import D, card, own, song
from memos_test import marks, wav
from rows import APP
from wakes import BEEPS, BELLS, EVERY, NOCTURNE, RISING, alm, fnv, moment, wake

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "tools"), str(HERE.parent / "os/host")]
import image, kept, mklang, test_book as made  # noqa: E401, E402

SIM, SEED, JOBS = HERE / "sim", int(os.environ.get("SEED", 1)), int(os.environ.get("JOBS", 4))
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "WATCH": "1", "LIFE": "1"}
SCREENS = ["Home", "Music", "Bluetooth", "the headphones", "a recording", "Style", "Settings", "headphones away", "a song's menu",
           "a question", "the radio's screen", "More"]  # shell.h
PLAYING, IN_PROGRAM = 100, 12
PROGRAMS = {number: name for name, number in APP.items()}
NEVER = {"large"}  # so many songs are in large_test.py


# ---------- languages ----------
LANGUAGES = [code for code in image.LANGUAGES if code != "en"]
MEANS = {}  # {what stands on the screen in one of them: the English texts for which it may stand}
for table in mklang.catalogues().values():
    for (_, english), said in table.of.items():
        MEANS.setdefault(said, set()).add(english)
SAID = {english: [english, *(said for said, all_ in MEANS.items() if english in all_)] for english in ("Memo _", "_m")}
SLEEPS = re.compile("|".join(re.escape(said).replace("_", r"\d+") for said in SAID["_m"]))


def means(texts, what):
    """one of these says that, in whatever language"""
    return any(re.search(what, english) for t in texts for english in (t, *MEANS.get(t, ())))


def letters(d):
    """what the player reads its words and letters from. Those of Chinese and Korean are empty, but as wide as they are"""
    font = b"".join(bytes(32) + bytes([14 if c >= 0x2e80 else 8]) for c in range(0x10000))
    Path(d, "system.img").write_bytes(mklang.small_image({
        "UNICODE FON": font, "NOCLETTRART": (HERE.parent / "os/art/letters.art").read_bytes(), "NOCLANG BIN": mklang.make(mklang.Texts())[0]}))


# ---------- what is on the storages ----------

def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", *map(str, a)], check=True)


AAC, VORBIS = ["-c:a", "aac", "-b:a", "96k"], ["-c:a", "libvorbis", "-fflags", "+bitexact"]
KINDS_OF_SONGS = {  # seconds, samples in each, and how
    "Long.m4a": (150, 44100, AAC), "Evening.ogg": (100, 44100, VORBIS), "Clear.flac": (40, 44100, []),
    "Window.wma": (70, 44100, ["-c:a", "wmav2", "-b:a", "96k"]), "Plain.wav": (12, 44100, []), "Stream.aac": (30, 48000, AAC),
    "High.flac": (9, 96000, ["-sample_fmt", "s32"]), "Cover.mp3": (200, 44100, ["-b:a", "96k"]), "short 1.mp3": (3, 44100, []),
    "short 2.ogg": (4, 48000, VORBIS), "short 3.m4a": (2, 22050, AAC), "short 4.wav": (1, 22050, [])}


def songs_of_all_kinds(d):
    got = {}
    for i, (name, (secs, hz, how)) in enumerate(KINDS_OF_SONGS.items()):
        tags = ["-metadata", f"title={name.split('.')[0]}", "-metadata", "artist=The Mill", "-metadata", "album=All kinds"]
        ffmpeg("-f", "lavfi", "-i", f"sine={200 + 40 * i}:beep_factor=5:d={secs}:r={hz}", "-ac", 2, *tags, *how, d / name)
        got[name] = (d / name).read_bytes()
    ffmpeg("-i", d / "Plain.wav", "-c:a", "pcm_s16le", "-t", 9, d / "ape.wav")
    subprocess.run([sys.executable, HERE / "ape.py", d / "ape.wav", d / "Ape.ape", "per=20000"], check=True)
    return {**got, "Ape.ape": (d / "Ape.ape").read_bytes()}


def pictures(d):
    """five photos, and one in every other format"""
    for i, size in enumerate(["320x400", "640x480", "300x300", "900x600", "128x160"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={size}:r=1,hue=h={i * 70}", "-frames:v", 1, d / f"{i}.jpg")
    small = lambda size: ["-vf", f"scale={size}", "-pix_fmt", "bgr24"]  # noqa: E731
    for name, how in {"a.png": [], "a.gif": ["-pix_fmt", "rgb8"], "a.bmp": ["-pix_fmt", "bgr24"], "cover.bmp": small("96:96"),
                      "wall.bmp": small("128:160")}.items():
        ffmpeg("-i", d / "2.jpg", *how, d / name)
    return [(d / f"{i}.jpg").read_bytes() for i in range(5)], lambda name: (d / name).read_bytes()


def film(d, name, secs):
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x160:r=10", "-f", "lavfi", "-i", "sine=330:r=11025", "-t", secs, "-c:v", "mjpeg",
           "-huffman", "default", "-pix_fmt", "yuvj420p", "-q:v", 8, "-c:a", "adpcm_ima_wav", "-ar", 11025, "-ac", 1, d / name)
    return (d / name).read_bytes()


def epub(cover):
    r = random.Random(5)
    chapters = {f"c{i}.xhtml": f"<h1>Chapter {i}</h1>" + "".join(f"<p>{made.prose(r, 6)}</p>" for _ in range(9)) for i in range(1, 7)}
    return made.packed(made.epub(chapters, title="The Old Mill", meta='<meta name="cover" content="y"/>', more={"OEBPS/r.jpg": cover},
                                 nav="".join(f'<li><a href="c{i}.xhtml">Chapter {i}</a></li>' for i in range(1, 7))))


MP3 = {"/Music/Amber/One": 0, "/Music/Amber/Two": 1, "/Music/Amber/Three": 2, "/Music/Birch/Four": 3, "/Music/Birch/Five": 4,
       "/Music/Coral/Six": 5, "/Music/Grove/Seven": 7, "/Music/Grove/Eight": 8}  # the number is the title


def prepare(d):
    """the storages, made once. What onebutton_test.py has is there, in the same places, and more beside it: its ways lead to the same things"""
    letters(d)
    d = D.here.folder = Path(d)
    (photo, picture), kinds, ferry, walk = pictures(d), songs_of_all_kinds(d), film(d, "ferry.avi", 40), film(d, "walk.avi", 15)
    ffmpeg("-f", "lavfi", "-i", "sine=500:r=32000:d=14", "-ac", 1, "-b:a", "64k", "-write_xing", 0, "-map_metadata", -1, d / "memo.mp3")
    files = {
        **{f"{path}.mp3": song(n, 60) for path, n in MP3.items() if n < 7},
        **{f"/Music/{'Coral' if 'short' in name else 'Birch'}/{name}": data for name, data in kinds.items()},
        "/Music/Amber/cover.bmp": picture("cover.bmp"), "/Music/Birch/cover.jpg": photo[2], "/Music/Dust/notes.txt": b"no song",
        "/Music/Amber/One.lrc": b"".join(b"[00:%02d.00]Line %d\n" % (i * 3, i) for i in range(1, 19)),
        "/Music/Evening.m3u8": b"Amber/One.mp3\nBirch/Four.mp3\nCoral/short 1.mp3\n",
        "/Photos/Lakes/First.jpg": photo[0], "/Photos/Lakes/Noon.jpg": photo[1], "/Photos/Lakes/Old.png": picture("a.png"),
        "/Photos/Lakes/Small.gif": picture("a.gif"), "/Photos/Lakes/Torn.jpg": photo[3][:len(photo[3]) // 2],
        "/Photos/Lakes/Wide.bmp": picture("a.bmp"), "/Photos/Third.jpg": photo[2],
        "/Videos/Ferry.avi": ferry, "/Videos/Torn.avi": ferry[:3000] + bytes(3000), "/Videos/Walk.avi": walk,
        "/Books/The Sea Road.txt": one.BOOK, "/Books/Winter Letters.txt": one.BOOK[:9000], "/Books/Zoo of Words.epub": epub(photo[0]),
        "/REC/MEMO0001.WAV": wav(8), "/REC/MEMO0001.MRK": marks(2, 5), "/REC/MEMO0002.WAV": wav(5),
        "/REC/MEMO0004.MP3": (d / "memo.mp3").read_bytes(), "/Papers/plan.zip": bytes(range(256)) * 80, "/Papers/Deep/One more.txt": b"mine"}
    style = b"title = The Mill\naccent = #ff8800\naccent2 = #00ff88\nbackground = #102030\n"
    card(d / "card.img", files, mb=80)
    card(d / "theme.img", {**files, "/Style/theme.txt": style, "/Style/wallpaper.bmp": picture("wall.bmp")}, "exfat", mb=80)
    card(d / "other.img", {"/Music/Elsewhere/Nine.mp3": song(9, 30), "/Music/Elsewhere/Ten.ogg": kinds["short 2.ogg"],
                           "/Photos/Hill.jpg": photo[4], "/Books/Short.txt": one.BOOK[:2000], "/REC/MEMO0001.WAV": wav(4)}, mb=40)
    its = {"/Music/Grove/Seven.mp3": song(7, 60), "/Music/Grove/Eight.mp3": song(8, 25), "/Music/Grove/Ape.ape": kinds["Ape.ape"],
           "/REC/MEMO0003.WAV": wav(6), "/Radio.txt": one.STATIONS, "/Papers/own.zip": bytes(range(256)) * 60,
           "/Photos/Pond.jpg": photo[1], "/Books/Small Tales.txt": one.BOOK[:5000]}
    own(d / "own.img", its, mb=2400, kb=32)  # as the player comes with it
    own(d / "own4.img", its, mb=320, kb=4)  # as a computer makes it anew
    for name, large in ("card", "card.full"), ("own4", "own.full"):  # the same with hardly any room
        subprocess.run(["cp", "--sparse=always", d / f"{name}.img", d / f"{large}.img"], check=True)
        v = fat.Volume(fat.Sparse(d / f"{large}.img"))
        v.check()  # counts the free clusters
        v.add("/Papers/Large.bin", b"large", size=(v.free * v.size - 1_500_000) // v.size * v.size)
        v.settle()


# ---------- what somebody does ----------
Life = namedtuple("Life", "number kind moves env storages alarms language kept")  # kept: what the clock chip has kept of the settings; "" = a new player
KINDS = ["at home", "a computer", "slow", "no card", "faults", "other cards", "read only", "no built-in storage", "an exFAT card",
         "hardly any room", "unreadable places", "an alarm every minute", "the cable is pulled", "the card is pulled", "cuts", "cuts"]
FAULTS = {"faults", "other cards", "unreadable places", "the card is pulled"}  # in these something is cut off or cannot be read
SAVES = re.compile("saved|record|[Ss]etting|alarm|part of|station|bookmark|equalizer|name|[Dd]elete|clock|photo's menu|song's menu|Style|goal|regions|card")
KEYS = dict(down=20, m=12, play=22, next=14, prev=8, back=6, volup=3, voldn=3, hold=3, long=1, fwd=2, rwd=1, power=.5)
LADDER = one.LADDER
UNLOCK = f"ladder:{LADDER['back']},wait:2300,"


def to_the_top(n):
    """the light goes to the first of these, wherever it was"""
    return "unless:sel=0,prev,wait:80," * n


TO_ALARMS = to_the_top(5) + "next,wait:120," * 3 + "play,wait:400," + to_the_top(12) + "next,wait:120," * 6 + "play,wait:900,here"
OFF = "power,wait:600,play,wait:9000"
LAST = ["wait:6000,here", TO_ALARMS, *["back,wait:400"] * 3, "here", OFF, "rest:40", "here", TO_ALARMS, *["back,wait:400"] * 3, OFF]  # a new start


def places():
    """{group: [(name, the keys that lead there from Home)]}. All rows of one list are one group"""
    got = {}
    for name, what in one.START.items():
        way = what["way"]
        needs = {k for k in what if k.isupper() or k in ("card", "own")} - {"CLOCK", "WALK", "BTPAIRED", "WRITE", "SECTOR"}
        if needs or ": " in name or not way.startswith(one.HOME):
            continue
        way = re.sub(r"expect:[^,]*,", "", way[len(one.HOME):])
        way = re.sub(r"until:(?!done)[^,]*,", "wait:900,", way).replace("until:done,", "wait:5000,")  # nobody waits for the end of a search
        if re.search(r"wait:\d{6}", way) or "ladder:" in way.replace("ladder:700,", ""):
            continue
        way = re.sub(r"^((?:next,wait:\d+,){3}play,wait:\d+,)", lambda m: m[1] + to_the_top(12), way)  # More knows where it was, as Home does
        group = "Settings" if name.startswith("the setting") else re.sub(r",? (row|tile|page) \d+$", "", name)
        got.setdefault(group, []).append((name, way))
    got["an EPUB"] = [("an EPUB", got["books"][0][1] + "next,wait:200," * 4 + "play,wait:9000,")]
    return got


PLACES = places()


def pause(r):
    """between two buttons: mostly as somebody presses who sees what is there, sometimes blindly, sometimes only much later"""
    k = r.random()
    return r.randint(60, 300) if k < .55 else r.randint(300, 1500) if k < .86 else r.randint(1500, 6000) if k < .97 else r.randint(6000, 45000)


def press(r, rest):
    """the steps for some button. Play can be held, and so can Next and Previous"""
    key = r.choices(list(KEYS), KEYS.values())[0]
    if key in ("hold", "long"):
        for_ = r.randint(750, 1900) if key == "hold" else r.randint(2050, 4000)
        return f"playflag:{for_},wait:{for_ + r.randint(50, 900)}"
    if key in ("fwd", "rwd"):
        return f"ladder:{LADDER['next' if key == 'fwd' else 'prev']},wait:{r.randint(700, 5000)},ladder:{rest},wait:{r.randint(60, 900)}"
    return f"{key},wait:{pause(r)}"


def happens(r, kind, rest):
    """something beside the buttons: [(after so many moves, the steps)]"""
    later = r.randint(1, 14)
    gone, show = "usb:0,wait:1500", "pc:in,wait:900,pc:show,wait:2500"
    usual = [
        [(0, "btdrop")], [(0, "btcall")], [(0, "btreset")], [(0, "btaway:1"), (later, "btaway:0")],
        [(0, f"battery:{r.choice([745, 755, 770])}"), (later, "battery:800")], [(0, "usb:1,wait:1200"), (later, gone)],
        [(0, f"ladder:{700 if rest == 837 else 837},wait:300")], [(0, f"playflag:{r.randint(100, 3000)},wait:{r.randint(100, 3500)}")],
        [(0, f"ladder:{r.choice(list(LADDER.values()))},wait:{r.randint(200, 3500)},ladder:{rest},wait:300")],
        [(0, f"walk:{r.choice([90, 110, 130])}"), (later + 9, "walk:0")], [(0, f"shake:{r.randint(200, 1500)},wait:300")],
        [(0, f"hold:{r.choice([0, 30, 90, 180, 270])}"), (later, "hold:flat")], [(0, f"wait:{r.choice([33000, 65000, 130000])}")], [(0, "reset")]]
    computer = [
        [(0, "pc:in,wait:1500"), (later, gone)],
        [(0, show), (2, f"pc:touch={r.choice(['card', 'own'])},wait:3000"), (later + 2, "pc:eject,wait:1500"), (later + 3, gone)],
        [(0, show), (1, "pc:read=card,wait:900"), (3, "pc:done,wait:900"), (later + 3, gone)],
        [(0, show), (1, f"pc:{r.choice(['card', 'own'])}=NEW,wait:5000"), (later + 2, "pc:eject,wait:1500"), (later + 3, gone)]]
    cable = [[(0, show), (1, f"pc:{r.choice(['card', 'own'])}=NEW,wait:{r.randint(50, 9000)},{gone}")]]
    pulled = [[(0, f"pull:{r.choice([r.randint(1, 8), r.randint(1, 60)])}"), (later + 9, "pull:0,cardin")]]
    cuts = [[(0, f"cut:{r.choice([r.randint(1, 8), r.randint(1, 60)])}")]]  # the power goes in the middle of that write
    cards = [
        [(0, "cardout"), (later, "cardin")], [(0, f"cardout,wait:{r.randint(100, 9000)},cardin")],
        [(0, "cardout,wait:900,card:OTHER"), (later + 20, "cardout,wait:900,card:CARD")]]
    faults = [
        [(0, f"err:{r.randint(3, 60)}"), (later, "err:0")], [(0, f"once:{r.randint(1, 40)}:{r.randint(1, 4)}")], [(0, f"knock:{r.randint(20, 900)}")],
        [(0, f"gone:{r.randint(4, 900)}")], [(0, f"badsector:{r.randint(3000, 60000)}"), (later + 9, "badsector:0")],
        [(0, f"sys:{r.randint(5, 60)}"), (later, "sys:0")]]
    more = {"a computer": computer * 4, "other cards": cards * 3, "faults": faults * 3, "the cable is pulled": cable * 20, "the card is pulled": pulled * 30,
            "cuts": cuts * 30}
    return r.choice(usual + more.get(kind, []))


def days(r, begin, kind):
    """the moves of this life: twelve places, one after the other, and then home"""
    groups = [g for g in PLACES if kind not in ("cuts", "the card is pulled") or SAVES.search(g)]
    random.Random(f"{SEED} places").shuffle(groups)
    begin %= len(groups)
    rest, moves, due = 837, ["wait:3500"], []  # what the wire of the buttons says while none is down; what is to come: (after so many moves, steps)

    def move(steps):
        moves.append(steps.strip(","))
        for d in [d for d in due if d[0] <= len(moves)]:
            due.remove(d)
            moves.append(d[1])

    for group in (groups + groups)[begin:begin + 12]:
        move("volup,wait:60,voldn,wait:150")  # in the dark the first one only puts on the light
        if r.random() < .3:
            move(f"{UNLOCK}ladder:{rest},wait:600")
        for _ in range(7):
            move("unless:screen=0,back,wait:300")  # Back on the first page goes to what plays
        move(to_the_top(5))
        way = r.choice(PLACES[group])[1]
        for step in re.findall(r"(?:unless:[^,]+,)?[^,]+(?:,wait:\d+)*", way.strip(",")):
            move(step)
        move("here")
        if "ladder:700" in way:
            rest = 700
        if re.search("pc:in|usb:1", way):
            due.append((len(moves) + 25, "usb:0,wait:1200"))
        if kind == "an alarm every minute":
            move(f"second:{r.randint(50, 59)}")
        if kind in ("cuts", "the card is pulled"):  # from here on something is saved
            move(f"{'cut' if kind == 'cuts' else 'cardin,pull'}:{r.randint(1, 12)}")
        for _ in range(r.choice([6, 12, 20, 30, 45])):
            if r.random() >= .07:
                move(press(r, rest))
                continue
            for after, steps in happens(r, kind, rest):
                if re.match("ladder:(700|837)", steps):
                    rest = int(steps[7:10])
                if after:
                    due.append((len(moves) + after, steps))
                else:
                    move(steps)
    quiet = "cut:0,pull:0,err:0,sys:0,badsector:0,cardin,usb:0,btaway:0,battery:800,walk:0,hold:flat,ladder:837,wait:3000"
    return [*moves, *(steps for _, steps in sorted(due)), quiet, "volup,wait:60,voldn,wait:150", UNLOCK + "ladder:837,wait:600",
            *["unless:screen=0,back,wait:400"] * 14, *LAST]


def life(number):
    """everything that happens in this one. It depends on its number and SEED alone; each kind comes to every place, and each quarter, too"""
    r, (many, quarter) = random.Random(f"{SEED} {number}"), divmod(number - 1, 4)
    which = (many + quarter * len(KINDS) // 4) % len(KINDS)
    kind = KINDS[which]
    moves = days(r, (many // len(KINDS) * 4 + quarter + which) * 12, kind)
    day, minute = r.choice([f"2026-12-{r.randint(20, 31)}", "2026-12-31", "2027-02-28", "2028-02-28", "2027-03-27", f"2027-06-{r.randint(10, 30)}"]), \
        r.choice([r.randint(6 * 60, 22 * 60), r.randint(0, 1439), r.randint(1425, 1439)])
    wakes = []
    some = r.randint(1, 2), r.randint(3, 6), r.randint(8, 20)
    for m in range(1, 16) if kind == "an alarm every minute" else some:  # so many minutes later; on that day only, or on each
        (later, at), daily, tune = divmod(minute + m, 1440), r.choice([0, EVERY]), r.choice([0, NOCTURNE, BELLS, RISING, BEEPS])
        wakes.append(wake(f"{at // 60}:{at % 60:02}", days=daily, day=0 if daily else moment(f"{day} 00:00") // 1440 + later, tune=tune,
                          vol=r.randint(4, 24), rise=r.randint(0, 2)))
    env = {"CLOCK": f"{day} {minute // 60:02}:{minute % 60:02}:{r.randint(0, 50):02}", "WALK": "1", "BTPAIRED": str(r.randint(0, 2)),
           "SEED": str(r.randint(1, 10 ** 6)), "REDRAW": "1"}
    if kind in ("a computer", "the cable is pulled"):
        env |= {"PC": "1", "PCAS": r.choice(["linux", "windows", "mac"])}
    if kind == "slow":
        env |= {"WRITE": "60000", "SECTOR": "6000", "SYSREAD": "90000"}
    if kind == "unreadable places":
        env |= {"HOLE": f"{r.randint(3000, 120000)}+{r.choice([1, 8, 200])}", "NANDHOLE": f"{r.randint(3000, 120000)}+{r.choice([1, 8, 200])}"}
    if kind not in ("read only", "no built-in storage"):
        env["BUILTIN_WRITE"] = "0"
    built_in = {"no built-in storage": None, "hardly any room": "own.full"}.get(kind, "own" if number % 3 else "own4")
    storages = {"card": {"no card": None, "an exFAT card": "theme", "hardly any room": "card.full"}.get(kind, "card"), "own": built_in,
                "other": "other" if kind == "other cards" else None}
    language, chosen = LANGUAGES[number % len(LANGUAGES)] if (many + quarter) % 2 else "en", b""
    if language != "en":
        look = r.randrange(kept.NTHEMES) * kept.LEVELS + r.randint(2, 10)
        chosen = struct.pack("<4I", *kept.pack({"language": image.LANGUAGES.index(language), "look": look, "vol": r.randint(4, 20), "clock": r.randint(0, 1)}))
    return Life(number, kind, moves, env, {name: what for name, what in storages.items() if what}, alm(*wakes, wake("5:30", EVERY, on=0)), language, chosen)


# ---------- one of them ----------
NO_BUTTONS = "here", "read", "end"
Seen = namedtuple("Seen", "key ms screen sel dark light texts set app playing rings")  # key: a button; "read", the settings have just been; "end"
Lived = namedtuple("Lived", "seen ends been out code files ours wrong")  # files: {storage: {path: contents}}, ours: those of the system, and the lists


def watched(out):
    """what somebody has before them, before each button; how each start has ended, and where: [(how, where)]; and how often each program was there,
    with a button or without"""
    line, known, seen, ends, been = None, False, [], [], Counter()
    for l in out.splitlines():
        if l.startswith("watch\t"):
            _, key, ms, screen, sel, dark, light, texts, how = l.split("\t")
            line = key, int(ms), int(screen), int(sel), dark == "dark", light.split("|"), texts.split("|"), dict(x.split("=") for x in how.split())
        elif l.startswith("app\t") and line:
            if line[0] != "read" or not known:  # once for each start: they are read again whenever they are saved
                seen.append(Seen(*line, *(int(x) for x in l.split("\t")[1:])))
            known |= line[0] == "read"
        elif l.startswith("life\t"):
            known = False
            ends.append(("cut" if "in the middle of a write" in l else re.match(r"life\t(.*?) at", l)[1], where(seen[-1]) if seen else None))
        elif l.startswith("in\t"):
            been[PROGRAMS[int(l[3:])]] += 1
    return seen, ends, been


def where(s):
    return PROGRAMS[s.app] if s.app >= 0 else "Now playing" if s.screen == PLAYING else "a program goes" if s.screen == IN_PROGRAM else SCREENS[s.screen]


RUBBISH = bytes((i * 2654435769 & 0xFFFFFFFF) >> 24 for i in range(16384))  # sim.c, own_page_goes(): what stands in a page that cannot be read any more


def mended(img, script):
    """gone:N: pages of the built-in storage that cannot be read any more. The two tables have each other: from them a computer gets the twin, and so
    does this image. 1 = one of them was a folder's, with all that was in there"""
    with open(img, "r+b") as f:
        f.seek(0)
        boot = f.read(512)
        sector, first = struct.unpack_from("<H", boot, 11)[0], struct.unpack_from("<H", boot, 14)[0]
        table = struct.unpack_from("<I", boot, 36)[0] * sector
        begin, lost = first * sector, set()
        for page in {int(n) * len(RUBBISH) for n in re.findall(r"gone:(\d+)", script)}:
            f.seek(page)
            if f.read(len(RUBBISH)) != RUBBISH:
                continue  # something was written there since then: it is whole again
            for at in range(page, page + len(RUBBISH), sector):
                twin = at + table if begin <= at < begin + table else at - table if begin + table <= at < begin + 2 * table else 0
                if twin:
                    f.seek(twin)
                    part = f.read(sector)
                    f.seek(at)
                    f.write(part)
                else:
                    lost.add(at)
    v = fat.Volume(fat.opened(img))
    folders = [v.root] + [e.start for e in v.tree() if e.attr & fat.DIR]
    return any(v.at(c) + i in lost for start in folders for c in v.chain(start) for i in range(0, v.size, sector))


def contents(img, ours=False):
    """the files there, or those that the system writes, and all lists. Not the draft of a clip: nobody sees it until it is whole, and the program
    that makes them removes one that a cut has left"""
    v = fat.Volume(fat.opened(img))
    drafts = {e.path for e in v.tree() if e.attr & 6 == 6}  # hidden, and of the system
    system = lambda path: path.split("/")[-1] in one.OURS  # noqa: E731
    return {path: data for path, data in v.files().items()
            if data is not None and path not in drafts and (system(path) or path.endswith(".m3u8") if ours else not system(path))}


def in_order(img, torn, cable, off=True):
    """what is wrong with that storage. torn: power or card went in the middle of a write, or a transfer failed. What was being written then may have
    clusters that belong to nothing, or more than its length says; the second table, which nobody reads, may be a write behind the first; and the number
    of free clusters, which is only a hint, may be an old one. Nothing else. (How many percent of an exFAT card are in use stands in its first
    sector, too. FatFs leaves that as it was, and nobody relies on it.) cable: a computer was interrupted, which writes in an order of its own: so
    the next piece of a folder that has become longer may be missing, and what it was copying may have no clusters, or too few. Nor does a player that
    was cut off once more in the middle of taking them have them all: then somebody else gets them, too. (What was there before is compared by gone().)
    off: it was switched off at last, with enough room: else nobody may know that number. With less than 32 MB (ff.c) it is counted only when
    somebody asks"""
    v = fat.Volume(fat.opened(img))

    allowed = "belongs? to nothing|lost|^free: |two tables differ" + "|chain is broken|behind its end|/Copied " * cable

    def may_be(w):
        more = re.search(r": (\d+) clusters instead of (\d+)$", w)
        return re.search(allowed, w) or (more and int(more[1]) > int(more[2]))

    said = [w for w in v.check() or [] if not w.startswith("in use: ")]
    wrong = [w for w in said if not ((torn or cable) and may_be(w))]
    if v.ex:
        if torn or cable or not shutil.which("fsck.exfat"):
            return wrong
        p = subprocess.run(["fsck.exfat", "-n", img], capture_output=True, text=True, errors="replace")
        return wrong + ([p.stdout[-300:]] if p.returncode else [])
    if cable and said:
        return wrong  # fsck.fat says the same once more, without the names
    p = subprocess.run(["fsck.fat", "-n", *([] if torn or cable else ["-V"]), img], capture_output=True, text=True, errors="replace")
    usual = r"fsck\.fat |.*: \d+ files, |Starting|Leaving filesystem|Checking|Verifying" + "|Free cluster summary uninitialized" * (not off)
    if torn or cable:
        usual += r"|.*FATs differ|.*[Uu]sing first FAT"
        usual += "|.*(Reclaimed|unused cluster|Free cluster summary|Auto-correcting|Dirty bit|Automatically|not properly unmounted)"
        usual += "|/|File size is .* chain length is >|Truncating file"  # the line with the name begins with /
    return wrong + [l.strip() for l in p.stdout.splitlines() if l.strip() and not re.match(usual, l.strip())]


def lived(d, l, moves=None):
    """lets it happen"""
    with tempfile.TemporaryDirectory(dir=d) as t:
        img = {name: f"{t}/{name}.img" for name in l.storages}
        for name, to in img.items():
            subprocess.run(["cp", "--sparse=always", "--reflink=auto", f"{d}/{l.storages[name]}.img", to], check=True)
            if name != "other":
                v = fat.Volume(fat.Sparse(to))
                v.check()
                v.add("/A02OS.ALM", l.alarms)
                v.settle()
        env = {**ENV, **l.env, "SYSTEM": f"{d}/system.img", "KEPT": f"{t}/kept", "BAD": f"{t}/bad.ppm", **({"BUILTIN": img["own"]} if "own" in img else {})}
        if l.kept:
            Path(t, "kept").write_bytes(l.kept)
        moves = l.moves if moves is None else moves
        script = ",".join(moves).replace("=NEW", f"={t}/new.img")
        env["PCMAKES"] = f"'{sys.executable}' '{HERE / 'life_test.py'}' --copies '{d}'"
        for name in "card", "other":
            script = script.replace(f"card:{name.upper()}", f"card:{img.get(name)}")
        try:
            p = subprocess.run([SIM, img.get("card", "none"), script], capture_output=True, timeout=3000, env=env, stdin=subprocess.DEVNULL)
            out, code = (p.stdout + b"\n" + p.stderr).decode(errors="replace"), p.returncode
        except subprocess.TimeoutExpired as e:
            out, code = (e.stdout or b"").decode(errors="replace") + "\nit does not end", 1
        torn = l.kind in FAULTS or bool(re.search(r"^life\t(?!POWER OFF)", out, re.M))
        wrong, files, ours = [], {}, {}
        for name, to in img.items():
            if name == "own" and "gone:" in script and mended(to, script):
                continue  # nobody knows what has been in there
            try:
                off = "\ndone:" not in out and l.kind != "hardly any room"
                wrong += [f"the {name} storage: {w}" for w in in_order(to, torn, CUT_OFF in out, off)]
                files[name], ours[name] = contents(to), contents(to, True)
            except ValueError as e:  # fat.py
                wrong.append(f"the {name} storage: {e}")
                files[name] = {}
        if os.environ.get("KEEP"):
            keep = Path(os.environ["KEEP"]) / f"life{l.number}"
            keep.mkdir(parents=True, exist_ok=True)
            (keep / "said").write_text(out)
            (keep / "script").write_text("\n".join(moves))
            (keep / "how").write_text(f"{l.kind}\n{l.env}\n{l.storages}\n{l.language}\n")
            pictures = [x for x in (f"{t}/bad.ppm", f"{t}/bad.ppm.want.ppm") if os.path.exists(x)]
            subprocess.run(["cp", "--sparse=always", *img.values(), *pictures, keep], check=True)
    return Lived(*watched(out), out, code, files, ours, wrong)


# ---------- what must not happen ----------
YES = "Delete|Format|Replace|Erase|Remove"  # the light is on one of these, and somebody says yes
CHOSEN = "Power off|Restart|Reset|Original system|USB recovery|Goodbye|Update"
BY_ITSELF = {"alarm", "on", "bits", "lock", "records", "guard", "paired"}  # no settings: what the clock chip has, and what goes on just now
CUT_OFF = "\na copy was cut off"  # sim/pcdisk.c
WALK_BITS = 28 + 32  # stepsapp.c: a walk goes on or rests; and somebody has looked at what can be chosen


def called(path):
    """what the player may call it in a question: its file, with and without the ending, each folder that it lies in, and its title"""
    parts = path[1:].split("/")
    stem = re.sub(r"\.\w+$", "", path)
    titles = [f"{MP3[stem]}"] if stem in MP3 else [said.replace("_", f"{int(stem[-4:])}") for said in SAID["Memo _"]] if re.search(r"/MEMO\d{4}$", stem) else \
        ["The Old Mill"] if "Zoo" in stem else []
    return {*parts, *(re.sub(r"\.\w+$", "", p) for p in parts), *titles}


def chooses(s):
    """somebody presses Play or Next, for a moment or longer"""
    return s.key[:4] in ("play", "next") or s.key == f"ladder:{LADDER['next']}"


def wants(s):
    """and that is to begin a recording"""
    return chooses(s) and (where(s) in ("recorder", "mic") or means(s.light, "Record"))


def records_by_itself(l, x):
    """a recording begins where somebody wants one, and soon. One that an alarm has come into goes on after it, or begins then"""
    waits, wanted = False, None
    for a, b in zip(x.seen, x.seen[1:]):
        if wants(a):  # Play says what it is when it is let go: playflag:MS@LATER. "play" stands behind such a hold, for the same moment
            held = sum(map(int, re.findall(r"\d+", a.key))) if a.key.startswith("playflag:") else 0
            wanted = max(wanted or 0, a.ms + held)
        elif a.key == "end" or (wanted and a.ms - wanted > (9000 if l.kind == "slow" else 1500)):
            wanted = None
        rings = "ring" in (where(a), where(b))
        goes_on = rings or {where(a), where(b)} <= {"mic", "a recording", "a program goes"}
        waits = rings and (a.set["records"] == "1" or wanted is not None) or waits and goes_on
        if waits and where(b) == "recorder":
            wanted = b.ms  # that is there for a moment before it goes on
        if a.set["records"] < b.set["records"] and not waits and wanted is None:
            return f"it records from {b.ms} ms on, after {a.key} on {where(a)}: {'|'.join(a.light)} in {'|'.join(a.texts)[:80]}"


def starts_by_itself(x):
    """a new start is what somebody has chosen, or a button that comes while it says goodbye; or the next alarm is due when one is over that has
    switched the player on. Who presses Power and then Play has chosen it, too, if the menu for that comes after both: a slow card"""
    for i, (how, _) in zip((i for i, s in enumerate(x.seen) if s.key == "end"), x.ends):
        last = x.seen[max(i - 8, 0):i + 1]
        chosen = any(s.key == "power" and any(map(chooses, last[n + 1:])) for n, s in enumerate(last))
        if how.startswith("RESTART") and not chosen and not any(where(s) == "ring" or means(s.light + s.texts, CHOSEN) for s in last):
            return f"{how} at {x.seen[i].ms} ms, and nobody wanted that: {[(s.key, where(s), '|'.join(s.texts)) for s in last[-3:]]}"


def settings(s):
    """"?": not known yet, as what Steps has comes from a file of its own"""
    return {k: int(v) & ~WALK_BITS if k == "units" else v for k, v in s.set.items() if k not in BY_ITSELF and v != "?"}


def never_seen(x):
    """after a new start each setting is as it was at some time since the start before: also when the power went while it was saved"""
    had, goals, begun, there = {}, set(), {}, False  # had: each setting, as it was since that start; begun: as it is at first in this one
    for s in x.seen:
        there |= s.key == "read"  # until then the player has the settings of a new one
        for k, v in settings(s).items() if there else ():
            if k not in begun and had.get(k) and v not in (goals if k == "goal" else had[k]):
                return f"{k} is {v} at {s.ms} ms after a new start, which it never was: {' or '.join(sorted(map(str, had[k])))}"
            if k not in begun:
                had[k] = set()
            begun[k] = v
            had[k].add(v)
        goals |= {s.set["goal"]} if there else set()  # one that somebody was still choosing outlives a hard reset, but not the next start
        if s.key == "end":
            there, begun = False, {}


def forgotten(x):
    """what was chosen last is there after a new start, and so are the alarms: the last five times "here" in LAST"""
    here = [s for s in x.seen if s.key == "here"][-5:]
    if len(here) < 5 or any(s.rings for s in here) or [(s.screen, s.app) for s in here[2:4]] != [(0, -1)] * 2:
        return None  # an alarm rings just then, or something else came first
    _, alarms, before, after, then = here
    was, now = settings(before), {**settings(then), **settings(after)}
    # a goal that somebody was still choosing when it began anew stays until the player is switched off
    cut_short = {"goal"} if {"RESET", "cut"} & {how for how, _ in x.ends} else set()
    other = {k: (v, now[k]) for k, v in was.items() if k not in cut_short and now.get(k, v) != v}
    if other:
        return f"after a new start it is another: {other}"
    if not "00:02" <= max(re.findall(r"^life\t.* (\d\d:\d\d):\d\d, the chip", x.out, re.M)[-1:], default="") < "23:57":
        return None  # it was midnight meanwhile, and tomorrow is today
    was, now = ([t for t in s.texts if not SLEEPS.fullmatch(t)] for s in (alarms, then))  # without the sleep timer
    if means(was[:1], "^Alarms$") and was[:1] == now[:1] and was != now:
        return f"other alarms after a new start: {'|'.join(was)} became {'|'.join(now)}"


RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
BITS = [[0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160], [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]]


def unreadable(path, b):
    """what is wrong with this recording, or None"""
    if path.upper().endswith(".WAV"):
        at = b.find(b"data", 12)
        if b[:4] != b"RIFF" or b[8:16] != b"WAVEfmt " or at < 0:
            return "no WAV file"
        said = struct.unpack_from("<I", b, at + 4)[0]
        return None if said == len(b) - at - 8 else f"{len(b)} bytes, and it says {said} of sound"
    at = 10 + sum(c << 7 * (9 - i) for i, c in enumerate(b[6:10], 6)) if b[:3] == b"ID3" else 0
    frames = lost = 0
    while at < len(b) - 4:
        kind, rate, of = b[at + 1] >> 3 & 3, b[at + 2] >> 4, b[at + 2] >> 2 & 3
        if b[at] != 255 or b[at + 1] & 0xe6 != 0xe2 or kind == 1 or rate in (0, 15) or of == 3:
            at, lost = at + 1, lost + 1
            continue
        at += (144 if kind == 3 else 72) * BITS[kind == 3][rate] * 1000 // RATES[kind][of] + (b[at + 2] >> 1 & 1)
        frames += 1
    return None if frames and lost < 2000 else f"{len(b)} bytes, {frames} frames, {lost} bytes that are none"


def recordings(l, x, before):
    """every recording that was ended can be read. When it began anew in the middle of one, the player repairs that as soon as somebody hears it"""
    begun = 0  # so many were cut off, also those that were just beginning, or a minute of a sound
    for i, s in enumerate(x.seen):
        just = any(wants(p) and s.ms - p.ms < 9000 for p in x.seen[max(i - 4, 0):i])
        begun += s.key == "end" and (just or s.set["records"] == "1" or where(s) in ("mic", "pulse"))
    bad = [f"{path} on the {name} storage cannot be read: {unreadable(path, data)}" for name, files in x.files.items() for path, data in files.items()
           if re.fullmatch(r"/REC/.*\.(WAV|MP3)", path, re.I) and data not in before[l.storages[name]].values() and unreadable(path, data)]
    return f"{begun} recordings were cut off, but: {'; '.join(bad)}" if len(bad) > begun else None


def agreed(x):
    """all questions to which somebody has said yes"""
    return [s.texts + s.light for s in x.seen if chooses(s) and means(s.light, YES)]


def emptied(x, name):
    """somebody has had that card formatted. To its own storage the player never does that"""
    return name != "own" and any(chooses(s) and means(s.light, "^Delete all$") for s in x.seen)


def lists_lost(l, x):
    """the alarms can be read, and only as many are gone as somebody has deleted; each list of songs is text"""
    fewer = sum(where(s) == "alarms" and chooses(s) and means(s.light, "Delete") for s in x.seen)
    for name, files in x.ours.items():
        b = files.get("/A02OS.ALM", b"")
        if name == "other" and not b or emptied(x, name):
            continue  # there were none on that card, or are none any more
        if len(b) < 408 or b[:4] != b"ALM1" or struct.unpack_from("<I", b, 404)[0] != fnv(b[:404]):
            return f"the alarms on the {name} storage cannot be read"
        if b[16] < l.alarms[16] - fewer and name != "other":
            return f"{b[16]} alarms on the {name} storage instead of {l.alarms[16]}, and {fewer} were deleted"
        for path, data in files.items():
            if any(data[i:i + 64] in RUBBISH for i in range(0, len(data) - 63, 512)):
                continue  # a part of it lay in a page that cannot be read any more
            if path.endswith(".m3u8") and (b"\0" in data or data.decode(errors="replace").encode() != data):
                return f"{path} on the {name} storage is no list any more"


def ruined(data, now):
    """the same file, but for what cannot be read any more"""
    return len(now) == len(data) and all(now[i:i + 512] == data[i:i + 512] or now[i:i + 512] in RUBBISH for i in range(0, len(data), 512))


def gone(l, x, before):
    there = {data for files in x.files.values() for data in files.values()}
    for name, files in x.files.items():
        for path, data in before[l.storages[name]].items() if not emptied(x, name) else ():
            if path.endswith((".MRK", ".m3u8")) or files.get(path) == data or data in there:
                continue  # marks and lists may be others
            if any(RUBBISH[i:i + 1024] in files.get(path, b"") for i in range(0, len(RUBBISH), 1024)) or any(ruined(data, now) for now in there):
                continue  # a part of it cannot be read any more, here or where somebody has moved it
            if not any(called(path) & set(a) for a in agreed(x)):
                said = ["|".join(a) for a in agreed(x)]
                return f"{path} on the {name} storage is {'another one' if path in files else 'gone'}, and nobody said yes to that, but to: {said[:6]}"


def judge(l, x, before):
    """the first thing that must not have happened, or None"""
    said = re.sub(r"^(watch|app|life|in)\t.*$\n?", "", x.out, flags=re.M)
    if x.code or not re.search("^(done:|POWER OFF$|RESTART$)", said, re.M):
        found = re.search(r"(ERROR: AddressSanitizer[^\n]*|[^\n]*runtime error: [^\n]*|it hangs|the watchdog[^\n]*)", said)
        last = x.seen[-1] if x.seen else None
        at_last = f"; before that {last.key} on {where(last)}, {'|'.join(last.texts)[:80]}" if last else ""
        return (found[1] if found else f"it ended with {x.code}: {said.strip()[-400:] or 'without a word'}") + at_last
    ends = [i for i, s in enumerate(x.seen) if s.key == "end"]
    # that was cut off in the middle, or somebody went to Power off
    formats = any(means(s.texts, "^Formatting") for i in ends for s in x.seen[max(i - 9, 0):i + 1])
    formats |= l.kind in FAULTS | {"cuts"} and emptied(x, "card")
    wrong = [w for w in x.wrong if not (formats and "no file system" in w)]
    if wrong:
        return "; ".join(wrong)[:600]
    other = records_by_itself(l, x) or starts_by_itself(x) or forgotten(x) or gone(l, x, before)
    if not other and not any(means(s.light, "^Reset them$") and chooses(s) for s in x.seen):
        other = lists_lost(l, x) or (l.kind not in FAULTS and never_seen(x))
    if other or l.kind in FAULTS:
        return other  # sound may have gaps then, and a recording may end in the middle
    gaps = sum(int(n) for n in re.findall(r"(\d+) gaps", x.out))
    if gaps and l.kind != "slow":
        return f"{gaps} gaps in the sound: GAPLOG=1 says where"
    return recordings(l, x, before)


def title(l):
    return f"life {l.number}, {l.kind}" + f", {mklang.NAMES[l.language][1]}" * (l.language != "en")


def tell(l, x):
    buttons = sum(s.key not in NO_BUTTONS for s in x.seen)
    rang = sum(a.rings < b.rings for a, b in zip(x.seen, x.seen[1:]))
    return f"{buttons} buttons, {len(x.ends) + 1} starts, {rang} alarms, {len({where(s) for s in x.seen})} places"


def copies(d, image, new):
    """a computer at the cable copies something onto a storage as it is at that moment: new is what it has to become (sim/pcdisk.c). If a copy was cut
    off before, somebody lets the computer put that in order first: else it would take the same free clusters for its files once more"""
    subprocess.run(["cp", "--sparse=always", image, new], check=True)
    try:
        v = fat.Volume(fat.Sparse(new))
    except ValueError:
        return  # formatting was cut off: a computer asks whether it shall do that, and nobody says yes
    if v.check() and not v.ex:
        subprocess.run(["fsck.fat", "-a", new], capture_output=True)
        v = fat.Volume(fat.Sparse(new))
        v.check()
    there = {e.path for e in v.tree()}
    r = random.Random(v.free)
    used = {bytes(e[2:6]) for e in v.raw_dir(v.root, None)}  # in the short names, which have to be new ones, too
    v.count = next(n for n in range(v.free % 50000, 65000) if not any(b"%04X" % (n + i) in used for i in range(1, 5)))
    for name in r.sample(["walk.avi", "0.jpg", "3.jpg", "a.png", "memo.mp3", "short 1.mp3", "Evening.ogg", "High.flac"], r.randint(1, 4)):
        data = (Path(d) / name).read_bytes()
        if len(data) < (v.free - 20) * v.size:
            v.add(next(p for p in (f"/Copied {v.free + i} {name}" for i in range(len(there) + 1)) if p not in there), data)
            v.settle()
            v.check()


def whole(d, number, before):
    l = life(number)
    if os.environ.get("SCRIPT"):  # a shorter one
        l = l._replace(moves=Path(os.environ["SCRIPT"]).read_text().split())
    x = lived(d, l)
    return l, x, judge(l, x, before)


def cut(d, number, before):
    """the shortest way to the same failure: leaves out half of the moves, a quarter, and so on, as long as it stays the same"""
    l, _, why = whole(d, number, before)
    sign = lambda why: re.sub(r"\d+|;.*", "", why or "")[:60]  # noqa: E731
    moves, size = list(l.moves), len(l.moves) // 2
    if not why:
        return print("there is no failure in it")
    with ThreadPoolExecutor(JOBS) as pool:
        while size:
            at = 0
            while at < len(moves):
                tries = [moves[:i] + moves[i + size:] for i in range(at, len(moves), size)][:JOBS]
                same = [sign(judge(l, x, before)) == sign(why) for x in pool.map(lambda m: lived(d, l, m), tries)]
                if True in same:
                    moves = tries[same.index(True)]
                    at += same.index(True) * size
                else:
                    at += len(tries) * size
            print(f"{len(moves)} moves, {size} at a time", file=sys.stderr, flush=True)
            size //= 2
    short = Path(os.environ.get("KEEP", tempfile.gettempdir())) / f"life{number}.short"
    short.write_text("\n".join(moves) + "\n")
    print(f"{title(l)}: {judge(l, lived(d, l, moves), before)}\n{','.join(moves)}\n"
          f"again: SCRIPT={short} SEED={SEED} python3 life_test.py {number}")


def main():
    if sys.argv[1:2] == ["--copies"]:
        return copies(*sys.argv[2:])
    part, parts = (int(x) for x in os.environ.get("PART", "1/1").split("/"))
    lives = int(os.environ.get("LIVES", 240)) * int(os.environ.get("ROUNDS", 1))
    lives = [int(a) for a in sys.argv[1:]] or list(range(part, lives + 1, parts))
    if os.environ.get("SHOW"):
        return print("\n".join("\n".join(life(n).moves) for n in lives))
    subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
    with tempfile.TemporaryDirectory() as d:
        d = os.environ.get("STORAGES", d)
        if not os.path.exists(f"{d}/own.full.img"):
            os.makedirs(d, exist_ok=True)
            prepare(d)
        before = {name: contents(f"{d}/{name}.img") for name in ("card", "theme", "card.full", "other", "own", "own4", "own.full")}
        if os.environ.get("CUT"):
            return cut(d, lives[0], before)
        visits, keys, rang, ended, been, failed = Counter(), Counter(), Counter(), Counter(), Counter(), 0
        with ThreadPoolExecutor(JOBS) as pool:
            for l, x, why in pool.map(lambda n: whole(d, n, before), lives):
                failed += bool(why)
                print(f"FAIL  {title(l)}: {why}\n      again: SEED={SEED} python3 life_test.py {l.number}" if why else
                      f"ok    {title(l)}: {tell(l, x)}", flush=True)
                here = ["a recording" if s.screen == SCREENS.index("a recording") else where(s) for s in x.seen]  # that is there beside its program
                keys.update(h for h, s in zip(here, x.seen) if s.key not in NO_BUTTONS)
                visits.update(b for a, b in zip([None] + here, here) if a != b)
                rang.update(a for a, b in zip(here, here[1:]) if b == "ring" != a)
                ended.update(at for _, at in x.ends)
                been.update(x.been)
    for h in sorted(visits, key=lambda h: -keys[h]):
        print(f"{visits[h]:6} times {h}, {keys[h]} buttons; {rang[h]} times an alarm came, {ended[h]} times a new start")
    print("only for a moment:", ", ".join(f"{h} {been[h]}" for h in been if not visits[h]) or "none")
    missing = [h for h in [*SCREENS, "Now playing", *APP] if not visits[h] and not been[h] and h not in NEVER]
    if missing and not sys.argv[1:]:
        failed += 1
        print(f"FAIL  nobody has been there: {', '.join(missing)}")
    return failed > 0


if __name__ == "__main__":
    sys.exit(main())
