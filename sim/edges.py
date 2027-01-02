"""What the player adds to the songs themselves, for the tests that count samples: a song does not begin with a step, and does not end with one.
Everything between is the song, bit for bit."""
import array
import re
from pathlib import Path

# Behind the last song come so many samples of silence, in the first of which it dies away. fuzz.c proves that, and leaves them out by itself
DIE_AWAY = int(re.search(r"^#define DIE_AWAY (\d+)", (Path(__file__).resolve().parent / "../os/src/player.h").read_text(), re.M)[1])


def slope(s, before=(0, 0), channels=2):
    """The beginning of a song as the player makes it, join() in player.c written down once more: if its first sample is as far from the last one
    that was heard as no others behind it, it begins at that one, and is where it should be within a few ms. Another decoder has them as broken numbers"""
    if channels == 1:
        return slope([x for x in s for _ in (0, 1)], before)[0::2]
    s = s[:]
    off = [b - round(a) for a, b in zip(s, before)]
    if len(s) > 32 and 1000 + sum(abs(s[i + 2] - s[i]) for i in range(32)) <= 4 * sum(map(abs, off)):
        for i in range(len(s)):
            if not any(off):
                break
            s[i] = max(-32768, min(32767, s[i] + off[i & 1]))
            off[i & 1] = int(off[i & 1] * 63 / 64)
    return s


def falls_silent(s, at):
    """Has a song ended before sample `at` (s: left, right, left..) with nothing behind it? Then it falls into silence there, which is always as long"""
    for c in 0, 1:
        end, *rest = s[2 * at - 2 + c:2 * (at + DIE_AWAY)][::2]
        if len(rest) < DIE_AWAY or rest[0] not in (0, end) or any(y != int(x * 63 / 64) for x, y in zip(rest, rest[1:])):
            return False
    return True


def without_silence(b):
    """What the whole player (sim.c) was heard to play until its last song had ended, as bytes: without the silence behind it, which has to be there"""
    assert falls_silent(array.array("h", b), len(b) // 4 - DIE_AWAY), "no silence behind the last song"
    return b[:-4 * DIE_AWAY]


def one_by_one(b, *songs):
    """With which sample of what was heard (b) each of these songs begins, all as bytes. Every one has to be there from its first sample to its last; only
    the last one may still go on where b ends. Between two there is nothing, or the silence that one falls into while the next is not here yet"""
    b, begins = array.array("h", b), []
    at = bytes(b).find(songs[0][8000:16000]) // 4 - 2000
    for n, song in enumerate(songs):
        song = array.array("h", song)
        if n and falls_silent(b, at):
            at += DIE_AWAY
        want = slope(song[:4000], b[2 * at - 2:2 * at] if n else (0, 0)) + song[4000:]
        heard = b[2 * at:2 * at + len(song)]
        if heard != want[:len(heard)] or (len(heard) < len(song) and n + 1 < len(songs)):
            right = next((i for i, (x, y) in enumerate(zip(heard, want)) if x != y), len(heard)) // 2
            raise AssertionError(f"song {n + 1} of {len(songs)} begins with sample {at}, but only {right} of its {len(song) // 2} samples are right")
        begins.append(at)
        at += len(song) // 2
    return begins


def numbers(n):
    """Samples that tell their own numbers, up to a million of them: right in steps of 32, left as a line that turns round where there is no more room for
    it. So there is no step in them, and where two of them are faded into each other a number between both comes out"""
    out = []
    for i in range(n):
        up = i + 32768 & 0x1ffff
        out += min(up, 131071 - up) - 32768, i >> 5
    return out


def places_of(left, right):
    """Those numbers again"""
    out = []
    for a, b in zip(left, right):
        up = (b << 5) + 32768 & 0x1ffff
        out.append((b << 5) + (a + 32768 - up if up < 65536 else 131071 - up - a - 32768))
    return out
