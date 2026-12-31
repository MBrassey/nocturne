#!/usr/bin/env python3
"""A memo recorded by a real player, for developers: is it as long as it has to be, is nothing missing in it, and are its marks where
they were set? Needs numpy.

  memotest.py                   records one of two minutes, with a pause, three marks and a dark display. The player is on, with the system
                                built here installed, at a computer with Linux, and has a card or a storage of its own that can be written.
                                Nobody has to be there: the buttons are pressed over USB, and the volume is down to nothing meanwhile. What
                                comes from the microphone is counted, and how long writing takes. Then the player plays the memo, from mark
                                to mark, it is copied to this computer and looked at, and the player deletes it again: this one only, all
                                other recordings stay as they are
  memotest.py check MEMO.WAV... looks at memos that are on this computer already, each with its .MRK beside it
  memotest.py sound FILE.wav    makes five minutes of noise, to be played beside the player while it records. It is different at any
                                moment, so in a memo that has heard it every missing piece shows, with its place and its length"""
import contextlib
import re
import shutil
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

import drivetest
import livetest
import player
import usb
from livetest import check
from usb import NoReply, Problem

sys.path.insert(0, str(player.ROOT / "sim"))
from rows import MAIN, SEL, names  # noqa: E402: where the tiles are

RATE, HEAD, PIECE = 24000, 16384, 1536  # samples a second; bytes; samples in a piece, 64 ms (os/src/recorder.h)
SECONDS, ROOM = PIECE / RATE, 20  # ROOM: so many pieces can wait in the player
# Buttons, and seconds to wait. In the dark the first button only lights the display: so VOL (down), which does nothing here, comes before most of them.
PLAN = "play 19.5 down 1 m 39.4 down 1 m 9 play 10 play 24.5 down 1 m 23.7 down 1 back"
KEEP = player.HOME.parent / "player/memotest.WAV"  # the memo stays here, with its marks beside it


# ---------- a sound that is different at any moment ----------

def noise():
    """Five minutes of it, always the same, from 300 to 6000 Hz: what small loudspeakers can play and the microphone hears"""
    n = 300 * RATE
    f = np.fft.rfft(np.random.RandomState(1).standard_normal(n))
    f[: 300 * n // RATE] = f[6000 * n // RATE:] = 0
    x = np.fft.irfft(f, n)
    return (x / x.std()).astype(np.float32)


def write_noise(path):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes((np.clip(noise() * 0.15, -1, 1) * 32767).astype("<i2").tobytes())
    print(f"{path}: play it beside the player, about as loud as somebody who speaks, and begin before the recording does")


def even(x):
    """The room and the loudspeaker make some tones louder than others: that is taken out, and what lies beside the noise's own tones"""
    f = np.fft.rfft(x)
    hz, bands = np.fft.rfftfreq(len(x), 1 / RATE), np.arange(300, 6001, 100)
    for a, b in zip(bands, bands[1:]):
        band = slice(*np.searchsorted(hz, (a, b)))
        f[band] /= np.sqrt(np.mean(np.abs(f[band]) ** 2)) + 1e-9
    f[(hz < 300) | (hz >= 6000)] = 0
    return np.fft.irfft(f, len(x)).astype(np.float32)


def best(part, sound):
    """Where in the sound this part is, and how clearly: about 4 is chance"""
    n = 1 << (len(sound) + len(part)).bit_length()
    c = np.abs(np.fft.irfft(np.fft.rfft(sound, n) * np.conj(np.fft.rfft(part, n)), n))[: len(sound) - len(part) + 1]
    k = int(c.argmax())
    return k, c[k] / (np.sqrt(np.mean(c * c)) + 1e-9)


def heard(x):
    """[(place in the memo, how much earlier or later the noise was there)] in samples, for each piece in which it can be made out"""
    x, sound, out, at = even(x.astype(np.float32)), noise(), [], None
    near, last = 3 * PIECE, -RATE  # what is missing is mostly one piece or two
    for i in range(0, len(x) - 2 * PIECE, PIECE):
        if at is not None:
            a = max(i + at - near, 0)
            k, clear = best(x[i:i + 2 * PIECE], sound[a:i + at + 2 * PIECE + near])
            if clear > 6:
                at = a + k - i
                out.append((i, at))
                last = i
                continue
        if i - last >= RATE // 2 and i + RATE <= len(x):  # lost, or not found yet: anywhere
            k, clear = best(x[i:i + RATE], sound)
            last = i
            if clear > 9:
                at = k - i
                out.append((i, at))
    return out


def jumps(places):
    """[(second, milliseconds)]: from there on it is another moment of the noise, for good"""
    out, now = [], [at for _, at in places[:5]]
    for k, (i, at) in enumerate(places):
        usual, then = float(np.median(now[-5:])), [a for _, a in places[k:k + 4]]
        if len(then) == 4 and all(abs(a - usual) > 10 for a in then) and max(then) - min(then) < 10:
            out.append((i / RATE, (at - usual) / RATE * 1000))
            now = then
        elif abs(at - usual) <= 10:
            now.append(at)
    return out


# ---------- a memo ----------

def clock(s):
    return f"{int(s) // 60}:{s % 60:05.2f}"


def look(path, marks=None, pieces=None):
    """marks: at which seconds they were set. pieces: how many came from the microphone. Returns whether all is as it should be"""
    data, before = path.read_bytes(), len(livetest.results)
    print(f"{path}: {len(data)} bytes")
    if data[:4] != b"RIFF" or data[8:16] != b"WAVEfmt ":
        return check("it is a memo", False, data[:16].hex())
    kind = struct.unpack("<2H2I2H", data[20:36])
    all_, sound = struct.unpack_from("<I", data, 4)[0], struct.unpack_from("<I", data, HEAD - 4)[0]
    check("its header", kind == (1, 1, RATE, 2 * RATE, 2, 16) and (all_, sound) == (len(data) - 8, len(data) - HEAD) and data[HEAD - 8:HEAD - 4] == b"data", f"{kind}, {all_}, {sound}")
    x = np.frombuffer(data[HEAD:len(data) - len(data) % 2], "<i2")
    secs = len(x) / RATE
    n = len(x) / PIECE
    check("its length", n == int(n) if pieces is None else 0 <= n - pieces < 8, f"{clock(secs)}, {n:g} pieces" + ("" if pieces is None else f"; {pieces} were heard shortly before the end"))
    notes = path.with_suffix(".MRK")
    if notes.exists() or marks:
        text = notes.read_text() if notes.exists() else ""
        found = [int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in re.findall(r"^(\d+):(\d\d):(\d\d) MARK \d+$", text, re.M)]
        right = len(found) == text.count("\n") and found == sorted(found) and all(s <= secs for s in found)
        check("its marks", right and (marks is None or len(found) == len(marks) and all(abs(a - b) <= 1 for a, b in zip(found, marks))),
              " ".join(f"{s // 60}:{s % 60:02}" for s in found) + ("" if marks is None else "; set at " + " ".join(clock(s) for s in marks)))
    if not len(x):
        return check("there is something in it", False)
    loud = np.abs(x.astype(np.int32))
    parts = np.sqrt(np.mean(x[: len(x) // PIECE * PIECE].reshape(-1, PIECE).astype(np.float64) ** 2, axis=1))
    check("something is heard", loud.max() > 100 and np.mean(loud >= 32767) < 0.01,
          f"at most {loud.max() / 327.67:.0f} %, too loud {np.mean(loud >= 32767):.2%}, the quietest tenth {np.percentile(parts, 10):.0f} of 32767, on average {round(x.mean())}")
    same = np.flatnonzero(np.diff(np.concatenate(([1], (np.diff(x) != 0).astype(np.int8), [1])).nonzero()[0]) >= 48)  # 2 ms
    twice = [k for k in range(1, len(x) // PIECE) if (x[k * PIECE:(k + 1) * PIECE] == x[(k - 1) * PIECE:k * PIECE]).all()]
    check("nothing is still for 2 ms, or there twice", not len(same) and not twice, f"{len(same)}, {len(twice)}")
    places = heard(x)
    if len(places) < len(x) // PIECE // 2:
        print(f"      The noise is not in it ({len(places)} of {int(n)} pieces): then only the count and the clock can tell whether something is missing.")
        return all(livetest.results[before:])
    found = jumps(places)
    pauses, holes = [j for j in found if j[1] > 1500], [j for j in found if j[1] <= 1500]
    ends = [0, *(round(s * RATE) for s, _ in found), len(x)]
    a, b = max(zip(ends, ends[1:]), key=lambda e: e[1] - e[0])
    line = np.array([p for p in places if a + PIECE < p[0] < b - PIECE])
    slope = np.polyfit(*line.T, 1)[0] * 1e6 if len(line) > 50 else 0
    check("nothing is missing", not holes and abs(slope) < 300, f"the noise is clear in {len(places)} of {int(n)} pieces; " +
          ("; ".join(f"at {clock(s)} {ms:.0f} ms are missing" for s, ms in holes) or "no gaps") + "".join(f"; a pause of {ms / 1000:.2f} s at {clock(s)}" for s, ms in pauses) +
          f"; {slope:.0f} millionths between the two clocks")
    return all(livetest.results[before:])


# ---------- on the player ----------

def variable(name, program="recorder"):
    """Where this program has it in the system built here. Others have some of the same name."""
    lines = subprocess.run(["arm-none-eabi-objdump", "-t", player.ROOT / "os/a02os.elf"], capture_output=True, text=True, check=True).stdout.splitlines()
    return next(int(x.split()[0], 16) for x in lines if x.endswith(f"\t00000004 {name}") and x.split()[-3] in (f".{program}", f".{program}_vars"))


class Count:
    """How many pieces have come from the microphone, and when. A piece that nobody fetched in time would make the next ones late for good.
    The player writes as soon as two of them wait. While it does, it may not answer: then it began when it was asked, not when it answered."""

    def __init__(self, u):
        self.u, self.came, self.took, self.most = u, [], [], 0  # took: ms for each time something was written. most: how many waited at a time
        self.taken, self.written = variable("taken"), variable("written")

    def now(self):
        return self.u.words(self.taken, 1)[0]

    def watch(self, secs):
        end, before, was, when, last = time.time() + secs, self.now(), self.u.words(self.written, 1)[0], {}, 0
        while time.time() < end:
            asked = time.time()
            n, t = self.now(), time.time()
            if n == before + 1:
                self.came.append((n, t))
            when.update(dict.fromkeys(range(before + 1, n + 1), asked))
            done, before = self.u.words(self.written, 1)[0], n
            if done != was:
                self.took.append((time.time() - max(when.get(was + 2, t), last)) * 1000)  # t: the second one came after that
                was, last = done, time.time()
            self.most = max(self.most, n - done)
            if n in when and n - done < 2:  # nothing is under way until the next one comes
                time.sleep(max(0, min(end, when[n] + SECONDS * 0.8) - time.time()))
            else:
                time.sleep(0.002)

    def late(self):
        """(piece, ms) for every second of it: by how much they came later than the clock would have it, compared with the first second. The
        earliest of each second counts, as the others had to wait until the player had time to look."""
        by_second = {}
        for n, t in self.came:
            by_second.setdefault(n * PIECE // RATE, []).append((t - n * SECONDS, n))
        first, *rest = [min(v) for _, v in sorted(by_second.items()) if len(v) > 4] or [None]
        return [(n, (t - first[0]) * 1000) for t, n in rest]


@contextlib.contextmanager
def connected(secs):
    """The running player, as soon as it is there"""
    u, _ = livetest.found(secs)
    try:
        livetest.settled(u)
        yield u
    finally:
        u.close()


def built():
    """The beginning of the system built here"""
    return (player.ROOT / "os/a02os.bin").read_bytes()[:0xA000]


HEALTH = "stack never used", "gaps in the sound", "stalls", "errors of the card", "transfers that had to be repeated"


def health(u):
    """What the player notes about itself: struct record in os/src/crash.h, and struct tele in main.c"""
    v = u.words(player.RECORD, 16)
    return v[11], v[12], v[13], v[14], u.state()["sd_retries"], v[5] / 96000


def healthy(before, now):
    """Since it was switched on, or since this test began"""
    more = [b - a for a, b in zip(before[1:5], now[1:5])]
    check("the player has noticed no errors", not any(more), ", ".join(f"{n} {name}" for n, name in zip(more, HEALTH[1:])))
    check("  its stack has room", now[0] >= 1000, f"{now[0]} bytes were never used, {before[0]} before; {now[5]:.0f} ms at most between two looks at the sound, {before[5]:.0f} before")


def able(u):
    """Before anything is pressed: is it the system built here, whose places and variables are known, and is there something to record on?"""
    right = built()
    if sum(a == b for a, b in zip(u.peek(0x120000, len(right)), right)) < 0.97 * len(right):
        raise Problem("The player runs another system than the one built here. Nothing was pressed.")
    s = u.state()
    card, own = (s["mount"] >> n & 1 and 1 + (s["mount"] >> 16 + n & 1) for n in (0, 1))  # 2: it can be written. As in state() of player.py
    if max(card, own) < 2:
        raise Problem(f"No storage can be written, so the player cannot record: {('it finds no card', 'its card is locked')[card]}, and its built-in storage "
                      f"{('is not there', 'is read only')[own]}. Nothing was pressed.")
    if s["screen"] == 4:
        raise Problem("The player records just now. Nothing was pressed.")


def press(u, key):
    """Returns when the player has seen it and its state is the new one."""
    before = u.state()["keys"]
    u.key(key)
    if drivetest.until(lambda: u.state()["keys"] != before, 5) is None:
        raise Problem("The player does not answer its buttons.")
    beat = u.state()["beat"]
    drivetest.until(lambda: u.state()["beat"] > beat + 1, 5)


def to_recorder(u):
    """Home, More, Recorder. It is sure of the place before every Play, so that nothing else is ever opened."""
    for screen, place in (0, names(MAIN, "H").index("MORE")), (11, SEL["recorder"]):
        for _ in range(20):
            s = u.state()
            if s["screen"] != screen:
                raise Problem(f"The way to the Recorder leads to screen {s['screen']} instead of {screen}.")
            if s["sel"] == place:
                break
            press(u, "next")
        else:
            raise Problem(f"Entry {place} of screen {screen} cannot be reached.")
        press(u, "play")
    if u.state()["screen"] != 12:
        raise Problem(f"The Recorder does not open: screen {u.state()['screen']}.")


def record(u, plan):
    """Presses these buttons. Returns the memo's number, how many pieces it had shortly before the end, and at which seconds its marks were set."""
    runs, since, before, marks, parts = False, 0, 0, [], []  # since when; before: how many seconds there were until the pause
    for k in plan.split():
        if k not in u.KEYS:
            if runs:
                parts[-1].watch(float(k))
            else:
                time.sleep(float(k))
            continue
        if k == "back":
            pieces = parts[-1].now()
        u.key(k)
        if k == "m":
            marks.append(before + time.time() - since)
        elif k == "play" and runs:
            before, runs = before + time.time() - since, False
        elif k == "play":  # at first it may have to put its storage in order, and begins then
            there, c = drivetest.until(lambda: u.state()["screen"] == 4, 30) is not None, Count(u)
            since, runs, had = time.time(), True, c.now() if parts else 0
            if not there or drivetest.until(lambda: c.now() > had, 3) is None:
                raise Problem("The player does not record. Open its Recorder by hand: the display says why.")
            if not parts:
                number = u.words(variable("fnum"), 1)[0]
                print(f"      Memo {number} begins")
            parts.append(c)
    for i, c in enumerate(parts):
        late = c.late()
        end = late[-1][1] if late else 0
        first = next((n for n, ms in late if ms > 20), 0)
        check(f"part {i + 1}: every piece came from the microphone in time", late and abs(end) < 20,
              f"{len(c.came)} seen, the last ones {end:.1f} ms late" + (f", from {clock(first * SECONDS)} on" if first and end > 20 else ""))
        took = sorted(c.took) or [0]
        print(f"      written {len(took)} times: mostly in {took[len(took) // 2]:.0f} ms, one time in a hundred it took {took[-1 - len(took) // 100]:.0f} or more, at most {took[-1]:.0f}; "
              f"{c.most} of {ROOM} pieces waited at most")
    check("it is in the list again", drivetest.until(lambda: u.state()["screen"] == 12, 5) is not None)
    return number, pieces, marks


def play(u, marks):
    """The new memo is highlighted, so Play plays it. Next goes from mark to mark."""
    press(u, "play")
    there = drivetest.until(lambda: u.state()["screen"] == 100, 8) is not None
    began, at = u.state()["secs"], []
    time.sleep(1.5)
    check("Play plays it", there and 1 <= u.state()["secs"] - began <= 2)
    for _ in marks:
        press(u, "next")
        time.sleep(0.5)
        at.append(u.state()["secs"])
    check("  Next goes from mark to mark", all(0 <= a - int(b) <= 1 for a, b in zip(at, marks)), " ".join(f"{s // 60}:{s % 60:02}" for s in at))


def still(u):
    """To Home. If a song goes on there, Back leads to it, and Play pauses it. Returns whether nothing plays any more."""
    for _ in range(3):
        livetest.home(u)
        secs = u.state()["secs"]
        time.sleep(1.5)
        if u.state()["secs"] == secs:
            return True
        press(u, "back")
        if u.state()["screen"] == 100:
            press(u, "play")
    return False


def loudness(u):
    return u.peek(livetest.symbol("set"), 1)[0]  # struct settings: the volume comes first


def quietly(u, was, do):
    """Does it with the volume at nothing. Whatever has happened: afterwards the player is silent, at Home and as loud as it was."""
    volume = livetest.symbol("set")
    livetest.home(u)
    try:
        if not livetest.turn(u, volume, 0):
            raise Problem("The player's volume does not go down to nothing.")
        return do()
    finally:
        try:
            check("it is at Home and silent, and the volume is as before", still(u) and livetest.turn(u, volume, was), was)
        except Problem:  # the cable is out, or it hangs
            check("it is at Home and silent, and the volume is as before", False, f"not known. Perhaps it still records. The volume was {was}, and may be at nothing now")


def as_loud(was):
    """A player without settings of its own reads them again after its drives were shown, and they may be of the time when it was silent."""
    try:
        with connected(20) as u:
            check("the volume is as before", livetest.turn(u, livetest.symbol("set"), was), was)
    except Problem:
        check("the volume is as before", False, f"not known. It was {was}")


def recordings(number=0):
    """All that lies in the folders for recordings, as {(drive, name): (bytes, time)}. The memo with this number is copied to this computer"""
    KEEP.parent.mkdir(parents=True, exist_ok=True)
    for end in (".WAV", ".MRK") if number else ():  # of the last time: such marks would hide that there are none now
        KEEP.with_suffix(end).unlink(missing_ok=True)
    there = {}
    with usb.drives() as found:
        for d in found:
            _, at = drivetest.mounted(Path(d.device).name)
            for p in at.glob("REC/*"):
                there[d.name, p.name.upper()] = p.stat().st_size, int(p.stat().st_mtime)
                if number and p.stem.upper() == f"MEMO{number:04}":
                    shutil.copy(p, KEEP.with_suffix(p.suffix.upper()))
    return there


def asked(u):
    """What the question on the display is about: quest in os/src/main.c leads to a sign and then the name"""
    if u.state()["screen"] != 9:
        return None
    name = u.words(u.words(livetest.symbol("quest"), 2)[0], 2)[1]
    return u.peek(name, 84).split(b"\0")[0].decode("utf-8", "replace")


def delete(u, number):
    """Deletes this memo and nothing else: the answer is only yes if the question names it. The list opens with the one that was played last,
    and the others are asked about from there on. The player may have to stop it first: it is done when the list has one less."""
    to_recorder(u)
    count = variable("count", "memos")
    there = u.words(count, 1)[0]
    for _ in range(12):
        press(u, "next")
        name = asked(u)
        if name == f"Memo {number}":
            press(u, "down")
            if asked(u) != name or u.state()["sel"] != 1:
                raise Problem(f"The question has gone before it was answered. Memo {number} is still there; delete it by hand.")
            press(u, "play")
            return check("the player deletes it", drivetest.until(lambda: u.words(count, 1)[0] == there - 1, 15) is not None)
        if name is not None:
            press(u, "back")
        press(u, "down")
    raise Problem(f"Memo {number} is not where it has to be in the list. It is still there; delete it by hand.")


def main(a):
    if a[:1] == ["sound"] and len(a) == 2:
        write_noise(a[1])
        return 0
    if a[:1] == ["check"] and len(a) > 1:
        return not all([look(Path(p)) for p in a[1:]])
    if a:
        print(__doc__)
        return 2
    with connected(5) as u:
        def do():
            to_recorder(u)
            got = record(u, PLAN)
            play(u, got[2])
            return got
        able(u)
        before, loud = health(u), loudness(u)
        number, pieces, marks = quietly(u, loud, do)
        healthy(before, health(u))
    try:
        there = recordings(number)
        mine = {k for k in there if k[1] in (f"MEMO{number:04}.WAV", f"MEMO{number:04}.MRK")}
        if len({drive for drive, _ in mine}) != 1:  # on both: one of them was not there when the player looked for a free number
            raise Problem(f"Memo {number} is {'on both of' if mine else 'not on'} the player's drives, so nothing was deleted. Do that by hand, in the list of the Recorder.")
        look(KEEP, marks, pieces)
        with connected(20) as u:
            quietly(u, loud, lambda: delete(u, number))
        left = recordings()
        check("it is gone, and all others are as they were", left == {k: v for k, v in there.items() if k not in mine}, f"{len(left)} files are there")
    finally:
        as_loud(loud)
    print(f"{sum(livetest.results)} of {len(livetest.results)} went well")
    return not all(livetest.results)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, NoReply, KeyboardInterrupt, OSError) as e:
        sys.exit(usb.reason(e))
