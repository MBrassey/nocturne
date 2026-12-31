#!/usr/bin/env python3
"""tools/check_files.py refuses what must not get into the repository, wherever it hides, and nothing else."""
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import check_files
import image

ROOT = Path(__file__).resolve().parent.parent


def png(*more, behind=b""):
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", bytes(13)) + b"".join(chunk(*m) for m in more) + chunk(b"IEND", b"") + behind


firmware = struct.pack("<I", image.MAGIC) + bytes(5000)
table = "static const uint8_t code[] = { " + ", ".join(f"0x{i % 251:02x}" for i in range(9000)) + " };\n"
bad = {
    "a firmware": ("docs/a.txt", firmware), "one that is called a picture": ("docs/a.png", firmware), "one behind a picture": ("docs/a.png", png(behind=firmware)),
    "one inside a picture": ("docs/a.png", png((b"zTXt", firmware))), "one among our own pictures": ("os/art/more.art", firmware), "a large file there": ("os/art/more.art", bytes(100_000)),
    "an archive": ("tools/a", b"Rar!\x1a\7" + bytes(99)), "a program": ("tools/a", b"\x7fELF" + bytes(99)), "any binary file": ("tools/a.txt", b"abc\0def"), "no text": ("a.md", b"\xff\xfe"),
    "code as numbers": ("os/src/a.h", table.encode()), "in decimal": ("os/src/a.h", ("1, 2, 3, 4,\n" * 3000).encode()), "as one long number": ("a.txt", ("5a" * 20000).encode()),
    "as text of bytes": ("a.py", (r"\x5a" * 10000).encode()), "in base64": ("a.txt", b"QUJDREVGR0hJ" * 4000), "too long": ("a.txt", b"word " * 80_000), "a name of the maker's parts": ("os/chip.bin", b"text"),
    "a key": ("a", b"-----BEGIN OPENSSH PRI" + b"VATE KEY-----\n"), "a token": ("a.yml", b"token: gh" + b"p_" + b"a1" * 18), "a password": ("a.py", b"pass" + b'word = "correct horse"'.replace(b" h", b"-h")),
    "a folder of somebody's": ("a.log", b"/ho" + b"me/somebody/player"),
}
good = {"text": ("a.c", b"int a;\n"), "a picture": ("docs/a.png", png((b"IDAT", bytes(90_000)))), "small tables": ("os/src/a.h", table[:30000].encode()), "our pictures": ("os/art/boot.art", bytes(21512)),
        "a variable": ("a.sh", b'password="$1"\ncd /home/user\n')}
failed = [f"{what} gets through" for what, x in bad.items() if not check_files.wrong(*x)] + [f"{what} is refused: it {check_files.wrong(*x)}" for what, x in good.items() if check_files.wrong(*x)]

with tempfile.TemporaryDirectory() as d:  # there for one commit only, or not yet in one
    git = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=a", "-c", "user.email=a@b", *a], check=True, capture_output=True)
    git("init")
    check_files.ROOT = Path(d)
    seen = lambda: [n for n, data in check_files.all_files() if check_files.wrong(n, data)]
    for step, (what, want) in enumerate({"a clean start": [], "a file that is only staged": ["b.bin"], "one that is gone again": ["b.bin"]}.items()):
        (Path(d) / "a").write_text(f"{step}\n")
        if step == 1:
            (Path(d) / "b.bin").write_bytes(firmware)
        if step == 2:
            git("commit", "-m", "with it")
            git("rm", "b.bin")
        git("add", "-A")
        if step != 1:
            git("commit", "-m", "x")
        if seen() != want:
            failed.append(f"{what}: {seen()}")
print("\n".join(f"FAIL  {x}" for x in failed) or f"ok    {len(bad)} kinds of unwanted files are refused, also when they were there for one commit only")
sys.exit(bool(failed))
