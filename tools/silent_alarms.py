"""Alarms that nobody hears, to try on a player what the simulator cannot show: when the light comes and how, which button does what, how soon a song is there.

    python3 tools/silent_alarms.py A02OS.ALM 13:05 "13:15=/Music/Neon/Afterglow.mp3" "13:25=1:/Music/Drift/Paper Boats.mp3"

makes a file with three alarms for today (DATE=2026-12-31 for another day; 24 hours). Behind = stands a song as the player writes its place: 1: in front is the
built-in storage, nothing the card. Without a song it is First light. Their volume is 0, which nobody can choose on the player: everything goes on as it always
does, the song is played, too, but the sound output is closed.

1. Keep the player's own /A02OS.ALM (at the top of the built-in storage, or of the card, wherever its other files A02OS.* are), then switch off all alarms on the player.
2. Copy the new one there, open Alarms and leave it: only then the clock knows the next one. The player has to stay on, or it starts by itself for them.
3. Each switches itself off after it has rung. To break off, switch them off in Alarms before the file goes: what the clock knows would ring without it, too.
4. Put the first file back, open Alarms and leave it.

If the file cannot be read when it is time, the clock's registers ring instead, as for every alarm, and they know no silence: First light is heard, softly.
The timer is always heard."""
import datetime
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sim"))
from wakes import alm, moment, wake  # noqa: E402


def silent(day, *what):
    """the bytes of the file. day: 2026-12-31, what: as on the command line"""
    songs, wakes = [], []
    for one in what:
        at, _, song = one.partition("=")
        if song:
            songs.append(tuple(song.rsplit("/", 1)))
        wakes.append((moment(f"{day} {at:0>5}"), wake(at, vol=0, day=moment(day) // 1440, song=len(songs) if song else 0)))
    wakes.sort()
    return alm(*(w for _, w in wakes), songs=songs, next=wakes[0][0])


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    Path(sys.argv[1]).write_bytes(silent(os.environ.get("DATE", str(datetime.date.today())), *sys.argv[2:]))
    print(f"{len(sys.argv) - 2} silent alarms in {sys.argv[1]}")
