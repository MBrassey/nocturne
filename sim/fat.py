#!/usr/bin/env python3
"""Cards of the test suites: reads, fills and checks FAT12, FAT16, FAT32 and exFAT file systems, written for this from the
specifications and independent of the player's own code.

  fat.py CARD...     lists what is wrong with each

A card is any object that can be read and changed by slices: a bytearray, an mmap, or Sparse(file)."""
import mmap
import os
import struct
import subprocess
import sys
from collections import namedtuple

RDO, HID, SYS, VOL, DIR, ARC = 1, 2, 4, 8, 16, 32
Entry = namedtuple("Entry", "path attr size start whole time place parent")  # whole: exFAT, without a chain in the FAT
TIME = 0x5B216000  # of what is made here


class Sparse:
    """A file of any length as a card, without holding it in memory"""

    def __init__(self, path):
        self.f = open(path, "r+b")

    def __len__(self):
        return self.f.seek(0, 2)

    def __getitem__(self, s):
        self.f.seek(s.start or 0)
        return self.f.read((s.stop if s.stop is not None else len(self)) - (s.start or 0))

    def __setitem__(self, s, b):
        self.f.seek(s.start)
        self.f.write(b)
        self.f.flush()


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def boot_at(card):
    """Where the file system begins, in bytes"""
    b = card[0:512]
    if b[510:512] != b"\x55\xaa":
        return None
    if b[0] in (0xEB, 0xE9) and (b[3:11] == b"EXFAT   " or b[54:57] == b"FAT" or b[82:85] == b"FAT"):
        return 0
    if b[450] == 0xEE:
        h = card[512:1024]
        for i in range(128):
            e = card[u64(h, 72) * 512 + i * 128:u64(h, 72) * 512 + i * 128 + 128]
            v = card[u64(e, 32) * 512:u64(e, 32) * 512 + 512]
            if any(e[:16]) and v[510:512] == b"\x55\xaa" and v[0] in (0xEB, 0xE9):
                return u64(e, 32) * 512
        return None
    return u32(b, 454) * 512 if b[450] else None


def upper(s):
    return "".join(c if len(c.upper()) != 1 else c.upper() for c in s)


class Volume:
    def __init__(self, card):
        self.card, self.base = card, boot_at(card)
        if self.base is None:
            raise ValueError("no file system")
        b = self.boot = bytes(self.get(0, 512))
        self.ex = b[3:11] == b"EXFAT   "
        if self.ex:
            self.ss, self.spc = 1 << b[108], 1 << b[109]
            self.size = self.spc * self.ss
            self.fat_at, self.fat_len, self.data_at = u32(b, 80), u32(b, 84), u32(b, 88)
            self.clusters, self.root, self.fats, self.kind = u32(b, 92), u32(b, 96), b[110], "exFAT"
            self.sectors = u64(b, 72)
            self.bitmap = self.upcase = None
            for e in self.raw_dir(self.root, None):
                if e[0] == 0x81:
                    self.bitmap = u32(e, 20), u64(e, 24)
                if e[0] == 0x82:
                    self.upcase = u32(e, 20), u64(e, 24), u32(e, 4)
                if e[0] == 0 or self.bitmap and self.upcase:
                    break
        else:
            self.ss, self.spc, self.fat_at, self.fats = u16(b, 11), b[13], u16(b, 14), b[16]
            self.root_n = u16(b, 17)
            self.fat_len = u16(b, 22) or u32(b, 36)
            self.sectors = u16(b, 19) or u32(b, 32)
            self.root_at = self.fat_at + self.fats * self.fat_len
            self.data_at = self.root_at + (self.root_n * 32 + self.ss - 1) // self.ss
            self.clusters = (self.sectors - self.data_at) // self.spc
            self.kind = "FAT12" if self.clusters < 4085 else "FAT16" if self.clusters < 65525 else "FAT32"
            self.root = u32(b, 44) if self.kind == "FAT32" else 0
            self.size = self.spc * self.ss
        self.next_free = 2

    # ---- bytes, clusters, tables

    def get(self, at, n):
        return self.card[self.base + at:self.base + at + n]

    def put(self, at, b):
        self.card[self.base + at:self.base + at + len(b)] = b

    def at(self, c):
        return (self.data_at + (c - 2) * self.spc) * self.ss

    def fat(self, c, copy=0):
        o = (self.fat_at + copy * self.fat_len) * self.ss
        if self.kind == "FAT12":
            v = u16(self.get(o + c * 3 // 2, 2), 0)
            v = v >> 4 if c & 1 else v & 0xFFF
            return v + 0x0FFFF000 if v >= 0xFF7 else v
        if self.kind == "FAT16":
            v = u16(self.get(o + c * 2, 2), 0)
            return v + 0x0FFF0000 if v >= 0xFFF7 else v
        v = u32(self.get(o + c * 4, 4), 0)
        return v if self.ex else v & 0x0FFFFFFF

    def fat_set(self, c, v):
        for copy in range(self.fats):
            o = (self.fat_at + copy * self.fat_len) * self.ss
            if self.kind == "FAT12":
                p = o + c * 3 // 2
                w = u16(self.get(p, 2), 0)
                self.put(p, struct.pack("<H", w & 0xF | (v & 0xFFF) << 4 if c & 1 else w & 0xF000 | v & 0xFFF))
            elif self.kind == "FAT16":
                self.put(o + c * 2, struct.pack("<H", v & 0xFFFF))
            else:
                self.put(o + c * 4, struct.pack("<I", v))

    def bit(self, c, v=None):
        o, m = self.at(self.bitmap[0]) + (c - 2) // 8, 1 << (c - 2) % 8  # the bitmap is in one piece on every card here
        b = self.get(o, 1)[0]
        if v is not None:
            self.put(o, bytes([b | m if v else b & ~m]))
        return b & m != 0

    def chain(self, start, whole=False, size=0):
        """The clusters of a file; a broken chain ends in None"""
        if whole:
            n = (size + self.size - 1) // self.size
            return list(range(start, start + n)) if start >= 2 and start + n <= self.clusters + 2 else [None]
        out, seen, c = [], set(), start
        while 2 <= c < self.clusters + 2:
            if c in seen:
                return out + [None]
            seen.add(c)
            out.append(c)
            c = self.fat(c)
        return out if out and c >= 0x0FFFFFF8 else out + [None]

    # ---- folders

    def raw_dir(self, start, size, whole=False):
        """The 32 bytes of each entry; size: only so many"""
        if start == 0 and not self.ex:
            b = self.get(self.root_at * self.ss, self.root_n * 32)
            for i in range(0, len(b), 32):
                yield b[i:i + 32]
            return
        n = 0
        for c in self.chain(start, whole, size or 0):
            if c is None:
                return
            b = self.get(self.at(c), self.size)
            for i in range(0, len(b), 32):
                if size is not None and n >= size:
                    return
                n += 32
                yield b[i:i + 32]

    def entry_at(self, parent, place):
        """Where on the card an entry is; parent: start, whole and size of its folder"""
        start, whole, size = parent
        if start == 0 and not self.ex:
            return self.root_at * self.ss + place
        return self.at(self.chain(start, whole, size)[place // self.size]) + place % self.size

    def blank(self, parent, at):
        """Is there nothing behind the end of a folder? Else it would come to light as soon as the folder grows"""
        start, whole, size = parent
        if start == 0 and not self.ex:
            parts = [(self.root_at * self.ss + at, self.root_n * 32 - at)]
        else:
            skip = [(c, max(at - i * self.size, 0)) for i, c in enumerate(self.chain(start, whole, size or 0)) if c]
            parts = [(self.at(c) + n, self.size - n) for c, n in skip if n < self.size]
        return all(self.get(o, n) == bytes(n) for o, n in parts)

    def folder(self, path, parent, wrong):
        """What is in it. parent: its start, whole, size"""
        start, whole, size = parent
        long, sets, at = [], [], -32
        for e in self.raw_dir(start, size if self.ex and path else None, whole):
            at += 32
            if e[0] == 0:
                if long:
                    wrong.append(f"{path}/: part of a long name at the end")
                if not self.blank(parent, at):
                    wrong.append(f"{path}/: something behind its end")
                return
            if self.ex:
                if sets:
                    sets.append(e)
                    if len(sets) <= sets[0][1]:
                        continue
                    a, s, names = sets[0], sets[1], sets[2:]
                    whole_set, sets = b"".join(sets), []
                    if s[0] != 0xC0 or any(x[0] != 0xC1 for x in names):
                        wrong.append(f"{path}/: a damaged entry")
                        continue
                    name = b"".join(x[2:] for x in names)[:s[3] * 2].decode("utf-16-le", "surrogatepass")
                    c = 0
                    for i, x in enumerate(whole_set):
                        if i not in (2, 3):
                            c = ((c << 15 | c >> 1) + x) & 0xFFFF
                    if c != u16(a, 2):
                        wrong.append(f"{path}/{name}: checksum")
                    if name_hash(name) != u16(s, 4):
                        wrong.append(f"{path}/{name}: hash of the name")
                    if u64(s, 8) > u64(s, 24):
                        wrong.append(f"{path}/{name}: valid size")
                    yield Entry(f"{path}/{name}", a[4], u64(s, 24), u32(s, 20), bool(s[1] & 2), u32(a, 12), at - 32 * (1 + len(names)), parent)
                elif e[0] == 0x85:
                    sets = [e]
                continue
            if e[0] == 0xE5 or e[11] & VOL and e[11] & 0x3F != 0x0F:  # a label; or 0xFF everywhere, and that is nothing at all
                if long:
                    wrong.append(f"{path}/: part of a long name")
                long = []
                continue
            if e[11] & 0x3F == 0x0F:
                long.insert(0, e)
                continue
            total = 0
            for x in e[:11]:
                total = ((total & 1) << 7 | total >> 1) + x & 0xFF
            name = b"".join(x[1:11] + x[14:26] + x[28:32] for x in long).decode("utf-16-le", "surrogatepass").split("\0")[0]
            if long and (any(x[13] != total for x in long) or [x[0] & 0x3F for x in long] != list(range(1, len(long) + 1)) or not long[-1][0] & 0x40):
                wrong.append(f"{path}/{name}: a long name that belongs to nothing")
                name = ""
            if not name:
                s = bytes([0xE5]) + e[1:11] if e[0] == 5 else e[:11]
                body, end = s[:8].decode("cp437").rstrip(), s[8:].decode("cp437").rstrip()
                name = (body.lower() if e[12] & 8 else body) + ("." + (end.lower() if e[12] & 16 else end) if end else "")
            first = at - 32 * len(long)
            long = []
            if name in (".", ".."):
                there = u16(e, 20) << 16 | u16(e, 26)
                self.dots.setdefault(path, {})[name] = there
                continue
            yield Entry(f"{path}/{name}", e[11], u32(e, 28), u16(e, 20) << 16 | u16(e, 26), False, u32(e, 22), first, parent)

    def tree(self, wrong=None):
        """Every file and folder, in the order they are found"""
        self.dots, wrong = {}, [] if wrong is None else wrong
        todo, seen, out = [("", (self.root, False, 0))], {self.root}, []
        while todo:
            path, parent = todo.pop()
            for e in self.folder(path, parent, wrong):
                out.append(e)
                if e.attr & DIR:
                    if e.start in seen:
                        wrong.append(f"{e.path}: its folder is there twice")
                        continue
                    seen.add(e.start)
                    todo.append((e.path, (e.start, e.whole, e.size)))
        return out

    def read(self, e, limit=None):
        left, out = e.size if limit is None else min(limit, e.size), []
        for c in self.chain(e.start, e.whole, e.size) if e.size else ():
            if left <= 0 or c is None:
                break
            out.append(bytes(self.get(self.at(c), min(left, self.size))))
            left -= self.size
        return b"".join(out)

    def files(self):
        """Path: contents, None for a folder"""
        return {e.path: None if e.attr & DIR else self.read(e) for e in self.tree()}

    def label(self):
        for e in self.raw_dir(self.root, None):
            if e[0] == 0:
                break
            if self.ex and e[0] == 0x83:
                return e[2:2 + 2 * e[1]].decode("utf-16-le")
            if not self.ex and e[0] != 0xE5 and e[11] & 0x1F == VOL:
                return e[:11].decode("cp437").rstrip()
        return ""

    # ---- is all as it should be?

    def check(self):
        wrong, owner = [], {}
        self.boot = bytes(self.get(0, 512))
        entries = self.tree(wrong)

        def take(path, clusters, need):
            if None in clusters:
                wrong.append(f"{path}: its chain is broken after {len(clusters) - 1}")
                clusters = clusters[:-1]
            if need is not None and len(clusters) != need and not (self.longer and len(clusters) > need):
                wrong.append(f"{path}: {len(clusters)} clusters instead of {need}")
            for c in clusters:
                if c in owner:
                    wrong.append(f"{path}: cluster {c} belongs to {owner[c]}, too")
                    return
                owner[c] = path

        if self.root:
            take("/", self.chain(self.root), None)
        if self.ex:
            take("(bitmap)", self.chain(self.bitmap[0]), None)
            take("(letters)", self.chain(self.upcase[0]), None)
        for e in entries:
            need = (e.size + self.size - 1) // self.size
            if e.attr & DIR and not self.ex:
                take(e.path, self.chain(e.start), None)
                if e.size:
                    wrong.append(f"{e.path}: a folder with a size")
                up = self.dots.get(e.path, {})
                if up != {".": e.start, "..": 0 if e.parent[0] == self.root else e.parent[0]}:
                    wrong.append(f"{e.path}: it says itself that it is at {up}")
            elif need or e.start:
                take(e.path, self.chain(e.start, e.whole, e.size) if e.start else [], need)
        nobodys, worn = [], 0  # worn: marked as bad
        if self.ex:
            b = self.get(self.at(self.bitmap[0]), self.bitmap[1])
            table = memoryview(bytes(self.get(self.fat_at * self.ss, (self.clusters + 2) * 4))).cast("I")
            for i, x in enumerate(b):
                if x or any(c in owner for c in range(i * 8 + 2, i * 8 + 10)):
                    for k in range(8):
                        c = i * 8 + k + 2
                        if c < self.clusters + 2 and (x >> k & 1) != (c in owner):
                            worn += x >> k & 1 and table[c] == 0xFFFFFFF7
                            if x >> k & 1 and table[c] != 0xFFFFFFF7:
                                nobodys.append(c)
                            if not x >> k & 1:
                                wrong.append(f"{owner[c]}: cluster {c} is marked free")
            b = self.get(0, 24 * self.ss)
            for half in (0, 12):
                c = 0
                for i in range(11 * self.ss):
                    if i not in (106, 107, 112):
                        c = ((c << 31 | c >> 1) + b[half * self.ss + i]) & 0xFFFFFFFF
                if b[(half + 11) * self.ss:(half + 12) * self.ss] != struct.pack("<I", c) * (self.ss // 4):
                    wrong.append("checksum of the boot region")
            c, t = 0, self.get(self.at(self.upcase[0]), self.upcase[1])
            for x in t:
                c = ((c << 31 | c >> 1) + x) & 0xFFFFFFFF
            if c != self.upcase[2]:
                wrong.append("checksum of the letters")
            free = self.clusters - len(owner) - len(nobodys) - worn
            percent = (len(owner) + worn) * 100 // self.clusters
            if self.boot[112] != 0xFF and self.boot[112] != percent and self.strict:
                wrong.append(f"in use: {self.boot[112]} % instead of {percent}")
        else:
            o, n = self.fat_at * self.ss, self.fat_len * self.ss
            first = self.get(o, n)
            for copy in range(1, self.fats):
                if self.get(o + copy * n, n) != first:
                    wrong.append("the two tables differ")
            if self.kind == "FAT12":
                used = [c for c in range(2, self.clusters + 2) if self.fat(c)]
                bad = {c for c in used if self.fat(c) == 0x0FFFFFF7}
            else:
                w = memoryview(bytes(first)).cast("H" if self.kind == "FAT16" else "I")
                used = [c for c, v in enumerate(w[:self.clusters + 2]) if v and c > 1]
                bad = {c for c in used if w[c] == (0xFFF7 if self.kind == "FAT16" else 0x0FFFFFF7)}
            nobodys = [c for c in used if c not in owner and c not in bad]
            free = self.clusters - len(used)
            if self.kind == "FAT32":
                b = self.get(self.ss, 512)
                if u32(b, 488) != 0xFFFFFFFF and u32(b, 488) != free and self.strict:
                    wrong.append(f"free: {u32(b, 488)} instead of {free}")
        self.free, self.nobodys = free, nobodys
        if nobodys:
            wrong.append(f"{len(nobodys)} clusters belong to nothing")
        return wrong

    strict = True  # the number of free clusters noted on the card counts, too
    longer = False  # a file may have more clusters than it needs

    # ---- filling a card

    def take(self, n, scattered=1):
        """n free clusters, or None; scattered: only every so-manieth"""
        out, c = [], self.next_free
        while len(out) < n:
            if c >= self.clusters + 2:
                raise ValueError("full")
            if not (self.bit(c) if self.ex else self.fat(c)):
                out.append(c)
                c += scattered - 1
            c += 1
        self.next_free = c
        return out

    def allot(self, clusters, whole=None):
        """Links them; whether they need no chain"""
        whole = self.ex and clusters == list(range(clusters[0], clusters[0] + len(clusters))) if whole is None else whole
        for i, c in enumerate(clusters):
            if self.ex:
                self.bit(c, 1)
            if not whole:
                self.fat_set(c, clusters[i + 1] if i + 1 < len(clusters) else 0xFFFFFFFF if self.ex else 0x0FFFFFFF)
        return whole

    def leave(self, gap):
        """Marks all free clusters as bad but every gap-th: whatever is written there lies in as many pieces as possible"""
        step = {"FAT12": 0, "FAT16": 2}.get(self.kind, 4)
        size = (self.clusters + 2) * step
        table = bytearray(self.get(self.fat_at * self.ss, size))
        for c in range(2, self.clusters + 2):
            if c % gap and not (self.bit(c) if self.ex else self.fat(c)):
                if self.ex:
                    self.bit(c, 1)
                if step:
                    table[c * step:c * step + step] = (0xFFF7 if step == 2 else 0xFFFFFFF7 if self.ex else 0x0FFFFFF7).to_bytes(step, "little")
                else:
                    self.fat_set(c, 0xFF7)
        for copy in range(self.fats if step else 0):
            self.put((self.fat_at + copy * self.fat_len) * self.ss, table)

    def remains(self, length=3 << 20):
        """What is free has been used before, as on any card: here and there it holds entries of an old folder"""
        old = (b"OLD     TXT " + bytes(14) + b"\x05\0\x64\0\0\0") * 16
        places = range(0, self.size, 512) if self.size <= 4096 else (0, 4096, self.size // 2, self.size - 512)
        for c in {2, self.next_free}:
            n = max(length // self.size, 200)
            while n and c < self.clusters + 2:
                if not (self.bit(c) if self.ex else self.fat(c)):
                    for i in places:
                        self.put(self.at(c) + i, old)
                    n -= 1
                c += 1

    def find(self, path):
        """start, whole, size of a folder"""
        if path in ("", "/"):
            return self.root, False, 0
        up = self.find(path.rsplit("/", 1)[0])
        for e in self.folder(path.rsplit("/", 1)[0], up, []):
            if upper(e.path) == upper(path):
                return e.start, e.whole, e.size
        raise KeyError(path)

    dots = {}

    def add(self, path, data=None, attr=None, time=TIME, scattered=1, size=None, twin=False):
        """Puts a file there; data None: a folder; size: a file of that length, with only `data` in its first clusters"""
        folder, name = path.rsplit("/", 1)
        parent = self.find(folder)
        start = whole = 0
        length = 0 if data is None else size or len(data)
        n = 1 if data is None else (length + self.size - 1) // self.size
        if n:
            clusters = self.take(n, scattered)
            whole, start = self.allot(clusters), clusters[0]
            for i, c in enumerate(clusters):
                part = bytes(self.size) if data is None else data[i * self.size:(i + 1) * self.size]
                if part or size is None:
                    self.put(self.at(c), part.ljust(self.size, b"\0") if size is None else part)
                else:
                    break
        attr = (DIR if data is None else ARC) if attr is None else attr
        if self.ex:
            raw = name.encode("utf-16-le", "surrogatepass")
            names = [bytes([0xC1, 0]) + raw[i:i + 30].ljust(30, b"\0") for i in range(0, len(raw), 30)]
            length = self.size if data is None else length
            b = bytearray(struct.pack("<BBHHHIIIBBBBB7x", 0x85, 1 + len(names), 0, attr, 0, time, time, 0, 0, 0, 0, 0, 0)
                          + struct.pack("<BBBBHHQIIQ", 0xC0, 1 | whole * 2 if start else 1, 0, len(raw) // 2, name_hash(name), 0, length, 0, start, length) + b"".join(names))
            c = 0
            for i, x in enumerate(b):
                if i not in (2, 3):
                    c = ((c << 15 | c >> 1) + x) & 0xFFFF
            b[2:4] = struct.pack("<H", c)
        else:
            if data is None:
                dot = struct.pack("<11sBBBHHHHHHHI", b".", DIR, 0, 0, 0, 0, 0, start >> 16, time & 0xFFFF, time >> 16, start & 0xFFFF, 0).replace(b".\0\0\0\0\0\0\0\0\0\0", b".          ")
                up = 0 if parent[0] == self.root else parent[0]
                dotdot = b".." + dot[2:20] + struct.pack("<H", up >> 16) + dot[22:26] + struct.pack("<H", up & 0xFFFF) + dot[28:]
                self.put(self.at(start), dot + dotdot)
            short, long = self.short_name(name, parent, twin)
            b = b""
            if long:
                total = 0
                for x in short:
                    total = ((total & 1) << 7 | total >> 1) + x & 0xFF
                raw = name.encode("utf-16-le", "surrogatepass")
                raw += b"\0\0" if len(raw) % 26 else b""
                raw += b"\xff" * (-len(raw) % 26)
                k = len(raw) // 26
                for i in range(k, 0, -1):
                    p = raw[(i - 1) * 26:i * 26]
                    b += bytes([i | 0x40 * (i == k)]) + p[:10] + bytes([0x0F, 0, total]) + p[10:22] + b"\0\0" + p[22:]
            b += short + struct.pack("<BBBHHHHHHHI", attr, 0, 0, 0, 0, 0, start >> 16, time & 0xFFFF, time >> 16, start & 0xFFFF, 0 if data is None else length)
        self.append(folder, parent, bytes(b))
        return start

    def short_name(self, name, parent, twin):
        body, dot, end = name.rpartition(".") if "." in name[1:] else (name, "", "")
        plain = lambda s: all(c.isascii() and (c.isalnum() or c in "!#$%&'()-@^_`{}~") for c in s)
        if plain(body) and plain(end) and 0 < len(body) <= 8 and len(end) <= 3 and name == name.upper() and not twin:
            return (body.ljust(8) + end.ljust(3)).encode(), False
        self.count = getattr(self, "count", 0) + 1
        keep = "".join(c for c in body.upper() if plain(c))[:2] or "X"
        return (f"{keep}{self.count:04X}~1".ljust(8) + "".join(c for c in end.upper() if plain(c))[:3].ljust(3)).encode(), True

    def append(self, folder, parent, b):
        """An entry at the end of a folder, which grows if need be"""
        start, whole, size = parent
        known = self.ends = getattr(self, "ends", {})
        at = known.get(start)
        if at is None:
            at = 0
            for e in self.raw_dir(start, size if self.ex and folder else None, whole):
                if e[0] == 0:
                    break
                at += 32
        chain = self.chain(start, whole, size) if start else []
        while start and at + len(b) >= len(chain) * self.size:
            new = self.take(1)[0]
            self.put(self.at(new), bytes(self.size))
            if self.ex:
                self.bit(new, 1)
                if whole:  # from now on with a chain
                    for i, c in enumerate(chain[:-1]):
                        self.fat_set(c, chain[i + 1])
            self.fat_set(chain[-1], new)
            self.fat_set(new, 0xFFFFFFFF if self.ex else 0x0FFFFFFF)
            chain.append(new)
            if self.ex and folder:
                self.resize(folder, len(chain) * self.size)
                whole = False
        for i in range(0, len(b), 32):
            self.put(self.entry_at((start, False, 0) if start else parent, at + i) if not start else self.at(chain[(at + i) // self.size]) + (at + i) % self.size, b[i:i + 32])
        known[start] = at + len(b)

    def resize(self, path, size):
        """exFAT: a folder that has grown, with a chain"""
        up = path.rsplit("/", 1)[0]
        for e in self.folder(up, self.find(up), []):
            if e.path == path:
                self.change(e, flags=1, size=size)

    def change(self, e, attr=None, flags=None, size=None, start=None, rename=None):
        """Changes the entry in place. rename: as many letters as before; for FAT only a long name"""
        if not self.ex:
            p, at = self.entry_at(e.parent, e.place), e.place
            while self.get(p, 32)[11] & 0x3F == 0x0F:
                if rename is not None:
                    b, raw = bytearray(self.get(p, 32)), rename.encode("utf-16-le")
                    i = (b[0] & 0x3F) - 1
                    part = raw[i * 26:i * 26 + 26]
                    old = bytes(b[1:11] + b[14:26] + b[28:32])
                    part = part + old[len(part):]
                    b[1:11], b[14:26], b[28:32] = part[:10], part[10:22], part[22:]
                    self.put(p, b)
                at += 32
                p = self.entry_at(e.parent, at)
            b = bytearray(self.get(p, 32))
            if attr is not None:
                b[11] = attr
            if size is not None:
                b[28:32] = struct.pack("<I", size)
            if start is not None:
                b[20:22], b[26:28] = struct.pack("<H", start >> 16), struct.pack("<H", start & 0xFFFF)
            self.put(p, b)
            return
        n = 1 + self.get(self.entry_at(e.parent, e.place), 2)[1]
        spots = [self.entry_at(e.parent, e.place + 32 * i) for i in range(n)]
        b = bytearray(b"".join(self.get(p, 32) for p in spots))
        if attr is not None:
            b[4] = attr
        if flags is not None:
            b[33] = flags
        if size is not None:
            b[40:48] = b[56:64] = struct.pack("<Q", size)
        if start is not None:
            b[52:56] = struct.pack("<I", start)
        if rename is not None:
            raw = rename.encode("utf-16-le")
            for i in range(0, len(raw), 30):
                b[64 + i // 30 * 32 + 2:64 + i // 30 * 32 + 2 + len(raw[i:i + 30])] = raw[i:i + 30]
            b[36:38] = struct.pack("<H", name_hash(rename))
        c = 0
        for i, x in enumerate(b):
            if i not in (2, 3):
                c = ((c << 15 | c >> 1) + x) & 0xFFFF
        b[2:4] = struct.pack("<H", c)
        for i, p in enumerate(spots):
            self.put(p, b[i * 32:i * 32 + 32])

    def settle(self):
        """Notes the number of free clusters, after filling"""
        self.strict = False
        self.check()
        self.strict = True
        if self.kind == "FAT32":
            self.put(self.ss + 488, struct.pack("<II", self.free, max(2, self.next_free - 1)))
        if self.ex:
            self.put(112, bytes([(self.clusters - self.free) * 100 // self.clusters]))


def name_hash(name):
    h = 0
    for x in upper(name).encode("utf-16-le", "surrogatepass"):
        h = ((h << 15 | h >> 1) + x) & 0xFFFF
    return h


def opened(path):
    """A card in a file, mapped into memory"""
    with open(path, "r+b") as f:
        return mmap.mmap(f.fileno(), 0)


def copy(folder, image):
    """All that is in a folder of this computer, onto a card without partitions, by mtools. In the order of the names, which mcopy -s
    leaves to the computer: with the places on the card the times change."""
    def tool(name, *a):
        subprocess.run([name, "-i", image, *a], check=True, stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env={**os.environ, "MTOOLS_SKIP_CHECK": "1"})
    for d in [folder, *sorted(d for d in folder.rglob("*") if d.is_dir())]:
        to = f"::/{d.relative_to(folder)}"
        if d != folder:
            tool("mmd", to)
        if files := sorted(f for f in d.iterdir() if f.is_file()):
            tool("mcopy", *files, to)


if __name__ == "__main__":
    bad = 0
    for path in sys.argv[1:]:
        try:
            v = Volume(Sparse(path))
            wrong = v.check()
            print(f"{path}: {v.kind}, {v.clusters} clusters of {v.size} bytes, {v.free} free, {len(v.tree())} files and folders")
        except ValueError as e:
            wrong = [str(e)]
        for w in wrong:
            print("  " + w)
        bad += bool(wrong)
    sys.exit(bad > 0)
