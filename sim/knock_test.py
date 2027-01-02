#!/usr/bin/env python3
"""The card loses its contact for a moment, as after a knock, mostly around a change of songs: the music goes on by itself, no song is left out, none comes
twice, and nothing of one is missing. knock_test.py;  ONLY=text: only what has this in its name; SEED=N: other moments; JOBS=N at the same time"""
import random
import re

from cards import BYTE, D, SEED, card, every, own, settings
from heard import LOSSLESS, NAMES, START, begun, by_name, file, five, listen, recording, sixteen, through, walk

LIST = "CAEBD"
MIX = {"/Music/Mix.m3u8": "".join(f"An album/{NAMES.index(n) + 1:02} {n}.wav\n" for k in LIST for n in NAMES if n[0] == k).encode(),
       "/A02OS.CFG": settings(BYTE[0, "off"], f"/Music/An album/03 {NAMES[2]}.wav", "/Music/Mix.m3u8", 0, theme=0)}  # Home goes on with its first song


def knocks(how, kind="wav", n=24, secs=1.5):
    """up to half a second without a card: there may be silence meanwhile, but not with songs inside the player, and the number of each song is right"""
    r, first = random.Random(f"{SEED} knocks {how} {kind}"), "wait:3500,play," if how == "list" else START
    x, at, hz, img = five(kind, secs, folders=how == "folders", inside=how == "inside", **(MIX if how == "list" else {}))
    songs = by_name(sixteen(x).astype(int), at)
    place = dict(BUILTIN=img, NAND=300) if how == "inside" else {}
    img = card(D / "other.img", {"/Music/other.wav": file("wav", *LOSSLESS["wav"], x[:9000], "Other")}, "exfat", 100) if place else img
    sure, went = LIST if how == "list" else "ABCDE", []
    out, ear, begins = listen(img, first + f"heard,wait:{int(5000 * secs) + 2000}", GAPLOG=1, **place)
    now, usual = int(re.search(r"^heard \d+ at (\d+)", out, re.M)[1]), pauses(out)
    assert begun(begins) == sure, begins
    for _ in range(n):
        song, ms = r.randrange(1, 4), r.choice((20, 120, 180, 250, 400, 550)) + r.randrange(-15, 16)
        off = r.randrange(*r.choice(((-800, 250), (-260, 20))) if secs < 4 else (-4500, 2000))
        wait = max(begins[song][1] - now + off, 60)
        steps = f"wait:{wait},"
        if away := how == "inside" and r.random() < .7:  # a list looks at the card now and then, while the display is lit, and the page of the song does not
            steps, ms = f"back,wait:{max(wait - 400, 60)},down,wait:400,", r.choice((ms, 60000))
        steps += f"play,wait:{r.randrange(60, 1700)},knock:{ms},wait:3500,play," if how == "pause" else f"knock:{ms},"
        out, ear, heard = listen(img, first + steps + f"wait:{int(5000 * secs) + 5000},texts", GAPLOG=1, **place)
        where = f"card away for {ms} ms, {off} ms after {NAMES[song]} began"
        assert ms < 999 or "|Card removed|" in out, (where, out[-900:])
        assert begun(heard) == sure, (where, heard, out[-900:])
        if kind == "wav":  # sample by sample
            try:
                assert (got := through(walk(ear, heard[0][0], songs, out), songs)) == sure, got
            except AssertionError as e:
                raise AssertionError(f"{where}: {e}\n{out[-900:]}")
        last = 5 - sum(at > 34000 for _, at, _ in heard)  # half a minute after the last button nothing is drawn any more
        assert away or how == "folders" or kind == "mp3" or f"|{last} / 5|" in out or "\ue005 View|" in out, (where, out[-900:])  # three seconds into a song a hint takes that place
        went.append(max(pauses(out)))
        assert how != "inside" or went[-1] <= 100, (where, out[-900:])  # a list asks a card for 150 ms, and only a tenth of a second of such a song is in memory
    return f"{n} times, silence of {max(went)} ms at most; between two songs {max(usual)} ms as it is"


def at_rest():
    """..and a song that waits goes on waiting, also if the card is back in the middle of a look whether it is there. Play goes on in it"""
    x, at, hz, img = five("wav", 3)  # none is shorter than the half: the first one is not about to end when it is stopped
    for ms in (20, 120, *range(148, 176, 3), 250, 400, 550):
        out, _, heard = listen(img, START + f"wait:600,play,wait:100,jolt:{ms},wait:3500,expect:notext=Card ready,expect:text=01 Alpha$,play,wait:17000", GAPLOG=1)
        assert begun(heard) == "ABCDE", (ms, heard, out[-900:])


def longer():
    """Two songs inside the player that somebody has joined: the file says how long the first one is, and goes on for 13 seconds more. A card that goes, or comes, is seen
    all the same"""
    r, parts = random.Random(f"{SEED} longer"), b""
    for secs, says in (14, 1), (13, 0):
        parts += file("mp3", 44100, ["-b:a", "128k", "-write_xing", says], recording(r, 44100, secs), "Two")
    img = card(D / "other.img", {"/Music/other.wav": file("wav", *LOSSLESS["wav"], recording(r, 44100, 1), "Other")}, "exfat", 100)
    out, _, _ = listen(img, START + "wait:14500,back,cardout,wait:4000,expect:text=Card removed$,cardin,wait:4000,expect:text=Card ready$,expect:playing=1,state",
                       BUILTIN=own(D / "own.img", {"/Music/An album/01.mp3": parts}), NAND=300)
    return re.findall(r"^\d+ ms: (.*)$", out, re.M)[-1]


def pauses(out):
    """the silence before the other songs, and wherever one of them stopped, in ms. Behind the last one only the player's own sounds come"""
    return [0, *map(int, re.findall(r"^silent for (\d+) ms\nbegins", out, re.M)[1:] + re.findall(r"^stopped \d+\nsilent for (\d+) ms", out, re.M))]


if __name__ == "__main__":
    every([(knocks, how) for how in ("folder", "folders", "list", "pause", "inside")] + [(knocks, "folder", "mp3"), (knocks, "inside", "wav", 9, 7), (at_rest,), (longer,)])
