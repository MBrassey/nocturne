#!/usr/bin/env python3
"""Cards that refuse to be written, are full, or hold odd names, in the simulator. card_test.py [exfat | fat32 | fat16]..."""
import os, re, struct, subprocess, sys, tempfile
from pathlib import Path
SIM = Path(__file__).resolve().parent / "sim"
bad = 0


def sh(*a, **k): return subprocess.run([str(x) for x in a], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", **k})


def check(name, ok, out):
    global bad
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "\n" + str(out)[-900:]))
    bad |= not ok


def card(fs, mb, *puts):
    Path(img).unlink(missing_ok=True)
    with open(img, "wb") as f: f.truncate(mb << 20)
    r = sh(*(["mkfs.exfat", "-c", "4K"] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", "1" if fs == "fat32" else "8"]), img)
    assert not r.returncode, r.stderr
    r = sh(SIM, img, "put", *puts)
    assert not r.returncode, r.stdout


def play(steps, **k):
    r = sh(SIM, img, steps, SONGS="1", **k)
    return r.stdout + r.stderr


def settings():
    b = subprocess.run([SIM, img, "get", "/A02OS.CFG"], capture_output=True).stdout
    return [struct.unpack_from("<I14xB", b, a) for a in (0, 1024) if b[a:a + 4] == b"C20A"], b


with tempfile.TemporaryDirectory() as d:
    img, mp3, wav = f"{d}/card.img", f"{d}/a.mp3", f"{d}/a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=40:a=0.3:r=48000", "-ac", "2", "-b:a", "320k", mp3], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2:r=24000", "-ac", "1", wav], check=True)
    PLAY = "wait:3500,play,wait:300,play,wait:300,play,wait:3000,"
    HOLD = "play,wait:1000,play,wait:3000,"  # pause, go on: the settings are saved
    TORECORDER = "wait:3500,down,wait:100,down,wait:100,"
    for fs in sys.argv[1:] or ["exfat", "fat32", "fat16"]:
        # refuses every write: the music must not notice
        for first in (0, 1):
            card(fs, 60, mp3, "/Music/A/1.mp3", mp3, "/Music/A/2.mp3")
            if first: play("wait:3500,down,wait:100,down,wait:100,next,wait:100,play,wait:100,down,play,wait:100,back,wait:500")
            o = play(PLAY + "readonly:1," + HOLD * 3 + "back,wait:300,back,wait:300,back,wait:300,m,wait:300,down,wait:300,expect:speaker,gaps:0,state")
            check(f"{fs}: read-only card, settings file {'there' if first else 'missing'}: the song plays on", "FAILED" not in o and o.count("song ") == 1 and "of 40 s" in o, o)
        # single failures that the driver's own repeats did not cure
        card(fs, 60, mp3, "/Music/A/1.mp3", mp3, "/Music/A/2.mp3")
        o = play(PLAY + "err:40,wait:12000,err:0,wait:2000,expect:speaker,state")
        check(f"{fs}: the song plays on after a failed read", "FAILED" not in o and o.count("song ") == 1 and "of 40 s" in o, o)
        o = play(TORECORDER + "readonly:1,play,wait:500,play,wait:1000,back,wait:300,back,wait:300,readonly:0,play,wait:500,play,wait:3000,back,wait:500")
        ls = sh(SIM, img, "ls").stdout
        check(f"{fs}: recording works again once the card can be written", re.search(r"/REC/MEMO0001.WAV 1?\d{5} ", ls), o + ls)
        puts = []
        for i in range(1, 41):
            f = f"{d}/{i}.mp3"
            if not os.path.exists(f):
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.7:r=44100", "-metadata", f"title={i}", f], check=True)
            puts += [f, f"/Music/A/{i} {'long name ' * 9}.mp3"]
        card(fs, 60, *puts)
        o = play(PLAY[:-10] + "wait:300,err:31,wait:90000,err:0,state")
        got = [int(x) for x in re.findall(r"^song (\d+)$", o, re.M)]
        check(f"{fs}: no song left out and no early end when reads fail", got == list(range(1, 41)), f"{got}\n{o}")
        # full while recording, then full from the start: both say so (rows 40 to 75 of the picture)
        card(fs, 60, wav, "/REC/MEMO0001.WAV", *[x for i in range(35) for x in (mp3, f"/Music/{i}.mp3")])
        o = play(TORECORDER + f"play,wait:500,play,wait:400000,shot:{d}/1.ppm,back,wait:300,play,wait:500,play,wait:2000,shot:{d}/2.ppm")
        rows = [Path(f"{d}/{i}.ppm").read_bytes()[-128 * 3 * 120:-128 * 3 * 85] for i in (1, 2)]
        ls = sh(SIM, img, "ls").stdout
        check(f"{fs}: a full card is called full", rows[0] == rows[1] and len(set(rows[0])) > 5 and ls.count("/REC/MEMO") == 3 and "error" not in ls, o + ls)
        # a path of more than 255 bytes cannot be opened: it must be said, not ignored
        card(fs, 60, mp3, f"/Music/{'D' * 220}/{'e' * 40}/1.mp3")
        o = play(f"wait:3500,play,wait:300,play,wait:2500,shot:{d}/1.ppm,play,wait:300,shot:{d}/2.ppm")
        rows = [Path(f"{d}/{i}.ppm").read_bytes()[-128 * 3 * 160:-128 * 3 * 143] for i in (1, 2)]
        check(f"{fs}: a folder too deep to open says so", rows[0] != rows[1], o)
        # the settings file deleted on a computer: what it held must not come back
        if fs != "exfat":
            SET, TO5 = "wait:3500,down,wait:100,down,wait:100,next,wait:100,next,wait:100,play,wait:300,", "down,wait:100," * 4 + "play,wait:300,back,wait:300"
            card(fs, 60, mp3, "/Music/A/1.mp3")
            play(SET + "play,wait:300,back,wait:300,play,wait:300," + TO5)
            subprocess.run(["mdel", "-i", img, "::/A02OS.CFG"], check=True)
            play(SET + TO5)
            turns, b = settings()
            new = max(turns, key=lambda t: t[1])[1]
            check(f"{fs}: deleted settings stay deleted", b[(new & 1) * 1024 + 9] == 0 and len(turns) == 1, (turns, b[9], b[1033:1034]))
sys.exit(bad)
