"""What was converted for a player stays on this computer for a while: so the next player gets the same much sooner. It lies where a computer keeps what it can
make again, and whoever wants the room back can delete it at any time"""
import contextlib
import os
import re
import shutil
import sys
import time
from pathlib import Path

from usb import Problem

MOST, SHARE = 20e9, 4  # bytes that may stay: so many, but no more than this part of what would be free without them
KEEP = 30 * 86400      # seconds after which a thing goes that nobody has wanted again
NAME = re.compile("[0-9a-f]{32}([.]part)?")  # a folder for each thing (things.Thing.waits()); with this ending until it is finished


def folder():
    """Where that is. Only one at a time may work in it: (the folder, what holds it)"""
    base = Path.home() / "Library/Caches" if sys.platform == "darwin" else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = base / "nocturne/add"
    cache.mkdir(parents=True, exist_ok=True)
    held = open(cache / "lock", "w")
    try:
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Problem("Something is already being added in another window. Let that finish first.")
    except (ImportError, OSError):  # not every system and every home folder can do that
        pass
    return cache, held


def those_in(cache):
    """What is there: [(when it was wanted last, its bytes, its folder)], the newest first"""
    return sorted(((f.stat().st_mtime, sum(x.stat().st_size for x in f.iterdir()), f) for f in cache.iterdir() if NAME.fullmatch(f.name)), reverse=True)


def tidy(cache, wanted, new):
    """Makes room before something is converted. wanted: the names of what is needed now; new: how many bytes will come. What was not finished goes, and then what
    nobody has wanted for the longest time. Returns how many bytes of the new things can stay"""
    for name in wanted:
        with contextlib.suppress(OSError):  # most are not there yet
            os.utime(cache / name)
    there = those_in(cache)
    left = min(MOST, (shutil.disk_usage(cache).free + sum(size for _, size, _ in there)) / SHARE) - new
    for when, size, f in there:
        left -= size
        if f.suffix or f.name not in wanted and (left < 0 or time.time() - when > KEEP):
            shutil.rmtree(f, ignore_errors=True)
            left += size
    return left + new


def clear(cache):
    """Deletes all of it. Returns how many bytes that were"""
    there = those_in(cache)
    for _, _, f in there:
        shutil.rmtree(f, ignore_errors=True)
    return sum(size for _, size, _ in there)
