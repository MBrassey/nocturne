#!/usr/bin/env python3
"""Nocturne for AGPTEK A02-family music players.

  nocturne check               look at the player and at this computer, change nothing, and say whether Nocturne can be installed
  nocturne install [--offline] put the newest version on the player for good, or upgrade it
  nocturne restore             put the original system back
  nocturne add FILE...         put films, songs, photos and books on the player, whatever kind they are (nocturne add --help)
  nocturne update              only get the newest version
  nocturne status              show versions and whether a player is plugged in
  nocturne setup               prepare this computer: access to the player (Linux, asks for the password once) and programs

Installing first saves and checks a copy of the player's own system. That system also stays on the player: hold M
while switching on, or choose Settings, System, Original system. If installing is interrupted, run it again.
The player only has to be plugged in and switched on. With a Nocturne older than 0.9 choose Settings, System, USB recovery on it.
"""
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import parts
from usb import NORMAL, RECOVERY, RUNNING, Problem, Usb, how_to_install, plugged, reason, version

REPO = "MBrassey/nocturne"
ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path(os.environ.get("NOCTURNE_HOME", Path.home() / ".local/share/nocturne"))
RULES, RULE = Path("/etc/udev/rules.d"), "70-mp3-recovery.rules"
IMAGE = ((0x118000, "os/more.bin"), (0x112000, "os/side.bin"), (0x10A000, "os/art/boot.art"), (0x10F600, "os/art/wallpaper.art"),
         (0x120000, "os/a02os.bin"))  # start.s
ENTRY = 0x120001


def damaged(root=None):
    """The files of this Nocturne that are missing, or not as they were when it was packed (tools/pack.sh) or when the build ended (os/Makefile).
    Whatever has happened to them: nothing gets onto a player then. root: of another version"""
    root = root or ROOT
    try:
        sums = next(f for f in (root / "files.sum", root / "os/files.sum") if f.exists())
        *lines, last = sums.read_text().splitlines(True)
        if hashlib.sha256("".join(lines).encode()).hexdigest() != last.split()[0]:
            return [sums.name]
    except (StopIteration, OSError, ValueError, IndexError):  # there is none, or nothing in it that makes sense
        return ["files.sum"]

    def right(digits, name):
        try:
            return hashlib.sha256((sums.parent / name).read_bytes()).hexdigest() == digits
        except OSError:
            return False
    return [name for digits, name in (line.split(maxsplit=1) for line in "".join(lines).splitlines()) if not right(digits, name)]


def complete():
    """Before anything is done to a player"""
    bad = damaged()
    if bad:
        which = ", ".join(bad[:3]) + (f" and {len(bad) - 3} more" if len(bad) > 3 else "")
        raise Problem(f"Some of Nocturne's files on this computer are damaged or missing: {which}.\nGet it once more, then run the same command again:"
                      f"\n  curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | sh" if (ROOT / "files.sum").exists() or
                      not (ROOT / "os/Makefile").exists() else f"The build is not complete: {which}. Run 'make -C os all' first.")


def start():
    """For developers, so it is not in the help: the system runs from the player's memory until it is switched off. That is no way to get
    to know Nocturne. It cannot read the player's own storage then, where its programs and decoders are, too: it plays no songs."""
    complete()
    import flash
    allow()
    files = [(addr, (ROOT / f).read_bytes()) for addr, f in IMAGE]
    u, how = Usb(), flash.AGAIN
    try:
        if flash.connect() is None:
            how = flash.WAITS.format("install")
            raise Problem("An installation on this player has not been finished.")
        if not u.open(RECOVERY):
            raise Problem("The player is not connected any more.")
        if u.chip() != 0x3051:
            raise Problem("This player has a different chip, so Nocturne will not run on it.")
        print(f"Starting Nocturne {VERSION}...")
        for addr, data in files:
            u.write(addr, data)
        u.jump(ENTRY)
    except (Problem, KeyboardInterrupt, OSError) as e:
        raise Problem(f"{reason(e)}\n{how}")
    finally:
        u.close()
    time.sleep(8)  # a system that failed to start is restarted by the player's watchdog within 7 s
    if plugged() in (RECOVERY, NORMAL):
        raise Problem("Nocturne did not keep running. Hold Play for 30 seconds, then let go: that restarts the player.")
    print("Nocturne is running. You can unplug the player now.\n"
          "Switching the player off and on brings back the system that is installed on it.")


def status(mode):
    return {RUNNING: f"plugged in, running Nocturne {version()}", NORMAL: "plugged in, with its original system",
            RECOVERY: "plugged in, in USB recovery",
            None: "not found (a Nocturne older than 0.9 is only visible after choosing Settings, System, USB recovery on it)"}[mode]


def file(a, option):
    """The one that follows this option, if it is there"""
    return a[a.index(option) + 1] if option in a[1:-1] else None


def permanent(a):
    complete()
    import flash
    allow()
    flash.run(HOME, a[0] == "restore", VERSION, file(a, "--package"), file(a, "--loader"), file(a, "--net"))


def check(a):
    setup()
    complete()
    import flash
    flash.check(HOME, VERSION, file(a, "--package"))


def allow():
    """Lets this user talk to the player (Linux)."""
    src, dst = ROOT / "tools" / RULE, RULES / RULE
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        return
    try:
        if dst.read_bytes() == src.read_bytes():
            return
    except OSError:
        pass
    print("Allowing access to the player (asks for your computer password once)...", flush=True)
    cmd = (f"mkdir -p {RULES} && install -m 644 -o root -g root {shlex.quote(str(src))} {dst} && udevadm control --reload && "
           "{ udevadm trigger --subsystem-match=usb --attr-match=idVendor=10d6; udevadm settle -t 10; true; }")
    window = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    for asker in ["pkexec"] * bool(window) + ["sudo"]:
        if shutil.which(asker):
            code = subprocess.run([asker, "sh", "-c", cmd]).returncode
            if not code:
                time.sleep(2)  # the computer may still be looking at a player that is connected
                return
            if asker == "pkexec" and code == 126:  # the person closed the window
                break
    raise Problem("Access to the player was not set up. Run 'nocturne setup' and type your computer password when it asks.\n"
                  "If you may not change this computer, ask the person who looks after it to run that command.")


def setup():
    """Everything installing will need, so that it can be put right before a player is connected."""
    allow()
    HOME.mkdir(parents=True, exist_ok=True)
    room = 100 if parts.load(HOME / "parts") else 200  # MB: a system may have 67; the maker's update has 64, and twice 28 when it is unpacked
    if shutil.disk_usage(HOME).free < room * 1_000_000:
        raise Problem(f"This computer's disk is nearly full. Make {room} MB of room on it, then try again.")
    need = parts.needed(HOME / "parts")
    try:
        Usb()
    except Problem:
        need.insert(0, "libusb")
    if need:
        raise Problem(how_to_install(*need))
    print("This computer is ready.")


# ---------- updates ----------

class NoAnswer(Problem):
    pass


def number(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def update(again=False):
    """Returns the folder of the newest version. again: also if it is this one, as its files are damaged"""
    try:
        rel = json.loads(parts.download(f"https://api.github.com/repos/{REPO}/releases/latest", 1_000_000))
        new = rel["tag_name"].lstrip("v")
        if number(new) < number(VERSION) or number(new) == number(VERSION) and not again:
            print(f"Nocturne {VERSION} is the newest version.")
            return ROOT
        print(f"Getting Nocturne {new}...")
        urls = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
        name = f"nocturne-{new}.tar.gz"
        data = parts.download(urls[name], 50_000_000)
        sums = parts.download(urls["SHA256SUMS"], 10_000).decode()
        want = {line.split()[1]: line.split()[0] for line in sums.splitlines()}[name]
    except (OSError, LookupError, ValueError, TypeError, AttributeError) as e:  # no internet, or another page in its place
        raise NoAnswer(f"The newest version could not be fetched ({e.__class__.__name__}: {e}). Check the internet connection.")
    if hashlib.sha256(data).hexdigest() != want:
        raise NoAnswer("The newest version arrived damaged.")
    return unpack(data, new)


def unpack(data, new):
    (HOME / "versions").mkdir(parents=True, exist_ok=True)
    dest = HOME / "versions" / new
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        f = Path(tmp, "n.tar.gz")
        f.write_bytes(data)
        with tarfile.open(f) as t:
            for m in t.getmembers():
                p = Path(m.name)
                if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                    raise Problem("The download has unexpected contents.")
            t.extractall(tmp, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        there = Path(tmp, f"nocturne-{new}")
        if (there / "files.sum").exists() and damaged(there):  # older versions have no such list
            raise Problem("The download could not be unpacked correctly. Run the same command again.")
        for path in (there, *there.rglob("*")):  # before anything leads there
            parts.settle(path)
        if dest.exists():
            os.replace(dest, Path(tmp, "old"))
        os.replace(there, dest)
    link = HOME / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(dest)
    os.replace(link, HOME / "current")
    parts.settle(HOME)
    print(f"Nocturne {new} is on this computer.")
    return dest


def alone():
    """Holds until the program ends; two at once would get in each other's way."""
    HOME.mkdir(parents=True, exist_ok=True)
    f = open(HOME / "lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Problem("Nocturne is already busy in another window. Let it finish there first.")
    except OSError:  # a home folder on a server may not offer this
        pass
    return f


def main():
    a = sys.argv[1:]
    try:
        if a[:1] in (["start"], ["install"], ["restore"], ["check"], ["update"], ["add"], ["--unpack"]):
            if os.environ.get("SUDO_USER") and sys.platform.startswith("linux"):
                raise Problem("Please run this without sudo. It asks for your password when it needs it.")
            busy = alone()  # noqa: F841 - held until the program ends
        if a[:1] in (["start"], ["install"]):
            if "--offline" not in a and ROOT.parent.name == "versions":
                again = bool(damaged())
                try:
                    new = update(again)
                except NoAnswer as e:
                    print(f"{e}\nGoing on with Nocturne {VERSION}.")
                    new, again = ROOT, False
                if new != ROOT or again:
                    sys.stdout.flush()
                    os.execv(sys.executable, [sys.executable, str(new / "tools/nocturne.py"), *a, "--offline"])
            if a[0] == "start":
                start()
            else:
                permanent(a)
        elif a[:1] == ["restore"]:
            permanent(a)
        elif a[:1] == ["check"]:
            check(a)
        elif a == ["update"]:
            update(bool(damaged()))
        elif a == ["status"]:
            print(f"Nocturne {VERSION}\nPlayer: " + status(plugged()))
        elif a == ["setup"]:
            setup()
        elif a[:1] == ["add"]:
            import send
            send.main(a[1:])
        elif a[:1] == ["--unpack"]:  # used by install.sh and by tests
            unpack(Path(a[1]).read_bytes(), a[2])
        else:
            sys.exit(__doc__)
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {reason(e)}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. To go on, run the same command again.")


if __name__ == "__main__":
    main()
