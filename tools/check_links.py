#!/usr/bin/env python3
"""Every link in the texts leads somewhere: the file is in this repository, and so is the heading in it. Each place in a program that
names one of the texts is right, too, and no picture is left over that no text shows. Addresses on the internet are not looked at."""
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from posixpath import dirname, join, normpath

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"""\]\(([^)\s]+)[^)]*\)|\b(?:src|href)="([^"]+)\"""")
NAMED = re.compile(r"\bdocs/[\w/.-]+\.md(?:#[\w-]+)?")  # in a program, from the first folder on
BLOCK, CODE = re.compile(r"^```.*?^```", re.S | re.M), re.compile(r"`[^`\n]*`")
PICTURES, NO_TEXT = (".png", ".jpg", ".gif", ".svg"), (".png", ".jpg", ".gif", ".svg", ".art")


def without_blocks(text):
    """The lines keep their numbers"""
    return BLOCK.sub(lambda m: "\n" * m[0].count("\n"), text)


def headings(text):
    """The names that GitHub gives to them. If two are the same, the second one ends with -1"""
    names, seen = set(), Counter()
    for line in re.findall(r"^#{1,6} +(.*)", without_blocks(text), re.M):
        words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line).strip().lower()
        name = re.sub(r"[^\w\- ]", "", words).replace(" ", "-")
        names.add(f"{name}-{seen[name]}" if seen[name] else name)
        seen[name] += 1
    return names


def links(name, text):
    """(line, where it leads, the folder from which that counts) of each one in this file"""
    if not name.endswith(".md"):
        return [(text.count("\n", 0, m.start()) + 1, m[0], "") for m in NAMED.finditer(text)]
    text = CODE.sub("", without_blocks(text))
    found = [(text.count("\n", 0, m.start()) + 1, m[1] or m[2], dirname(name)) for m in LINK.finditer(text)]
    return [x for x in found if not re.match(r"[a-z]+:", x[1])]


def wrong(files):
    """What is wrong in these, {name: text or None}, and how many links there are"""
    known = {name: headings(text) for name, text in files.items() if name.endswith(".md")}
    folders = {dirname(name) for name in files}
    bad, shown, count = [], set(), 0
    for name, text in sorted(files.items()):
        for line, to, folder in links(name, text or ""):
            count += 1
            path, _, heading = to.partition("#")
            file = normpath(join(folder, path)) if path else name
            shown.add(file)
            if file.startswith("../"):  # a page of GitHub: ../../issues
                continue
            if file not in files and file not in folders:
                bad.append(f"{name}:{line}: there is no {to}")
            elif heading and heading not in known.get(file, ()):
                bad.append(f"{name}:{line}: {file} has no heading #{heading}")
    left = [name for name in sorted(files) if name.startswith("docs/") and name.endswith(PICTURES) and name not in shown]
    return bad + [f"{name}: no text shows this picture" for name in left], count


def main():
    list_all = ["git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    there = [x for x in subprocess.run(list_all, stdout=subprocess.PIPE, text=True, check=True).stdout.split("\0") if (ROOT / x).is_file()]
    bad, count = wrong({x: None if x.endswith(NO_TEXT) else (ROOT / x).read_text(encoding="utf-8", errors="replace") for x in there})
    print("\n".join(bad) or f"ok    {count} links")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
