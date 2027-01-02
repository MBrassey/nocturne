#!/usr/bin/env python3
"""Our FatFs (lib/fatfs/ff.c and what fs.c adds) on file systems of every kind, made by the usual tools of the computer: volume.c makes, changes,
moves, lists, finds and deletes files and folders in any order, while two songs are read wherever FatFs lets them read on. What is there
afterwards is read here without FatFs (fat.py) and by the computer's own checker, and has to be the same. Where volumes are damaged on purpose,
everything has to come to an end.

  volume_test.py [SEED] [STEPS] [NAME]...    NAME: only these, by a part of their names"""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import fat

SEED = int(next((a for a in sys.argv[1:] if a.isdigit()), "1"))
STEPS = int((*[a for a in sys.argv[1:] if a.isdigit()], "", "")[1] or 900)
ONLY = [a for a in sys.argv[1:] if not a.isdigit()]
HERE = os.path.dirname(os.path.abspath(__file__))
subprocess.run(["make", "-s", "-C", HERE, "volume"], check=True)
MB = 1 << 20
# what it is called: megabytes, how it is made, how volume.c goes about it. The sizes of the clusters are bytes
KINDS = {
    "exFAT, 128 KB": (900, ["mkfs.exfat", "-c", "128K"], {}),
    "exFAT, 512 KB, nearly full": (100, ["mkfs.exfat", "-c", "512K"], {"long": 60}),
    "exFAT, 4 KB": (300, ["mkfs.exfat", "-c", "4K"], {}),
    "exFAT, 512 bytes, nearly full": (12, ["mkfs.exfat", "-c", "512"], {"long": 12}),
    # a card of 2 TB, as it is sold, and with other clusters. With more than half of it taken, what is new lies behind 2^31 sectors
    **{f"exFAT, {kb} KB, 2 TB": (2 * 10**12 // MB, ["mkfs.exfat", "-c", f"{kb}K", "-b", "64M"], {"up": up}) for kb, up in ((512, 60), (256, 75), (128, 99))},
    "exFAT, a folder of 6,000": (300, ["mkfs.exfat", "-c", "32K"], {"many": 6000, "steps": 0.3}),
    "FAT32, 512 bytes": (120, ["mkfs.fat", "-F", "32", "-s", "1"], {}),
    "FAT32, 512 bytes, nearly full": (34, ["mkfs.fat", "-F", "32", "-s", "1"], {"long": 30}),
    "FAT32, a folder of 4,000": (600, ["mkfs.fat", "-F", "32", "-s", "8"], {"many": 4000, "steps": 0.3}),
    "FAT16, 2 KB": (100, ["mkfs.fat", "-F", "16", "-s", "4"], {}),
    "FAT16, nearly full": (12, ["mkfs.fat", "-F", "16", "-s", "2"], {"long": 8}),
    "exFAT, damaged": (40, ["mkfs.exfat", "-c", "4K"], {"bad": 200, "steps": 0.3}),
    "FAT32, damaged": (40, ["mkfs.fat", "-F", "32", "-s", "1"], {"bad": 200, "steps": 0.3}),
}


def one(name, seed):
    """What is wrong, and a line about what happened"""
    mb, how, extra = KINDS[name]
    extra = dict(extra)
    steps = int(STEPS * extra.pop("steps", 1))
    f, path = tempfile.mkstemp(".img", "volume-")
    try:
        os.truncate(f, mb * MB)
        os.close(f)
        r = subprocess.run([*how, path], capture_output=True, text=True)
        if r.returncode:
            return [f"cannot be made: {r.stderr[:200]}"], ""
        r = subprocess.run([f"{HERE}/volume", path, "0", str(seed), str(steps), *(f"{k}={v}" for k, v in extra.items())],
                           capture_output=True, text=True, errors="surrogateescape", timeout=600)
        lines = r.stdout.split("\n")
        last = (lines[-2:] or [""])[0]
        if r.returncode or not last.startswith("ok"):
            return [last[:300] + r.stderr[:1500]], ""
        if "bad" in extra:
            return [], last[4:]
        want = {}
        for s in lines:
            if s.startswith("is\t"):
                _, p, folder, size, _ = s.split("\t")
                want[p] = (folder == "1", int(size))
        wrong = []
        v = fat.Volume(fat.Sparse(path))
        have = {}
        for e in v.tree(wrong):
            have[e.path if e.path.startswith("/") else "/" + e.path] = (bool(e.attr & fat.DIR), 0 if e.attr & fat.DIR else e.size)
        wrong += [f"not there: {p}" for p in want if p not in have] + [f"nobody made it: {p}" for p in have if p not in want]
        wrong += [f"{p}: {have[p]} instead of {want[p]}" for p in want if p in have and have[p] != want[p]]
        wrong += [str(w) for w in v.check()]
        check = ["fsck.exfat", "-n", path] if how[0] == "mkfs.exfat" else ["fsck.fat", "-n", path]
        r = subprocess.run(check, capture_output=True, text=True, errors="replace")
        if r.returncode:
            wrong.append(f"{check[0]}: {(r.stdout + r.stderr)[-400:]}")
        return wrong[:6], last[4:]
    finally:
        os.unlink(path)


def main():
    kinds = [k for k in KINDS if not ONLY or any(o.lower() in k.lower() for o in ONLY)]
    bad = 0
    with ThreadPoolExecutor(int(os.environ.get("TESTS", "2"))) as pool:
        for k, (wrong, what) in zip(kinds, pool.map(lambda k: one(k, SEED), kinds)):
            print("FAIL" if wrong else "ok  ", k + ":", "; ".join(wrong) if wrong else what, flush=True)
            bad += bool(wrong)
    print(f"{bad} FAILED, seed {SEED}" if bad else f"all passed, seed {SEED}")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
