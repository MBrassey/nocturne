#!/usr/bin/env python3
"""Nocturne for AGPTEK A02-family music players.

  nocturne install [--offline] put the newest version on the player for good, or upgrade it
  nocturne restore             put the original system back
  nocturne start [--offline]   only try it: runs from the player's memory until it is switched off
  nocturne update              only get the newest version
  nocturne status              show versions and whether a player is plugged in
  nocturne setup               prepare this computer: access to the player (Linux, asks for the password once) and programs

Installing first saves and checks a copy of the player's own system. That system also stays on the player: hold M
while switching on, or choose Settings, Original system. If installing is interrupted, run it again.
A player with Nocturne on it is not visible to the computer until you choose Settings, USB recovery on it.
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
from usb import RECOVERY, Problem, Usb, how_to_install, plugged, reason

REPO = "MBrassey/nocturne"
ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path(os.environ.get("NOCTURNE_HOME", Path.home() / ".local/share/nocturne"))
RULES, RULE = Path("/etc/udev/rules.d"), "70-mp3-recovery.rules"
IMAGE = ((0x10A000, "os/art/boot.art"), (0x10F600, "os/art/wallpaper.art"), (0x120000, "os/a02os.bin"))
ENTRY = 0x120001


def start():
    import flash
    allow()
    files = [(addr, (ROOT / f).read_bytes()) for addr, f in IMAGE]
    u = Usb()
    try:
        flash.connect()
        if not u.open(RECOVERY):
            raise Problem("The player is not connected any more.")
        if u.chip() != 0x3051:
            raise Problem("This player has a different chip, so Nocturne will not run on it.")
        print(f"Starting Nocturne {VERSION}...")
        for addr, data in files:
            u.write(addr, data)
        u.jump(ENTRY)
    except (Problem, KeyboardInterrupt, OSError) as e:
        raise Problem(f"{reason(e)}\n{flash.UNCHANGED}")
    finally:
        u.close()
    time.sleep(8)  # a system that failed to start is restarted by the player's watchdog within 7 s
    if plugged() == "normal":
        raise Problem("Nocturne did not keep running; the player went back to its original system.")
    print("Nocturne is running. You can unplug the player now.\n"
          "Switching the player off and on brings back the system that is installed on it.")


def permanent(a):
    import flash
    options = {a[i]: a[i + 1] for i in range(1, len(a) - 1) if a[i] in ("--package", "--loader")}
    allow()
    flash.run(HOME, a[0] == "restore", VERSION, options.get("--package"), options.get("--loader"))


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


def update():
    """Returns the folder of the newest version."""
    try:
        rel = json.loads(parts.download(f"https://api.github.com/repos/{REPO}/releases/latest", 1_000_000))
        new = rel["tag_name"].lstrip("v")
        if number(new) <= number(VERSION):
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
        if dest.exists():
            os.replace(dest, Path(tmp, "old"))
        os.replace(Path(tmp, f"nocturne-{new}"), dest)
    link = HOME / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(dest)
    os.replace(link, HOME / "current")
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
        if a[:1] in (["start"], ["install"], ["restore"], ["update"], ["--unpack"]):
            if os.environ.get("SUDO_USER") and sys.platform.startswith("linux"):
                raise Problem("Please run this without sudo. It asks for your password when it needs it.")
            busy = alone()  # noqa: F841 - held until the program ends
        if a[:1] in (["start"], ["install"]):
            if "--offline" not in a and ROOT.parent.name == "versions":
                try:
                    new = update()
                except NoAnswer as e:
                    print(f"{e}\nGoing on with Nocturne {VERSION}.")
                    new = ROOT
                if new != ROOT:
                    sys.stdout.flush()
                    os.execv(sys.executable, [sys.executable, str(new / "tools/nocturne.py"), *a, "--offline"])
            if a[0] == "start":
                start()
            else:
                permanent(a)
        elif a[:1] == ["restore"]:
            permanent(a)
        elif a == ["update"]:
            update()
        elif a == ["status"]:
            print(f"Nocturne {VERSION}\nPlayer: " + {"normal": "plugged in", "recovery": "plugged in, in USB recovery (dark screen) or trying Nocturne",
                                                     None: "not found (Nocturne on the player is only visible after choosing Settings, USB recovery on it)"}[plugged()])
        elif a == ["setup"]:
            setup()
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
