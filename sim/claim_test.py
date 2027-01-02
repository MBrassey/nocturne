#!/usr/bin/env python3
"""A computer is cut off in the middle of writing, and the player claims for each name what it leads to (os/src/claim.h). Here a computer copies, deletes, moves
and replaces files on storages of every kind, and only some of the sectors that it has for them arrive, in the order of one of the systems or in any. claim.c
runs the part of the system on that, and all is read again without any of its code (fat.py):
  - what the table calls free and a name or a link leads to is taken, and nothing else; what was taken already has not changed;
  - on exFAT a file stays as it is if another one has some of its clusters, too, and free ones come before them: nobody knows which of the two is an old one;
  - a free cluster that a folder has, and nobody else, is emptied before, from the first sector on that cannot belong to one; nothing else is written outside
    the tables;
  - whatever could be read before can be read now, and is the same; the computer's own checker finds fault with nothing that was in order before. It is not
    asked where the names of an old folder lie in a new one, as nobody can tell them from its own: that is so in a few of a hundred;
  - a second time nothing is written. Each single write may be the last one, and nothing is worse then than it was; what fails ends it at once.
Some of the storages are damaged besides, in any way: there, too, it comes to an end, and takes nothing away. Then special ones, and how long it takes.

  claim_test.py [SEED] [CASES] [NAME]...    CASES: of each kind (200); NAME: only these, by a part of their names. KEEP=folder: the storages that fail"""
import gc
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from array import array
from collections import Counter, namedtuple
from concurrent.futures import ProcessPoolExecutor
from itertools import dropwhile, takewhile

import fat

NUMBERS = [int(a) for a in sys.argv[1:] if a.isdigit()]
SEED, CASES = (NUMBERS + [1, 200][len(NUMBERS):])[:2]
ONLY = [a.lower() for a in sys.argv[1:] if not a.isdigit()]
HERE = os.path.dirname(os.path.abspath(__file__))
PIECE = 1 << 16
EMPTY = bytes(PIECE)
# what it is called: megabytes, how it is made, and the share of the cases, as some take longer
KINDS = {
    "FAT12": (8, "mkfs.fat -F 12 -s 8", 1),
    "FAT16": (24, "mkfs.fat -F 16 -s 4", 1),
    "FAT32": (36, "mkfs.fat -F 32 -s 1", 1),
    "FAT32, large": (300, "mkfs.fat -F 32 -s 1", .2),
    "exFAT": (32, "mkfs.exfat -c 4K", 1),
    "exFAT, small clusters": (80, "mkfs.exfat -c 512", .5),
    "built-in": (70, "mkfs.fat -F 32 -S 1024 -s 1", 1),
}


def sh(*command):
    return subprocess.run(command, capture_output=True, text=True, errors="replace")


def must(is_so, what):
    if not is_so:
        raise AssertionError(what)


# ---------- a storage in memory: what is empty takes none ----------

def pieces(card):
    for at in range(0, len(card), PIECE):
        b = card[at:at + PIECE]
        if b != EMPTY[:len(b)]:
            yield at, b


def copied(card):
    gc.collect()  # a plan that is done with still holds its card, in a circle; Python looks for these by their number, and has no idea how large they are
    new = bytearray(len(card))
    for at, b in pieces(card):
        new[at:at + len(b)] = b
    return new


def saved(card, path):
    with open(path, "wb") as f:
        f.truncate(len(card))
        for at, b in pieces(card):
            f.seek(at)
            f.write(b)


def formatted(name, folder, done={}):  # noqa: B006
    """An empty one"""
    if name not in done:
        mb, make, _ = KINDS[name]
        path = f"{folder}/formatted"
        with open(path, "wb") as f:
            f.truncate(mb << 20)
        r = sh(*make.split(), path)
        must(not r.returncode, r.stderr)
        with open(path, "rb") as f:
            done[name] = copied(f.read())
    return copied(done[name])


# ---------- the computer ----------

def remove(v, e):
    """Takes a name away, and frees what it has"""
    for c in v.chain(e.start, e.whole, e.size) if e.start else ():
        if c and v.ex:
            v.bit(c, 0)
        elif c:
            v.fat_set(c, 0)
    parts = 1 + v.get(v.entry_at(e.parent, e.place), 2)[1] if v.ex else 99
    for i in range(parts):
        at = v.entry_at(e.parent, e.place + 32 * i)
        b = v.get(at, 32)
        v.put(at, bytes([b[0] & 0x7F if v.ex else 0xE5]))
        if not v.ex and b[11] & 0x3F != 0x0F:
            break


def works(v, rnd):
    """Somebody at a computer does this and that"""
    def folder():
        return rnd.choice(["", *(e.path for e in v.tree() if e.attr & fat.DIR)])

    def song(to, name=None):
        name = name or f"{rnd.randrange(1 << 20)} " + rnd.choice(["a.mp3", "The long name of a song, as they are.flac", "Ж 音楽.ogg", "B.JPG"])
        size = rnd.choice([0, 1, v.size, rnd.randrange(3 * v.size), rnd.randrange(90 * 512), rnd.randrange(60 * v.size)])
        v.add(f"{to}/{name}", rnd.randbytes(size), scattered=rnd.choice([1, 1, 1, 2, 3]))

    def album(to, deep=0):
        new = f"{to}/Album {rnd.randrange(1 << 20)}"
        v.add(new)
        for _ in range(rnd.choice([1, 4, 12, 30 if v.size < 1024 else 12])):
            song(new)
        if deep < 3 and rnd.random() < .3:
            album(new, deep + 1)

    for _ in range(rnd.randint(1, 4)):
        if rnd.random() < .3:
            v.next_free = 2  # what has been freed is used again
        v.ends = {}
        what, tree = rnd.random(), v.tree()
        files, folders = ([e for e in tree if bool(e.attr & fat.DIR) == is_folder] for is_folder in (False, True))
        if what < .4:
            album(folder())
        elif what < .6:
            to = folder()
            for _ in range(rnd.randint(1, 5)):
                song(to)
        elif what < .7 and folders:
            e = rnd.choice(folders)
            for x in reversed([x for x in tree if x.path.startswith(e.path + "/")]):
                remove(v, x)
            remove(v, e)
        elif files:
            e = rnd.choice(files)
            to, name = e.path.rsplit("/", 1)
            data = v.read(e)
            remove(v, e)
            if .8 < what < .9:
                song(to, name)  # another one with its name
            elif what >= .9:
                v.add(f"{folder()}/moved {rnd.randrange(1 << 20)}", data)
    v.settle()


def used_before(v, rnd):
    """What is free held songs, recordings, texts or folders before, as on any card. Or it is empty"""
    what = rnd.randrange(6)
    if what == 0:
        v.remains(rnd.choice([200 * v.size, 3 << 20]))
    if what < 3:
        return
    old = [rnd.randbytes(1 << 18), struct.pack("<131072h", *(rnd.randint(-9, 9) for _ in range(1 << 17))), b"It was a dark and stormy night; the rain fell in torrents, 1 2 3.\r\n" * 4000][what - 3]
    for c in range(2, min(v.clusters + 2, v.next_free + (3 << 20) // v.size)):
        if not (v.bit(c) if v.ex else v.fat(c)):
            at = rnd.randrange(len(old) - v.size)
            v.put(v.at(c), old[at:at + v.size])


def arrives(v, new, rnd):
    """Some of the sectors that are different: all up to the cut, in one of several orders"""
    size = v.ss
    sectors = [i for at in range(0, len(new), PIECE) if v.card[at:at + PIECE] != new[at:at + PIECE]
               for i in range(at // size, (at + PIECE) // size) if v.card[i * size:i * size + size] != new[i * size:i * size + size]]
    how = rnd.randrange(6)
    first = [i for i in sectors if i < v.data_at or v.ex and v.at(v.bitmap[0]) <= i * size < v.at(v.bitmap[0]) + v.bitmap[1]]
    rest = sorted(set(sectors) - set(first))
    if how == 0:  # large pieces, then the others: both from the beginning to the end, as macOS and Linux do it
        rows, order = [], ([], [])
        for i in sectors:
            if rows and rows[-1][-1] == i - 1:
                rows[-1].append(i)
            else:
                rows.append([i])
        for r in rows:
            order[len(r) < 64 * 512 // size].extend(r)
        order = order[0] + order[1]
    elif how == 1:  # the table goes first, or what is in it
        order = first + rest
    elif how == 2:
        order = rest + first
    elif how == 3:  # from some moment on, and hardly any of the table
        order = rnd.sample(rest, len(rest)) + rnd.sample(first, len(first))
    else:
        order = rnd.sample(sectors, len(sectors))
    for i in order[:rnd.randint(1, len(order)) if order else 0]:
        v.card[i * size:i * size + size] = new[i * size:i * size + size]


def spoil(v, rnd):
    """Anything else may have happened to it: in the table, the map and the folders"""
    places = [v.at(c) for e in v.tree() if e.attr & fat.DIR for c in v.chain(e.start, e.whole, e.size) if c] + [v.root_at * v.ss if not v.ex and not v.root else v.at(v.root)]
    table = v.fat_at * v.ss, min(v.fat_len * v.ss, (v.clusters + 2) * 4)
    for _ in range(rnd.choice([1, 3, 10, 40])):
        what = rnd.random()
        if what < .4:
            at = table[0] + rnd.randrange(8, table[1] - 64)
        elif what < .5 and v.ex:
            at = v.at(v.bitmap[0]) + rnd.randrange(v.bitmap[1])
        else:
            at = rnd.choice(places) + rnd.randrange(v.size - 64) // 32 * 32 + rnd.choice([0, 11, 20, 26, rnd.randrange(32)])
        n = rnd.choice([1, 1, 4, 32])
        v.put(at, rnd.choice([rnd.randbytes(n), bytes(n), b"\xff" * n, struct.pack("<I", rnd.randrange(2, v.clusters + 4))[:n]]))


# ---------- what is there, as the system understands it ----------

def table(v):
    """What the table says of each cluster, without the upper bits that mean nothing"""
    if v.kind == "FAT12":
        return [v.fat(c) & 0xFFF for c in range(v.clusters + 2)]
    wide = 2 if v.kind == "FAT16" else 4
    t = struct.unpack(f"<{v.clusters + 2}{'H' if wide == 2 else 'I'}", v.get(v.fat_at * v.ss, (v.clusters + 2) * wide))
    return [x & 0x0FFFFFFF for x in t] if v.kind == "FAT32" else list(t)


def taken(v):
    """exFAT: what the map says of each"""
    b = v.get(v.at(v.bitmap[0]), (v.clusters + 7) // 8)
    return [1, 1] + [b[i // 8] >> i % 8 & 1 for i in range(v.clusters)]


def entry(b, i):
    """exFAT: how long the entry is that begins at byte i, if it is whole"""
    n = (b[i + 1] + 1) * 32
    e = b[i:i + n]
    if not 96 <= n <= 608 or len(e) < n or e[32] != 0xC0 or any(e[k] != 0xC1 for k in range(64, n, 32)) or (e[35] + 44) // 15 * 32 > n:
        return 0
    c = 0
    for k, x in enumerate(e):
        if k not in (2, 3):
            c = ((c << 15 | c >> 1) + x) & 0xFFFF
    return n if c == fat.u16(e, 2) else 0


def has_names(v, c):
    """exFAT: this cluster begins with what belongs to files, and after that there may be nothing more"""
    kinds = [x & 0x7F for x in v.get(v.at(c), v.ss)[::32]]
    n = (kinds + [0]).index(0)
    return n and not any(kinds[n:]) and {*kinds[:n]} <= {0x05, 0x40, 0x41}


def may_be(e, ended):
    """FAT: are these 32 bytes an entry of a folder?"""
    if ended or not e[0]:
        return not any(e)
    if e[11] == 15:  # a piece of a long name
        return not e[12] and e[26:28] == b"\0\0" and (e[0] == 0xE5 or e[0] & ~0x40 in range(1, 21))
    return e[11] < 64 and min(e[e[0] == 5:11]) >= 32


def good(v, b):
    """FAT: so many of these bytes are entries of a folder, in whole sectors"""
    ended = False
    for i in range(0, len(b), 32):
        ended |= not b[i]
        if not may_be(b[i:i + 32], ended):
            return i // v.ss * v.ss
    return len(b)


def dots(v, cluster, above, when=0x5E216000):
    """The beginning of a folder"""
    return b"".join(name.ljust(11) + struct.pack("<BBBHHHHHHHI", 16, 0, 0, 0, 0, 0, c >> 16, when & 0xFFFF, when >> 16, c & 0xFFFF, 0) for name, c in ((b".", cluster), (b"..", above)))


def begins(v, b, cluster):
    return b[:11] + b[32:43] == b".          ..         " and b[11] & 16 and fat.u16(b, 20) * (v.kind == "FAT32") << 16 | fat.u16(b, 26) == cluster


def names(v, t, later=None):
    """What each name leads to: the first cluster, whether it needs no links, how many clusters, whether it is a folder, and in which one it is. In the order in
    which the system does it, as it changes t meanwhile. later: what folders have that is free, and not their first"""
    inside = range(2, v.clusters + 2)
    todo = [(v.root, False, 0, ())]
    while todo:
        start, whole, n, above = todo.pop()
        if not start:
            chain = None
            b = v.get(v.root_at * v.ss, v.root_n * 32)
        else:
            strange = False  # not all of it can be names: what its links lead to may be another's
            chain = list(range(start, start + n)) if whole else [start]
            while not whole and t[chain[-1]] & 0x7FFFFFFF in inside and len(chain) * v.size < 2 << 20:
                chain.append(t[chain[-1]] & 0x7FFFFFFF)
            b = b"".join(v.get(v.at(c), v.size) for c in chain)
            if above and not v.ex and not begins(v, b, start):
                if not t[start]:
                    continue  # it is emptied
                strange = True
        i = 0
        while i < len(b):
            if later is not None and chain and i % v.size == 0 and (i or not above) and not t[chain[i // v.size]] and not strange:
                later[chain[i // v.size]] += 1
            if not v.ex and i % v.ss == 0 and not good(v, b[i:i + v.ss]):  # old data
                if 0 in b[i:i + v.ss:32]:
                    break
                strange = True
                i += v.ss
                continue
            if not b[i]:
                break
            step, e, it = 32, b[i:i + 32], None
            if v.ex and b[i] == 0x85 and entry(b, i):
                step, s = entry(b, i), b[i + 32:i + 64]
                it = fat.u32(s, 20), bool(s[1] & 2), max(1, (fat.u64(s, 24) + v.size - 1) // v.size), b[i + 4] & 16
            elif not v.ex and e[0] not in b"\xe5." and not e[11] & 8:
                it = fat.u16(e, 20) * (v.kind == "FAT32") << 16 | fat.u16(e, 26), False, 1, e[11] & 16
            i += step
            if it and it[0] in inside:
                yield (*it, start if above else 0)
                if it[3] and it[0] not in above and len(above) < 31:
                    todo.append((it[0], it[1], it[2], (*above, it[0])))


# on exFAT: what is free of a file, where it ends and whether that is new, which links it needs, what it has behind the first free ones that is not free, and the
# last one before that
File = namedtuple("File", "free ends goes_on behind stays start again", defaults=(0, None))


class Plan:
    """new: which clusters are to be taken; clean: what is in some of them before that, and made: if it is an empty folder; table: what it says then, or None:
    what is free leads in circles, and nobody says where such a file ends; map: exFAT; cut: which of them end a file there that could be read on before;
    shared: a free one of a folder has old data, but somebody else has it, too; left: what is free of each file on exFAT that stays as it is, as another one has clusters of it"""

    def __init__(self, v):
        self.clean, self.made, self.cut, self.shared, self.left = {}, set(), set(), False, []
        t, end = table(v), {"FAT12": 0xFFF, "FAT16": 0xFFFF, "exFAT": 0xFFFFFFFF}.get(v.kind, 0x0FFFFFFF)
        inside = range(2, v.clusters + 2)
        self.table, self.map = t, None
        if not v.ex:
            later, led, folders = Counter(), Counter(x for x in t[2:] if x in inside and not t[x]), {}
            for c, _, _, is_folder, up in names(v, t, later):
                if not t[c]:
                    led[c] += 1
                    if is_folder:
                        folders[c] = up
            self.new = set(led)
            for c in {*folders, *later}:
                b = v.get(v.at(c), v.size)
                is_first, first = c in folders, c in folders and (not begins(v, b, c) or not good(v, b))
                now = dots(v, c, folders[c]) + bytes(v.size - 64) if first else b[:good(v, b)].ljust(v.size, b"\0")
                if (led[c], later[c]) == ((1, 0) if is_first else (1, 1)):
                    self.clean[c] = now
                    self.made |= {c} if first else set()
                elif now != b:
                    self.shared = True
            for c in led:
                t[c] = end
            return
        b, circles = taken(v), []

        def links(c, n):
            """the clusters that a file of n has by its links"""
            out = []
            while n and c in inside:
                out.append(c)
                c, n = t[c] & 0x7FFFFFFF, n - 1
            return out, not n and c > inside[-1]

        def follow(c, n, is_folder, more=0):
            """what is free of it, where it ends and whether that is new, where it needs the links, and what it has behind the first free ones that is not free"""
            been, found, one = set(), False, File(set(), {}, set(), set(), 0)
            while n and c in inside and (not b[c] or c not in been):
                to = t[c] & 0x7FFFFFFF
                if b[c]:
                    been.add(c)
                    c, n = to, n - 1
                    continue
                if more and not found:
                    n = more  # nobody knows how long the main folder is, but by so much it may be longer now
                found, n = True, n - 1
                circles.extend({c} & been)
                been.add(c)
                one.free.add(c)
                if n and to in inside and (not b[to] or (has_names(v, to) if is_folder else links(to, n)[1])):
                    one.goes_on.add(c)
                    if b[to] and not one.behind and not more:
                        one = one._replace(behind={*links(to, n)[0]}, stays=c)
                    c = to
                    continue
                if to <= inside[-1]:
                    one.ends[c] = n and to > 1
                    t[c] = end if more else t[c]
                break
            return one

        def claims(some, others):
            """What these have is taken, but where deleting one of the others has to end: before what it may share, and where one of these has no end, as one of
            the others needs the link"""
            ends = {c: any(f.ends.get(c) for f in some) for f in some for c in f.ends}
            needed = {c for f in others for c in f.goes_on}
            for c in ends.keys() - needed - {c for f in some for c in f.goes_on}:
                t[c] = end
                self.cut |= {c} if ends[c] else set()
            for c in {c for f in some for c in f.free} - {f.stays for f in others} - (ends.keys() & needed):
                b[c] = 1

        main = follow(v.root, v.clusters, True, 32)
        files, has = [main], [{*links(v.root, v.clusters)[0]}]
        for start, whole, n, is_folder, _ in names(v, t):
            if not whole:
                files.append(follow(start, n, is_folder)._replace(start=start, again=(start, n, is_folder)))
            elif start + n - 1 in inside:
                free = {c for c in range(start, start + n) if not b[c]}
                behind = [*dropwhile(lambda c: not b[c], range(min(free), start + n))] if free else []
                files.append(File(free, {}, set(), {*behind}, behind[0] - 1 if behind else 0, start))
            else:
                continue
            has.append({*range(start, start + n)} if whole else {*links(start, n)[0]})
        was, wait = taken(v), [f for f in files if f.behind]
        claims([f for f in files if not f.behind], wait)
        # one of two such files is an old one, and nobody knows which: whoever deletes that must not free what the other has
        two = [f for f in wait if any(f.start != o.start and f.behind & its for o, its in zip(files, has))]
        self.left = [f.free for f in two]
        claims([follow(*f.again) if f.again else f for f in wait if f not in two], two)
        self.new, self.map = {c for c, x in enumerate(b) if x and not was[c]}, [int(x) for x in b]
        if circles:
            self.table = None

    def is_done(self, v):
        """All of it, and nothing else"""
        return (self.table is None or table(v) == self.table and (not v.ex or taken(v) == self.map)) and all(v.get(v.at(c), v.size) == b for c, b in self.clean.items())


def readable(v):
    """Every file that can be read to its end, and what is in it; and whether all of it is taken"""
    out = {}
    for e in v.tree():
        chain = v.chain(e.start, e.whole, e.size) if e.start else []
        need = (e.size + v.size - 1) // v.size
        if not e.attr & fat.DIR and len(chain) >= need and None not in chain[:need]:
            out[e.path, e.place, e.start] = v.read(e), chain[:need]
    return out


def frees_others(v, new):
    """exFAT: the names that are as long as they should be, but their last cluster, which was free, leads on to what another has. Whoever deletes them frees that"""
    has = [(e.path, v.chain(e.start, e.whole, e.size), (e.size + v.size - 1) // v.size) for e in v.tree() if e.start]
    of = Counter(c for _, chain, n in has for c in chain[:n])
    return [path for path, chain, n in has if len(chain) > n and chain[n - 1] in new and of[chain[n - 1]] == 1 and any(of[c] for c in chain[n:])]


def freed(v):
    """What goes with each name if somebody deletes that on the player: all up to the first that is free already"""
    b, out = taken(v) if v.ex else table(v), {}
    for e in v.tree():
        chain = v.chain(e.start, e.whole, e.size) if e.start else []
        out[e.path, e.place, e.start] = {*takewhile(lambda c: c and b[c], chain)}
    return out


def complaints(v, image):
    """What the computer's own checker says: about which names, and of clusters in general. Once more of a damaged folder can be read, more of the names in it are
    bad: that is no matter here. How many are free, and how many nobody has, is counted elsewhere, as it counts after its own repairs"""
    r = sh(*(["fsck.exfat", "-n"] if v.ex else ["fsck.fat", "-n"]), image)
    must(r.returncode in (0, 1, 4), f"the checker ended with {r.returncode}: {(r.stdout + r.stderr)[-300:]}")
    if os.environ.get("TELL"):
        print(r.stdout + r.stderr)
    about, rest = set(), set()
    for s in (r.stdout + r.stderr).split("\n"):
        if m := re.match(r"(?:ERROR: )?(/[^:]*?)(?: +and)?(?:$|: )", s):
            about.add(m[1].rstrip("/"))
        elif re.match(r"[^ ].*(FAT|luster|boot|irty)", s) and not re.match("Free cluster summary|Reclaimed", s):
            rest.add(re.sub(r"\d+|0x\w+", "N", s))
    if "chain of root is broken" in r.stdout:  # then it looks at nothing else
        about.add("")
    return about, rest


# ---------- one case ----------

def old_data(v):
    """FAT: where the checker is led by what lies in folders from the first sector on that has not arrived. It takes that for names, also behind their end"""
    out = []
    for folder in (e for e in v.tree() if e.attr & fat.DIR and e.start):
        for c in {*v.chain(folder.start)} - {None}:
            b = v.get(v.at(c), v.size)
            for i in range(good(v, b), v.size, 32):
                start = fat.u16(b, i + 26) | (fat.u16(b, i + 20) << 16 if v.kind == "FAT32" else 0)
                out += [{*v.chain(start)} - {None}] if b[i] not in (0, 0xE5) and start else []
    return out


def claim(v, folder, *more):
    """Runs it on this storage. Returns how often it read and wrote and how long that takes; behind which cluster something new would begin; and all that was
    written: (sector, contents)"""
    image, log = f"{folder}/image", f"{folder}/log"
    if v:
        saved(v.card, image)
    r = sh(f"{HERE}/claim", image, log, *more)
    m = re.match(r"ok (\d+) reads, (\d+) writes, (\d+) ms, (\d+) without a look, goes on behind (\d+); once more (\d+) writes; (\d+) after the first failure", r.stdout)
    must(m and not r.stderr, (r.stdout + r.stderr)[:1500])
    reads, n, ms, blind, behind, again, after = map(int, m.groups())
    slow = max([0, *(int(x[5:]) for x in more if x.startswith("slow="))])
    must(not again or slow, f"a second time it writes {again} sectors")
    must(not after, f"it goes on {after} times after something has failed")
    must(ms < 5000 + 30 * max(slow, 1) and blind < 30 * max(slow, 1), f"it takes {ms} ms, and looks for no button for {blind} ms")
    with open(log, "rb") as f:
        b = f.read()
    return reads, n, ms, behind, [(fat.u32(b, i), b[i + 4:i + 4 + 512 * wide]) for wide in [1 if not v or v.ss == 512 else 2] for i in range(0, len(b), 4 + 512 * wide)]


def in_turn(v, written, may, clean=None):
    """Puts one of these sectors after the other into v, and sees each time that nothing is worse than it was. may: what may be taken; clean: what some of these
    have in them before that. Without it: any that is free may become empty"""
    wide = {"FAT12": 0, "FAT16": 2}.get(v.kind, 4)
    map_at = v.at(v.bitmap[0]) // v.ss if v.ex else 0
    for k, (at, data) in enumerate(written):
        old, place = v.get(at * v.ss, v.ss), at - v.fat_at
        changed = [i for i in range(v.ss) if old[i] != data[i]]
        if at == (1 if v.kind == "FAT32" else 0):
            must(v.kind in ("FAT32", "exFAT") and k == len(written) - 1 and all(488 <= i < 496 or v.ex and i == 112 for i in changed),
                 f"sector {at} is written")
        elif v.ex and 0 <= at - map_at < (v.bitmap[1] + v.ss - 1) // v.ss:
            first = (at - map_at) * v.ss * 8 + 2
            must(all(not old[i] & ~data[i] and all(first + i * 8 + j in may for j in range(8) if (old[i] ^ data[i]) >> j & 1) for i in changed), "the map has lost something, or has too much")
        elif 0 <= place < v.fat_len and wide:
            for i in {i // wide for i in changed}:
                c, was, now = place * v.ss // wide + i, *(int.from_bytes(x[i * wide:i * wide + wide], "little") & (0xFFFFFFFF if v.ex or wide == 2 else 0x0FFFFFFF) for x in (old, data))
                must(c in may and now == {2: 0xFFFF}.get(wide, 0xFFFFFFFF if v.ex else 0x0FFFFFFF) and (v.ex or not was), f"the table said {was:#x} of cluster {c}, and now {now:#x}")
        elif 0 <= place < v.fat_len:  # FAT12: what lies across two sectors is half there for a moment. No system can do that better
            before = table(v)
            v.put(at * v.ss, data)
            must(all(c in may and not x or y == x or c * 3 // 2 // v.ss != (c * 3 // 2 + 1) // v.ss for c, (x, y) in enumerate(zip(before, table(v)))), "the table has lost something, or has too much")
        elif not v.ex and 0 <= place - v.fat_len < v.fat_len:
            must(data == v.get((at - v.fat_len) * v.ss, v.ss), "the second table is another one")
        else:
            c, i = divmod((at - v.data_at) * v.ss, v.size)
            c += 2
            must(not v.ex and c in may and not v.fat(c), f"sector {at} of cluster {c} is written")
            is_empty = not any(data.removeprefix(old[:next(iter(changed), v.ss)]))
            must(data == clean.get(c, b"")[i:i + v.ss] if clean is not None else is_empty or not i and begins(v, data, c), f"cluster {c} has something else in it")
        v.put(at * v.ss, data)


def one(v, rnd, folder, done=None):
    """All that has to be so, for this storage. done: the same if everything had arrived. Returns how many clusters were claimed, and whether the checker was
    asked"""
    plan, image = Plan(v), f"{folder}/image"
    saved(v.card, image)
    about, rest = complaints(v, image)
    before, now = readable(v), fat.Volume(copied(v.card))
    for c, b in plan.clean.items():
        now.put(now.at(c), b)
    names_now = readable(now)  # not those that only old data leads to
    reads, n, ms, behind, written = claim(v, folder)
    was = fat.Volume(copied(v.card))
    in_turn(v, written, plan.new, plan.clean)
    with open(image, "rb") as f:
        must(all(f.read(PIECE) == v.card[at:at + PIECE] for at in range(0, len(v.card), PIECE)), "something is written that nobody knows of")
    must(plan.is_done(v), f"something else is taken than {sorted(plan.new)[:9]}, or emptied than {sorted(plan.clean)[:9]}")
    if plan.left and (free := [c for c, x in enumerate(taken(v)) if not x and (c > behind or behind > v.clusters)]):
        must(not any(free[0] in place for place in plan.left), f"what is recorded next begins in {free[0]}, which another file may go on from")
    must(v.kind != "FAT32" or not plan.new or fat.u32(v.get(v.ss, 512), 488) == plan.table[2:].count(0), "the number of free clusters is wrong")
    after = readable(v)
    for name, (data, chain) in before.items():
        as_before = name not in names_now or after.get(name, (0,))[0] == data
        must(as_before or plan.cut & set(chain), f"{name[0]} cannot be read any more")
        must(as_before or not done or not any(e.path == name[0] and done.read(e) == data for e in done.tree()), f"{name[0]} had arrived as a whole, and ends now")
    must(not v.ex or not frees_others(v, plan.new), "whoever deletes a file frees what is another's")
    goes, went, all_taken = freed(v), freed(was), taken(was) if v.ex else table(was)
    for name, (_, chain) in before.items():  # those that lost nothing by the cut
        if all(all_taken[c] for c in chain):
            must(not any(name != e and goes[e] & set(chain) and not went[e] & set(chain) for e in goes.keys() & went.keys()), f"only now it frees {name[0]} to delete another file")
    about_now, rest_now = complaints(v, image)
    def was_bad(p):
        return any(p == a or p.startswith(a + "/") for a in about)
    worse = [p for p in about_now if not was_bad(p)]
    if worse and done:  # the computer has given something new a cluster that an old file had, and both names are there. Before, the checker gave up on the new one
        has = {e.path: {*v.chain(e.start, e.whole, e.size)} - {None} for e in v.tree() if e.start}
        new = [has[e.path] for e in done.tree() if e.path in has and was_bad(e.path)]
        new += old_data(v) if not v.ex else []  # or a folder has it that has arrived in part, and the checker gets there now
        worse = [p for p in worse if not any(has.get(p, set()) & x for x in new)]
    old_names = plan.shared or done and any(b[i:i + v.ss] not in (bytes(v.ss), done.get(done.at(c) + i, v.ss)) for c, b in plan.clean.items() if c not in plan.made for i in range(0, v.size, v.ss))
    must(old_names or not worse and not rest_now - rest, f"the checker finds something new: {worse} {rest_now - rest}")

    if written:  # the power goes in the midst of it: then the rest is done the next time
        at = fat.Volume(copied(was.card))
        in_turn(at, written[:rnd.randrange(len(written))], plan.new, plan.clean)
        again(at, folder)
    for how in f"fails={rnd.randint(1, reads + n)}", f"slow={rnd.choice([30, 100, 300, 1000])}":  # the card fails, or there is no time for all
        at = fat.Volume(copied(was.card))
        in_turn(at, claim(at, folder, how)[-1], plan.new, plan.clean)
        again(at, folder)
    if rnd.random() < .1:
        must(claim(was, folder, "locked=1")[:2] == (0, 0), "a storage that can only be read is read")
    return len(plan.new), not old_names


def again(v, folder):
    """It has been interrupted: the next time all is done"""
    plan = Plan(v)
    in_turn(v, claim(v, folder)[-1], plan.new, plan.clean)
    must(plan.is_done(v), "the next time something else is taken than what should be")


def damaged(v, rnd, folder):
    """Nobody can say what is right there. But it ends, and only what is free is taken"""
    spoil(v, rnd)
    free = {c for c, x in enumerate(taken(v) if v.ex else table(v)) if not x}
    try:
        *_, written = claim(v, folder)
    except AssertionError as e:
        if "it cannot be mounted" in str(e):
            return 0
        raise
    in_turn(v, written, free)
    return len(written)


def case(kind, seed, folder, is_damaged):
    rnd = random.Random(f"{kind} {seed}")
    v = fat.Volume(formatted(kind, folder))
    used_before(v, rnd)
    for _ in range(rnd.randint(1, 4)):
        works(v, rnd)
    must(not v.check(), "the test itself has made a damaged storage")
    w = fat.Volume(copied(v.card))
    works(w, rnd)
    for _ in range(rnd.choice([1, 8, 8, 8])):  # mostly one where there is something to do
        cut_off = fat.Volume(copied(v.card))
        arrives(cut_off, w.card, rnd)
        if Plan(cut_off).new:
            break
    return damaged(cut_off, rnd, folder) if is_damaged else one(cut_off, rnd, folder, w)


# ---------- special ones ----------

SPECIAL = {}


def special(name):
    return lambda f: SPECIAL.setdefault(name, f)


def made(make, mb, folder):
    path = f"{folder}/made"
    with open(path, "wb") as f:
        f.truncate(mb << 20)
    r = sh(*make.split(), path)
    must(not r.returncode, r.stderr)
    return path


def small(make, mb, folder):
    with open(made(make, mb, folder), "rb") as f:
        return fat.Volume(copied(f.read()))


def nothing_taken(v, since):
    """All has arrived but the table and the map: these are as they were"""
    for at, n in ((v.fat_at * v.ss, v.fats * v.fat_len * v.ss), *([(v.at(v.bitmap[0]), v.bitmap[1])] if v.ex else [])):
        v.put(at, since[at:at + n])


MANY_FOLDERS = "more folders in one than there is room for"


@special(MANY_FOLDERS)
def many_folders(folder):
    said = []
    for make, mb in ("mkfs.fat -F 16 -s 16", 140), ("mkfs.exfat -c 128K", 400), ("mkfs.fat -F 16 -s 64", 140):
        v = small(make, mb, folder)
        v.add("/Before.mp3", b"x" * 99)
        v.settle()
        since = copied(v.card)
        v.add("/MANY")
        for i in range(700):
            v.add(f"/MANY/{i}")
            if i % 7 == 0:
                v.add(f"/MANY/{i}/SONG.MP3", b"y" * (v.size + i))
                v.add(f"/MANY/{i}/IN")
                v.add(f"/MANY/{i}/IN/SONG.MP3", b"z" * i)
        links = {} if v.ex else {c: v.fat(c) for c in v.chain(v.find("/MANY")[0])}
        nothing_taken(v, since)
        for c in links:  # that one is known already
            v.fat_set(c, links[c])
        reads = claim(fat.Volume(copied(v.card)), folder, "slow=1")[0]
        must(reads < 3 * 801, f"it reads {reads} times")
        if len(said) < 2:
            said.append(one(v, random.Random(1), folder)[0])
            continue
        plan, turns, new = Plan(v), 0, 1  # to look whether all these large clusters are clean takes longer than it may
        while new and turns < 9:
            *_, new = claim(v, folder, "slow=1")
            in_turn(v, new, plan.new, plan.clean)
            turns += 1
            must(turns > 1 or all(v.fat(e.start) for e in v.tree() if e.size), "the songs do not come first")
        must(plan.is_done(v) and turns in (3, 4), f"{turns} times")
    must(said == [700 + 3 * 100 - 1, 1 + 700 + 4 * 100 - 2], f"{said} clusters were claimed")  # one song is empty, and another one fits in one
    return f", {said} clusters claimed"


@special("more links to and fro than there is room for")
def many_links(folder):
    said = []
    for make, mb in ("mkfs.fat -F 16 -s 4", 24), ("mkfs.fat -F 32 -s 1", 36):
        v = small(make, mb, folder)
        for name, n, turned in ("/BACK.WAV", 7000, True), ("/ON.WAV", 3000, False):
            clusters = v.take(n)
            clusters = clusters[::-1] if turned else [c for two in zip(clusters[:n // 2], clusters[n // 2:]) for c in two]
            v.allot(clusters)
            v.append("", (v.root, False, 0), name[1:-4].ljust(8).encode() + b"WAV" + struct.pack("<BBBHHHHHHHI", 32, 0, 0, 0, 0, 0, clusters[0] >> 16, 0, 33, clusters[0] & 0xFFFF, n * v.size))
            for c in clusters[250::500]:
                v.fat_set(c, 0)
        plan = Plan(v)
        *_, written = claim(v, folder)
        in_turn(v, written, plan.new, plan.clean)
        must(plan.is_done(v) and len(plan.new) == 20, "something else is taken than what should be")
        must(v.kind != "FAT32" or fat.u32(v.get(v.ss, 512), 488) in (plan.table[2:].count(0), 0xFFFFFFFF), "the number of free clusters is wrong")
        said.append(len(written))
    return f", {said} sectors written"


@special("folders deep in each other")
def deep(folder):
    said = []
    for make, mb in ("mkfs.fat -F 32 -s 1", 36), ("mkfs.exfat -c 4K", 32):
        v = small(make, mb, folder)
        v.settle()
        since, path = copied(v.card), ""
        for i in range(45):
            path += f"/{i}"
            v.add(path)
            v.add(path + "/SONG.MP3", b"x" * 99)
        nothing_taken(v, since)
        said.append(one(v, random.Random(1), folder)[0])
    must(said == [63, 63], f"{said} clusters were claimed")  # of the first 31, and what is in them
    return ""


@special("what leads back, or to the same again and again")
def circles(folder):
    for make, mb in ("mkfs.fat -F 32 -s 1", 36), ("mkfs.fat -F 16 -s 64", 140), ("mkfs.exfat -c 32K", 64):
        v, started = small(make, mb, folder), []
        for path in "/A", "/A/B", "/A/B/C":
            started.append(v.add(path))
        v.add("/A/SONG.MP3", b"x" * 99)
        v.add("/A/SONG.MP3", b"y" * 99)  # twice the same name
        v.settle()

        def leads(path, start, attr=16):
            """A name that leads to what is there already, or is not"""
            if v.ex:
                at = v.add(path)
                v.change(next(e for e in v.tree() if e.start == at), start=start)
            else:
                above, name = path.rsplit("/", 1)
                v.append(above, v.find(above), name.ljust(11).encode() + struct.pack("<BBBHHHHHHHI", attr, 0, 0, 0, 0, 0, start >> 16, 0, 33, start & 0xFFFF, 0))
        free = v.take(4)
        for path, start in ("/A/B/UP", started[0]), ("/A/B/ITSELF", started[1]), ("/A/B/C/UP", started[1]), ("/MAIN", v.root), ("/ONE", 1), \
                ("/LAST", v.clusters + 1), ("/OUT", v.clusters + 2), ("/FAR", 0x0FFFFFF0):
            leads(path, start)
        for path in "/FREE1", "/FREE2":  # the same
            leads(path, free[0], 32)
        plan = Plan(v)
        *_, written = claim(v, folder)
        in_turn(v, written, plan.new, plan.clean)
        must(free[0] in plan.new and v.clusters + 1 in plan.new, "what two names lead to is not taken")
        must(plan.is_done(v), "something else is taken than what should be")
        # each name in a folder leads to the next folder, which is full of such names: that has no end
        for a, b in (started[1], started[2]), (started[2], started[0]), (started[0], started[1]):
            path = {started[0]: "/A", started[1]: "/A/B", started[2]: "/A/B/C"}[a]
            for i in range(0 if v.ex else 12 if v.size < 1024 else 300):
                leads(f"{path}/X{i}", b)
        *_, ms, _, written = claim(v, folder)
        must(not written, f"{len(written)} sectors written")
    return ""


@special("links in circles")
def rings(folder):
    for make, mb in ("mkfs.fat -F 32 -s 1", 36), ("mkfs.exfat -c 512", 80):
        for what in "taken", "free", "itself", "itself, free", "the main folder":
            v = small(make, mb, folder)
            v.add("/A")
            start = v.add("/A/SONG.MP3", b"x" * 9 * v.size, scattered=2)
            v.add("/B.MP3", b"y" * 9 * v.size, scattered=2)
            v.settle()
            chain = [v.root, v.root] if "main" in what else v.chain(start)
            v.fat_set(chain[0] if "itself" in what else chain[-1], chain[0])
            for c in chain if v.ex and "free" in what else ():
                v.bit(c, 0)
            may = {c for c in range(2, v.clusters + 2) if not (v.bit(c) if v.ex else v.fat(c))}
            *_, ms, _, written = claim(v, folder)
            in_turn(v, written, may)
            must(ms < 2000, f"{what}: {ms} ms")
            must(bool(written) == (v.ex and "free" in what), f"{what}: {len(written)} sectors are written")
            must(not v.ex or all(v.bit(c) for c in chain[:1]), f"{what}: it is not taken")
    return ""


def in_pieces(v, rnd):
    """For v.take: what is added lies in up to three pieces, with something between them"""
    def take(n, scattered=1):
        out, c = [], v.next_free
        for end in sorted({*rnd.sample(range(1, n + 1), min(n, rnd.randint(0, 2))), n}):
            c += rnd.randint(0, 6)
            while len(out) < end:
                if not v.bit(c):
                    out.append(c)
                c += 1
        v.next_free = c
        return out
    return take


@special("new songs in the places of old ones")
def replaced(folder):
    """Somebody deletes songs, and the new ones come to the same places. So two names may have the same, as one of them is gone for the map, but still there"""
    left = new = 0
    every, other = [*range(12)], [*range(0, 24, 2)]
    for how, old, others, n in (  # where the old song lies, which is gone for the map; the others, and what the map does not know of them; and how many are claimed
            ("", every, [(range(5, 10), [])], 0),
            ("one without a name", every, [(range(5, 7), None), (range(7, 12), [])], 0),
            ("more than there is room for", every, [(range(5, 10), []), *(([i], [i]) for i in range(30, 2030))], 2000),
            ("the old one in pieces", other, [(range(5, 10), [])], 0),
            ("the new one begins elsewhere", every, [([-2, -1, 5, 6, 7], [])], 0),
            ("both in pieces", other, [(range(14, 24, 2), [])], 0),
            ("a third one has all that is free before it", every, [(range(5, 10), []), (range(5), range(5))], 4),
            ("a third one ends where the old one goes on", other, [(range(9, 12), []), ([4, 6, 8], [6, 8])], 1)):
        for kind in "exFAT", "exFAT, small clusters":
            v = fat.Volume(formatted(kind, folder))  # all has arrived but that the old name is gone, and some of the map
            v.add("/Old")
            v.add("/New")
            first = v.take(2)[0] + 2
            v.next_free += 2100

            def put(path, where):
                places = [[first + c for c in where]]
                v.take = lambda n, scattered=1: places.pop() if places else fat.Volume.take(v, n, scattered)
                start = v.add(path, path[-5:-4].encode() * len(where) * v.size)
                del v.take
                return start

            put("/Old/X.MP3", old)
            v.settle()
            song = next(e for e in v.tree() if e.start == first)
            at = v.entry_at(song.parent, 0)
            names_ = v.get(at, v.size)
            remove(v, song)
            v.ends = {}
            for k, (where, free) in enumerate(others):
                if free is None:
                    v.allot([first + c for c in where])
                    continue
                put(f"/New/{k % 10}.MP3" if k < 10 else f"/New/{k}.MP3", where)
                for c in free:
                    v.bit(first + c, 0)
            v.settle()
            v.put(at, names_)
            for c, to in zip(old, old[1:]):  # the old links are there, too
                if old == other and v.fat(first + c) != first + to:
                    v.fat_set(first + c, first + to)
            must(len(Plan(v).left) == 1 and one(v, random.Random(SEED), folder)[0] == n, f"a place that two names have does not stay as it is: {how}")
    for i in range(max(8, CASES // 4)):
        rnd, kind = random.Random(f"replaced {SEED} {i}"), ("exFAT", "exFAT, small clusters")[i % 2]
        v = fat.Volume(formatted(kind, folder))
        for k in range(4):
            v.add(f"/F{k}")
            for n in range(rnd.choice([0, 30])):  # so its names are in more than one sector
                v.add(f"/F{k}/{n}.TXT", b"")
        pieces = rnd.random() < .5
        if pieces:
            v.take = in_pieces(v, rnd)
        for n in range(rnd.randint(8, 24)):
            v.add(f"/F{rnd.randrange(4)}/{n}.MP3", rnd.randbytes(rnd.randint(1, 30 * v.size)))
        v.settle()
        w = fat.Volume(copied(v.card))
        if pieces:
            w.take = in_pieces(w, rnd)
        songs = sorted((e for e in w.tree() if e.size and not e.attr & fat.DIR), key=lambda e: e.start)
        k = rnd.randrange(len(songs))
        for e in {e.start: e for e in songs[k:k + rnd.randint(1, 4)] + rnd.sample(songs, rnd.randint(0, 3))}.values():
            remove(w, e)
        w.ends = {}
        for k in range(rnd.randint(1, 5)):
            n = rnd.randint(1, 30)
            places = [c for c in range(songs[0].start, v.next_free) if not any(w.bit(x) for x in range(c, c + n))]
            w.next_free = rnd.choice(places or [v.next_free])
            w.add(f"/F{rnd.randrange(4)}/new {k}.mp3", rnd.randbytes(n * w.size - rnd.randrange(w.size)))
        w.settle()
        arrives(v, w.card, rnd)
        left += len(Plan(v).left)
        new += one(v, rnd, folder, w)[0]
    return f", {new} clusters claimed, and {left} more places that two names have stay as they are"


@special("no time to write where all of them end")
def no_time(folder):
    """exFAT: behind the last cluster of each of these an old link leads on to what another has. None is taken before it has its end, also if the list is full
    just then, and the power goes before it is looked through once more"""
    v, some = small("mkfs.exfat -c 512", 80, folder), 0
    other = v.add("/BEFORE.WAV", b"x" * 600 * v.size)
    v.add("/A")
    v.bit(v.add("/A/FIRST.MP3", b"x"), 0)
    for i in range(600):
        v.next_free = max(v.next_free, 2000) // 128 * 128 + 130  # each in a sector of the table for itself
        start = v.add(f"/A/{i}.MP3", bytes(2 * v.size), scattered=2)
        v.fat_set(start + 2, other + i)
        v.bit(start, 0)
        v.bit(start + 2, 0)
    v.settle()
    free = {c for c, x in enumerate(taken(v)) if not x}
    for slow in range(1, 9):
        at = fat.Volume(copied(v.card))
        written, last = claim(at, folder, f"slow={slow}")[-1], 0
        for k in range(1, len(written) + 1):
            if k == len(written) or written[k - 1][0] >= at.data_at > written[k][0]:  # after the map it is the table's turn again, or all is done
                in_turn(at, written[last:k], free)
                new, last = {c for c, x in enumerate(taken(at)) if x} & free, k
                must(not frees_others(at, new), f"with a card that is {slow} times as slow, whoever deletes a file frees what is another's")
        some += len(new) < 1201 and table(at) != table(v)
        must(slow > 1 or len(new) == 1201, f"{len(new)} are taken")
    must(some == 7, f"only {some} times there was not enough time")
    return ""


# ---------- how long it takes ----------

class Large(fat.Volume):
    """One of many gigabytes: its table and its map are in memory until all is there. What comes lies in one piece"""

    t = None

    def __init__(self, path):
        super().__init__(fat.Sparse(path))
        self.t = array("I", self.get(self.fat_at * self.ss, (self.clusters + 2) * 4))
        self.map = bytearray(self.get(self.at(self.bitmap[0]), self.bitmap[1])) if self.ex else b""
        self.known = {}
        self.next_free = max(self.chain(self.root)[-1], *(c for c in range(2, 999) if self.ex and self.bit(c)), 2) + 1

    def fat(self, c, copy=0):
        return self.t[c] & 0x0FFFFFFF if self.t else super().fat(c)

    def fat_set(self, c, v):
        self.t[c] = v

    def bit(self, c, v=None):
        at, m = (c - 2) // 8, 1 << (c - 2) % 8
        if v is not None:
            self.map[at] = self.map[at] | m if v else self.map[at] & ~m
        return self.map[at] & m != 0

    def take(self, n, scattered=1):
        self.next_free += n
        return range(self.next_free - n, self.next_free)

    def allot(self, clusters, whole=None):
        if self.ex:
            for c in clusters:
                self.bit(c, 1)
        else:
            self.t[clusters[0]:clusters[-1] + 1] = array("I", [*clusters[1:], 0x0FFFFFFF])
        return self.ex

    def find(self, path):
        if path not in self.known:
            self.known[path] = super().find(path)
        return self.known[path]

    def resize(self, path, size):
        del self.known[path]
        super().resize(path, size)

    def done(self):
        for copy in range(self.fats):
            self.put((self.fat_at + copy * self.fat_len) * self.ss, self.t.tobytes())
        if self.ex:
            self.put(self.at(self.bitmap[0]), self.map)


@special("a card that fails at any moment")
def fails(folder):
    """With the first thing that cannot be read or written it is over: nothing more is asked for, and what was written by then makes nothing worse"""
    runs = 0
    for make, mb in ("mkfs.fat -F 12 -s 8", 8), ("mkfs.fat -F 16 -s 4", 24), ("mkfs.fat -F 32 -s 1", 36), ("mkfs.exfat -c 512", 80):
        v = small(make, mb, folder)
        v.add("/A")
        other, was = v.add("/A/BEFORE.WAV", b"x" * 9 * v.size), copied(v.card)
        v.add("/A/B")
        v.add("/A/C")
        for i in range(3):
            start = v.add(f"/A/B/{i}.MP3", bytes(3 * v.size), scattered=2)
            if v.ex:  # behind its last cluster an old link leads on to what another has
                v.fat_set(start + 4, other + i)
        v.settle()
        if v.ex:
            v.put(v.at(v.bitmap[0]), was[v.at(v.bitmap[0]):v.at(v.bitmap[0]) + v.bitmap[1]])
            own, old = v.add("/A/C/OWN.MP3", bytes(6 * v.size)), v.add("/A/C/OLD.MP3", bytes(9 * v.size))
            for c in *range(own, own + 3), *range(old, old + 9):
                v.bit(c, 0)
            v.next_free = old + 4
            v.add("/A/C/NEW.MP3", bytes(3 * v.size))
            v.next_free = 140000  # in another piece of the map: so that has to be read once more for the others
            far = v.add("/A/B/ZOO.MP3", bytes(2 * v.size), scattered=2)
            v.bit(far, 0)
            v.bit(far + 2, 0)
            v.settle()
        else:
            nothing_taken(v, was)
        plan = Plan(v)
        must(not v.ex or len(plan.left) == 1, "there is no file that has to stay as it is")
        reads, n, *_ = claim(fat.Volume(copied(v.card)), folder)
        for k in range(1, reads + n + 1):
            at = fat.Volume(copied(v.card))
            in_turn(at, claim(at, folder, f"fails={k}")[-1], plan.new, plan.clean)
            runs += 1
    return f", {runs} times"


@special("how long it takes")
def times(folder):
    said = ""
    for what, make, mb in ("a card of 32 GB", "mkfs.fat -F 32 -s 32", 30000), ("one of 64 GB", "mkfs.exfat -c 128K", 60000), \
            ("one of 8 GB, with small clusters", "mkfs.fat -F 32 -s 8", 7600), ("the built-in storage", "mkfs.fat -F 32 -S 1024 -s 32", 2400):
        for files in 200, 2000, 10000:
            v = Large(made(make, mb, folder))
            size = min(5 << 20, (v.clusters - files // 8 - 99) * v.size // files // v.size * v.size)
            for i in range(files):
                if i % 40 == 0:
                    v.add(f"/The artist {i // 40}")
                if i % 10 == 0:
                    v.add(album := f"/The artist {i // 40}/The album {i // 10}")
                last = v.add(f"{album}/{i % 10 + 1:02} The name of the song {i}.mp3", b"", size=size)
                if i >= files - 12:  # of these only the names have arrived
                    n = (size + v.size - 1) // v.size
                    for c in range(last, last + n):
                        v.bit(c, 0) if v.ex else v.fat_set(c, 0)
            v.done()
            v.card.f.close()
            image, log = f"{folder}/made", f"{folder}/log"
            r = sh(f"{HERE}/claim", image, log)
            m = re.match(r"ok (\d+) reads, (\d+) writes, (\d+) ms, \d+ without a look, goes on behind \d+; once more 0 writes; 0 after", r.stdout)
            must(m, r.stdout + r.stderr)
            said += f"\n      {what}, {files} files: {int(m[3]) / 1000:.1f} s, {m[1]} times something is read, {m[2]} times written"
    return said


# ---------- all of them ----------

def tried(job):
    """Returns for each seed how much was done, whether the checker was asked, and what is wrong"""
    what, seeds = job
    out = []
    with tempfile.TemporaryDirectory(prefix="claim-") as folder:
        for seed in seeds:
            try:
                n = SPECIAL[what](folder) if what in SPECIAL else case(what.removeprefix("damaged "), seed, folder, what.startswith("damaged "))
                out.append((seed, *(n if isinstance(n, tuple) else (n, True)), ""))
            except Exception as e:  # noqa: BLE001
                out.append((seed, 0, True, f"{type(e).__name__}: {e}"))
                if os.environ.get("KEEP"):
                    sh("cp", "--sparse=always", f"{folder}/image", f"{os.environ['KEEP']}/{re.sub('[^A-Za-z0-9]+', '-', what)}-{seed}.img")
                if os.environ.get("TRACE"):
                    raise
    return out


def main():
    subprocess.run(["make", "-s", "-C", HERE, "claim"], check=True)
    jobs, bad = int(os.environ.get("JOBS", "4")), 0
    groups = {**{k: max(1, int(CASES * share)) for k, (_, _, share) in KINDS.items()},
              **{f"damaged {k}": max(1, int(CASES * share / 4)) for k, (_, _, share) in KINDS.items()}, **dict.fromkeys(SPECIAL, 1)}
    large = {"FAT32, large", "damaged FAT32, large", MANY_FOLDERS}  # each needs 2.4 GB, as there are several cards of 300 MB at a time: so one after the other
    with ProcessPoolExecutor(max(jobs - 1, 1)) as most, ProcessPoolExecutor(1) as alone:
        running = {}
        for what, n in groups.items():
            if ONLY and not any(o in what.lower() for o in ONLY):
                continue
            seeds = NUMBERS[2:] or [SEED * 100000 + i for i in range(n)]
            pool = alone if what in large and jobs > 1 else most
            running[what] = [pool.submit(tried, (what, seeds[i::8])) for i in range(min(8, len(seeds)))]
        for what, parts in running.items():
            out = [x for p in parts for x in p.result()]
            wrong, had, old = [(x[0], x[3]) for x in out if x[3]], [x[1] for x in out if x[1]], sum(not x[2] for x in out)
            if what in SPECIAL:
                text = "".join(had)
            else:
                did = "sectors written" if what.startswith("damaged") else f"clusters claimed; {old} with old names in new folders"
                text = f": {len(out)} storages, and in {len(had)} of them {sum(had)} {did}"
            if old > len(out) / 8 + 1:
                wrong.append((SEED, f"{old} of {len(out)} are not for the checker"))
            print(f"{'FAIL' if wrong else 'ok  '}  {what}{text}", *(f"\n      {CASES} {s}: {w}" for s, w in wrong[:5]), sep="", flush=True)
            bad += bool(wrong)
    print(f"{bad} FAILED, seed {SEED}" if bad else f"all passed, seed {SEED}")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
