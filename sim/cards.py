"""Cards, built-in storages, songs and text files for lists_test.py and lyrics_test.py"""
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
SEED = int(os.environ.get("SEED", 1))


class Place:
    """D / name: in a folder of its own for each test, which is gone as soon as that is over"""
    here = threading.local()

    def __truediv__(self, name):
        return self.here.folder / name


D = Place()
# the byte in the settings file for (shuffle, repeat)
BYTE = {(0, "off"): 0, (0, "all"): 1, (0, "one"): 2, (1, "all"): 3, (1, "off"): 4, (1, "one"): 5}


def sh(*a, env=ENV):
    return subprocess.run([str(x) for x in a], check=True, capture_output=True, env=env).stdout


def song(n, secs=20, _made={}, _one=threading.Lock()):
    """an MP3 file whose title is its number"""
    with _one:
        if secs not in _made:
            f = D / f"plain{secs}.mp3"
            sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={secs}:r=44100", "-map_metadata", "-1", "-write_xing", "0", "-id3v2_version", "0", f)
            _made[secs] = f.read_bytes()
    t = b"\0%d" % n
    f = b"TIT2" + struct.pack(">I", len(t)) + b"\0\0" + t
    return b"ID3\3\0\0" + bytes([0, 0, len(f) >> 7, len(f) & 127]) + f + _made[secs]


def hard(kind, secs=60, _made={}, _one=threading.Lock()):
    """a song that needs much of the card and of the processor, without tags"""
    with _one:
        if (kind, secs) not in _made:
            f = D / f"hard{secs}.{kind}"
            how = {"flac": ["-ar", "96000", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"], "mp3": ["-ar", "48000", "-b:a", "320k"],
                   "m4a": ["-ar", "48000", "-c:a", "aac", "-aac_pns", "0", "-aac_ms", "0", "-aac_tns", "0", "-b:a", "320k"]}[kind]
            sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={SEED}:d={secs}:a={.004 if kind == 'flac' else .4}:r=96000", "-ac", "2", *how, "-map_metadata", "-1", f)
            _made[kind, secs] = f.read_bytes()
    return _made[kind, secs]


def card(img, files, fs="fat32", mb=40):
    """files: path -> bytes, in this order"""
    img.unlink(missing_ok=True)
    sh("truncate", "-s", f"{mb}M", img)
    sh(*(["mkfs.exfat", "-c", "4K"] if fs == "exfat" else ["mkfs.fat", "-F", fs[3:], "-s", "4" if fs == "fat16" else "1" if mb < 100 else "8"]), img)
    put(img, files)
    return img


def put(img, files, builtin=False):
    """onto a card, or a built-in storage; paths as the player has them"""
    where = ("none", {**ENV, "BUILTIN": str(img), "BUILTIN_WRITE": "0"}) if builtin else (img, ENV)
    with tempfile.TemporaryDirectory(dir=D.here.folder) as d:
        a = []
        for i, (path, data) in enumerate(files.items()):
            Path(d, str(i)).write_bytes(data)
            a += [f"{d}/{i}", path if path[1] == ":" or not builtin else "1:" + path]
        for i in range(0, len(a), 2000):
            sh(SIM, where[0], "put", *a[i:i + 2000], env=where[1])


def own(img, files, mb=80, kb=1):
    """the built-in storage, with sectors of 1024 bytes. The player comes with clusters of 32 KB, and a computer makes them of 4 KB or more on
    a storage of that size: smaller ones are harder than anything that is real"""
    img.unlink(missing_ok=True)
    sh("truncate", "-s", f"{mb}M", img)
    sh("mkfs.fat", "-F", "32", "-S", "1024", "-s", str(kb), img)
    if files:
        put(img, files, True)
    return img


def read(img, path):
    """a file on a card, or (1:/...) on a built-in storage; None = it is not there"""
    env = {**ENV, "BUILTIN": str(img)}
    p = subprocess.run([SIM, "none" if path[1] == ":" else str(img), "get", path], capture_output=True, env=env)
    return None if p.returncode else p.stdout


def coded(r, lines):
    """these lines in one of the usual codes and line ends"""
    end = r.choice(["\n", "\r\n", "\r\n", "\r"])
    t = end.join(lines) + end * r.randint(0, 2)
    codes = ["utf-8", "utf-8", "utf-8-sig", "utf-16"]
    try:
        b = t.encode("cp1252")
        if not re.search(rb"[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xff][\x80-\xbf]{3}", b):
            codes += ["cp1252"] * 4
    except UnicodeEncodeError:
        pass
    code = r.choice(codes)
    return ("\ufeff" + t).encode("utf-16-be") if code == "utf-16" and r.random() < .5 else t.encode(code)


def spoiled(r, b):
    """the same file, damaged"""
    b = bytearray(b)
    for _ in range(r.randint(1, 9)):
        how, k = r.randrange(9), r.randrange(len(b) + 1)
        if how < 2:
            b[k:k + 1] = bytes([r.randrange(256)])
        elif how == 2:
            del b[k:k + r.randrange(40)]
        elif how == 3:
            b[k:k] = r.randbytes(r.randrange(20))
        elif how == 4:
            b[k:k] = r.choice([b"/", b"\\", b"../", b"..", b".", b":", b"1:", b"1:/", b"\xff\xfe", b"\xfe\xff", b"\xe2\x80", b"\xf0", b"\0", b"%", b"*?", b"[", b"]", b"9"]) * r.choice([1, 2, 30, 700])
        elif how == 5:
            b[k:k] = bytes(r.choice(b"ab/. \xc3\xff") for _ in range(r.choice([300, r.randint(500, 520), 1020, 1030, 5200])))
        elif how == 6:
            b[k:k] = b[r.randrange(len(b) + 1):][:900]
        elif how == 7:
            b = b[:k]
        else:
            b = bytearray(b.translate(None, r.choice([b"\r\n", b"\0", b"/", b" "])))
    return bytes(b)


def settings(byte, path="", playlist="", number=0, secs=0, theme=None, pos=0, light=0, look=0, speed=0):
    """as version 0.6 left them, or, with one of the themes, in today's form; path: the song to go on with after so many seconds, at this byte of it, number: its place in the playlist, from 0 on.
    With a theme also: the look of Now playing, and the speed"""
    b = struct.pack("<I16B", 0x41303243, 4 if theme is None else 6, theme or 0, 12, 7, 0, byte, light, 0, 0, 0, theme is not None, 0, 0, 0, 1, 0) + struct.pack("<II", pos, secs)
    at, _, name = path.rpartition("/")
    where = at.encode() + (b"\0" + struct.pack("<H", number) + playlist.encode() if playlist else b"")
    b += where.ljust(256, b"\0") + name.encode().ljust(256, b"\0") + (b"" if theme is None else bytes([0, 0, 0, 0, 0, speed | look << 3, 0, 0]))
    h = 2166136261
    for c in b:
        h = (h ^ c) * 16777619 & 0xffffffff
    return (b + struct.pack("<I", h)).ljust(1024, b"\0")


class Broken(AssertionError):
    pass


def run(img, steps, **env):
    """what the simulator says; an error if it stops"""
    p = subprocess.run(["nice", SIM, str(img), steps], capture_output=True, text=True, env={**ENV, "SONGS": "1", **{k: str(v) for k, v in env.items()}})
    if p.returncode:
        raise Broken((p.stdout + p.stderr).split("Shadow bytes")[0][-1500:])  # what follows that says nothing
    return p.stdout


# While a song plays: its menu, the last row there, and Yes
DELETE = "m,wait:400,m,wait:200,play,wait:400,expect:screen=9,expect:text=You can't get it back$,down,wait:200,play,wait:900,"


def titles(out):
    """the songs that were started"""
    return [int(l[5:]) for l in out.splitlines() if l.startswith("song ") and l[5:].isdigit()]


def heard(out):
    """after each step `texts`: the song that was started last, and its number as it is written on the screen, "3 / 25" """
    got, now = [], 0
    for line in out.splitlines():
        if re.fullmatch(r"song \d+", line):
            now = int(line[5:])
        elif line.startswith("texts "):
            n = re.findall(r"\|(\d+) ?/ ?(\d+)\|", line.replace("|", "||"))
            got.append((now, *(map(int, n[-1]) if n else (0, 0))))
    return got


def every(tests):
    """tests: (function, arguments...). Runs them side by side, says how each ended, and ends the program"""
    only, bad = os.environ.get("ONLY", ""), 0

    def one(t):
        with tempfile.TemporaryDirectory() as d:
            D.here.folder = Path(d)
            try:
                return t, "", t[0](*t[1:]) or ""
            except Exception as e:  # noqa: BLE001
                return t, f"{type(e).__name__} {e}", ""

    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as ex:
        for t, e, said in ex.map(one, [t for t in tests if only in " ".join(map(str, (t[0].__name__, *t[1:])))]):
            bad += bool(e)
            print("FAIL " if e else "ok   ", t[0].__name__, *t[1:], e or said, flush=True)
    sys.exit(bad > 0)
