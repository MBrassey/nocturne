"""Where the settings are, by their names in shell.h: ROW["style"], SET_STYLE there, is its place in the list of its tile, and
"down," * ROW["style"] the whole way to it from the first tile of Settings. Back leads to the tile, and once more to Home.
What leaves this system has a list of its own, behind a row of System: the way of ROW["usb"] goes through that, and Back leads to it first.
IN_SONG["tone"] is the place of the same one in the options of a song, which begin with the first settings; IN_SONG["favourite"] of one that
is only there. "delete" is one further up for a song without lyrics, but always the last one: "m," leads to it from the first. "clip" is there
only while a part of the song repeats, and then all behind it are one further down than it says here.
And where the tiles of More are, by those in app.h: ENTRY["clock"] is APP_CLOCK, and so many presses of Next lead there from the first one;
SEL["clock"] is its place for expect:sel, one more, as there is a gap beside the first tile, which is as wide as the display.
APP["clock"] is its number for expect:app, that of every program that there is.
For the shell: rows.py prints the name of every setting, its tile or the row that leads to its list, and its place there."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "os/src"
MAIN = "".join((SRC / "shell" / f).read_text() for f in ("shell.h", "choices.c"))


def names(text, kind):
    return re.findall(rf"\b{kind}_(\w+)", re.search(rf"enum \{{ {kind}_[^}}]*\}}", text)[0])


class Row(int):
    def __new__(cls, tile, place, behind=None):
        self = super().__new__(cls, place)
        self.tile, self.behind = tile, behind  # the row that leads to its list, if that is not the tile
        return self

    def __rmul__(self, step):
        return ("next,wait:120," * self.tile if self.behind is None else step * self.behind) + "play,wait:300," + step * int(self)


TILE = dict(re.findall(r"\[SET_(\w+)\] = G_(\w+)", MAIN))
ROW = {}
for name in names(MAIN, "SET"):
    ROW[name.lower()] = Row(names(MAIN, "G").index("SYSTEM" if TILE[name] == "LEAVE" else TILE[name]), sum(TILE[n.upper()] == TILE[name] for n in ROW), ROW["leave"] if TILE[name] == "LEAVE" else None)
rows = names(MAIN, "SET")
rows = rows[:rows.index("TONE") + 1] + re.findall(r"\bSONG_(\w+)", re.search(r"enum \{ SET_[^}]*\}", MAIN)[0])
IN_SONG = {n.lower(): i for i, n in enumerate(n for n in rows if n != "CLIP")}
IN_SONG["clip"] = IN_SONG["part"] + 1
APPS = re.sub(r"/\*.*?\*/", "", (SRC / "app.h").read_text(), flags=re.S)
APP = {n.lower(): i for i, n in enumerate(names(APPS, "APP"))}
ENTRY = {n.lower(): i for i, n in enumerate(names(APPS[:APPS.index("APPS,")] + "}", "APP"))}
SEL = {n: i + (i > 0) for n, i in ENTRY.items()}
# With More highlighted on Home: the recorder's tile in it, and opening that
AT_RECORDER = "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["recorder"]
RECORDER = AT_RECORDER + "play,"
# From Home after a start: the steps are not counted any more, and the sensor for them sleeps. Then Home again
UNCOUNTED = ("next,next,next,play,wait:400,expect:screen=11," + "next,wait:120," * ENTRY["steps"] + "play,wait:900," + "next,wait:600," * 2 + "down,wait:120," * 4
             + "expect:text=On$,play,wait:400,expect:text=Off$," + "back,wait:400," * 4 + "expect:screen=0,")


def after(last, name):
    """From Home, where More is highlighted, and in it what was opened last: the way to another tile"""
    far = ENTRY[name] - ENTRY[last]
    return "play,wait:400,expect:screen=11," + ("next,wait:120," if far > 0 else "prev,wait:120,") * abs(far)

if __name__ == "__main__":
    for name, row in ROW.items():
        print(name, row.tile if row.behind is None else "leave", int(row))
