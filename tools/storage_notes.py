#!/usr/bin/env python3
"""What the system has noted about the player's built-in storage (os/src/nand.h), as text.

  storage_notes.py FILE           a file that player.py has kept
  storage_notes.py SUMS SUMS      the sums of all files on the player, compared with older ones,
  storage_notes.py SUMS FOLDER    or with a folder of this computer

fetch() reads the notes from a player in USB recovery; the system need not be the one built here. text() says first why
the storage is not written any more, then what was written or would have been, then what the tables of the driver say."""
import collections
import struct
import sys
import zlib
from pathlib import Path

FROM, UNTIL = 0x102000, 0x107000     # what survives the way into USB recovery
NAND, LOOK, TRY, SUMS, WROTE, WRONG, FILED, LATE = 0x444E414E, 0x4B4F4F4C, 0x59525441, 0x534D5553, 0x544F5257, 0x474E5257, 0x444C4946, 0x4554414C
STEP = struct.Struct("<BB4H4H2HHI")  # struct nand_step
STEPS, RUNS, PAGES = 200, 500, 400
BOOT = 5
WHY = ("nothing wrong", "a block that is never to be written", "a block in the list of empty ones holds something", "a page of a list was refused",
       "a page was refused", "the directory of the map is full", "an old list could not be emptied", "too many worn blocks while merging",
       "the table of a log is not there", "no empty block left", "a damaged table", "what was read back was something else",
       "the boot program has no safety net, or one that is only being tried: nothing was written", "a page read for a copy was not the one that was asked for, or not the same twice",
       "a block was to be emptied, but the copy of it was not right any more")
MARKED = (0, 0, 0, 0)                # what a block says that the maker of the chip has found to be bad
READS = {255: "empty", 1: "written", 0: "CANNOT BE READ"}
WRITES = ("only reads", "writes", "tries", "writes, with notes")
FILE = ("created", "written", "closed", "opened again", "read back and compared", "deleted", "settings saved", "their file is there")   # trial.c
TRIAL_WROTE = struct.Struct("<I8B8H")
TRIAL_FILES = struct.Struct("<IIBBH" + "HHBBHI" * 4)
STAGES = (("one file written", "a hundred files written", "a large one written", "all read back"), ("all read after another start", "half of them written anew", "all read back", "all deleted"))
TOO_LONG, NO_NOTES = 103, 104
OTHER = {100: "another size", 101: "OTHER CONTENTS", 102: "no room", TOO_LONG: "TOOK TOO LONG, given up", NO_NOTES: "THE NOTES OF THE START WERE GONE"}   # or what FatFs says
NAND_WRONG = struct.Struct("<I4B6H4H4H8s8s")
MEMORY = 19200                       # CODEC_MEM in codec.h
KINDS = {4: "data", 8: "boot program", 9: "directory of the map", 10: "list of the image's blocks", 11: "part of the map", 12: "list of logs", 13: "table of a log"}
CALLERS = {0x113D6A: "mark in a block never written", 0x114250: "merging", 0x11440A: "merging, in order", 0x113F2A: "a page of data"}


def says(extra):
    """the bytes a page has beside its data"""
    if extra[0] & 0xFF != 0xFF:
        return "marked as bad: " + " ".join(f"{x:04x}" for x in extra)
    if extra[0] == 0xFFFF:
        return "nothing"
    kind = extra[0] >> 12
    name = "firmware image" if extra[0] >> 8 == 0x40 else KINDS.get(kind, f"kind {kind}")
    more = "" if len(extra) < 4 else f" page {extra[2] & 0xFFF} age {extra[2] >> 12}" + (f" emptied {extra[3]}x" if extra[3] and not extra[2] & 0xFFF else "") if kind == 4 else ""
    if kind == 4 and 0x800 <= extra[1] < 0x7800:
        return f"put aside as worn: {extra[1] - 0x7000}"
    return f"{name}" + (f" {extra[1]}" if kind == 4 else "") + more


def signature(numbers):
    """What this system writes into the numbers 57 (its lower half) and 58 of a list of logs, made of its first 144 numbers: docs/dev/store.md"""
    out = 0
    for i, number in enumerate(numbers[:144]):
        if i >= 64 or i < 56 and i % 4 < 2:              # not the last page and the age of a log, nor the room for two more logs
            out = ((out ^ number) * 0x01000193 + 1) & 0xFFFFFFFF
    return out


def signed(numbers):
    """Has this system written this list? 0 = no, 1 = yes, 2 = yes, by a start that had not looked at the empty blocks yet"""
    return {0: 1, 1: 2}.get(signature(numbers) ^ (numbers[57] | numbers[58] << 16), 0)


def step(raw, at=0):
    what, there, chip, block, page, more, *rest = STEP.unpack_from(raw, at)
    extra, now, caller = rest[:4], rest[4:6], rest[7]
    where = f"chip {chip} block {block:4}"
    who = f"{caller:#x}" + (f" {CALLERS[caller]}" if caller in CALLERS else "")
    if what == 2:
        return f"empty  {where}" + " " * 14 + f"now: {READS.get(there, there)}" + (f", {says(now)}" if there == 1 else "") + f"   [{who}]"
    pages = f"page {page}" + (f"-{page + more}" if more else "")
    return f"write  {where} {pages:13}{says(extra)}   now: {READS.get(there, there)}" + (f", {says(now)}" if there == 1 else "") + f"   [{who}]"


def look_size():
    return 4 + 12 + 80 + STEPS * STEP.size + 0x210 + 4 * 288 + 1024 + RUNS * 4 + PAGES * 12


def fetch(peek):
    """The notes, or None. peek(address, size) -> bytes"""
    first = peek(FROM, 0x1000)
    at = next((i for i in range(0, len(first) - 8 - STEP.size, 4) if struct.unpack_from("<I", first, i)[0] == NAND and first[i + 4] < len(WRITES) and first[i + 5] < len(WHY)), None)
    if at is None:
        return None
    notes = first[at:at + 8 + STEP.size]
    raw = b""
    for i in range(at + len(notes), min(at + len(notes) + 64, len(first) - 4), 4):
        magic, files = struct.unpack_from("<IH", first, i)
        if magic in (LOOK, TRY, SUMS, LATE):
            raw = peek(FROM + i, 12 + 12 * files if magic == SUMS else look_size() + TRIAL_FILES.size)
            wrong = peek(FROM + i + MEMORY - NAND_WRONG.size, NAND_WRONG.size) if magic != SUMS else b""
            raw += wrong if wrong[:4] == struct.pack("<I", WRONG) else b""
            break
    return notes + raw


def sums(raw):
    """What is noted of each file on the player: ([(sum of its name, bytes, CRC-32)], how many could not be read, seconds), or None"""
    raw = raw[8 + STEP.size:]
    if len(raw) < 12 or struct.unpack_from("<I", raw)[0] != SUMS:
        return None
    files, bad, ms = struct.unpack_from("<HHI", raw, 4)
    return [f for f in (struct.unpack_from("<3I", raw, 12 + 12 * i) for i in range(min(files, (len(raw) - 12) // 12))) if f[0]], bad, (ms & 0x7FFFFFFF) / 1000


def places(raw):
    """(pages of the storage that were looked at with the sums, how many of them say that they are another one than they are read as, the first of these, how many cannot be read, the first of those), or None if
    nobody looked"""
    raw = raw[8 + STEP.size:]
    files = struct.unpack_from("<H", raw, 4)[0] if len(raw) >= 48 and struct.unpack_from("<I", raw)[0] == SUMS else 0
    if files < 3 or len(raw) < 12 + 12 * files: return None
    name, pages, elsewhere, end, at, *extra, last, silent, there = struct.unpack_from("<5I2H3I", raw, 12 * (files - 2))
    if name or end or last: return None
    place = lambda at: f"chip {at >> 28} block {at & 0xFFFF} page {at >> 16 & 0xFFF}"
    return pages, elsewhere, f"{place(at)}, which says {extra[0]:04x} {extra[1]:04x}" if elsewhere else "", silent, place(there) if silent else ""


def given_up(raw):
    """A part of a trial that took too long ends by itself, between two blocks or two files (late() in trial.c): where, or nothing"""
    raw = raw[8 + STEP.size:]
    magic = struct.unpack_from("<I", raw)[0] if len(raw) >= 16 else 0
    out = []
    if magic == SUMS and struct.unpack_from("<I", raw, 8)[0] >> 31:
        out.append(f"The files took too long to read: given up in file {struct.unpack_from('<H', raw, 4)[0]}")
    if magic == LATE:
        chip, at = divmod(struct.unpack_from("<H", raw, 12)[0], 0x1000)
        out.append(f"The look took too long: given up at chip {chip}, {'block' if at & 0x800 else 'number'} {at & 0x7FF}")
    if len(raw) >= look_size() + TRIAL_WROTE.size and magic != SUMS:
        behind, *went = TRIAL_WROTE.unpack_from(raw, look_size())
        if behind == WROTE and TOO_LONG in went[:8]:
            out.append(f"The small file took too long: given up before it was {FILE[went.index(TOO_LONG)]}")
        if behind == WROTE and went[0] == NO_NOTES:
            out.append("What the start had noted was gone at the end of the trial, as somebody else has used that memory: so no file was written")
        if behind == FILED and len(raw) >= look_size() + TRIAL_FILES.size and (late := TRIAL_FILES.unpack_from(raw, look_size())[4]):
            out.append(f"The many files took too long: given up in stage {TRIAL_FILES.unpack_from(raw, look_size())[3]} before file {late - 1}")
    return out


def name_sum(name):
    out = 2166136261
    for b in name.encode():
        out = (out ^ b) * 16777619 & 0xFFFFFFFF
    return out


def folder(path):
    """the same of a folder on this computer, and the names"""
    out = {}
    for p in sorted(Path(path).rglob("*")):
        if p.is_file():
            data = p.read_bytes()
            out[name_sum(p.name), len(data), zlib.crc32(data)] = str(p.relative_to(path))
    return out


def compare(files, other, names, title):
    """files and other: [(name, bytes, sum)]"""
    a, b = collections.Counter(files), collections.Counter(other)
    same, here, there = a & b, a - b, b - a
    out = [f"{title}: {sum(same.values())} files are the same"]
    called = {f[0]: names[f] for f in names}
    for f in sorted(here, key=lambda f: f[1:]):
        twin = [o for o in there if o[1:] == f[1:]] or [o for o in there if o[0] == f[0]]
        what = "only on the player" if not twin else f"there as {names.get(twin[0], hex(twin[0][0]))}" if twin[0][0] != f[0] else "DIFFERENT"
        there -= collections.Counter(twin[:1])
        out.append(f"   {names.get(f) or called.get(f[0], hex(f[0]))}, {f[1]} bytes, {f[2]:08x}: {what}")
    out += [f"   {names.get(o, hex(o[0]))}, {o[1]} bytes, {o[2]:08x}: not on the player now" for o in sorted(there, key=lambda f: f[1:])]
    return "\n".join(out)


def wrong(raw):
    """struct nand_wrong, the first thing that was not in the flash as it should be"""
    if len(raw) < NAND_WRONG.size or NAND_WRONG.unpack_from(raw, len(raw) - NAND_WRONG.size)[0] != WRONG:
        return []
    _, said, result, bits, first, sectors, us, chip, block, page, byte, *extra, wanted, found = NAND_WRONG.unpack_from(raw, len(raw) - NAND_WRONG.size)
    if chip == 0xFFFF:
        return ["NOTHING WAS READ"]
    out = [f"NOT AS IT SHOULD BE: chip {chip} block {block} page {page}, sectors {first} to {first + sectors - 1}: {READS.get(result, result)}, at most {bits} bits corrected in a KB; "
           f"the chip said {'yes' if said == 1 else 'NO' if not said else hex(said)}"]
    words = lambda e: " ".join(f"{x:04x}" for x in e)
    if wanted != b"\xff" * 8 or extra[:4] != [0xFFFF] * 4:
        where = f"from byte {first * 512 + (byte & ~7)}" if byte < sectors * 512 else "all bytes the same"
        out.append(f"   to be there: {wanted.hex(' ')} | {words(extra[:4])}   ({where}{f', the first wrong one is {first * 512 + byte}' if byte < sectors * 512 else ''})")
    else:
        out.append("   to be there: nothing")
    return out + [f"   is there:    {found.hex(' ')} | {words(extra[4:])}"]


class Look:
    """What nand_look() has copied"""
    def __init__(self, raw):
        self.magic, self.steps, self.runs, self.pages, self.turn, _, self.lost_logs, self.doubt = struct.unpack_from("<I5HBb", raw)
        at = 16
        self.zones = raw[at:at + 80]; at += 80
        self.step = [raw[at + i * STEP.size:][:STEP.size] for i in range(min(self.steps, STEPS))]; at += STEPS * STEP.size
        self.start = sum(not STEP.unpack(s)[-2] for s in self.step)
        self.tables = raw[at:at + 0x210]; at += 0x210
        self.lists = lists = [struct.unpack_from("<144H", raw, at + 288 * z) for z in range(4)]; at += 4 * 288
        blank = [int.from_bytes(raw[at + 256 * z:][:256], "little") for z in range(4)]; at += 1024
        run = [struct.unpack_from("<2H", raw, at + 4 * i) for i in range(min(self.runs, RUNS))]; at += 4 * RUNS
        page = [struct.unpack_from("<6H", raw, at + 12 * i) for i in range(min(self.pages, PAGES))]
        self.chips, self.per_page, self.image = self.tables[0x178], self.tables[0x17C], self.r16(0x20377E)
        self.per_block, self.blocks = self.r16(0x203786), self.r16(0x20378A)
        self.image_list = [self.r16(0x203800 + 2 * i) for i in range(min(self.image, 8))]
        self.chip = [Chip(self, z, lists[z], blank[z], [r for r in run if r[0] >> 12 == z], [p for p in page if p[0] >> 12 == z]) for z in range(min(self.chips, 4))]

    def r16(self, a): return struct.unpack_from("<H", self.tables, a - 0x203600)[0]
    def r32(self, a): return struct.unpack_from("<I", self.tables, a - 0x203600)[0]


class Chip:
    def __init__(self, all, z, lists, blank, run, page):
        place = 0x203720 + 20 * z
        self.z, self.directory, self.list = z, (all.r16(place), all.r16(place + 2)), (all.r16(place + 4), all.r16(place + 6))
        self.size, self.parts, self.order = all.r16(place + 12), all.tables[place + 14 - 0x203600], int.from_bytes(all.tables[place + 15 - 0x203600:][:2], "little")
        self.logs = [lists[4 * i:4 * i + 4] for i in range(14)]
        self.signed = signed(lists)
        self.empty = [(lists[64 + i], lists[104 + i]) for i in range(40)]
        self.blank = {b for b in range(2048) if blank >> b & 1}
        self.pages = {p[0] & 0xFFF: (p[1], p[2:]) for p in page}
        self.map, count = {}, self.parts * 256
        for (n, block), (after, _) in zip(run, run[1:] + [(z << 12 | count, 0)]):
            for i in range((after & 0xFFF or 4096) - (n & 0xFFF)):
                if block != 0xFFFF:
                    self.map[(n & 0xFFF) + i] = block + i


DOUBTS = {-1: "too many blocks of a chip are worn, or one of them holds something old and cannot be emptied", -2: "a table cannot be read, or names a block that does not exist",
          -3: "a block is in two tables", -4: "a block that no table names holds a piece of the disk: the boot program has lost a log",
          -5: "a block holds another piece of the disk than the table says"}          # nand_closed()


def rules(look):
    """What does not fit the rules this project's storage driver keeps; and in a second list the empty blocks that the boot program has forgotten, which is no fault: each time it makes its tables
    anew it keeps some of the first empty ones for lists, and those that it then does not need are in no table. The next start of this system that may write puts them into the list again"""
    out, forgotten = [], []
    if 0 < look.lost_logs <= 14:
        out.append(f"{look.lost_logs} of the logs below {'are' if look.lost_logs > 1 else 'is'} in no table: the boot program has lost {'them' if look.lost_logs > 1 else 'it'} at a start. "
                   "This system has found it by what its pages say, and can read it")
    if look.doubt:
        out.append(f"NOTHING IS WRITTEN TO THIS STORAGE, on no chip: {look.doubt} = {DOUBTS.get(look.doubt, '?')}")
    for i, block in enumerate(look.image_list):
        r, extra = look.chip[0].pages.get(block, (255, (0xFFFF, 0xFFFF)))
        if r == 255 or extra[0] != 0x40FF or extra[1] != i:
            out.append(f"chip 0: block {block} is number {i} of the image, but: {READS.get(r, r)}, {says(extra)}")
    never = {*range(BOOT), look.r16(0x2037B8), *look.image_list}                 # the boot program, the list of the image's blocks, the image
    for block in sorted({s[3] for s in map(STEP.unpack, look.step) if not s[2]} & never):
        out.append(f"chip 0: one of the steps goes into block {block}, WHICH MUST NEVER BE WRITTEN: {'the boot program' if block < BOOT else 'the firmware image or its list'}")
    for c in look.chip:
        mapped, seen = set(c.map.values()), {}
        uses = [(b, f"number {n}") for n, b in c.map.items()] + [(l[1], f"log {i}") for i, l in enumerate(c.logs) if l[0] != 0xFFFF] + \
            [(b, "empty") for b, _ in c.empty if b not in (0xFFFF, 0xFFFE)] + [(c.directory[0], "directory"), (c.list[0], "list of logs")]
        for block, use in uses:
            if block in seen:
                out.append(f"chip {c.z}: block {block} is {seen[block]} and {use}")
            seen[block] = use
            if block >= look.blocks or not c.z and (block < BOOT or block in look.image_list):
                out.append(f"chip {c.z}: block {block} ({use}) must never be written")
        for i, l in enumerate(c.logs):
            if l[0] != 0xFFFF and l[0] not in c.map:
                out.append(f"chip {c.z}: log {i} is of number {l[0]}, which is not in the map")
        in_use = sum(l[0] != 0xFFFF for l in c.logs) + sum(b != 0xFFFF for b, _ in c.empty)
        if in_use < 26:
            out.append(f"chip {c.z}: only {in_use} logs and empty blocks: the boot program makes the tables anew at every start")
        if len(c.map) != c.size:
            out.append(f"chip {c.z}: {len(c.map)} blocks in the map, but the size is {c.size}")
        for block, _ in c.empty:
            r, extra = c.pages.get(block, (255, None))
            if block < 0xFFFE and r != 255:
                out.append(f"chip {c.z}: block {block} is in the list of empty ones, but: {READS.get(r, r)}, {says(extra)}")
        for block, (r, extra) in sorted(c.pages.items()):
            if block in mapped:
                out.append(f"chip {c.z}: block {block} of the map: {READS.get(r, r)}, {says(extra)}")
            elif block not in seen and extra != MARKED and (in_use < 40 or r != 255) and not (  # the list has no room for more
                    extra[0] >> 12 in (10, 11) or extra[0] >> 8 in (0x40, 0x88) or not c.z and block < BOOT):
                if r == 255 and not c.signed and block < 64 + look.blocks // 256:      # only where it looks for them, and only if it has written last
                    forgotten.append((c.z, block))
                else:
                    out.append(f"chip {c.z}: block {block} is in no table: {READS.get(r, r)}, {says(extra)}")
        if c.directory[1] + 1 + look.per_block // 22 > look.per_block:
            out.append(f"chip {c.z}: the block of the directory is nearly full: page {c.directory[1]}")
    return out, forgotten


def problems(look): return rules(look)[0]


def files(raw):
    """struct trial_files: how the longer trial went"""
    _, large, again, stages, _, *all = TRIAL_FILES.unpack_from(raw, look_size())
    out = [f"The longer trial, {'second' if again else 'first'} run; the large file has {large} bytes" + ("" if stages == 4 else f". IT ENDED IN STAGE {stages}")]
    for i, name in enumerate(STAGES[again][:stages]):
        done, bad, first, why, longest, ms = all[i * 6:i * 6 + 6]
        out.append(f"   {name}: {done} in {ms / 1000:.1f} s, at most {longest} ms at a time; " +
                   (f"{bad} NOT AS THEY SHOULD BE, the first one is number {first}: {OTHER.get(why, f'error {why}')}" if bad else "nothing wrong"))
    return out


def text(raw):
    magic, writes, why, state, repaired = struct.unpack_from("<I4B", raw)
    out = [f"This run {WRITES[writes]}. nand_init: {state}" + (f" (repair: {repaired})" if repaired else "") + f". Reason for writing nothing more: {why} = {WHY[why]}"]
    if state:
        out.append("The storage was not found: " + ("a start is needed that puts its tables right" if state >= 40 else "the player's boot program, which holds its driver, had not run or is another one"))
    if raw[8]:
        out.append(("The step that went wrong: " if why else "The last step: ") + step(raw, 8))
    out += given_up(raw)
    raw_all, raw = raw, raw[8 + STEP.size:]
    if not raw:
        return "\n".join(out)
    if sums(raw_all) is not None:
        those, bad, secs = sums(raw_all)
        out.append(f"{len(those)} files, {sum(f[1] for f in those)} bytes, read in {secs:.0f} s; {bad} could not be read")
        if places(raw_all):
            pages, elsewhere, first, silent, there = places(raw_all)
            out.append(f"{pages} pages say which one they are, and " + (f"{elsewhere} OF THEM ARE READ AS ANOTHER ONE, first of all {first}" if elsewhere else "all of them are read as that one"))
            if silent: out.append(f"{silent} pages cannot be read, first of all {there}")
        return "\n".join(out)
    out += wrong(raw)
    look = Look(raw)
    if len(raw) >= look_size() + TRIAL_WROTE.size:
        magic, *went = TRIAL_WROTE.unpack_from(raw, look_size())
        if magic == WROTE:
            out.append("A small file: " + ", ".join(f"{n} ({ms} ms)" if not r else f"{n}: FAILED ({r}, {ms} ms)" for n, r, ms in zip(FILE, went[:8], went[8:]) if r != 255))
        elif magic == FILED:
            out += files(raw)
    if look.magic == TRY:
        out.append("The run ended before the tables were copied. What was tried until then:")
    turn = None
    for i, s in enumerate(look.step):
        if STEP.unpack(s)[-2] != turn:
            turn = STEP.unpack(s)[-2]
            out.append(f"Turn {turn}, a save" + (":" if writes & 1 else ", as if nothing of the above had happened:") if turn else
                       "The start:" if writes & 1 else "What the start would have done, and then a save in each chip:")
        out.append(f"{i + 1:4} {step(s)}")
    if look.steps > STEPS:
        out.append(f"     and {look.steps - STEPS} more")
    if look.magic == LATE:
        silent = collections.Counter(c.z for c in look.chip for b, (r, _) in c.pages.items() if not r and (c.z or b >= BOOT))
        out.append("Until then so many blocks could not be read: " + (", ".join(f"{n} of chip {z}" for z, n in sorted(silent.items())) or "none"))
    if look.magic != LOOK:
        return "\n".join(out)
    out.append(f"{look.chips} chips, {look.blocks} blocks of {look.per_block} pages of {look.per_page} sectors; map from sector {look.r32(0x203780)}, "
               f"disk from {look.r32(0x203638) // 512} to {look.r32(0x203628)}, the image has {look.image} blocks; {look.runs} runs, {look.pages} other pages"
               + (" (NOT ALL OF THEM)" if look.runs > RUNS or look.pages > PAGES else ""))
    out.append("the blocks of the image: " + " ".join(map(str, look.image_list)))
    for c in look.chip:
        out.append(f"chip {c.z}: {c.size} blocks, {len(c.blank)} never written; directory in block {c.directory[0]} page {c.directory[1]}, list in {c.list[0]} page {c.list[1]}, "
                   f"{c.parts} parts of the map in " + " ".join(str(b) for b, (r, e) in sorted(c.pages.items()) if e[0] >> 12 == 11) +
                   ("; not signed: another system has written last", "; signed", "; signed, but the empty blocks have not been looked at yet")[c.signed])
        out.append("   logs (number, block, last page, age): " + ("; ".join(f"{a} {b} {'-' if p == 0xFFFF else p} {t}" + (" in order" if c.order >> i & 1 else "")
                                                                            for i, (a, b, p, t) in enumerate(c.logs) if a != 0xFFFF) or "none"))
        out.append("   empty (block:times): " + " ".join(f"{b}:{n:#x}" if n >= 0x1000 else f"{b}:{n}" for b, n in c.empty if b != 0xFFFF))
        rest = {b: v for b, v in c.pages.items() if b not in {b for b, _ in c.empty} and b not in {l[1] for l in c.logs if l[0] != 0xFFFF}}
        out.append("   others: " + "; ".join(f"{b} {READS.get(r, r) + ', ' if r != 1 else ''}{says(e)}" for b, (r, e) in sorted(rest.items())))
    found, forgotten = rules(look)
    out.append("Fits the rules." if not found else "DOES NOT FIT THE RULES:")
    return "\n".join(out + ["   " + f for f in found] + [f"Not a fault: chip {z}: the empty block {block} is in no table, because the boot program has made its tables anew and forgotten it. "
                                                         "The next start of this system that may write puts it into the list again." for z, block in forgotten])


def main(a):
    if not 1 <= len(a) <= 2:
        return __doc__
    raw = Path(a[0]).read_bytes()
    print(text(raw))
    if len(a) == 2:
        if not sums(raw):
            return "There are no sums in it."
        names = folder(a[1]) if Path(a[1]).is_dir() else {}
        print(compare(sums(raw)[0], list(names) or sums(Path(a[1]).read_bytes())[0], names, f"Compared with {a[1]}"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
