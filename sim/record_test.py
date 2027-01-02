#!/usr/bin/env python3
"""The health record saved with the settings: what the next start knows after the power was cut, and the low battery warning."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
bad = 0
with tempfile.TemporaryDirectory() as d:
    img, wav = f"{d}/c.img", f"{d}/a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1500:r=22050", "-ac", "1", wav], check=True)
    def run(steps, new=False):
        if new:
            Path(img).unlink(missing_ok=True)
            with open(img, "wb") as f: f.truncate(200 << 20)
            subprocess.run(["mkfs.fat", "-F", "32", img], check=True, capture_output=True)
            subprocess.run([SIM, img, "put", wav, "/Music/Test/a.wav", wav, "/Music/Test/b.wav"], check=True, capture_output=True)
        r = subprocess.run([SIM, img, "wait:3500," + steps], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "CARD": "0"})
        return r.stdout + r.stderr
    def check(name, ok, out):
        global bad
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "\n" + out[-600:])); bad |= not ok
    last = lambda o: [int(x) for x in re.search(r"last: how (\d+) up (\d+) battery (\d+) card (\d+)", o).groups()]
    PLAY = "play,wait:300,play,wait:300,play,wait:500,expect:screen=100,"
    o = run("last", True); check("nothing known on a new card", last(o) == [0, 0, 0, 0], o)
    o = run(PLAY + "wait:700000,gaps:0", True); check("long play saves without a gap", "FAILED" not in o, o)
    o = run("last,play,wait:1500,state"); h = last(o); s = int(re.search(r" (\d+) of \d+ s", o).group(1))
    check("power cut: record from the card", h[0] == 0 and h[3] == 1 and 590 <= h[1] <= 710, o)
    check("power cut: song goes on within five minutes of the place", 590 <= s <= 710, o)
    o = run(PLAY + "power,wait:300,play,wait:4000", True); o = run("last"); h = last(o)
    check("switched off on purpose is known", h[0] == 1 and h[3] == 1, o)
    o = run("power,wait:300,play,wait:4000", True); o = run("last"); check("..also without music", last(o)[0] == 1, o)
    o = run(PLAY + f"battery:730,wait:5000,expect:notext=Battery low,shot:{d}/a.ppm,wait:6000,expect:text=Battery low$,shot:{d}/b.ppm,wait:60000,gaps:0", True); head = lambda f: Path(f"{d}/{f}.ppm").read_bytes()[-128 * 160 * 3:][:128 * 3 * 16]
    check("low battery is announced", "FAILED" not in o and head("a") != head("b"), o)
    if len(sys.argv) > 1: Path(sys.argv[1]).write_bytes(Path(f"{d}/b.ppm").read_bytes())
    o = run("last"); check("low battery is in the record", last(o)[2] == 730, o)
    o = run(PLAY + "battery:730,wait:5000,battery:900,wait:5000,battery:730,wait:5000,gaps:0", True); o = run("last"); check("a short dip is not", last(o)[2] != 730, o)
sys.exit(bad)
