#!/usr/bin/env python3
"""tools/check_links.py finds each link that leads nowhere, and takes none that is right for a wrong one."""
import sys

from check_links import wrong

A = "docs/a" + ".md"  # in one piece it would be a link of this file
TEXT = """# The Manual: for `A`, and [B](a.md)
[1](#twice) [2](#twice-1) [3](../README.md#top) <img src="p.png">
## Twice
## Twice
```
# no heading, and [no link](nowhere.md)
```
"""
FRONT = f"""# Top
[1]({A}) [2]({A}#the-manual-for-a-and-b) [`3`](#top "said") ![4](docs/p.png) [5](docs/) [6](../../issues) [7](https://a.b/c.md#d)
`[8](nowhere.md)`
"""
GOOD = {"README.md": FRONT, A: TEXT, "os/a.c": f"/* {A}#twice, and {A}. */\n", "docs/p.png": None}
BAD = {
    "a file": (A, "[1](b.md)"), "a picture": (A, '<img src="q.png">'), "a heading": ("README.md", f"[1]({A}#no-heading-and-no-link)"),
    "one in the same text": ("README.md", "[1](#bottom)"), "a third one of a name": ("README.md", f"[1]({A}#twice-2)"),
    "in a program": ("os/a.c", f"/* {A}#thrice */"), "a picture that is left over": ("docs/q.png", None)}

failed = [f"this is right: {x}" for x in wrong(GOOD)[0]]
for what, (name, text) in BAD.items():
    found = wrong({**GOOD, name: text and GOOD[name] + text})[0]
    line = f"{name}:{GOOD[name].count(chr(10)) + 1}: " if text else f"{name}: "
    if len(found) != 1 or not found[0].startswith(line):
        failed.append(f"{what}: {found or 'not found'}")
print("\n".join(f"FAIL  {x}" for x in failed) or f"ok    {len(BAD)} kinds of wrong links are found, and no right one")
sys.exit(bool(failed))
