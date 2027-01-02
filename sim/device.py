"""For the tests of the player as a whole: one with what is in its built-in storage, the card in it, and what its clock keeps while
it is off; and what runs the checks of such a test, four at a time (JOBS=N)."""
import array
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from rows import IN_SONG

HERE = Path(__file__).resolve().parent


class Place:
    """D / name: in a folder of its own for each check, as several run at the same time; it is gone when that is over"""
    common = folder = Path(os.environ.get("TEST_DIR") or tempfile.mkdtemp())  # common: for what several of them use

    def __truediv__(self, name):
        return self.folder / name


D = Place()
CHECKS = []
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1"}
SONG = "play,wait:400,play,wait:400,play,wait:600,expect:screen=100,"  # from Home: the first folder, its first song
HOME = "voldn,volup,wait:200," + "back,wait:500," * 3 + "expect:screen=0,"  # from a song in a folder; a dark screen only lights up at first
OPTIONS = "voldn,volup,wait:200,m,wait:300,expect:screen=8,"  # of the song on show
SPEED, PART, FOLDER = (f"{'down,wait:300,' * IN_SONG[n]}expect:sel={IN_SONG[n]}," for n in ("speed", "part", "folder"))


def check(name):
    def add(f):
        CHECKS.append((name, f))
        return f
    return add


def one(k):
    name, f = CHECKS[k]
    with tempfile.TemporaryDirectory(dir=D.common) as d:
        D.folder = Path(d)
        try:
            return 1, f"ok    {name:44} {f() or ''}"
        except Exception as e:  # noqa: a failed check, whatever it is
            return 0, f"FAIL  {name}: {type(e).__name__} {str(e)[-600:]}"


def run(*programs):
    """builds them; then the checks that are named on the command line, or all"""
    subprocess.run(["make", "-s", "-C", HERE, *programs], check=True)
    os.environ["TEST_DIR"] = str(D.common)
    chosen = [k for k, (name, _) in enumerate(CHECKS) if not sys.argv[1:] or any(a in name for a in sys.argv[1:])]
    bad = 0
    with ProcessPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        for ok, text in pool.map(one, chosen):
            bad += not ok
            print(text, flush=True)
    subprocess.run(["rm", "-rf", D.common])
    sys.exit(bool(bad) or not chosen)


def sh(*a, **k):
    return subprocess.run([str(x) for x in a], check=True, capture_output=True, env={**ENV, **k}).stdout


def riff(b, hz, channels=2):
    """samples as a WAV file"""
    return (b"RIFF" + struct.pack("<I", len(b) + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, hz, 2 * channels * hz, 2 * channels, 16)
            + b"data" + struct.pack("<I", len(b)) + b)


def wav(path, samples, hz, channels=2):
    path.write_bytes(riff(samples if isinstance(samples, bytes) else array.array("h", samples).tobytes(), hz, channels))
    return path


def pack(sound, song, *how):
    """a WAV file as Monkey's Audio, which ffmpeg cannot write"""
    sh(sys.executable, HERE / "ape.py", sound, song, *how)
    return song


def image(path, songs, sector=512, size="200M"):
    """a new storage: songs as {path: host file}"""
    path.unlink(missing_ok=True)
    sh("truncate", "-s", size, path)
    sh("mkfs.fat", "-F", "32", "-S", sector, path)
    put(path, songs)
    return path


def put(path, songs):
    for dst, src in songs.items():
        for i, c in enumerate(dst):
            if c == "/":
                subprocess.run(["mmd", "-i", path, "-D", "s", "::" + dst[:i]], env=ENV, stdin=subprocess.DEVNULL, capture_output=True)
        sh("mcopy", "-o", "-i", path, src, "::" + dst)


def pitch(s, hz):
    """from where it goes through zero, upwards"""
    at = [i + s[i] / (s[i] - s[i + 1]) for i in range(len(s) - 1) if s[i] <= 0 < s[i + 1]]
    return (len(at) - 1) / (at[-1] - at[0]) * hz


class Player:
    """own: the songs in the built-in storage. If it can be written, this is where everything is kept"""

    def __init__(self, name, card=None, own=None, writes=True):
        self.card = image(D / f"{name}.card", card) if card is not None else "none"
        self.own = image(D / f"{name}.own", own, sector=1024) if own is not None else None
        self.kept = D / f"{name}.kept"
        self.env = {**ENV, "REDRAW": "1", "KEPT": str(self.kept), **({"BUILTIN": str(self.own)} if self.own else {}), **({"BUILTIN_WRITE": "0"} if self.own and writes else {})}

    def forget(self):
        """as new, with the same songs"""
        self.kept.unlink(missing_ok=True)
        for f in "A02OS.CFG", "A02OS.PLC":
            for storage in self.card, self.own:
                if storage and storage != "none":
                    subprocess.run(["mdel", "-i", storage, "::" + f], env=ENV, capture_output=True)
        return self

    def on(self, steps, start=3500, **env):
        """switched on, used, and without power at the end of the steps"""
        env = {**self.env, **env}
        p = subprocess.run([HERE / "sim", self.card, f"wait:{start}," + steps.strip(",")], capture_output=True, text=True, timeout=300, env=env)
        assert not p.returncode, (p.stdout + p.stderr)[-500:]
        return p.stdout + p.stderr
