"""Where the settings are, by their names in main.c: ROW["style"], SET_STYLE there, is its place in the list of its tile, and
"down," * ROW["style"] the whole way to it from the first tile of Settings. Back leads to the tile, and once more to Home.
IN_SONG["tone"] is the place of the same one in the options of a song, which begin with the first settings; IN_SONG["favourite"] of one that
is only there. "delete" is one further up for a song without lyrics, but always the last one: "m," leads to it from the first.
And where the tiles of More are, by those in app.h: ENTRY["clock"] is APP_CLOCK, and so many presses of Next lead there from the first one;
SEL["clock"] is its place for expect:sel, one more, as there is a gap beside the first tile, which is as wide as the display.
For the shell: rows.py prints the name of every setting, its tile, and its place there."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "os/src"
MAIN = (SRC / "main.c").read_text()


def names(text, kind):
    return re.findall(rf"\b{kind}_(\w+)", re.search(rf"enum \{{ {kind}_[^}}]*\}}", text)[0])


class Row(int):
    def __new__(cls, tile, place):
        self = super().__new__(cls, place)
        self.tile = tile
        return self

    def __rmul__(self, step):
        return "next,wait:120," * self.tile + "play,wait:300," + step * int(self)


TILE = dict(re.findall(r"\[SET_(\w+)\] = G_(\w+)", MAIN))
ROW = {}
for name in names(MAIN, "SET"):
    ROW[name.lower()] = Row(names(MAIN, "G").index(TILE[name]), sum(TILE[n.upper()] == TILE[name] for n in ROW))
IN_SONG = names(MAIN, "SET")
IN_SONG = IN_SONG[:IN_SONG.index("TONE") + 1] + re.findall(r"\bSONG_(\w+)", re.search(r"enum \{ SET_[^}]*\}", MAIN)[0])
IN_SONG = {n.lower(): i for i, n in enumerate(IN_SONG)}
APPS = (SRC / "app.h").read_text()
ENTRY = {n.lower(): i for i, n in enumerate(names(APPS[:APPS.index("APPS,")] + "}", "APP"))}
SEL = {n: i + (i > 0) for n, i in ENTRY.items()}
# With More highlighted on Home: the recorder's tile in it, and opening that
AT_RECORDER = "play,wait:300,expect:screen=11," + "next,wait:120," * ENTRY["recorder"]
RECORDER = AT_RECORDER + "play,"

if __name__ == "__main__":
    for name, row in ROW.items():
        print(name, row.tile, int(row))
