#!/usr/bin/env python3
"""What the player's own storage has twice: the tables of its files, and its first page, which has a copy in the next one (disk_twin() in os/src/diskio.c,
own_storage() in os/src/shell/startup.c). Pages that cannot be read any more: songs sound as before, and what is saved there puts them in order again.
And what is there only once: a lost part of a folder.
twins_test.py [part of a name]..."""
import struct
import subprocess

import drive_test as cable
import fat
import files_test as F
from files_test import CARD, OWN, Pilot, Run, TO_FILES, check, expected, fill
from rename_test import tones
from rows import RECORDER

F.CHECKS.clear()  # only those from here on
PAGE, KB = 16384, 1024
READS, WRITES = {"BUILTIN_WRITE": ""}, {"BUILTIN_WRITE": "0"}  # a version that never writes to this storage, and one that does
ALBUM = tones(40, *(f"/Music/Album/{i}.wav" for i in range(1, 6)), hz=16000)  # 1.2 MB each
FILES = {"/Music": None, "/Music/Album": None, "/REC": None, **ALBUM}
LISTEN = "wait:3500,play,wait:400,play,wait:400,play,wait:1000,expect:screen=100,"
ALL_OF_IT = LISTEN + "wait:230000,expect:quiet,"
RECORD = "wait:3500,down,wait:120,down,wait:120," + RECORDER + "wait:1300,expect:screen=12,play,wait:4000,play,wait:3000,back,wait:800,"


def disk(path, reserved=134, cluster=1024, mb=80):
    """As the maker's program lays it out: sectors of 1 KB, 134 of them in front of the tables. But with small clusters, so that few songs fill many pages of a table"""
    with open(path, "wb") as f:
        f.truncate(mb << 20)
    r = subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", "-s", str(cluster // 1024), "-R", str(reserved), path], capture_output=True, text=True)
    assert not r.returncode, r.stdout + r.stderr
    return fat.Volume(fat.opened(path))


def start(d, **how):
    r = Run(d, None, lambda p: disk(p, **how))
    fill(r.v[OWN], FILES, scattered=6)
    return r


def pages(v, clusters, copy):
    """Those in which one of the tables has these clusters"""
    at = (v.fat_at + copy * v.fat_len) * v.ss
    return sorted({(at + 4 * c) // PAGE for c in clusters})


def in_use(v):
    return [c for c in range(2, v.clusters + 2) if v.fat(c)]


def gone(*which):
    return "".join(f"gone:{p}," for p in which)


def page(r, n):
    with open(r.own, "rb") as f:
        f.seek(n * PAGE)
        return f.read(PAGE)


def sound(r, steps, **env):
    """All that was heard"""
    r.go(steps, PCM=r.own + ".pcm", **env)
    with open(r.own + ".pcm", "rb") as f:
        return f.read()


def both_ways(v):
    """Pages of one table and of the other that cannot be read at the same time, as no two of them are twins. Each page of both is in one of these"""
    used = in_use(v)
    first, second = pages(v, used, 0), pages(v, used, 1)
    return first, second, [p for p in first if p % 2] + [q for q in second if all(p % 2 == 0 for p in pages(v, [c for c in used if q in pages(v, [c], 1)], 0))]


# ---- the tables

@check("songs, and places in the tables that cannot be read")
def songs(d):
    r = start(d)
    kept = r.keep()
    for env in READS, WRITES:
        want = sound(r, ALL_OF_IT, **env)
        assert len(want) > 200 * 16000 * 4, len(want)
        r.back(kept)
        ways = both_ways(r.v[OWN])
        assert len(ways[0]) > 2, ways
        for which in ways:
            assert sound(r, gone(*which) + ALL_OF_IT, **env) == want, f"{which}: it does not sound the same"
            r.back(kept)
    return f"pages {ways}"


@check("something is saved where a page cannot be read")
def saved(d):
    """A recording: the rest of the page comes from the other table. Both are in order then, and the same"""
    r = start(d)

    def taken():
        """The clusters that the recording gets"""
        kept, used = r.keep(), set(in_use(r.v[OWN]))
        r.go(RECORD, **WRITES)
        new = [c for c in in_use(fat.Volume(r.v[OWN].card)) if c not in used]
        r.back(kept)
        return new, kept
    new, _ = taken()
    v = r.v[OWN]
    v.next_free = new[0] - 200  # the other sectors of that page are not empty either
    fill(v, {"/Music/Before.wav": ALBUM["/Music/Album/1.wav"][:150000]})
    files = r.files()[OWN]
    new, kept = taken()
    both = pages(v, new, 0), pages(v, new, 1)
    assert len(both[0]) == 1 and {new[0] - 200} <= set(in_use(r.v[OWN])) and both[0] == pages(v, [new[0] - 200], 0), (new[0], both)
    n = 0
    for which in both:
        r.go(gone(*which) + RECORD, **WRITES)
        r.check()
        now = r.files()[OWN]
        new = now.keys() - files.keys()
        assert len(new) == 1 and all(now[p] == c for p, c in files.items()), new
        assert len(now[new.pop()]) > 30000
        r.back(kept)
        n += len(which)
    return f"{n} pages"


@check("everything is deleted, and no page of a table can be read")
def deleted(d):
    """of the first one, or of the second"""
    r = start(d)
    kept, files = r.keep(), r.files()
    job = "delete", OWN, "/Music/Album"
    for copy in 0, 1:
        which = pages(r.v[OWN], in_use(r.v[OWN]), copy)
        r.go(gone(*which) + TO_FILES + Pilot(*files).do(*job), **WRITES)
        r.check(expected(files, *job))
        r.back(kept)


# ---- what is there only once

@check("a part of a folder is lost")
def folder(d):
    """What reads as 0xFF there is no file. All others are shown, play, and can be copied; and the folder can be deleted"""
    for kind in "fat16", "fat32":
        r = Run(d, lambda p: F.make(p, kind, 20 if kind == "fat16" else 70, None, 512, 2048), "own")
        names = [f"/Music/Album/{i:02} {'a long name, ' * 3}.wav" for i in range(60)]  # five entries of 32 bytes each
        fill(r.v[CARD], {"/Music": None, "/Music/Album": None, **dict.fromkeys(names, ALBUM["/Music/Album/1.wav"][:40000])})
        v = r.v[CARD]
        e = next(e for e in v.tree() if e.path == "/Music/Album")
        whole = v.chain(e.start)
        assert len(whole) * v.size >= 9600 and v.size <= 2048, (len(whole), v.size)
        lost = whole[len(whole) // 2]
        v.put(v.at(lost), b"\xff" * v.size)
        files = r.files()
        left = [p for p in files[CARD] if p.startswith("/Music/Album/")]  # one has lost its long name
        assert 30 < len(left) < 60 and len(set(left) - set(names)) < 2, sorted(files[CARD])
        keep = r.keep()
        r.go(LISTEN + f"expect:nent={len(left)},")
        r.back(keep)
        job = "copy", CARD, "/Music/Album", OWN, "/"
        r.go(TO_FILES + Pilot(*files).do(*job))
        assert {p: c for p, c in r.files()[OWN].items() if p.startswith("/Album/")} == {p[6:]: files[CARD][p] for p in left}
        r.back(keep)
        job = "delete", CARD, "/Music/Album"
        r.go(TO_FILES + Pilot(*files).do(*job))
        assert set(r.files()[CARD]) == {"/Music"}, r.files()[CARD].keys()


# ---- the first page

def is_copy(r):
    """Is the second page a copy of the first? All but the number of free clusters, which is not there"""
    a, b = page(r, 0), page(r, 1)
    return a[:KB] == b[:KB] and not any(b[KB:2 * KB]) and a[2 * KB:] == b[2 * KB:]


def saves(r, steps, **env):
    """The sectors in front of the tables that are written"""
    log = r.own + ".log"
    open(log, "wb").close()
    r.go(steps, NANDLOG=log, **env)
    with open(log, "rb") as f:
        at = [struct.unpack("<I", b[:4])[0] for b in iter(lambda: f.read(516), b"")]
    return sorted(s for s in at if s < 268)


@check("the copy of the first page")
def copy(d):
    """It is made once, and again when the layout is another one; never by a version that does not write, nor where there is no room, or something else"""
    r = start(d)
    empty = r.keep()
    assert not saves(r, "wait:3500,", **READS) and not any(page(r, 1))
    assert saves(r, "wait:3500,", **WRITES) == list(range(32, 64)) and is_copy(r)
    r.check()
    assert not saves(r, "wait:3500,", **WRITES), "it is made again"
    old = page(r, 1)
    r.v[OWN] = disk(r.own, cluster=512 * 2, mb=90)
    with open(r.own, "r+b") as f:
        f.seek(PAGE), f.write(old)
    assert saves(r, "wait:3500,", **WRITES) == list(range(32, 64)) and is_copy(r) and page(r, 1)[:64] != old[:64]
    r.back(empty)
    with open(r.own, "r+b") as f:
        f.seek(PAGE + 5000), f.write(b"x")
    was = page(r, 1)
    assert not saves(r, "wait:3500,", **WRITES) and page(r, 1) == was, "somebody else's"
    r.back(empty)
    r.go(gone(1) + "wait:3500,", **WRITES)
    assert is_copy(r), "one that cannot be read is not replaced"
    for reserved in 16, 32:  # the tables, or the sector for the note of Files, lie where the copy would be
        r = start(d, reserved=reserved)
        files = r.files()
        assert not [s for s in saves(r, LISTEN + "wait:3000,", **WRITES) if 32 <= s < 2 * reserved]
        r.check(files)


@check("the first page cannot be read")
def first(d):
    r = start(d)
    want = sound(r, ALL_OF_IT, **READS)
    r.go("wait:3500,", **WRITES)
    assert is_copy(r)
    kept, files = r.keep(), r.files()
    assert sound(r, gone(0) + ALL_OF_IT, **READS) == want
    r.back(kept)
    r.go(gone(0) + RECORD, **WRITES)
    r.check()  # also how many clusters are free
    now = r.files()[OWN]
    assert all(now[p] == c for p, c in files[OWN].items()) and len(now) == len(files[OWN]) + 1
    assert is_copy(r)


@check("the first page cannot be read, and there is no copy")
def lost(d):
    """Nothing can be done, and nothing is"""
    r = start(d)
    with open(r.own, "r+b") as f:
        f.write(bytes(range(256)) * 64)
    was = [page(r, n) for n in range(40)]
    assert not saves(r, gone(0) + "wait:3500,play,wait:1000,expect:nent=0,back,wait:500," + RECORD[10:], **WRITES)
    assert [page(r, n) for n in range(1, 40)] == was[1:]


# ---- a computer

@check("a computer copies songs, and places in the tables cannot be read")
def computer(d):
    cable.prepare(d)
    v = fat.Volume(fat.opened(f"{d}/own.img"))
    for table in 0, 1:
        bad = (v.fat_at + table * v.fat_len) * v.ss // PAGE
        wrong = cable.run(f"table {table}", d, gone(bad) + cable.READY + cable.OWN + cable.EJECT + cable.OUT + cable.MUSIC, "own", more={**cable.ONLY, "BUILTIN_WRITE": "0"})
        assert not wrong, f"page {bad}: {wrong}"


if __name__ == "__main__":
    import sys
    F.main(sys.argv[1:], "twins.")
