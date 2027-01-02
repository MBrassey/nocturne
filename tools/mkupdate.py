#!/usr/bin/env python3
"""Makes the file with which a player takes over a new version by itself (os/src/update.h), from the build in os/.

  mkupdate.py -o FILE [--news TEXT]...

The question on the player says what is new, in up to three lines of 120 pixels: that is about 20 letters. They are in os/news.txt, behind the
version that they are about; if that is another one, there are none. --news, at most three times, says something else.
Nothing of the maker's is in the file."""
import argparse
import struct
import sys
import zlib
from pathlib import Path

import image
import mklang
from image import ROOT, SEC, Bad, built, joined, split

MAGIC, FORMAT, PLAYER = b"NOCTURNE", 1, b"A02"
HEAD = struct.Struct("<8sHxx4sIIII16s64s64s64sI264x")  # behind it the CRC-32 of all that
FIRST = 16  # the first sector behind the list of files
LOST = struct.pack("<4I", 0xCFFFFFF7, 0x3FFFFFF7, 0x5FFFFFF7, 0xAFFFFFF7)  # lost_here in os/src/nand.c
LINE = 120  # pixels: a line of the news on the display (scene() of os/src/updateapp.c)
MOST = 4096 - 32  # sectors: a place on the player, but for its last page. There have to be two, one for the update that runs and one for the next
# the boot loader's second half (os/boot/loader.h), and what an installation puts into the image
FILES = (("NOCLOAD BIN", "os/boot/second.bin", 0x2000), *image.ADD)


def number(version):
    """0.10.2 -> 0x000a02"""
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() and int(p) < 256 for p in parts):
        raise Bad(f"{version!r} is not a version")
    return int(parts[0]) << 16 | int(parts[1]) << 8 | int(parts[2])


def head(body, name, news=(), installed=0, **other):
    """The first sector. name: the version. installed: as the player notes it down for itself. other: fields that are to be wrong, for
    the tests"""
    f = {"magic": MAGIC, "format": FORMAT, "player": PLAYER, "version": number(name), "sectors": 1 + len(body) // SEC, "crc": zlib.crc32(body),
         "installed": installed, "name": name.encode(), "list": zlib.crc32(body[:(FIRST - 1) * SEC]), **other}
    lines, files = [t.encode("utf-8") for t in news], f.pop("list")
    if len(lines) > 3 or any(len(t) > 63 for t in lines) or len(f["name"]) > 15:
        raise Bad("the words on what is new are too long")
    h = HEAD.pack(*f.values(), *(lines + [b""] * 3)[:3], files)
    return h + struct.pack("<I", zlib.crc32(h))


def news_of(version, text=None):
    """what os/news.txt says about this version"""
    first, *lines = ((ROOT / "os/news.txt").read_text("utf-8") if text is None else text).splitlines() or [""]
    return lines if first == version else []


def faults(news):
    """What the player could not show of these lines as they are meant to be seen: measured by its own code"""
    if news and not (measured := mklang.measured(news)):
        yield "sim/letters, which measures the news, cannot be built"
    elif news:
        for line, (wide, _, ours) in zip(news, measured):
            if not line.strip():
                yield "a line of the news is empty"
            if wide > LINE:
                yield f"\"{line}\" is {wide} pixels wide, and there is room for {LINE}"
            if not ours:
                yield f"\"{line}\" has a letter that the player does not know"


def make(version, news=()):
    if wrong := [*faults(news)]:
        raise Bad("; ".join(wrong))
    body = joined(built(FILES))
    if any(body.startswith(LOST, i) for i in range(0, len(body), SEC)):
        raise Bad("a sector of it begins like one that a player's storage has lost: no player could read it")
    if 1 + len(body) // SEC > MOST:
        raise Bad("the update is too big for a player")
    return head(body, version, news) + body


def parse(data):
    """(version, news, {name: contents}); every checksum is verified."""
    if len(data) < FIRST * SEC or len(data) % SEC:
        raise Bad("not an update")
    magic, form, player, version, sectors, crc, _, name, *news, listed = HEAD.unpack(data[:508])
    if magic != MAGIC or form != FORMAT or player != PLAYER + b"\0" or zlib.crc32(data[:508]) != struct.unpack("<I", data[508:512])[0]:
        raise Bad("not an update, or a damaged one")
    if sectors * SEC != len(data) or zlib.crc32(data[SEC:]) != crc or zlib.crc32(data[SEC:FIRST * SEC]) != listed or number(name.rstrip(b"\0").decode()) != version:
        raise Bad("a damaged update")
    return name.rstrip(b"\0").decode(), [t.rstrip(b"\0").decode() for t in news if t[0]], split(data)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--news", action="append", default=[], metavar="TEXT")
    a = ap.parse_args()
    try:
        version = (ROOT / "VERSION").read_text().strip()
        data = make(version, a.news or news_of(version))
        version, news, files = parse(data)
    except (Bad, OSError) as e:
        sys.exit(f"mkupdate.py: {e}")
    a.output.write_bytes(data)
    print(f"{a.output}: {version}, {len(files)} files, {len(data):,} bytes", *(f"\n  {t}" for t in news))


if __name__ == "__main__":
    main()
