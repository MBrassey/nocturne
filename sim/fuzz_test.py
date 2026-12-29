#!/usr/bin/env python3
"""Damaged and unusual music files, thousands of them, through the real player with memory checks on (fuzz.c).
fuzz_test.py [seconds [seed]]"""
import os, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
secs, seed = int(sys.argv[1]) if len(sys.argv) > 1 else 25, int(sys.argv[2]) if len(sys.argv) > 2 else 1
FILES = {  # rate, settings, seconds
    "cbr.mp3": (44100, "-ac 2 -b:a 128k -metadata title=\u00dcn\u00ef\U0001f600 -metadata artist=A", 1),
    "vbr.mp3": (44100, "-ac 2 -q:a 4", 9),
    "noxing.mp3": (48000, "-ac 2 -b:a 320k -write_xing 0", 1),
    "mono22.mp3": (22050, "-ac 1 -b:a 40k", 3),
    "mono8.mp3": (8000, "-ac 1 -b:a 8k", 3),
    "tag24.mp3": (11025, "-ac 2 -b:a 32k -id3v2_version 4", 3),
    "notag.mp3": (32000, "-ac 1 -q:a 8 -id3v2_version 0", 3),
    "stereo.wav": (44100, "-ac 2", 1), "memo.wav": (24000, "-ac 1", 3), "rate96.wav": (96000, "-ac 2", 1),
    "bits24.wav": (48000, "-ac 2 -c:a pcm_s24le", 1), "bits8.wav": (44100, "-c:a pcm_u8", 1), "float.wav": (44100, "-c:a pcm_f32le", 1),
}
subprocess.run(["make", "-s", "-C", HERE, "fuzz"], check=True)
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    for name, (hz, how, t) in FILES.items():
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc=0.3*random(0)*lt(mod(t\\,1)\\,0.4)+0.3*sin(2765*t):d={t}:s={hz}",
                        *how.split(), d / name], check=True)
    b = {n: (d / n).read_bytes() for n in FILES}
    (d / "joined.mp3").write_bytes(b["vbr.mp3"] * 3)
    (d / "mixed.mp3").write_bytes(b["cbr.mp3"] + b["noxing.mp3"] + b["mono22.mp3"] + b["mono8.mp3"])
    (d / "empty.mp3").write_bytes(b"")
    (d / "empty.wav").write_bytes(b"")
    r = subprocess.run([HERE / "fuzz", str(secs), str(seed), *sorted(d.iterdir())], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
sys.exit(r.returncode)
