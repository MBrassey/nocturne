#!/usr/bin/env python3
"""The longest names there can be, in every program that reads files: 255 letters, in folders whose own path is as long as the player takes
it, or a little longer. Songs with a cover and their words, playlists, photos, books and films, on a card and in the player itself. First the
way to them, then keys at random, under the memory checks of the simulator: whoever puts a folder and a name together needs room for 512 bytes.
longest_test.py. ONLY=text: just the tests with that in their name. SEED=N: other random numbers, JOBS=N: so many at a time"""
import shutil
import struct
import subprocess
import sys

from cards import D, SEED, card, every, own, run, song
from rows import ENTRY

MADE = {}


def ffmpeg(*a):
    return subprocess.run(["ffmpeg", "-v", "error", *a], check=True, capture_output=True).stdout


def whole(letter, end):
    return letter * (255 - len(end)) + end


def tree(n):
    """path -> contents: in each of the four places a folder, and one in it whose path has n bytes"""
    cover = b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + 64 * 64 * 3, 0, 54, 40, 64, 64, 1, 24, 0, 0, 0, 0, 0, 0) + bytes(range(256)) * 48
    words, text = b"[00:01.00]" + b"word " * 90 + b"\n[00:03.00]two\n", b"Once upon a time there was a player. " * 900
    t, name = {}, whole("b", ".mp3")
    for place in "/Music", "/Photos", "/Books", "/Videos":
        up = f"{place}/{'D' * 110}"
        for f in up, f"{up}/{'E' * (n - len(up) - 1)}":
            t |= {f"{f}/{name}": song(1, 9), f"{f}/{whole('b', '.lrc')}": words, f"{f}/cover.bmp": cover, f"{f}/{whole('c', '.jpg')}": MADE["photo"], f"{f}/{whole('d', '.txt')}": text,
                  f"{f}/{whole('e', '.avi')}": MADE["film"], f"{f}/2.mp3": song(2, 5), f"{f}/z.jpg": MADE["photo"], f"{f}/z.txt": text[:3000], f"{f}/z.avi": MADE["film"]}
            t[f"{f}/{whole('a', '.m3u')}"] = "\n".join([name, f"{f}/{name}", f"../{f.rsplit('/', 1)[1]}/{name}", "D:" + f"{f}/{name}".replace("/", "\\"), "2.mp3", f"1:{f}/{name}"]).encode()
            if place == "/Music":
                s = f"{f}/{name}"
    t["/Music/list.m3u8"] = "\n".join([s, s[1:], s[len("/Music/"):], "1:" + s, s.replace("/", "%2F"), s.replace("b", "%62", 40)]).encode()
    return t


SHOWN = {"music": "b", "photos": "c", "books": "d", "videos": "e", "library": "E"}  # what the names begin with that must have been seen


def longest(what, n, where):
    files, seed = tree(n), SEED * 100 + n % 10 * 10 + len(what)
    inside = own(D / "own", {"1:" + p: b for p, b in files.items()} if where != "card" else {}, 100)
    img = card(D / "card.img", files, "exfat" if where == "both" else "fat32", 60) if where != "own" else "none"
    way = "wait:3500,play,wait:900," if what == "music" else "wait:3500," + "next,wait:120," * 3 + "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY[what] + "play,wait:500,"
    way += "wait:9000,texts," * (what == "library") + "play,wait:900,texts," * 5
    # strict_memcmp=0: the player's own memcmp() ends with the first difference, so it may be told more bytes than a short name has
    out = run(img, way + "rand:400,wait:2500,expect:light", SEED=seed, KEYS="1,2,3,3,4,4,4,5,5,6,6,6,6,10", KEPT=D / "kept", BUILTIN=inside, BUILTIN_WRITE=0, ASAN_OPTIONS="detect_leaks=0:strict_memcmp=0")
    assert SHOWN[what] * 20 in out or n > (254 if what == "library" else 255), "the longest names were not even shown: " + out[-600:]


if __name__ == "__main__":
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is needed")
    MADE["photo"] = ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x120", "-frames:v", "1", "-c:v", "mjpeg", "-f", "image2pipe", "-")
    MADE["film"] = ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x128:r=10", "-f", "lavfi", "-i", "sine=440:r=22050", "-t", "3", "-c:v", "mjpeg", "-huffman", "default", "-pix_fmt", "yuvj420p",
                          "-c:a", "pcm_s16le", "-f", "avi", "-")
    every([(longest, what, n, where) for n, where in ((255, "card"), (254, "both"), (256, "own")) for what in SHOWN])
