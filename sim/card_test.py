#!/usr/bin/env python3
"""Cards that refuse to be written, are full, or hold odd names, in the simulator. card_test.py [exfat | fat32 | fat16]..."""
import os, re, shutil, struct, subprocess, sys, tempfile
from pathlib import Path
from rows import AT_RECORDER
import mp4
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
    r = sh(*(["mkfs.exfat", "-c", "4K"] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", "1" if fs == "fat32" and mb < 260 else "8"]), img)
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
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=40:a=0.3:r=48000", "-ac", "2", "-b:a", "320k", mp3], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2:r=24000", "-ac", "1", wav], check=True)
    PLAY = "wait:3500,play,wait:300,play,wait:300,play,wait:3000,"
    HOLD = "play,wait:1000,play,wait:3000,"  # pause, go on: the settings are saved
    TORECORDER = "wait:3500,down,wait:100,down,wait:100," + AT_RECORDER
    # single failures that the driver's own repeats did not cure, in every kind of song: it goes on where it was, also when they
    # hit something else that is read meanwhile
    long, aac = f"{d}/long.wav", f"{d}/song.aac"
    BROWSE = ("play,wait:300,back,wait:300,next,wait:200," * 2 + "play,wait:200,play,wait:200,back,wait:200,back,wait:200,"
              + "next,wait:200," * 2) * 4  # A, B, C and D in it, and past the bar at the end
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=60:a=0.3:r=44100", "-ac", "2", long], check=True)
    for kind, how in (("mp3", ["-b:a", "192k"]), ("wav", []), ("flac", []), ("aac", ["-b:a", "160k"]), ("m4a", ["-b:a", "160k"])):
        song = f"{d}/song.{kind}"
        if kind == "m4a":  # its tables have to be read all the time
            Path(song).write_bytes(mp4.m4a(mp4.adts(Path(aac).read_bytes()), chunks=(1, 2)))
        else:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", long, *how, song], check=True)
        for every in (13, 17, 25, 40):
            card("exfat", 60, song, f"/Music/A/1.{kind}", song, f"/Music/A/2.{kind}", song, f"/Music/B/3.{kind}", song, f"/Music/C/D/4.{kind}")
            o = play(PLAY + f"err:{every},wait:12000,err:0,wait:3000,expect:speaker,state")
            at = re.search(r"(\d+) of (?:59|6\d) s", o)
            check(f"{kind}: plays on when every {every}th read fails", "FAILED" not in o and o.count("song ") == 1 and at and int(at[1]) > 8, o)
            o = play(PLAY + f"err:{every}," + "fwd,wait:900," * 5 + "err:0,wait:3000,expect:speaker,state")
            at = re.search(r"(\d+) of (?:59|6\d) s", o)
            check(f"{kind}: ..and winding", "FAILED" not in o and o.count("song ") == 6 and at and 25 <= int(at[1]) <= 38, o)
            o = play(PLAY + f"back,wait:300,back,wait:300,err:{every}," + BROWSE + "err:0,wait:3000,expect:speaker,state")
            at = re.search(r"(\d+) of (?:59|6\d) s", o)
            check(f"{kind}: ..and opening folders meanwhile", "FAILED" not in o and o.count("song ") == 1 and at and int(at[1]) > 10, o)
    for fs in sys.argv[1:] or ["exfat", "fat32", "fat16"]:
        # refuses every write: the music must not notice
        for first in (0, 1):
            card(fs, 60, mp3, "/Music/A/1.mp3", mp3, "/Music/A/2.mp3")
            if first: play("wait:3500,down,wait:100,down,wait:100,next,wait:100,play,wait:100,down,play,wait:100,back,wait:500")
            o = play(PLAY + "readonly:1," + HOLD * 3 + "back,wait:300,back,wait:300,back,wait:300,m,wait:300,down,wait:300,expect:speaker,gaps:0,state")
            check(f"{fs}: read-only card, settings file {'there' if first else 'missing'}: the song plays on", "FAILED" not in o and o.count("song ") == 1 and "of 40 s" in o, o)
        o = play(TORECORDER + "readonly:1,play,wait:500,play,wait:1000,expect:screen=4,back,wait:300,expect:screen=12,readonly:0,play,wait:3000,back,wait:500")
        ls = sh(SIM, img, "ls").stdout
        check(f"{fs}: recording works again once the card can be written", re.search(r"/REC/MEMO0001.WAV 1?\d{5} ", ls), o + ls)
        puts = []
        for i in range(1, 41):
            f = f"{d}/{i}.mp3"
            if not os.path.exists(f):
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.7:r=44100", "-metadata", f"title={i}", f], check=True)
            puts += [f, f"/Music/A/{i} {'long name ' * 9}.mp3"]
        for every in (23, 31):  # with clusters of 4 KB as cards have them: with tiny ones, more reads than that lead to a song far down
            card(fs, 300 if fs == "fat32" else 60, *puts)
            o = play(PLAY[:-10] + f"wait:300,err:{every},wait:90000,err:0,state")
            got = [int(x) for x in re.findall(r"^song (\d+)$", o, re.M)]
            check(f"{fs}: no song left out and no early end when every {every}rd read fails".replace("1rd", "1st"), got == list(range(1, 41)), f"{got}\n{o}")
            # ..and shuffled, where the folder is read twice for each song
            card(fs, 300 if fs == "fat32" else 60, *puts)
            o = play(PLAY[:-10] + f"wait:300,m,wait:400,play,wait:300,back,wait:300,err:{every},wait:120000,err:0,state")
            got = [int(x) for x in re.findall(r"^song (\d+)$", o, re.M)]
            check(f"{fs}: ..nor shuffled", set(got[-40:]) == set(range(1, 41)) and got != sorted(got), f"{got}\n{o}")
        # one failure when Music is opened, another while the folder is listed
        for n in (8, 30, 60):
            card(fs, 60, *puts)
            o = play(f"wait:3500,once:1,play,wait:300,back,wait:300,play,wait:9000,expect:nent=1,once:{n},play,wait:20000,expect:nent=40")
            check(f"{fs}: the list is complete although transfer {n} failed", "FAILED" not in o, o)
        # full while recording, then full from the start: both say so
        card(fs, 60, wav, "/REC/MEMO0001.WAV", *[x for i in range(35) for x in (mp3, f"/Music/{i}.mp3")])
        o = play(TORECORDER + "play,wait:500,play,wait:400000,expect:text=Card full$,voldn,back,wait:300,expect:screen=12,back,wait:300,expect:screen=11,"
                 "play,wait:500,expect:text=The card is full$,play,wait:1000,expect:text=Delete some first$,expect:screen=12")
        ls = sh(SIM, img, "ls").stdout
        check(f"{fs}: a full card is called full", "FAILED" not in o and "done:" in o and ls.count("/REC/MEMO") == 2 and "error" not in ls, ls + o)
        # a recording called memo0001 is in the way of MEMO0001
        card(fs, 60, wav, "/REC/memo0001.wav")
        o = play(TORECORDER + "play,wait:500,play,wait:3000,back,wait:500")
        ls = sh(SIM, img, "ls").stdout
        check(f"{fs}: small letters do not block the recorder", re.search(r"/REC/MEMO0002.WAV 1?\d{5} ", ls), o + ls)
        # out for a moment, and a computer has copied an album to it: nothing that was read before may be used, least of all written
        SAVE = "play,wait:300,play,wait:300,back,wait:300,"  # Settings, the first row, and out
        old = {f"/Music/Old/{i}.wav": wav for i in range(2)}
        new = {**{f"/New album/{i}.mp3": mp3 for i in range(3)}, "/Second/x.wav": wav}
        card(fs, 60, *[x for p, f in old.items() for x in (f, p)])
        same = img + "#2"
        shutil.copy(img, same)
        sh(SIM, same, "put", *[x for p, f in new.items() for x in (f, p)])
        o = play("wait:3500," + "next,wait:120," * 5 + SAVE * 3 + f"card:{same},wait:3000," + SAVE * 3)
        ok = [subprocess.run([SIM, same, "get", p], capture_output=True).stdout == Path(f).read_bytes() for p, f in {**old, **new}.items()]
        f = sh("fsck.exfat", "-n", same) if fs == "exfat" else sh("fsck.fat", "-n", same)
        check(f"{fs}: changed on a computer meanwhile: all of it is still there", all(ok) and not f.returncode and "FAILED" not in o, f"{ok} {f.stdout}{o}")
        # another card is put in while a recording begins: what is on that one stays as it is
        card(fs, 60, wav, "/Music/A/1.wav")
        shutil.copy(img, f"{d}/one.img")
        card(fs, 60, mp3, "/REC/MEMO0001.WAV", wav, "/Music/B/1.wav")
        shutil.copy(img, f"{d}/two.img")
        for n in range(1, 9):
            shutil.copy(f"{d}/one.img", img)
            shutil.copy(f"{d}/two.img", other := f"{d}/two{n}.img")
            o = play(TORECORDER + f"play,wait:500,swap:{n}={other},play,wait:5000,back,wait:3000,state")
            ok = [subprocess.run([SIM, other, "get", p], capture_output=True).stdout == Path(f).read_bytes() for p, f in (("/REC/MEMO0001.WAV", mp3), ("/Music/B/1.wav", wav))]
            if not all(ok) or "FAILED" in o:
                break
        check(f"{fs}: another card put in while a recording begins", all(ok) and "FAILED" not in o, f"at write {n}: {ok} {o}")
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
