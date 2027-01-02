#!/usr/bin/env python3
"""Nothing of the player's maker and no key may get into this repository, not even for one commit: looks at every file that git has
staged, and at each one that any commit up to this one has brought. Only pictures may be binary files, everything else is text, and long
tables of numbers are only where they are known to belong, as code and fonts could come in as text, too.
tools/check_files.py [FILE]...     (FILE: these instead)"""
import hashlib
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import image
import parts

ROOT = Path(__file__).resolve().parent.parent
TEXT, NUMBERS, PICTURE, ART = 300_000, 8_000, 700_000, 41_000  # at most: characters, numbers in tables, and bytes
LETTERS = 0x48000  # os/art/letters.art, made by tools/mkassets.py: as much as tools/image.py allows
MORE = {  # these are known, and may have more: characters, numbers
    "os/lib/fatfs/ffunicode.c": (2_000_000, 250_000), "os/host/assets_raw.h": (TEXT, 60_000),  # letters of FatFs; ours, unpacked
    "os/src/assets.c": (TEXT, 30_000), "tools/container/packages": (TEXT, 12_000)}  # ours, packed; checksums
THEIRS = {parts.PACKAGE_SHA, parts.MEMBER_SHA, parts.DATABASE_SHA, image.KER_INIT, *parts.PARTS.values()}  # what an installation fetches or makes
STARTS = {struct.pack("<I", image.MAGIC): "the maker's firmware", b"Rar!": "an archive", b"PK\3\4": "an archive", b"7z\xbc\xaf": "an archive", b"\x1f\x8b": "an archive",
          b"\xfd7zXZ": "an archive", b"\x28\xb5\x2f\xfd": "an archive", b"MZ": "a program", b"\x7fELF": "a program", b"USBC": "a recording of USB"}
SECRETS = {"a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY", "an access token": r"\b(gh[pousr]_\w{30}|github_pat_\w{30}|AKIA[0-9A-Z]{16}\b|AIza[\w-]{35}|xox[abprs]-[\w-]{10}|npm_\w{30}|glpat-[\w-]{20})",
           "a password": r"(?i)\b(password|passwd|secret|api_?key)\b[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']", "a folder of somebody's computer": r"/(home|Users)/(?!(?i:me|you|user|name|runner|anna|ben|public)\b)\w+"}
PIECE = re.compile(r"0[xX][0-9a-fA-F]+|\d+|\\x[0-9a-f]{2}|\\[0-3][0-7]{2}|[^\s,;{}uUlL\"'-]")


def numbers(text):
    """How many there are in tables: 64 or more in a row, or written as one long string"""
    n = row = 0
    for m in PIECE.finditer(text + "."):
        if m[0][0].isdigit() or len(m[0]) > 1:
            row += 1
        else:
            n, row = n + row * (row >= 64), 0
    return n + sum(len(x) // 2 for x in re.findall(r"\b[0-9a-fA-F]{64,}\b", text)) + sum(len(x) * 3 // 4 for x in re.findall(r"[A-Za-z0-9+/]{100,}={0,2}", text))


def picture(data):
    """None, or what is wrong with a PNG: it has to be one from the first byte to the last, with nothing in it but the picture"""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return "is no PNG picture"
    at = 8
    while at + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        at += 12 + size
        if kind[0] & 32 and size > 4000:
            return f"has {size} bytes beside the picture ({kind.decode('latin-1')})"
        if kind == b"IEND":
            return None if at == len(data) else "goes on behind the picture"
    return "is not complete"


def wrong(name, data):
    """What speaks against this file, or None"""
    if hashlib.sha256(data).hexdigest() in THEIRS or Path(name).name in parts.PARTS:
        return "is a file of the maker's"
    if found := next((what for start, what in STARTS.items() if data.startswith(start)), None):
        return f"is {found}"
    if name.endswith(".png"):
        return picture(data) or (f"has {len(data)} bytes, more than a picture needs here" if len(data) > PICTURE else None)
    if name.startswith("os/art/"):
        most = LETTERS if name == "os/art/letters.art" else ART
        return f"has {len(data)} bytes, and here {most} are the most" if len(data) > most else None
    try:
        text = data.decode()
    except UnicodeDecodeError:
        return "is no text"
    if "\0" in text:
        return "is no text"
    most, table = MORE.get(name, (TEXT, NUMBERS))
    if len(text) > most:
        return f"has {len(text)} characters, and {most} are allowed"
    if len(text) > 2 * NUMBERS and (n := numbers(text)) > table:
        return f"has {n} numbers in tables, and {table} are allowed: where are they from?"
    return next((f"has {what} in it" for what, how in SECRETS.items() if re.search(how, text)), None)


def git(*a, give=None):
    return subprocess.run(["git", "-C", ROOT, *a], input=give, stdout=subprocess.PIPE, check=True).stdout


def all_files():
    """(name, content) of all in the index, and in every commit up to this one"""
    names = {}
    for line in git("ls-files", "-s", "-z").decode().split("\0")[:-1]:
        names.setdefault(line.split()[1], set()).add(line.split("\t", 1)[1])
    for line in git("rev-list", "--objects", "HEAD").decode().splitlines():
        if " " in line:
            names.setdefault(line[:40], set()).add(line[41:])
    out, at = git("cat-file", "--batch", give="\n".join(names).encode()), 0
    while at < len(out):
        end = out.index(b"\n", at)
        sha, kind, size = out[at:end].decode().split()
        at = end + 2 + int(size)
        if kind == "blob":
            yield from ((n, out[end + 1:at - 1]) for n in sorted(names[sha]))


def main():
    files = [(n, Path(n).read_bytes()) for n in sys.argv[1:]] or list(all_files())
    bad = sorted({f"{n} {what}" for n, data in files if (what := wrong(n, data))})
    print("\n".join(f"FAIL  {x}" for x in bad) or f"ok    {len(files)} versions of files: text and pictures, nothing of the maker's, no keys")
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        print("FAIL  this copy does not have all commits: git fetch --unshallow")
        bad.append("")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
