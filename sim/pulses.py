"""The file of Pulse, and what its patterns are called: for pulse_test.py and lang_test.py"""
import re, struct
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "os/src"
NAMES = re.findall(r'\{ "(\w+)"', (SRC / "patterns.h").read_text())
OWN = re.findall(r'"(\w+)"', re.search(r"own_name\[OWN\]\[8\] = \{(.*?)\}", (SRC / "pulseapp.c").read_text())[1])
FILE = struct.Struct("<IIHBBB3x320s")  # struct kept


def fnv(b):
    h = 2166136261
    for x in b:
        h = (h ^ x) * 16777619 & 0xFFFFFFFF
    return h


def copies(b):
    """the copies in it that are whole, the later one first"""
    all_ = []
    for at in 0, 512:
        c = b[at:at + FILE.size + 4]
        if len(c) == FILE.size + 4 and struct.unpack("<I", c[-4:])[0] == fnv(c[:-4]):
            mark, news, have, number, sel, who, own = FILE.unpack(c[:-4])
            all_.append(dict(mark=mark, news=news, have=have, number=number, sel=sel, who=who, own=[own[i:i + 32] for i in range(0, 320, 32)]))
    return sorted(all_, key=lambda c: -c["news"])


def made(have, number=0, sel=4, who=3, news=5, own=None):
    """a file with own patterns: so many corners has the first, one more the next"""
    one = lambda i: own or bytes(x for s in range(4) for x in (1 + (i + s) % 9, (5, 6, 9, 10)[s], 1, 1, 4, 1)) + bytes((i % 8, 10, *[0] * 6))
    c = FILE.pack(0x31534C50, news, have, number, sel, who, b"".join(one(i) for i in range(10)))
    c += struct.pack("<I", fnv(c))
    return (c + bytes(512 - len(c)) + c) if news & 1 else c
