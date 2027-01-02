#!/usr/bin/env python3
"""Cards of every size and format, as they are sold and as computers format them: songs at the beginning and at the very end are
found and play, the settings and a recording are written, the size is right, and the file system is in order afterwards.
Needs mkfs.fat, mkfs.exfat, sfdisk and room for about 1 GB in the temporary folder. size_test.py [part of a name]..."""
import os, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from rows import RECORDER, ROW

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
G = 10**9
CARDS = [  # size, format, cluster in sectors, partition table and first sector
    (1 * G, "fat16", 32, "dos", 129), (2 * G, "fat16", 64, "dos", 135), (2 * G, "fat32", 8, "dos", 2048),
    (4 * G, "fat32", 64, "dos", 8192), (8 * G, "fat32", 64, "dos", 8192), (16 * G, "fat32", 64, "", 0), (32 * G, "fat32", 64, "dos", 8192),
    (64 * G, "exfat", 256, "dos", 32768), (128 * G, "exfat", 256, "dos", 32768), (256 * G, "exfat", 512, "dos", 65536),
    (512 * G, "exfat", 512, "dos", 65536), (1000 * G, "exfat", 1024, "dos", 65536), (1500 * G, "exfat", 1024, "dos", 65536), (2000 * G, "exfat", 1024, "dos", 65536),
    (64 * G, "exfat", 256, "", 0), (128 * G, "exfat", 64, "gpt", 2048), (512 * G, "exfat", 256, "gpt", 411648),
    (128 * G, "fat32", 64, "dos", 2048), (512 * G, "fat32", 128, "dos", 2048), (2000 * G, "fat32", 128, "dos", 2048), (64 * G, "fat32", 64, "gpt", 2048),
    (32 * G, "exfat", 64, "gpt, first an NTFS partition", 500000), (32 * G, "fat32", 64, "dos, first one beyond the end", 500000),
]
HOME, OPEN = "back,wait:300,back,wait:300,back,wait:600,expect:screen=0,", "play,wait:400,play,wait:400,expect:screen=100,wait:3000,expect:speaker,"
SCRIPT = ("wait:3500,play,wait:600,expect:screen=1," + OPEN + "expect:text=At the start,play,wait:1500,back,wait:300,back,wait:300,next,wait:200,"
          + OPEN + "expect:text=At the end,play,wait:1500," + HOME
          + "next,wait:120,next,wait:120,next,wait:120," + RECORDER + "wait:600,expect:screen=12,play,wait:3000,expect:screen=4,back,wait:1500,expect:screen=12,back,wait:600,expect:screen=11,back,wait:300,expect:screen=0,"
          + "expect:sel=2,next,wait:120,next,wait:120,next,wait:120,play,wait:300,expect:screen=6," + "down,wait:120," * ROW["card"]
          + f"wait:300,expect:sel={ROW['card']},expect:text=%s,state")


def run(*a, **k):
    return subprocess.run([str(x) for x in a], capture_output=True, text=True, env={**ENV, **k})


def move(src, at_src, dst, at_dst, size):
    """Copies what is there and leaves out the holes: a card of 2 TB in a second."""
    with open(src, "rb") as a, open(dst, "r+b") as b:
        at = at_src
        while True:
            try:
                at = os.lseek(a.fileno(), at, os.SEEK_DATA)
            except OSError:
                return
            end = os.lseek(a.fileno(), at, os.SEEK_HOLE)
            while at < min(end, at_src + size):
                part = os.pread(a.fileno(), min(1 << 20, end - at, at_src + size - at), at)
                os.pwrite(b.fileno(), part, at - at_src + at_dst)
                at += len(part)
            if end >= at_src + size:
                return
            at = end


def card(job):
    size, fs, cluster, table, first = job
    name = f"{size / G:.0f} GB {fs}, {cluster / 2:.0f} KB clusters, {'no partitions' if not table else table + f' from {first}'}"
    if sys.argv[1:] and not any(a in name for a in sys.argv[1:]):
        return 1
    with tempfile.TemporaryDirectory() as d:
        vol, img = Path(d) / "vol", Path(d) / "card"
        sectors = size // 512
        length = (sectors - first - (34 if table == "gpt" else 0)) * 512
        for f, n in (vol, length), (img, sectors * 512):
            with open(f, "wb") as h:
                h.truncate(n)
        make = ["mkfs.exfat", "-c", f"{cluster // 2}K"] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", cluster]
        steps = [run(*make, vol)]
        table, _, other = table.partition(",")
        if table:
            kind = {"gpt": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"}.get(table, {"fat16": "6", "fat32": "c", "exfat": "7"}[fs])
            small = f"start=2048, size=409600, type={kind if other else 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'}\n" if first > 400000 else ""
            r = subprocess.run(["sfdisk", "-q", img], input=f"label: {table}\n{small}start={first}, type={kind}\n", capture_output=True, text=True)
            steps.append(r)
            with open(img, "r+b") as h:
                if "NTFS" in other:
                    h.seek(2048 * 512)
                    h.write(b"\xebR\x90NTFS    ".ljust(510, b"\0") + b"\x55\xaa")
                elif other:
                    h.seek(446 + 8)
                    h.write(struct.pack("<II", sectors + 5000, 409600))
        out = "".join(s.stdout + s.stderr for s in steps if s.returncode)
        if out:
            print(f"FAIL  {name}: making the card\n{out}")
            return 0
        move(vol, 0, img, first * 512, length)
        put = run(SIM, img, "put", SONGS[0], "/Music/A/At the start.mp3"), run(SIM, img, "put", SONGS[1], "/Music/B/At the end.mp3", AT="0.9995")
        r = run(SIM, img, SCRIPT % (f"{size / G:.0f} GB" if size < 1000 * G else f"{size / G / 1000:g} TB"))
        out = "".join(p.stdout + p.stderr for p in put if p.returncode) + (r.stdout + r.stderr if r.returncode or "FAILED" in r.stdout else "")
        same = [subprocess.run([SIM, img, "get", f"/Music/{f}.mp3"], capture_output=True, env=ENV).stdout == s.read_bytes() for f, s in (("A/At the start", SONGS[0]), ("B/At the end", SONGS[1]))]
        ls = run(SIM, img, "ls").stdout
        out += "" if all(same) else f"songs unchanged: {same}\n"
        out += "" if "A02OS.CFG" in ls and re.search(r"/REC/MEMO0001.MP3 1?\d{5} ", ls) else "settings or recording missing:\n" + ls
        end = 0  # the last sector in use must really be near the end of the card
        with open(img, "rb") as h:
            at = sectors * 512 * 99 // 100
            try:
                end = os.lseek(h.fileno(), at, os.SEEK_DATA) < length + first * 512
            except OSError:
                pass
        out += "" if end else "nothing was written near the end\n"
        vol.unlink()
        with open(vol, "wb") as h:
            h.truncate(length)
        move(img, first * 512, vol, 0, length)
        f = run("fsck.exfat", "-n", vol) if fs == "exfat" else run("fsck.fat", "-n", vol)
        out += "" if not f.returncode else "file system: " + f.stdout + f.stderr
        print(("FAIL  " if out else "ok    ") + name + ("\n" + out[-1500:] if out else ""), flush=True)
        return not out


with tempfile.TemporaryDirectory() as t:
    SONGS = [Path(t) / f"{i}.mp3" for i in range(2)]
    for i, s in enumerate(SONGS):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"anoisesrc=d=40:a=0.3:r=44100:seed={i}", "-ac", "2", "-b:a", "192k", s], check=True)
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        good = list(pool.map(card, CARDS))
sys.exit(not all(good))
