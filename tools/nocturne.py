#!/usr/bin/env python3
"""Nocturne for AGPTEK A02-family music players.

  nocturne check               look at the player and at this computer, change nothing, and say whether Nocturne can be installed
  nocturne install [--offline] put the newest version on the player for good, or upgrade it
  nocturne restore             put the original system back
  nocturne add FILE...         put films, songs, photos and books on the player, whatever kind they are (nocturne add --help)
  nocturne lists               make the lists for Find music on a card with thousands of songs that is in this computer
  nocturne clean               delete what 'add' has converted and keeps on this computer for the next player
  nocturne update              only get the newest version
  nocturne status              show versions and whether a player is plugged in
  nocturne setup               prepare this computer: access to the player (asks for your computer password once) and programs

Installing needs a computer with Linux. Once Nocturne is on the player, any computer copies music and new versions onto it.
Installing first saves and checks a copy of the player's own system. That system also stays on the player: hold M
while switching on, or choose Settings, System, Other systems, Original system (before 1.0 it is in System
itself). If installing is interrupted, run it again.
The player only has to be plugged in and switched on. With a Nocturne older than 0.9 choose Settings, System, USB recovery on it.
"""
import hashlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

import parts
from usb import NOCTURNE, NORMAL, RECOVERY, RUNNING, Problem, Running, Usb, how_to_install, installer, plugged, reason, told, version

REPO = "MBrassey/nocturne"
NEWEST = os.environ.get("NOCTURNE_BASE", f"https://github.com/{REPO}/releases/latest/download")  # the files of the newest release, as in install.sh
ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path(os.environ.get("NOCTURNE_HOME", Path.home() / ".local/share/nocturne"))
RULES, RULE = Path("/etc/udev/rules.d"), "70-mp3-recovery.rules"
IMAGE = ((0x118000, "os/more.bin"), (0x112000, "os/side.bin"), (0x10A000, "os/art/boot.art"), (0x10F600, "os/art/wallpaper.art"),
         (0x120000, "os/a02os.bin"))  # start.s
ENTRY = 0x120001
FOR_ALL = "check", "install", "restore", "add", "lists", "clean", "update", "status", "setup"  # not only for developers
LINUX = """Nocturne is installed with a computer that has Linux. That is needed once. Nothing was done here.
After that any computer will do: it copies music onto the player as onto a USB stick, and new versions of Nocturne, too."""
PASSWORD = f"""Without your password that is not possible. Open a terminal, type this line, press Enter, and type your password when it asks:
  {NOCTURNE} setup
Then run the same command again. If you may not change this computer, ask somebody who may to type that line."""
ASKING = 300  # seconds that a window may ask for the password


def no_linux():
    """Why no player can be reached from this computer, or None"""
    if not fcntl:
        return LINUX
    try:
        inside = "microsoft" in platform.release().lower() and not plugged()
    except Problem:
        inside = True
    return f"This Linux runs inside Windows, and there it does not see the player.\n{LINUX}" if inside else None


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
                      not (ROOT / "os/Makefile").exists() else f"The build is not complete: {which}. Run 'make -C os all' first.\n"
                      "To use Nocturne as it is released you need no build. Then type this in the same folder:  sh install.sh")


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
        raise Problem("Nocturne did not keep running. Pull the cable out and hold Play for 30 seconds, then let go: that restarts the player.")
    print("Nocturne is running. You can unplug the player now.\n"
          "Switching the player off and on brings back the system that is installed on it.")


def installed():
    """The version that was installed, if a newer one runs that was copied onto the player. Only who may install something can see that."""
    u = Running()
    try:
        at, version, *_ = u.open(RUNNING) and told(u) or (0, "")
        return version if at else ""
    except Problem:
        return ""
    finally:
        u.close()


def status(mode):
    below = installed() if mode == RUNNING else ""
    return {RUNNING: f"plugged in, running Nocturne {version()}" + (f", an update that was copied onto it. Installed is {below}" if below else ""),
            NORMAL: "plugged in, with its original system",
            RECOVERY: "plugged in, in USB recovery",
            None: "not found (a Nocturne older than 0.9 is only visible after choosing Settings, System, USB recovery on it)"}[mode]


def file(a, option):
    """The one that follows this option, if it is there"""
    return a[a.index(option) + 1] if option in a[1:-1] else None


def permanent(a):
    complete()
    setup()
    import flash
    if not flash.run(HOME, a[0] == "restore", VERSION, file(a, "--package"), file(a, "--loader"), file(a, "--net"), "--startup" in a):
        sys.exit(1)  # it has said what is left


def check(a):
    setup()
    complete()
    import flash
    if flash.check(HOME, VERSION, file(a, "--package")):
        print(f"To install it, type:  {NOCTURNE} install")


def terminal():
    """Is there a terminal in which somebody can type? With curl ... | sh the input is the script, but what is said comes to the screen"""
    return any(f and f.isatty() for f in (sys.stdin, sys.stdout, sys.stderr))


def run_by(way, command):
    """Runs it with sudo or pkexec: (the exit code, the lines that it said). Without any line nobody has given the password"""
    p = subprocess.Popen([*way, "sh", "-c", f"echo; {command}"], stdin=None if way == ["sudo"] else subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=None if way == ["sudo"] else subprocess.DEVNULL, text=True, errors="replace")
    lines, told, nobody = [], parts.every(10, lambda: print("  still at it")), threading.Timer(ASKING, p.kill)
    try:
        if way == ["pkexec"]:
            nobody.start()
        for line in p.stdout:
            nobody.cancel()
            lines.append(line)
            told()
        return p.wait(), lines
    finally:
        nobody.cancel()


def as_administrator(command):
    """Runs it, and returns its last lines. If that takes a password, a window asks for it, or sudo in the terminal. Nothing waits where neither can be.
    None: nobody has given the password"""
    window, ways = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"), [["sudo", "-n"]]
    ways += [["pkexec"]] * bool(window or not terminal()) + [["sudo"]] * terminal()
    for way in [[]] if os.geteuid() == 0 else [way for way in ways if shutil.which(way[0])]:
        if window and way == ["pkexec"]:
            print("A window asks for it now.")
        code, lines = run_by(way, command)
        if lines:
            return "".join(lines[-5:]).strip()
        if way == ["pkexec"] and code in (126, -9):  # the window was closed, or nobody came
            break
    return None


def rights():
    """The command that lets this user talk to the player (Linux), or nothing if that is so already"""
    src, dst = ROOT / "tools" / RULE, RULES / RULE
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        return ""
    try:
        if dst.read_bytes() == src.read_bytes():
            return ""
    except OSError:
        pass
    return (f"mkdir -p {RULES} && install -m 644 -o root -g root {shlex.quote(str(src))} {dst} && udevadm control --reload && "
            "{ udevadm trigger --subsystem-match=usb --attr-match=idVendor=10d6; udevadm settle -t 10; true; }")


def allow(*need, more=()):
    """This user may talk to the player, and the computer gets these programs (names for usb.installer()), and more, which are not needed for everything. All that
    takes the password only once. Returns what was said at the end of it"""
    rule, (names, get), (others, get_others) = rights(), installer(*need), installer(*more)
    if not rule and not get and not get_others:
        return ""
    gets = ["access to the player"] * bool(rule) + [f"these programs: {f'{names} {others}'.strip()}"] * bool(names or others)
    print(f"This computer has to be prepared once. It gets {' and '.join(gets)}. That takes your computer password.")
    said = as_administrator("; ".join(filter(None, (rule, get_others, get))))
    if said is None and (rule or get):
        raise Problem(PASSWORD)
    if rights():
        raise Problem(f"This computer does not give access to the player.\n{said}".rstrip())
    if rule:
        time.sleep(2)  # the computer may still be looking at a player that is connected
    return said or ""


def missing():
    """What installing needs and this computer does not have"""
    need = parts.needed(HOME / "parts")
    try:
        Usb()
    except Problem:
        need.insert(0, "libusb")
    return need


def setup(everything=False):
    """Everything installing will need, so that it can be put right before a player is connected. everything: also what `nocturne add` needs for some files. That
    comes along, too, if the password is needed anyway"""
    HOME.mkdir(parents=True, exist_ok=True)
    room = 100 if parts.load(HOME / "parts") else 200  # MB: a system may have 67; the maker's update has 64, and twice 28 when it is unpacked
    if shutil.disk_usage(HOME).free < room * 1_000_000:
        raise Problem(f"This computer's disk is nearly full. Make {room} MB of room on it, then try again.")
    need, more = missing(), ["ffmpeg"] * (not shutil.which("ffmpeg"))
    said = allow(*need, more=more) if need or everything or rights() else ""
    need = need and missing()
    if need:
        raise Problem(f"{how_to_install(*need)}\n{said}".rstrip())
    print("This computer is ready.")
    if everything and not shutil.which("ffmpeg"):
        print(f"Only ffmpeg is not there. '{NOCTURNE} add' needs it for covers, photos, films and some songs.")


# ---------- updates ----------

class NoAnswer(Problem):
    pass


def number(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def update(again=False, have=VERSION):
    """Returns the folder of the newest version. again: also if it is the one that is here already, as its files are damaged"""
    try:
        sums = parts.download(f"{NEWEST}/SHA256SUMS", 10_000).decode()
        found = re.search(r"^([0-9a-f]{64})  (nocturne-([0-9]+(?:[.][0-9]+)+)[.]tar[.]gz)$", sums, re.M)
        if not found:
            raise ValueError("there is something else in its place")
        want, name, new = found.groups()
        if number(new) < number(have) or number(new) == number(have) and not again:
            print(f"Nocturne {have} is the newest version.")
            return ROOT
        if not damaged(HOME / "versions" / new):
            return use(HOME / "versions" / new)
        print(f"Getting Nocturne {new}...", flush=True)
        data = parts.download(f"{NEWEST}/{name}", 50_000_000)
    except (OSError, ValueError) as e:  # no internet, or another page in its place
        raise NoAnswer(f"The newest version could not be fetched ({e}). Check the internet connection.")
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
    print(f"Nocturne {new} is on this computer.")
    return use(dest)


def use(version):
    """What is in this folder is the version that the command runs from now on."""
    link = HOME / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(version)
    os.replace(link, HOME / "current")
    parts.settle(HOME)
    return version


def leave_command():
    """From now on "nocturne" can be typed. install.sh makes the same file"""
    there = Path.home() / ".local/bin/nocturne"
    there.parent.mkdir(parents=True, exist_ok=True)
    new, home = there.with_suffix(".new"), str(HOME).replace("'", "'\\''")
    new.write_text(f"""#!/bin/sh
NOCTURNE_HOME='{home}'; export NOCTURNE_HOME
exec python3 "$NOCTURNE_HOME/current/tools/nocturne.py" "$@"
""")
    new.chmod(0o755)
    os.replace(new, there)


def never_built():
    """Is this the source code as it comes from GitHub, and nobody has begun to build it?"""
    return (ROOT / "os/Makefile").exists() and not any((ROOT / "os" / name).exists() for name in ("build", "parts", "files.sum", "a02os.bin"))


def with_the_newest(a):
    """Who has only the source code and wants to use Nocturne gets its newest release, and that does what was asked for."""
    print("This folder has only the source code of Nocturne. Going on with its newest release.", flush=True)
    try:
        new = update(have="0")
    except NoAnswer as e:
        new = (HOME / "current").resolve()
        if damaged(new):
            raise Problem(f"{e}\nThen run the same command again.")
        print(f"{e}\nGoing on with the one that is on this computer.", flush=True)
    leave_command()
    os.execv(sys.executable, [sys.executable, str(new / "tools/nocturne.py"), *a, *["--offline"] * (a[0] == "install")])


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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)  # also what another program reads comes when it is said, and not all at the end
    try:
        if sys.version_info < (3, 8):
            raise Problem("Python 3.8 or newer is needed.")
        why = no_linux() if a and a[0] not in ("add", "lists", "clean", "status") or not fcntl else None
        if why:
            raise Problem(why)
        source = a[:1] and a[0] in FOR_ALL and "--offline" not in a and never_built()
        if source or a[:1] in (["start"], ["install"], ["restore"], ["check"], ["update"], ["add"], ["lists"], ["clean"], ["--unpack"]):
            if (os.environ.get("SUDO_USER") or os.environ.get("PKEXEC_UID")) and sys.platform.startswith("linux"):
                raise Problem("Please run this without sudo. It asks for your password when it needs it.")
            busy = alone()  # noqa: F841 - held until the program ends
        if source:
            with_the_newest(a)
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
            if update(bool(damaged())) != ROOT:
                print(f"To put it on the player, type:  {NOCTURNE} install")
        elif a == ["status"]:
            print(f"Nocturne {VERSION}\nPlayer: " + status(plugged()))
        elif a == ["setup"]:
            setup(True)
            print(f"Done. Now plug in the player, switch it on, and type:  {NOCTURNE} install")
        elif a[:1] in (["add"], ["lists"], ["clean"]):
            import send
            send.main(a[1:], {"add": send.add, "lists": send.make_lists, "clean": send.clean}[a[0]], allow)
        elif a[:1] == ["--unpack"]:  # used by install.sh and by tests
            unpack(Path(a[1]).read_bytes(), a[2])
        elif a in (["help"], ["--help"], ["-h"]):
            print(__doc__)
        else:
            sys.exit(__doc__)
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {reason(e)}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. To go on, run the same command again.")


if __name__ == "__main__":
    main()
