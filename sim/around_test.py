#!/usr/bin/env python3
"""What follows a song is looked up beside it, piece by piece (around_on() in library.c). Here Next, Previous and deleting come at any moment, also long before that
is done: in folders of 1 to 500 songs, and in "Songs" from four places, on quick and slow cards, with up to a thousand other files among them. Which song plays
then, its number, and whether it has lyrics.
around_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import random
import re
from functools import cmp_to_key

from cards import BYTE, Broken, D, DELETE, SEED, card, every, heard, own, run, settings, song, titles
from folders_test import cmp_names

WORDS = ["sun", "Sun", "moonlit", "River", "stone", "a", "The", "Ünder", "love", "7", "12", "003", "0", "- x", "über", "Zoe", "é"]


def folder(r, n, seen):
    """so many names, many of them alike; in no two sizes, as the card cannot tell these apart"""
    out = []
    front = r.choice(["", "", "The Band - ", "01 "])
    while len(out) < n:
        name = front + " ".join(r.choice(WORDS) for _ in range(r.randint(1, 5))) + r.choice(["", "", f" {r.randrange(999)}"])
        if name.upper() not in seen:
            seen.add(name.upper())
            out.append(name)
    return out


def moments(seed, loose, shuffle):
    r = random.Random(f"{SEED} {seed} {loose} {shuffle}")
    songs, files = [], ({}, {})  # (name, place, number); what is on the card, and what in the player
    for place, path in enumerate(["/Music/", "/", "1:/Music/", "1:/"] if loose else ["/Music/A/"]):
        for name in folder(r, r.choice([0, 1, 3, 20]) + (not place) if loose else r.choice([1, 2, 3, 17, 60, 185, 500]), set()):
            n = 1001 + len(songs)
            songs.append((name + ".mp3", place, n))
            inside = path[0] == "1"
            files[inside][f"{path}{name}.mp3"] = song(n, 9)
            if r.random() < .3:
                files[inside][f"{path}{name}{r.choice(['.lrc', '.LRC'])}"] = b"[00:00.00]sung %d\n" % n
    songs.sort(key=cmp_to_key(lambda a, b: cmp_names(a[0], b[0]) or a[1] - b[1]))
    sung = {int(b[14:]) for f in files for b in f.values() if b[:1] == b"["}
    at, repeat = next(i for i, x in enumerate(songs) if x[2] == 1001), r.choice(["off", "all"])
    path = next(iter(files[0]))
    o = random.Random(f"others {SEED} {seed} {loose} {shuffle}")
    others = o.choice([0, 0, 31, 32, 33, 300, 1000])  # around_on() looks at its clock after each 32 of these, too
    for i in range(others):
        files[0][f"{o.choice(['/Music/', '/']) if loose else '/Music/A/'}{o.choice(WORDS)} no song {i:03}.dat"] = b"-"
    order = list(files[0].items())
    r.shuffle(order)
    c = card(D / "c.img", dict(order) | {"/A02OS.CFG": settings(BYTE[shuffle, repeat], path)}, r.choice(["fat32", "exfat"]), 99)
    env = dict(SECTOR=r.choice([0, 400, 3000]), CPU=r.choice([0, 140, 500]))
    if files[1]:
        env["BUILTIN"] = own(D / "own.img", files[1])
    steps, want, first = "wait:3500,play,until:text=1001$,", [1001], len(songs)
    for _ in range(12):
        steps += f"wait:{r.choice([0, 0, 0, 20, 60, 100, 300, 1000])},"
        k = r.choice(["next", "next", "prev"]) if not shuffle else "next"
        if r.random() < .1 and at + 1 < len(songs) and songs[at][1] < 2 and not shuffle:  # on the card. The one that follows has its place now
            steps += DELETE
            del songs[at]
        else:
            at = (at + (1 if k == "next" else -1)) % len(songs)
            steps += f"{k},"
        want.append(songs[at][2])
        steps += f"until:text={want[-1]}$," if not shuffle else "wait:900,"
    steps += "wait:3000," if shuffle else f"until:text={at + 1} / {len(songs)}$,texts," + (f"until:text=sung {want[-1]}$," if want[-1] in sung else "wait:3000,")
    try:
        out = run(c, steps + "wait:600,texts,gaps:0", **env)
    except Broken as e:
        raise Broken(f"{env} {steps} {e}") from None
    got = titles(out)
    if shuffle:
        assert len(got) == 13 and len(set(got[:first])) == min(13, first), (got, env)
        return f"({first} songs, {others} other files)"
    assert got == want, (got, want, env)
    assert heard(out)[0] == (want[-1], at + 1, len(songs)), (heard(out), want[-1], at + 1, len(songs), env)
    said = re.findall(r"sung (\d+)", out[out.rindex("texts "):])
    assert said == [str(want[-1])] * (want[-1] in sung), (said, want[-1], want[-1] in sung, env)
    return f"({first} songs{', of four places' if loose else ''}, {others} other files, SECTOR={env['SECTOR']} CPU={env['CPU']}, now {at + 1} of {len(songs)}{', with lyrics' if said else ''})"


def soon(fat):
    """beside the song the search goes on in small pieces. Each of them has to get on, also on a card that needs 3 ms for every access and has such small
    clusters that there are two accesses for every few names"""
    files = {f"/Music/A/{i:04} The Band - a song with a name.mp3": song(1001 + i, 9) for i in range(500)}
    c = card(D / "c.img", files | {"/A02OS.CFG": settings(BYTE[0, "off"], next(iter(files)))}, fat, 99)
    steps = "wait:3500,play,until:text=1001$,wait:3000,next,until:text=1002$,"
    began, known = (int(re.search(r"done: (\d+) ms", run(c, steps + more + "gaps:0", SECTOR=3000, CPU=140))[1]) for more in ("", "until:around,"))
    assert known - began < 6000, f"it is over after {known - began} ms"
    return f"({known - began} ms)"


def others(fat):
    """a thousand files that are no songs lie in the root, where songs may lie, too: Next does not wait until all of them have gone by. On a card as slow as this one
    it waits for what has to be opened by its name there, but no longer than with songs in a folder of their own, for which nobody looks through the root"""
    most = []
    for folder in "/Music/A/", "/Music/":
        songs = {f"{folder}{name}.mp3": song(1001 + i, 20) for i, name in enumerate(["Four", "One", "Three", "Two"])}
        rest = {f"/Some other file with a rather long name {i:04}.dat": b"-" for i in range(1000)}
        c = card(D / "c.img", songs | rest | {"/A02OS.CFG": settings(BYTE[0, "all"], next(iter(songs)))}, fat, 300)
        steps = "".join(f"next,until:text={n}$,until:around,until:text={n - 1000} / 4$,wait:900," for n in (1002, 1003, 1004))
        out = run(c, "wait:6000,play,until:text=1001$,until:around,wait:900," + steps + "gaps:0", SECTOR=4000, STARE=1)
        waits = [int(x) for x in re.findall(r"^next: busy for (\d+) ms", out, re.M)]
        assert titles(out) == [1001, 1002, 1003, 1004] and len(waits) == 3, (titles(out), waits)
        most.append(max(waits))
    assert most[1] - most[0] < 150, f"{most[1]} ms, and {most[0]} without them"
    return f"({most[1]} ms, and {most[0]} without them)"


if __name__ == "__main__":
    every([(soon, "fat32"), (soon, "exfat"), (others, "fat32"), (others, "exfat")] + [(moments, seed, loose, 0) for seed in range(24) for loose in (0, 1)] + [(moments, seed, seed % 2, 1) for seed in range(8)])
