#!/usr/bin/env python3
"""Parts of the system share their place in memory (os/link.ld), so only one of each kind is there: nobody else may use what
is in them, but for the few names here, or be put in there by the linker (*ape.o is tape.o, too). Compares the names that the
compiled files need and have, and reads the linker's map. Some functions of files that are always there are linked with the only part
that needs them. And there has to be room for more code that is always there. With --sizes it says who takes how much of that.
Needs arm-none-eabi-nm and arm-none-eabi-objdump."""
from collections import Counter
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import image

LEAST = 2000  # bytes that have to be free for code that is always there: docs/DEVELOPING.md, Room for more
BUILD = Path(__file__).resolve().parent.parent / "os/build"
PARTS = {"photos": ["photos"], "videos": ["videos"], "books": ["books"], "recorder": ["recapp", "recorder", "adc"], "recordings": ["memos"], "clock": ["clockapp"], "equalizer": ["toneapp"],
         "library": ["libapp"], "radio": ["radioapp"], "files": ["files"], "file questions": ["fileask"], "file jobs": ["filejob"], "card": ["card"], "steps": ["stepsapp"], "copying by USB": ["usbapp", "usbdisk"],
         "an alarm at a computer": ["usbalarm"],
         "the search for covers": ["coverfind"], "covers from JPEG": ["coverjpeg"], "covers from BMP": ["covermore"], "covers from PNG": ["coverpng"],
         "the file of covers": ["coverkeep"], "how far a book is read": ["coverbook"], "pictures of films": ["coverfilm"],
         "MP3": ["mp3"], "AAC": ["aac", "m4a"], "FLAC": ["flac"], "OGG": ["vorbis"], "WMA": ["wma"], "APE": ["ape"], "MP2": ["mp2", "wav"],
         "films' pictures": ["mjpeg", "videos"],  # with some of videos.c (WITH_FILM)
         "the radio's own": ["radio", "radio_hw", "tapes"]}
WITH = {"file jobs": {"fs"}, "equalizer": {"main", "eq"}, "videos": {"main", "player"}, "films' pictures": {"main", "player"}, "recorder": {"main", "fs"}, "radio": {"main"},
        "the radio's own": {"audio"}, "copying by USB": {"usbalarm"}}  # some functions or variables of these lie there, too
# who may use what of them, once it has been loaded
MAY = {("player", "MP3"): {"codec_mp3"}, ("player", "FLAC"): {"codec_flac"}, ("player", "AAC"): {"codec_aac", "codec_m4a"},
       ("player", "OGG"): {"codec_vorbis"}, ("player", "WMA"): {"codec_wma"}, ("player", "APE"): {"codec_ape"}, ("player", "MP2"): {"codec_mp2", "codec_wav"},
       ("main", "recorder"): {"recapp_open", "recapp_key", "recapp_pump", "recapp_redraw", "recapp_busy", "recapp_title", "rec_active"},
       ("powermenu", "recorder"): {"rec_stop", "rec_pump"},
       ("mjpeg", "videos"): {"film_more", "film_send"},
       ("main", "the radio's own"): {"radio_start", "radio_stop", "radio_search", "radio_poll", "radio_keep", "radio_piece", "sound_at", "tape_end"},
       ("powermenu", "the radio's own"): {"radio_stop"},
       ("radioapp", "the radio's own"): {"radio_start", "radio_stop", "radio_search", "radio_keep", "radio_tune", "radio_letters", "station_at",
                                         "tape_name", "tape_start", "tape_end", "tape_secs"},
       # what the parts for covers share lies behind each of them (.cover_vars)
       **{(part, "the search for covers"): {"art", "j", "unit", "fresh", "org_x", "org_y", "thumb"} for part in ("coverjpeg", "covermore", "coverpng", "coverkeep", "coverbook", "coverfilm")},
       ("coverfilm", "videos"): {"places"},  # that stays when the program has gone (EXTRA)
       ("usbapp", "an alarm at a computer"): {"alarm_rings", "alarm_rang", "alarm_tick", "alarm_scene", "alarm_key", "alarm_close"},  # if it could be read
       ("usbalarm", "copying by USB"): {"usb_lend", "usb_alone"}}


def names(path):
    has, needs = set(), set()
    for line in subprocess.check_output(["arm-none-eabi-nm", "-g", str(path)], text=True).splitlines():
        kind, name = line.split()[-2:]
        (needs if kind in "Uw" else has).add(name)
    return has, needs


files = {p.stem: names(p) for p in BUILD.rglob("*.o")}
at = {name: int(address, 16) for address, _, name in re.findall(r"^(\w+) (\w) (\S+)$",
      subprocess.check_output(["arm-none-eabi-nm", str(BUILD.parent / "a02os.elf")], text=True), re.M)}
SHARED = [(at["art_wall"], at["art_wall"] + at["__app_most"]), (at["__lists_start"], at["__lists_end"]),
          (at["__codec_start"], at["__codec_start"] + at["__codec_most"]), (at["usb_alarm_part"], at["usb_alarm_part"] + at["__usb_alarm_most"])]


def by_turns(address):  # or is it always there, as the variables of the radio are?
    return any(begin <= address < end for begin, end in SHARED)


# which files are in which part of the finished system, where each of their sections lies, and how much of a file is always there
inside, lies, always, section = {}, {}, Counter(), ""
for begins, name, address, size, file in re.findall(
        r"^\.(\w+)|^ (\.\S+)\s+0x0*([1-9a-f][0-9a-f]*)\s+0x0*([1-9a-f][0-9a-f]*) \S*?(\w+)\.o$",
        (BUILD.parent / "a02os.map").read_text().split("Linker script and memory map")[1], re.M):
    section = re.sub("^film$", "mjpeg", re.sub("_(vars|words)$", "", begins)) or section
    if file:
        inside.setdefault(section, set()).add(file)
        lies[file, name] = int(address, 16)
        always[file] += int(size, 16) if section in ("more", "side", "hitext", "text", "rest") else 0

# What only the start needs (AT_START in hw.h) is where the decoders go later: nobody but main() and itself may use it. And as none of
# the parts is there yet, it may use nothing of them.
symbols, users, needed = set(), [], []  # symbols: with their file, if only that knows them; needed: with the section where that is, if in the same file
for path in sorted(BUILD.rglob("*.o")):
    section, own = "", {}
    for line in subprocess.check_output(["arm-none-eabi-objdump", "-tr", str(path)], text=True).splitlines():
        words = line.split()
        if line.startswith("RELOCATION RECORDS"):
            section = words[-1][1:-2]
        elif len(words) == 3 and words[1].startswith("R_ARM"):
            name = re.split("[+-]", words[2])[0]
            if section.startswith(".start"):
                needed.append((path.stem, name, own.get(name)))
            elif not section.startswith((".debug", ".ARM")):
                users.append((path.stem, section, name))
        elif "\t" in line and words[-1] != "*UND*":
            place = line.split("\t")[0].split()[-1]
            if place != "*UND*":
                own[words[-1]] = place
            if place.startswith(".start") and words[-1][0] not in ".$":
                symbols.add((path.stem if line[9] == "l" else "", words[-1]))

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

# How large the decoder's place is, and how much of that the radio has for itself, is said twice: here and there
said = dict(re.findall(r"#define (\w+)_PLACE (\d+)", (BUILD.parent / "src/codec.h").read_text()))
for what, linked in ("CODEC", at["__codec_most"]), ("RADIO", at["__radio_most"]):
    bad += int(said[what]) != linked
    print(f"{'ok  ' if int(said[what]) == linked else 'FAIL'}  {what}_PLACE is {said[what]} in codec.h, {linked} in link.ld")

BROUGHT_BACK = {("powermenu", "trial_storage"), ("powermenu", "nand_aside")}  # by player_start_code(), called right before
brings = {(user, section) for user, section, name in users if name == "player_start_code"}
wrong = {(user, section, name) for user, section, name in users if (symbols & {("", name), (user, name)} or name.startswith(".start")) and section not in (".text.startup.main", ".text._start") and
         not ((user, name) in BROUGHT_BACK and (user, section) in brings)}
bad += len(wrong)
for user, section, name in sorted(wrong):
    print(f"FAIL  {user}.c, {section}, uses {name}, which is only there at the start")
if not wrong and len(symbols) > 5:
    print(f"ok    the start: nobody uses its {len(symbols)} functions and tables later")
defined, wrong = set().union(*(has for has, _ in files.values())), set()  # not by link.ld alone, such as art_wall
for user, name, place in needed:
    address = lies.get((user, place), 0) if place else at.get(name, 0) if name in defined else 0
    if by_turns(address) and not (place or "").startswith(".start") and name not in at_start:
        wrong.add((user, name))
bad += len(wrong)
for user, name in sorted(wrong):
    print(f"FAIL  the start uses {name} ({user}.c), which is not in memory yet")
if not wrong and len(needed) > 100:
    print(f"ok    the start: in {len(needed)} places it uses something else, and all of that is there")

# The compiler's own functions (libgcc.a), if anything needs them: the linker may put them into a part as well, or where the start was
listing, placed, section = (BUILD.parent / "a02os.map").read_text(), {}, ""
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
        there = {"film": ["mjpeg", "videos"], "start": []}.get(section, next((m for m in PARTS.values() if section.strip("0123") in m or section in m), None))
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


theirs, shared, before = {}, set(), bad  # theirs: which part, and the files that it has something of; shared: files with such functions
for part, body in re.findall(r"^\t\.(\w+)\s+(?:\w+_part|art_wall|__codec_start)\s*:[^{]*\{([^}]*)\}", (BUILD.parent / "link.ld").read_text(), re.M):
    for file, what in re.findall(r"\*(\w+)\.o\(([^)]*)\)", body):
        some = re.findall(r"\.text\.(\w+)", what)
        theirs.update({name: (part, set(re.findall(r"\*(\w+)\.o", body))) for name in some})
        shared |= {file} if some else set()
for user, section, name in sorted(set(users)):
    part, there = theirs.get(plain(name), ("", ()))
    if part and (user not in there or (user in shared and theirs.get(plain(section), ("",))[0] != part)):
        bad += 1
        print(f"FAIL  {user}.c, {section}, uses {plain(name)}, which is in memory only with {part}")
if bad == before:
    print(f"ok    {len(theirs)} functions of {', '.join(sorted(shared))}: each used only by the part it is linked with")

free = at["__code_free"]
bad += free < LEAST
print(f"{'FAIL' if free < LEAST else 'ok  '}  {free} bytes are free for more code that is always there, {LEAST} have to be")
if "--sizes" in sys.argv:
    print("\n".join(f"{size:12} {file}.c" for file, size in always.most_common() if size))

# Some programs have parts of their own that take turns. While one of them runs nothing may bring in another one, not even something that it
# calls: it would not be there any more when that is done. Whoever loads something is found by the calls in the compiled files.
turns = {}
for app in ("photos", "libapp"):
    calls, at = {}, None
    for line in subprocess.check_output(["arm-none-eabi-objdump", "-r", str(next(BUILD.rglob(f"{app}.o")))], text=True).splitlines():
        if line.startswith("RELOCATION RECORDS FOR"):
            at = calls.setdefault(line.split("[")[1][:-2], set())
        elif line.split()[2:] and line.split()[1].startswith("R_ARM_THM"):
            at.add(re.sub(r"[+-]0x\w+$", "", line.split()[2]))
    own, before = {name for name in calls if re.match(rf"\.{app}_[A-Z]+$", name)}, bad
    for part in sorted(own):
        seen, new = set(), {part}
        while new:
            seen |= new
            new = {f if f in calls else f".text.{f}" for name in new for f in calls.get(name, ())} - seen
        if ".text.load" in seen or seen & own - {part}:
            bad += 1
            print(f"FAIL  {part[1:]} is not there any more when {', '.join(sorted(name[6:] for name in seen if calls.get(name, set()) & {'load', 'part'}))} is done")
    if bad == before and len(own) > 1:
        print(f"ok    {app}: nothing that its {len(own)} parts call brings in another one")
    turns[app] = len(own)

# A part that is left out in the Makefile would come into the image as an older build has left it.
made = re.search(r"^PARTS = (.*)$", (BUILD.parent / "Makefile").read_text(), re.M)[1].split()
wanted = [Path(path).stem for _, path, _ in image.ADD if "/parts/" in path]
for name in set(wanted) - set(made):
    bad += 1
    print(f"FAIL  {name} is in the image, but the Makefile does not build it")
if len(wanted) > 10 and set(wanted) <= set(made):
    print(f"ok    the image: its {len(wanted)} parts are all built")
# And each has to be what was linked: with one that is empty or older the rest would run, and only that program would not open.
with tempfile.TemporaryDirectory() as there:
    for name in made:
        subprocess.check_call(["arm-none-eabi-objcopy", "-O", "binary", "-j", f".{name}", str(BUILD.parent / "a02os.elf"), f"{there}/{name}"])
    other = [name for name in made if (BUILD.parent / f"parts/{name}.bin").read_bytes() != Path(there, name).read_bytes() or not Path(there, name).stat().st_size]
for name in other:
    bad += 1
    print(f"FAIL  parts/{name}.bin is not what was linked: make -C os clean all")
if not other:
    print(f"ok    each of the {len(made)} parts is what was linked")
sys.exit(bad > 0 or len(symbols) <= 5 or len(theirs) < 5 or len(wanted) <= 10 or min(turns.values()) < 2)
