#!/usr/bin/env python3
"""Shuffle and repeat in the simulator: which songs play after which, in folders of 1, 2, 5 and 185 songs.
order_test.py [processes]"""
import os
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SIM = Path(__file__).resolve().parent / "sim"
# the byte in the settings file for (shuffle, repeat); 0 to 3 are what older versions wrote
BYTE = {(0, "off"): 0, (0, "all"): 1, (0, "one"): 2, (1, "all"): 3, (1, "off"): 4, (1, "one"): 5}
REPEAT = ["off", "all", "one"]
D = Path(tempfile.mkdtemp())


def sh(*a):
    return subprocess.run([str(x) for x in a], check=True, capture_output=True, text=True).stdout


def titled(mp3, n):
    t = b"\0%d" % n
    f = b"TIT2" + struct.pack(">I", len(t)) + b"\0\0" + t
    return b"ID3\3\0\0" + bytes([0, 0, len(f) >> 7, len(f) & 127]) + f + mp3


def settings(byte, song):
    b = struct.pack("<I16B", 0x41303243, 4, 0, 12, 7, 0, byte, 0, 0, *[0] * 6, 1, 0) + struct.pack("<II", 0, 0)
    b += b"/Music/S".ljust(256, b"\0") + (b"%03d.mp3" % song).ljust(256, b"\0")
    h = 2166136261
    for c in b:
        h = (h ^ c) * 16777619 & 0xffffffff
    return b + struct.pack("<I", h)


def card(n, secs):
    img = D / f"{n}-{secs}.img"
    if not img.exists():
        sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={secs}:r=44100", "-map_metadata", "-1", "-write_xing", "0", "-id3v2_version", "0", D / "s.mp3")
        a = []
        for i in range(1, n + 1):
            (D / f"{i}.mp3").write_bytes(titled((D / "s.mp3").read_bytes(), i))
            a += [D / f"{i}.mp3", f"/Music/S/{i:03}.mp3"]
        sh("truncate", "-s", "100M", img)
        sh("mkfs.fat", "-F", "32", img)
        sh(SIM, img, "put", *a)
    return img


def run(name, img, byte, song, steps, keep=False):
    """the songs that were started, and what the player said last"""
    im = D / (re.sub(r"\W+", "_", name) + ".img")
    if byte is not None:
        sh("cp", "--reflink=auto", img, im)
        (D / f"{im.stem}.cfg").write_bytes(settings(byte, song))
        sh(SIM, im, "put", D / f"{im.stem}.cfg", "/A02OS.CFG")
    p = subprocess.run([SIM, im, "wait:3500,play," + steps + ",state"], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "SONGS": "1", "ASAN_OPTIONS": "detect_leaks=0"})
    if p.returncode:
        raise AssertionError((p.stdout + p.stderr)[-600:])
    if not keep:
        im.unlink()
    return [int(x) for x in re.findall(r"^song (\d+)$", p.stdout, re.M)], p.stdout


def ends(n, shuffle, repeat):
    start = (n + 1) // 2
    got, _ = run(f"ends {n} {shuffle} {repeat}", card(n, .3), BYTE[shuffle, repeat], start,
                 f"wait:{n * 900 + 8000}" + (",expect:quiet" if repeat == "off" else ""))
    assert got[0] == start, got
    if repeat == "one":
        assert len(got) > 5 and set(got) == {start}, got
    elif repeat == "off":
        assert (sorted(got) == list(range(1, n + 1))) if shuffle else got == list(range(start, n + 1)), got
    else:
        assert len(got) > n + 2, (len(got), n)
        assert sorted(got[:n]) == list(range(1, n + 1)), got
        rounds = [got[i:i + n] for i in range(0, len(got), n)]
        if shuffle:  # every round complete, no song twice in a row, and with enough songs another order
            assert all(len(set(r)) == len(r) for r in rounds) and (n == 1 or all(a != b for a, b in zip(got, got[1:]))), got
            assert n < 185 or rounds[1] != rounds[0][:len(rounds[1])], "the same order again"
        else:
            assert all(a == b for a, b in zip(got, got[n:])), got
        assert shuffle or got[:n] == [(start - 1 + i) % n + 1 for i in range(n)], got
    if shuffle and n == 185 and repeat != "one":
        assert got[:n] != sorted(got[:n]) and sum(b == a + 1 for a, b in zip(got, got[1:])) < 20, "hardly mixed"


def keys(shuffle, repeat):
    got, _ = run(f"keys {shuffle} {repeat}", card(5, 20), BYTE[shuffle, repeat], 2, "wait:800" + ",next,wait:800" * 7 + ",prev,wait:800" * 9 + ",gaps:0")
    assert len(got) == 17, got
    on, back = got[:8], got[7:]
    assert (shuffle or on[5:] == on[:3]) and len(set(on[5:])) == 3 and sorted(on[:5]) == [1, 2, 3, 4, 5], got
    assert shuffle or on == [2, 3, 4, 5, 1, 2, 3, 4], got
    assert back[:8] == on[::-1] and (shuffle or back[5:] == back[:5]), got


def back_first(shuffle):
    got, _ = run(f"back {shuffle}", card(2, 4), BYTE[shuffle, "off"], 2, "wait:1000,prev,wait:12000,expect:quiet")
    assert got == [2, 1, 2], got


def toggled(on):
    """after a while in the other order, in the middle of a song: it plays on, and a new round starts with it"""
    got, out = run(f"toggled {on}", card(5, 4), BYTE[1 - on, "off"], 1, "wait:5500,state,m,wait:300,play,wait:300,back,wait:500,state,gaps:0,wait:35000,expect:quiet")
    now = got[1]
    said = re.findall(r"ms: (\d+) (\d+) of", out)
    assert said[0][0] == said[1][0] == str(now) and int(said[1][1]) >= int(said[0][1]), said
    assert got[1:] == list(range(now, 6)) if not on else sorted(got[1:]) == [1, 2, 3, 4, 5], got


def chosen():
    """a song picked by hand in the middle of a round starts a new one"""
    got, _ = run("chosen", card(5, 4), 4, 1, "wait:9500,m,wait:300,m,wait:300,play,wait:900,expect:screen=1,m,wait:300,play,wait:40000,expect:quiet")
    assert len(got) == 3 + 5 and sorted(got[3:]) == [1, 2, 3, 4, 5], got


def repeat_changed():
    """Off, All, One, Off while songs play on"""
    got, _ = run("repeat", card(2, 4), 0, 2, "wait:1000,m,wait:300,down,wait:200,play,wait:200,back,wait:14000,m,wait:300,down,wait:200,play,wait:200,back,wait:12000,m,wait:300,down,wait:200,play,wait:200,back,wait:14000,expect:quiet")
    assert got[:4] == [2, 1, 2, 1] and any(got[i] == got[i + 1] == got[i + 2] for i in range(2, len(got) - 2)) and got[-1] == 2, got


def kept(shuffle, repeat):
    """set with the keys, then switched off without warning: the file says the same and the next start follows it"""
    name = f"kept {shuffle} {repeat}"
    img = D / (re.sub(r"\W+", "_", name) + ".img")
    k = "play,wait:200," * shuffle + "down,wait:200," + "play,wait:200," * REPEAT.index(repeat)
    run(name, card(5, 20), 0, 2, f"wait:800,m,wait:300,{k}back,wait:500", True)
    data = subprocess.run(["mtype", "-i", img, "::/A02OS.CFG"], capture_output=True, check=True).stdout
    both = [data[a:a + 544] for a in (0, 1024) if data[a:a + 4] == b"C20A"]
    new = max(both, key=lambda b: b[18])
    assert new[9] == BYTE[shuffle, repeat], (new[9], shuffle, repeat)
    got, _ = run(name, None, None, 0, "wait:800" + ",next,wait:800" * 5)
    assert (got[:5] == [2, 3, 4, 5, 1]) != bool(shuffle) and sorted(got[:5]) == [1, 2, 3, 4, 5], got


def soak():
    got, _ = run("soak", card(2, .3), 0, 1, "cmd:50a1,wait:9000")
    assert len(got) > 5, got


tests = [(ends, n, s, r) for n in (185, 1, 2, 5) for s, r in BYTE] + [(keys, *k) for k in BYTE] + [(kept, *k) for k in BYTE]
tests += [(back_first, 0), (back_first, 1), (toggled, 0), (toggled, 1), (chosen,), (repeat_changed,), (soak,)]
for c in ((185, .3), (1, .3), (2, .3), (5, .3), (5, 20), (5, 4), (2, 4)):
    card(*c)
bad = 0


def one(t):
    try:
        t[0](*t[1:])
    except Exception as e:  # noqa: BLE001
        return t, f"{type(e).__name__} {e}"
    return t, ""


with ThreadPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 4) as ex:
    for t, e in ex.map(one, tests):
        bad += bool(e)
        print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e)
subprocess.run(["rm", "-rf", D])
sys.exit(bad > 0)
