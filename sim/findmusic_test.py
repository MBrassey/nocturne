#!/usr/bin/env python3
"""The computer's reader of names (tools/findmusic.py) against the player's own (sim/names.c, os/src/libtags.h): what one finds in a file, the other
has to find too, whatever is damaged in it.   findmusic_test.py [FILES]; SEED= other damage"""
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import findmusic as fm  # noqa: E402
from names_test import cases  # noqa: E402

subprocess.run(["make", "-s", "-C", HERE, "names"], check=True)
SEED = os.environ.get("SEED", "1")
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}


def found(data):
    it = fm.Names(io.BytesIO(data), len(data))
    return [it.names[f] for f in (fm.ARTIST, fm.ALBUM, fm.GENRE, fm.TITLE, fm.BAND)] + it.number[:2]


def damaged(files, most):
    """Compares so many damaged ones"""
    p = subprocess.Popen([HERE / "names", f"+{most}x", SEED, *files], stdout=subprocess.PIPE, env=ENV)
    n = bad = titles = 0

    def take(k):
        b = p.stdout.read(k)
        assert len(b) == k, "the player's reader has stopped"
        return b
    while head := p.stdout.read(4):
        data = take(int.from_bytes(head, "little"))
        names = []
        for _ in range(5):
            name = bytearray()
            while (c := take(1)) != b"\0":
                name += c
            names.append(bytes(name))
        names += [int.from_bytes(take(2), "little") for _ in range(2)]
        take(2)
        n, titles = n + 1, titles + bool(names[3])
        if found(data) != names:
            bad += 1
            if bad < 4:
                print(f"FAILED  damaged file {n} of seed {SEED}, {len(data)} bytes\n  is     {found(data)}\n  wanted {names}")
                Path(tempfile.gettempdir(), f"damaged-{SEED}-{n}").write_bytes(data)
    p.wait()
    return n, titles, bad


if __name__ == "__main__":
    bad = 0
    for what, data, said in cases:
        a, al, g, t, b, track, disc = found(data)
        have = tuple(x.decode() for x in (t, a, b, al, g)) + (str(track), str(disc))
        if have != said:
            bad += 1
            print(f"FAILED  {what}\n  is     {have}\n  wanted {said}")
    print(f"{'ok   ' if not bad else 'FAIL '} {len(cases)} files with names in every kind of tag")
    with tempfile.TemporaryDirectory() as t:
        small = []
        for i, (_, data, _) in enumerate(cases):
            if len(data) < 12000:
                small.append(Path(t, f"{i:03}"))
                small[-1].write_bytes(data)
        n, titles, wrong = damaged(small, int(sys.argv[1]) if len(sys.argv) > 1 else 20000)
    print(f"{'ok   ' if not wrong else 'FAIL '} {n} damaged files, a title in {titles} of them, the same names in {n - wrong}")
    sys.exit(bool(bad + wrong))
