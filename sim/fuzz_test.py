#!/usr/bin/env python3
"""Damaged and unusual music files, thousands of them, through the real player with memory checks on (fuzz.c).
fuzz_test.py [AMOUNT [seed]]     AMOUNT: seconds (25), or so many files, which are the same on every computer (3000x)"""
import math, os, random, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ape, asf, id3, mp2, mp4, oggs
HERE = Path(__file__).resolve().parent
amount, seed = sys.argv[1] if len(sys.argv) > 1 else "25", int(sys.argv[2]) if len(sys.argv) > 2 else 1
runs = [(f"{int(amount[:-1]) // 4}x", 4 * seed + i) for i in range(4)] if amount.endswith("x") else [(amount, seed)]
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
    "cd.flac": (44100, "-ac 2 -sample_fmt s16 -metadata title=\u00dcn\u00ef -metadata artist=A", 2), "mono.flac": (22050, "-ac 1 -sample_fmt s16", 3), "best.flac": (48000, "-ac 2 -sample_fmt s16 -compression_level 12", 2),
    "right.flac": (32000, "-ac 2 -sample_fmt s16 -ch_mode right_side", 3), "middle.flac": (44100, "-ac 2 -sample_fmt s16 -ch_mode mid_side", 2),
    "bits24.flac": (96000, "-ac 2 -sample_fmt s32", 1), "low.aac": (44100, "-ac 2 -b:a 48k", 4), "high.aac": (48000, "-ac 2 -b:a 256k", 2),
    "mono.aac": (16000, "-ac 1 -b:a 24k", 4), "end.m4a": (44100, "-ac 2 -b:a 128k -metadata title=\u00dcn\u00ef -metadata artist=A", 4),
    "front.m4a": (44100, "-ac 2 -b:a 64k -movflags +faststart", 4), "mono.m4b": (22050, "-ac 1 -b:a 32k -frag_duration 1000", 2),
    "good.mp2": (44100, "-ac 2 -c:a mp2 -b:a 192k", 1), "low.mp2": (16000, "-ac 1 -c:a mp2 -b:a 32k", 3),
    "good.wma": (44100, "-ac 2 -c:a wmav2 -b:a 128k -metadata title=\u00dcn\u00ef -metadata artist=A", 2), "old.wma": (22050, "-ac 1 -c:a wmav1 -b:a 32k", 3),
    "video.mp4": (48000, "-f lavfi -i testsrc=d=3:s=64x64 -ac 2 -b:a 96k -c:v mpeg4 -shortest", 3),
    "good.ogg": (44100, "-ac 2 -c:a libvorbis -q:a 4 -metadata title=\u00dcn\u00ef -metadata artist=A", 3), "low.ogg": (44100, "-ac 2 -c:a libvorbis -flags:a +qscale -global_quality:a -118", 5),
    "mono.oga": (16000, "-ac 1 -c:a libvorbis -q:a 0", 5), "other.ogg": (48000, "-ac 2 -c:a vorbis -strict -2", 2), "fast.ogg": (96000, "-ac 2 -c:a libvorbis -q:a 6", 1),
}
APES = {  # samples, channels, bits, and the rest for ape.py: small frames, so that there is a next one to go to
    "fast.ape": (9000, 2, 16, {"level": 1000, "per": 2000}), "normal.ape": (9000, 2, 16, {"level": 2000, "per": 3000}), "high.ape": (9000, 2, 16, {"level": 3000, "per": 4000}),
    "extra.ape": (6000, 2, 16, {"level": 4000, "per": 2000}), "mono.ape": (9000, 1, 16, {"level": 4000, "per": 2500}), "bits8.ape": (6000, 2, 8, {"per": 2000}),
    "deep.ape": (6000, 2, 24, {"per": 1500}), "wide.ape": (4500, 2, 24, {"level": 1000, "per": 1500, "wide": True}), "old.ape": (4000, 2, 16, {"version": 3950}), "older.ape": (4000, 2, 16, {"version": 3930, "level": 3000}),
    "long.ape": (48000, 1, 16, {"level": 1000, "per": 9000}),
}
def bare(data): return data[10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9]):] if data[:3] == b"ID3" else data  # without the tag in front


subprocess.run(["make", "-s", "-C", HERE, "fuzz"], check=True)
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    for name, (hz, how, t) in FILES.items():
        how = how.split() + ["-fflags", "+bitexact"] * name.endswith((".ogg", ".oga"))  # else an Ogg file gets another number each time
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc=0.3*random(0)*lt(mod(t\\,1)\\,0.4)+0.3*sin(2765*t):d={t}:s={hz}",
                        *how, d / name], check=True)
    r = random.Random(seed)
    for name, (n, channels, bits, how) in APES.items():
        x = [int((12000 * math.sin(i / 20) + r.uniform(-1, 1) * 19000 * (i % 3000 < 1000)) * 2 ** (bits - 16)) for i in range(n * channels)]
        if name == "fast.ape":
            x[:4000] = [0] * 4000  # a silent frame
        (d / name).write_bytes(ape.ape(x, 8000 if name == "long.ape" else 44100, channels, bits, **how) + (ape.id3v1("Title", "Artist") if name == "long.ape" else ape.names("Title", "Artist", 700) if n > 6000 else b""))
    b = {n: (d / n).read_bytes() for n in FILES}
    for name, kinds in {"mixed.mp1": [(1, 1, 0, m) for m in range(4)], "mixed.mp2": [(v, 2, hz, mp2.JOINT) for v in (1, 2) for hz in range(3)]}.items():
        (d / name).write_bytes(b"".join(mp2.frame(r, *k, r.choice(mp2.rates(k[0], k[1], k[3]))) for k in kinds for _ in range(40)))
    (d / "joined.mp3").write_bytes(b["vbr.mp3"] * 3)
    (d / "mixed.mp3").write_bytes(b["cbr.mp3"] + b["noxing.mp3"] + b["mono22.mp3"] + b["mono8.mp3"])
    (d / "wrong.mp3").write_bytes(b["end.m4a"]) # something else than its name says
    (d / "named.mp3").write_bytes(id3.tag(3, "TIT2", id3.utf16("\u00dcn\u00ef\U0001f600"), "TPE1", id3.latin("\u00c4"), "APIC", id3.cover(3000), zeros=True) + id3.tag(4, "TIT2", id3.utf16be("Two"), footer=True, pad=9) + b["notag.mp3"])
    first = bare(b["noxing.mp3"])  # the kind of length that other encoders write
    (d / "other.mp3").write_bytes(first[:36] + b"VBRI" + bytes(6) + struct.pack(">II", len(first), 42) + first[54:])
    (d / "bad numbers.wav").write_bytes(b["float.wav"][:len(b["float.wav"]) // 2] + struct.pack("<4f", float("nan"), float("inf"), float("-inf"), 1e38) * 9000)
    (d / "stream.flac").write_bytes(b["cd.flac"][:21] + bytes([b["cd.flac"][21] & 0xf0, 0, 0, 0, 0]) + b["cd.flac"][26:]) # without a length
    sound = mp4.adts(b["low.aac"])  # with chunks as small as other programs make them
    (d / "many.m4a").write_bytes(mp4.m4a(sound, mp4.names("Title", "Artist"), chunks=(1, 2, 2)))
    (d / "high.m4a").write_bytes(mp4.m4a((mp4.high(sound[0]), *sound[1:]), kinds=[mp4.described(sound[1], 2, settings=struct.pack(">I", (5 << 11 | sound[1] << 7 | 2 << 3) << 16 | sound[1] << 15 | 2 << 10))], wide=True))
    (d / "apart.m4a").write_bytes(mp4.m4a(sound, chunks=(1, 4), gap=3000, first=False, before=mp4.other("vide")))
    video, chunks = asf.stream(3, asf.VIDEO, bytes(51)), {"per": 12, "mix": (4, 192, 64), "size": 900}  # WMA as other programs make it
    for name, kind, more in (("blocks.wma", (2, 44100, 2, 64000, 31), {"before": video, "others": [(3, [(ms, bytes(1500)) for ms in range(0, 1000, 99)])]}), ("curve.wma", (2, 22050, 2, 32000, 30), {"broadcast": True, "per": 2}),
                             ("chunks.wma", (1, 16000, 1, 16000, 1), chunks), ("inside.wma", (2, 32000, 2, 48000, 3), {"inside": True}), ("small.wma", (2, 8000, 1, 8000, 0), {"small": True, "single": True, "size": 500})):
        sound = asf.Sound(*kind)
        if more.pop("inside", 0):
            more["described"] = asf.extension(asf.extended(1, asf.stream(1, asf.AUDIO, asf.sort(sound)), ("German", ""), (b"", bytes(22))))
        (d / name).write_bytes(asf.asf(sound.units(1.2), sound, said=asf.names("Title") + asf.more_names(AlbumArtist="Artist"), **more))
    good, low = (oggs.packets(b[n]) for n in ("good.ogg", "low.ogg"))  # several songs in one, other streams beside them, and all that the format allows
    (d / "mixed.ogg").write_bytes(b"".join(oggs.stream(good, 1, pieces=3) + oggs.stream(low, 2, start=99999999) + oggs.stream(good, 1) + oggs.stream(low, 4, per_page=2)))
    beside = [oggs.page(9, i, i, 2 * (i == 0), [255] * 8, bytes(2040)) for i in range(40)]
    (d / "beside.ogg").write_bytes(b"".join(x for both in zip(oggs.stream(good, most=2000), beside) for x in both))
    long = [*good[:3], *(p.ljust(5700 + 97 * i, b"\0") if i % 3 == 1 else p for i, p in enumerate(good[3:40]))]  # some fit into the memory, some do not
    (d / "large.ogg").write_bytes(b"".join(x for both in zip(oggs.stream(long, pieces=26), beside) for x in both))
    songs = [oggs.stream(low[:3] + low[3 + i:9 + i], i) for i in range(1, 40)]  # more in one file than their places are remembered
    (d / "mixed many.ogg").write_bytes(b"".join(x for song in songs for x in song))
    (d / "cover.ogg").write_bytes(b"".join(oggs.stream([good[0], oggs.comments("cover=" + "Zm9v" * 90000, "TITLE=T", "ARTIST=A"), *good[2:]])))
    for i in range(8):  # half of them as the first encoders made them
        (d / f"strange{i}.ogg").write_bytes(b"".join(oggs.stream(oggs.strange(i, floor=i % 2, listed=i in (2, 3), entries=81 if i in (2, 3) else 625, room=2500, **({"hz": 96000 * (i - 5)} if i > 5 else {})))))
    (d / "empty.ogg").write_bytes(b"")
    (d / "empty.mp3").write_bytes(b"")
    (d / "empty.wav").write_bytes(b"")
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        done = list(pool.map(lambda x: subprocess.run([HERE / "fuzz", *map(str, x), *sorted(d.iterdir())], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}, capture_output=True, text=True, errors="replace"), runs))
for r in done:
    print(r.stdout + r.stderr if r.returncode or r is done[0] else r.stdout.splitlines()[-1])
sys.exit(any(r.returncode for r in done))
