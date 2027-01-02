#!/usr/bin/env python3
"""The player's own storage takes nothing: does the player say so, and what helps, wherever it keeps something from the listener? And does it ask for a
card or for a computer only where one is needed? Everything nand_closed() can answer (nand.h) is gone through.
closed_test.py [part of a name]...

A version that never writes to this storage (nand_writes 0: here without BUILTIN_WRITE) says what it always said, whatever the storage is like. One that
does write there says it as long as the storage is closed and there is no card, and at no other time."""
import subprocess
import sys

import drive_test as cable
import files_test as F
import rename_test as N
import space_test as S
from files_test import CARD, OWN, Run, check, fill
from rename_test import tones
from space_test import DOWN, M, NEXT, OPEN, SONG, UP, setting, tile

PLAY = "play,wait:300,"

F.CHECKS.clear()  # only those from here on
HOME = "wait:3500,"
SHORT = "Built-in: see Settings"
NOW, WEAK, WORN, WRONG = SAYS = (  # the sentences below the row in Settings, in their lines
    ("Nothing can be", "saved until you", "switch off and on"), ("Nothing can be", "saved until the", "player is charged"),
    ("Worn out:", "everything still", "plays, but nothing", "more can be saved"), ("Everything still", "plays, but nothing", "is saved until a", "computer repairs it"))
LINES = {line for words in SAYS for line in words}
READS, WRITES = {"BUILTIN_WRITE": ""}, {"BUILTIN_WRITE": "0"}  # which version it is; the second one can write as long as nothing is wrong
CLOSED = 1, -1, -2, -3, -4, -5, -6
FULL_BATTERY, EMPTY_BATTERY = 830, 740
OWN_FILES = {"/Books": None, "/Books/The Sea.txt": b"A page has room for ten lines, and this book has many more.\n\n" * 60, "/Empty": None,
             "/Music": None, "/Music/Harbour": None, "/REC": None, **tones(60, "/Music/Harbour/One.wav", "/Music/Harbour/Two.wav"), **tones(5, "/REC/MEMO0001.WAV")}
CARD_FILES = {"/Music": None, "/Music/Kites": None, **tones(60, "/Music/Kites/Low Tide.wav")}


def begins(text): return text.split(",")[0] + "$" * ("," not in text)  # a comma ends a step
def there(*texts): return "".join(f"expect:text={begins(t)}," for t in texts)
def missing(*texts): return "".join(f"expect:notext={begins(t)}," for t in texts)


def start(d, card=None, own="own"):
    r = Run(d, card, own)
    fill(r.v[OWN], OWN_FILES)
    if card:
        fill(r.v[CARD], CARD_FILES)
    return r


# ---- Settings, Storage

@check("Settings, Storage")
def row(d):
    """below the row of this storage, whatever is in the slot. Its size is there all the time, and in Files how much of it is free"""
    n = 0
    for card in None, "fat32", "locked":
        r = start(d, card and "fat32", lambda p: F.make(p, "fat32", 3810, 16384, 1024, 0))  # below 1 GB Settings does not say how much is free
        begin = ("readonly:2,cardout,wait:900,cardin,wait:900," if card == "locked" else "") + HOME + setting("own")
        look = DOWN + UP + "wait:300," + there("4 GB")
        steps = begin + look + missing(*LINES)
        for shut in CLOSED:
            steps += f"shut:{shut}," + look + missing(*LINES, SHORT) + there("4 of 4 GB free")
        r.go(steps, **READS)
        steps = begin + look + missing(*LINES, SHORT) + there("4 of 4 GB free")
        for shut in CLOSED:
            for battery, plugged in (FULL_BATTERY, 0), (EMPTY_BATTERY, 0), (EMPTY_BATTERY, 1):
                words = {-1: WORN, 1: WEAK if battery == EMPTY_BATTERY and not plugged else NOW}.get(shut, WRONG)
                steps += f"shut:{shut},battery:{battery},usb:{plugged}," + look + there(*words) + missing(*LINES - set(words), SHORT, "4 of 4 GB free")
                n += 1
            steps += f"usb:0,battery:{FULL_BATTERY}," + DOWN + "wait:300," + missing(*LINES, SHORT) + UP  # the next row is about the card
        r.go(steps, **WRITES)
        for env in READS, WRITES:
            r.go("shut:-2," + HOME + F.TO_FILES[len("wait:3000,"):] + there("4 of 4 GB free") + missing(*LINES), **env)
    return f"{n} times"


# ---- everywhere else

# The way there; the variables; what a version says that never writes there; whether it is all the same if there is a card
FILES = tile("files")
PLACES = {
    "Recorder": (tile("recorder"), {}, "Insert an SD card", 0),
    "Recorder, Play": (tile("recorder") + OPEN, {}, "Insert an SD card", 0),
    "Recorder, a memo in the player": (tile("recorder") + DOWN + NEXT + "wait:400,", {}, "Needs a computer", 1),
    "a favorite": (SONG + M + DOWN * S.IN_SONG["favourite"] + OPEN, {}, "Insert an SD card", 0),
    "Radio, Record": (S.RADIO + M + DOWN + OPEN, {}, "Insert an SD card", 0),
    "a pattern": (tile("pulse") + UP + NEXT + "wait:2000,", {}, "Insert an SD card", 0),
    "Pulse, Record 1 minute": (tile("pulse") + DOWN * 8 + NEXT + "wait:900,", {}, "Insert an SD card", 0),
    "the days of Steps": (tile("steps") + "wait:900,", S.WALKS, "Days need a card", 0),
    "a page of a book": (tile("books") + OPEN + "wait:1200," + NEXT + "wait:2500,", {}, "Insert an SD card", 0),
    "Files, a file": (FILES + "{own}" + OPEN * 2 + NEXT + "wait:400,", {}, "Only a computer can", 1),
    "Files, an empty folder": (FILES + "{own}" + OPEN + DOWN + OPEN + "wait:500,", {}, "Only a computer can", 1),
}
KEPT = "a favorite", "a pattern", "the days of Steps", "a page of a book"  # in the player itself, and on a card only if that can never be written again


def try_it(r, what, steps, **env):
    try:
        r.go(steps, **env)
    except AssertionError as e:
        raise AssertionError(f"{what}: {str(e)[-500:]}") from None


@check("without a card")
def nowhere(d):
    """What helps is said instead of what else would have to be there, and only if the storage is closed"""
    r = start(d)
    kept = r.keep()
    n = 0
    for name, (steps, env, always, _) in PLACES.items():
        for version, shut in (READS, 0), (READS, 1), (READS, -2), (WRITES, 0), (WRITES, 1), (WRITES, -1), (WRITES, -2), (WRITES, -6):
            says, never = ([always], [SHORT]) if version is READS else ([SHORT], [always]) if shut else ([], [always, SHORT])
            try_it(r, f"{name}, {'a version that writes' if version is WRITES else 'one that only reads'}, {shut}",
                   f"shut:{shut}," + HOME + steps.replace("{own}", "") + there(*says) + missing(*never), **version, **env)
            r.back(kept)
            n += 1
    return f"{n} times"


@check("with a card")
def on_a_card(d):
    """All that is new goes to the card, or it is said what is wrong with that. Only what is in the player itself stays as it is; and if that has closed only for
    now, what belongs there does not go anywhere else"""
    r = start(d, "fat32")
    kept = r.keep()
    n = 0
    for name, (steps, env, always, its_own) in PLACES.items():
        for shut in 1, -2:
            for locked in 0, 1:
                begin = f"shut:{shut}," + ("readonly:2,cardout,wait:900,cardin,wait:900," if locked else "") + HOME
                says = [SHORT] if its_own or (shut > 0 and name in KEPT) or (locked and name == "Recorder, Play") else ["Card is locked"] if locked else []
                try_it(r, f"{name}, {'locked' if locked else 'a card'}, {shut}", begin + steps.replace("{own}", DOWN) + there(*says) + missing(*{always, SHORT} - set(says)), **WRITES, **env)
                r.back(kept)
                n += 1
    return f"{n} times"


@check("it closes just then")
def just_then(d):
    """The first, the second.. write to it goes wrong: nobody is told that it may be full, or to get a card"""
    n = 0
    r = start(d)
    kept, files = r.keep(), r.files()
    for name in "a favorite", "a pattern", "Pulse, Record 1 minute", "Radio, Record":
        steps, env, always, _ = PLACES[name]
        for nth in range(1, 6):
            try_it(r, f"{name}, write {nth}", HOME + steps + ("wait:4000," if "ecord" in name else "") + "state," + missing(always, "Can't save: is it full?"), BUILTIN_WRITE=nth, **env)
            r.back(kept)
            n += 1
    for what, steps in (("a new name", N.Pilot(*files).new_name(OWN, "/Books/The Sea.txt", "Lake", "")), ("a new folder", N.Pilot(*files).new_folder(OWN, "/Music", "Lake", ""))):
        cut = steps.rindex("play,")
        for shut in 0, 1, -2:
            try_it(r, f"{what}, {shut}", F.TO_FILES + steps[:cut] + f"shut:{shut}," + steps[cut:] + "wait:900," + (there if shut else missing)(SHORT), **WRITES)
            assert (r.files() == files) == bool(shut), f"{what}, {shut}: {'something' if shut else 'nothing'} has changed"
            r.back(kept)
            n += 1
    return f"{n} times"


@check("a recording ends")
def recording(d):
    """What to do then: starting the player anew, unless it has done so already and that did not help, or the battery is too weak for that"""
    r = start(d)
    kept = r.keep()
    for shut, battery, says in (1, FULL_BATTERY, "Restart the player"), (1, EMPTY_BATTERY, SHORT), (-6, FULL_BATTERY, SHORT):
        r.go(HOME + tile("recorder") + "play,wait:2500," + f"battery:{battery},shut:{shut},until:text=Can't save$," + there(says) + missing(*{SHORT, "Restart the player"} - {says}), **WRITES)
        r.back(kept)


@check("where recordings are to go")
def to_where(d):
    """The page of the Recorder where that is chosen, and Play on it: with a card it could be the player, and without one it is the player already"""
    way = tile("recorder") + "wait:900," + NEXT + "wait:600,expect:text=Save to$," + DOWN + OPEN
    for card, always in (None, "Insert an SD card"), ("fat32", "Can't save there"):
        r = start(d, card)
        kept = r.keep()
        for version, shut in (READS, 0), (READS, -2), (WRITES, 0), (WRITES, 1), (WRITES, -2):
            says = [always] if version is READS or not shut and not card else [SHORT] if shut else []
            try_it(r, f"{card}, {'a version that writes' if version is WRITES else 'one that only reads'}, {shut}",
                   f"shut:{shut}," + HOME + way + there(*says) + missing(*{always, SHORT} - set(says)), **version)
            r.back(kept)


@check("Files")
def files(d):
    """An empty storage, and where a copy may go"""
    r = Run(d, None, "own")
    way = "Add files: Settings, Storage, Copy files"
    for version, shut, says in (READS, 0, way), (READS, -2, way), (WRITES, 0, way), (WRITES, -2, SHORT):
        r.go(f"shut:{shut}," + F.TO_FILES + NEXT + "wait:400," + there(says) + missing(*{way, SHORT} - {says}), **version)
    r = start(d, "fat32")
    to = F.TO_FILES + OPEN + NEXT + "wait:300," + DOWN + OPEN + "expect:text=Copy to$," + DOWN
    for version, shut, says in ((READS, 0, ("Only a computer", "can copy to it", "Settings, Storage")), (READS, -2, ("Only a computer", "can copy to it", "Settings, Storage")), (WRITES, 0, ()),
                                (WRITES, 1, ("Can't be changed", SHORT)), (WRITES, -2, ("Can't be changed", SHORT))):
        r.go(f"shut:{shut}," + to + there(*says) + missing(*{"Only a computer", "can copy to it", "Can't be changed", "Settings, Storage", SHORT} - set(says)), **version)
        r.go(f"shut:{shut}," + to + OPEN + (there("Can't be changed" if version is READS else SHORT) + "until:text=Copy to$," if says else missing("Can't be changed", SHORT)), **version)


@check("a computer at the cable")
def at_the_cable(d):
    """It can only copy from the player then, and that is what it says, not that a card is missing. With a card it is told to use that one"""
    for card in None, "fat32":
        r = start(d, card)
        for version, shut in (READS, 0), (READS, -2), (WRITES, 0), (WRITES, -1), (WRITES, -2):
            only = "You can only copy from the player"
            says = {None: [only] if version is READS or shut else [], "fat32": ["Use the SD card"] if version is READS or shut else ["Player or SD card"]}[card]
            r.go(f"shut:{shut}," + HOME + cable.READY + "wait:900," + there(*says) + missing(*{SHORT, only, "Insert an SD card to copy files to it"} - set(says)),
                 **{**version, "USB": 1, "PC": 1, "SECTOR": 300, "WRITE": 60, "NAND": 300, "NANDWRITE": 600})



# ---- what else can be the matter, and is not to be taken for that

LOCK = "readonly:2,cardout,wait:900,cardin,wait:900,"
IN_FILES = F.TO_FILES[len("wait:3000,"):]


def fill_up(v, leave=0):
    """Until only so many KB are free"""
    v.add("/fills.bin", bytes((sum(not v.fat(c) for c in range(2, v.clusters + 2)) * v.size // 1024 - leave) * 1024))
    v.settle()


@check("the player is full")
def no_room_left(d):
    """No card is missing then, and nothing is closed"""
    r = start(d)
    fill_up(r.v[OWN])
    kept = r.keep()
    says = {"Recorder": "The player is full", "Recorder, Play": "Delete some first", "Radio, Record": "The player is full"}
    names = "Recorder", "Recorder, Play", "a favorite", "Radio, Record", "a pattern", "Pulse, Record 1 minute", "the days of Steps", "a page of a book"
    for name in names:
        steps, env, always, _ = PLACES[name]
        try_it(r, name, HOME + steps + there(says.get(name, "Can't save: is it full?")) + missing(always, SHORT, "Insert an SD card"), **WRITES, **env)
        r.back(kept)
    return f"{len(names)} places"


@check("a card that cannot be changed")
def card_stays(d):
    """Files says what is the matter with it: a computer cannot change it either. It may be locked, or have been taken out in the middle of something
    and not be put in order again, as it refuses every write"""
    locked = start(d, "fat32")
    locked.v[CARD].add("/Empty", None)
    locked.v[CARD].settle()
    p = N.Pilot(*locked.files())
    n = 0
    for version in READS, WRITES:
        for shut in 0, -2:
            for path, way in ("/Empty", "play,wait:700,"), ("/Music/Kites", "next,wait:700,"):
                try_it(locked, f"{path}, locked, {version}, {shut}", LOCK + f"shut:{shut}," + HOME + IN_FILES + p.into(CARD, path) + way + there("Card is locked") + missing("Only a computer can", SHORT), **version)
                n += 1
    r = Run(d, lambda q: F.make(q, "fat32", 100, 1024))
    fill(r.v[CARD], {"/Empty": None, "/Music": None, "/Long.txt": bytes(400000)})
    p = N.Pilot(*r.files())
    steps = F.before(p.do("copy", CARD, "/Long.txt", CARD, "/Music"))
    r.go(F.TO_FILES + steps[:steps.rindex("play,")] + "wait:900,play,wait:900,cardout,until:text=You took the card$", WRITE=20000)
    assert F.busy(r.v[CARD])
    kept = r.keep()
    for path, way in ("/Empty", "play,wait:700,"), ("/Long.txt", "next,wait:700,"):
        try_it(r, f"{path}, cut short", "readonly:1," + HOME + IN_FILES + p.into(CARD, path) + way + there("Can't write to card") + missing("Only a computer can", "The card is locked", "Card is locked"))
        r.back(kept)
        n += 1
    return f"{n} times"


@check("a folder that cannot be read")
def unreadable(d):
    """In the player there is no card to be checked"""
    r = start(d)
    p = N.Pilot(*r.files())
    r.go(HOME + IN_FILES + p.into(OWN, "/Music") + "shut:3,play,wait:900," + there("Can't be read", "Keep a copy of your") + missing("Check the card."), **WRITES)


@check("a copy that cannot go on")
def copy_ends(d):
    """The player's storage closes under it, the first time it writes, the second.. Settings says what helps"""
    r = start(d, "fat32")
    kept = r.keep()
    p = N.Pilot(*r.files())
    job = F.before(p.do("copy", CARD, "/Music/Kites/Low Tide.wav", OWN, "/Empty"))
    n = 0
    for nth in 1, 2, 3, 5, 9:
        try_it(r, f"write {nth}", F.TO_FILES + job + "until:text=Not finished$,wait:300," + there(SHORT if nth == 1 else "saved there. Built-in:") + missing("copy of your files", "saved there. Keep a", "Not everything was"), BUILTIN_WRITE=nth)
        r.back(kept)
        n += 1
    return f"{n} times"


@check("nothing on it yet")
def nothing_yet(d):
    """Play leads to the page that copies. If neither of them takes something from a computer it says why"""
    n = 0
    copies = "Copy files"
    ways = {"Music": OPEN + "wait:600,", **{k: tile(k.lower()) + "wait:600," for k in ("Photos", "Videos", "Books")}}
    for card, own in (None, "own"), (None, "broken"), ("fat32", "own"), ("locked", "own"), ("locked", "broken"):
        r = Run(d, card and "fat32", "own")
        if own == "broken":
            with open(r.own, "r+b") as f:  # no file system is left on it
                f.write(bytes(8 << 20))
        for version, shut in (READS, 0), (WRITES, 0), (WRITES, 1), (WRITES, -1), (WRITES, -2), (WRITES, -6):
            says = copies
            if card != "fat32" and (own == "broken" or shut < 0):
                says = "Card is locked" if card else SHORT if own == "own" else "Insert an SD card"
            for name, way in ways.items():
                try_it(r, f"{name}, card {card}, player {own}, {version}, {shut}", LOCK * (card == "locked") + f"shut:{shut}," + HOME + way + there(says) + missing(*{SHORT, "Card is locked", "Insert an SD card"} - {says}), **version)
                n += 1
    return f"{n} times"


# ---- recordings: they go to the storage that is chosen, and to the other one whenever that does not take them

TO_CARD, TO_PLAYER, WAV = 0, 4, 2  # QUALITY: settings.h
SAID = {CARD: "Saved on the card$", OWN: "Saved in the player$"}
ROOM = {CARD: "The card has room$", OWN: "The player has room$"}
FULL = {CARD: "The card is full$", OWN: "The player is full$"}
TO_TAPE = M + DOWN + OPEN  # in the radio's menu; it is there for the end, too


def heard(data):
    """So many seconds of sound are in it, says the computer"""
    return len(subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"], input=data, capture_output=True, check=True).stdout) / 16000


def recorded(r, before):
    """What is new in the folders of both storages, and how long it is"""
    now = r.files()
    return [{p: round(heard(c)) for p, c in now[s].items() if p.startswith("/REC/") and c and p not in before[s]} for s in (CARD, OWN)]


@check("a recording, and one is full")
def full(d):
    """What the chosen one has no room for goes to the other one, whether a card knows that it is full or not"""
    n = 0
    for chosen, other in (CARD, OWN), (OWN, CARD):
        for leave in 0, 3000:  # KB: a few seconds would not be refused, but be of no use
            for counted in (1, 0) if chosen == CARD else (1,):
                r = start(d, "fat32")
                v = r.v[chosen]
                fill_up(v, leave + 8192 * (chosen == OWN))
                if not counted:
                    v.put(v.ss + 488, b"\xff" * 4)
                before, kept = r.files(), r.keep()
                how = {"QUALITY": TO_PLAYER if chosen == OWN else TO_CARD, **WRITES}
                for name, steps in (("the Recorder", HOME + "wait:400," * counted + tile("recorder") + "wait:3000," * counted + "play,wait:6000,back,until:text=" + SAID[other] + ","),
                                    ("the radio", HOME + S.RADIO + TO_TAPE + "wait:6000," + TO_TAPE + "until:text=" + SAID[other] + ","),
                                    ("Pulse", HOME + tile("pulse") + DOWN * 8 + NEXT + "until:text=" + SAID[other] + ",")):
                    if leave and chosen == CARD and (not counted or name != "the Recorder"):  # nobody else counts a card, and it does not know itself that it is nearly full
                        continue
                    try_it(r, f"{name}, {('card', 'player')[chosen]}, {leave} KB, {counted}", steps, **how)
                    new = recorded(r, before)
                    assert not new[chosen] and len(new[other]) == 1 and min(new[other].values()) >= 4, f"{name}: {new}"
                    r.back(kept)
                    n += 1
    return f"{n} times"


@check("a recording, and both are full")
def both_full(d):
    """There is no folder for them on the card yet, and no room for one"""
    r = start(d, "fat32")
    fill_up(r.v[CARD])
    fill_up(r.v[OWN], 8000)
    kept = r.keep()
    for chosen in CARD, OWN:
        how = {"QUALITY": TO_PLAYER if chosen == OWN else TO_CARD, **WRITES}
        r.go(HOME + tile("recorder") + "wait:2000," + there(FULL[chosen][:-1]) + "play,wait:300," + there("Delete some first") + "expect:screen=12,", **how)
        r.go(HOME + S.RADIO + "".join(TO_TAPE + there(why[:-1]) + missing("Can't write to card", "Saved") + "wait:3000," for why in (FULL[CARD], FULL[chosen])), **how)  # it does not know that before
        r.back(kept)


@check("a recording, and the card gets full")
def gets_full(d):
    """All that there is room for is kept, and the next one goes into the player. The Recorder counts the card and takes one with 16 MB at least; the radio does not.
    What tells that something went wrong takes no answer in its first 0.7 seconds"""
    for name, leave, rate, steps, how in (
            ("the Recorder", 17000, 48000, tile("recorder") + "wait:3000,play,until:text=Card full$,expect:text=" + ROOM[OWN] + ",wait:800,back,wait:900,m,wait:300,play,wait:6000,back,", {"QUALITY": WAV, "NANDCOPY": 300000}),
            ("the radio", 400, 24000, S.RADIO + TO_TAPE + "until:text=Card full: saved$,wait:3000," + TO_TAPE + "wait:6000," + TO_TAPE, {"QUALITY": TO_CARD})):
        r = start(d, "fat32")
        fill_up(r.v[CARD], leave)
        before = r.files()
        try_it(r, name, HOME + steps + "until:text=" + SAID[OWN] + ",", **how, **WRITES)
        new = recorded(r, before)
        assert len(new[CARD]) == len(new[OWN]) == 1 and min(new[OWN].values()) >= 4, f"{name}: {new}"
        assert leave * 1024 / rate - 4 <= min(new[CARD].values()) <= leave * 1024 / rate, f"{name}: {new}, and there was room for {leave * 1024 / rate:.0f} s"


@check("a recording, and it is refused")
def refused(d):
    """The card takes nothing any more, in the middle of one or from the start; or the player's storage closes. What was recorded by then can be heard, the page
    says where there is room, and there the next one goes. The card is not asked again before it comes anew"""
    r = start(d, "fat32")
    before, kept = r.files(), r.keep()
    for chosen, other, breaks in (CARD, OWN, "readonly:1,"), (OWN, CARD, "shut:1,"):
        for quality in 0, WAV:
            how = {"QUALITY": quality + (TO_PLAYER if chosen == OWN else TO_CARD), "NANDCOPY": 300000, **WRITES}  # this image is so small that WAV would have gaps
            again = "play,wait:6000,back,until:text=" + SAID[other] + ","
            r.go(HOME + tile("recorder") + "play,wait:9000," + breaks + "until:text=Can't save$," + "expect:text=Saved up to 0:0,expect:text=" + ROOM[other] + ",wait:800,back,wait:900," + again, **how)
            new = recorded(r, before)
            assert len(new[chosen]) == len(new[other]) == 1 and min(new[chosen].values()) >= 5 and min(new[other].values()) >= 4, f"{chosen}, quality {quality}: {new}"
            r.back(kept)
            r.go(HOME + tile("recorder") + "wait:3000," + breaks + again, **how)  # refused from the start: nobody notices
            new = recorded(r, before)
            assert not new[chosen] and len(new[other]) == 1, new
            r.back(kept)
        r.go(HOME + S.RADIO + TO_TAPE + "wait:9000," + breaks + "until:text=Recording cut short$,wait:3000," + TO_TAPE + "wait:6000," + TO_TAPE + "until:text=" + SAID[other] + ",", **how)
        new = recorded(r, before)
        assert len(new[chosen]) == len(new[other]) == 1 and min(new[chosen].values()) >= 4, f"radio, {chosen}: {new}"
        r.back(kept)
    comes_anew = "back,wait:900,readonly:0,cardout,wait:900,cardin,wait:2500,play,wait:900,"
    r.go(HOME + tile("recorder") + "wait:3000,readonly:1,play,wait:6000,back,until:text=" + SAID[OWN] + "," + comes_anew + "play,wait:6000,back,until:text=Saved$,", QUALITY=TO_CARD, **WRITES)


@check("where recordings go")
def where(d):
    """The page about that shows where the next one goes, not what was wished; and nobody can choose what is full"""
    page = HOME + tile("recorder") + "wait:2000," + NEXT + "wait:300," + DOWN
    r = start(d, "fat32")
    kept = r.keep()
    r.go(page + "expect:text=SD card$," + PLAY + "expect:text=Player$," + PLAY + "expect:text=SD card$,", **WRITES)
    for full in CARD, OWN:
        fill_up(r.v[full], 8000 * (full == OWN))
        is_there = "expect:text=" + ("SD card$," if full == OWN else "Player$,")
        r.go(page + is_there + PLAY + "expect:text=" + FULL[full] + ",wait:3000,back,wait:900," + NEXT + "wait:300," + DOWN + is_there, QUALITY=TO_CARD if full == CARD else TO_PLAYER, **WRITES)
        r.back(kept)


if __name__ == "__main__":
    F.main(sys.argv[1:], "closed.")
