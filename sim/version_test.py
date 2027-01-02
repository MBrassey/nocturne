#!/usr/bin/env python3
"""A new version from one file, and Settings > System > This player, Play there (os/src/updateapp.c): when the player asks and when it does not, what it says when something is wrong,
and what is there afterwards: in the two places for new versions a whole one with a right head or none, the version that runs untouched, the storages in order.
That no power cut does any harm is for tools/test_writer.py to show, on the player's own code.
version_test.py [part of a name]...   JOBS simulators at a time (4), SEED for the random ones (1), MANY: how many of these (6). "damaged N", "anything N": one of them."""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import fat
import files_test
import wakes
from rows import ENTRY, ROW

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import image, mkupdate  # noqa: E402

SIM, ARC = HERE / "sim", 0x20
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
RUNS = (HERE.parent / "VERSION").read_text().strip()
NEW, NEXT_ONE, OLD = "99.1.0", "99.2.0", "0.0.1"
MARK = 0x5EED0A02  # of the installation: the word in the head of the firmware image by which an update knows it
FIRST, STEP = 155648, 4096  # os/src/update.h: the sectors of the two places, 6 and 7
ROOM = 32  # and those of a page: there is always one left behind an update
FILE = f"Nocturne-{NEW}.nocturne"


def update(version=NEW, kb=300, news=("Copy songs by cable", "Books read faster"), **head):
    """A file as tools/mkupdate.py makes it. The boot loader starts none of these. head: what its first sector says instead"""
    body = image.joined([("NOCLOAD BIN", b"pG"), ("NOTHING BIN", random.Random(version).randbytes(kb << 10))])
    return mkupdate.head(body, version, news, **head) + body


def there(version, kb=300): return update(version, kb, installed=MARK)  # as it lies in its place


def places(file, laid):
    """{place: what lies there} into the file for the simulator's PLACES"""
    data = bytearray(2 * STEP * 512)
    for place, what in laid.items():
        data[(place - 6) * STEP * 512:(place - 6) * STEP * 512 + len(what)] = what
    Path(file).write_bytes(data)
    return bytes(data)


def version_at(data, place):
    """Which version the boot loader finds there, or None"""
    b = data[(place - 6) * STEP * 512:]
    if b[:8] != b"NOCTURNE" or zlib.crc32(b[:508]) != struct.unpack_from("<I", b, 508)[0] or struct.unpack_from("<I", b, 28)[0] != MARK:
        return None
    sectors, crc = struct.unpack_from("<II", b, 20)
    return b[32:48].split(b"\0")[0].decode() if zlib.crc32(b[512:sectors * 512]) == crc else "one with a right head that is not whole"


W = "wait:300,"
READ = "wait:800,"  # before that a page which has come by itself takes no answer
START = "wait:3500,"
LATER = "wait:9000,"  # what it finds from now on somebody may want to know, even if it is nothing new
ASKED, HOME = "expect:text=New version$,", "expect:screen=0,"
QUIET = f"expect:notext=New version,expect:notext=Version,{HOME}"
YES, NO = f"{READ}down,{W}play,", f"{READ}play,{W}expect:text=It waits in Settings$,{HOME}"
DONE = "until:text=Restarting$,wait:3000,"
OPEN = "next,wait:120," * 5 + f"play,{W}" + "down,wait:200," * ROW["about"] + "expect:on=This player$,play,wait:900,expect:text=Battery$,play,wait:500,expect:screen=12,"
THERE = "wait:600,expect:screen=12,expect:text=Battery$,"  # back on the page This player
FIRST_THERE = "expect:text=The first version is$,"
BACK = f"down,{W}expect:text=Back to 0.8.0$,play,{W}expect:text=Are you sure?$,expect:text=Back to 0.8.0$,"
UPDATE, INSTALLED, WHOLE, LAST = 0x01, 0x04, 0x40, 0x80  # os/src/update.h: what the boot loader has counted
ANEW, PLAIN, RUNS_ON = "RESTART INTO A NEW VERSION", "RESTART$", "done: "
AT_ONCE = "^RESTART$"  # and no step has been done
GIVEN_UP = str(mkupdate.number(NEW))
THREE_TIMES = {"GIVENUP": GIVEN_UP, "STARTS": str(mkupdate.number(NEW) << 8 | INSTALLED | WHOLE)}  # three starts of it did not last a minute
CHARGES = "expect:screen=12,expect:notext=New version,"
NO_LIQUID = "next,wait:120," * 5 + f"play,{W}" + "down,wait:200," * ROW["charge"] + f"play,{W}expect:text=Dark$,back,{W}back,{W}{HOME}"
CLOCK, FILES = ("next,wait:120," * 3 + f"play,{W}" + "next,wait:120," * ENTRY[name] + f"play,wait:900,expect:screen=12,expect:text={name.title()}$," for name in ("clock", "files"))
SLOW = {"SECTOR": "300"}
MUCH = {f"Page number {i}.txt": b"" for i in range(800)}  # so long a main folder that a glance at it does not get to its end
LONG = {"kind": "large", "SECTOR": "1000", "NAND": "1500"}
REAL = {"SECTOR": "400", "SECTORS": "45", "WRITE": "60", "EACH": "1500", "CPU": "140"}  # a real card, and the player's processor: big_test.py
FIRST_START = {"LASTHOW": "11", "STARTS": "1", "INSTALLED": "2048"}  # crash.h: NEW_VERSION
PC = {"USB": "1", "PC": "1", "WRITE": "60", "SECTOR": "300", "NANDWRITE": "600", "NAND": "300"}
COPIES = "next,wait:120," * 5 + f"play,{W}" + "down,wait:200," * ROW["copy"] + "play,until:text=Connected$,"
UNPLUG = "until:text=then unplug it$,wait:500,pc:eject,until:text=Unplug now$,wait:300,usb:0,"
AT_SEVEN = {"CLOCK": "2026-12-30 06:59:00 07:00 6"}
SEVEN = "clock:2026-12-30 07:00:01,"


class Scene:
    def __init__(self, steps, card=None, own=None, laid=None, runs=None, ends=RUNS_ON, after=None, seen=(), unseen=(), gone=(), more=(), kind="fat32", says="", **env):
        """card, own: {name: contents} in the main folder of the card and of the built-in storage; contents may be (contents, attributes), or None for a folder.
        laid, after: {place: what lies there}, {place: which version is there} afterwards, None: none; without `after` nothing has changed. runs: the place of
        the version that runs, else the installed one. seen, unseen, gone: files that were asked about, that still are to be, that are deleted: "card/NAME".
        more: other cards, by their names in the steps. kind: of file system on the card. says: a line of the simulator"""
        self.steps, self.files = steps, {"card": dict(card or {}), "own": dict(own or {})}
        self.laid, self.runs, self.ends, self.after, self.seen, self.unseen, self.gone = laid or {}, runs, ends, after, seen, unseen, gone
        self.more, self.kind, self.says, self.env = dict(more), kind, says, env


def card_file(path, files, kind="fat32", mb=40):
    if kind == "large":  # with clusters as cards have them: in the others each sector of a folder has its own, and to read it takes twice as long
        v = files_test.make(path, "fat32", 600, 8192)
    else:
        v = files_test.make(path, kind, mb, *((512,) if kind == "fat32" else ()))
    for name, what in files.items():
        data, attr = what if isinstance(what, tuple) else (what, None)
        v.add("/" + name, data, attr=attr)
    v.settle()


def by_hand(path, card=None, own=None):
    """From Home to a file in Files, and Play there"""
    names = [None if s is None else {"/" + n: x for n, x in s.items()} for s in (card or {}, own or {})]
    return FILES + files_test.Pilot(*names).into(files_test.OWN if own else files_test.CARD, "/" + path) + "play,"


def in_folders(new):
    """What people do who never heard of a main folder, or whose computer or phone has given the file another name"""
    song, again = files_test_song(), f"Nocturne-{NEW} (1).nocturne"
    asks, music, deep = START + "until:text=New version$,", f"Music/{FILE}", f"Music/Album/{FILE}"
    there_too = {"Music": None, "Music/a.wav": song, music: new}
    songs = {"Music": None, **{f"Music/Some Artist - A Song With A Title {i}.mp3": b"" for i in range(3000)}}
    deeper = lambda data: {"Music": None, "Music/Album": None, "Music/Album/a.wav": song, deep: data}
    yes = lambda name, **how: Scene(asks + YES + DONE, ends=ANEW, after={6: NEW}, **{"seen": [f"{s}/{n}" for s in ("card", "own") if s in how for n in how[s] if n.endswith(name)], **how})
    opened = lambda data, then, **how: Scene(START + LATER + QUIET + by_hand(deep, card=deeper(data)) + then, card=deeper(data), **how)
    in_files = f"play,{W}expect:screen=12,expect:text=Album$,"
    return {
        "its name has a number in it": yes(again, own={again: new}),
        "it is there twice": Scene(asks + NO + "wait:3000,cardout,wait:3000,cardin,wait:4000," + QUIET + "reset," + START + LATER + QUIET, card={FILE: new, again: new}, seen=[f"card/{FILE}"]),
        "it was there twice, and both go": Scene(START + QUIET + "reset," + START + QUIET, own={FILE: (update(RUNS), 0), again: update(RUNS)}, laid={6: there(RUNS)}, runs=6, gone=[f"own/{FILE}", f"own/{again}"]),
        "in Music on the card": yes(FILE, card=there_too),
        "in Music on a card with exFAT": yes(FILE, card=there_too, kind="exfat"),
        "in Music in the built-in storage": yes(FILE, own=there_too),
        "a card with it in Music is put in": Scene(START + QUIET + "card:NEWER," + asks + YES + DONE, more={"NEWER": there_too}, ends=ANEW, after={6: NEW}, seen=[f"NEWER/{music}"]),
        "a computer has copied it into Music": Scene(START + COPIES + "pc:own=NEWER," + UNPLUG + asks + YES + DONE, own={"Music": None, "Music/a.wav": song}, more={"NEWER": {music: new}}, ends=ANEW, after={6: NEW},
                                                     seen=[f"own/{music}"], **PC),
        "a card with it in Music comes while it charges": Scene(START + LATER + f"usb:1,wait:14000,{CHARGES}card:NEWER,wait:5000,reset," + asks, more={"NEWER": there_too}, unseen=[f"NEWER/{music}"], USB=None),
        "in Music, and not now": Scene(asks + NO + "reset," + START + LATER + QUIET + OPEN + ASKED + f"play,{W}{THERE}", card=there_too, seen=[f"card/{music}"]),
        "in Music, half of it": Scene(asks.replace("New version", "Not complete") + f"{READ}play,{W}{HOME}", card={**there_too, music: new[:len(new) // 2]}, seen=[f"card/{music}"]),
        "in Music it stays when it runs": Scene(START + LATER + QUIET, own={**there_too, music: (update(RUNS), 0)}, laid={6: there(RUNS)}, runs=6),
        "the newer one is in Music": Scene(asks + "expect:text=Nocturne 99.2.0$," + YES + DONE, card={"Music": None, "Music/B.nocturne": update(NEXT_ONE), "A.nocturne": (new, 0)}, ends=ANEW, after={6: NEXT_ONE}),
        "in a computer's trash, or deeper": Scene(START + LATER + QUIET + OPEN + "expect:text=copy its file onto the$,", card={**deeper(new), "$RECYCLE.BIN": (None, 0x16), f"$RECYCLE.BIN/{FILE}": new, ".Trash-1000": None,
                                                  f".Trash-1000/{FILE}": new, f".trashed-1798700000-{FILE}": new}, unseen=[f"card/{deep}"]),
        **{f"it is called {name}": yes(name, card={name: new}) for name in (FILE + ".bin", "DOC-20261231-WA0001.bin", "Nocturne", "NOCTURNE.TXT")},
        "half of it under another name": Scene(asks.replace("New version", "Not complete") + f"{READ}play,{W}{HOME}", card={"DOC.bin": new[:len(new) // 1024 * 512]}, seen=["card/DOC.bin"]),
        "others as long as one could be": Scene(START + LATER + QUIET, card={"Music": None, "Music/a.wav": song + bytes(-len(song) % 512), "b.bin": b"NOCTURNAL" + bytes(20471), "c": bytes(8160 * 512)},
                                                unseen=["card/Music/a.wav", "card/b.bin", "card/c"]),
        "in Music behind thousands of others, and the card comes out while Settings looks": Scene(START + LATER + QUIET + OPEN + "expect:text=One moment$,cardout,until:text=copy its file onto the$,expect:notext=New version,",
                                                                                                    card={"Music": None, **{f"Music/{n}": x for n, x in MUCH.items()}, music: new}, unseen=[f"card/{music}"], **{**LONG, "SECTOR": "60000"}),
        "in Music behind thousands of others": Scene(asks + YES + DONE, card={"Music": None, **{f"Music/{n}": x for n, x in MUCH.items()}, music: new}, ends=ANEW, after={6: NEW}, seen=[f"card/{music}"], kind="large", **REAL),
        # a button that is pressed while it looks is not lost, and answers nothing that nobody has read yet
        **{f"Play pressed {at} ms after the light": Scene(f"playflag:120@{at},wait:4000,expect:screen=1,", card=songs, kind="large", **REAL) for at in (*range(1400, 1800, 100), *range(1840, 1960, 8), *range(2000, 2400, 100))},  # finer where it stops looking
        **{f"Play pressed {at} ms after the light, and it asks": Scene(f"playflag:120@{at},wait:5000," + ASKED, card={"Music": None, music: new, **songs}, kind="large", unseen=[f"card/{music}"], **REAL) for at in range(300, 2300, 400)},
        **{f"Play pressed {at} ms after the light, and it asks at once": Scene(f"playflag:120@{at},wait:4000," + ASKED, card={FILE: new}, unseen=[f"card/{FILE}"], **REAL) for at in range(300, 2300, 400)},
        # Files opens it wherever it is
        "opened in Files": opened(new, "until:text=New version$," + YES + DONE, ends=ANEW, after={6: NEW}, seen=[f"card/{deep}"]),
        "opened in Files, and not now": opened(new, "until:text=New version$," + in_files + "expect:notext=It waits in Settings,", seen=[f"card/{deep}"]),
        "opened in Files, and an alarm": opened(new, f"until:text=New version$,{SEVEN}until:rings=1,wait:1500,play,until:rings=0,until:text=New version$," + in_files, seen=[f"card/{deep}"], **AT_SEVEN),
        "opened in Files, half of it, and an alarm": opened(new[:5000], f"until:text=Not complete$,{SEVEN}until:rings=1,wait:1500,play,until:rings=0,wait:1500,expect:text=Album$,", seen=[f"card/{deep}"], **AT_SEVEN),
        "opened in Files, half of it": opened(new[:5000], "until:text=Not complete$," + in_files, seen=[f"card/{deep}"]),
        "opened in Files, and it is there already": opened(update(RUNS), "until:text=Nothing to do$," + in_files, seen=[f"card/{deep}"]),
        "opened in Files, where nothing may be written": opened(new, "until:text=Not this way$," + in_files, BUILTIN_WRITE=None),
    }


def where_it_waits(new, wrong, half):
    """What Settings, System says below the row This player: that a new version waits there, as long as one does, and no longer. The point of light beside it, at the tile and at Play: system_test.py"""
    system = "next,wait:120," * 5 + f"play,{W}" + "down,wait:200," * ROW["about"] + "expect:on=This player$,wait:300,"
    waits, nothing = "expect:text=A new version waits$,", "expect:notext=A new version waits,"
    home = f"back,{W}back,{W}{HOME}" + "prev,wait:120," * 5
    asks, there_it_is = START + "until:text=New version$,", {FILE: (new, 0)}  # somebody was asked about that one
    look, deep, other = START + LATER + system, f"Music/Album/{FILE}", {"OTHER": {"x.txt": b"x"}}
    then = lambda what: what + "wait:300,forget,wait:900,"  # what is said from now on: the body beside it turns, and the words are drawn with it
    out, in_ = "cardout,until:text=Card removed$,", "cardin,until:text=Card ready$,"
    delete = FILES + files_test.Pilot(None, {f"/{FILE}": new}).into(files_test.OWN, f"/{FILE}") + f"next,{W}m,{W}m,{W}play,until:text=Keep it$,wait:300,down,{W}play,until:text=Deleted$,wait:2000,"
    delete += f"back,{W}" * 3 + HOME + "prev,wait:120," * 3
    return {f"it waits: {name}": scene for name, scene in {
        "after a no, and after the next start": Scene(asks + NO + system + waits + "reset," + look + waits, own={FILE: new}, seen=[f"own/{FILE}"]),
        "on the card, which comes out and in again": Scene(look + waits + then(out) + nothing + then(in_) + waits, card=there_it_is),
        "on the card, and there is another one": Scene(look + waits + then("card:OTHER,until:text=Card ready$,") + nothing, card=there_it_is, more=other),
        "on the card, and there is another one while the page is open": Scene(look + waits + f"play,{READ}card:OTHER,wait:4000," + then("back,") + nothing, card=there_it_is, more=other),
        "on both storages, and the card comes out": Scene(look + waits + then(out) + waits, card=there_it_is, own=there_it_is),
        "in Music": Scene(look + waits, card={"Music": None, f"Music/{FILE}": (new, 0)}),
        "until Files deletes it": Scene(look + waits + home + "cardout,wait:3000," + delete + then(system) + nothing, own=there_it_is, gone=[f"own/{FILE}"]),
        "until it is found damaged": Scene(asks + YES + f"until:text=Not complete$,{READ}play,wait:600,{HOME}" + system + nothing, own={FILE: wrong}, after={6: "zeros"}),
        "until nothing can be saved": Scene(look + waits + home + "shut:-2," + then(system) + nothing, card=there_it_is),
        "a newer one than the update that runs": Scene(look + waits, own=there_it_is, laid={6: there(RUNS)}, runs=6, INSTALLED="2048"),
        "nothing does": Scene(look + nothing),
        "an older one, the same one and half of one do not": Scene(look + nothing, own={"A.nocturne": (update(OLD), 0), "C.nocturne": (half, 0)}, card={"B.nocturne": (update(RUNS), 0)}, gone=["card/B.nocturne"]),
        "not where only Files finds it": Scene(look + nothing, card={"Music": None, "Music/Album": None, deep: new}, unseen=[f"card/{deep}"]),
        "not where nothing may be written": Scene(look + nothing, card=there_it_is, BUILTIN_WRITE=None),
        "not one that was given up": Scene(START + f"until:text=It went back$,{READ}play,wait:600,{HOME}" + system + nothing, own=there_it_is, laid={6: there(NEW)}, after={6: None}, **THREE_TIMES),
    }.items()}


def scenes():
    new, runs = update(), {6: there(RUNS)}
    asks = START + ASKED
    half, wrong = new[:len(new) // 2 // 512 * 512], bytearray(new)
    wrong[len(new) // 2] ^= 1
    list_wrong, end_wrong = bytearray(new), bytearray(new)
    list_wrong[600] ^= 4
    end_wrong[-1] ^= 0x80
    endless = bytearray(new)
    endless[48:240] = b"A" * 64 + b"B" * 64 + b"C" * 64
    struct.pack_into("<I", endless, 508, zlib.crc32(endless[:508]))
    tells = lambda head: f"until:text={head}$,{READ}"
    ok = f"play,wait:600,{HOME}"
    went_back = tells("It went back") + ok
    def misread(counted=INSTALLED): return {"GIVENUP": GIVEN_UP, "STARTS": str(counted)}
    hurt, too_long = bytearray(there(NEW)), bytearray(there(NEW))
    hurt[len(hurt) // 2] ^= 1
    struct.pack_into("<I", too_long, 20, 2 * STEP + 1)
    struct.pack_into("<I", too_long, 508, zlib.crc32(too_long[:508]))
    old_there = there("0.0.9")
    scene = {
        **in_folders(new), **where_it_waits(new, bytes(wrong), half),
        # asked, and yes
        "at the start": Scene(asks + "expect:text=Nocturne 99.1.0$,expect:text=Copy songs by cable$,expect:text=Books read faster$," + YES + "until:text=Updating$," + DONE, own={FILE: new}, ends=ANEW,
                              after={6: NEW}, seen=[f"own/{FILE}"], **SLOW),
        "from the card": Scene(asks + YES + "until:text=Leave the card in$," + DONE, card={FILE: new}, ends=ANEW, after={6: NEW}, seen=[f"card/{FILE}"], **SLOW),
        "a card with it is put in": Scene(START + QUIET + "card:NEWER,until:text=New version$," + YES + DONE, more={"NEWER": {FILE: new}}, ends=ANEW, after={6: NEW}, seen=[f"NEWER/{FILE}"]),
        "a computer has copied it": Scene(START + COPIES + "pc:own=NEWER," + UNPLUG + "until:text=New version$," + YES + DONE, more={"NEWER": {FILE: new}}, ends=ANEW, after={6: NEW}, seen=[f"own/{FILE}"], **PC),
        "a computer has copied it, without a card": Scene("cardout," + START + COPIES + "pc:own=NEWER," + UNPLUG + "until:text=New version$," + YES + DONE, own={"b.wav": files_test_song()}, more={"NEWER": {FILE: new}},
                                                          ends=ANEW, after={6: NEW}, seen=[f"own/{FILE}"], **PC),
        "a computer has copied it onto the card": Scene(START + COPIES + "pc:card=NEWER," + UNPLUG + "until:text=New version$," + YES + DONE, more={"NEWER": {FILE: new}}, ends=ANEW, after={6: NEW},
                                                        seen=[f"card/{FILE}"], **PC),
        "in Settings": Scene(asks + NO + "wait:3000," + OPEN + ASKED + YES + DONE, own={FILE: new}, ends=ANEW, after={6: NEW}, seen=[f"own/{FILE}"]),
        "onto a card with exFAT": Scene(asks + NO + "wait:3000," + OPEN + ASKED + YES + DONE, card={FILE: new}, kind="exfat", ends=ANEW, after={6: NEW}, seen=[f"card/{FILE}"]),
        "without any news": Scene(asks + YES + DONE, own={FILE: update(news=())}, ends=ANEW, after={6: NEW}),
        "with three lines of news": Scene(asks + "expect:text=C$," + YES + DONE, own={FILE: update(news="ABC")}, ends=ANEW, after={6: NEW}),
        "news without an end": Scene(asks + "".join(f"expect:text={x * 63}$," for x in "ABC") + YES + DONE, own={FILE: endless}, ends=ANEW, after={6: NEW}),
        "one without a period at its end": Scene(asks + YES + DONE, own={"X.NOCTURNE": new}, ends=ANEW, after={6: NEW}, seen=["own/X.NOCTURNE"]),
        # where it goes
        "one runs in the first place": Scene(asks + YES + DONE, own={FILE: new}, laid={6: there(RUNS), 7: old_there}, runs=6, ends=ANEW, after={6: RUNS, 7: NEW}),
        "one runs in the second place": Scene(asks + YES + DONE, own={FILE: new}, laid={7: there(RUNS), 6: old_there}, runs=7, ends=ANEW, after={6: NEW, 7: RUNS}),
        "a large one takes both": Scene(asks + YES + DONE, own={FILE: update(kb=3000)}, laid={7: old_there}, ends=ANEW, after={6: NEW, 7: None}),
        "the largest for both": Scene(asks + YES + DONE, own={FILE: update(kb=4071)}, laid={7: old_there}, ends=ANEW, after={6: NEW, 7: None}),
        "the largest for one": Scene(asks + YES + DONE, own={FILE: update(kb=2023)}, laid={6: there(RUNS), 7: old_there}, runs=6, ends=ANEW, after={6: RUNS, 7: NEW}),
        "a little larger, and another runs": Scene(START + tells("No room") + ok, own={FILE: update(kb=2024)}, laid=runs, runs=6, seen=[f"own/{FILE}"]),
        "a large one, and another runs": Scene(START + tells("No room") + "expect:text=Go back to the first$," + ok, own={FILE: update(kb=3000)}, laid=runs, runs=6, seen=[f"own/{FILE}"]),
        # not now
        "not now": Scene(asks + NO + "wait:3000,cardout,wait:3000,cardin,wait:4000," + QUIET + "reset," + START + QUIET, own={FILE: new}, seen=[f"own/{FILE}"]),
        "not now, with Back": Scene(asks + f"back,{W}expect:text=It waits in Settings$,{HOME}reset," + START + QUIET, card={FILE: new}, seen=[f"card/{FILE}"]),
        "not now, in Settings": Scene(asks + NO + "wait:3000," + OPEN + ASKED + f"play,{W}{THERE}expect:notext=It waits in Settings,", own={FILE: new}, seen=[f"own/{FILE}"]),
        "not now, in Settings, and one runs": Scene(asks + NO + "wait:3000," + OPEN + ASKED + f"play,{W}" + FIRST_THERE + f"back,{W}{THERE}", own={FILE: new}, laid=runs, runs=6, INSTALLED="2048"),
        "not now, and it is copied once more": Scene(asks + NO + "cardout,wait:3000,card:AGAIN,until:text=New version$," + NO, card={FILE: new}, more={"AGAIN": {FILE: new}}, seen=[f"card/{FILE}", f"AGAIN/{FILE}"]),
        "the player is switched off instead": Scene(asks + f"power,{W}play,wait:3000,", own={FILE: new}, ends="POWER OFF", unseen=[f"own/{FILE}"]),
        # several
        "the newer of two": Scene(asks + "expect:text=Nocturne 99.2.0$," + NO + "reset," + START + QUIET, card={"A.nocturne": new, "B.nocturne": update(NEXT_ONE), "C.nocturne": new}, seen=["card/B.nocturne"]),
        "the newer of two, on two storages": Scene(asks + "expect:text=Nocturne 99.2.0$," + YES + DONE, card={"A.nocturne": new}, own={"B.nocturne": update(NEXT_ONE)}, ends=ANEW, after={6: NEXT_ONE}),
        "a newer one than the one that waits": Scene(START + QUIET + "card:NEWER,until:text=Nocturne 99.2.0$," + NO, own={FILE: (new, 0)}, more={"NEWER": {"B.nocturne": update(NEXT_ONE)}}),
        "an older one than the one that waits": Scene(START + QUIET + LATER + "card:NEWER,wait:4000," + QUIET, own={"B.nocturne": (update(NEXT_ONE), 0)}, more={"NEWER": {FILE: new}}, unseen=[f"NEWER/{FILE}"]),
        "one that waits, beside a damaged one": Scene(asks + NO + "wait:3000,cardout,wait:3000,cardin,wait:3000," + tells("Not complete") + ok, card={"A.nocturne": bytes(wrong)[:900], "B.nocturne": new},
                                                      seen=["card/A.nocturne", "card/B.nocturne"]),
        "a Mac's shadow of it, a folder, and half a download": Scene(START + LATER + QUIET, card={f"._{FILE}": bytes(4096), "Folder.nocturne": None, ".nocturne": new, FILE + ".part": new[:-100]}),
        # a long main folder: at the start it is looked at once more when Home is there
        "behind many files": Scene(asks + YES + DONE, own={**MUCH, FILE: new}, ends=ANEW, after={6: NEW}, seen=[f"own/{FILE}"], **LONG),
        "behind many files on the card": Scene(asks + NO + "reset," + START + QUIET, card={**MUCH, FILE: new}, seen=[f"card/{FILE}"], **LONG),
        "a wrong one behind many files": Scene(START + tells("Not complete") + ok, card={**MUCH, FILE: half}, seen=[f"card/{FILE}"], **LONG),
        "the same one behind many files": Scene(START + QUIET, own={**MUCH, FILE: update(RUNS)}, seen=[f"own/{FILE}"], **LONG),
        "many files, and nothing else": Scene(START + QUIET + LATER + QUIET, card=MUCH, own=MUCH, **LONG),
        **{f"behind so many files that only Settings finds it{name}": Scene(START + QUIET + OPEN + "expect:text=One moment$," + steps, card={**MUCH, FILE: new}, **how, **{**LONG, "SECTOR": "25000"}) for name, steps, how in (
            ("", "until:text=New version$," + YES + DONE, {"ends": ANEW, "after": {6: NEW}, "seen": [f"card/{FILE}"]}),
            (", and Play meanwhile", f"play,until:text=New version$,{W}{ASKED}", {"unseen": [f"card/{FILE}"]}),
            (", and Back meanwhile", f"back,{W}{THERE}", {"unseen": [f"card/{FILE}"]}))},
        "many files, and Settings finds nothing": Scene(START + QUIET + OPEN + "expect:text=One moment$,until:text=copy its file onto the$,", card=MUCH, **{**LONG, "SECTOR": "25000"}),
        # nothing new
        "the same one at the start": Scene(START + QUIET, own={FILE: update(RUNS)}, gone=[f"own/{FILE}"]),
        "an older one at the start": Scene(START + QUIET + LATER + "cardout,wait:3000,cardin,wait:4000," + QUIET, own={FILE: update(OLD)}, seen=[f"own/{FILE}"]),
        "the same one": Scene(START + LATER + "card:NEWER," + tells("Nothing to do") + "expect:text=The player has$," + ok, more={"NEWER": {FILE: update(RUNS)}}, seen=[f"NEWER/{FILE}"]),
        "an older one": Scene(START + LATER + "card:NEWER," + tells("Nothing to do") + ok, more={"NEWER": {FILE: update(OLD)}}, seen=[f"NEWER/{FILE}"]),
        "an older one, in Settings": Scene(START + QUIET + OPEN + "expect:text=copy its file onto the$," + f"play,{W}{THERE}", own={FILE: update(OLD)}),
        "its first start": Scene(f"until:text=Nocturne {RUNS}$,{HOME}until:notext=Nocturne {RUNS}," + QUIET, own={FILE: update(RUNS)}, laid=runs, runs=6, seen=[f"own/{FILE}"], **FIRST_START),
        "its first start, behind many files": Scene(f"until:text=Nocturne {RUNS}$,{HOME}until:notext=Nocturne {RUNS}," + QUIET, own={**MUCH, FILE: update(RUNS)}, laid=runs, runs=6, seen=[f"own/{FILE}"], **FIRST_START, **LONG),
        "its file goes when it runs": Scene(START + QUIET, own={FILE: (update(RUNS), 0)}, laid=runs, runs=6, gone=[f"own/{FILE}"]),
        "its file stays while it may still go back": Scene(START + QUIET + "wait:20000,", own={FILE: (update(RUNS), 0)}, laid=runs, runs=6, seen=[f"own/{FILE}"], STARTS="1"),
        # wrong files
        **{f"{name}, and a yes": Scene(asks + YES + tells("Not complete") + "expect:text=Copy the file again.$," + ok + "reset," + START + QUIET, own={FILE: bytes(data)}, seen=[f"own/{FILE}"], after={6: "zeros"})
           for name, data in (("one wrong bit", wrong), ("one wrong bit in the list", list_wrong), ("one wrong bit at the end", end_wrong))},
        **{name: Scene(START + tells(head) + ok + "reset," + START + QUIET, own={FILE: data}, seen=[f"own/{FILE}"]) for name, head, data in (
            ("half of it", "Not complete", half), ("only its first sector", "Not complete", new[:512]), ("less than that", "Not complete", new[:300]), ("nothing in it", "Not complete", b""),
            ("something else with this name", "Not complete", b"RIFF" + bytes(9000)), ("one sector too many", "Not complete", new + bytes(512)), ("one byte too many", "Not complete", new + b"\0"),
            ("zeros instead of it", "Not complete", bytes(len(new))), ("another player", "Wrong player", update(player=b"A07")), ("a later kind of file", "Not this way", update(format=2)),
            ("larger than both places", "Not this way", update(kb=4072)))},
        "a wrong one, in Settings": Scene(START + tells("Not complete") + f"play,{W}" + OPEN + tells("Not complete") + f"play,{W}expect:text=copy its file onto the$,back,{W}{THERE}", own={FILE: half}),
        # the battery
        "a weak battery": Scene("battery:738," + asks + YES + tells("Battery low") + f"expect:text=Charge it a little.$,back,{W}{HOME}", own={FILE: new}, unseen=[f"own/{FILE}"]),
        "a weak battery is charged": Scene("battery:738," + asks + YES + tells("Battery low") + "wait:60000,expect:text=Battery low$,usb:1,battery:760,until:text=Updating$," + DONE, own={FILE: new}, ends=ANEW, after={6: NEW}),
        "a weak battery, with the cable in": Scene("usb:1,battery:738," + asks + YES + DONE, own={FILE: new}, ends=ANEW, after={6: NEW}),
        "a weak battery, and back": Scene("battery:738," + START + OPEN + FIRST_THERE + BACK + f"down,{W}play,{W}" + tells("Battery low") + f"back,{W}{THERE}", laid=runs, runs=6, INSTALLED="2048"),
        # what goes away or fails in between
        **{f"a card comes {what}": Scene(START + LATER + steps, more={"NEWER": {FILE: new}}, unseen=[f"NEWER/{FILE}"], USB=None) for what, steps in {
            "while it charges": f"usb:1,wait:14000,{CHARGES}card:NEWER,until:text=New version$,wait:15000,{ASKED}",
            "while it charges in the dark": NO_LIQUID + "usb:1,wait:45000,expect:dark,card:NEWER,wait:4000,next,until:text=New version$,expect:light,",
            "while the Clock is open": CLOCK + "card:NEWER,wait:4000,expect:text=Clock$,back,until:text=New version$,"}.items()},
        "a card comes while Files is open, and then an alarm": Scene(START + LATER + FILES + f"card:NEWER,wait:4000,expect:text=Files$,{SEVEN}until:rings=1,wait:1500,play,until:rings=0,wait:3000," +
                              "expect:notext=New version,back,until:text=New version$,", more={"NEWER": {FILE: new}}, unseen=[f"NEWER/{FILE}"], **AT_SEVEN),
        "a card without a new version comes while it charges": Scene(START + LATER + f"usb:1,wait:14000,{CHARGES}card:OTHER,until:text=Card ready$,{HOME}wait:14000,{CHARGES}", more={"OTHER": {"x.txt": b"x"}}, USB=None),
        "a card with one that was asked about comes while it charges": Scene(START + LATER + f"usb:1,wait:14000,{CHARGES}card:OTHER,until:text=Card ready$,{HOME}wait:14000,{CHARGES}",
                                                                               more={"OTHER": {FILE: (new, 0)}}, seen=[f"OTHER/{FILE}"], USB=None),
        "the card comes out while it asks": Scene(asks + f"cardout,wait:2500,{HOME}cardin,until:text=New version$,", card={FILE: new}, unseen=[f"card/{FILE}"]),
        **{f"the card comes out after {ms} ms": Scene(asks + YES + f"until:text=Updating$,wait:{ms},cardout," + tells("No card") + f"play,{W}cardin,until:text=New version$," + YES + DONE, card={FILE: update(kb=1200)},
                                                      ends=ANEW, after={6: NEW}, seen=[f"card/{FILE}"], **SLOW) for ms in (0, 400, 900, 1500)},
        "another card meanwhile": Scene(asks + YES + "until:text=Updating$,wait:900,card:OTHER,until:text=No card$,", card={FILE: update(kb=1200)}, more={"OTHER": {FILE: update(OLD, 1200)}}, after={6: "any"}, **SLOW),
        **{f"the storage refuses page {n}": Scene(asks + YES + tells("Not saved") + "expect:text=The player restarts$,play,wait:9000,", own={FILE: new}, ends=PLAIN, after={6: None}, unseen=[f"own/{FILE}"],
                                                  PLACEFAILS=str(n)) for n in (1, 2, 11, 20, 21, 24)},
        # from the head on, page 25, the boot loader decides. As the head may be missing the file is not marked, also where that could be done
        **{f"the storage refuses page {n}, and the player starts anew": Scene(asks + YES + "until:text=Restarting$,expect:notext=Not saved,wait:3000,", card={FILE: new}, ends=ANEW, after={6: NEW if n > 25 else None},
                                                                              unseen=[f"card/{FILE}"], PLACEFAILS=str(n)) for n in (25, 26, 29)},
        # as if somebody had made a file of what lies in a player: its head would do from the beginning
        "one that names this installation, cut short": Scene(asks + YES + tells("Not saved"), own={FILE: update(installed=MARK)}, after={6: None}, PLACEFAILS="12"),
        "one that names this installation": Scene(asks + YES + DONE, own={FILE: update(installed=MARK)}, ends=ANEW, after={6: NEW}),
        "the installation cannot be read": Scene(asks + YES + "until:text=Updating$,sys:1," + tells("Not saved") + "expect:text=The player can't$," + ok, own={FILE: update(kb=1200)}, after={6: "any"},
                                                 unseen=[f"own/{FILE}"], **SLOW),
        # a version that did not start
        "one was given up": Scene(START + tells("It went back") + "expect:text=Version 99.1.0 did$," + ok + "cardout,wait:2000,cardin,wait:3000," + QUIET, own={FILE: (new, 0)}, laid={6: there(NEW)}, after={6: None},
                                  **THREE_TIMES),
        "one was given up, and an older one runs": Scene(START + tells("It went back") + ok, laid={6: there(RUNS), 7: there(NEW)}, runs=6, after={6: RUNS, 7: None}, **THREE_TIMES),
        "a damaged copy of the one that runs was given up": Scene(
            START + QUIET + OPEN + FIRST_THERE, laid={6: there(RUNS), 7: there(RUNS)[:-1] + b"!"}, runs=6, after={6: RUNS, 7: None},
            INSTALLED="2048", GIVENUP=str(mkupdate.number(RUNS))),
        "one was given up, and is gone": Scene(START + QUIET, GIVENUP=GIVEN_UP),
        # the loader could not read it, and the system can: shell/startup.c. INSTALLED: this is the first start of the installed version. The clock is not set
        "one was only misread: once more, before anything is to be seen": Scene(START, laid={6: there(NEW)}, ends=AT_ONCE, **misread()),
        "one was only misread, and another one runs": Scene(START, laid={6: there(RUNS), 7: there(NEW)}, runs=6, ends=AT_ONCE, **misread(UPDATE | LAST)),
        "one was only misread, and then once more: it went back": Scene("anew," + START + went_back, laid={6: there(NEW)}, after={6: None}, **misread()),
        "one was only misread, and an alarm has switched the player on": Scene(
            "anew,until:rings=1,wait:1500,play,until:rings=0,wait:2000,", laid={6: there(NEW)}, after={6: "any"}, WOKEN="0x10",
            CLOCK="2026-12-30 06:59:03" + wakes.chip("2026-12-30 07:00"), **misread()),
        "one was only misread, after a start for the storage in the dark": Scene(
            f"anew,expect:dark,wait:9000,expect:dark,next,{W}expect:light," + QUIET, laid={6: there(NEW)}, LASTHOW="9:258", says="for the storage, in the dark, 3\n", **misread()),
        "one was only misread, and the loader had read all of it": Scene(START, laid={6: there(NEW)}, ends=AT_ONCE, **misread(INSTALLED | WHOLE)),
        "one is damaged indeed: it went back, and not once more for that": Scene(
            START + went_back, laid={6: bytes(hurt)}, after={6: None}, **misread()),
        "one is damaged at its very end": Scene(START + went_back, laid={6: there(NEW)[:-1] + b"!"}, after={6: None}, **misread()),
        "one is damaged, and says that it is longer than its place": Scene(START + went_back, laid={6: bytes(too_long)}, after={6: None}, **misread()),
        # Settings
        "which one is there": Scene(START + OPEN + f"expect:text=Nocturne {RUNS}$,expect:text=copy its file onto the$,play,{W}{THERE}"),
        "which one runs": Scene(START + OPEN + FIRST_THERE + f"play,{W}{THERE}", laid=runs, runs=6, INSTALLED="2048"),
        "which one runs, looked at for long": Scene(START + OPEN + FIRST_THERE + f"wait:6000,expect:notext=Part of it,back,{W}{THERE}", laid=runs, runs=6, INSTALLED="2048"),
        "one that has lost its head": Scene(START + tells("No room") + "expect:text=Go back to the first$," + ok + OPEN + tells("No room") + f"play,{W}expect:text=Part of it is damaged.$," +
                                            BACK + f"down,{W}play,until:text=The player restarts$,wait:3000,", own={FILE: new}, laid={6: bytes(512) + there(RUNS)[512:]}, runs=6, ends=PLAIN, seen=[f"own/{FILE}"], INSTALLED="2048"),
        "one that is damaged": Scene(START + OPEN + "until:text=Part of it is damaged.$,", laid={6: there(RUNS)[:-512] + bytes(512)}, runs=6, after={6: "one with a right head that is not whole"}, INSTALLED="2048"),
        "back to the first, which may not know what the clock has of the alarms": Scene(START + "expect:armed=1," + OPEN + FIRST_THERE + BACK + f"down,{W}play,until:text=The player restarts$,until:bits=0,wait:3000,", laid={6: there(RUNS), 7: old_there}, runs=6, ends=PLAIN, **AT_SEVEN,
                                   after={6: None, 7: None}, INSTALLED="2048"),
        "not back after all": Scene(START + OPEN + FIRST_THERE + BACK + f"play,{W}" + FIRST_THERE + BACK + f"back,{W}" + FIRST_THERE, laid=runs, runs=6, INSTALLED="2048"),
        # where nothing may be written
        "nothing may be written": Scene(START + QUIET + LATER + "cardout,wait:3000,cardin,wait:3000," + QUIET + OPEN + f"expect:text=install it with a$,play,{W}{THERE}", card={FILE: new},
                                        unseen=[f"card/{FILE}"], BUILTIN_WRITE=None),
        "no place for it": Scene(START + QUIET + OPEN + "expect:text=install it with a$,", own={FILE: new}, unseen=[f"own/{FILE}"], PLACES=None),
        "a locked card": Scene("readonly:2,cardout,wait:2000,cardin," + START + LATER + QUIET + OPEN + ASKED + YES + DONE, card={FILE: new}, ends=ANEW, after={6: NEW}),
        # what else goes on
        "a song plays": Scene(START + f"play,{W}play,wait:900,play,wait:600,expect:screen=100,card:NEWER,wait:3000,expect:screen=100,back,{W}back,{W}back,wait:1200,", card={"a.wav": files_test_song()},
                              more={"NEWER": {FILE: new, "a.wav": files_test_song()}}, own={"b.wav": files_test_song()}),
        "a song plays, and a yes": Scene(START + f"play,{W}play,wait:900,play,wait:600,expect:screen=100,back,{W}back,{W}back,{W}{HOME}" + OPEN + ASKED + YES + DONE, own={FILE: (new, 0), "b.wav": files_test_song()},
                                         ends=ANEW, after={6: NEW}),
        "an alarm while it asks": Scene(START + ASKED + SEVEN + "until:rings=1,wait:1500,play,until:rings=0,wait:2000,", own={FILE: new}, unseen=[f"own/{FILE}"], **AT_SEVEN),
        "an alarm switches the player on": Scene(asks + f"power,{W}play,wait:9000,off:90000,wait:700,expect:rings=1,expect:notext=New version,ladder:560,wait:1300,ladder:837,wait:3700,expect:rings=0,"
                                                 f"wait:5000,{HOME}expect:notext=New version,reset," + asks, own={FILE: new}, unseen=[f"own/{FILE}"], CLOCK="2026-12-29 23:00:00 07:00 2"),
        "an alarm while it is written": Scene(asks + YES + "until:text=Updating$," + SEVEN + DONE, own={FILE: update(kb=1200)}, ends=ANEW, after={6: NEW}, **SLOW, **AT_SEVEN),
        "keys while it is written": Scene(asks + YES + "until:text=Updating$," + "back,play,next,prev,m,down," * 3 + DONE, own={FILE: update(kb=1200)}, ends=ANEW, after={6: NEW}, **SLOW),
        "the cable while it is written": Scene(asks + YES + "until:text=Updating$,wait:300,usb:1,wait:600,usb:0," + DONE, own={FILE: update(kb=1200)}, ends=ANEW, after={6: NEW}, **{**PC, "USB": "0"}),
    }
    return scene


def files_test_song():
    n = 22050 * 2 * 20
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


def judged(data):
    """As judge() of updateapp.c: the headline that such a file leads to, or None for the question"""
    if len(data) < 512 or data[:8] != b"NOCTURNE":
        return "Not complete"
    if struct.unpack_from("<H", data, 8)[0] != mkupdate.FORMAT:
        return "Not this way"
    if zlib.crc32(data[:508]) != struct.unpack_from("<I", data, 508)[0]:
        return "Not complete"
    player, version, sectors = struct.unpack_from("<4sII", data, 12)
    if player != b"A02\0":
        return "Wrong player"
    if version <= mkupdate.number(RUNS):
        return "Nothing to do"
    if sectors * 512 != len(data):
        return "Not complete"
    return "Not this way" if sectors > 2 * STEP - ROOM else None


def damaged(seed):
    """A dozen files, each of them damaged in another way, on as many cards: every one is refused, with the right words, and no head gets a place"""
    r = random.Random(seed)
    cards, steps = {}, START + LATER
    for i in range(12):
        data = bytearray(update(kb=r.choice((1, 40, 200))))
        kind = r.randrange(7)
        if kind == 0:  # bits anywhere
            for _ in range(r.randrange(1, 9)):
                data[r.randrange(len(data))] ^= 1 << r.randrange(8)
        elif kind == 1:  # and in the head
            data[r.randrange(512)] ^= 1 << r.randrange(8)
        elif kind == 2:  # cut off
            data = data[:r.randrange(len(data))]
        elif kind == 3:  # a piece is something else
            at, n = r.randrange(len(data)), r.randrange(1, 9000)
            data[at:at + n] = r.randbytes(len(data[at:at + n]))
        elif kind == 4:  # a head that is right, with anything in it
            for _ in range(r.randrange(1, 4)):
                at = r.randrange(10, 505)
                data[at:at + 4] = r.choice((bytes(4), b"\xff" * 4, r.randbytes(4)))
        elif kind == 5:
            struct.pack_into("<I", data, 20, r.choice((0, 1, 15, 16, 17, 0x7fffffff, 0x80000000, 0xffffffff, r.randrange(1 << 32))))
        else:  # nothing right at all
            data = bytearray(r.choice((b"NOCTURNE", b"")) + r.randbytes(r.choice((0, 1, 504, 505, 3000))))
        if kind in (4, 5) and len(data) >= 512:
            struct.pack_into("<I", data, 508, zlib.crc32(data[:508]))
        says = judged(bytes(data))
        cards[f"CARD{i:02}"] = {FILE: bytes(data)}
        steps += f"card:CARD{i:02}," + (f"until:text={says}$,{READ}" if says else f"until:text=New version$,{YES}until:text=Not complete$,{READ}") + f"play,{W}{HOME}wait:900,"
        if not says and zlib.crc32(data[512:]) == struct.unpack_from("<I", data, 24)[0] and zlib.crc32(data[512:16 * 512]) == struct.unpack_from("<I", data, 240)[0]:
            return damaged(seed + 7919)  # only the words in it have changed: that one is right
    return Scene(steps, laid={6: there(RUNS)}, runs=6, more=cards, after={6: RUNS, 7: "any"}, seen=[f"{c}/{FILE}" for c in cards])


KEYS = ["back", "play", "play", "next", "down", "down", "m", "prev", "power", "usb:0", "usb:1", "cardout", "cardin", "cardin", "battery:738", "battery:900", "card:OTHER", "card:SAME", SEVEN[:-1], "wait:50", "wait:300", "wait:900",
        "wait:3000", "sys:9", "sys:0", "sys:0"]


def anything(seed):
    """Whatever comes in between: a version has a right head only if it is whole, and the one that runs is as it was"""
    r = random.Random(seed)
    steps = "".join(f"{r.choice(KEYS)},wait:{r.choice((20, 120, 400, 1500))}," for _ in range(40))
    runs = r.choice((None, 6, 7))
    return Scene(START + steps, card={FILE: update(kb=900)}, own={"B.nocturne": update(NEXT_ONE, r.choice((40, 900, 3000)))}, laid={runs: there(RUNS)} if runs else {}, runs=runs, ends="done: |POWER OFF|RESTART|REBOOT|USB",
                 after={6: "whole", 7: "whole", **({runs: "whole, or back"} if runs else {})}, more={"OTHER": {"x.txt": b"x"}, "SAME": {FILE: update(kb=900)}}, INSTALLED="2048", SEED=str(seed), **{**SLOW, **AT_SEVEN},
                 **({"PLACEFAILS": str(r.randrange(1, 90))} if r.random() < .3 else {}))


def run(name, d, s):
    at = f"{d}/{re.sub('[^A-Za-z0-9]', '_', name)}"
    os.mkdir(at)
    cards = {"card": s.files["card"], "own": s.files["own"], **s.more}
    copied = [c for c in s.more if f"pc:own={c}" in s.steps or f"pc:card={c}" in s.steps]  # what a computer makes of a storage: only that is written which is different
    for which, files in cards.items():
        if which not in copied:
            card_file(f"{at}/{which}", files, "fat32" if which == "own" and s.kind != "large" else s.kind)
    for which in copied:
        subprocess.run(["cp", "--sparse=always", f"{at}/{'own' if f'pc:own={which}' in s.steps else 'card'}", f"{at}/{which}"], check=True)
        v = fat.Volume(fat.opened(f"{at}/{which}"))
        for path, data in s.more[which].items():
            v.add("/" + path, data)
        v.settle()
    before = places(f"{at}/places", s.laid)
    steps = re.sub(r"(card:|pc:own=|pc:card=)([A-Z]+[0-9]*)", lambda m: f"{m[1]}{at}/{m[2]}", s.steps)
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "BUILTIN": f"{at}/own", "BUILTIN_WRITE": "0", "PLACES": f"{at}/places", "SYSTEM": f"{d}/system", **({"UPDATE": str(FIRST + (s.runs - 6) * STEP)} if s.runs else {}), **s.env}
    r = subprocess.run([SIM, f"{at}/card", steps.rstrip(",")], capture_output=True, text=True, errors="replace", env={k: v for k, v in env.items() if v is not None}, timeout=1800)
    said, wrong = "".join(x for x in r.stderr.splitlines(True) if "makecontext" not in x), []
    last = ([x for x in r.stdout.splitlines() if x.strip()] or [""])[-1]
    if r.returncode or "FAILED" in r.stdout or "ERROR" in said or "runtime error" in said or not re.search(s.ends, last) or s.says not in r.stdout:
        wrong.append((r.stdout + said)[-700:].strip() if "ERROR" not in said else said[said.index("ERROR"):][:1800])
    now = Path(f"{at}/places").read_bytes()
    for place, want in (s.after or {}).items():
        found = version_at(now, place)
        if want in (None, "zeros", "any", "whole", "whole, or back"):
            right = found is None if want in (None, "zeros", "any") else found != "one with a right head that is not whole"
            if want == "zeros":
                right = right and now[(place - 6) * STEP * 512:][:STEP * 512] == before[(place - 6) * STEP * 512:][:STEP * 512]
            if want == "whole, or back":  # the version that runs: not one byte of it has changed but its head, on the way back
                a, b = ((x[(place - 6) * STEP * 512:][:STEP * 512]) for x in (before, now))
                right = b == a or (last.startswith("RESTART") and b[8:] == a[8:])
        else:
            right = found == want
        if not right:
            wrong.append(f"in place {place} is {found}, and not {want}")
        if s.runs == place and want == RUNS and now[(place - 6) * STEP * 512:][:STEP * 512] != before[(place - 6) * STEP * 512:][:STEP * 512]:
            wrong.append("the version that runs has changed")
    if s.after is None and now != before:
        wrong.append("something was written")
    volumes = {which: fat.Volume(fat.opened(f"{at}/{which}")) for which in cards if which not in copied}
    for which, v in volumes.items():
        wrong += [f"{which}: {x}" for x in v.check()]
    entries = {f"{which}{e.path}": e.attr for which, v in volumes.items() for e in v.tree()}
    wrong += [f"{f} has not been asked about, it seems" for f in s.seen if entries.get(f, ARC) & ARC]
    wrong += [f"{f} will not be asked about again" for f in s.unseen if not entries.get(f, 0) & ARC]
    wrong += [f"{f} is still there" for f in s.gone if f in entries]
    for which, v in volumes.items():  # nothing but that has changed in the files
        names = {f"{which}/{n}": (x[0] if isinstance(x, tuple) else x) for n, x in cards[which].items()}
        there_now = {f"{which}{p}": x for p, x in v.files().items()}
        wrong += [f"{n} has changed" for n, x in names.items() if n not in s.gone and there_now.get(n, b"-") != x]
    subprocess.run(["rm", "-r", at], check=True)
    return wrong


def system(d):
    """The firmware image, as far as this needs it: the word that a version is made for, and the startup picture"""
    body = image.joined([("NOCBOOT ART", (HERE.parent / "os/art/boot.art").read_bytes())])
    Path(d, "system").write_bytes(bytes(16) + struct.pack("<I", MARK) + bytes(492) + body)


def main():
    seed, many = int(os.environ.get("SEED", 1)), int(os.environ.get("MANY", 6))
    all_ = scenes()
    all_.update({f"damaged {seed * 1000 + i}": None for i in range(many)})
    all_.update({f"anything {seed * 1000 + i}": None for i in range(many * 2)})
    all_.update({n: None for n in sys.argv[1:] if re.fullmatch(r"(damaged|anything) \d+", n)})
    names, bad = [n for n in all_ if not sys.argv[1:] or any(a in n for a in sys.argv[1:])], 0
    made = lambda n: all_[n] or (damaged if n.startswith("damaged") else anything)(int(n.split()[1]))
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        system(d)
        for n, wrong in zip(names, pool.map(lambda n: run(n, d, made(n)), names)):
            print(("FAIL  " if wrong else "ok    ") + n + "".join("\n      " + w for w in wrong), flush=True)
            bad += bool(wrong)
    print(f"{bad} failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
