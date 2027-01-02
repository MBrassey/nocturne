#!/usr/bin/env python3
"""What the player still knows after it was switched off: with a card, without one, and when the two disagree."""
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(1, str(Path(__file__).resolve().parent.parent / "tools"))
import kept as keep
from rows import ENTRY, ROW
from storage import LEVELS

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "REDRAW": "1"}
HZ = 22050
SEED = int(os.environ.get("SEED", 1))


def sh(*a):
    subprocess.run([str(x) for x in a], check=True, stdout=subprocess.DEVNULL, env=ENV)


def wav(name, secs):
    n = HZ * 2 * secs
    p = D / name
    p.write_bytes(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, HZ, 2 * HZ, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
    return p


def image(path, *songs, sector=512):
    """a new storage: songs as (host file, path)"""
    path.unlink(missing_ok=True)
    sh("truncate", "-s", "200M", path)
    sh("mkfs.fat", "-F", "32", "-S", sector, path)
    for src, dst in songs:
        for i, c in enumerate(dst):
            if c == "/":
                subprocess.run(["mmd", "-i", path, "-D", "s", "::" + dst[:i]], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, input=b"")
        sh("mcopy", "-i", path, src, "::" + dst)
    sh("fallocate", "-d", path)  # the songs are silent: without holes these storages would take some gigabytes
    return path


class Player:
    """one player: its built-in storage, the card in it, and its four registers"""

    def __init__(self, name, *songs, writes=None):
        self.name, self.card, self.writes = name, "none", {} if writes is None else {"BUILTIN_WRITE": str(writes)}
        self.own = image(D / f"{name}.own", *songs, sector=1024) if songs else None
        self.kept = D / f"{name}.kept"

    def on(self, steps, start=3500, **more):
        env = {**ENV, **self.writes, **more, "KEPT": str(self.kept), **({"BUILTIN": str(self.own)} if self.own else {})}
        p = subprocess.run([SIM, self.card, f"wait:{start}," + steps], capture_output=True, text=True, env=env)
        assert not p.returncode, (p.stdout + p.stderr)[-500:]
        return p.stdout


LONG, SHORT = wav("long.wav", 3000), wav("short.wav", 3)
W = "wait:900,"
OFF = "power,wait:900,play,wait:3000"  # Power off is the first entry
BACK = "back,wait:300,"
WAKE = "voldn,volup,wait:300,"
HOME = WAKE + BACK * 3 + "expect:screen=0,"  # from a song in a folder
SETTINGS = "next,wait:120," * 5 + "play,wait:300,expect:screen=6,"
DOWN = "down,wait:120,"
OWN = [(LONG, "Music/Night drive/Long.wav"), (SHORT, "Music/Night drive/Short.wav"), (SHORT, "Music/B/x.wav")]
SONG = "play,wait:400,next,wait:300,play,wait:400,play,wait:400,expect:screen=100,expect:text=Long,"  # B, Night drive


def off(out):
    assert "POWER OFF" in out, out[-300:]


def without_card():
    """volume, order, style and the song with its time, all without a card"""
    p = Player("without", *OWN)
    off(p.on(SONG + "volup," * 5 + "wait:100000," + HOME + SETTINGS + DOWN * ROW["shuffle"] + "play,wait:200," + DOWN * (ROW["repeat"] - ROW["shuffle"]) + "play,wait:200,play,wait:200," + DOWN * (ROW["tone"] - ROW["repeat"]) + "play,wait:200," * 3 + BACK + OFF))
    p.on("expect:screen=0,expect:text=Long,expect:playing=0,volup,wait:300,expect:text=18$,play,wait:1500,expect:screen=100,expect:text=1:4,"
         + BACK + "expect:screen=0," + "next,wait:120," * 3 + "play,wait:300,expect:screen=6," + DOWN * ROW["shuffle"] + "expect:text=On$,expect:text=One,expect:text=Pop$")


def deep_song():
    """..and a song that lies as deep as a computer puts it: folders in each other"""
    p = Player("deep", (LONG, "Music/" + "".join(f"{n}/" for n in range(LEVELS)) + "Long.wav"))
    off(p.on("play,wait:400," * (LEVELS + 2) + "expect:screen=100,expect:text=Long,wait:20000," + WAKE + BACK * (LEVELS + 2) + "expect:screen=0," + OFF))
    p.on("expect:screen=0,expect:text=Long,expect:playing=0,play,wait:1500,expect:screen=100,expect:text=0:2")


EMPTY = bytes(16)  # the registers after an empty battery


def in_itself():
    """the player's own storage holds the settings, even when the battery was empty"""
    p = Player("itself", *OWN, writes=0)
    off(p.on(SONG + "volup," * 5 + "wait:20000," + HOME + OFF))
    p.kept.write_bytes(EMPTY)
    p.on("expect:text=Long,volup,wait:300,expect:text=18$,play,wait:1500,expect:screen=100,expect:text=0:")
    sh("fsck.fat", "-n", p.own)


def any_card():
    """..whatever card comes and goes, and a card's older settings are taken over once"""
    p = Player("anycard", *OWN, writes=0)
    p.card = image(D / "anycard.card", (SHORT, "Music/Card/y.wav"))
    p.writes = {}  # an earlier version saves to the card
    off(p.on("volup," * 6 + "wait:300," + OFF))
    p.writes = {"BUILTIN_WRITE": "0"}
    p.kept.write_bytes(EMPTY)
    off(p.on(OFF))  # nothing was changed, and yet it is in the player now
    p.kept.write_bytes(EMPTY)
    p.card = "none"
    off(p.on("volup,wait:300,expect:text=19$," + OFF))
    p.kept.write_bytes(EMPTY)
    off(p.on("volup,wait:300,expect:text=20$," + OFF))
    p.kept.write_bytes(EMPTY)
    p.card = D / "anycard.card"
    p.on("volup,wait:300,expect:text=21$")


def closes(card, nth):
    """the nth write fails, and none is possible any more: one new start, and what was changed is still known, also if a card has
    taken it"""
    p = Player(f"closes{card}{nth}", *OWN, writes=0)
    if card:
        p.card = image(D / f"closes{nth}.card", (SHORT, "Music/Card/y.wav"))
    off(p.on("volup," * 3 + "wait:300," + OFF))
    p.writes = {"BUILTIN_WRITE": str(nth)}
    save = "play,wait:300,expect:screen=6,play,wait:300," + BACK + "wait:3000,"  # that is one write
    out = p.on("volup," * (4 - nth) + "wait:300," + HOME + "next,wait:120," * 5 + save + ("volup,wait:300," + HOME + save) * (nth - 1) + "wait:40000,")
    assert "for the storage, in the dark" in out, out[-300:]
    p.writes = {"BUILTIN_WRITE": "0"}
    p.on("volup,wait:300,expect:text=19$")


def step(seconds):
    """the time comes back to within a step, however far into the song"""
    p = Player(f"step{seconds}", *OWN)
    for again in range(2):  # again from the restored place: it must not wander off
        off(p.on(("play,wait:1500,expect:screen=100," if again else SONG) + f"wait:{seconds * 500}," + (WAKE + BACK if again else HOME) + "expect:screen=0," + OFF))
    out = p.on("play,wait:2000,expect:screen=100,state")
    at = int(re.search(r"(\d+) of 3000 s", out)[1])
    assert abs(at - seconds) <= (40 if seconds > 2047 else 12), (at, seconds)


def early_play():
    """Play pressed while the startup sound is heard and the storage still being read"""
    p = zebra("early")
    off(p.on(STRIPES + HOME + OFF))
    for start in (1200, 1700, 2200, 2700):
        p.on("play,wait:2500,expect:screen=100,expect:text=Stripes,expect:speaker", start, SECTOR="10000")


def left_alone():
    """switched itself off during a pause: the song goes on where it was, and the setting is still there"""
    p = Player("alone", *OWN)
    off(p.on(SONG + "wait:100000," + HOME + SETTINGS + DOWN * ROW["idle"] + "play,wait:300," * 3 + "expect:text=10 min$," + BACK * 3 + "expect:screen=100,play,wait:300,expect:quiet,wait:602000"))
    p.on("expect:text=Long,expect:playing=0," + "next,wait:120," * 3 + "play,wait:300,expect:screen=6," + DOWN * ROW["idle"] + "expect:text=10 min$," + BACK * 2 + "prev,wait:120," * 3 + "play,wait:1500,expect:screen=100,expect:text=1:4")


def empty_battery():
    """nothing in the registers: the defaults, and nothing to go on with"""
    p = Player("empty", *OWN)
    p.on("expect:text=Choose a song,volup,wait:300,expect:text=13$")


def damaged():
    """a single wrong bit anywhere is noticed"""
    p = Player("damaged", *OWN)
    off(p.on(SONG + "volup," * 5 + "wait:20000," + HOME + OFF))
    good = p.kept.read_bytes()
    for bit in [*range(0, 120, 11), *range(120, 128)]:
        v = bytearray(good)
        v[bit // 8] ^= 1 << bit % 8
        p.kept.write_bytes(v)
        p.on("expect:text=Choose a song,volup,wait:300,expect:text=13$")
    p.kept.write_bytes(good)
    p.on("expect:text=Long,volup,wait:300,expect:text=18$")


def song_gone():
    """the song was deleted meanwhile: the rest is still known"""
    p = Player("gone", *OWN)
    off(p.on(SONG + "volup," * 5 + "wait:20000," + HOME + OFF))
    sh("mdel", "-i", p.own, "::Music/Night drive/Long.wav")
    p.on("expect:text=Choose a song,volup,wait:300,expect:text=18$,play,wait:400,expect:nent=2")


def card_came_later():
    """changed without the card, then the card is back with older settings: the newer ones win, and reach the card"""
    p = Player("later", *OWN)
    p.card = image(D / "later.card", (SHORT, "Music/Card/y.wav"))
    off(p.on("voldn," * 4 + "wait:300," + OFF))
    card, p.card = p.card, "none"
    off(p.on("expect:text=Choose a song,volup,wait:200,expect:text=9$," + "volup," * 7 + "wait:200,expect:text=16$," + SONG + "wait:30000," + HOME + OFF))
    p.card = card
    off(p.on("expect:text=Long,volup,wait:300,expect:text=17$," + OFF))
    p.kept.write_bytes(bytes(16))  # now only the card knows
    p.on("volup,wait:300,expect:text=18$,expect:text=Long")


def another_card():
    """a card with settings of its own, and registers that a file stands behind: the file decides"""
    a, b = Player("one", *OWN), Player("two", *OWN)
    a.card = image(D / "one.card", (SHORT, "Music/Card/y.wav"))
    off(a.on("volup," * 6 + "wait:300," + OFF))
    b.card = image(D / "two.card", (SHORT, "Music/Card/y.wav"))
    off(b.on("voldn," * 6 + "wait:300," + OFF))
    a.card, b.card = b.card, a.card
    a.on("volup,wait:300,expect:text=7$")
    b.on("volup,wait:300,expect:text=19$")


STRIPES = "play,wait:400,down,wait:200,play,wait:400,play,wait:400,expect:screen=100,expect:text=Stripes,wait:40000,"
AGAIN = "play,wait:1500,expect:screen=100,expect:text=0:4"


def zebra(name, *more):
    p = Player(name, *OWN)
    p.card = image(D / f"{name}.card", (LONG, "Music/Zebra/Stripes.wav"), *more)
    return p


def card_song():
    """a song on the card, then switched on and off without the card: no search, no wrong song; and with it again it goes on"""
    p = zebra("cardsong")
    off(p.on(STRIPES + HOME + OFF))
    card, p.card = p.card, "none"
    p.on("expect:text=Choose a song,expect:stores=2")
    off(p.on("expect:text=Choose a song," + OFF))
    p.card = card
    p.on("expect:text=Stripes," + AGAIN)


def card_song_pulled():
    """..or the card is taken out before switching off"""
    p = zebra("pulled")
    off(p.on(STRIPES + "play,wait:300," + HOME + "cardout,wait:3000,expect:text=Card removed," + OFF))
    p.on("expect:text=Stripes," + AGAIN)


def card_song_later():
    """..or put in after switching on"""
    p = zebra("late")
    off(p.on(STRIPES + HOME + OFF))
    card, p.card = p.card, "none"
    p.on(f"expect:text=Choose a song,card:{card},wait:3500,expect:text=Stripes,next,wait:200,next,wait:200,expect:sel=2," + AGAIN)


def card_song_gone():
    """..or a computer has deleted or moved it: Home offers no song, but the rest is still known. The same if that happens while the player is on,
    and with the card on which it still is Home has it again"""
    p = zebra("cardgone")
    off(p.on(STRIPES + "volup,wait:300," + HOME + OFF))
    there, gone, moved = p.card, D / "cardgone.2", D / "cardgone.3"
    for card in gone, moved:
        shutil.copy(there, card)
    sh("mdel", "-i", gone, "::Music/Zebra/Stripes.wav")
    sh("mmove", "-i", moved, "::Music/Zebra", "::Music/Horse")
    for p.card in gone, moved:
        p.on("expect:text=Choose a song,expect:notext=Stripes,volup,wait:300,expect:text=14$")
    p.card = there
    p.on(f"expect:text=Stripes,card:{gone},wait:3500,expect:text=Choose a song,card:{there},wait:3500,expect:text=Stripes,expect:sel=2," + AGAIN)


def file_is_newer():
    """what is saved to a card that was put in later counts as newer than what was there, also when the power is cut"""
    p = Player("turn", *OWN)
    p.card = image(D / "turn.card", (SHORT, "Music/Card/y.wav"))
    for _ in range(3):
        off(p.on("volup,wait:300," + OFF))
    card, p.card = p.card, "none"
    p.on(f"card:{card},wait:3500,expect:screen=0,volup,wait:300,volup,wait:300," + SETTINGS + DOWN * ROW["shuffle"] + "play,wait:300,back,wait:1500,back,wait:300,expect:screen=0")
    p.card = card
    p.kept.write_bytes(bytes(16))  # the battery is empty: only the file knows
    p.on("volup,wait:300,expect:text=18$")


def own_style():
    """the colors on the card come back with it, and the list of styles gets shorter without"""
    colors = D / "theme.txt"
    colors.write_text("accent = #ff8800\n")
    p = zebra("style", (colors, "Style/theme.txt"))
    styles, custom = SETTINGS + DOWN * ROW["style"], "play,wait:300,expect:screen=5,m,wait:300,expect:sel=9,expect:text=Custom,"
    p.on(styles + custom + "cardout,wait:3500,expect:sel=8,play,wait:900,expect:screen=5")
    off(p.on(styles + custom + "play,wait:900,back,wait:600,expect:text=Custom$,cardout,wait:3500,expect:text=Teal$,play,wait:300,back,wait:300,cardin,wait:3500,expect:text=Custom$,back,wait:600," + OFF))
    card, p.card = p.card, "none"
    off(p.on(styles + "expect:notext=Custom,back,wait:300," + OFF))
    p.card = card
    p.on(styles + "expect:text=Custom$")


def last_song_gone():
    """the song that played was the last of a folder too long for one look, and is gone: the others are there"""
    p = Player("last")
    p.card = image(D / "last.card", (LONG, "Music/Big/zz.wav"))
    sh(SIM, p.card, "put", *[x for i in range(40) for x in (SHORT, f"/Music/Big/{i:02}{'x' * 230}.wav")])
    off(p.on("play,wait:300,play,wait:900,m,wait:900,expect:text=zz,play,wait:1500,expect:screen=100," + HOME + OFF))
    sh("mdel", "-i", p.card, "::Music/Big/zz.wav")
    p.on("expect:text=Choose a song,expect:sel=0,play,wait:1500,expect:screen=1,play,wait:1500,expect:notext=No songs,expect:text=00xx,down,wait:300,expect:sel=1")


FLIP = "11 22 33 44 55 66", "aa aa 01 02 03 04"  # the two devices the simulator knows
FOUND = "wait:3000,expect:bt=5,expect:screen=0,expect:with=JBL Flip"


def headphones():
    """the device used last connects by itself after switching on, not the other one; also without a card"""
    p = Player("headphones", *OWN)
    off(p.on("next,play,wait:1500,expect:screen=2,expect:bt=2,down,wait:200,play,wait:3000,expect:bt=5," + BACK + "expect:screen=0," + OFF, BTPAIRED="2"))
    off(p.on(FOUND + "," + OFF, BTPAIRED="2"))
    p.kept.write_bytes(bytes(16))
    p.on("wait:4000,expect:bt=0", BTPAIRED="2")


def fnv(b):
    h = 2166136261
    for c in b:
        h = (h ^ c) * 16777619 & 0xffffffff
    return h


FNV = fnv(bytes.fromhex(FLIP[1]))
LONG_MARK = (FNV ^ FNV >> 14 ^ FNV >> 28) & 0x3fff
assert LONG_MARK > 0xfff  # or the two bits that went would not be missed


def older_file():
    """the settings of version 0.6 and before, on the card: all are taken over, with the device used last, and go on in the new form"""
    older(4, bytes.fromhex(FLIP[1]), b"")


def longer_mark():
    """the settings of version 0.7: its mark of the device used last had two bits more, and there was no language yet"""
    older(5, struct.pack("<H4x", LONG_MARK), bytes(8))


def older(version, device, more):
    p = Player(f"older{version}", *OWN)
    p.card = image(D / f"older{version}.card", (SHORT, "Music/Card/y.wav"))
    b = struct.pack("<I16B", 0x41303243, version, 2, 21, 7, 0, 0, 2, 1, *device, 1, 0) + struct.pack("<II", 0, 0) + bytes(512) + more
    (D / f"older{version}.cfg").write_bytes((b + struct.pack("<I", fnv(b))).ljust(1024, b"\0"))
    sh(SIM, p.card, "put", D / f"older{version}.cfg", "/A02OS.CFG")
    off(p.on("volup,wait:200,expect:text=22$," + FOUND + "," + OFF, 700, BTPAIRED="2"))
    p.kept.write_bytes(bytes(16))
    p.on("volup,wait:200,expect:text=23$," + FOUND, 700, BTPAIRED="2")


def tells_the_time(language, was, shows, chosen=""):
    """A new player tells the time with am and pm. One from before began with 24 hours: am and pm come once, where people are used to them, and whoever
    chooses 24 hours after that keeps them. was: what the file says of it, 0 = before that, 1 = since then; None: a new player. Number 3 is German, but there
    are no words of it here"""
    p = Player(f"hours{language}{was}{len(chosen)}", *OWN)
    p.card = image(D / f"{p.name}.card", (SHORT, "Music/Card/y.wav"))
    if was is not None:
        b = struct.pack("<I8B3H2B", 0x41303243, 6, 0, 21, 7, 0, 0, 2, 0, 0, was, 0, 1, 0) + bytes(8 + 512) + bytes([0] * 7 + [language])
        (D / f"{p.name}.cfg").write_bytes((b + struct.pack("<I", fnv(b))).ljust(1024, b"\0"))
        sh(SIM, p.card, "put", D / f"{p.name}.cfg", "/A02OS.CFG")
    look = "next,wait:120," * 3 + "play,wait:500,expect:screen=11," + "next,wait:120," * ENTRY["clock"] + "play,wait:900,play,wait:300," + "next,wait:200," * 2
    off(p.on(look + f"expect:text={shows}$," + (f"down,wait:200,expect:text={chosen}$," if chosen else "") + BACK * 3 + "expect:screen=0," + OFF))
    for registers in p.kept.read_bytes(), EMPTY:  # as they were left; and nothing in them, so that the file says it
        p.kept.write_bytes(registers)
        off(p.on(look + f"expect:text={chosen or shows}$," + BACK * 3 + OFF))


# the themes there were up to order 7 of the registers and form 5 of the file, and what they are now
OLD_THEMES = {"Nocturne": "Teal", "Midnight": "Blue", "Sunset": "Orange", "Forest": "Green", "Mono": "Grey", "Paper": "Orange", "Neon": "Pink", "Custom": "Custom"}


def nearest_theme(where):
    """whatever theme was chosen in an earlier version: the one that comes nearest is there now, and stays; the default becomes the new default"""
    colors = D / f"nearest{where}.txt"
    colors.write_text("accent = #ff8800\n")
    p = Player(f"nearest{where}", *OWN)
    p.card = image(D / f"nearest{where}.card", (colors, "Style/theme.txt"))
    look = SETTINGS + DOWN * ROW["style"] + "expect:text={}$,play,wait:300,expect:screen=5,expect:sel={},back,wait:300,"
    for old, name in enumerate(OLD_THEMES.values()):
        p.kept.write_bytes(EMPTY)
        if where > 5:
            p.kept.write_bytes(struct.pack("<4I", *keep.renewed(keep.pack({"theme": old, "vol": 12, "backlight": 9, "alone": 1}, where))))
        else:
            b = struct.pack("<I16B", 0x41303243, where, old, 12, 9, *bytes(12)) + bytes(8 + 512 + 8 * (where == 5))
            Path(f"{colors}.cfg").write_bytes((b + struct.pack("<I", fnv(b))).ljust(1024, b"\0"))
            sh(SIM, p.card, "put", f"{colors}.cfg", "/A02OS.CFG")
        for _ in range(2):
            off(p.on(look.format(name, keep.NEAREST[old]) + "expect:text=9$," + BACK * 2 + OFF))
            assert keep.theme(struct.unpack("<4I", p.kept.read_bytes())) == keep.NEAREST[old] % 9


def nonsense():
    """registers that a new player has, or whose sum is right by chance: what cannot be is as on a new player"""
    p, r = Player("nonsense"), random.Random(SEED)
    look = SETTINGS + DOWN * ROW["style"] + "expect:text={}$,expect:text={}$"
    for i in range(12):
        p.kept.write_bytes(r.randbytes(16) if i else b"\xff" * 16)
        words = struct.unpack("<4I", p.kept.read_bytes())
        if all(keep.check(words, v) != words[0] % (1 << keep.check_bits(v)) for v in range(keep.NEWEST, 16)):  # the colours are taken from later versions, too
            p.on(look.format("Teal", 7))
    for theme, light, name, shows in (10, 5, "Teal", 5), (11, 6, "Teal", 6), (9, 10, "Teal", 10), (8, 0, "Grey", 7), (4, 1, "Red", 7), (0, 2, "Teal", 2):  # 9: the listener's own, but there is none
        p.kept.write_bytes(struct.pack("<4I", *keep.pack({"look": theme * keep.LEVELS + light, "vol": 31, "tone": 15})))
        p.on(look.format(name, shows))


def places_of_their_own():
    """in the file no two settings share a bit, and none has more of them than there are in its place"""
    code = (Path(__file__).parent.parent / "os/src/keep.c").read_text()
    form = re.sub(r"/\*.*?\*/", "", re.search(r"^struct cfg \{(.*?)^\};", code, re.S | re.M)[1], flags=re.S)
    wide = {name: int(bits) for bits, names in re.findall(r"uint(8|16)_t ([^;]*);", form) for name in re.findall(r"[a-z]\w*", names)}
    rows, taken = re.findall(r"^\t\{ IN_FILE\((\w+)(\[\d\])?, (\d+)\), (\d+), ", code, re.M), {}
    assert len(rows) == code.count("{ IN_FILE(") > 20, rows
    for name, i, first, n in rows:
        for bit in range(int(first), int(first) + int(n)):
            assert bit < wide[name], f"{name}{i} has no bit {bit}"
            assert (name, i, bit) not in taken, f"bit {bit} of {name}{i} is in two of them"
            taken[name, i, bit] = 1


def carried_over(version):
    """an earlier version is installed over: the installer (tools/kept.py) puts its settings where this one looks for them"""
    code = "".join((Path(__file__).parent.parent / "os/src" / name).read_text() for name in ("kept.h", "library.h", "keep.c"))
    order = re.findall(r"(?:now\.|\*|uint32_t )(\w+) = .*?field\(put, (\w+), ", code)
    table = re.findall(r"^\t\{ IN_FILE\((\w+)(?:\[(\d)\])?, \d\), (\d+), .*?\},(?: /\* (\w+) \*/)?$", code, re.M)
    order[1:1] = [(called or name, bits) for name, i, bits, called in table if i in ("", "0")]  # the five bands count once
    number = {name: int(value) for name, value in re.findall(r"#define (\w+) +(\d+)\b", code)}
    assert [number[name] for name in ("KEPT_VER", "CHECK_BITS", "LEVELS", "NTHEMES")] == [keep.NEWEST, keep.check_bits(keep.NEWEST), keep.LEVELS, keep.NTHEMES]
    whole = {}
    for name, bits in order:  # the mark of the headphones comes in two halves
        whole[name] = whole.get(name, 0) + (number.get(bits) or int(bits)) * (5 if name == "bands" else 1)
    assert [*whole.items()] == keep.fields(keep.NEWEST), order
    p = Player(f"over{version}", *OWN)
    off(p.on(SONG + "volup," * 5 + "wait:100000," + HOME + OFF))
    now = struct.unpack("<4I", p.kept.read_bytes())
    found, song = keep.unpack(now)
    assert found == keep.BEGUN and keep.renewed(now) is None and keep.pack(song, found) == list(now), (found, song)  # without a file they still say so
    more = dict(keep.fields(version))["song"] - dict(keep.fields(keep.NEWEST))["song"]  # so many bits of its sum were kept then, too
    old = {"theme": 4, "vol": 21, "backlight": 9, "look": 8 * keep.LEVELS + 9, "jack_guard": 1, "order": 2, "tone": 2, "scr_off": 1, "idle": 3, "bt_auto": 1, "chime_off": 1,
           "device": int.from_bytes(bytes.fromhex(FLIP[1]), "little"), "bt_mark": LONG_MARK, "secs": song["secs"], "alone": 1, "song": (song["song"] << 8 | 1) >> 8 - more, "radio": 93}
    was = keep.pack(old, version)
    assert keep.unpack(was)[0] == version
    p.kept.write_bytes(struct.pack("<4I", *keep.renewed(was)))
    out = p.on("expect:text=Long,expect:playing=0," + FOUND + ",play,wait:1500,expect:screen=100,expect:text=1:4," + BACK + SETTINGS.replace("next,wait:120," * 5, "next,wait:120," * 3)
               + "".join(at(*c) for c in [("shuffle", "expect:text=One$,expect:text=Rock$,"), ("style", "expect:text=Grey$,expect:text=9$,expect:text=15 s$,")]) + BACK + "wait:300," + OFF, BTPAIRED="2")
    off(out)
    found, new = keep.unpack(struct.unpack("<4I", p.kept.read_bytes()))
    for name in ("vol", "jack_guard", "order", "tone", "scr_off", "bt_auto", "chime_off", "radio"):
        assert new[name] == old[name], (name, new, old)
    assert new["idle"] == (3 if version > 5 else 0) and new["bt_mark"] == keep.device_mark(old["device"]) == LONG_MARK & 0xfff and new["song"] == song["song"] and not new["language"], new
    assert new["look"] == 8 * keep.LEVELS + 9 and new["clock"] == 1, new  # with am and pm from now on


def at(name, keys):
    """this setting's row, from the first tile and back to it"""
    return DOWN * ROW[name] + keys + BACK + "prev,wait:120," * ROW[name].tile


P = "play,wait:300,"
CHANGES = "".join(at(*c) for c in [
    ("shuffle", P), ("repeat", P * 2 + "expect:text=One$,"), ("tone", P * 3 + "expect:text=Pop$,"), ("limit", P * 2 + "expect:text=20$,"), ("sounds", P), ("sleep", P), ("idle", P * 3 + "expect:text=10 min$,"),
    ("style", P + "expect:screen=5," + DOWN * 5 + P + BACK + "expect:text=Orange$,"), ("light", P * 2 + "expect:text=9$,"), ("off", P + "expect:text=60 s$,"), ("guard", P)])
HEADPHONES = "next,wait:120,play,wait:1500,expect:screen=2,down,wait:200,play,wait:3000,expect:bt=5,next,wait:300,expect:screen=3,play,wait:900,expect:bt=2," + BACK + "expect:screen=0,prev,wait:120,"
AS_NEW = "expect:text=Settings are reset," + "wait:2500,m,wait:120,down,wait:120,"
FRESH = "".join(at(*c) for c in [
    ("shuffle", "expect:text=On$,expect:notext=One$,expect:notext=Pop$,expect:notext=20$,"), ("style", "expect:text=Teal$,expect:text=7$,expect:text=30 s$,"),
    ("sleep", "expect:text=Off$,expect:text=30 min$,"), ("guard", "expect:text=On$,")])


def as_new(card):
    """Reset settings: at once, on the card and in the registers everything is as on a new player, but for the song and its place"""
    listen, kept = "wait:100000,play,wait:700,expect:quiet," + HOME, []
    reset = "volup," * 5 + HEADPHONES + SETTINGS + CHANGES + at("reset", "play,wait:300,expect:text=other files stay,down,wait:120,play,wait:600,expect:screen=6," + AS_NEW) + FRESH + BACK
    for name, steps in ("used", reset), ("new", ""):
        p = Player(f"{name}{card}", *OWN)
        if card:
            p.card = image(D / f"{name}.card")
        off(p.on(SONG + listen + steps + OFF, BTPAIRED="2"))
        kept.append(p.kept.read_bytes())
        for only_file in (0, 1)[:card + 1]:
            if only_file:
                p.kept.write_bytes(bytes(16))
            off(p.on("expect:screen=0,expect:sel=2,expect:text=Long,expect:playing=0,volup,wait:300,expect:text=13$,voldn,wait:300," + "next,wait:120," * 3 + P + "expect:screen=6,"
                     + FRESH + BACK + "prev,wait:120," * 3 + "play,wait:1500,expect:screen=100,expect:text=1:4," + BACK + OFF))
    assert kept[0] == kept[1], [k.hex() for k in kept]


# what somebody does while a song plays, from Home and back to it
MEANWHILE = {
    "leaving": SETTINGS + at("repeat", P + "expect:text=All$,") + BACK,
    "power": "power,wait:900,expect:text=Power off,back,wait:300,expect:screen=0,",
    "tile": "next,wait:120," * 6 + "play,wait:900,expect:text=Power off,back,wait:300,expect:screen=0," + "prev,wait:120," * 6,
    "reset": SETTINGS + DOWN * ROW["reset"] + "play,wait:300,down,wait:120,play,wait:600,expect:text=Settings are reset,expect:loud>130,expect:loud<150,wait:2500," + BACK * 2,
}


def unheard(what):
    """the next save would take a second and a half: during a song it waits, and yet nothing is forgotten"""
    p = Player(f"unheard-{what}", *OWN, writes=0)
    off(p.on(SONG + "volup," * 5 + HOME + MEANWHILE[what] + "wait:2000,expect:speaker,gaps:0," + OFF, DUE="1500"))
    p.kept.write_bytes(EMPTY)
    volume = 13 if what == "reset" else 18
    p.on("expect:sel=2,expect:text=Long,volup,wait:300,expect:text=%d$,wait:1500," % volume + "next,wait:120," * 3 + P + "expect:screen=6," + DOWN * ROW["repeat"]
         + ("expect:text=All$" if what == "leaving" else "expect:notext=All$"))


def fails_for_a_moment():
    """a card that does not answer once while something is saved: what is changed after that reaches it all the same"""
    p = Player("moment")
    p.card = image(D / "moment.card", (SHORT, "Music/Card/y.wav"))
    off(p.on("volup,wait:300," + OFF))
    good, row = p.card.read_bytes(), "down,wait:60," * int(ROW["off"])
    for n in range(1, 9):
        p.card.write_bytes(good)
        p.kept.write_bytes(EMPTY)
        again = "play,wait:240," + row + "play,wait:100,back,"
        out = p.on("wait:1500," + SETTINGS + DOWN * ROW["off"] + f"play,wait:200,once:{n},back,wait:300," + again + "wait:5000," + again + "wait:3000")
        assert int(re.search(r"(\d+) card writes", out)[1]) > 3, out[-300:]
        p.kept.write_bytes(EMPTY)  # only the card knows
        p.on(SETTINGS + DOWN * ROW["off"] + "expect:text=15 s$")


def new_file_fails():
    """a write fails while a card gets its file: what is saved next counts, not what the file may have got by then"""
    p = Player("newfile")
    good, p.card, row = image(D / "newfile.good", (SHORT, "Music/Card/y.wav")), D / "newfile.card", "down,wait:60," * int(ROW["off"])
    for n in range(1, 10):
        sh("cp", "--sparse=always", good, p.card)
        p.kept.write_bytes(EMPTY)
        p.on("wait:1500," + SETTINGS + DOWN * ROW["off"] + f"play,wait:200,badwrite:{n},back,wait:3000,badwrite:0,play,wait:240," + row + "play,wait:100,back,wait:3000")
        p.kept.write_bytes(EMPTY)  # only the card knows
        try:
            p.on(SETTINGS + DOWN * ROW["off"] + "expect:text=No$")  # 60 s was what could not be saved
        except AssertionError as e:
            raise AssertionError(f"write {n} fails: {str(e)[-300:]}")


def old_ones_below():
    """a card that was formatted after use: older settings, of a higher number, lie all over its free room. When a write fails while the file
    grows, they must not come to light"""
    p = Player("below")
    p.card = image(D / "below.first")
    off(p.on("volup," * 9 + "wait:300," + OFF))
    old = bytearray(subprocess.run(["mtype", "-i", p.card, "::/A02OS.CFG"], capture_output=True, check=True, env=ENV).stdout[:1024])
    old[18] += 90
    old[548:552] = struct.pack("<I", fnv(old[:548]))
    good, p.card = D / "below.good", D / "below.card"
    good.write_bytes(bytes(old) * 8192)
    sh("truncate", "-s", "200M", good)
    sh("mkfs.fat", "-F", "32", "-s", "2", good)  # clusters as large as one of them: so the file finds them whole
    again = "play,wait:240," + "down,wait:60," * int(ROW["off"]) + "play,wait:100,"
    for save, n in [(1, n) for n in range(1, 8)] + [(2, n) for n in range(1, 7)]:
        sh("cp", "--sparse=always", good, p.card)
        p.kept.write_bytes(EMPTY)
        p.on("wait:1500," + SETTINGS + DOWN * ROW["off"] + "play,wait:200," + ("back,wait:1500," + again) * (save - 1) + f"badwrite:{n},back,wait:1500")
        p.kept.write_bytes(EMPTY)  # only the card knows
        try:
            p.on("wait:1500,volup,wait:300,expect:text=13$")  # the old ones have 21
        except AssertionError as e:
            raise AssertionError(f"write {n} of save {save} fails: {str(e)[-300:]}")


def cannot_be_read(where):
    """What reads and writes the settings is a part of the system. If it cannot be read, the player is as new, until it starts again: nothing is lost"""
    p = Player("unread" + where, *OWN, writes=None if where == "card" else 0)
    if where != "own":
        p.card = image(D / f"unread{where}.card", (LONG, "Music/Card/Long.wav"))
    song = SONG if where == "own" else "play,wait:400,next,wait:300,play,wait:400,play,wait:400,expect:screen=100,expect:text=Long,"
    off(p.on(song + "volup," * 5 + "wait:20000," + HOME + SETTINGS + DOWN * ROW["off"] + "play,wait:200," + BACK * 2 + OFF))
    before = p.kept.read_bytes()
    change = "volup,wait:300,expect:text=13$,wait:2000," + SETTINGS + DOWN * ROW["off"] + "expect:text=30 s$,play,wait:200,play,wait:200," + BACK * 2 + "wait:3000,"
    off(p.on("expect:notext=Long," + change + OFF, NOPART="KEEPS"))
    assert p.kept.read_bytes() == before
    for registers in before, EMPTY:  # and nothing in the file
        p.kept.write_bytes(registers)
        off(p.on("expect:text=Long,volup,wait:300,expect:text=18$,voldn,wait:300," + SETTINGS.replace("next,wait:120,", "", 2) + DOWN * ROW["off"] + "expect:text=60 s$," + BACK * 2 + OFF))
    if where == "card":  # it comes later, and cannot be read then: what the player knows stays, and is saved as soon as that works again
        off(p.on("cardout,wait:3500,set:NOPART=KEEPS,cardin,wait:3500,volup,wait:300,expect:text=18$,set:NOPART=," + OFF))
        p.on("volup,wait:300,expect:text=19$")


def nothing_at_all():
    """neither card nor built-in storage: settings are kept all the same"""
    p = Player("nothing")
    off(p.on("expect:text=No card$,volup,volup,volup,wait:300,expect:text=15$," + OFF))
    p.on("volup,wait:300,expect:text=16$")


tests = [(without_card,), (deep_song,), (in_itself,), (any_card,), (step, 100), (step, 2500), (early_play,), (left_alone,), (empty_battery,), (damaged,), (song_gone,), (card_came_later,), (another_card,), (card_song,), (card_song_pulled,), (card_song_later,), (card_song_gone,),
         (file_is_newer,), (own_style,), (last_song_gone,), (nothing_at_all,), *((cannot_be_read, where) for where in ("own", "card", "both")), (fails_for_a_moment,), (new_file_fails,), (old_ones_below,), (headphones,), (older_file,), (longer_mark,), *((tells_the_time, *how) for how in ((0, None, "12 hours"), (0, 0, "12 hours"), (0, 0, "12 hours", "24 hours"), (0, 1, "24 hours"), (3, 0, "24 hours"))), *((carried_over, v) for v in keep.ORDERS if v < keep.NEWEST), (as_new, 0), (as_new, 1),
         *((nearest_theme, where) for where in (4, 5, 6, 7)), (nonsense,), (places_of_their_own,),
         *((closes, card, nth) for card in (0, 1) for nth in (1, 2)), *((unheard, what) for what in MEANWHILE)]
bad = 0


def one(t):
    try:
        t[0](*t[1:])
    except Exception as e:  # noqa: BLE001
        return t, f"{type(e).__name__} {str(e)[-420:]}"
    return t, ""


with ThreadPoolExecutor(int(os.environ.get("JOBS", 8))) as ex:
    for t, e in ex.map(one, [t for t in tests if len(sys.argv) < 2 or t[0].__name__ in sys.argv[1:]]):
        bad += bool(e)
        print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e, flush=True)
sys.exit(bad > 0)
