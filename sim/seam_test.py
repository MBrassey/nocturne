#!/usr/bin/env python3
"""One song after the other as if they were one: a recording that was cut into files sounds like the recording, in every format, and whatever somebody
does at such a moment, nothing of it is lost or comes twice. The display goes over to the next song when that is heard.
seam_test.py;  ONLY=text: only what has this in its name; SEED=N: another recording, other cuts and other moments; JOBS=N at the same time"""
import datetime
import mmap
import random
import re

import fat
import numpy as np
from cards import BYTE, D, SEED, card, every, own, run, settings, sh
from edges import DIE_AWAY, falls_silent, numbers, places_of, slope
from heard import EASY, LOSSLESS, LOSSY, NAMES, REAL, SILENT, START, begun, by_name, cuts, file, five, keys_of, listen, recording, sixteen, through, walk
from rows import ENTRY, IN_SONG

EARLY = 120  # so many ms before a song is heard its name may be there


def decoded(data, name):
    """what the song is, as another decoder has it"""
    f, n = D / f"out.{name}", 1 if name.startswith("mono") else 2
    f.write_bytes(data)
    return np.frombuffer(sh("ffmpeg", "-v", "error", "-i", f, "-f", "s16le", "-"), "<i2").reshape(-1, n).repeat(3 - n, axis=1).astype(int)


def album(parts, kind):
    return {f"/Music/An album/{i:02}.{kind}": x for i, x in enumerate(parts, 1)}


def gaps(out):
    return int(re.findall(r"(\d+) gaps", out)[-1])


def joined(kind, where="card"):
    """a recording, cut into five files: sample by sample the same, or as another decoder has the five; and one that halves the rate has to do it for all
    in a row. Bluetooth headphones get the same samples as the wire"""
    r = random.Random(f"{SEED} {kind}")
    hz, how = {**LOSSLESS, **LOSSY, **SILENT}[kind]
    x, half = recording(r, hz, 7), 1 + (hz > 64000)
    at = cuts(r, len(x), 5, int(hz * .7))
    files = [file(kind, hz, how, x[a:b], i) for i, (a, b) in enumerate(zip(at, at[1:]), 1)]
    place = dict(BUILTIN=own(D / "own.img", album(files, kind)), NAND=300) if where == "own" else dict(BTPAIRED=1) if where == "headphones" else {}
    img = card(D / "c.img", {"/Music/readme.txt": b"nothing"} if where == "own" else album(files, kind), "exfat", 100)
    first, later = ("wait:3500,next,play,wait:4500,expect:bt=5,back,wait:400,prev,wait:400,", "expect:headphones,") if where == "headphones" else ("", "")
    out, ear, begins = listen(img, first + START + "wait:5000," + later + "wait:5500", **place)
    assert gaps(out) == 0, out[-600:]
    assert [n for *_, n in begins] == [f"{i:02}.{kind}" for i in range(1, 6)], begins
    first, longer = begins[0][0], [(b[0] - a[0]) * half - (d - c) for a, b, c, d in zip(begins, begins[1:], at, at[1:])]
    if kind in SILENT:
        return f"nothing is known, nothing is cut: {[round(n * 1000 / hz) for n in longer]} ms longer"
    if kind in LOSSLESS and kind != "24.wav" and half == 1:
        whole = sixteen(x).astype(int)
    elif kind in LOSSLESS:  # as the player has the recording in one piece
        _, one, (a, *_) = listen(card(D / "one.img", album([file(kind, hz, how, x, 9)], kind), "exfat", 100), START + "wait:10500")
        whole = one[a[0]:a[0] + len(x) // half]
    elif half == 1:  # an MP3 file may speak of more samples than there were, and then it has them: 529 with ffmpeg 9.1, a part of a frame
        whole = fitted([decoded(f, kind)[:b - a + 576 * kind.endswith("mp3")] for f, a, b in zip(files, at, at[1:])])
    else:
        assert all(abs(n) < 2 * 1152 + 2 for n in longer), longer
        return "each half as many samples"
    have = ear[first:first + len(whole)]
    assert len(have) == len(whole) and not ear[first + len(whole) + EASY:].any(), (len(have), len(whole))
    off = np.abs(have - whole).max(axis=1)
    near = max(off[max(0, c // half - 2000):c // half + 2000].max() for c in at[1:-1])
    assert off.max() <= 3 * (kind in LOSSY), f"off by {off.max()} at sample {off.argmax()}, {near} at the cuts {at}"
    return f"{len(at) - 1} files, the same {len(whole)} samples" if not off.max() else f"off by {off.max()} at most, at the cuts by {near}"


def chained(streams, other=0):
    """the second song is an Ogg file in which several lie one behind the other, as in recordings of internet radio: it joins the one before, they join each other, and
    the third song joins the last of them. other: behind them lies one of another rate, which is left out. That is only known when its turn comes, and what waits to be
    saved is saved then, too, every few songs as short as these: so the third one may be late, by 30 ms at most"""
    r = random.Random(f"{SEED} chained {streams} {other}")
    hz, how = LOSSY["ogg"]
    x = recording(r, hz, 1.3 * (streams + 2))
    at = cuts(r, len(x), streams + 2, int(hz * .6))
    files = [file("ogg", hz, how, x[a:b], f"Part {i}") for i, (a, b) in enumerate(zip(at, at[1:]))]
    more = file("ogg", 48000, how, recording(r, 48000, 1), "Another") if other else b""
    img = card(D / "c.img", album([files[0], b"".join(files[1:-1]) + more, files[-1]], "ogg"), "exfat", 100)
    out, ear, begins = listen(img, START + f"wait:{1300 * streams + 5500}", GAPLOG=1)
    assert gaps(out) == 0 and [n for *_, n in begins] == ["01.ogg", "02.ogg", "03.ogg"], (begins, out[-900:])
    first, *inside, last = [decoded(f, "ogg")[:b - a] for f, a, b in zip(files, at, at[1:])]
    begin = begins[0][0]
    late = min(range(1 + other * hz * 3 // 100), key=lambda n: np.abs(ear[begin + at[-2] + n + EASY:][:999] - last[EASY:][:999]).sum())
    parts = [first, np.concatenate(inside), *[np.zeros((late, 2), int)] * (late > 0), last]
    whole = np.concatenate([fitted(parts[:2]), *parts[2:]]) if late else fitted(parts)
    have, spare = ear[begin:][:len(whole)], [int(ms) for ms in re.findall(r"^joined, (\d+) ms", out, re.M)]
    assert len(have) == len(whole) and not ear[begin + len(whole) + EASY:].any(), (len(have), len(whole))
    off = np.abs(have - whole).max(axis=1)
    off[at[-2]:at[-2] + late] = 0  # there the song before dies away
    assert off.max() <= 3, f"off by {off.max()} at sample {off.argmax()} of {len(whole)}, {at}, {out[-900:]}"
    return f"{streams + 2} songs in three files, all of their {at[-1]} samples, ready {spare} ms before, {late * 1000 / hz:.1f} ms of silence"


def fitted(parts):
    """as the player joins them: where one has ended far from where the next one begins, that one begins there, too, and comes to itself (join() in player.c)"""
    out = [parts[0]]
    for x in parts[1:]:
        away, x = out[-1][-1] - x[0], x.copy()
        if 1000 + np.abs(x[1:17] - x[:16]).sum() <= 4 * np.abs(away).sum():
            for c in 0, 1:
                d, i = int(away[c]), 0
                while d:
                    x[i, c], d, i = max(-32768, min(32767, x[i, c] + d)), int(d * 63 / 64), i + 1
        out.append(x)
    return np.concatenate(out)


def picture(w, h):
    return sh("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=1", "-frames:v", 1, "-f", "mjpeg", "-")


def joins(heard):
    """the longest silence between two songs, in samples"""
    return max((n for n, _, a, _ in heard[1:] if not a), default=0)


def found(ear, whole):
    """What was heard is this recording, with silence in some places: where, and how long. Behind it the sound comes to itself within EASY samples"""
    at, pos, quiet = 0, 0, []
    while True:
        n = min(len(ear) - at, len(whole) - pos)
        other = np.flatnonzero((ear[at:at + n] != whole[pos:pos + n]).any(axis=1))
        if not len(other):
            assert n == len(whole) - pos and not ear[at + n + EASY:].any(), f"{len(whole) - pos - n} samples are missing"
            return quiet
        at, pos = at + int(other[0]), pos + int(other[0])
        loud = ear[at:].any(axis=1)
        easy = int(np.argmax(~loud))  # the end of the last one
        assert easy <= EASY and loud[easy:].any(), f"wrong from sample {pos} on"
        n = easy + int(loud[easy:].argmax())
        if m := next((m for m in range(1, EASY) if not loud[n + m:n + m + 100].any()), 0):  # the last of that end, which has waited for more
            assert abs(ear[at + n:at + n + m]).max() < 400, f"wrong from sample {pos} on"
            n += m + int(loud[n + m:].argmax())
        assert n - easy > 100, f"wrong from sample {pos} on"
        # where the sound goes on is known EASY samples later
        here = at + n + EASY
        k = next((k for k in range(-4, EASY) if (ear[here:here + 30] == whole[pos + EASY + k:pos + EASY + k + 30]).all()), None)
        assert k is not None and abs(k) < 4, f"{k} samples are missing behind {pos}"
        quiet.append((pos, n))
        at, pos = here, pos + EASY + k


def missing(ear, whole):
    """which parts of a recording were not heard: [from, how many samples]. Nothing comes twice, and all of it in the right order"""
    place, last, parts = {k: i for i, k in enumerate(keys_of(whole).tolist())}, -1, []
    for k in [*keys_of(ear).tolist(), None]:
        i = len(whole) if k is None else place.get(k)
        if i is not None:
            assert last < i, f"sample {i} of the recording behind {last}"
            if i > last + 2:
                parts.append((last + 2, i - last - 2))
            last = i
    return parts


def in_order(ear, whole):
    """the same if there may be silence behind a few samples already: only of the beginnings behind silence nothing can be said"""
    parts = missing(ear, whole)
    assert all(n < EASY for _, n in parts), f"missing: {[p for p in parts if p[1] >= EASY]} of {len(whole)}"
    return parts


def tiny(kind, rows=0):
    """files that are shorter than a piece of sound, and some of a single sample: each between two others. Or many of them in a row. Opening the next one takes
    longer than they last, so there may be silence behind them, but nothing is missing"""
    r = random.Random(f"{SEED} tiny {kind} {rows}")
    hz, how = LOSSLESS[kind]
    long = [16 if kind == "flac" and n < 16 else n for n in (1, 2, 50, 100, 700, 880, 882, 883, 1000, 1151, 1152, 1153, 1, 1, 1, 2305, 20000, 30000)]
    r.shuffle(long)
    at = [0, *np.cumsum([9000, *(long if rows else [n for short in long for n in (short, r.randrange(6000, 9000))]), 9000])]
    x = recording(r, hz, at[-1] / hz)
    img = card(D / "c.img", album([file(kind, hz, how, x[a:b], i) for i, (a, b) in enumerate(zip(at, at[1:]))], kind), "exfat", 100)
    out, ear, begins = listen(img, START + "wait:12000")
    assert gaps(out) == 0 and not re.search("Can't", out), out[-900:]
    quiet = (in_order if rows else found)(ear[begins[0][0]:], sixteen(x).astype(int))
    assert rows or {n for n, _ in quiet} <= set(at[2::2]), (quiet, at)
    return f"{len(at) - 1} files, the same {len(x)} samples, silence behind {len(quiet)} of them"


def mixed():
    """one channel and two, another rate and the same: what has the same rate goes on, before another one it fades out"""
    r = random.Random(f"{SEED} mixed")
    kinds = [("wav", 44100, 2), ("wav", 44100, 1), ("flac", 48000, 2), ("hi.flac", 96000, 2), ("wav", 48000, 1), ("slow.wav", 16000, 1), ("slow.wav", 16000, 2),
             ("flac", 44100, 2), ("ape", 44100, 2)]
    files, songs, joins = {}, {}, []
    for i, (kind, hz, n) in enumerate(kinds):
        x, name = recording(r, hz, r.uniform(.8, 1.6)), chr(ord("A") + i)
        x = (np.stack([x[:, 0]] * 2, 1) if n == 1 else x)[:len(x) // 2 * 2]
        how = LOSSLESS[kind][1]
        files[f"/Music/An album/{i:02} {name}.{kind.rpartition('.')[2]}"] = file(kind, hz, how if how is None else [*how, "-ac", n], x, name)
        songs[name] = sixteen(x).astype(int)
        joins.append(bool(i) and min(hz, 48000) == min(kinds[i - 1][1], 48000))
    img = card(D / "one.img", {"/Music/An album/01 D.flac": files["/Music/An album/03 D.flac"]}, "exfat", 100)
    _, one, (a, *_) = listen(img, START + "wait:5000")  # as the player has it at half the rate
    songs["D"] = one[a[0]:a[0] + len(songs["D"]) // 2]
    out, ear, begins = listen(card(D / "c.img", files, "exfat", 100), START + "wait:15000")
    assert gaps(out) == 0 and begun(begins) == "".join(songs), (begins, out[-900:])
    got = walk(ear, begins[0][0], songs, out)
    assert through(got, songs) == "".join(songs) and len(got) == len(songs), got
    assert all((h == 0) == j for (h, *_), j in zip(got[1:], joins[1:])), (got, joins)
    return f"the silence between them: {[h for h, *_ in got[1:]]} samples"


def aloud(phones=0):
    """the loudspeaker is on from the first song to the last, whatever their rates are, and off when they are over. With headphones it never is"""
    r, files = random.Random(f"{SEED} aloud"), {}
    for i, (kind, hz) in enumerate([("wav", 44100), ("flac", 44100), ("wav", 48000), ("hi.flac", 96000), ("slow.wav", 16000), ("wav", 44100)], 1):
        files[f"/Music/An album/{i:02}.{kind.rpartition('.')[2]}"] = file(kind, hz, LOSSLESS[kind][1], recording(r, hz, 1), str(i))
    img = card(D / "c.img", files, "exfat", 100)
    steps = "ladder:660,wait:500," * phones + START + "wait:400," + f"expect:amp={1 - phones},wait:90," * 36 + "wait:3000,expect:amp=0"
    out, _, begins = listen(img, steps)
    assert gaps(out) == 0 and len(begins) == 6, out[-900:]


STILL = {"pause": "play,wait:700,play,wait:9000", "pause and next": "play,wait:400,texts,next,wait:9000", "off": "power,wait:900,back,wait:9000",
         "unplug": "ladder:837,wait:1500,ladder:660,wait:900,play,wait:9000", "card": "cardout,wait:200,cardin,wait:12000",
         "volup": "volup,wait:9000", "m": "m,wait:9000"}


def moments(key, kind="wav"):
    """a button around the moment when the second song begins, and the third: nothing is lost or comes twice, and the right song follows"""
    x, at, hz, img = five(kind)
    songs = by_name(sixteen(x).astype(int), at)
    begin = ("ladder:660," if key == "unplug" else "") + START
    out, _, begins = listen(img, begin + "heard,wait:8500")
    now = int(re.search(r"^heard \d+ at (\d+)", out, re.M)[1])
    assert begun(begins) == "ABCDE", begins
    r, went, n = random.Random(f"{SEED} {key}"), [], 0
    for song in (1, 2):
        for off in sorted(r.sample(range(-320, 420), 9)):
            out, ear, heard = listen(img, begin + f"wait:{begins[song][1] - now + off}," + STILL.get(key, f"{key},wait:9000"))
            where, n = f"{key} {off} ms after {NAMES[song]} began", n + 1
            try:
                order = through(walk(ear, heard[0][0], songs, out), songs)
            except AssertionError as e:
                raise AssertionError(f"{where}: {e}")
            assert gaps(out) == 0 or key == "card", (where, out[-500:])
            if key == "card":  # a knock: the song that was playing may go on or not
                assert "ABCDE".startswith(order[:-1]), (where, order)
                went.append(order)
            elif key == "pause and next":
                # in the pause one name is there: what was heard last belongs to that song, or is the end of the one before it, and Next leads to the one behind it
                named = NAMES.index(re.findall(r"\|\d\d (\w+)\|", re.search(r"^texts .*$", out, re.M)[0])[-1])
                then = "ABCDE"[named + 1:]
                assert order.endswith(then) and order.removesuffix(then)[-1].upper() in "ABCDE"[max(0, named - 1):named + 1], (where, NAMES[named], order)
                # it is the new one if at most 80 ms of the old one had still to be decoded: five pieces wait to be heard, 131 ms, and a button needs up to 30
                # until it counts
                assert named == song - 1 if off < -245 else named == song if off > 0 else named in (song - 1, song), (where, NAMES[named], order)
            elif key in STILL:
                assert order == "ABCDE", (where, order)
            elif key == "next":  # it was meant for the song before as long as nobody can have heard the new one
                assert order.upper() == "ABCDE" and order[song + 1:] == "ABCDE"[song + 1:], (where, order)
                assert order[song].isupper() if off < 180 else order[song].islower() if off > 330 else True, (where, order)
            else:  # before the first one comes the last
                assert order[-1] == "E", (where, order)
    return f"{n} moments {' '.join(went)}"


def alarm(song):
    """one that rings around the moment when this song begins: the music makes way for it, and then goes on with the song that was there"""
    from wakes import EVERY, alm, wake
    x, at, hz, img = five("wav", 2.0, **{"/A02OS.ALM": alm(wake("7:00", EVERY)), "/A02OS.CFG": settings(0, theme=0)})
    songs, seven = by_name(sixteen(x).astype(int), at), datetime.datetime(2026, 12, 29, 7)
    _, _, begins = listen(img, START + "wait:9000", CLOCK=str(seven - datetime.timedelta(minutes=20)))
    r, went, late = random.Random(f"{SEED} alarm {song}"), [], 0
    answer = "until:rings=1,state,wait:1500,expect:aloud,ladder:560,wait:1300,ladder:837,wait:3600,expect:rings=0,expect:playing=1,"  # Back is held
    for off in (0, *sorted(r.sample(range(-320, 420), 8))):
        when = begins[song][1] + off - late
        clock = seven - datetime.timedelta(seconds=(when + -when % 1000) // 1000)
        out, ear, heard = listen(img, f"wait:{-when % 1000}," + START + answer + "wait:12000", CLOCK=str(clock))  # until all five are over
        rang = int(re.search(r"^(\d+) ms: ", out, re.M)[1]) - (-when % 1000) - begins[song][1]  # so long after the song began
        late = late or rang  # the clock is not looked at all the time
        rest = walk(ear, next(n for n, _, name in reversed(heard) if name[3] == NAMES[song + 1][0]), songs, out)
        names = re.sub(r"(.)\1", r"\1", begun(heard)), through(rest, songs).lstrip("abcde")
        assert gaps(out) == 0 and names == ("ABCDE", "ABCDE"[song + 1:]), (off, rang, heard, rest, out[-900:])
        went.append(f"{rang} {begun(heard)}")
    return ", ".join(went)


def changed(kind, tone=0, speed=0):
    """with the equalizer, or at another speed: as the recording in one piece"""
    r = random.Random(f"{SEED} changed {kind}")
    hz, how = {**LOSSLESS, **LOSSY}[kind]
    x = recording(r, hz, 7)
    at, cfg, ears = cuts(r, len(x), 5, int(hz * .7)), {"/A02OS.CFG": settings(tone << 4, f"/Music/An album/01.{kind}", theme=0, speed=speed)}, []
    for parts in (at, [0, len(x)]):
        img = card(D / "c.img", album([file(kind, hz, how, x[a:b], i) for i, (a, b) in enumerate(zip(parts, parts[1:]), 1)], kind) | cfg, "exfat", 100)
        out, ear, begins = listen(img, "wait:3500,play,wait:13500")  # Home goes on with that song
        assert gaps(out) == 0 and len(begins) == len(parts) - 1, out[-600:]
        ears.append(ear[begins[0][0]:])
    n, plain = min(map(len, ears)), x[::1 + (hz > 64000)][:9000]
    assert speed or np.abs(ears[0][3000:9000] - sixteen(plain)[3000:]).max() > 500, "the equalizer does nothing"
    off = np.flatnonzero((ears[0][:n] != ears[1][:n]).any(axis=1))
    if speed == 4 and len(off):  # at twice the speed tempo.c chooses among what there is, and where songs meet that is another part: as loud at each moment
        loud = [np.sqrt((x[:n // 800 * 800].reshape(-1, 1600).astype(float) ** 2).mean(axis=1)) for x in ears]
        assert len(ears[0]) == len(ears[1]) and np.abs(loud[0] - loud[1]).max() < .15 * loud[1].max(), f"{loud[0].round()} and {loud[1].round()}, cuts {at}"
        return f"{n} samples, as loud at each moment"
    assert not len(off) and len(ears[0]) == len(ears[1]), f"{len(ears[0])} samples and {len(ears[1])}, others from {off[:1]} on, cuts {at}"
    return f"the same {n} samples"


PACE = (1, 1.25, 1.5, 1.75, 2, .75)  # by the numbers that the settings have for them
ON = "wait:3500,play,"  # Home goes on with the song that the settings name


def numbered(name, kind, secs, speed, **more):
    """five songs whose samples tell their own numbers, one row through all of them, and settings with that speed: where they meet, and the card"""
    r, (hz, how) = random.Random(f"{SEED} {name} {kind} {speed}"), LOSSLESS[kind]
    n = int(hz * secs * 5)
    at = next(at for at in iter(lambda: cuts(r, n, 5, int(hz * secs * .7)), None) if all(3000 < abs((x & 0xffff) - 32768) for x in at))
    x = np.array(numbers(n)).reshape(-1, 2) / 32767
    files = album([file(kind, hz, how, x[a:b], i) for i, (a, b) in enumerate(zip(at, at[1:]), 1)], kind)
    return r, at, hz, card(D / "c.img", files | {"/A02OS.CFG": settings(0, f"/Music/An album/01.{kind}", theme=0, speed=speed)} | more, "exfat", 100)


def counted(ear, at, hz):
    """Such songs, at any speed: from each sample to the next one their number goes on by a few at most, also from song to song, as it does where the
    speed is made. Where there is silence one has come to its very last sample, and the one behind it begins with its first. [(from which number, to which,
    how many samples were heard)], one for all that was heard without silence between"""
    whole, loud, u, parts = np.array(numbers(at[-1])).reshape(-1, 2), np.flatnonzero(ear.any(axis=1)), hz // 320, []
    rest = np.flatnonzero(np.diff(loud) > 99)
    for a, b in zip([0, *loud[rest + 1] - 1], [*loud[rest] + 1, loud[-1] + 1]):
        part = ear[a:b]
        first = next((n for n in at[:-1] if (part[:2 * u].ravel() == slope(whole[n:n + 2 * u].ravel().tolist())).all()), None)
        assert first is not None, f"no song begins with {part[:4].tolist()}, behind {parts}"
        for last in at[1:]:
            end = [v := whole[last - 1].tolist()]
            while any(v):
                end.append(v)
                v = [int(x * 63 / 64) for x in v]
            if len(part) >= len(end) and (part[-len(end):] == end).all():
                break
        else:
            raise AssertionError(f"no song ends at sample {b}, behind {parts} and {first}")
        easy = EASY if first else 0  # out of silence it takes as long to come to itself
        where = np.array(places_of(*part[easy:len(part) - len(end) + 1].T.tolist()))
        assert 0 <= where[0] - first <= 2 * easy + 9 * u and where[-1] == last - 1, (first, where[0], where[-1], last)
        odd = [i for i in np.flatnonzero((np.diff(where) < -3) | (np.diff(where) > 8)) if abs((where[i] & 0xffff) - 32768) > 1500]
        assert not odd, f"behind number {where[odd[0]]} comes {where[odd[0] + 1]}; the songs meet at {at}"
        parts.append((first, last, len(part) - len(end) + 1))
    assert [0, *(b for _, b, _ in parts)] == [*(a for a, _, _ in parts), at[-1]], (parts, at)
    return parts


def pace(speed, kind="wav"):
    """at any speed five songs are like one: nothing between them, and nothing missing but what makes them faster"""
    _, at, hz, img = numbered("pace", kind, 1.6, speed)
    out, ear, begins = listen(img, ON + f"wait:{int(8000 / PACE[speed]) + 1500}")
    parts = counted(ear[begins[0][0]:], at, hz)
    off = parts[0][2] * PACE[speed] - at[-1]
    assert gaps(out) == 0 and len(parts) == 1 and len(begins) == 5 and abs(off) < .045 * hz, (off, parts, out[-900:])
    return f"{at[-1]} samples as {parts[0][2]}, {round(off * 1000 / hz)} ms off in the end"


LATE = [int(1000 * 1.15 ** i) for i in range(17)]  # so many us for each command: from cards that are just fast enough to some that are not
LATER = {kind: [us // 4 for us in LATE] for kind in ("ogg", "96.ogg")}  # an Ogg song takes 30 ms more before it begins, for its code books


def queued(img, steps, sector, first):
    """as listen(), with such a card; but the pieces one after the other as they went to the output, without the time in which there was none. They begin where
    these samples are for the first time: before that come those of the start's own sound"""
    pcm = D / "pcm"
    pcm.unlink(missing_ok=True)
    out, _, begins = listen(img, steps, SECTOR=sector, PCM=pcm)
    x = np.fromfile(pcm, "<i2").reshape(-1, 2).astype(int)
    at = 0 if first is None else next((i for i in np.flatnonzero((x[:, 0] == first[0][0]) & (x[:, 1] == first[0][1])) if np.array_equal(x[i:i + len(first)], first)), None)
    assert at is not None, (sector, "the first song does not begin", out[-600:])
    return out, x[at:], begins


def pace_late(speed, kind="wav"):
    """..and on cards that are too slow for that: then there is silence before some of them, and each is whole all the same, whenever it comes"""
    _, at, hz, img = numbered("late", kind, 1, speed)
    went = []
    for sector in LATE:
        out, pieces, begins = queued(img, ON + f"wait:{int(5000 / PACE[speed]) + 4000}", sector, np.array(slope(numbers(99))).reshape(-1, 2))
        try:
            parts = counted(pieces, at, hz)
        except AssertionError as e:
            raise AssertionError(f"{sector} us for each command: {e}")
        assert gaps(out) == 0 and len(begins) == 5, (sector, begins, out[-900:])
        went.append(len(parts) - 1)
    assert 0 in went and max(went) > 2, went
    return f"{went} of 4 behind silence"


def faster(speed, kind="wav", n=12):
    """one step more, chosen around the moment when a song begins: that one and all behind it are heard whole. Back at 1x there is silence once"""
    r, at, hz, img = numbered("faster", kind, 3, speed)
    there = ON + "wait:300,m,wait:400,expect:screen=8," + "down,wait:100," * IN_SONG["speed"]
    page = dict(DRAW=4500)  # this page takes 30 ms at most on a player, and 60 with this. With the usual time for a strip, 120, the next song could be late by 6 ms
    out, _, begins = listen(img, there + "heard,wait:12000", **page)
    now = int(re.search(r"^heard \d+ at (\d+)", out, re.M)[1])
    soon, silent = [i for i in range(1, 4) if begins[i][1] > now + 400], []
    for off in sorted(r.sample(range(-330, 250), n)):
        song = r.choice(soon)
        out, ear, heard = listen(img, there + f"wait:{begins[song][1] - now + off},play,wait:{int(at[-1] / hz / min(PACE[speed], PACE[(speed + 1) % 6]) * 1000)}", **page)
        try:
            parts = counted(ear[heard[0][0]:], at, hz)
        except AssertionError as e:
            raise AssertionError(f"{off} ms after the beginning of song {song + 1}: {e}")
        assert gaps(out) == 0 and len(heard) == 5 and len(parts) <= 1 + (speed == 5), (off, song, parts, out[-900:])
        silent.append(len(parts) - 1)
    return f"{n} moments, silence {sum(silent)} times"


def late(tone=0, speed=0):
    """A file that begins with something else than music: how many samples a second it has is only known when that has been read. It sounds like the same
    file without that, also with the equalizer and at another speed."""
    hz, how = SILENT["bare.mp3"]
    song, cfg = file("bare.mp3", hz, how, recording(random.Random(f"{SEED} late"), hz, 4), 1), settings(tone << 4, "/Music/An album/01.mp3", theme=0, speed=speed)
    ears = []
    for before in b"", b"This is no music. " * 700:
        img = card(D / "c.img", {"/Music/An album/01.mp3": before + song, "/A02OS.CFG": cfg}, "exfat", 100)
        out, ear, begins = listen(img, "wait:3500,play,wait:7500")  # Home goes on with that song
        assert gaps(out) == 0 and len(begins) == 1, out[-900:]
        ears.append(ear[begins[0][0]:])
    assert len(ears[0]) > hz * 2 and np.array_equal(*ears), f"{len(ears[0])} samples and {len(ears[1])}"
    return f"the same {len(ears[0])} samples"


def timed(kind, hz, how):
    """the time on show is that of what is heard, also where a song has more samples than the player gives out"""
    x = recording(random.Random(f"{SEED} timed"), hz, 7)
    img = card(D / "c.img", album([file(kind, hz, how, x, 1)], kind.rpartition(".")[2]), "exfat", 100)
    out, _, begins = listen(img, START + ",".join(["wait:1000,state"] * 6))
    told = [((int(ms) - begins[0][1]) / 1000, int(secs)) for ms, secs in re.findall(r"^(\d+) ms: \S* (\d+) of", out, re.M)]
    assert gaps(out) == 0 and len(told) == 6 and all(-.15 < heard - secs < 1.15 for heard, secs in told), (told, out[-300:])
    return f"{told[-1][1]} s after {told[-1][0]}"


def put_off(inside):
    """what somebody chooses while a song plays that needs much of its file is not written before all of that has been read, and the next song joins it all
    the same"""
    _, at, hz, img = five("hi.flac", 6.0, inside=inside, **{"/A02OS.CFG": settings(0, theme=0)})
    log = D / "writes"
    place = dict(BUILTIN=img, BUILTIN_WRITE=0, NAND=300, NANDLOG=log) if inside else dict(WLOG=log)
    img = card(D / "c.img", {"/Music/readme.txt": b"nothing"}) if inside else img
    steps = START + "wait:800,m,wait:400," + "down,wait:100," * IN_SONG["repeat"] + "play,wait:400,back,wait:"
    for more, songs in (300, "A"), (at[1] * 1000 // hz + 1500, "AB"):
        log.write_bytes(b"")
        out, ear, begins = listen(img, steps + str(more), GAPLOG=1, **place)
        wrote = log.read_bytes()
        wrote = {wrote[m.start() + 18] for m in re.finditer(b"C20A\6", wrote)} - {1}  # the settings have a number that grows each time; 1 is that of settings()
        assert gaps(out) == 0 and begun(begins)[:2] == songs and len(wrote) == len(begins) - 1, (wrote, out[-900:])
    loud = np.flatnonzero(ear[begins[0][0]:begins[1][0] + 2000].any(axis=1))
    late = int(np.diff(loud).max()) - 1
    assert late <= 3, (late, begins, out[-900:])
    return f"{late} samples between them, {re.findall(r'^joined, .*', out, re.M)}"


def short_ones(kind):
    """songs of less than ten seconds: the place in each is saved once, while its end is heard. So the next one joins it, however slowly the card writes, and when
    the power is gone all of a sudden the music goes on there"""
    x, at, hz, img = five(kind, 3, **{"/A02OS.CFG": settings(0, theme=0)})
    log = D / "writes"
    log.unlink(missing_ok=True)
    out, ear, begins = listen(img, START + "wait:17000", GAPLOG=1, WRITE=12000, WLOG=log)
    saved = [log.read_bytes()[i + 4:i + 516] for i in range(0, log.stat().st_size, 516)]
    saved = [(s[284:].split(b"\0")[0].decode()[3], int.from_bytes(s[24:27], "little")) for s in saved if s[:5] == b"C20A\6"]
    assert gaps(out) == 0 and out.count("\njoined") == 4 and begun(begins) == "ABCDE", out[-900:]
    assert [n for n, _ in saved[:5]] == list("ABCDE") and all(b - a - hz < s * hz + hz / 2 for a, b, (_, s) in zip(at, at[1:], saved)), (saved, at, hz)
    if kind in LOSSLESS:
        got = walk(ear, begins[0][0], by_name(sixteen(x).astype(int), at), out)
        assert joins(got) == 0 and len(got) == 5, got
    listen(img, START + f"wait:{begins[2][1] - begins[0][1] + 900}", WRITE=12000)
    after = run(img, "wait:3500,play,wait:4000", OVER=D / "over", EAR=D / "ear", **REAL)
    third = int(re.search(r"^begins (\d+) at \d+: 03", after, re.M)[1])
    loud = np.flatnonzero(np.fromfile(D / "ear", "<i2").reshape(-1, 2)[:third].any(axis=1))
    rest = third - loud[np.flatnonzero(np.diff(loud) > hz // 10)[-1] + 1]  # of the second one: what came behind the sound of the start
    assert 0 < rest < 2.2 * hz, (rest, after[-600:])
    return f"{re.findall(r'^joined, ([0-9]+) ms', out, re.M)} ms before, {saved}"


def strangers():
    """songs that have nothing to do with each other: where one that is loud at its end meets another one there is no step, but both are soft for a moment"""
    r, songs, hz = random.Random(f"{SEED} strangers"), {}, 44100
    for name in NAMES:
        n, hum = r.randrange(40000, 70000), r.uniform(40, 90)
        t = np.arange(n) / hz  # deep notes, in the middle of a wave at both ends
        songs[name[0]] = sixteen(np.stack([.5 * np.cos(2 * np.pi * hum * t + r.uniform(-1, 1)), -.4 * np.cos(2 * np.pi * 1.5 * hum * t)], 1)).astype(int)
    files = {f"/Music/An album/{i:02} {n}.wav": file("wav", hz, LOSSLESS["wav"][1], songs[n[0]] / 32767, n) for i, n in enumerate(NAMES, 1)}
    out, ear, begins = listen(card(D / "c.img", files, "exfat", 100), START + "wait:9000")
    first = begins[0][0]
    have, whole = ear[first:], np.concatenate(list(songs.values()))
    assert gaps(out) == 0 and not have[len(whole) + EASY:].any(), out[-600:]
    ends = np.cumsum([0, *map(len, songs.values())])
    step = np.abs(np.diff(have, axis=0, prepend=0)).max()
    assert step < 700, f"a step of {step} at sample {np.abs(np.diff(have, axis=0, prepend=0)).max(axis=1).argmax()}, {ends}"
    off = np.flatnonzero((have[:len(whole)] != whole).any(axis=1))
    assert np.abs(off[:, None] - ends).min(axis=1).max() <= EASY, "more than the ends are changed"
    return f"no step above {step}"


def spoiled():
    """files that are damaged, cut off or empty between the others: these are heard from the beginning to the end, and what is left of a file joins them"""
    x, at, hz, img = five("wav")
    songs, rubbish = by_name(sixteen(x).astype(int), at), random.Random(SEED).randbytes(60000)
    wav = {n[0]: file("wav", hz, LOSSLESS["wav"][1], x[a:b], n) for n, a, b in zip(NAMES, at, at[1:])}
    flac = file("flac", hz, [], x[at[3]:at[4]], "Delta")
    flac = flac[:flac.rindex(b"\xff\xf8", 0, len(flac) * 2 // 3) + 500]  # of its last block there is not even one channel: else the player gives out more of it than ffmpeg
    songs["D"], other = decoded(flac, "flac"), recording(random.Random(f"{SEED} other"), hz, 1)
    songs["F"] = sixteen(other).astype(int)[:3000]  # its file ends there, and says something else
    header = file("flac", hz, [], x[at[0]:at[1]], "Golf")
    header = header[:header.index(b"\xff\xf8")]  # all of a song but for its sound
    golf = header + rubbish * 20
    files = {"00 Golf.flac": golf, "01 Alpha.wav": wav["A"], "02 Rubbish.mp3": rubbish, "03 Bravo.wav": wav["B"], "04 Empty.flac": b"",
             "05 Charlie.wav": wav["C"], "06 Delta.flac": flac, "07 Echo.wav": wav["E"], "08 Rubbish.m4a": rubbish,
             "09 Alpha.wav": wav["A"], "10 Rubbish.ogg": rubbish,
             "11 Foxtrot.wav": file("wav", hz, LOSSLESS["wav"][1], other, "Foxtrot")[:-4 * (len(other) - 3000)], "12 Charlie.wav": wav["C"],
             "13 Golf.flac": golf, "14 Alpha.wav": wav["A"], "15 Golf.flac": header}
    out, ear, begins = listen(card(D / "c.img", {f"/Music/An album/{n}": b for n, b in files.items()}, "exfat", 100), START + "wait:20000")
    got = walk(ear, begins[0][0], songs, out)
    names = through(got, songs)
    assert names == "ABCDEAFCA" and [bool(h) for h, *_ in got[1:]] == [True, True, False, False, True, True, False, True], (names, got, out[-900:])
    return f"{names}, silence between them: {[h for h, *_ in got[1:]]}"


def slow(sector, kind="wav"):
    """a card that is too slow for that: there is silence between two songs again, but soft on both sides, and the right name at the right time"""
    x, at, hz, img = five(kind, 2.5)
    songs = by_name(sixteen(x).astype(int), at)
    out, ear, begins = listen(img, START + "wait:20000", SECTOR=sector, SEEN="|".join(NAMES))
    got = walk(ear, begins[0][0], songs, out)
    assert through(got, songs) == "ABCDE", got
    late = name_late(out, begins)
    assert all(-EARLY <= x <= sector / 9000 * 500 + 30 for x in late), late
    return f"{[h for h, *_ in got[1:]]} samples between them, the name {late} ms after the song"


def ends(kind):
    """Such a card, and songs that end anywhere in a piece. What is left of one and the silence behind it may fill more than the next piece: then the first
    one that the song behind it gives away has nothing of that yet. It is heard from its first sample to its last all the same, and does not stop"""
    r, (hz, how) = random.Random(f"{SEED} ends {kind}"), LOSSLESS[kind]
    least, piece = hz // 50, 1152
    rest = [1, 192, 193, least - 1, least, piece - 1, *r.sample(range(max(192, 2 * least - 960) + 1, least - 1), 6)]
    r.shuffle(rest)
    at = [0, *np.cumsum([int(hz * .7) // piece * piece + n for n in rest]).tolist()]
    x = recording(r, hz, at[-1] / hz + 1)[:at[-1]]
    songs = {chr(ord("A") + i): sixteen(x[a:b]).astype(int) for i, (a, b) in enumerate(zip(at, at[1:]))}
    img = card(D / "c.img", album([file(kind, hz, how, x[a:b], i) for i, (a, b) in enumerate(zip(at, at[1:]))], kind), "exfat", 100)
    out, ear, begins = listen(img, START + "wait:20000", SECTOR=20000 if hz < 20000 else 7000)
    got = walk(ear, begins[0][0], songs, out)
    late = sum(h > 0 for h, *_ in got[1:])
    assert gaps(out) == 0 and through(got, songs) == "".join(songs) and late > 8, (gaps(out), late, got, out[-900:])
    return f"{len(rest)} songs, {late} of them behind silence"


def in_bits(kind):
    """Such cards again, and songs of which the decoder makes only a few samples at a time: before the first piece of one is whole, more of it has to be read.
    If the last piece of the one before begins just then, no silence may come between those samples and the others, or in their place"""
    r, (hz, how) = random.Random(f"{SEED} in bits {kind}"), {**LOSSLESS, **LOSSY, **SILENT}[kind]
    x, ramp = recording(r, hz, 6), np.linspace(0, 1, hz // 50)[:, None]
    at, files, songs, went = cuts(r, len(x), 7, int(hz * .6)), [], [], []
    for a, b in zip(at, at[1:]):  # they begin and end softly: so none of them has to be changed where it meets another one
        x[a:a + len(ramp)] *= ramp
        x[b - len(ramp):b] *= ramp[::-1]
        files.append(file(kind, hz, how, x[a:b], len(files)))
        _, ear, ((n, *_),) = listen(card(D / "one.img", album(files[-1:], kind), "exfat", 40), START + "wait:3000")
        songs.append(ear[n:len(ear) - DIE_AWAY])
        assert falls_silent(ear.ravel(), len(ear) - DIE_AWAY)
    img = card(D / "c.img", album(files, kind), "exfat", 100)
    for sector in LATER.get(kind, LATE):
        out, pieces, _ = queued(img, START + "wait:20000", sector, songs[0][:999])
        flat, n, behind = pieces.ravel(), 0, 0
        for i, song in enumerate(songs):
            if i and falls_silent(flat, n):
                n, behind = n + DIE_AWAY, behind + 1
            right = (pieces[n:n + len(song)] == song[:len(pieces) - n]).all(axis=1)
            assert right.all() and len(right) == len(song), f"{sector} us: song {i + 1} begins with sample {n}, {behind} behind silence; its sample {right.argmin()} of {len(song)} is wrong"
            n += len(song)
        assert gaps(out) == 0 and falls_silent(flat, n), (sector, gaps(out), out[-600:])
        went.append(behind)
    assert min(went) < 2 and max(went) > 3, went
    return f"{went} of {len(songs) - 1} behind silence"


def hard_on_slow(kind):
    """The songs that need the most, on those of these cards that are fast enough for them. Where the rate is halved one goes over into the other, so their
    samples are only counted"""
    _, _, _, img = five(kind, 1)
    _, whole, _ = queued(img, START + "wait:12000", 225, None)
    went = []
    for sector in LATER.get(kind, LATE)[:7]:
        out, pieces, begins = queued(img, START + "wait:20000", sector, None)
        behind, odd = divmod(len(pieces) - len(whole), DIE_AWAY)
        assert gaps(out) == odd == 0 and begun(begins) == "ABCDE", (sector, behind, odd, begins, out[-600:])
        went.append(behind)
    return f"{went} of 4 behind silence"


# while the five songs come over and over
HOME = "back,wait:200,back,wait:200,back,wait:400"
BUSY = {"dark": "wait:50000,expect:dark",
        "lists": "back,wait:400" + ",down,wait:130" * 30 + ",m,wait:130" * 20 + ",back,wait:400" + ",down,wait:130" * 20 + ",back,wait:400,expect:screen=0"
                 + ",next,wait:200" * 20,
        "settings": HOME + ",next,wait:200" * 5 + ",play,wait:900,expect:screen=6" + ",down,wait:200,play,wait:500" * 4 + ",down,wait:200,back,wait:400" * 4,
        "menu": "m,wait:700,down,wait:200,down,wait:200,back,wait:700," * 8 + "wait:100"}
def songs_of(img):
    return sorted((e for e in fat.Volume(fat.Sparse(img)).tree() if e.path.startswith("/Music/An album/")), key=lambda e: e.path)


def sector(img, n, at):
    """where on that storage this byte of the n-th song is"""
    v, e = fat.Volume(fat.Sparse(img)), songs_of(img)[n]
    return (v.base + v.at(v.chain(e.start, e.whole, e.size)[at // v.size]) + at % v.size) // 512


def unreadable(kind, where="card"):
    """A place that nobody can read: in the last second of a song, in its last sector, in the first second of the next one, at its very beginning, or from the one
    into the other. All the rest is heard: the song goes on a second later if there is that much of it, and the next one follows. (Some decoders look for the new
    place around the old one, and then it is three seconds)"""
    x, at, hz, img = five(kind, 4.0, inside=where == "own")
    place, r, said = dict(BUILTIN=img, NAND=300) if where == "own" else {}, random.Random(f"{SEED} unreadable {kind} {where}"), []
    other = card(D / "none.img", {"/Music/readme.txt": b"nothing"}, "exfat", 100) if where == "own" else img
    sizes = [e.size for e in songs_of(img)]

    def heard(**more):
        out, ear, begins = listen(other, START + "wait:28000", SEEN="Can't play file", **place, **more)
        return out, ear[begins[0][0]:], begun(begins)

    _, whole, names = heard()
    assert names == "ABCDE" and not whole[len(x) + EASY:].any(), names
    whole = whole[:len(x)]
    for what in "end", "last sector", "beginning", "first sector", "both":
        i = r.randrange(4)  # of this one the end, or the beginning of the one behind it
        n = i + (what not in ("end", "last sector"))
        rate = sizes[n] * hz // (at[n + 1] - at[n])  # bytes a second
        least = 32768 if rate > 65536 else 16384  # so much may be read before anything of it is heard. If nobody can read that, the song cannot be played
        a = {"end": sizes[n] - int(rate * r.uniform(.5, .9)), "last sector": sizes[n] - 2, "beginning": r.randrange(least, max(least + 1, int(rate * .9)))}.get(what, 0)
        first, last = sector(img, n, a), sector(img, n, a + (1 if what == "last sector" else r.choice([1, rate // 20]) if a else 5000))
        if what == "both":
            first = sector(img, i, sizes[i] - int(rate * .4))
        out, ear, names = heard(**{"NANDHOLE" if where == "own" else "HOLE": f"{first}+{last - first + 1}"})
        lost = "ABCDE"[n] * (a == 0)
        assert names == "ABCDE".replace(lost, "") and bool(lost) == ("Can't play file" in out), (what, NAMES[n], a, sizes[n], names, out[-900:])
        # what one reading brings is lost together; and if something is looked up at the end, the file ends before the page with that place
        back = 24576 + 16384 * (kind not in ("wav", "flac") and what in ("last sector", "both"))
        low = at[n] - (int(.4 * hz) + back * hz // rate if what == "both" else 2) if lost else at[n] + (a - back) * hz // rate
        high = at[n] + a * hz // rate + int((1.6 if kind in ("wav", "mp3") else 3.6) * hz) if what == "beginning" else at[n + 1] + EASY
        gone = missing(ear, whole)
        for k, many in gone:
            assert low <= k and k + many <= high or many < EASY and any(abs(k - b) < 4 for b in at), (what, NAMES[n], a, sizes[n], (low, high), gone, at)
        said.append(f"{what}: {sum(many for _, many in gone) * 1000 // hz} ms")
    return "missing when it is at the " + ", ".join(said)


for i in range(12):  # all of the programs
    if i not in (7, 10):  # but for the equalizer and one that makes music itself. In Liquid, Next is for the songs
        BUSY[f"program {i}"] = HOME + ",next,wait:200" * 3 + ",play,wait:500,expect:screen=11" + ",next,wait:150" * i
        BUSY[f"program {i}"] += f",play,wait:5000,{'m' if i == ENTRY['liquid'] else 'next'},wait:900,down,wait:4000,back,wait:900,back,wait:2000"


def busy(what, look=0):
    """the player has something else to do meanwhile: the songs follow one another all the same"""
    more = {f"/Photos/{i}.jpg": picture(900 * i, 600 * i) for i in range(1, 4)}
    more |= {"/Books/A book.txt": b"It was a dark night. " * 9000, "/A02OS.CFG": settings(BYTE[0, "all"], theme=0, look=look, light=2 * (what == "dark"))}
    x, at, hz, img = five("wav", 2.0, [more["/Photos/1.jpg"]] * 5, **more)
    songs = by_name(sixteen(x).astype(int), at)
    out, ear, begins = listen(img, START + BUSY[what] + ",where", GAPLOG=1)
    got = walk(ear, begins[0][0], songs, out)
    names = through(got, songs)
    assert gaps(out) == 0 and joins(got) == 0 and ("ABCDE" * 20).startswith(names[:-1]), (names, got[-3:], out[-900:])
    return f"{names} {re.findall(r'^(where.*|screen.*)$', out, re.M)[-1:]}"


PLACES = {"song": ("", "down,volup"), "song's menu": ("m,wait:500", "down,m"), "songs": ("back,wait:300", "down,m"), "Home": (HOME, "next,prev,down"),
          "Settings": (HOME + ",next,wait:200" * 5 + ",play,wait:500", "down,m"), "More": (HOME + ",next,wait:200" * 3 + ",play,wait:500", "next,prev,down"),
          "Alarms": (HOME + ",next,wait:200" * 3 + ",play,wait:500" + ",next,wait:150" * 6 + ",play,wait:500", "next,prev,down")}


def pressed(place, kind="wav", n=16):
    """a button is pressed when a song is about to end: what it leads to is drawn, which takes longer than finding the next one, and that joins all the same.
    Some moments are any; around a quarter of a second before the end, where a page is only just drawn in time or has to wait, each button has its turn"""
    there, keys = PLACES[place]
    there, r, spare = START + there + "," * bool(there), random.Random(f"{SEED} pressed {place} {kind}"), []
    x, at, hz, img = five(kind, 3.6 if HOME in there else 2.4)  # none is shorter than the half: two begin after the longest way, which takes 4.4 s
    songs = by_name(sixteen(x).astype(int), at)
    out, _, begins = listen(img, there + "heard,wait:14000")
    now = int(re.search(r"^heard \d+ at (\d+)", out, re.M)[1])
    soon = [t for _, t, _ in begins[1:] if t > now + 700]
    moments = [(r.randrange(-330, 40), r.choice(keys.split(","))) for _ in range(n)] + [(r.randrange(t, t + 16), k) for k in keys.split(",") for t in range(-280, -184, 16)]
    for off, key in moments:
        out, ear, heard = listen(img, f"{there}heard,wait:{soon[0] - now + off},{key},wait:{soon[1] - soon[0] + 900}", GAPLOG=1)
        got = walk(ear, heard[0][0], songs, out) if kind in LOSSLESS else []
        loud = np.flatnonzero(ear[heard[0][0]:].any(axis=1))
        assert gaps(out) == 0 and joins(got) == 0 and np.diff(loud).max() < 50, (f"{key}, {-off} ms before the end", np.diff(loud).max(), got, out[-900:])
        spare += map(int, re.findall(r"^joined, (\d+) ms", out, re.M))
    return f"{len(moments)} times, the sound was ready {min(spare)} ms before at least"


def far_back():
    """a playlist: one from the middle of a folder of thousands, then the first ones in it. To find the first of these takes as long as to read the whole folder,
    but those that follow join, as the player knows by then where it is"""
    names = [f"An album/{i:02} {n}.wav" for i, n in enumerate(NAMES, 1)]
    long = "a name as long as many albums have them, with everything that is in it"
    far = f"An album/{3000} {long}.wav"
    x, at, hz, img = five("wav", 2, **{"/Music/Mix.m3u8": "\n".join([far, *names]).encode(), "/A02OS.CFG": settings(0, f"/Music/{far}", "/Music/Mix.m3u8", 0, theme=0)})
    with open(img, "r+b") as f, mmap.mmap(f.fileno(), 0) as m:
        folder, quiet = fat.Volume(m), file("wav", 44100, LOSSLESS["wav"][1], np.zeros((300, 2)), "x")
        for i in range(1000, 5000):
            folder.add(f"/Music/An album/{i} {long}.wav", quiet)
        folder.settle()
    out, ear, begins = listen(img, "wait:3500,play,wait:16000", GAPLOG=1)
    got, ready = walk(ear, begins[1][0], by_name(sixteen(x).astype(int), at), out), [int(ms) for ms in re.findall(r"^joined, (\d+) ms", out, re.M)]
    assert begun(begins)[-5:] == "ABCDE" and gaps(out) == 0 and joins(got) == 0 and len(ready) == 4, (begins, got, ready, out[-900:])
    return f"ready {ready} ms before"


def passed_on(secs, order):
    """a folder full of songs that are over before anybody has had a turn; or one of a second over and over, with its menu open, which looks for it in Favorites
    each time, and there are many of that name: a button does something all the same, and soon. Each song left it to the next one, so nothing happened before
    the folder was over, or for ever"""
    r, waits = random.Random(f"{SEED} passed on {secs}"), []
    song, name = file("wav", 22050, LOSSLESS["wav"][1], recording(r, 22050, secs), "short"), "a name as long as many albums have them, with everything that is in it"
    if order == "one":
        files = {f"/Music/Album {i:02}/01 Track 1.wav": song for i in range(60)}
        files["/Music/Favorites.m3u8"] = "".join(f"{f[7:]}\n" for f in sorted(files, reverse=True)).encode()
        keys, steps = "down,m", START + "wait:5000,m,wait:900,state"
    else:
        files = {f"/Music/Big/{i} {name} {i}.wav": song for i in range(600)}
        keys, steps = "play,down,next,prev", START + "wait:5000,state"
    img = card(D / "c.img", {**files, "/A02OS.CFG": settings(BYTE[0, order], theme=0)}, mb=300)
    for _ in range(14):
        waits.append(r.randrange(900, 2500))
        steps += f",wait:{waits[-1]},{r.choice(keys.split(','))},state"
    at = [int(t) for t in re.findall(r"^(\d+) ms: .* s, card in, ", run(img, steps, LIMIT=60), re.M)]
    late = [b - a - wait for a, b, wait in zip(at, at[1:], waits)]
    assert len(late) == 14 and max(late) < 2000, late
    return f"after {min(late)} to {max(late)} ms"


def name_late(out, begins):
    """how many ms after the beginning of each song its name is there"""
    seen = [(int(t), name) for t, name in re.findall(r"^seen at (\d+): (.*)$", out, re.M)]
    return [next(t for t, name in seen if name == NAMES[i] and t > begins[i - 1][1] + 200) - begins[i][1] for i in range(1, 5)]


def astray(seed):
    """any buttons: whatever is heard is a part of a song, and never goes over into something else with a click"""
    x, at, hz, img = five("wav", 1.2, folders=seed % 2, **{"/A02OS.CFG": settings(BYTE[seed // 2 % 2, ("off", "all", "one")[seed % 3]], theme=0)})
    songs = by_name(sixteen(x).astype(int), at)
    out, ear, begins = listen(img, START + "rand:400,wait:3000", SEED=seed, KEYS="1,1,2,2,6,6,8")
    anew = [i for i in range(1, len(begins)) if begins[i][0] < begins[i - 1][0]]  # it was switched off and on: what was heard before that is gone
    got = walk(ear, begins[anew[-1] if anew else 0][0], songs, out)
    return f"{len(got)} parts, {through(got, songs)}"


LIST = "CAEBD"
MIX = {"/Music/Mix.m3u8": "".join(f"An album/{NAMES.index(n) + 1:02} {n}.wav\n" for k in LIST for n in NAMES if n[0] == k).encode()}


def from_list(order):
    """the settings with which Home goes on with the first song of that playlist"""
    return settings(BYTE[order], f"/Music/An album/03 {NAMES[2]}.wav", "/Music/Mix.m3u8", 0, theme=0)


def ways(order, how, sure, secs=14):
    """however the next song is found, it follows without any silence: sure = the songs that are heard for certain, in this order"""
    if how == "crowd":  # thousands of others in the same folder
        quiet = file("wav", 44100, LOSSLESS["wav"][1], np.zeros((300, 2)), "x")
        more = {f"/Music/An album/{i}.wav": quiet for i in range(1000, 4000)}
    else:
        more = MIX
    cfg = from_list(order) if how == "list" else settings(BYTE[order], theme=0)
    x, at, hz, img = five("wav", folders=how == "folders", **more, **{"/A02OS.CFG": cfg})
    songs = by_name(sixteen(x).astype(int), at)
    out, ear, begins = listen(img, ("wait:3500,play," if how == "list" else START) + f"wait:{secs * 1000}")
    got = walk(ear, begins[0][0], songs, out)
    names = through(got, songs)
    assert gaps(out) == 0 and joins(got) == 0, (names, got, out[-600:])
    assert names.startswith(sure) and names[:-1].isupper(), (names, sure)
    for i in range(0, len(names) - 5 if order[0] else 0, 5):  # mixed: all of them before one comes again
        assert order[1] == "one" or len(set(names[i:i + 5])) == 5, names
    return names


def name_in_time(kind, look=0, size=None, draw=1500, words=0):
    """the display goes over to the next song when that is heard: not earlier than a tenth of a second before, and hardly later"""
    covers = None
    if size:
        covers = [picture(size, size)] * 5
    lines = {f"/Music/An album/{i:02} {n}.lrc": b"[00:00.1]One line\n[00:00.6]And another\n" for i, n in enumerate(NAMES, 1)} if words else {}
    _, _, hz, img = five(kind, 2.5, covers, **{"/A02OS.CFG": settings(0, theme=0, look=look)}, **lines)
    out, ear, begins = listen(img, START + "wait:15000", DRAW=draw, GAPLOG=1, SEEN="|".join(NAMES))
    assert gaps(out) == 0 and begun(begins) == "ABCDE", out[-900:]
    spare = [int(x) for x in re.findall(r"^joined, (\d+) ms", out, re.M)]
    late = name_late(out, begins)
    assert all(-EARLY - 30 * (hz < 22050) <= x <= 60 for x in late), (late, spare)
    return f"{late} ms after it is heard; the sound was ready {spare} ms before"


tests = [(joined, k) for k in (*LOSSLESS, *LOSSY, *SILENT)]
tests += [(joined, "flac", "own"), (joined, "mp3", "own"), (joined, "flac", "headphones"), (joined, "m4a", "headphones")]
tests += [(chained, n) for n in (2, 3, 7)] + [(chained, 2, 1)]
tests += [(tiny, "wav"), (tiny, "flac"), (tiny, "wav", 1), (tiny, "flac", 1), (mixed,), (strangers,), (spoiled,), (slow, 1000), (slow, 3000), (slow, 9000)]
tests += [(ends, "wav"), (ends, "flac"), (ends, "slow.wav"), (in_bits, "short.flac"), (in_bits, "ogg"), (in_bits, "wma"), (in_bits, "mp3"), (in_bits, "ape"), (hard_on_slow, "hi.flac"), (hard_on_slow, "96.ogg")]
tests += [(busy, k) for k in BUSY] + [(busy, "dark", 1), (busy, "lists", 1)] + [(astray, SEED * 100 + i) for i in range(6)]
tests += [(changed, "wav", 1), (changed, "hi.flac", 2), (changed, "flac", 0, 1), (changed, "wav", 0, 4), (changed, "ape", 0, 5), (changed, "wav", 3, 2)]
tests += [(pace, i, k) for i, k in ((1, "wav"), (1, "ape"), (2, "flac"), (2, "slow.wav"), (3, "wav"), (3, "ape"), (4, "wav"), (4, "slow.wav"), (4, "flac"), (5, "wav"), (5, "slow.wav"))]
tests += [(pace_late, i, k) for i, k in enumerate(("slow.wav", "flac", "flac", "slow.wav", "wav"), 1)]
tests += [(faster, i, k) for i, k in enumerate(("wav", "flac", "wav", "slow.wav", "ape", "flac"))]
tests += [(timed, "flac", 44100, []), (timed, "hi.flac", 96000, LOSSLESS["hi.flac"][1]), (timed, "ape", 96000, None), (timed, "ogg", 96000, LOSSY["ogg"][1])]
tests += [(timed, "wav", 96000, LOSSLESS["wav"][1]), (timed, "m4a", 88200, LOSSY["m4a"][1])]
tests += [(unreadable, k) for k in ("wav", "mp3", "ogg")] + [(unreadable, k, "own") for k in ("flac", "ape", "mp3")]
tests += [(put_off, False), (put_off, True)] + [(short_ones, k) for k in ("wav", "mp3", "m4a", "ogg", "ape")]
tests += [(late,), (late, 2), (late, 0, 2), (late, 3, 1), (aloud,), (aloud, 1)] + [(moments, k) for k in ("next", "prev", *STILL)] + [(alarm, 1), (alarm, 2)]
for how, much, where, sure in ((0, "off", "folder", "ABCDE"), (0, "all", "folder", "ABCDEABC"), (0, "one", "folder", "AAA"), (1, "all", "folder", "A"),
                               (1, "off", "folder", "A"), (0, "off", "folders", "ABCDE"), (1, "off", "folders", "A"),
                               (0, "off", "list", LIST), (0, "all", "list", LIST * 2), (1, "all", "list", "C")):
    tests.append((ways, (how, much), where, sure, 17))
tests += [(ways, (0, "off"), "crowd", "ABCDE", 8), (far_back,)]
tests += [(pressed, k) for k in PLACES] + [(pressed, "Home", "mp3"), (pressed, "Alarms", "flac")]
tests += [(passed_on, .03, "all"), (passed_on, .1, "all"), (passed_on, .5, "one"), (passed_on, 1, "one"), (passed_on, 1, "all"), (passed_on, 1.3, "one")]
tests += [(name_in_time, k) for k in ("flac", "hi.flac", "slow.wav", "ape", "mp3", "low.mp3", "m4a", "list.m4a", "ogg")]
for look in 0, 1:
    tests += [(name_in_time, "flac", look, 300), (name_in_time, "flac", look, 1400), (name_in_time, "flac", look, 3000, 14000)]
    tests += [(name_in_time, "mp3", look, None, 1500, 1)]

if __name__ == "__main__":
    every(tests)
