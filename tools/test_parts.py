#!/usr/bin/env python3
"""Parts of the system share their place in memory (os/link.ld), so only one of each kind is there: nobody else may use what
is in them, but for the few names here, or be put in there by the linker (*ape.o is tape.o, too). Compares the names that the
compiled files need and have, and reads the linker's map. Some functions of files that are always there are linked with the only part
that needs them. And there has to be room for more code that is always there, and for variables. With --sizes it says who takes how much of that.
Needs arm-none-eabi-nm and arm-none-eabi-objdump."""
from collections import Counter
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import image

LEAST = 800  # bytes that have to be free for code that is always there: docs/DEVELOPING.md, Room for more
LEAST_VARIABLES = 64  # and in each of the places that take any variable
START = ".start", ".again", ".unpack"  # what is only there at the start, what player_start_code() brings back with it, and what puts it there
# What is read for a moment: the light at the start, over the first of that, and once more at the end (AT_LIGHT in hw.h). The colors that lie with it are also
# for the page that writes a new version, when no song plays (updateapp.c). Then what draws the pictures in short lists, for the memory in which the storages
# read ahead (AT_FIGURE), what FatFs needs seldom, for the same place (AT_RARE), and what reads and writes the settings and reads a theme.txt (keep.c, AT_SETTINGS), reads a folder for the list on show (AT_LIST) or sets the clock (clockapp.c, SETS), for the one where pictures are made. Each with what says
# that it is there, and how many functions ask that
BRIEF = {".trial": ("the end of a trial", "trial_code", 1), ".light": ("the light", "player_light", 4), ".figure": ("the pictures in short lists", "figures", 2),
         ".charge_draws": ("what draws the liquid", "drawer", 3), ".rare": ("what FatFs needs seldom", "rare_code", 4), ".ripple": ("the rings of light", "ripple_code", 2), ".settings": ("the settings and a theme of the listener's own", "settings_code", 3), ".folder": ("what reads a folder", "folder_code", 1),
         ".clock_set": ("what sets the clock", "set_code", 1)}
BUILD = Path(__file__).resolve().parent.parent / "os/build"
PARTS = {"photos": ["photos"], "videos": ["videos"], "books": ["books"], "recorder": ["recapp", "recorder", "adc"], "recordings": ["memos"], "clock": ["clockapp"], "alarms": ["alarmsapp"], "what rings": ["ringapp"], "equalizer": ["toneapp"],
         "library": ["libapp"], "library of large collections": ["bigapp"], "radio": ["radioapp", "dial"], "files": ["files"], "file questions": ["fileask"], "file jobs": ["filejob"], "card": ["card"], "steps": ["stepsapp"], "Pulse": ["pulseapp", "shapes"], "the instrument of Pulse": ["synth", "minute"], "Liquid": ["liquidapp"], "copying by USB": ["usbapp", "usbdisk"],
         "an alarm at a computer": ["usbalarm"], "languages": ["langapp"], "the liquid while it charges": ["chargeapp"], "updates": ["updateapp"], "how it is recorded": ["recsetapp"], "voices and clips": ["clipapp"],
         "letters for names": ["nameapp"], "new names": ["namejob"], "EPUB": ["epubapp"], "this player": ["aboutapp"], "the shelf of films": ["shelf"], "the shelf of books": ["bookshelf"], "covers of EPUBs": ["bookcover"],
         "the search for covers": ["coverfind"], "covers from JPEG": ["coverjpeg"], "covers from BMP": ["covermore"], "covers from PNG": ["coverpng"],
         "the file of covers": ["coverkeep"],
         "the second look of the visualizer": ["coverviz"],
         "MP3": ["mp3"], "AAC": ["aac", "m4a"], "FLAC": ["flac"], "OGG": ["vorbis"], "WMA": ["wma"], "APE": ["ape"], "MP2": ["mp2", "wav"],
         "films' pictures": ["mjpeg", "videos"],  # with some of videos.c (WITH_FILM)
         "the radio's own": ["radio", "radio_hw", "tapes"], "MP3 of recordings": ["mp3enc"], "the noise filter": ["quiet"]}
WITH = {"file jobs": {"fs"}, "new names": {"fs"}, "equalizer": {"shell", "eq"}, "clock": {"shell"}, "videos": {"shell", "player"}, "films' pictures": {"shell", "player"}, "recorder": {"shell", "fs"}, "radio": {"shell"}, "Liquid": {"shell"},
        "the radio's own": {"audio", "shell"}, "copying by USB": {"usbalarm"}, "an alarm at a computer": {"usbdisk"}, "updates": {"fs", "nand"}, "voices and clips": {"fs", "player", "room"}}  # some functions or variables of these lie there, too
# who may use what of them, once it has been loaded
MAY = {("player", "MP3"): {"codec_mp3"}, ("player", "FLAC"): {"codec_flac"}, ("player", "AAC"): {"codec_aac", "codec_m4a"},
       ("player", "OGG"): {"codec_vorbis"}, ("player", "WMA"): {"codec_wma"}, ("player", "APE"): {"codec_ape"}, ("player", "MP2"): {"codec_mp2", "codec_wav"},
       ("shell", "recorder"): {"recapp_open", "recapp_key", "recapp_pump", "recapp_redraw", "recapp_busy", "recapp_title", "rec_active"},
       ("powermenu", "recorder"): {"rec_stop", "rec_pump"},
       ("mjpeg", "videos"): {"film_more", "film_send"},
       ("shell", "the radio's own"): {"radio_start", "radio_stop", "radio_search", "radio_poll", "radio_keep", "radio_piece", "sound_at", "tape_end", "tape_stop"},
       ("powermenu", "the radio's own"): {"radio_stop"},
       **{(user, "MP3 of recordings"): {"enc_open", "enc_add", "enc_rest", "enc_taken", "enc_info"} for user in ("recorder", "tapes")},
       ("dial", "the radio's own"): {"radio_piece"},
       ("recorder", "the noise filter"): {"quiet_open", "quiet"},
       ("radioapp", "the radio's own"): {"radio_start", "radio_stop", "radio_search", "radio_keep", "radio_tune", "radio_letters", "station_at",
                                         "tape_start", "tape_end", "tape_stop", "tape_secs"},
       # what the parts for covers share lies behind each of them (.cover_vars)
       **{(part, "the search for covers"): {"art", "j", "unit", "fresh", "org_x", "org_y", "thumb"} for part in ("coverjpeg", "covermore", "coverpng", "coverkeep")},
       ("pulseapp", "the instrument of Pulse"): {"synth", "synth_moods", "synth_tunes", "synth_open", "synth_play", "synth_start", "synth_strike", "synth_piece",
                                                "minute_begins", "minute_goes", "minute_part", "minute_ends"},
       ("bookshelf", "covers of EPUBs"): {"bookcover"},
       ("shelf", "videos"): {"places"},  # that stays when the program has gone (EXTRA)
       ("usbapp", "an alarm at a computer"): {"alarm_rings", "alarm_rang", "alarm_tick", "alarm_scene", "alarm_key", "alarm_close", "alarm_missed"},  # the last one is a variable of Copy files
       ("usbalarm", "copying by USB"): {"usb_lend", "usb_alone", "ahead"}}


def names(path):
    has, needs = set(), set()
    for line in subprocess.check_output(["arm-none-eabi-nm", "-g", str(path)], text=True).splitlines():
        kind, name = line.split()[-2:]
        (needs if kind in "Uw" else has).add(name)
    return has, needs


MAP = (BUILD.parent / "a02os.map").read_text()
LINKED = sorted(BUILD.parent / p for p in re.findall(r"^LOAD (build/\S+\.o)$", MAP, re.M))  # an object of a file that is gone may still lie there
files = {p.stem: names(p) for p in LINKED}
at = {name: int(address, 16) for address, _, name in re.findall(r"^(\w+) (\w) (\S+)$",
      subprocess.check_output(["arm-none-eabi-nm", str(BUILD.parent / "a02os.elf")], text=True), re.M)}
SHARED = [(at["art_wall"], at["art_wall"] + at["__app_most"]), (at["__lists_start"], at["__lists_end"]),
          (at["__codec_start"], at["__codec_start"] + at["__codec_most"]), (at["usb_stays_part"], at["usb_stays_part"] + at["__usb_stays_most"])]


ALWAYS = "text", "more", "side", "hitext", "rest", "fourth"  # the sections that stay in memory


def by_turns(address):  # or is it always there, as the variables of the radio are?
    return any(begin <= address < end for begin, end in SHARED)


# which files are in which part of the finished system, where each of their sections lies and in which part, and how much of a file is always there
inside, lies, part_of, always, section, place = {}, {}, {}, Counter(), "", ""
for begins, name, address, size, file in re.findall(
        r"^\.(\w+)|^ (\.\S+)\s+0x0*([1-9a-f][0-9a-f]*)\s+0x0*([1-9a-f][0-9a-f]*) \S*?(\w+)\.o$",
        MAP.split("Linker script and memory map")[1], re.M):
    begins = re.sub("_(vars|words)$", "", begins)
    place = begins or place
    section = {"film": "mjpeg", "epub": "epubapp", "usb_stays": "usbalarm"}.get(begins, begins) or section  # which are not called as their files
    if file:
        inside.setdefault(section, set()).add(file)
        if not name.startswith(".debug"):  # that is in no memory, and is counted from 0
            lies[file, name], part_of[file, name] = int(address, 16), place
        always[file] += int(size, 16) if section in ALWAYS else 0

# What only the start needs (AT_START in hw.h) is where the decoders go later: nobody but main() and itself may use it. And as none of
# the parts is there yet, it may use nothing of them.
again, early = set(), []  # AT_AGAIN: what is not there while the player starts; and what the start uses, with that section
symbols, brief, users, needed = set(), {place: set() for place in BRIEF}, [], []  # symbols: with their file, if only that knows them; needed: with the section where that is, if in the same file
uses = set()  # the same as users, but with the function instead of its section, as some share one
for path in LINKED:
    section, own, spans = "", {}, []
    for line in subprocess.check_output(["arm-none-eabi-objdump", "-tr", str(path)], text=True).splitlines():
        words = line.split()
        if line.startswith("RELOCATION RECORDS"):
            section = words[-1][1:-2]
        elif len(words) == 3 and words[1].startswith("R_ARM"):
            name = re.split("[+-]", words[2])[0]
            if not section.startswith((".debug", ".ARM")):
                uses.add((path.stem, next((f for place, begin, end, f in spans if place == section and begin <= int(words[0], 16) < end), section), name))
            if section.startswith(START):
                needed.append((path.stem, name, own.get(name)))
                early.append((path.stem, section, name))
            elif not section.startswith((".debug", ".ARM")):
                users.append((path.stem, section, name))
        elif "\t" in line and words[-1] != "*UND*":
            place = line.split("\t")[0].split()[-1]
            if place != "*UND*":
                own[words[-1]] = place
            if place.startswith(START) and words[-1][0] not in ".$":
                symbols.add((path.stem if line[9] == "l" else "", words[-1]))
                if place.startswith(".again"):
                    again.add((path.stem if line[9] == "l" else "", words[-1]))
            for part, has in brief.items():
                if place.startswith(part) and words[-1][0] not in ".$":
                    has.add((path.stem if line[9] == "l" else "", words[-1]))
            if " F " in line:
                spans.append((place, int(words[0], 16), int(words[0], 16) + int(line.split("\t")[1].split()[0], 16), words[-1]))

at_start = {name for file, name in symbols if not file}
bad = 0
for part, members in PARTS.items():
    has, before = {name for m in members for name in files[m][0] if by_turns(at.get(name, 0))} - at_start, bad
    for user, (_, needs) in sorted(files.items()):
        wrong = needs & has - MAY.get((user, part), set())
        if user not in members and wrong:
            bad += 1
            print(f"FAIL  {user}.c uses {', '.join(sorted(wrong))} of {part}, which may not be in memory")
    found = set().union(*(inside.get(m, set()) for m in members))
    if found != set(members) | WITH.get(part, set()):
        bad += 1
        print(f"FAIL  {part}: in its place are {', '.join(sorted(found))}, not {', '.join(members)}")
    if bad == before:
        print(f"ok    {part}: nobody uses it unasked, or is in its place")

# The version that runs may be an update, whose parts are not in the firmware image: all go through load.c. Only the letters are always there,
# nandtime.c wants to know how long the image takes, and an update is made for the installation that it finds there.
wrong = sorted(user for user, (_, needs) in files.items() if "nand_system" in needs and user not in ("load", "glyphs", "nandtime", "updateapp"))
bad += len(wrong)
print("".join(f"FAIL  {user}.c reads the firmware image itself: load_sectors() also finds what belongs to an update\n" for user in wrong)
      or "ok    the firmware image: read only by what loads the parts, and for the letters\n", end="")

# How large the decoder's place is, and how much of that the radio has for itself, is said twice: here and there
said = dict(re.findall(r"#define (\w+)_PLACE (\d+)", (BUILD.parent / "src/codec.h").read_text()))
for what, linked in ("CODEC", at["__codec_most"]), ("RADIO", at["__radio_most"]), ("ENCODER", at["__encoder_most"]), ("QUIET", at["__quiet_most"]):
    bad += int(said[what]) != linked
    print(f"{'ok  ' if int(said[what]) == linked else 'FAIL'}  {what}_PLACE is {said[what]} in codec.h, {linked} in link.ld")

# What it takes to ring is one file: nothing of it lies in another one that might not be readable
alone = not any(name.startswith("ringapp_") for name in at) and ".ringapp_words" not in subprocess.check_output(["arm-none-eabi-objdump", "-h", str(BUILD.parent / "a02os.elf")], text=True)
bad += not alone
print("ok    an alarm rings, whatever other part cannot be read" if alone else "FAIL  what rings needs a second file")

for part, (what, says, most) in BRIEF.items():
    has = brief[part]
    asks = {(user, by) for user, by, name in uses if name == says}
    wrong = {(user, by, name) for user, by, name in uses if (has & {("", name), (user, name)} or name.startswith(part)) and not has & {("", by), (user, by)} and
             not by.startswith(part) and (user, by) not in asks}
    bad += len(wrong) + (len(asks) != most or len(has) < 3)
    for user, by, name in sorted(wrong):
        print(f"FAIL  {user}.c, {by}, uses {name}, which is only there after {says}()")
    if not wrong:
        print(f"{'ok  ' if len(asks) == most and len(has) > 2 else 'FAIL'}  {what}: only {' and '.join(sorted(f'{user}.c, {by}' for user, by in asks))} may use the {len(has)} functions and tables")

# What answers the questions of a computer is there as long as the player is a drive: everybody else comes to it by the address that usb_begin() hands on
wrong = sorted({(user, by) for user, by, name in uses if user == "usbdisk" and name in ("request", "describe", "endpoints", "afresh", ".usb_asks", ".usb_asks_const") and
                by not in ("request", "describe", "endpoints", "afresh", "usb_begin")})
bad += len(wrong)
print("\n".join(f"FAIL  {user}.c, {by}, uses what answers the questions of a computer" for user, by in wrong) or
      "ok    what answers the questions of a computer: only usb_begin() hands it on")

# What the installer takes at the most is said in tools/image.py: every file as it was built has to fit, and none may be larger than its place.
PLACES = {"radio": "__radio_most", "mp3enc": "__encoder_most", "quiet": "__quiet_most", **dict.fromkeys(("mp3", "aac", "flac", "vorbis", "wma", "ape", "film", "synth", "mp2", "start"), "__codec_most"),
          **{f"photos{i}": "__photos_part_most" for i in (*range(7), 8)}, "photos7": "__photos_png_most", "photos_shared": "__photos_shared_most", "epub0": "__epub_part_most", "epub1": "__epub_pages_most",
          "epub2": "__epub_order_most", "epub3": "__epub_part_most", "epub_shared": "__epub_shared_most", **{f"shelf{i}": "__shelf_part_most" for i in range(2)}, **{f"bookshelf{i}": "__bookshelf_part_most" for i in range(2)}, "bookcover": "__bookcover_most", **{f"bookcover{i}": "__bookcover_part_most" for i in range(2)}, **{f"libapp{i}": "__libapp_part_most" for i in range(3)}, **{f"stepsapp{i}": "__stepsapp_part_most" for i in range(5)},
          **{f"radioapp{i}": "__radioapp_part_most" for i in range(3)}, "libapp_words": "__libapp_words_most", **{f"bigapp{i}": "__bigapp_part_most" for i in range(4)}, "bigapp_words": "__bigapp_words_most", "light": "__light_most", "figure": "__figure_most", "charge_draws": "__figure_most", "rare": "__rare_most",
          **dict.fromkeys(("photos", "videos", "books", "memos", "recorder", "clockapp", "alarmsapp", "ringapp", "toneapp", "libapp", "bigapp", "radioapp", "files", "fileask", "filejob", "card", "stepsapp", "pulseapp", "liquidapp",
                           "usbapp", "updateapp", "chargeapp", "epub", "recsetapp", "shelf", "bookshelf", "trial", "clipapp"), "__app_most"), "usb_stays": "__usb_stays_most"}
before = bad
for _, path, limit in image.ADD:
    name, size = Path(path).stem, len(image.pad((BUILD.parent.parent / path).read_bytes()))
    if size > limit:
        bad += 1
        print(f"FAIL  {path} takes {size} bytes, but tools/image.py allows {limit}: nobody could install it")
    if name in PLACES and not 0 <= limit - at[PLACES[name]] < 512:
        bad += 1
        print(f"FAIL  {path}: tools/image.py allows {limit} bytes, its place in link.ld has {at[PLACES[name]]}")
if bad == before:
    print(f"ok    the image: all {len(image.ADD)} files are within what tools/image.py allows, and that is as large as their places")
# ..and that there is a line for it in the list that it belongs to: an update has one more file, its own half of the boot loader
lines = len(image.ADD) + 1
bad += lines > image.LINES
print(f"{'ok  ' if lines <= image.LINES else 'FAIL'}  the image: {lines} files in an update, and its list has room for {image.LINES}")
# ..and in the list of the image itself, where the files of the original system are, too. If that is another one, a note and a file of zeros come with it
lines = image.THEIRS + len(image.added()) + 2
bad += lines > image.LINES
print(f"{'ok  ' if lines <= image.LINES else 'FAIL'}  the image: up to {lines} files in its own list, which has room for {image.LINES}")

BROUGHT_BACK = {("powermenu", "nand_aside"), ("updateapp", "image_file")}  # by player_start_code(), called right before
brings = {(user, section) for user, section, name in users if name == "player_start_code"}
wrong = {(user, section, name) for user, section, name in users if (symbols & {("", name), (user, name)} or name.startswith(START)) and section not in (".text.startup.main", ".text._start") and not section.startswith(".trial") and
         not ((user, name) in BROUGHT_BACK and (user, section) in brings)}
bad += len(wrong)
for user, section, name in sorted(wrong):
    print(f"FAIL  {user}.c, {section}, uses {name}, which is only there at the start")
if not wrong and len(symbols) > 5:
    print(f"ok    the start: nobody uses its {len(symbols)} functions and tables later")
wrong = {(user, name) for user, section, name in early if not section.startswith(".again") and (again & {("", name), (user, name)} or name.startswith(".again"))}
bad += len(wrong)
for user, name in sorted(wrong):
    print(f"FAIL  the start uses {name} ({user}.c), which is only there after player_start_code()")
if not wrong and again:
    print(f"ok    the start: it does without the {len(again)} functions that only player_start_code() brings")
defined, wrong = set().union(*(has for has, _ in files.values())), set()  # not by link.ld alone, such as art_wall
for user, name, place in needed:
    address = lies.get((user, place), 0) if place else at.get(name, 0) if name in defined else 0
    if by_turns(address) and not (place or "").startswith((*START, *BRIEF)) and name not in at_start and not any(("", name) in has for has in brief.values()):
        wrong.add((user, name))
bad += len(wrong)
for user, name in sorted(wrong):
    print(f"FAIL  the start uses {name} ({user}.c), which is not in memory yet")
if not wrong and len(needed) > 100:
    print(f"ok    the start: in {len(needed)} places it uses something else, and all of that is there")

# The compiler's own functions (libgcc.a), if anything needs them: the linker may put them into a part as well, or where the start was
listing, placed, section = MAP, {}, ""
for line in listing.split("Linker script and memory map")[1].splitlines():
    begins, piece = re.match(r"\.(\w+)", line), re.search(r"0x0*[1-9a-f][0-9a-f]*\s+0x0*[1-9a-f][0-9a-f]*\s\S*libgcc\.a\((\w+)\.o\)$", line)
    section = begins[1] if begins else section
    if piece and not section.startswith(("debug", "ARM")):  # these are not in memory
        placed.setdefault(piece[1], set()).add(section)
library, member = {m: (set(), set()) for m in placed}, ""
if placed:
    path = re.search(r"^LOAD (\S*libgcc\.a)$", listing, re.M)[1]
    for line in subprocess.check_output(["arm-none-eabi-nm", "-g", path], text=True, stderr=subprocess.DEVNULL).splitlines():
        member = line[:-3] if line.endswith(".o:") else member
        if member in placed and line.split()[1:]:
            library[member][line.split()[-2] in "Uw"].add(line.split()[-1])
before = bad
for member, (has, _) in library.items():
    for section in placed[member]:
        there = {"film": ["mjpeg", "videos"], "start": [], "light": [], "figure": [], "charge_draws": [], "rare": [], "ripple": [], "settings": [], "folder": [], "clock_set": []}.get(section, next((m for m in PARTS.values() if section.strip("0123") in m or section in m), None))
        if there is None:  # it is always there
            continue
        for user, (_, needs) in (files | library).items():
            if needs & has and user not in there and placed.get(user) != {section}:
                bad += 1
                print(f"FAIL  {user} uses {', '.join(sorted(needs & has))} of the compiler, which is in memory only with .{section}")
if bad == before:
    print(f"ok    the compiler's own functions: {len(placed)} are needed, and there whenever they are used")

# Functions of files that are always there, but which lie in a part (os/link.ld): only what is there with them may use them.
def plain(name):
    return re.sub(r"\..*", "", name.removeprefix(".text."))


# The shell calls these two while the radio is on, and this one while the Recorder is. The simulator looks at each call of those of the radio
WHILE_THERE = {("air_tick", ".text.startup.main"), ("air_ends", ".text.air_close"), ("rec_turn", ".text.startup.main")}
theirs, shared, before = {}, set(), bad  # theirs: which part, and the files that it has something of; shared: files with such functions
for part, body in re.findall(r"^\t\.(\w+)\s+(?:\w+_part|art_wall|__codec_start)\s*:[^{]*\{([^}]*)\}", (BUILD.parent / "link.ld").read_text(), re.M):
    for file, what in re.findall(r"\*(\w+)\.o\(([^)]*)\)", body):
        some = re.findall(r"\.text\.(\w+)", what)
        theirs.update({name: (part, set(re.findall(r"\*(\w+)\.o", body))) for name in some})
        shared |= {file} if some else set()
for user, section, name in sorted(set(users)):
    part, there = theirs.get(plain(name), ("", ()))
    if part and (plain(name), section) not in WHILE_THERE and (user not in there or (user in shared and theirs.get(plain(section), ("",))[0] != part)):
        bad += 1
        print(f"FAIL  {user}.c, {section}, uses {plain(name)}, which is in memory only with {part}")
if bad == before:
    print(f"ok    {len(theirs)} functions of {', '.join(sorted(shared))}: each used only by the part it is linked with")

# The fifth part is a file that the start reads before any other (load_begins()), or the system does not go on. So whatever is loaded later may use what is in
# there, and nobody else: neither what is always in memory, as that runs before, nor the start. Which functions these are, and where who is, the map says
fifth = {(file, plain(name)) for (file, name), part in part_of.items() if part == "fifth"}
known = {name for file, name in fifth if name in files[file][0]}  # to other files
read = {Path(path).stem for _, path, _ in image.ADD if "/parts/" in path} - {"start", "fourth"} | {"fifth"}
asks = {(user, section, plain(name)) for user, section, name in {*users, *early} if (user, plain(name)) in fifth or (plain(name) in known and (user, name) not in lies)}
wrong = {(user, section, name) for user, section, name in asks if part_of.get((user, section)) not in read}
bad += len(wrong) + (len(fifth) < 3 or len(asks) < 3)
for user, section, name in sorted(wrong):
    print(f"FAIL  {user}.c, {section}, uses {name}, which is in the fifth part of the system: only what load() brings may do that")
if not wrong:
    print(f"{'FAIL' if len(fifth) < 3 or len(asks) < 3 else 'ok  '}  the fifth part: its {len(fifth)} functions are used in {len(asks)} places, all of them in what load() brings")

# The short messages that are read while they are shown (SAID() in shell/shell.h). Of each show_toast() reads so many bytes, and its 0 has to be one of these
room = int(re.search(r"char b\[(\d+)\]; /\* tools/test_parts.py", (BUILD.parent / "src/shell/told.c").read_text())[1])
messages = [x.decode() for x in (BUILD.parent / "parts/said.bin").read_bytes()[4:].split(b"\0") if x]
long = [x for x in messages if len(x.encode()) >= room]
bad += len(long) + (len(messages) < 10)
print("".join(f"FAIL  {x!r} is longer than show_toast() reads\n" for x in long) or f"{'ok  ' if len(messages) > 9 else 'FAIL'}  {len(messages)} short messages lie in a file, none longer than {room - 1} bytes\n", end="")

# A text of the system is told from one out of a file by where it lies: above 0x120000. What the debugger is told is in no place at all
for which in "fourth", "fifth":
    of = [(file, name) for (file, name), part in part_of.items() if part == which and not name.startswith((".comment", ".ARM"))]
    odd = sorted((file, name) for file, name in of if not name.startswith(".text"))
    bad += len(odd)
    for file, name in odd:
        print(f"FAIL  {file}.c, {name}, lies in the {which} part, which is for functions alone")
    if not odd:
        print(f"ok    the {which} part: {len(of)} functions, and no constants")

# The linker puts equal texts of all files together, in the memory that is always there. What only parts use is to lie with these (the Makefile, where it says
# -fno-merge-constants; START_TABLE): but for the short lists, as a text is only translated if it lies with the system or a program (own() in src/lang.c)
elf = (BUILD.parent / "a02os.elf").read_bytes()
table, (each, many, of_names) = struct.unpack_from("<I", elf, 32)[0], struct.unpack_from("<3H", elf, 46)
heads = [struct.unpack_from("<6I", elf, table + each * i) for i in range(many)]
called = [elf[heads[of_names][4] + head[0]:].split(b"\0", 1)[0].decode()[1:] for head in heads]
filled = {name: (address, elf[at_:at_ + size]) for name, (_, kind, flags, address, at_, size) in zip(called, heads) if kind == 1 and flags & 2}
base, text = filled["text"]
begin, size = next((int(a, 16) - base, int(n, 16)) for a, n in re.findall(r"^ \.rodata\.str1\.1\s+(0x\w+)\s+(0x\w+)", MAP, re.M) if 0 <= int(a, 16) - base < len(text) and int(n, 16) > 1)
used = {}
for name, (_, data) in filled.items():
    for word, in struct.iter_unpack("<I", data[:len(data) & ~3]):
        if begin <= word - base < begin + size:
            used.setdefault(word - base, set()).add(name)
loose = [(text[i:text.index(b"\0", i)].decode(errors="replace"), by) for i, by in sorted(used.items()) if text[i - 1] == 0 and not by & {*ALWAYS, "figure"}]
bad += len(loose)
for what, by in loose:
    print(f"FAIL  {what!r} is always in memory, but only {', '.join(sorted(by))} {'needs' if len(by) == 1 else 'need'} it")
if not loose and len(used) > 100:
    print(f"ok    texts: {len(used)} are always in memory, and all of them are needed there")

# How long the system's file may be is said three times, and also where all that is which stays when the player restarts: the notes of the safety net, the
# steps, and in front of them what the boot loader has told
most = {"os/link.ld": at["__file_most"], "tools/image.py": next(n for name, _, n in image.ADD if name == "A02OS   BIN"),
        "os/boot/parts.c": int(re.search(r"#define A02OS_MAX\s+(\w+?)u", (BUILD.parent / "boot/parts.c").read_text())[1], 0)}
stay = min(at["steps"], int(re.search(r"#define COUNT\s+(\w+)", (BUILD.parent / "boot/net.h").read_text())[1], 0),
           int(re.search(r"#define BOOTED \S+ struct booted \*\)(\w+)", (BUILD.parent / "src/update.h").read_text())[1], 0))
room = (stay - 0x120000) // 512 * 512
long = [f"{n} in {where}" for where, n in most.items() if n > room]
bad += bool(long)
print(f"FAIL  the system's file may have {', '.join(long)}, but no more than {room} bytes: the boot loader reads whole sectors, and the next one goes over "
      f"what stays at {stay:#x} when the player restarts" if long else f"ok    the system's file may have {min(most.values())} bytes: what stays when the player restarts is behind that")

version = (BUILD.parent.parent / "VERSION").read_text().strip()
found = re.findall(rb"(?<![0-9.])(\d{1,2}\.\d{1,2}\.\d{1,2})\0", (BUILD.parent / "a02os.bin").read_bytes())  # as version() in image.py does, in every release
bad += found != [version.encode()]
print(f"ok    the system's first file says that it is version {version}" if found == [version.encode()] else
      f"FAIL  tools/pack.sh and the installers of other versions look for {version} in a02os.bin, and find {[f.decode() for f in found]}")

free = at["__code_free"]
bad += free < LEAST
print(f"{'FAIL' if free < LEAST else 'ok  '}  {free} bytes are free for more code that is always there, {LEAST} have to be. Another {at['__more_free']}, {at['__side_free']} and "
      f"{at['__fourth_free']} are left at the end of its second, third and fourth part, where the next piece was too long: others may fill that (os/link.ld)")
# Variables have places of their own (hw.h). The linker stops when one of these is full, except for the last three: what does not fit there goes to .bss.
room = {"in .bss": at["__bss_free"], "for EXTRA and LOWBSS": at["__low_free"], "for XTRA": at["__xtra_free"], "for AFTER_PICTURE": at["__after_picture_free"],
        **{f"in .{place}": at[f"__{place}_free"] for place in ("gap", "tail", "edge")}}
short = [where for where in list(room)[:3] if room[where] < LEAST_VARIABLES]
bad += len(short)
print("ok    variables: free are " + ", ".join(f"{n} bytes {where}" for where, n in room.items()) if not short else
      "\n".join(f"FAIL  variables: {room[where]} bytes are free {where}, {LEAST_VARIABLES} have to be" for where in short))
if "--sizes" in sys.argv:
    print("\n".join(f"{size:12} {file}.c" for file, size in always.most_common() if size))

# Nor may a part call what brings another one to its own place, or the wallpaper, or draws there: it would go on in what lies there then, and the player would crash.
# Who leads there is read from the calls in the finished system. If a part calls such a function all the same, it stands here with the reason why nothing goes over that
# part. What is called over a pointer is not to be seen here: for the programs the simulator looks each time (code_goes() in sim/sim.c)
LEADS_ON = {
    "programs": ("art_wall", "__app_most", {"app_place", "cover_step"}, {
        "a page takes a program out of memory only while Now playing is open (in_place() in shell/programs.c), and then none of its functions runs that calls one of these":
            "air_key app_alone app_ask app_awake app_play app_song ask_tape draw_screen pick play_from play_request settings_save sleep_step",
        "the Recorder has the whole display for itself as long as it records": "clock_tick do_power draw_status recapp_light taken_over wake",
        "after that the player is off, or starts anew": "idle_tick keys_poll power_leave power_sleep settings_last",
        "only if no program is there (room_for_one() in shell/storages.c)": "card_start",
        "the wallpaper comes back only if no program is there (covers_look())": "speak"}),
    "decoders": ("__codec_start", "__codec_most", {"decoder"}, {
        "the one that is asked for then is the one that calls": "air_pause settings_save",
        "a question draws a page, and no song begins": "app_ask",
        "after that the player is off, or starts anew": "keys_poll"}),
    "what runs where pictures are drawn": ("strip", "", {"gfx_box", "gfx_paint", "folder_code", "settings_code"}, {}),
}
spaces, code, calls = {}, {}, {}  # where each section lies; the functions by section and address, and where each of them jumps to
for line in subprocess.check_output(["arm-none-eabi-objdump", "-h", str(BUILD.parent / "a02os.elf")], text=True).splitlines():
    if line.split()[5:] and line.split()[0].isdigit():
        spaces[line.split()[1]] = int(line.split()[3], 16)
for line in subprocess.check_output(["arm-none-eabi-objdump", "-d", "--no-show-raw-insn", str(BUILD.parent / "a02os.elf")], text=True).splitlines():
    if line.startswith("Disassembly of section"):
        section = line.split()[-1][:-1]
    elif head := re.match(r"(\w+) <(.+)>:$", line):
        calls[where := (section, int(head[1], 16))] = set()
        code[where] = plain(head[2])
    elif jump := re.match(r"\s*\w+:\t(?:bl?|b[a-z]{2}|cbn?z)(?:\.[wn])?\s+(?:r\d+, )?(\w+) <", line):
        calls[where].add(int(jump[1], 16))
stays = {address: (section, address) for section, address in code if section[1:] in {*ALWAYS, "fifth"}}
for what, (begin, most, bring, reasons) in LEADS_ON.items():
    begin, known = at[begin], {name for names in reasons.values() for name in names.split()}
    here = {section for section, a in spaces.items() if begin <= a < begin + at.get(most, 1) and section[1:] not in ALWAYS and section not in (*START, ".light")}  # for these see above
    way = {where: code[where] for where in stays.values() if code[where] in bring}  # how each leads there, the shortest way
    gone, new = bring - {*way.values()}, list(way)
    while new:
        name = new.pop(0)
        for user in [user for user in stays.values() if user not in way and name[1] in calls[user]]:
            way[user] = f"{code[user]} > {way[name]}"
            new.append(user)
    found = {(code[stays[a]], way[stays[a]], code[user], user[0]) for user in calls if user[0] in here for a in calls[user] if stays.get(a) in way}
    wrong, idle = sorted(x for x in found if x[0] not in known), sorted(gone | known - {x[0] for x in found})
    bad += len(wrong) + len(idle) + (len(here) < 5)
    for name, how, user, section in wrong:
        print(f"FAIL  {user}() in {section} calls {name}(), and that can write over it: {how}")
    for name in idle:
        print(f"FAIL  {what}: {name}() brings nothing to their place any more, or none of them calls it: LEADS_ON is out of date")
    if not wrong and not idle:
        print(f"ok    {what}: none of these {len(here)} parts calls what would go over it" + (f". {len(known)} functions could do that, and why they don't is known" if known else ""))

# Some programs have parts of their own that take turns. While one of them runs nothing may bring in another one, not even something that it
# calls: it would not be there any more when that is done. Whoever loads something is found by the calls in the compiled files.
turns = {}
for app, its in {"photos": "photos", "libapp": "libapp", "stepsapp": "stepsapp", "bigapp": "bigapp", "radioapp": "radioapp", "epubapp": "epub", "bookcover": "bookcover"}.items():
    calls, at, lies_in = {}, None, {}  # what several parts share is in a section of its own, whichever of its functions is called
    for line in subprocess.check_output(["arm-none-eabi-objdump", "-tr", str(next(p for p in LINKED if p.stem == app))], text=True).splitlines():
        if line.startswith("RELOCATION RECORDS FOR"):
            at = calls.setdefault(line.split("[")[1][:-2], set())
        elif "\t" in line and " F " in line:
            lies_in[line.split()[-1]] = line.split("\t")[0].split()[-1]
        elif line.split()[2:] and line.split()[1].startswith("R_ARM_THM"):
            at.add(re.sub(r"[+-]0x\w+$", "", line.split()[2]))
    own, before = {name for name in calls if re.match(rf"\.{its}_[A-Z]+$", name)}, bad
    for part in sorted(own):
        seen, new = set(), {part}
        while new:
            seen |= new
            new = {f if f in calls else lies_in.get(f, f".text.{f}") for name in new for f in calls.get(name, ())} - seen
        if ".text.load" in seen or seen & own - {part}:
            bad += 1
            print(f"FAIL  {part[1:]} is not there any more when {', '.join(sorted(name[6:] for name in seen if calls.get(name, set()) & {'load', 'part'}))} is done")
    if bad == before and len(own) > 1:
        print(f"ok    {app}: nothing that its {len(own)} parts call brings in another one")
    turns[app] = len(own)

# A part that is left out in the Makefile would come into the image as an older build has left it.
made = re.search(r"^PARTS = (.*)$", (BUILD.parent / "Makefile").read_text().replace("\\\n", " "), re.M)[1].split()
wanted = [Path(path).stem for _, path, _ in image.ADD if "/parts/" in path]
for name in set(wanted) - set(made):
    bad += 1
    print(f"FAIL  {name} is in the image, but the Makefile does not build it")
if len(wanted) > 10 and set(wanted) <= set(made):
    print(f"ok    the image: its {len(wanted)} parts are all built")
# And each has to be what was linked: with one that is empty or older the rest would run, and only that program would not open.
with tempfile.TemporaryDirectory() as there:
    linked = [name for name in made if name != "lang"]  # the texts are not linked: tools/mklang.py makes them
    for name in linked:
        both = {"start": ["-j", ".again"], "photos": ["-j", ".photos_shared"]}.get(name, [])  # link.ld
        subprocess.check_call(["arm-none-eabi-objcopy", "-O", "binary", "-j", f".{name}", *both, str(BUILD.parent / "a02os.elf"), f"{there}/{name}"])
    other = [name for name in linked if (BUILD.parent / f"parts/{name}.bin").read_bytes() != Path(there, name).read_bytes() or not Path(there, name).stat().st_size]
for name in other:
    bad += 1
    print(f"FAIL  parts/{name}.bin is not what was linked: make -C os clean all")
if not other:
    print(f"ok    each of the {len(made)} parts is what was linked")
# The storage's driver marks a sector that is lost with 16 bytes (lost_here in src/nand.c), and whatever begins with them cannot be read from then on. The system has
# them, too: in no file of it they may be where a sector begins, or no player could take that version over from a file, nor read it where it is installed.
LOST = struct.pack("<4I", 0xCFFFFFF7, 0x3FFFFFF7, 0x5FFFFFF7, 0xAFFFFFF7)
there = {path: path.read_bytes() for path in [*BUILD.parent.glob("*.bin"), *BUILD.parent.glob("parts/*.bin")]}
for path in [path for path, data in there.items() if any(data.startswith(LOST, i) for i in range(0, len(data), image.SEC))]:
    bad += 1
    print(f"FAIL  {path}: a sector of it begins like one that the storage has lost: no player could read it")
if sum(LOST in data for data in there.values()) != 1:
    bad += 1
    print("FAIL  what marks a lost sector is not in the system, or more than once: is it another one now? (lost_here in src/nand.c)")
elif not bad:
    print("ok    no sector of the system looks like one that the storage has lost")
sys.exit(bad > 0 or len(symbols) <= 5 or len(theirs) < 5 or len(wanted) <= 10 or min(turns.values()) < 2)
