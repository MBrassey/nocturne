#!/usr/bin/env python3
"""Names and texts in every script: which letters are drawn where (letters.c), and what the screens of the simulator show.
text_test.py [part of a check's name]...

The letters that are not Nocturne's own come from a font file made here, whose letters say which they are, so that they can be read
back from the pictures. SEED=N: other random texts, JOBS=N simulators at a time, PICTURES=folder: keeps pictures of the screens,
drawn with the original system's font if ORIGINAL=its firmware image is there."""
import ctypes
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ourletters
from ourletters import MARKS, MORE
from rows import ROW

HERE = Path(__file__).resolve().parent
SIM, OS = HERE / "sim", HERE.parent / "os"
T = tempfile.TemporaryDirectory()
D = Path(T.name)
SEED = int(os.environ.get("SEED", 1))
GATE = threading.Semaphore(int(os.environ.get("JOBS", 4)))  # so many simulators at a time
MAKING = threading.Lock()
ENV = {**{k: v for k, v in os.environ.items() if k != "SYSTEM"}, "ASAN_OPTIONS": "detect_leaks=0"}
BAD = 0xfffd
# our own pictures that are no ASCII letters, as they are numbered in mkassets.py; from 0xf800 on those that only the typeface for Books has
OWN = {**{0x7f + i: c for i, c in enumerate(MORE)}, **{0x90 + i: c for i, c in enumerate(MARKS)}, **{0xf800 + i: chr(c) for i, c in enumerate(ourletters.book(0)[0].codes)}}


# ---------- the font file ----------

def spots(c):
    """16 bits, and the same turned over: so none can fade away unnoticed"""
    return c | (c ^ 0xffff) << 16


def square(c):
    return 0x3041 <= c < 0xd7a4


def record(c):
    """A line of 11 pixels, and beside it three columns with those of its number"""
    rows = [0] * 16
    for i in range(33):
        rows[2 + i // 3] |= 1 << 15 | (spots(c) >> i & 1) << 13 - i % 3 * 2
    if 0x3041 <= c < 0x3100:  # the Japanese ones have an empty column at the left: they stand closer together (glyphs.c)
        rows = [r >> 1 for r in rows]
    return (b"".join(struct.pack(">H", r) for r in rows) if square(c) else bytes(r >> 8 for r in rows).ljust(32, b"\0")) + bytes([14 if square(c) else 8])


FONT = b"".join(map(record, range(0x10000)))


def image(name=b"UNICODE FON", at=40, size=len(FONT), slot=239, body=FONT):
    """a firmware image: the list of its files in the sectors 1 to 15, and the font from sector `at` on"""
    b = bytearray(at * 512) + body + bytes(512)
    for i in range(240):
        b[512 + i * 32:544 + i * 32] = struct.pack("<11s5xII8x", *((name, at, size) if i == slot else (b"FILE%04dBIN" % i, 16 + i, 512)))
    return bytes(b)


(D / "font.img").write_bytes(image())
(D / "ours.img").write_bytes(image(b"NOCLETTRART", size=len(ourletters.ART), body=ourletters.ART))


def read(pic):
    """the letters of the font file in a picture: {row: [(x, letter)]}"""
    found = {}
    for y in range(-2, 148):
        x = 0
        while x < 121:
            ink = pic[y + 3][x]
            if all(pic[y + 2 + i][x] == ink != pic[y + 2 + i][x + 1] for i in range(11)):
                n = sum((pic[y + 2 + i // 3][x + 2 + i % 3 * 2] == ink) << i for i in range(33))
                if n == spots(n & 0xffff):
                    found.setdefault(y, []).append((x, chr(n & 0xffff)))
                    x += 6  # its soft edge looks like another one
            x += 1
    return found


def lines(pic, tiles=False):
    """the same as texts, from the top down; of two tiles side by side each on its own"""
    out = []
    for _, r in sorted(read(pic).items()):
        out += ["".join(c for x, c in r if x < 64), "".join(c for x, c in r if x >= 64)] if tiles else ["".join(c for _, c in r)]
    return [r for r in out if r]


# ---------- letters.c ----------

def ask(kind, texts, left=-9999, right=9999, image=D / "font.img", **env):
    kinds = kind if type(kind) is list else [kind] * len(texts)
    p = subprocess.run([HERE / "letters"], input="".join(f"{k} {left} {right} {(t if type(t) is bytes else t.encode()).hex()}\n" for k, t in zip(kinds, texts)),
                       capture_output=True, text=True, env={**ENV, **({"SYSTEM": str(image)} if image else {}), **env})
    assert not p.returncode, p.stderr[-3000:]
    out = p.stdout.split("\n")[:-1]
    assert len(out) == len(texts), (len(out), len(texts))
    return out


class Drawn:
    """What is drawn for one text: cells = [x, width, picture, marks over it], from left to right; where the marks are; and of letters from
    letters.art where the pictures begin and end, and how much lower than usual they stand, in the order they are drawn"""
    def __init__(self, line):
        width, *all_, end = line.split()
        self.width, self.end, self.cells, self.at, self.ink = int(width), int(end), [], [], []
        for part in all_:
            x, w, c, up, *ink = part.split(":")
            self.ink += [tuple(map(int, ink))] if ink else []
            c = OWN.get(int(c, 16), chr(int(c, 16)))
            if int(w):
                self.cells.append([int(x), int(w), c, []])
            else:
                self.at.append((int(x) - self.cells[-1][0], int(up)))
                self.cells[-1][3].append(c.replace("\u0327", "\u0326"))  # Latvian: a cedilla that is written as a comma
        self.cells.sort(key=lambda c: c[0])

    def text(self):
        return "".join(c + "".join(m) for _, _, c, m in self.cells)

    def is_whole(self):
        """every place from the beginning to the end is taken by one letter"""
        at = 0
        for x, w, _, _ in self.cells:
            if x != at:
                return False
            at += w
        return at == self.width == self.end


def drawn(texts, bold=0, **kw):
    return [Drawn(x) for x in ask(bold, texts, **kw)]


# ---------- what is to be expected, from Python's knowledge of Unicode ----------

# the forms of the Arabic letters: {letter: [alone, at the end, at the beginning, in the middle]}
FORMS = {}
for code in [*range(0xfb50, 0xfc00), *range(0xfe80, 0xfefd)]:
    how, *of = unicodedata.decomposition(chr(code)).split() or [""]
    if how in ("<isolated>", "<final>", "<initial>", "<medial>"):
        FORMS.setdefault("".join(chr(int(x, 16)) for x in of), [None] * 4)[["<isolated>", "<final>", "<initial>", "<medial>"].index(how)] = chr(code)
LETTERS = "ابتثجحخدذرزسشصضطظعغفقكلمنهويىةءآأؤإئپچژکگیٹڈڑںہھے"


def joined(text):
    """an Arabic word with the looks of its letters"""
    units = re.findall("ل[آأإا]|.", "".join(c for c in text if unicodedata.category(c) != "Mn"))
    out = ""
    for i, c in enumerate(units):
        before, after = units[i - 1] if i else "", units[i + 1] if i + 1 < len(units) else ""
        ties = lambda a, b: a == "ـ" and (b == "ـ" or b in FORMS and FORMS[b][1]) or a in FORMS and FORMS[a][2] and TWO.get(a, 1) and (b == "ـ" or b in FORMS and FORMS[b][1])
        out += c if c not in FORMS else FORMS[c][bool(ties(before, c)) + 2 * bool(ties(c, after))]
    return out.replace("\u200c", "")


TWO = {"ى": 0, "ں": 0}  # they could be joined to the next one, but stand only at the end of words


def spelled(text):
    """Latin, Greek and Cyrillic: letters and those marks that we have"""
    out = []
    for c in unicodedata.normalize("NFD", text):
        if c in MARKS and out:
            if c == "\u030c" and out[-1] in ("d", "l", "t", "L"):
                c = "'"
            elif c < "\u030f" and out[-1] in "iі":
                out[-1] = "ı" if out[-1] == "i" else "ι"
        if c in MARKS or not unicodedata.combining(c):
            out.append(c.replace("\u0327", "\u0326"))
    return "".join(out)


def fits(got, text):
    """whether each letter was put together from its parts or, as rare ones are, came from the font file as a whole; how many were"""
    n = 0
    for c in unicodedata.normalize("NFC", text):
        for s in spelled(c), c, unicodedata.normalize("NFKD", c):  # the last one is for Thai
            if s and got.startswith(s):
                got = got[len(s):]
                n += len(s) > 1
                break
        else:
            return 0
    return not got and n + 1


# ---------- checks of the letters ----------

LANGUAGES = {
    "Czech": "Příliš žluťoučký kůň úpěl ďábelské ódy", "Polish": "Zażółć gęślą jaźń ŁÓDŹ", "Hungarian": "Árvíztűrő tükörfúrógép ŐŰ",
    "Romanian": "Știință și țară Ăsta", "Turkish": "Işık İstanbul ağaç şöför", "Icelandic": "Þórður Ægir Ólafsdóttir ð", "Latvian": "Ķirsis ļoti ģitāra ņem ĒŪ",
    "Vietnamese": "Đường về nhà của những người Ữ ẵ ặ ỗ ợ", "French": "Où ça, l'œuvre à Noël ÇÉÈÊ", "German": "Größe Übermut Äpfel ß", "Maltese": "Ħ ċ ġ ż",
    "Russian": "Звезда по имени Солнце ёЁйЙ", "Ukrainian": "Їжак і ґанок є Ґ ї", "Belarusian": "Ў краіне ў", "Serbian": "Ђорђе Ћирић Љиљана Џ", "Macedonian": "Ќерка Ѓорѓи ќ ѓ",
    "Bulgarian": "Къде си ѝ", "Kazakh": "Әлем қазақ ңғүұһі", "Greek": "Ελευθερία Αρβανιτάκη ΰ ΐ ϊ Ώ Ή", "Japanese": "ガラスの部屋 ぱぴぷ パ 夜に駆ける", "Korean": "방탄소년단 봄날",
    "Chinese": "周杰倫 七里香 不能说的秘密", "Thai": "ความรักทำให้คนตาบอด",
}


def check_languages():
    """Accents that are part of a letter, and those that stand behind it as in names from a Mac, give the same picture"""
    for bold in 0, 1:
        a, b = (drawn([unicodedata.normalize(form, t) for t in LANGUAGES.values()], bold) for form in ("NFC", "NFD"))
        for (name, t), x, y in zip(LANGUAGES.items(), a, b):
            assert x.is_whole() and y.is_whole() and fits(x.text(), t) and fits(y.text(), t), (name, x.text(), y.text())
            assert x.text() == y.text() or name in ("Latvian", "Greek"), (name, x.text(), y.text())  # ģ and ΰ
    return f"{len(LANGUAGES)} languages"


def check_accents():
    """Every letter with accents there is"""
    every = [chr(c) for c in [*range(0xc0, 0x250), *range(0x1e00, 0x1f00), *range(0x386, 0x3cf), *range(0x400, 0x500)] if unicodedata.category(chr(c))[0] == "L"]
    for bold in 0, 1:
        n = 0
        for c, one, two in zip(every, drawn(every, bold), drawn([unicodedata.normalize("NFD", c) for c in every], bold)):
            assert one.is_whole() and two.is_whole() and fits(one.text(), c) and two.text() == spelled(c), (c, one.text(), two.text())
            n += fits(one.text(), c) - 1
        assert n > 250, n
        up, middle = 2 + bold, [(w - 1) // 2 for w in (x.cells[0][1] for x in drawn("aAơ", bold))]
        want = {"á": [(0, 0)], "ấ": [(0, 0), (0, up)], "Á": [(0, up)], "Ấ": [(0, up), (4, up)], "ậ": [(0, 0), (0, 0)], "Ậ": [(0, 0), (0, up)]}  # to the right of the middle, up
        for x, (c, marks) in zip(drawn(want, bold), want.items()):
            assert sorted(x.at) == sorted((middle[c.isupper()] + a, b) for a, b in marks), (c, bold, x.at, middle)
        for x in drawn([t for name, t in LANGUAGES.items() if t < "Ā" or name in ("Polish", "Romanian", "Icelandic", "Vietnamese")] + [MORE], bold, image=None):
            assert "\ufffd" not in x.text(), ("needs the font file", x.text())
    return f"{len(every)} letters, {n} of them put together"


# How far it is from each of our letters in the system to the next one, one digit each: ASCII, MORE, the marks and the signs. Texts are measured with these
ADVANCES = ("33587a93447734357777777777337775b888976994386b997987797b777454754776774783373b877756586a7665757bb97bb6398779783a0000000000000000037777767a4670a65744488334569aa5",
            "447a9eb4558945469999999999449997daaab88bb65a8ecc9ca89baea995659659989969a4494fa999787a9d9976869eec9ff85ba99b9b4d00000000000000000")
EVEN = "!'*+-.08:=AHIMOTUVWXY_ilovwx|ıΑΔΗΘΙΛΜΞΟΠΤΥΦΧΨΩοφωАЖМНОПТФХШжмноптфхш\u0302\u0304\u0306\u0307\u0308\u030a\u030c\u0323"  # the same from both sides
UPRIGHT = "01FHILPTUYbdfhijklmnopqrtuþıłΓΗΙΠΡΤΥβηιμοπρτυГНПРТЦЧШЩЫЬгнопртцчшщבגדהוחטךםןנףרת"  # all that some rows of them cross goes straight up
AS_BEFORE = 3582  # bytes that the pictures of the letters in the system took before their strokes lay on whole pixels


def check_strokes():
    """Our own letters: each upright stroke is one full pixel wide, or two, with at most one soft one beside it, and what should look the same from both sides does"""
    for bold in 0, 1:
        system, full = ourletters.in_system(bold), [15] * (1 + bold)
        ours = {**ourletters.in_file(bold), **system}
        assert "".join(f"{g.advance:x}" for g in system.values()) == ADVANCES[bold], f"another width: {[c for c, n in zip(system, ADVANCES[bold]) if system[c].advance != int(n, 16)]}"
        for c in EVEN:
            assert all(row == row[::-1] for row in ours[c].rows), (bold, ourletters.name(c), ours[c].rows)
        for c in UPRIGHT:
            clean = [all(run in (full, [*full, 3], [3, *full]) for run in map(list, re.findall(b"[^\0]+", bytes(row)))) for row in ours[c].rows]
            assert "111" in "".join(str(int(x)) for x in clean), (bold, ourletters.name(c), ours[c].rows)
        one = ours["1"]
        assert one.rows[-1][one.advance // 2 - one.x] == 15, (bold, "1 is not in the middle of its place", one)
        last = ourletters.BASE[bold]
        assert all(ours[c].y == 3 and ours[c].y + len(ours[c].rows) == last for c in "ABCDEFGHIKLMNOPRSTUVWXYZ0123456789"), "capital letters and figures stand on one line"
        reach = [(g.y, g.y + len(g.rows)) for g in ours.values() if g.rows and g.rows[0]]
        assert min(reach)[0] >= -1 and max(y for _, y in reach) <= last + 4, "a letter reaches out of its line"
    places = [int(x) for x in re.findall(r"const struct icon \w+ HI = \{(\d+),", ourletters.SOURCE)]  # in half bytes; the letters come first
    assert min(places) <= 2 * AS_BEFORE, f"the letters take {min(places) // 2} bytes, before it were {AS_BEFORE}"
    return f"{len(EVEN)} the same from both sides, {len(UPRIGHT)} with upright strokes; they take {min(places) // 2} bytes"


def check_joints():
    """Arabic letters that are joined have no gap between them, whichever they are: in our own file of letters"""
    first, last = ([c for c in LETTERS if c in FORMS and FORMS[c][at] and TWO.get(c, 1)] for at in (2, 1))
    pairs = [a + b for a in first for b in [*last, "ى"] if a != "ل" or b not in "آأإا"]
    for bold in 0, 1:
        for t, x in zip(pairs, drawn(pairs, bold, image=D / "ours.img")):
            (right, *_), (_, end, _) = x.ink
            edge = x.cells[1][0]  # between the two
            assert end >= edge >= right, (bold, t, f"the left one ends at {end} and the right one begins at {right}, where both should reach {edge}")
    return f"{len(pairs)} pairs"


# In the typeface for Books: the same from both sides; with an upright stroke; what ends at the line, and what begins where capital letters do; what of it a book
# needs beside our languages; and what a chapter can begin with in every size
BOOK_EVEN = "!*+-.0:=HIOT^_o|ΗΘΙΞΟΠΤΦΨΩθοІЏЖНОПТФШжноптфшџ\u0302\u0304\u0306\u0307\u0308\u030a\u030c–—†‡•×÷°·"
BOOK_UPRIGHT = "1BDEFHIKLPRTbdfhijklmnpqrtuþłıΓΗΙΚΠΡικнптшБВГЕИКНПРТ"
BOOK_STANDS, BOOK_TALL = "ABDEFHIKLMNPRTXYZfhiklmnrxz1247ΑΒΓΔΕΖΗΙΚΛΜΝБИКНПгжикнпт", "BDEFHIKLMNPRTUVWXYZΒΓΕΖΗΙΚΜΝΠΡΤБВГЕИКМНПРТХ"
BOOK_SIGNS = "“”‘’„‚‹›«»–—―−…†‡•×÷¡¿§©®°£€½¼¾¹²³·™′″№"
BOOK_LARGE = "ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜÉ" "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩΆΈΉΊΌΎΏ" "АБВГДЕЖЗИКЛМНОПРСТУФХЧШЭЮЯІЇЄ"


def look_at_book(which, t):
    """What is the same from both sides is so in the picture, upright strokes are clear, all figures have one width, and nothing hangs into another line"""
    small = t.base - 5  # rows of a small letter
    tell = {c: (which, ourletters.name(c), one) for c, one in t.letters.items()}
    for c in BOOK_EVEN:
        columns = [column for column in zip(*t.letters[c].rows) if any(column)]  # the narrowest pictures have empty ones beside the letter
        assert columns == columns[::-1], tell[c]
    for c in BOOK_UPRIGHT:
        assert max(sum(v >= 12 for v in column) for column in zip(*t.letters[c].rows)) >= small - 2, tell[c]
    assert len({t.letters[c].advance for c in "0123456789"}) == 1, which
    for c, one in t.letters.items():
        assert not any(map(any, one.rows)) or t.base - small - 5 - t.plus // 3 <= one.y and one.y + len(one.rows) <= t.line + 1, tell[c]
    for letters, end, row in (BOOK_STANDS, max, t.base - 1), (BOOK_TALL, min, t.base - small - t.height + 14):
        for c in letters:
            assert end(y for y, shades in enumerate(t.letters[c].rows, t.letters[c].y) if max(shades) > 7) == row, tell[c]


def check_books():
    """All letters of our languages are in the nine fonts of the typeface for Books, those of other scripts stand on the same line, and large ones are two lines high"""
    written = [path.read_text() for path in (HERE.parent / "lang").glob("*.txt")] + [t for name, t in LANGUAGES.items() if name not in ("Latvian", "Maltese", "Kazakh")]
    need = sorted({c for c in unicodedata.normalize("NFC", "".join(written)) if " " < c < "\u0530" or "\u1e00" <= c < "\u1f00"} | set(BOOK_SIGNS))
    for size in range(3):
        fonts, large = ourletters.book(size), ourletters.large_ones(size)
        for face, t in enumerate(fonts):
            which = f"size {size}, font {face}"
            *all_, hebrew = drawn([*need, "ש"], 3 + 3 * size + face, image=D / "ours.img")
            for c, x in zip(need, all_):
                assert x.is_whole() and len(x.cells) == 1 and {x.cells[0][2], *x.cells[0][3]} <= t.letters.keys(), (which, ourletters.name(c), x.cells)
            assert hebrew.ink[0][2] == t.base - ourletters.BASE[t.bold], (which, hebrew.ink)
            look_at_book(which, t)
        high = fonts[0].line + fonts[0].height - 14 + fonts[0].base - 5
        assert set(BOOK_LARGE) <= set(large) and all(-large[c].y == high for c in BOOK_TALL), (size, {c: one.y for c, one in large.items()})
    sizes = [(OS / f"art/book{size}.art").stat().st_size for size in range(3)]
    return f"{len(need)} letters and signs in 9 fonts; in memory are {', '.join(map(str, sizes))} bytes"


def words(r, letters, most=6):
    return "".join(r.choice(letters) for _ in range(r.randint(1, most)))


def check_arabic():
    """The letters of a word are joined; also over the points, and not where a sign forbids it"""
    r = random.Random(SEED)
    t = [words(r, LETTERS + "لل" + "ـ\u064e\u0651\u200c" * (i % 3), 9) for i in range(4000)]
    for w, x in zip(t, drawn(t)):
        assert x.is_whole() and x.text()[::-1] == joined(w), (w, [hex(ord(c)) for c in x.text()[::-1]], [hex(ord(c)) for c in joined(w)])
    return f"{len(t)} words"


def left(text):
    """as it is drawn when it goes to the left"""
    return joined(text)[::-1]


WAYS = [  # a text, and what is to be seen from left to right
    ("שלום עולם", [left("שלום עולם")]),
    ("ירושלים של זהב (Live) 1967", ["1967 (Live) ", left("ירושלים של זהב")]),
    ("עברי לידר - 03 - זכיתי לאהוב", [left(" - זכיתי לאהוב"), "03", left("עברי לידר - ")]),
    ("פרק 12.5", ["12.5 ", left("פרק")]),
    ("(שלום)", ["(", left("שלום"), ")"]),
    ("שיר [Remix עברית] סוף", [left(" סוף"), "[", left(" עברית"), "Remix] ", left("שיר")]),
    ("فيروز - سألوني الناس", [left("فيروز - سألوني الناس")]),
    ("أم كلثوم - ١٩٦٥ إنت عمري", [left(" إنت عمري"), "١٩٦٥", left("أم كلثوم - ")]),
    ("Fairuz - سألوني الناس (1973)", ["Fairuz - (1973) ", left("سألوني الناس")]),
    ("Idan Raichel (עידן רייכל) - Live", ["Idan Raichel (", left("עידן רייכל"), ") - Live"]),
    ("01 אבא", [left(" אבא"), "01"]),
    ("Track 7", ["Track 7"]),
    ("می\u200cخواهم", [left("می\u200cخواهم")]),
    ("لا إله", [left("لا إله")]),
    ("周杰倫 (Live)", ["周杰倫 (Live)"]),
]


def check_ways():
    """Hebrew and Arabic go to the left, numbers and Latin in them to the right, and brackets open where they should"""
    for (t, want), x in zip(WAYS, drawn([t for t, _ in WAYS])):
        assert x.is_whole() and x.text() == "".join(want), (t, x.text(), "".join(want))
    return f"{len(WAYS)} names"


def check_fribidi():
    """Against another program, if it is there: heaps of mixed texts. A few differ: numbers next to a bracket that goes to the left"""
    try:
        lib = ctypes.CDLL("libfribidi.so.0")
    except OSError:
        return "left out: there is no libfribidi"
    r = random.Random(SEED)
    texts = []
    for _ in range(4000):
        parts = []
        for _ in range(r.randint(1, 6)):
            w = words(r, r.choice(["שלוםאבגדהךנסע", LETTERS.replace("ى", "").replace("ں", ""), "abcXYZдЖ", "0123456789"]), 5)
            parts.append(r.choice([w] * 8 + [f"({w})", f"[{w} {r.choice('אבג')}]"]))
        texts.append(r.choice([" ", " ", " - ", ", ", "/"]).join(parts))
    same = 0
    for t, x in zip(texts, drawn(texts)):
        n = len(t)
        u, kinds, brackets, levels, base = ((ctypes.c_uint32 * n)(*map(ord, t)), (ctypes.c_uint32 * n)(), (ctypes.c_uint32 * n)(), (ctypes.c_int8 * n)(), ctypes.c_uint32(0x40))
        lib.fribidi_get_bidi_types(u, n, kinds)
        lib.fribidi_get_bracket_types(u, n, kinds, brackets)
        assert lib.fribidi_get_par_embedding_levels_ex(kinds, brackets, n, ctypes.byref(base), levels)
        lib.fribidi_shape(ctypes.c_uint32(1), levels, n, None, u)  # only the brackets
        lib.fribidi_reorder_line(0, kinds, n, 0, base, levels, u, None)
        assert x.is_whole(), (t, x.cells, x.width, x.end)
        same += unicodedata.normalize("NFKC", x.text()).replace(" ", "") == "".join(map(chr, u)).replace(" ", "")
    assert same > len(texts) * .98, f"{same} of {len(texts)}"
    return f"{same} of {len(texts)} mixed texts in the same order"


SCRIPTS = ["abc XYZ", "žřÅßłĐı", "ДжЁйї", "Ωάώΐ", "שלםך", LETTERS, "かガパ漢字", "한국어", "ไทยกำน้ำ", "0123٤٥۶", "()[]", " .,-_'&!", "🎵❤️★♪", "\u0301\u0308\u0323\u031b\u0e49",
           "\u200b\u200c\u200d\u200e\u202b\ufeff\u00ad", "\U00012345\U000e0061\U0010ffff", "\u0915\u093f\u1780\u10a0", "\x01\t\x1f\x7f\x80", "\ue001\ue005\ue006", "\u0600\u05b0\u0670\uffff\ufffe"]


def check_strings():
    """Random texts of all that: each place is taken by one letter, none is lost, and what lies outside is not drawn"""
    r = random.Random(SEED)
    texts = ["".join(words(r, r.choice(SCRIPTS), 5) for _ in range(r.randint(0, 9))) for _ in range(6000)]
    for bold in 0, 1:
        a = r.randint(-20, 90)
        b = a + r.randint(1, 90)
        for t, x, y in zip(texts, drawn(texts, bold), drawn(texts, bold, left=a, right=b)):
            assert x.is_whole(), (t, x.cells, x.width, x.end)
            over = [8 if c[3] else 2 for c in x.cells]  # the marks reach beyond a letter's place
            assert y.cells == [c for c, o in zip(x.cells, over) if c[0] - o < b and c[0] + c[1] + o > a] and (x.width, x.end) == (y.width, y.end), (t, a, b)
    return f"{len(texts) * 4} texts"


BROKEN = [b"\x80", b"\xbf", b"\xc0\xaf", b"\xc1\xbf", b"\xe0\x80\xaf", b"\xe0\x9f\xbf", b"\xf0\x80\x80\xaf", b"\xf0\x8f\xbf\xbf", b"\xed\xa0\x80", b"\xed\xbf\xbf", b"\xed\xa0\xbd\xed\xb8\x80",
          b"\xf4\x90\x80\x80", b"\xf5\x80\x80\x80", b"\xf8\x88\x80\x80\x80", b"\xfc\x84\x80\x80\x80\x80", b"\xfe", b"\xff", b"\xc3", b"\xe4\xb8", b"\xf0\x9f\x8e", b"\xc3(", b"\xe4\xb8(", b"\xf0\x9f(", b"\xc3\xc3\xa4"]


def check_buttons():
    """The sign of a button takes 17 pixels, and stands where its sentence has it, whichever way that goes"""
    signs = "".join(chr(0xe001 + i) for i in range(5))
    for before, after in ("Hold", "to unlock"), ("Удерживайте", "или"), ("לחצו", "כדי לפתוח"), ("اضغط", "للفتح"):
        for sign in signs:
            for bold in 0, 1:
                x = drawn([f"{before} {sign} {after}"], bold)[0]
                assert x.is_whole() and x.width == x.end, (before, x.cells)
                at = [c[2] for c in x.cells].index(sign)
                first, last = drawn([before, after], bold)
                here = sum(c[1] for c in x.cells[:at])
                gap = drawn([" "], bold)[0].width
                assert x.cells[at][1] == 17 and here == (last if before > "\u0590" else first).width + gap, (before, sign, x.cells)
    assert drawn([signs])[0].width == 85
    return f"{len(signs)} signs in 4 scripts"


def check_widths():
    """Widths are remembered. A name in one font never has that of another in the other font, even if they differ in one letter only"""
    letters = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    texts = [c + rest for rest in ("", "1 Chapter", " Kapitel") for a in letters for bit in range(6) for c in (a, chr(ord(a) ^ 1 << bit))]
    for kinds in [0, 1], [1, 0]:
        for t, x in zip(texts, drawn(texts, kinds * (len(texts) // 2))):
            assert x.is_whole(), (t, x.width, x.end)
    return f"{len(texts) * 2} names"


def check_broken():
    """Broken UTF-8 of every kind, also cut off at its end, is read as Python reads it, with one box for each run of nonsense"""
    r = random.Random(SEED)
    good = "aЖ中🎵é".encode()
    texts = [*BROKEN, *(b"a" + b + b"z" for b in BROKEN), *(good[:i] for i in range(len(good)))]
    for _ in range(12000):
        b = bytearray(words(r, "aЖ中🎵é", 8).encode())
        for _ in range(r.randint(0, 3)):
            b[r.randrange(len(b))] = r.randint(1, 255)
        texts.append(bytes(b)[:r.randint(1, 40)])
    texts += [bytes(r.randint(1, 255) for _ in range(r.randint(1, 30))) for _ in range(4000)]
    for b, got in zip(texts, ask(2, texts)):
        got = "".join(chr(int(x, 16)) for x in got.split())
        assert re.sub("\ufffd+", "\ufffd", got).rstrip("\ufffd") == re.sub("\ufffd+", "\ufffd", b.decode("utf-8", "replace")).rstrip("\ufffd"), (b, got)
    for bold in 0, 1:
        for b, x in zip(texts, drawn(texts, bold)):
            assert x.is_whole(), (b, x.cells, x.width, x.end)
    whole = drawn([b"a" + b + b"z" for b in BROKEN[:17]])
    assert all(set(x.text()[1:-1]) == {"\ufffd"} for x in whole), [x.text() for x in whole]
    return f"{len(texts)} texts"


def check_damaged():
    """A font file that is not there, cut off, or with a damaged list of files gives boxes or letters without sense, and no more"""
    r = random.Random(SEED)
    texts = ["Привет 周杰倫", "שלום", "Hello"]
    whole, boxes = image(), ["\ufffd" * 6 + " " + "\ufffd" * 3, "\ufffd" * 4, "Hello"]
    for bad in image(b"NOTHING FON"), image(size=5), image(at=40, slot=0)[:512 * 40], whole[:3000], whole[:512 * 17], b"", None:
        if bad is not None:
            (D / "bad.img").write_bytes(bad)
        assert [x.text() for x in drawn(texts, image=bad is not None and D / "bad.img")] == boxes
    for i in range(60):
        head = bytearray(whole[:40 * 512])
        for _ in range(r.randint(1, 400)):
            head[r.randrange(512, 8192)] = r.randint(0, 255)
        head[512 + 239 * 32 + r.randrange(16, 20)] ^= 1 << r.randint(0, 7)  # where the font begins
        (D / "bad.img").write_bytes(head + whole[40 * 512:r.choice([40 * 512, 600000, len(whole)])])
        for x in drawn(texts, image=D / "bad.img"):
            assert x.is_whole(), (i, x.cells)
    for n in 1, 2, 3, 7:  # every nth time it cannot be read
        assert all(x.is_whole() for x in drawn(list(LANGUAGES.values()), FAIL=str(n)))
    return "71 files"


# ---------- the simulator ----------

def wav(secs, hz=22050):
    n = int(hz * secs) * 2
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, hz, hz * 2, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


def tagged(title, sound, kind=3):
    """title: bytes in the encoding of that number"""
    f = b"TIT2" + struct.pack(">I", len(title) + 1) + b"\0\0" + bytes([kind]) + title
    return b"ID3\3\0\0" + bytes([0, 0, len(f) >> 7, len(f) & 127]) + f + sound


def mp3(secs, *how):
    f = D / f"{secs}{'-'.join(how).replace(':', '')}.{'flac' if 'flac' in how else 'mp3'}"
    with MAKING:  # several checks may ask for the same one at a time
        if not f.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d={secs}:r=44100:a=0.2:seed=1", "-ac", "2", "-map_metadata", "-1", "-write_xing", "0", "-id3v2_version", "0",
                            *how, f], check=True)
    return f.read_bytes()


def every(f, cases):
    """f for each of them, side by side"""
    with ThreadPoolExecutor(len(cases)) as p:
        return list(p.map(f, cases))


def run(*a, **k):
    """files: {path on the card: bytes}. Gives the pictures {name: 160 rows of 128 colours}, and what was printed"""
    with GATE:
        return run_now(*a, **k)


def run_now(steps, files, first=3500, fs=("mkfs.fat", "-F", "32", "-s", "1"), **env):
    d = Path(tempfile.mkdtemp(dir=D))
    img = d / "card.img"
    subprocess.run(["truncate", "-s", "100M", img], check=True)
    subprocess.run([*fs, img], check=True, stdout=subprocess.DEVNULL)
    a = []
    for i, (path, data) in enumerate(files.items()):
        (d / f"f{i}").write_bytes(data)
        a += [d / f"f{i}", path]
    subprocess.run([SIM, img, "put", *a], check=True, stdout=subprocess.DEVNULL, env=ENV)
    p = subprocess.run([SIM, img, f"wait:{first}," + re.sub(r"shot:(\w+)", rf"shot:{d}/\1.ppm", steps.strip(","))], capture_output=True,
                       env={**ENV, "SYSTEM": str(D / "font.img"), "REDRAW": "1", **env})
    out = (p.stdout + p.stderr).decode("utf-8", "replace")
    assert not p.returncode, out[-600:]
    pics = {}
    for f in d.glob("*.ppm"):
        b = f.read_bytes()[-128 * 160 * 3:]
        pics[f.stem] = [[b[(y * 128 + x) * 3:][:3] for x in range(128)] for y in range(160)]
    shutil.rmtree(d)
    return pics, out


LIST = "play,wait:400,play,wait:500,"  # from Home to the songs of the first folder
PLAY = LIST + "play,wait:900,"
NAMES = ["Группа крови", "Κρυφά Μυστικά", "ירח", "أعطني الناي", "می‌خواهم زنده", "周杰倫", "七里香", "ガラスの部屋", "夜に駆ける", "봄날", "사랑했지만", "ความรัก", "Звезда по имени Солнце",
         "ירושלים של זהב ועוד שיר ארוך", "不能說的秘密 電影原聲帶", "سألوني الناس (Live) 1973", "Їжак", "Ђорђе", "Příliš žluťoučký", "Đường về nhà"]


def seen(name):
    """the letters of a name that come from the font file, from left to right, and whether it goes to the left"""
    s = "".join(c for _, _, c, marks in drawn([name])[0].cells if c > "\u036f" and max(marks, default="") < "\u0e00")  # under Thai ones nobody could read it
    return s, unicodedata.bidirectional(next(c for c in name if c.isalpha())) != "L"


def found(name, rows):
    """whether the name stands in one of these rows, at least its first letters"""
    s, back = seen(name)
    n = min(len(s), 4)
    return not s or any(len(r) >= n and (s.endswith(r) if back else s.startswith(r)) for r in rows)


def sense(rows, names):
    """No row shows anything but a part of a name (once more behind itself when it moves)"""
    every = [seen(n)[0] * 2 for n in names]
    for r in rows:
        assert any(r in s for s in every), ("garbage", r)


def check_lists():
    """Every name can be read in a list, highlighted or not, and nothing else is there"""
    files = {f"/Music/A/{n}.wav": wav(1) for n in NAMES}
    p, _ = run(LIST + ",".join(f"shot:s{i},down,wait:300" for i in range(len(NAMES))) + ",wait:1500,shot:end", {**files, "/Music/B/x.wav": wav(1)})
    rows = {r for pic in p.values() for r in lines(pic)}
    sense(rows, NAMES)
    assert all(found(n, rows) for n in NAMES), [n for n in NAMES if not found(n, rows)]
    assert {y for pic in p.values() for y in read(pic)} == {22 + 23 * i for i in range(6)}  # on one line with our own letters
    return f"{len(NAMES)} names on {len(p)} pictures"


def check_tiles():
    """The names under the folder tiles, and as the title of an open folder"""
    names = [n for n in NAMES if seen(n)[0]]
    p, _ = run("play,wait:600," + ",".join(f"shot:s{i},next,wait:300" for i in range(len(names))), {f"/Music/{n}/x.wav": wav(1) for n in names})
    rows = {r for pic in p.values() for r in lines(pic, True)}
    sense(rows, names)
    assert all(found(n, rows) for n in names), [n for n in names if not found(n, rows)]
    return f"{len(names)} names on {len(p)} pictures"


TITLES = ["Звезда по имени Солнце и ещё", "Κρυφά Μυστικά του Ελύτη", "ירושלים של זהב ועוד שיר ארוך מאוד", "سألوني الناس (Live) 1973 أعطني الناي", "不能說的秘密 電影原聲帶 周杰倫", "夜に駆ける ガラスの部屋",
          "사랑했지만 봄날 다이너마이트", "Idan Raichel (עידן רייכל) - Live", "Ёлка ÉÅŽ Йод ΆΈΉ Ấn Độ ĚŠČŘ"]


def comes_by(p, name):
    """each letter of a name that moves is seen at some time, all in the right order, and nothing else"""
    s, _ = seen(name)
    at = set()
    for k in p:
        for text in lines(p[k]):
            where = [i for i in range(len(s)) if (s * 2).startswith(text, i)]
            assert where, (name, k, text, s)
            if len(where) == 1:
                at |= {(where[0] + i) % len(s) for i in range(len(text))}
    assert len(at) == len(s), (name, "never seen", [c for i, c in enumerate(s) if i not in at])


def check_titles():
    """The title of the song that plays moves, in either direction, and the sound goes on"""
    sound = mp3(60)  # at half time the dot on the circle would be in the way

    def one(name):
        p, _ = run(PLAY + ",".join(f"shot:s{i:02},wait:290" for i in range(48)) + ",gaps:0", {"/Music/A/1.mp3": tagged(name.encode(), sound), "/Music/B/2.wav": wav(1)})
        comes_by(p, name)
        assert {y for pic in p.values() for y in read(pic)} == {126}
    every(one, TITLES)
    return f"{len(TITLES)} titles"


def strength(name):
    """What the bold font makes of a name, from the third row above its line on: how strong each pixel is, 0 to 15"""
    one, letters = drawn([name], 1)[0], ourletters.in_system(1)
    rows, at = [[0] * (one.width + 16) for _ in range(20)], iter(one.at)
    for x, _, c, marks in one.cells:
        for g, right, up in [(letters[c], 0, 0), *((letters[m], *next(at)) for m in marks)]:
            for y, row in enumerate(g.rows, 3 + g.y - up):
                for i, v in enumerate(row, x + right + g.x):
                    rows[y][i] = max(rows[y][i], v)
    return rows


def in_one_piece(pic, name_rows, top=123, left=24, right=104):
    """whether all rows of a title that moves have come equally far, those of its accents too"""
    seen = [[sum(c) for c in row[left:right]] for row in pic[top:top + 16]]  # the background behind soft edges comes to 450 where it is bright

    def here(at):
        return all(s > 700 if v == 15 else s < 450 for line, row in zip(seen, name_rows) for s, v in zip(line, row[at:]) if v in (0, 15))
    return any(map(here, range(len(name_rows[0]) - (right - left))))


LONG = ["Звезда по имени Солнце, Группа крови и ещё Пачка сигарет", "ירושלים של זהב ועוד שיר ארוך מאוד שלא נגמר עד סוף המסך כלל", "天地玄黃宇宙洪荒日月盈昃辰宿列張寒來暑往秋收冬藏閏餘成歲律呂調陽"]  # 100 bytes and more


def check_names():
    """All of a long file name comes by, in a list and as the title, and what moves takes the accents on capital letters with it"""
    pictures = ",".join(f"shot:s{i:02},wait:700" for i in range(38))

    def one(case):
        name, playing = case
        p, _ = run((PLAY if playing else LIST) + pictures, {f"/Music/A/{name}.wav": wav(150), "/Music/B/2.wav": wav(1)})  # at half time the dot on the circle would be in the way
        comes_by(p, name)
    every(one, [(n, playing) for n in LONG for playing in (0, 1)])
    high = "ÉÅŽĚŠČŘÝÁÍ ÉÅŽĚŠČŘÝÁÍ ÉÅŽ"  # REDRAW compares them on a tile, in a list, on both tiles of Home..
    run("play,wait:6000,play,wait:6000,play,wait:3000,back,wait:300,back,wait:300,back,wait:300,down,wait:6000", {f"/Music/{high}/{high}.wav": wav(60), "/Music/ZZ/2.wav": wav(1)})
    run("next,play,wait:14000,down,wait:200,play,wait:6000,expect:bt=5,back,wait:6000", {"/Music/A/1.wav": wav(1)}, BTNAMES="|".join([high] * 3))
    p, _ = run(PLAY + ",".join(f"wait:530,shot:s{i}" for i in range(9)), {f"/Music/A/{high}.wav": wav(60), "/Music/B/2.wav": wav(1)})  # ..but not as a title
    rows = strength(high)
    assert all(in_one_piece(pic, rows) for pic in p.values()), [k for k, pic in p.items() if not in_one_piece(pic, rows)]
    p, _ = run(LIST + "down,wait:300,down,wait:500,shot:a", {f"/Music/A/{LONG[2]} - {c}.wav": wav(1) for c in "一乙丁"})
    assert lines(p["a"])[:2] == ["一", "丁"], lines(p["a"])  # the rows leave out what all names begin with
    return f"{len(LONG)} names in a list and as titles"


def check_home():
    """Home: the song on the wide tile"""
    def one(n):
        p, _ = run(PLAY + "back,wait:300,back,wait:300,back,wait:600,shot:a", {f"/Music/A/{n}.wav": wav(40), "/Music/B/2.wav": wav(1)})
        assert found(n, lines(p["a"])), (n, lines(p["a"]))
    return f"{len(every(one, ['Группа крови', 'ירח', '周杰倫', 'أعطني الناي']))} names"


def check_bluetooth():
    """What devices call themselves, also when that is no text at all, and cut off after 38 bytes"""
    names = ["Наушники Марины", "周杰倫的耳機", "אוזניות", "سماعات فيروز", "헤드폰", "Наушники для бега и прогулок"]
    found_ = 0
    for a, b in zip(names[::2], names[1::2]):
        p, _ = run("next,play,wait:14000,expect:bt=2,shot:a,down,wait:400,shot:b,down,wait:400,shot:c", {"/Music/A/1.wav": wav(1)}, BTNAMES=f"{a}|{b}|x")
        rows = {r for k in p for r in lines(p[k])}
        sense(rows, [a, b])
        assert found(a, rows) and found(b, rows), (a, b, rows)
        found_ += 2
    r = random.Random(SEED)
    for _ in range(3):
        bad = b"|".join(bytes(r.choice([c for c in range(1, 256) if c != 124]) for _ in range(r.randint(1, 60))) for _ in range(3))
        run("next,play,wait:14000,expect:bt=2,down,wait:2500,down,wait:2500,play,wait:3000,back,wait:3000", {"/Music/A/1.wav": wav(1)}, BTNAMES=os.fsdecode(bad))
    return f"{found_} names, 9 of random bytes"


def check_no_font():
    """Started over USB there is no font file: each letter becomes a box, and nothing is slower"""
    def one(name):
        p, _ = run("play,wait:400,play,wait:500,shot:a", {f"/Music/A/{name}.wav": wav(1), "/Music/B/2.wav": wav(1)}, **({"SYSTEM": ""} if name[0] != "\ufffd" else {}))
        return p["a"]
    boxes, *others = every(one, ["\ufffd" * 3, "Жук", "אבג", "ดนต"])
    assert all(o == boxes for o in others)
    return "3 names"


def chinese(n, letters=6):
    """songs with letters that no other one has"""
    return {f"/Music/A/{i:02} {''.join(chr(0x4e00 + i * letters + k) for k in range(letters))}.wav": wav(1) for i in range(n)}


def check_failing():
    """A storage that fails now and then: boxes for some letters, never anything else, and all is well again later"""
    songs = chinese(50, 4)
    p, _ = run(LIST + "sys:3," + "down,wait:300," * 12 + "shot:some,sys:1," + "down,wait:300," * 7 + "shot:none,sys:0," + "down,wait:300," * 7 + "wait:300,shot:all", {**songs, "/Music/B/2.wav": wav(1)})
    names = [seen(Path(f).stem)[0] for f in songs]
    some = "".join(lines(p["some"]))
    assert 10 < len(some) < 20 and "".join(sorted(some)) == some and not lines(p["none"]), (some, lines(p["none"]))
    assert len(lines(p["all"])) == 6 and all(r in names for r in lines(p["all"])), lines(p["all"])
    p, _ = run("sys:1," + LIST + "shot:none,sys:0," + "down,wait:300," * 11 + "shot:all", {**songs, "/Music/B/2.wav": wav(1)})  # not even its place is known at first
    assert not lines(p["none"]) and len(lines(p["all"])) == 6, (lines(p["none"]), lines(p["all"]))
    return "24 letters at a time"


def check_reads():
    """Each letter is read once while it is on the screen: six names of eight letters stay in memory. One in 15 lies in two sectors, which
    takes two reads, and each of the three files is looked for in up to 15. The last letter of a name comes into sight when it moves."""
    run(LIST + "reads:90," + "wait:3000,down," * 5 + "wait:3000,reads:9," + "m,wait:3000," * 5 + "reads:0," + "down,wait:200," * 5 + "down,wait:300,reads:24," * 8, {**chinese(20, 8), "/Music/B/2.wav": wav(1)})
    return "none for what is there already"  # with the next name some are read twice, as there is room for 54


def check_slow():
    """No gap in the sound with a storage four times as slow and slow drawing, while a list of new letters runs by"""
    r = random.Random(SEED)
    songs = {f"/Music/B/{i:02} {''.join(chr(r.randrange(0x4e00, 0x9f00)) for _ in range(7))}.wav": wav(1) for i in range(40)}
    away = PLAY + "back,wait:300,back,wait:400,next,wait:300,play,wait:500,"  # it goes on while the other folder is open

    def one(case):
        kind, env = case
        name = "周杰倫 - 不能說的秘密 電影原聲帶 七里香"
        run(away + "down,wait:90," * 45 + "wait:1000,shot:a,back,wait:200,back,wait:3000,play,wait:300,play,wait:4000,gaps:0", {f"/Music/A/{name}.{'flac' if kind == 'flac' else 'mp3'}": mp3(30, *(["-c:a", "flac"] if kind == "flac" else ["-b:a", "320k"])), **songs},
            SYSREAD="4000", REDRAW="", **env)
    cases = [(k, e) for k in ("mp3", "flac") for e in ({}, {"DRAW": "13000"})]
    every(one, cases)
    return f"{len(cases)} times 45 rows"


def check_order():
    """Names are sorted without regard to capital letters and accents, in every alphabet, and numbers by their value"""
    want = ["1 z", "2 a", "10 b", "abba", "Ábel", "Bach", "Çelik", "čert", "Edith", "Élan", "emil", "Zoë", "ΑΒΓ", "αγάπη", "Άννα", "Βήτα", "έλα", "Ήλιος", "Κάλλη", "καλός", "Όταν", "ότι", "АББА", "авария", "Агата", "Елена", "Ёлка", "ель", "Кино", "кинопробы", "КИНОТЕАТР", "Яблоко", "יום", "شمس", "ひかり", "周杰倫", "봄날"]
    files = list(enumerate(want))
    random.Random(SEED).shuffle(files)
    _, out = run(PLAY + "wait:22000", {**{f"/Music/A/{n}.mp3": tagged(b"%d" % i, mp3(.4), 0) for i, n in files}, "/Music/B/2.wav": wav(1)}, SONGS="1")
    got = [int(x) for x in re.findall(r"^song (\d+)$", out, re.M)]
    assert got[:len(want)] == list(range(len(want))), [want[i] for i in got]
    return f"{len(want)} names"


def check_themes():
    """Every style: names can be read in lists and while a song plays; REDRAW compares what is drawn in parts with the whole"""
    names = ["Группа крови", "周杰倫 - 不能說的秘密 電影原聲帶", "ירושלים של זהב ועוד שיר ארוך", "봄날 다이너마이트"]
    files = {**{f"/Music/A/{n}.wav": wav(20) for n in names}, "/Music/B/2.wav": wav(1), "/Style/theme.txt": b"title = \xd0\x9c\xd0\xbe\xd1\x8f \xe4\xb8\xbb\xe9\xa1\x8c\naccent = #ff8800\nbackground = #fff\ntext = #102030\n"}
    settings = "down,wait:150,down,wait:150,next,wait:150,next,wait:150,play,wait:300,expect:screen=6," + "down,wait:150," * ROW["style"] + "play,wait:300,expect:screen=5,"

    def one(n):
        p, _ = run(settings + "down,wait:150," * n + "play,wait:1600,shot:style,back,wait:300,back,wait:300,back,wait:400,m,wait:200,m,wait:200,expect:screen=0,expect:sel=0,"
                   + LIST + "wait:1700,shot:a,down,wait:3000,shot:b,play,wait:3000,shot:c,wait:2000,shot:d,wait:1500", files)
        rows = [r for k in "abcd" for r in lines(p[k])]
        sense(rows, names)
        assert all(found(x, lines(p["a"])) for x in names) and lines(p["c"]) and lines(p["d"]), (n, rows)
        return p["a"][21][60]  # of the light in which the chosen name lies
    kinds = len(set(every(one, range(10))))
    assert kinds == 10, f"only {kinds} different styles"
    return f"{kinds} styles"


def check_long():
    """Names of 255 letters. FatFs has room for 255 bytes: of longer ones it gives the short form (FAT), or none (exFAT)"""
    fit = ["a" * 251, "Ж" * 125, "中" * 83, "é" * 125, "ש" * 125, "🎵" * 62]
    more = ["Ж" * 251, "中" * 251, "🎵" * 125 + "x", "é" * 251]

    def one(fs):
        files = {**{f"/Music/1/{n}.wav": wav(1) for n in [*fit, *more, "zz"]}, "/Music/" + "中" * 255 + "/1.wav": wav(1), "/Music/" + "Я" * 120 + "/1.wav": wav(1)}
        n = len(fit) + 1 + len(more) * (fs[0] == "mkfs.fat")
        p, out = run(LIST + f"expect:nent={n}," + "".join(f"shot:s{i:02},wait:1400,down,wait:300," for i in range(n)) + "play,wait:2500,wait:16000,back,wait:400,back,wait:400," +
                     "next,wait:300,play,wait:500,play,wait:1500,back,wait:300,back,wait:300," * 3, files, fs=fs, SONGS="1")
        rows = {r for k in p for r in lines(p[k])}
        assert all(any(set(r) == {c} for r in rows) for c in "Ж中ש★"), rows
        return out.count("\nsong ")
    played = every(one, [("mkfs.fat", "-F", "32", "-s", "1"), ("mkfs.exfat", "-c", "4K")])
    assert played[0] >= len(fit + more) and played[1] >= len(fit), played
    return f"{len(fit) + len(more)} names on FAT32 and exFAT; played {played}"


def check_keys():
    """Random keys, cards that come and go, a storage that fails: what is drawn in parts always equals the whole"""
    r = random.Random(SEED)
    files = {f"/Music/{r.choice(NAMES)} {k}/{r.choice(NAMES)} {r.choice(NAMES)} {i}.{'mp3' if i % 3 else 'wav'}": tagged((r.choice(TITLES) + str(i)).encode(), mp3(8)) if i % 3 else wav(6) for k in range(5) for i in range(r.randint(1, 14))}

    def one(i):
        run("rand:300,wait:3000,expect:light", files, SEED=str(SEED * 10 + i), EVENTS="1", BTPAIRED=str(i % 3), BTNAMES="Наушники|周杰倫的耳機|אוזניות", **({"KEYS": "4,4,4,3,3,3,4,6,6,6,5,8,1,2,4,3"} if i % 2 else {}),
            **({"SYSTEM": ""} if i == 5 else {}))
    every(one, range(6))
    return "1800 keys"


def check_pictures():
    """Pictures to look at (PICTURES=folder), with the original system's font; that has all letters of these names"""
    if not os.environ.get("ORIGINAL"):
        return "left out: they need ORIGINAL"
    b = Path(os.environ["ORIGINAL"]).read_bytes()
    at, size = next(struct.unpack_from("<II", b, i + 16) for i in range(512, 8192, 32) if b[i:i + 11] == b"UNICODE FON")
    assert size == len(FONT)
    b = b[at * 512:at * 512 + size]
    names = [*LANGUAGES.values(), *NAMES, *TITLES, *(t for t, _ in WAYS)]
    missing = {c for d in drawn(names) for x in d.cells for c in x[2] + "".join(x[3]) if c > "\u036f" and b[ord(c) * 33:ord(c) * 33 + 33] == b[-33:]}
    assert not missing, missing
    if os.environ.get("PICTURES"):
        folders = {n.split(" ")[0]: [n, *NAMES[i::4]] for i, n in enumerate(TITLES)}
        files = {f"/Music/{f}/{n}.wav": wav(30) for f, songs in folders.items() for n in songs}
        p, _ = run("play,wait:600,shot:tiles1," + "down,wait:400," * 3 + "shot:tiles2,play,wait:600,shot:list1,down,wait:400,down,wait:2600,shot:list2,play,wait:3500,shot:playing,back,wait:300,back,wait:300,back,wait:500,down,wait:2500,shot:home", files, SYSTEM=os.environ["ORIGINAL"])
        q, _ = run("next,play,wait:14000,shot:bluetooth", files, SYSTEM=os.environ["ORIGINAL"], BTNAMES="Наушники Марины|周杰倫的耳機|אוזניות")
        for name, pic in {**p, **q}.items():
            (Path(os.environ["PICTURES"]) / f"text-{name}.ppm").write_bytes(b"P6 128 160 255\n" + b"".join(b"".join(row) for row in pic))
    return f"{len(names)} names"


def main():
    subprocess.run(["make", "-s", "-C", HERE, "sim", "letters"], check=True)
    want = sys.argv[1:]
    todo = [(k[6:], f) for k, f in globals().items() if k.startswith("check_") and (not want or any(w in k for w in want))]
    failed = 0
    with ThreadPoolExecutor(len(todo) + 1) as pool:
        for name, r in [(name, pool.submit(f)) for name, f in todo]:
            try:
                print(f"ok    {name:12} {r.result()}", flush=True)
            except Exception as e:  # whatever it is, the others go on
                failed += 1
                print(f"FAIL  {name}: {type(e).__name__} {str(e)[:1500]}", flush=True)
    sys.exit(failed > 0 or not todo)


if __name__ == "__main__":
    main()
