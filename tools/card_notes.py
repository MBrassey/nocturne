#!/usr/bin/env python3
"""What a card was like when the player tried it (tools/player.py try card 3), as text.

  card_notes.py FILE   a file that player.py has kept

The player has measured all of it with its own clock (card_times() in os/src/trial.c). fetch() reads that from a player in USB recovery."""
import statistics
import struct
import sys
from pathlib import Path

FROM, UNTIL = 0x102000, 0x107000  # what survives the way into USB recovery
# struct trial_card in os/src/trial.h
MAGIC = 0x44524143
STEPS = ("starts", "counts", "starts again", "opens", "writes", "closes", "folder", "opens there", "one by one", "saves", "each saved", "reads", "deletes",
         "looks", "counts again")
PIECES, PIECE = 50, 4096
NOTES = struct.Struct(f"<I4B7I{len(STEPS)}I{2 * PIECES}I")
REFUSED = ("", "it is not the card that was in when you were asked", "it is locked", "the system does not write to it now",
           "it has something called A02TRY that is not from a trial")
UNKNOWN = 0xFFFFFFFF
KINDS = {1: "FAT12", 2: "FAT16", 3: "FAT32", 4: "exFAT"}
WHY = {100: "another size", 101: "OTHER CONTENTS", 102: "no room", 103: "took too long"}  # or what FatFs says


def fetch(peek):
    """The notes, or None. peek(address, size) -> bytes"""
    memory = peek(FROM, UNTIL - FROM)
    at = next((i for i in range(0, len(memory) - NOTES.size, 4) if struct.unpack_from("<I", memory, i)[0] == MAGIC and memory[i + 4] < len(REFUSED)), None)
    return None if at is None else memory[at:at + NOTES.size]


def size(n):
    return f"{n / 1e12:.2f} TB" if n >= 1e12 else f"{n / 1e9:.1f} GB"


def text(raw):
    """One line for each thing that was measured, in ms, and first of all what went wrong"""
    _, refused, kind, at, why, left, _card, sectors, cluster, clusters, before, after, *us = NOTES.unpack(raw)
    took, pieces = dict(zip(STEPS, us)), [us[len(STEPS) + i * PIECES:][:PIECES] for i in range(2)]
    out = [f"card: {size(sectors * 512)}, {KINDS.get(kind, 'nothing that can be read')}, {clusters} clusters of {cluster // 1024} KB"]
    if refused:
        return "\n".join(out + [f"NOTHING WAS DONE: {REFUSED[refused]}"])
    if why:
        out.append(f"IT FAILED at \"{STEPS[at]}\": {WHY.get(why, f'FatFs says {why}')}. What follows that was left out")
    out.append("SOMETHING MAY BE LEFT OF IT ON THE CARD: A02TRY.TMP or the folder A02TRY, which can be deleted" if left else "nothing of it is left on the card")
    if UNKNOWN in (before, after):
        out.append("WHAT IS FREE COULD NOT BE COUNTED")
    else:
        out.append(f"free: {after} clusters, {size(after * cluster)}, as before" if before == after else
                   f"FREE SPACE IS NOT AS BEFORE: {before} clusters then, {after} now")
    row = lambda ms, what: out.append(f"{ms / 1000:10.1f} ms  {what}")
    row(took["starts"], "the card starts, and its file system is read")
    row(took["counts"], "its free space is counted")
    row(took["starts again"], "it starts anew: nothing is known of it now, as after switching on")
    made, written, closed = (took[s] / 1000 for s in ("opens", "writes", "closes"))
    row((made + written + closed) * 1000, f"the first file, 4 KB: made {made:.1f}, written {written:.1f}, closed {closed:.1f}")
    row(took["folder"], "a new folder")
    row(took["opens there"], "a file in it is made")
    for name, what, each in zip(("one by one", "each saved"), ("one after the other", "each of them saved at once"), pieces):
        done = [t / 1000 for t in each if t]
        row(took[name], f"{PIECES} times 4 KB, {what}" + (f": one in {statistics.median(done):.1f}, the slowest in {max(done):.1f}" if done else ""))
    row(took["reads"], f"{PIECES * PIECE // 1024} KB are read again, and compared")
    row(took["deletes"], "all of it is deleted")
    row(took["counts again"], "its free space is counted once more")
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(text(Path(sys.argv[1]).read_bytes()))
