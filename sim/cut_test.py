#!/usr/bin/env python3
"""Power lost at any moment: the simulator notes every sector written while settings change and recordings are made;
then the card is put together as it was after each single one. Everything that was there before must still be
readable and unchanged, settings that were saved once must stay known, and the next recording must work.
And at no moment does the beginning of a recording tell of more sound than the file has.
cut_test.py [exfat | fat32 | fat16 | part of a name]..."""
import os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from rows import RECORDER
SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
REC = "wait:3500,down,wait:100,down,wait:100," + RECORDER + "wait:500,"  # Home, the recorder
STEPS = {
    "settings": "wait:3500,down,wait:100,down,wait:100,next,wait:100,next,wait:100,play,wait:300,play,wait:100,back,wait:300,play,wait:300,play,wait:100,back,wait:300,play,wait:300,play,wait:100,back,wait:300",
    "recording": REC + "play,wait:2500,m,wait:500,m,wait:300,play,wait:300,play,wait:46000,voldn,wait:200,back,wait:2500,expect:text=Memo",  # the first button only lights the screen
    "two recordings": REC + "play,wait:1500,back,wait:300,back,wait:300," + "play,wait:500,play,wait:1500,back,wait:300",
    "the radio": "wait:3500,ladder:700," + "next,wait:120," * 4 + "play,wait:7000,m,wait:150,down,wait:150,play,wait:9000,m,wait:150,down,wait:150,play,wait:900,expect:text=Saved in Memos",
    "too short to be kept": REC + "play,wait:2000,back,wait:300,back,wait:300," + "play,wait:500,play,wait:300,back,wait:300",
}


def sh(*a, **k): return subprocess.run([str(x) for x in a], capture_output=True, text=True, env={**ENV, **k})


def names(out): return dict(re.findall(r"^(/.*?)(/| \d+ \w+)$", out, re.M))


def settings(img):
    """newest settings in the file: (turn, theme, brightness, ..), None = none"""
    b = subprocess.run([SIM, img, "get", "/A02OS.CFG"], capture_output=True, env=ENV).stdout
    got = []
    for c in (b[:552], b[1024:1576]):
        h = 2166136261
        for x in c[:-4]: h = (h ^ x) * 16777619 & 0xffffffff
        if len(c) == 552 and c[:4] == b"C20A" and h == struct.unpack("<I", c[-4:])[0]: got.append((c[18], *c[5:12]))
    return max(got, default=None)


def too_much(img, name):
    """what the beginning of a recording tells of, and the file does not have: an MP3 file's first frame, or a WAV file's header"""
    b = subprocess.run([SIM, img, "get", name], capture_output=True, env=ENV).stdout
    if name.endswith(".MP3"):
        at = max(b.find(x, 0, 16384) for x in (b"Info", b"Xing"))  # not there yet: a player goes by the size
        end = at < 0 and at or b.rfind(b"\xff", 0, at) + struct.unpack_from(">I", b, at + 12)[0]
    else:
        at = b.find(b"data", 0, 16384)
        end = at < 0 and at or at + 8 + struct.unpack_from("<I", b, at + 4)[0]
        if end > 0xf0000000: end = 0  # as long as possible
    return end > len(b) and f"{name} tells of {end} bytes and has {len(b)}"


def case(fs, name, before, late):
    bad = []
    with tempfile.TemporaryDirectory() as d:
        base, img, log = f"{d}/base.img", f"{d}/run.img", f"{d}/log"
        with open(base, "wb") as f: f.truncate((8 if fs == "exfat" else 20 if fs == "fat16" else 36) << 20)
        r = sh(*(["mkfs.exfat", "-c", "4K"] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", "1"]), base)
        assert not r.returncode, r.stderr
        Path(f"{d}/x").write_bytes(b"\5\xaa\x37" * 1000)
        puts = []
        for i in range(before): puts += [f"{d}/x", f"/REC/MEMO{i + 1:04}.WAV"]
        for i in range(before): puts += [f"{d}/x", f"/pad{i}.txt"]  # moves the entries of A02OS.CFG and REC in the root
        Path(f"{d}/z").write_bytes(bytes(1600))
        if late: puts += [f"{d}/z", "/A02OS.CFG"]
        for i in range(3): puts += [f"{d}/x", f"/Music/Album/{i} A longer name for a song.mp3"]
        assert not sh(SIM, base, "put", *puts).returncode
        if late:  # the settings were saved before
            assert "done" in sh(SIM, base, STEPS["settings"]).stdout and settings(base)
        kept = {settings(base)}
        subprocess.run(["cp", base, img])
        r = sh(SIM, img, STEPS[name], WLOG=log)
        assert not r.returncode, r.stdout + r.stderr
        old = names(sh(SIM, base, "ls").stdout)
        done = names(sh(SIM, img, "ls").stdout)
        assert done != old, done
        end = settings(img)
        w = Path(log).read_bytes()
        n = len(w) // 516
        with open(base, "r+b") as f:
            for i in range(n):
                f.seek(struct.unpack_from("<I", w, i * 516)[0] * 512); f.write(w[i * 516 + 4:i * 516 + 516]); f.flush()
                if n > 1500 and 700 < i < n - 700 and i % 37: continue
                r = sh(SIM, base, "ls")
                now = names(r.stdout)
                if name == "settings":
                    c = settings(base)
                    if late and (not c or c[0] not in range(min(kept)[0], end[0] + 1)): bad.append(f"after write {i + 1} of {n}: settings lost: {c}")
                gone = [k for k in old if now.get(k) != old[k] and k != "/A02OS.CFG"]
                if i > n - 80:  # that is when it is written
                    bad += [f"after write {i + 1} of {n}: {x}" for k in now if k not in old and k.endswith((".MP3", ".WAV")) and (x := too_much(base, k))]
                if r.returncode or gone:
                    bad.append(f"after write {i + 1} of {n}: {gone[:3]} {[l for l in r.stdout.splitlines() if 'error' in l][:3]}")
    return bad, n


# late: the music comes after the settings file in the card's list of files
kinds = ["exfat", "fat32", "fat16"]
parts = [a for a in sys.argv[1:] if a not in kinds]
jobs = [(fs, name, b, late) for fs in ([a for a in sys.argv[1:] if a in kinds] or kinds) for name in STEPS if not parts or any(a in name for a in parts)
        for b in {"settings": (2, 4, 7), "recording": (4, 5), "two recordings": (3, 4, 5, 6), "too short to be kept": (3, 5), "the radio": (4,)}[name] for late in (0, 1)[:1 + (name == "settings")]]
fail = 0
with ThreadPoolExecutor(4) as ex:
    for j, (bad, n) in zip(jobs, ex.map(lambda j: case(*j), jobs)):
        print("FAIL " if bad else "ok   ", *j, f"({n} writes)", *(f"\n      {b}" for b in bad[:4]), f"\n      {len(bad)} in all" if bad else "")
        fail |= bool(bad)
sys.exit(fail)
