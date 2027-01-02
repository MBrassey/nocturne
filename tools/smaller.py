#!/usr/bin/env python3
"""Finds the options of the compiler with which a file of the system is smallest, and notes them in os/smaller.mk.

  smaller.py [-j 4] NAME...   such as shell, bt or files: these anew, each some minutes. Without a name all that are noted there, which takes hours

The system has to be built before (make -C os): the linker's map tells what of a file is always in memory. Only that counts; of one of which nothing is,
a program or a decoder, all does. The map also has to give each part of the file the size that is counted here, else the tool says so and stops. Every
option is tried by itself, then the best ones together, and what no longer helps among the others is left out. That goes on until nothing makes the file
any smaller: once from what is noted, and once from nothing at all, as that may end elsewhere. Not for files that have to be fast: the Makefile has
options of its own for these."""
import argparse
import re
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

OS = Path(__file__).resolve().parent.parent / "os"
NOTES = OS / "smaller.mk"
ALWAYS = "text", "more", "side", "hitext", "rest", "fourth", "rare"  # as in test_parts.py; and the last one, whose place is nearly full (AT_RARE in hw.h)
OFF = """auto-inc-dec caller-saves code-hoisting combine-stack-adjustments compare-elim cprop-registers crossjumping cse-follow-jumps dce dse early-inlining
 expensive-optimizations forward-propagate gcse guess-branch-probability hoist-adjacent-loads if-conversion if-conversion2 inline-functions-called-once
 inline-small-functions ipa-bit-cp ipa-cp ipa-icf ipa-modref ipa-pure-const ipa-ra ipa-sra ivopts lra-remat move-loop-invariants optimize-sibling-calls
 partial-inlining peephole2 reorder-blocks rerun-cse-after-loop schedule-insns2 section-anchors shrink-wrap split-wide-types ssa-phiopt store-merging
 thread-jumps toplevel-reorder tree-bit-ccp tree-ccp tree-ch tree-coalesce-vars tree-copy-prop tree-cselim tree-dce tree-dominator-opts tree-dse
 tree-forwprop tree-fre tree-loop-im tree-loop-ivcanon tree-loop-optimize tree-phiprop tree-pre tree-pta tree-reassoc tree-scev-cprop tree-sink
 tree-slsr tree-sra tree-tail-merge tree-ter tree-vrp"""
ON = """finline-stringops fgcse-las fgcse-sm fipa-cp-clone fipa-pta fipa-vrp fira-algorithm=priority fira-hoist-pressure fira-loop-pressure fira-region=all
 fira-region=one frename-registers fschedule-fusion fschedule-insns ftree-partial-pre fweb"""
ALL = ["-fno-" + o for o in OFF.split()] + ["-" + o for o in ON.split()]
MOST = 40  # so many are tried together
HEAD = """# Made by tools/smaller.py: with these options of the compiler each of these files is smallest. For those that need not be fast.
"""


def noted():
    """{name: its options}"""
    return {m[1]: m[2].split() for m in re.finditer(r"^SMALLER_(\w+) = (.*)", NOTES.read_text().replace("\\\n", " "), re.M)}


def note(options):
    lines = []
    for name, those in sorted(options.items()):
        line = f"SMALLER_{name} ="
        for o in those:
            if len(line) + len(o) > 156:
                lines.append(line + " \\")
                line = "\t" + o
            else:
                line += " " + o
        lines.append(line)
    NOTES.write_text(HEAD + "\n".join(lines) + "\n")


def places(name):
    """{section of this file: (its bytes, is it always in memory?)}, as the linker has it"""
    found, place, section = {}, "", ""
    lines = (OS / "a02os.map").read_text().split("Linker script and memory map")[1].splitlines()
    for line, after in zip(lines, [*lines[1:], ""]):
        place = m[1] if (m := re.match(r"\.(\w+)", line)) else place
        if m := re.match(r" (\.[\w.$]+)", line):
            section = m[1]
        if (m := re.search(r"0x[0-9a-f]+ +0x([0-9a-f]+) build/src/(?:\w+/)?(\w+)\.o$", line)) and m[2] == name and int(m[1], 16):
            whole = re.match(r" +0x([0-9a-f]+) \(size before relaxing\)", after)  # texts that another file has as well are there once
            found[section] = int((whole or m)[1], 16), place in ALWAYS
    return found


def sections(path):
    """[(name, bytes, what it is)] of a compiled file, two lines for each. None may be passed over: from number 100 on they begin without a space"""
    lines = subprocess.check_output(["arm-none-eabi-objdump", "-h", path], text=True).split("Algn\n")[1].splitlines()
    return [(row.split()[1], int(row.split()[2], 16), what) for row, what in zip(lines[::2], lines[1::2], strict=True)]


class File:
    """One file of the system, compiled again and again"""

    def __init__(self, name, folder):
        source = next(p for p in OS.glob("src/**/*.c") if p.stem == name)
        target = "build" / source.relative_to(OS).with_suffix(".o")
        said = subprocess.run(["make", "-s", "-n", "-W", source.relative_to(OS), target], cwd=OS, capture_output=True, text=True, check=True).stdout
        line = next(words for words in map(shlex.split, said.splitlines()) if "-c" in words)
        mine = noted().get(name, [])
        self.command = [word for word in line[:line.index("-o")] if word not in mine]
        self.folder, self.number = folder, count()
        where, here = places(name), {s: n for s, n, _ in self.compiled(mine)}
        if not where or any(here.get(s) != n for s, (n, _) in where.items()):
            sys.exit(f"{name}: the linker has {sum(n for n, _ in where.values())} bytes of it, and of the same sections {sum(here.get(s, 0) for s in where)} are "
                     "counted here. Is the system built as it is now (make -C os)?")
        self.elsewhere = {s for s, (_, always) in where.items() if not always} if any(always for _, always in where.values()) else set()

    def compiled(self, options):
        """its sections then; None: not all options go together"""
        out = self.folder / f"{next(self.number)}.o"
        if subprocess.run([*self.command, *options, "-o", out], cwd=OS, capture_output=True).returncode:
            return None
        found = sections(out)
        out.unlink()
        return found

    def size(self, options):
        """So many bytes it has then"""
        found = self.compiled(options)
        if found is None:
            return sys.maxsize
        return sum(n + 3 & ~3 for s, n, what in found if "READONLY" in what and "DEBUGGING" not in what and "ALLOC" in what and s not in self.elsewhere)


def other(options, one):
    """with this one, or without it if it was among them"""
    return [o for o in options if o != one] if one in options else [*options, one]


def smallest(file, options, pool):
    best = file.size(options)
    while True:
        tried = dict(zip(ALL, pool.map(lambda o: file.size(other(options, o)), ALL)))
        good = sorted((o for o in ALL if tried[o] < best), key=tried.get)[:MOST]
        together = [options]
        for o in good:
            together.append(other(together[-1], o))
        sizes = list(pool.map(file.size, together))
        if min(sizes) == best:
            return options, best
        best = min(sizes)
        options = together[sizes.index(best)]
        for o in list(options):
            if (n := file.size(other(options, o))) <= best:
                options, best = other(options, o), n


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-j", type=int, default=4, metavar="N", help="so many at a time")
    p.add_argument("name", nargs="*")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(a.j) as pool:
        for name in a.name or sorted(noted()):
            file, before = File(name, Path(folder)), noted().get(name, [])
            was = file.size(before)
            options, now = min((smallest(file, start, pool) for start in (before, [])), key=lambda found: found[1])
            print(f"{name}: {was} bytes, now {now}, with {len(options)} options", flush=True)
            if now < was:
                note({**noted(), name: sorted(options)})


if __name__ == "__main__":
    main()
