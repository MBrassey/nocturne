#!/usr/bin/env python3
"""The translations of all texts on the screen: lang/*.txt, one file for each language.

  mklang.py                 collects the texts from the sources, adds new ones to the files, checks all translations, and makes the
                            file for the firmware image
  mklang.py --make FILE     only makes that (the Makefile does), and nothing if a text of the sources is not in the files yet
  mklang.py --check         changes nothing, and fails if a text is not in the files, has no translation in one of them, or no room in its place
  mklang.py --missing       lists what has no translation yet
  mklang.py --tidy          also drops the translations of texts that are not used any more
  mklang.py --rename FILE   the English words have changed and their translations stay right: "old | new", a pair in a line

To correct a translation: change it in its file, behind the " = ", and run mklang.py. To begin a language: an empty file with the name it has
in image.py. lang/en.txt has notes for the translators, lang/rooms.txt the narrowest place of each text (sim/lang_test.py --rooms). How the
player finds a text: os/src/lang.c."""
import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path

import image

ROOT = Path(__file__).resolve().parent.parent
SRC, LANG = ROOT / "os/src", ROOT / "lang"
# In this order one chooses from them: that of their names, as each one writes it.
NAMES = {
    "cs": ("Čeština", "Czech"), "da": ("Dansk", "Danish"), "de": ("Deutsch", "German"),
    "en": ("English", "English"), "es": ("Español", "Spanish"), "fr": ("Français", "French"), "hr": ("Hrvatski", "Croatian"),
    "id": ("Indonesia", "Indonesian"), "it": ("Italiano", "Italian"), "hu": ("Magyar", "Hungarian"), "nl": ("Nederlands", "Dutch"), "no": ("Norsk", "Norwegian"),
    "pl": ("Polski", "Polish"), "pt": ("Português", "Portuguese"), "pt-BR": ("Português (BR)", "Portuguese (Brazil)"),
    "ro": ("Română", "Romanian"), "sk": ("Slovenčina", "Slovak"), "fi": ("Suomi", "Finnish"), "sv": ("Svenska", "Swedish"),
    "vi": ("Tiếng Việt", "Vietnamese"), "tr": ("Türkçe", "Turkish"), "el": ("Ελληνικά", "Greek"), "ru": ("Русский", "Russian"),
    "uk": ("Українська", "Ukrainian"), "he": ("עברית", "Hebrew"), "ar": ("العربية", "Arabic"), "th": ("ไทย", "Thai"),
    "ja": ("日本語", "Japanese"), "zh": ("简体中文", "Chinese (simplified)"), "zh-TW": ("繁體中文", "Chinese (traditional)"), "ko": ("한국어", "Korean")}
CODES = image.LANGUAGES  # in the order of their numbers
assert sorted(CODES) == sorted(NAMES) and CODES[0] == "en"

# Sources without anything to read: their constants are signs of file formats and the like.
SILENT = """aac adc ape app assets audio bookcover chargeapp chime clock coverjpeg coverkeep covermore coverpng covers coverviz crash dial diskio feed flac gfx glyphs guard keys
    lang lcd libc load m4a mjpeg mp3 nand player power radio radio_hw recorder recovery route sd settings shapes speed synth tags trial usbdev usbdisk viz vorbis wav wires wma""".split()
# The same for headers: what these have are the words of HTML, and of headings in books.
SILENT_TOO = {f"epub_{part}.h" for part in ("mark", "papers", "page", "order", "write")}
# What stands in a call of these is no text either.
CALLS = """_Static_assert __asm__ asm __attribute__ section optimize strcmp memcmp strncmp same_name f_open f_opendir f_mkdir f_unlink f_rename f_pass through bmp_open
    own_file load image_file sim_must dir_open style_line strchr among IS PACK open_signed""".split()
# Neither are these, wherever they stand.
NO_TEXT = {"MEMO", "LECT", "MARK", " MARK ", "MRK", "background", "background2", "panel", "text", "dim", "accent", "accent2", "accent text", "title",
           "Nocturne", "AΩЯ", "Nocturne motion", "Motion", "Walk with me", "Plug me in",  # the last ones are for developers (stepsapp.c)
           "M", "VOL", " MHz", "0123456789ABCDEF", "a line has 31 bytes at most", "room",
           "English",  # like all names of languages it stands as it is (langapp.c)
           "IVXLCDM", "chshthphwhscckknwrbrcrdrfrgrkrprtrclpl", "A", "a", "WSLN|MDY", "METADATA_BLOCK_PICTURE=", "MP3", "WAV", "FAT12", "FAT16", "FAT32", "exFAT", "NO NAME    FAT32   ", "COVER.", "FOLDER.", "RRaA", "rrAa", "RIFF", "LIST", "movi", "avih", "amvh",
           "strh", "vids", "auds", "strf", "idx1", "REC", "_x", "clip",
           "Aurora", "Orbit", "Vega", "Lyra", "Nova", "Halo", "Comet", "Sakura", "Pulsar", "Zenith", "Prism", "Atlas", "Rigel", "Mira", "Deneb", "Altair",  # the patterns of
           "Spica", "Antares", "Sirius", "Castor", "Capella", "Atria",  # Pulse keep their names, like those of stars
           "Serif", "Sans",  # and so do typefaces
           "AOOLDTD", "System Volume Information", "$RECYCLE.BIN", "FOUND.00", "CONPRNAUXNULCOMLPT", "ĲIJĳij′'″\"ﬀffﬁfiﬂflﬃffiﬄfflﬅstﬆst"}
# A program's texts that mean something else elsewhere: they may have another translation there.
AGAIN = {"clockapp": {"Soft"}, "recsetapp": {"Player", "Small", "Good"}}
# lang/rooms.txt has the narrowest of all places where a text stands. In these programs it has more room, and may have a longer translation;
# the day of a memo is left out when it is too long, and Files then only says how much is free of a storage that is counted in MB.
WIDER = {("fileask", "Move"): 93, ("recapp", "Can't save"): 120, ("clockapp", "Date"): 64, ("clipapp", "Save"): 64, ("memos", "Today _"): 66, ("memos", "Yesterday _"): 66, ("filejob", "_ copied"): 160,
         ("memos", "_ min free"): 111, ("memos", "_ hours free"): 111, ("bookshelf", "_ min left"): 87, **{(s, "_ min left"): 79 for s in ("files", "fileask", "filejob", "nameapp", "namejob", "card", "usbapp", "updateapp")},
         **{(s, "_ of _ free"): 59 for s in ("shell/choices", "files", "aboutapp")}}
# What of the system is on the screen only while no program is open: the functions and tables where it stands. In memory these texts share a
# place with those of the programs (lang.c).
MENUS = {"shell/home": "tiles music_word home_tile home_play".split(), "shell/phones": "bt_word bt_switch phones_row phone_row out_row".split(),
    "shell/rows": ["leads_to", "scene_list"], "shell/tiles": ["scene_tiles", "scene_grid"], "shell/music": ["music_play"],
    "shell/choices": "group_tile off_name idle_name store_word store_free setting_says choice change".split(), "shell/question": ["ask_first", "ask_over"],
    "shell/buttons": ["step_in_rows"], "shell/ways": ["go_home"], "shell/programs": ["app_begin", "more_row"], "library": ["ent_name", "folder_name"],
    "ui": ["themes", "ui_custom"], "coverfind": ["tell"]}
# But not these: the menu of a song and the question where to play may lie over a program
ABOVE = {"Shuffle", "Repeat", "Sleep", "Equalizer", "EQ", "Favorite", "Yes", "No", "Show in folder", "Lyrics", "Delete song", "Delete memo", "Delete it", "Put the card back in", "Name too long",
         "\ue003 Edit",
         "Speed", "Repeat part", "Repeat to here", "Stop repeating", "Save this part", "At its end: \ue004, \ue002",
         "Play where?", "Use speaker", "Keep waiting", "Reconnect", "The radio waits", "The video waits", "The music waits"}
# Texts that a source is still to get, and how wide their places are in the body and in the bold font. They are translated already, and their room in
# memory is counted. Once the source says one of them, its entry here can go.
SOON = {}
POWER = "powermenu"  # its pages lie over everything else, and nothing of that is seen meanwhile: they have the same place as well
HELP = "shell/help"  # its sentences are only in memory while they are shown, and their translations as well: a part of their own
# Bytes that a translation may have where there is less memory for it than elsewhere: ui_note (ui.h), Books' menu (books.c), the names
# the Library puts together (libapp.c), and a date's order (clockapp.c)
LESS = {"_m": 14, "_ s": 9, "_%": 9, "Unknown": 39}
LONG = 60  # a text with a hole in it that is longer than that has a place for a whole one, TEXT_MOST and more (sim_made() in sim.c)
# Dates (names.h): the order of one, and what is in every program that shows some, though most need only a part of it
ORDER = r"[WLDMSNY](,? [WLDMSNY])+"
MONTHS = "January February March April May June July August September October November December".split()
DAYS, INITIALS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(), "M T W T F S S"


def constant(name, file="lang.h"):
    return int(re.search(rf"#define {name} (\d+)", (SRC / file).read_text())[1])


# ---------- the texts in the sources ----------

def tokens(t):
    """(kind, text, line) of everything in a source but comments; strings that follow each other are one"""
    i, line = 0, 1
    kinds = re.compile(r"""(?P<space>\s+|/\*.*?\*/|//[^\n]*)|(?P<cpp>\#(?:[^\n/\\]|\\.|/(?!\*)|/\*.*?\*/)*)|(?P<text>"(?:[^"\\]|\\.)*")|(?P<char>'(?:[^'\\]|\\.)*')|(?P<word>\w+)|(?P<sign>.)""", re.S)
    out = []
    while i < len(t):
        m = kinds.match(t, i)
        kind, v = m.lastgroup, m.group()
        if kind == "text":
            v = v[1:-1]
            if out and out[-1][0] == "text":
                v = out.pop()[1] + v
        if kind != "space":
            out.append((kind, v, line))
        line += m.group().count("\n")
        i = m.end()
    return out


# The signs of the buttons within a text (ui.h, A_BUTTON), as the files of the translators have them
SIGNS = {chr(0xE001 + i): f"{{{name}}}" for i, name in enumerate(("Back", "Play", "Next", "M", "VOL"))}


def plain(t):
    for sign, name in SIGNS.items():
        t = t.replace(sign, name)
    return t


def signed(t):
    for sign, name in SIGNS.items():
        t = t.replace(name, sign)
    return t


ESCAPES = {r"\"": '"', r"\\": "\\", r"\n": "\n", r"\r": "\r", r"\0": "\0", r"\'": "'"}


def texts_of(path):
    """(text, the function or table it is in) of all constants that may be texts, in their order; and all others. A header's texts belong to
    whoever includes it"""
    found, others, sim, calls, depth, square, place, last = [], [], [], [], 0, 0, "", ""
    for kind, v, line in tokens(path.read_text()):
        if kind == "cpp":
            word, *rest = v[1:].split(None, 1)
            if word == "include" and not any(sim) and (m := re.match(r'"([^"/]+)"', rest[0])) and (SRC / m[1]).exists() and m[1] not in SILENT_TOO:
                for more, to in zip(texts_of(SRC / m[1]), (found, others)):
                    to += more
            if word in ("if", "ifdef", "ifndef"):
                sim.append(word == "ifdef" and rest[0].split()[0] == "SIM")
            elif word == "else":
                sim[-1] = False
            elif word == "endif":
                sim.pop()
            continue
        if any(sim):  # only on the computer
            continue
        if kind == "word":
            if not depth and not calls and not square:
                place = v if v not in ("static", "const", "char", "int", "void", "struct", "MORE", "HICODE", "SELDOM", "PART", "ALSO", "CONST", "WORDS", "LOADED", "LOADED_CONST", "LATER", "LATER_CONST") else place
            last = v
        elif kind == "sign":
            if v == "(":
                calls.append(last)
            elif v == ")" and calls:
                calls.pop()
            elif v in "{}":
                depth += 1 if v == "{" else -1
            elif v in "[]":
                square += 1 if v == "[" else -1
            last = ""
        elif kind == "text":
            v = re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), re.sub(r"\\x[0-9a-f]{2}", "\x01", v))
            v = re.sub(r"\\.", lambda m: ESCAPES.get(m.group(), "\x01"), v)
            if "\0" in v and v.isupper():  # words that are looked for in a file (bookshelf.c)
                others += [(word, place) for word in v.split("\0")]
                continue
            for word in v.split("\0"):
                word = word.removeprefix("\n")  # which says where it stands (app_ask())
                shown = not set(calls) & set(CALLS) and re.search(r"[A-Za-z]|_%|_\. _", word) and not re.search(r"^/|^1:|^\.|[\x01-\x1f]|%\d|^\w+\.\w{3,4}$|^\d[A-Z]|^[\d.]+x$|^NOC[A-Z0-9 ]+$|^([A-Z0-9]+ )+$", word) and word not in NO_TEXT
                (found if shown else others).append((word, place))
    return found, others


def programs():
    """{source: number of its program}, and how many programs there are"""
    apps = dict((m[1], int(m[0])) for m in re.findall(r"(\d+):(\w+)", re.search(r"^APPS = (.*)", (ROOT / "sim/Makefile").read_text(), re.M)[1]))
    names = re.search(r"enum \{ (APP_[^}]*) \}", re.sub(r"/\*.*?\*/", "", (SRC / "app.h").read_text(), flags=re.S))[1]
    of, n = {}, 0
    for name, _, same in (map(str.strip, x.partition("=")) for x in names.split(",")):
        of[name] = n = of[same] if same else n
        n += 1
    assert max(apps.values()) == of["PROGRAMS"] - 1, "app.h and sim/Makefile have other programs"
    return apps, of["PROGRAMS"]


def calls(path, what):
    """does this source, or a header that it includes, call that? names.h, where it stands, does not count"""
    text = path.read_text()
    return what in text or any(calls(SRC / h, what) for h in re.findall(r'^#include "([^"/]+)"', text, re.M) if h != "names.h" and (SRC / h).exists())


def sources():
    """the sources of the system as the Makefile has them, and for the one piece of the shell its parts (shell.c)"""
    all_ = re.findall(r"src/([\w/]+)\.c", (ROOT / "os/Makefile").read_text().split("\nSRCS = ")[1].split("\n\n")[0])
    parts = re.findall(r'#include "(\w+)\.c"', (SRC / "shell/shell.c").read_text())
    return [s for name in all_ for s in ([f"shell/{part}" for part in parts] if name == "shell/shell" else [name])]


class Texts:
    """What there is to translate: in .sections {source: [(text, place)]}, each text where it comes first. What a program shares with the
    system is found in the system's sources."""
    def __init__(self):
        self.program, self.count = programs()
        self.program[POWER], self.program[HELP], self.menus = range(self.count, self.count + 3)  # parts of their own, too; the system is -1
        self.count += 3
        order = [s for s in dict.fromkeys(sources()) if s not in SILENT and s != HELP] + [HELP]
        order.sort(key=lambda s: self.program.get(s, -1))
        self.sections, self.of, self.said, self.others, seen = {}, {}, {}, {}, {}  # .said: {source: all texts in it}, .others: what else is written there
        found = {}
        for s in order:
            found[s], others = texts_of(SRC / f"{s}.c")
            found[s] += [(t, "still to come") for t in SOON.get(s, ()) if t not in dict(found[s])]
            self.others[s] = {w for w, _ in others}
            if INITIALS in dict(found[s]):
                spare = {*([] if self.orders(found[s]) & set("WL") or calls(SRC / f"{s}.c", "MONDAY +") else DAYS), *([] if calls(SRC / f"{s}.c", "put_initial(") else [INITIALS])}
                found[s] = [x for x in found[s] if x[0] not in spare]
            self.said[s] = {t for t, _ in found[s]}
        system = [s for s in order if s not in self.program]
        self.always = {t for s in system for t, place in found[s] if t in ABOVE or place not in MENUS.get(s, ())}
        self.at_times = {t for s in system for t in self.said[s]} - self.always  # only with the menus: a program that says it, too, needs it as well
        for s in order:
            part = self.program.get(s, -1)
            for text, place in found[s]:
                if text in seen.setdefault(part, set()) or text in seen.setdefault(-1, set()) and text not in AGAIN.get(s, ()):
                    continue
                seen[part].add(text)
                self.sections.setdefault(s, []).append((text, place))
                self.of.setdefault(text, []).append(s)

    @staticmethod
    def orders(found, now=str):
        """the letters in all orders of dates among these texts"""
        return set("".join(now(t) for t, _ in found if re.fullmatch(ORDER, t)))

    def part(self, section, text=None):
        """-1 = the system. With a text: those of the menus are a part of their own"""
        return self.menus if text in self.at_times and section not in self.program else self.program.get(section, -1)

    def all(self):
        return [(s, t) for s, found in self.sections.items() for t, _ in found]


# ---------- the files of the translators ----------

HEAD = """# Nocturne in {name}: all texts on the screen
#
# English = translation
#
# _ is a place where a number or a name is put in: it has to be in the translation as well, wherever it belongs there.
# {{Back}}, {{Play}}, {{Next}}, {{M}} and {{VOL}} are the signs of these buttons.
# There is little room on the screen: short words, and rather another one than a longer one. mklang.py says what is too long.
# After a change: python3 tools/mklang.py
"""
GONE = "no longer used"


def table_of(path):
    """{text: what follows its " = "} of a file for all languages"""
    lines = signed(path.read_text()).splitlines() if path.exists() else []
    return dict(re.fullmatch(r"(.+?) = (.*)", x).groups() for x in lines if x and x[0] not in "#[")


def rooms_of():
    """{text: how wide its narrowest place is in the body and in the bold font}"""
    return {**{t: room for texts in SOON.values() for t, room in texts.items()}, **table_of(LANG / "rooms.txt")}


class Catalogue:
    def __init__(self, code):
        self.code, self.file = code, LANG / f"{code}.txt"
        self.of, self.remarks = {}, {}  # {(section, text): translation}, and what a translator has noted above it
        section, remark = "", []
        for n, line in enumerate(signed(self.file.read_text()).splitlines() if self.file.exists() else [], 1):
            if m := re.fullmatch(r"\[(.+)\]", line):
                section, remark = re.sub(r"\.[ch]$", "", m[1]), []
            elif line.startswith("# ") and section:
                remark.append(line)
            elif line.strip() and not line.startswith("#"):
                m = re.fullmatch(r"(.+?) =(?: (.*))?", line.rstrip())
                if not m:
                    sys.exit(f"{self.file}:{n}: there is no \" = \" in this line: {line}")
                self.of[section, m[1]] = m[2] or ""
                if remark:
                    self.remarks[section, m[1]] = remark
                remark = []

    def find(self, section, text, program):
        """a program's own word for something, or the one of the system; or, for a text that has moved, that of another section"""
        for key in (section, text), *(k for k in self.of if k[1] == text and k[0] != section and (program or k[0] != GONE)), (GONE, text):
            if self.of.get(key):
                return self.of[key]
        return ""

    def write(self, texts, tidy, notes):
        out, used = [HEAD.format(name=NAMES[self.code][1])], set()
        for section, found in texts.sections.items():
            rows, last = [f"[{section}.c]"], None
            own = [(t, None) for s, t in self.of if s == section and self.is_own(texts, s, t)]
            for text, place in found + own:
                if place != last:
                    rows.append(f"#: {place}" if place else "#: here in other words than elsewhere")
                    last = place
                if text in notes:
                    rows.append(f"#. {notes[text]}")
                rows += self.remarks.get((section, text), [])
                rows.append(f"{text} = {self.find(section, text, texts.part(section) >= 0)}".rstrip())
                used.add(text)
            out.append("\n".join(rows) + "\n")
        gone = [f"{t} = {v}" for (_, t), v in self.of.items() if t not in used and v]
        if gone and not tidy:
            out.append("\n".join([f"[{GONE}]", *dict.fromkeys(gone)]) + "\n")
        new = plain("\n".join(out))
        if not self.file.exists() or self.file.read_text() != new:
            self.file.write_text(new)

    def system(self, texts, text):
        """the system's word for something"""
        return next((self.of[s, text] for s in texts.of.get(text, ()) if s not in texts.program and self.of.get((s, text))), "")

    def is_own(self, texts, section, text):
        """whether a program has another word for something than the system"""
        return section in texts.program and text in texts.said[section] & (texts.always | texts.at_times) and section not in texts.of[text] and self.of[section, text] not in ("", self.system(texts, text))

    def block(self, texts, part):
        """{text: translation} of a part, without those that are the same in English"""
        out = {}
        for section in texts.said:  # also one that says only what the system says, too
            found = texts.sections.get(section, ())
            out.update((t, self.of.get((section, t), "")) for t, _ in found if texts.part(section, t) == part)
            if texts.part(section) == part and "put_word(" not in (SRC / f"{section}.c").read_text():  # of the names' forms only those that it asks for
                asked = texts.orders(found, lambda t: self.of.get((section, t)) or t)
                for names, forms in (MONTHS, 3 if "M" in asked else 2 if "N" in asked else 1), (DAYS, 2 if "L" in asked else 1):
                    out.update((t, "|".join(out[t].split("|")[:forms]) + "|") for t in names if out.get(t, "").count("|") >= forms)
            if part not in (-1, texts.menus) and texts.part(section) == part:
                out.update((t, self.system(texts, t)) for t in sorted(texts.said[section] & texts.at_times))
                out.update((t, v) for (s, t), v in self.of.items() if s == section and self.is_own(texts, s, t))
        return {t: v for t, v in out.items() if v and (v != t or t in texts.always and part >= 0 and self.system(texts, t) != t)}

    def missing(self, texts):
        return [t for s, t in texts.all() if not self.of.get((s, t))]

    def unlisted(self, texts):
        return [(s, t) for s, t in texts.all() if (s, t) not in self.of]


def rename(path):
    """Other words in English: in all files, also those with notes and widths. A line of `path`: old | new, and perhaps | why"""
    of = dict(m.groups() for line in path.read_text().splitlines() if (m := re.fullmatch(r"(.+?) \| (.+?)(?: \|.*)?", line)))
    for file in sorted(LANG.glob("*.txt")):
        lines = file.read_text().splitlines(keepends=True)
        for i, line in enumerate(lines):
            text, middle, rest = line.partition(" =")
            if middle and line[0] not in "#[":
                lines[i] = " + ".join(of.get(t, t) for t in text.split(" + ")) + middle + rest
        file.write_text("".join(lines))


def catalogues():
    return {code: Catalogue(code) for code in CODES if code != "en" and (LANG / f"{code}.txt").exists()}


def unlisted(texts, there):
    """what is on the screen and not in every file"""
    lost = dict.fromkeys(x for c in there.values() for x in c.unlisted(texts))
    return [f"os/src/{s}.c: \"{plain(t)}\" is in no list" for s, t in lost]


ASK = """Every text on the screen has to be in lang/*.txt: python3 tools/mklang.py puts it there, and behind its " = " belongs the translation. For something
that nobody reads on the screen there are NO_TEXT, CALLS and SILENT in tools/mklang.py."""


# ---------- the file for the firmware image ----------

def number(b):
    h = 2166136261
    for c in b:
        h = (h ^ c) * 16777619 & 0xFFFFFFFF
    return h


class Keys:
    """For the blocks of each part {part: texts} in all languages a factor with which the numbers of their texts all differ, and also from those of
    everything else that may be looked up there: what is not in the block of a program, the menus or the power menu is looked up in the system's"""
    def __init__(self, texts, known):
        said = {part: {t for s in texts.said if texts.part(s) == part for t in texts.said[s] | texts.others[s]} for part in range(-1, texts.count)}
        self.number, self.of = {t: number(t.encode()) for found in said.values() for t in found}, {}
        for part in said:
            own = {t for blocks in known for t in blocks[part]}
            others = said[part] if part == texts.program[HELP] else said[part] | said[-1]
            if part < 0:
                others = others.union(*(said[p] - blocks[p].keys() for blocks in known for p in said))
            self.of[part] = self.search([self.number[t] for t in own], {self.number[t] for t in others - own})

    @staticmethod
    def search(own, others):
        """(factor, bits of the number that say where to look). The more there are the harder it is to find one, but each bit doubles a table"""
        bits, key = 3 if len(own) <= 24 else 4 if len(own) <= 100 else 5, 0x9E3779B1
        while True:
            for tries in range(6000):
                key += 2
                factor = key * 0x2545F491 & 0xFFFFFFFF | 1
                shown = {(h * factor & 0xFFFFFFFF) >> 24 - bits for h in own}
                if len(shown) == len(own) and not any((h * factor & 0xFFFFFFFF) >> 24 - bits in shown for h in others):
                    return factor, bits
            bits += 1


class Spelling:
    """The codes for the texts of a language, 255 of them at the most. A code is a letter, up to 127 or one of 128 others that are near each other; or a
    page of 255 letters, and the byte behind it says which one; or a pair: two codes that often follow each other, or a page and its byte.
    What counts is the memory for the codes, the system's texts and the largest of the other blocks. The search for the best pairs goes on until all has
    its room: it takes away the codes that are of little use, finds new ones, and lets what is too large matter more.
    blocks: {part: (its translations, how many bytes it needs besides them)}, room: for all this, most: bytes for the codes"""
    DEEP = 9  # pairs in pairs: spell() of lang.c calls itself for them

    def __init__(self, blocks, apart, room, most):
        self.most = most
        self.words = sorted({t for ts, _ in blocks.values() for t in ts})
        letters = {c for t in self.words for c in t}
        used = Counter(ord(c) >> 7 for t in self.words for c in t if "\x80" <= c < "\u8000")
        self.near = max(used, key=lambda n: (used[n], n), default=1)
        self.own = {c for c in letters if ord(c) >> 7 in (0, self.near)}
        self.pages = sorted({(ord(c) - 1) // 255 for c in letters})
        self.pairs, self.deep = {}, {}
        self.split = {t: [*t] for t in self.words}
        matters, best = {p: 60 if p < 0 else 1 if p == apart else 10 for p in blocks}, None
        for tries in range(30):
            self.weight = Counter()
            for p, (ts, _) in blocks.items():
                self.weight.update(dict.fromkeys(ts, round(16 * matters[p])))
            if tries:
                self.thin(len(self.pairs) // (8 if tries < 15 else 16))
            self.fill()
            self.shortest(self.words)
            size = {p: more + sum(2 + sum(map(self.bytes, self.split[t])) for t in ts) for p, (ts, more) in blocks.items()}
            others = {p: n for p, n in size.items() if p not in (-1, apart)}
            most = max(others.values())
            need = self.room() + size[-1] + most
            if not best or need < best[0]:
                best = need, {*self.own}, {**self.pairs}
            if best[0] <= room:
                break
            for p, n in others.items():
                matters[p] = max(.1, matters[p] * max(.6, 1 + (n - most + 24) / 100))
            much = sum(matters[p] for p in others) / 60
            matters.update((p, matters[p] / much) for p in others)
        self.need, self.own, self.pairs = best
        self.shortest(self.words)
        self.of = {c: i for i, c in enumerate([*sorted(self.own), *self.pages, *self.pairs], 1)}

    def room(self):
        """how many bytes the codes need: head()"""
        return 3 + len(self.own) + len(self.pages) + 2 * len(self.pairs)

    def bytes(self, x):
        return 1 if x in self.own or x in self.pairs else 2

    def shortest(self, words):
        """each of them in as few codes as possible"""
        lengths = sorted({len(p) for p in self.pairs} - {1})
        for t in words:
            need, step = [0] * (len(t) + 1), [1] * len(t)
            for i in range(len(t) - 1, -1, -1):
                need[i] = need[i + 1] + self.bytes(t[i])
                for n in lengths:
                    if i + n > len(t):
                        break
                    if need[i + n] + 1 < need[i] and t[i:i + n] in self.pairs:
                        need[i], step[i] = need[i + n] + 1, n
            out, i = [], 0
            while i < len(t):
                out.append(t[i:i + step[i]])
                i += step[i]
            self.split[t] = out

    def fill(self):
        """new codes for what is most frequent, while there is room"""
        there, count, where, one = {}, Counter(), defaultdict(set), self.own | self.pairs.keys()

        def look(t):
            found, last, split = Counter(), None, self.split[t]
            for pair in zip(split, split[1:]):
                last = None if pair == last else pair  # three times the same is only one pair
                if last and pair[0] in one and pair[1] in one:
                    found[pair] += self.weight[t]
            for c in split:
                if c not in one:
                    found[c, ""] += self.weight[t]
            for pair in found:
                where[pair].add(t)
            there[t] = found
            count.update(found)

        for t in self.words:
            look(t)
        room = self.most - self.room()
        left = 255 - len(self.own) - len(self.pages) - len(self.pairs)
        while room > 1 and left and count:
            pair = max(count, key=lambda p: (count[p], p))
            if count[pair] < 1:
                break
            new, deep = "".join(pair), 1 + max(self.deep.get(x, 0) for x in pair)
            if deep > self.DEEP:
                del count[pair]
                continue
            if pair == (new, "") and ord(new) >> 7 in (0, self.near):
                self.own.add(new)
                room += 1
            else:
                self.pairs[new], self.deep[new] = pair, deep * (pair[1] > "")
            one.add(new)
            room, left = room - 2, left - 1
            for t in where.pop(pair):
                if pair in there[t]:
                    count.subtract(there[t])
                    split, i = self.split[t], 0
                    while i < len(split) - 1:
                        if (split[i], split[i + 1]) == pair:
                            split[i:i + 2] = [new]
                        i += 1
                    look(t)

    def thin(self, n):
        """without those n codes that are of the least use"""
        use, needed = Counter(), Counter(x for pair in self.pairs.values() for x in {*pair} - {""})
        for t, split in self.split.items():
            for x in split:
                use[x] += self.weight[t]
        for x, pair in self.pairs.items():
            needed[x] -= pair[1] == ""
        gone = set()
        for _ in range(n):
            x = min((x for x in self.pairs if not needed[x]), key=lambda x: (use[x], x))
            for y in {*self.pairs[x]} - {"", x}:
                needed[y] -= 1
            for y in self.pairs.pop(x):
                use[y] += use[x]
            gone.add(x)
        least = min(use[x] for x in self.pairs if not needed[x])
        spare = {x for x in sorted(self.own, key=lambda x: (use[x], x)) if not needed[x] and 2 * use[x] < least}
        self.own -= spare  # two of them have the room of a pair
        self.shortest([t for t in self.words if not (gone | spare).isdisjoint(self.split[t])])

    def letter(self, c):
        """the code of its page, and its byte there"""
        page, there = divmod(ord(c) - 1, 255)
        return [self.of[page], there + 1]

    def codes(self, t):
        return bytes(c for x in self.split[t] for c in ([self.of[x]] if x in self.of else self.letter(x)))

    def head(self):
        """see lang.c: which letters are near; how many codes are letters, and up to which one there is one byte for each: the letter, or its page. Behind
        them two for each pair"""
        letters = [ord(c) if c < "\x80" else 128 | ord(c) & 127 for c in sorted(self.own)]
        pairs = [x for a, b in self.pairs.values() for x in ([self.of[a], self.of[b]] if b else self.letter(a))]
        return bytes([self.near - 1, len(letters), len(letters) + len(self.pages), *letters, *self.pages, *pairs])


def spelled(blocks, apart, room):
    """more codes make the texts shorter: as many as is best for both"""
    best = None
    for most in 448, 480, 512, 416, 384:
        one = Spelling(blocks, apart, room, most)
        best = min(best or one, one, key=lambda s: s.need)
        if best.need <= room:
            break
    return best


def table(translations, spelling, key, bits, number_of):
    """the texts of a block, see lang.c"""
    parts = [[] for _ in range(1 << bits)]
    for t, v in translations.items():
        h = number_of[t] * key & 0xFFFFFFFF
        parts[h >> 32 - bits].append(bytes([h >> 24 - bits & 255, *spelling.codes(v), 0]))
    at = [6 + 2 * len(parts) + 2]
    for p in parts:
        at.append(at[-1] + sum(map(len, p)))
    return struct.pack(f"<IH{len(at)}H", key, 32 - bits, *at) + b"".join(b"".join(sorted(p)) for p in parts)


def make(texts):
    """The file, and how much memory each language needs: [(code, for the system with its codes and the menus or the largest program, and the sentences of help.c)]"""
    room = [constant(f"{what}_ROOM") for what in ("TEXTS", "HELP")]
    order = [-1, texts.menus, *range(texts.menus)]  # the parts of a language as they follow each other: first the system's with the codes, last the sentences of help.c (lang.c)
    known = {code: {p: c.block(texts, p) for p in range(-1, texts.count)} for code, c in catalogues().items()}
    known = {code: parts for code, parts in known.items() if any(parts.values())}
    keys, blocks, sizes, there = Keys(texts, known.values()), {}, [], ["en", *known]
    besides = lambda p: 8 + (2 << keys.of[p][1]) + 6 * (p < 0)  # see table(); the first one says where it begins, behind the codes, and ends at a multiple of 4
    words = [{p: ([*w.values()], besides(p)) for p, w in parts.items()} for parts in known.values()]
    with ProcessPoolExecutor(min(6, len(os.sched_getaffinity(0)))) as pool:
        spellings = dict(zip(known, pool.map(spelled, words, repeat(texts.program[HELP]), repeat(room[0]))))
    for n, code in enumerate(CODES[1:], 1):
        if parts := known.get(code):
            spelling = spellings[code]
            blocks.update(((n, p), table(words, spelling, *keys.of[p], keys.number)) for p, words in parts.items())
            head = spelling.head() + bytes(len(spelling.head()) % 2)
            blocks[n, -1] = struct.pack("<H", 2 + len(head)) + head + blocks[n, -1]
            blocks[n, -1] += bytes(-len(blocks[n, -1]) % 4)  # the others follow it in memory
        need = [len(blocks.get((n, p), b"")) for p in order]
        sizes.append((code, need[0] + max(need[1:-1]), need[-1]))
    names = bytes([len(there)]) + b"".join(bytes([CODES.index(c)]) + name.encode() + b"\0" for c, (name, _) in NAMES.items() if c in there)
    if len(names) > constant("NAMES_ROOM"):
        sys.exit(f"the names of the languages need {len(names)} bytes, more than NAMES_ROOM (lang.h)")
    blocks[0, -1] = names  # in the place of English
    listed, data, at = [], b"", (8 * len(order) * len(CODES) + 15) // 16
    for n in range(len(CODES)):
        for p in order:
            b = blocks.get((n, p), b"")
            listed.append(struct.pack("<HHI", at + len(data) // 16 if b else 0, len(b), number(b)))
            data += b + bytes(-len(b) % 16)
    if at + len(data) // 16 > 0xFFFF:
        sys.exit("the file is too long for its list")
    return b"".join(listed).ljust(at * 16, b"\0") + data, sizes, room


# ---------- checks ----------

def script(c):
    name = unicodedata.name(c, "")
    return next((s for s in ("LATIN", "CYRILLIC", "GREEK") if name.startswith(s)), "") if c.isalpha() else ""


def small_image(files):
    """a firmware image with nothing but these {name: bytes}, for the simulator"""
    head, data = bytearray(16 * 512), b""
    for i, (name, b) in enumerate(files.items()):
        head[512 + 32 * i:544 + 32 * i] = struct.pack("<11s5xII4xI", name.encode(), 16 + len(data) // 512, len(b), 0)
        data += b + bytes(-len(b) % 512)
    return bytes(head) + data + bytes(1024)


def measured(texts):
    """[(width in the body font, in the bold one, whether all its letters can be shown)], by the player's own code; None if it is not there"""
    tool = ROOT / "sim/letters"
    if subprocess.run(["make", "-s", "-C", ROOT / "sim", "letters"], capture_output=True).returncode:
        return None
    with tempfile.NamedTemporaryFile() as f:
        f.write(small_image({"NOCLETTRART": (ROOT / "os/art/letters.art").read_bytes()}))
        f.flush()
        ask = "".join(f"{bold} -9999 9999 {t.encode().hex()}\n" for t in texts for bold in (0, 1))
        out = subprocess.run([tool], input=ask, capture_output=True, text=True, check=True, env={"SYSTEM": f.name}).stdout.splitlines()
    ours = lambda line, t: not any(p.split(":")[2] == "fffd" for p in line.split()[1:-1]) or any(0x3000 <= ord(c) < 0xfb00 for c in t)
    return [(int(a.split()[0]), int(b.split()[0]), ours(a, t)) for t, a, b in zip(texts, out[::2], out[1::2])]


def pieces(v):
    """what may stand in a line of its own, as in lines() of fileui.h and in ui_lines(): ui_ends()"""
    own = lambda c: 0x3000 <= ord(c) and not 0xE000 <= ord(c) <= 0xFFFF  # a letter between which and any other a line may end
    ends = lambda a, b: a in " -_/" or b in "เแโใไ" or not (0x3000 <= ord(b) < 0x3040 or 0xE000 <= ord(b) <= 0xFFFF) and (own(a) or own(b))
    out = [v[:1]]
    for a, b in zip(v, v[1:]):
        out += [b] if ends(a, b) else [out.pop() + b]
    return out


LINE = 120  # of a sentence in the body font, wherever it stands


def too_many_lines(v, room, wide):
    """for a sentence with this place, all its lines together: whether it takes more of them, or one of its pieces has no room in any. wide: {piece
    without a space at its end: width}"""
    n = -(-room // LINE)
    put_in = (n * LINE - room) / max(1, v.count("_"))
    x, over = 0, False
    for p in pieces(v):
        w = wide[p.rstrip()] + put_in * p.count("_")
        if w > LINE:
            return True
        if x and x + w > LINE or over:
            n, x = n - 1, 0
        x += w + (wide["a a"] - 2 * wide["a"]) * p.endswith(" ")
        over = not put_in and p.endswith((". ", "? ", "; "))  # with ui_lines() each sentence begins a new one, and it does not say how wide a number is
    return n < 1


def faults(texts, c, rooms):
    """(text, what is wrong with its translation)"""
    most, put, seen = constant("TEXT_MOST"), constant("TR_ROOM"), []
    for (section, text), v in c.of.items():
        if section == GONE or not v or text not in texts.of:
            continue
        seen.append((section, text, v))
        if text.count("_") != v.count("_"):
            yield text, f"\"{v}\" needs {text.count('_')} _"
        if text.count("#") != v.count("#"):
            yield text, f"\"{v}\" needs {text.count('#')} #"
        if v != unicodedata.normalize("NFC", v) or "  " not in text and v != " ".join(v.split()) or any(unicodedata.category(x) in ("Cc", "Cf") and x != "\u200c" for x in v):
            yield text, f"\"{v}\" has a space or a sign too many"
        if sign := next((x for x in v if ord(x) > 0xFF00), ""):  # the number of its page is more than a byte: head()
            yield text, f"\"{v}\" has a sign that cannot be packed: {sign}"
        if len(v.encode()) > LESS.get(text, 39 if re.fullmatch(ORDER, text) else put - 25 if "_" in text and len(text) <= LONG else most - 1):
            yield text, f"\"{v}\" is too long"
        for word in re.findall(r"\w+", v):
            if len({script(x) for x in word} - {""}) > 1:
                yield text, f"\"{word}\" mixes letters that only look alike"
        if text in MONTHS + DAYS and "|" not in v and not v[:3].isascii():  # put_word() of names.h takes its first three bytes
            yield text, f"\"{v}\" needs its short form, too: \"{v}|{v}\", if it has none"
        if re.fullmatch(ORDER, text) and (set(re.findall("[A-Z]", v)) - set("WLDMSNY") or any(bool(set(x) & set(text)) != bool(set(x) & set(v)) for x in ("D", "WL"))):
            yield text, f"\"{v}\" is no order for a date"
    for (section, text, v), (body, bold, shown) in zip(seen, measured([v for _, _, v in seen]) or []):
        for wide, room in zip((body, bold), map(int, rooms.get(text, "0 0").split())):
            if room and wide > WIDER.get((section, text), room) and "|" not in v and room <= 200:
                yield text, f"\"{v}\" is {wide - room} pixels wider than its place"
        if not shown:
            yield text, f"\"{v}\" has a letter that cannot be shown"
    # a program that takes its word from another one, where there is more room
    taken = [(t, s, v) for t in sorted({t for _, t in WIDER}) for s in texts.said if t in texts.said[s] and (s, t) not in WIDER and not c.of.get((s, t))
             for v in [next((c.of[x, t] for x in texts.of.get(t, ()) if c.of.get((x, t))), "")] if v and "|" not in v]
    for (t, s, v), (wide, *_) in zip(taken, measured([v for *_, v in taken]) or []):
        if wide > (room := int(rooms.get(t, "0").split()[0])) > 0:
            yield t, f"\"{v}\" is {wide - room} pixels wider than its place in {s}: it needs a line of its own in [{s}.c]"
    long = [(t, v, room) for _, t, v in seen if (room := int(rooms.get(t, "0").split()[0])) > 200]
    parts = sorted({p.rstrip() for _, v, _ in long for p in pieces(v)} | {"a", "a a"})
    wide = dict(zip(parts, (w[0] for w in measured(parts) or [])))
    for text, v, room in long if wide else []:
        if too_many_lines(v, room, wide):
            yield text, f"\"{v}\" needs another line"
    pairs = [(*k.replace("Equalizer", "EQ").split(" + "), int(v.split()[0])) for k, v in rooms.items() if " + " in k]  # that one is shorter when it has to be
    where = lambda t: texts.of.get(t, [])  # nowhere: there is nothing to translate in it
    now = lambda t, s: c.of.get((s, t)) or next((c.of[x, t] for x in where(t) if c.of.get((x, t))), t)
    program = lambda a, b: next((s for s in where(a) if s in where(b)), None) or next((s for s in where(a) + where(b) + [s for s, t in c.of if t in (a, b) and c.of[s, t]] if texts.part(s) >= 0), "")
    pairs = [(a, now(a, s), b, now(b, s), room) for a, b, room in pairs if where(a) or where(b) for s in [program(a, b)]]
    wide = [w[0] for w in measured([x for _, a, _, b, _ in pairs for x in (a, b)]) or []]
    for (t, a, u, b, room), one, other in zip(pairs, wide[::2], wide[1::2]):
        if one + other > room:
            yield t, f"\"{a}\" and \"{b}\" ({u}) are {one + other - room} pixels too wide together"


def too_large(sizes, room):
    return [f"{code}: its texts need {n} bytes for {what}, and there is room for {there} (lang.h)" for code, *need in sizes
            for n, there, what in zip(need, room, ("the system with the menus or one program", "the sentences of help.c")) if n > there]


def problems(texts):
    """all that must not be before a release: for tools/check.sh and sim/lang_test.py"""
    there, rooms = catalogues(), rooms_of()
    if bad := unlisted(texts, there):
        return bad + [ASK]
    if not measured(["a"]):
        return ["sim/letters, which measures the texts, cannot be built"]
    for code, c in there.items():
        bad += [plain(f"{code}: {t}: {what}") for t, what in faults(texts, c, rooms)] + [plain(f"{code}: {t}: no translation") for t in c.missing(texts)]
    return bad + too_large(*make(texts)[1:])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--make", type=Path, metavar="FILE")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--tidy", action="store_true")
    ap.add_argument("--rename", type=Path, metavar="FILE")
    a = ap.parse_args()
    if a.rename:
        rename(a.rename)
    texts = Texts()
    if a.check:
        bad = problems(texts)
        print("\n".join(bad) or f"ok   {len(texts.of)} texts in {len(catalogues()) + 1} languages")
        sys.exit(bool(bad))
    if a.make:
        if lost := unlisted(texts, catalogues()):
            sys.exit("\n".join([*lost, ASK]))
        a.make.parent.mkdir(exist_ok=True)
        a.make.write_bytes(make(texts)[0])
        return
    bad, notes, rooms = 0, table_of(LANG / "en.txt"), rooms_of()
    for text in notes:
        if text not in texts.of:
            print(f"en: nothing says \"{text}\" any more")
    for code, c in catalogues().items():
        if a.missing:
            for t in c.missing(texts):
                print(f"{code}: {plain(t)}")
            continue
        c.write(texts, a.tidy, notes)
        c = Catalogue(code)
        for text, what in faults(texts, c, rooms):
            bad += 1
            print(plain(f"{code}: {text}: {what}"))
        if missing := c.missing(texts):
            print(f"{code}: {len(missing)} of {len(texts.all())} texts have no translation yet and appear in English (mklang.py --missing)")
    if a.missing:
        return
    data, sizes, room = make(texts)
    out = ROOT / "os/parts/lang.bin"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(data)
    for what in too_large(sizes, room):
        bad += 1
        print(what)
    most = [max(sizes, key=lambda s: s[i]) for i in (1, 2)]
    print(f"{len(texts.of)} texts in {sum(1 for s in sizes if s[1]) + 1} languages, {len(data)} bytes; in memory at most "
          + ", ".join(f"{s[i]} of {room[i - 1]} for {what} ({s[0]})" for i, (s, what) in enumerate(zip(most, ("the texts", "the sentences")), 1)))
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
