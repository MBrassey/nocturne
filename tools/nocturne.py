#!/usr/bin/env python3
"""Nocturne for AGPTEK A02-family music players.

  nocturne install [--offline] put the newest version on the player for good, or upgrade it
  nocturne restore             put the original system back
  nocturne start [--offline]   only try it: runs from the player's memory until it is switched off
  nocturne update              only get the newest version
  nocturne status              show versions and whether a player is plugged in
  nocturne setup               allow this user to talk to the player (Linux, once, asks for the password)

Installing first saves and checks a copy of the player's own system. That system also stays on the player: hold M
while switching on, or choose Original system in the Power menu. If installing is interrupted, run it again.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

from usb import NORMAL, RECOVERY, Problem, Usb, eject, plugged, wait_for

REPO = "MBrassey/nocturne"
ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path(os.environ.get("NOCTURNE_HOME", Path.home() / ".local/share/nocturne"))
RULE = "70-mp3-recovery.rules"
IMAGE = ((0x10A000, "os/art/boot.art"), (0x10F600, "os/art/wallpaper.art"), (0x120000, "os/a02os.bin"))
ENTRY = 0x120001


def start():
    files = [(addr, (ROOT / f).read_bytes()) for addr, f in IMAGE]
    mode, end = plugged(), time.time() + 15
    if not mode:
        print("Waiting for the player...")
    while not mode and time.time() < end:
        time.sleep(0.5)
        mode = plugged()
    if not mode:
        raise Problem("No player found. Plug it in with a USB data cable and switch it on.")
    if sys.platform.startswith("linux") and not Path("/etc/udev/rules.d", RULE).exists():
        setup()
    if mode == "normal":
        print("Preparing the player...")
        eject()
        u = Usb()
        if not u.open(NORMAL):
            raise Problem("The player could not be opened. Eject its drive, then try again.")
        try:
            u.enter_recovery()
        finally:
            u.close()
        if not wait_for("recovery", 15):
            raise Problem("The player did not switch over. Unplug it, plug it in and try again.")
        time.sleep(0.7)
    u = Usb()
    if not u.open(RECOVERY):
        raise Problem("The player could not be opened. Run 'nocturne setup' once, then plug it in again.")
    try:
        if u.chip() != 0x3051:
            raise Problem("This player has a different chip, so Nocturne will not run on it. Nothing was changed.")
        print(f"Starting Nocturne {VERSION}...")
        for addr, data in files:
            u.write(addr, data)
        u.jump(ENTRY)
    finally:
        u.close()
    time.sleep(8)  # a system that failed to start is restarted by the player's watchdog within 7 s
    if plugged() == "normal":
        raise Problem("Nocturne did not keep running; the player went back to its original system.")
    print("Nocturne is running. You can unplug the player now.\n"
          "Switching the player off and on brings back the original system.")


def permanent(a):
    import flash
    options = {a[i]: a[i + 1] for i in range(1, len(a) - 1) if a[i] in ("--package", "--loader")}
    if sys.platform.startswith("linux") and not Path("/etc/udev/rules.d", RULE).exists():
        setup()
    flash.run(HOME, a[0] == "restore", VERSION, options.get("--package"), options.get("--loader"))


def setup():
    src = ROOT / "tools" / RULE
    if not sys.platform.startswith("linux") or Path("/etc/udev/rules.d", RULE).exists():
        print("Nothing to set up.")
        return
    print("Allowing access to the player (asks for your password once)...")
    cmd = f"install -m 644 -o root -g root '{src}' /etc/udev/rules.d/{RULE} && udevadm control --reload"
    asker = ["pkexec"] if shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) else ["sudo"]
    if subprocess.run(asker + ["sh", "-c", cmd]).returncode:
        raise Problem("Access was not set up.")


# ---------- updates ----------

def fetch(url, limit=50_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "nocturne-updater"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise Problem("The download is larger than expected.")
    return data


def number(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def update():
    """Returns the folder of the newest version."""
    rel = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 1_000_000))
    new = rel["tag_name"].lstrip("v")
    if number(new) <= number(VERSION):
        print(f"Nocturne {VERSION} is the newest version.")
        return ROOT
    print(f"Getting Nocturne {new}...")
    urls = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    name = f"nocturne-{new}.tar.gz"
    data = fetch(urls[name])
    want = {line.split()[1]: line.split()[0] for line in fetch(urls["SHA256SUMS"], 10_000).decode().splitlines()}
    if hashlib.sha256(data).hexdigest() != want.get(name):
        raise Problem("The download is damaged. Try again later.")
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
            t.extractall(tmp)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(Path(tmp, f"nocturne-{new}"), dest)
    link = HOME / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(dest)
    os.replace(link, HOME / "current")
    print(f"Nocturne {new} is installed.")
    return dest


def main():
    a = sys.argv[1:]
    try:
        if a[:1] in (["start"], ["install"]):
            if "--offline" not in a and ROOT.parent.name == "versions":
                try:
                    new = update()
                except (OSError, KeyError, ValueError) as e:
                    print(f"No update check this time ({e.__class__.__name__}); using {VERSION}.")
                    new = ROOT
                if new != ROOT:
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
            print(f"Nocturne {VERSION}\nPlayer: " + {"normal": "plugged in", "recovery": "plugged in, Nocturne running or in recovery mode",
                                                     None: "not found"}[plugged()])
        elif a == ["setup"]:
            setup()
        elif a[:1] == ["--unpack"]:  # used by install.sh and by tests
            unpack(Path(a[1]).read_bytes(), a[2])
        else:
            sys.exit(__doc__)
    except Problem as e:
        sys.exit(f"Problem: {e}")
    except OSError as e:
        sys.exit(f"Problem: could not reach the internet or a file ({e}).")


if __name__ == "__main__":
    main()
