"""Where files can go: the player's own storage or its card, as this computer has them now, or a folder. What has to be mounted for that is
mounted, and unmounted afterwards, whatever happens in between."""
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import usb
from storage import Storage, plain
from usb import Problem

SYS, MOUNTS = Path("/sys"), Path("/proc/mounts")
LABEL = "AGP-A02T"  # the name of the player's own drive, unless somebody has given it another one
FAT = "vfat", "exfat", "msdos", "fuseblk", "texfat", ""  # what the storages of a player have; "" where the system does not tell
# Bytes in a second, about, with reading them back: over the cable of a player with its original system or into its own storage, onto the card in one with
# Nocturne, and onto a card or a disk in this computer
SLOW, CABLE, FAST = 2.4e6, 9e6, 8e6
SIGNS = "a02os.cfg", "a02os.vid", "a02os.pic", "a02os.stp", "a02os.clk", "a02books"  # what a Nocturne leaves on its card
OURS = "music", "videos", "photos", "books"
WAIT = 15  # seconds until this computer has found a drive

WRITES = 1, 0  # from this version on Nocturne can write into the player's own storage
NOWHERE = """There is no player at this computer. Connect it and switch it on, then run the same command again.
Or name the folder where the player or its card appears, for example
  nocturne add film.mp4 --to /media/anna/AGP-A02T"""


def tell(*command):
    """Runs a program of the system. Returns whether it went well, and the last thing it said"""
    try:
        r = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return not r.returncode, (r.stdout.strip().splitlines() or [""])[-1]


@contextmanager
def undisturbed():
    """Ctrl+C does nothing as long as the block lasts, also not to the programs that are run in it. One from right before that waits for its end (stop() in send.py)"""
    names = [n for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]
    timer = getattr(signal, "setitimer", lambda *_: (0, 0))  # not on Windows
    waits, _ = timer(getattr(signal, "ITIMER_REAL", 0), 0)
    before = [signal.signal(getattr(signal, n), signal.SIG_IGN) for n in names]
    try:
        yield
    finally:
        for n, what in zip(names, before):
            signal.signal(getattr(signal, n), what)
        if waits:
            timer(signal.ITIMER_REAL, waits)


# ---------- what this computer has ----------

def mounts():
    """{device: (where it is mounted, kind of file system, can it be written)}"""
    if sys.platform == "darwin":
        return {str(p): (p, "", os.access(p, os.W_OK)) for p in Path("/Volumes").iterdir() if p.is_dir() and not p.is_symlink()}
    found = {}
    if MOUNTS.exists():  # not on Windows
        for line in MOUNTS.read_text("utf-8", "surrogateescape").splitlines():
            device, at, kind, options = line.split()[:4]
            at = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), at)  # \040 is a space
            found.setdefault(device, (Path(at), kind, "rw" in options.split(",")))
    return found


def inside(device):
    """What to mount of a drive: its first partition, or if there is none, all of it"""
    b = SYS / "class/block" / Path(device).name
    return str(Path(device).parent / sorted([p.parent.name for p in b.glob("*/partition")] or [b.name])[0])


def originals():
    """The drives that a player shows with its original system: {"storage" or "card": device}. None if there is no such player, {} as long as this
    computer is still looking at them."""
    if not sys.platform.startswith("linux"):
        return {"storage": device for device, (at, _, _) in mounts().items() if plain(at.name) == plain(LABEL)} or None
    seen = None
    for d in (SYS / "bus/usb/devices").glob("*-*"):
        try:
            if (d / "idVendor").read_text().strip() != f"{usb.VENDOR:04x}" or (d / "idProduct").read_text().strip() != f"{usb.PRODUCTS[usb.NORMAL]:04x}" \
                    or int((d / "bcdDevice").read_text(), 16) >= 0x900:
                continue  # something else, or a Nocturne that runs: usb.drives()
            seen = seen or {}
            for b in d.glob("*/host*/target*/*/block/*"):
                if int((b / "size").read_text()):  # the place for a card has none without one
                    seen["card" if int(b.parent.parent.name.rsplit(":", 1)[1]) else "storage"] = f"/dev/{b.name}"
        except (OSError, ValueError):  # it has just gone
            pass
    return seen


def cards():
    """Memory cards in this computer that have been in a player with Nocturne: [device]"""
    found = []
    for device, (at, kind, _) in mounts().items():
        try:
            if kind in FAT and at != Path("/") and any(plain(n) in SIGNS for n in os.listdir(at)):
                found.append(device)
        except OSError:
            pass
    return found


# ---------- mounting ----------

@contextmanager
def mounted(device, name):
    """Where the drive is, as long as the block lasts, and a list that says afterwards whether this computer has let go of it."""
    drive, said = device, ""
    for rest in (.5, .5, 1, 2, 0):
        device = inside(drive)  # once more each time: a drive is there up to a second before its partitions are
        at = mounts().get(device)
        if not at:
            _, said = tell("udisksctl", "mount", "--no-user-interaction", "-b", device)
            at = mounts().get(device)  # it may also be there because the file window was faster
        if at:
            break
        time.sleep(rest)
    if not at:
        said = said if shutil.which("udisksctl") else "it has no program udisksctl"
        raise Problem(f"This computer does not open {name}{f' ({said})' if said else ''}. Open it in the file window, then run the same command again.")
    free = []
    try:
        if not at[2]:
            raise Problem(f"This computer can only read {name}, not write to it. If it is a card with a small switch, move that. Otherwise unplug it, plug it in again, "
                          "and run the same command.")
        yield at[0], free
    finally:
        with undisturbed():
            for _ in range(20):  # a file window may be looking at it just now
                if device not in mounts():
                    break
                fine, _ = tell(*(["diskutil", "unmount"] if sys.platform == "darwin" else ["udisksctl", "unmount", "--no-user-interaction", "-b"]), device)
                if not fine:
                    time.sleep(.5)
            free.append(device not in mounts())


# ---------- where to ----------

class Nobody(Problem):
    """There is no player here, or no card of one."""

    def __init__(self, text, *steps):
        super().__init__(text)
        self.steps = steps  # what the person can do while it is waited for


class Place:
    """A storage, and what is said about it: what it is called, and what to do with it afterwards"""

    def __init__(self, root, name, speed, on="on", top=None, after="", card=False):
        self.storage, self.name, self.speed, self.on, self.top, self.after = Storage(root, name), name, speed, f"{on} {name}", top, after
        self.card = card  # it is one of a player, and in this computer
        self.held = False  # is it still in use at the end?


@contextmanager
def on_drive(device, name, speed, after):
    place, free = None, []
    try:
        with mounted(device, name) as (root, free):
            place = Place(root, name, speed, card=speed == FAST)
            yield place
    finally:  # after Ctrl+C this is worth knowing, too
        if place:
            place.held = not free[0]
            place.after = "Another program still uses the drive. Eject it in the file window before you unplug it." if place.held else after


@contextmanager
def player(which=None, wait=None):
    """The player at this computer, or a card of one, as Places: its own storage first, then its card. which: "storage" or "card", if only
    that is meant. wait(e): is called with a Nobody again and again as long as there is none; without it that is a Problem. When the block is left,
    everything is on them and this computer has let go of them."""
    with ExitStack() as stack:
        while True:
            try:
                drives = those_here(which, stack)
                break
            except Nobody as e:
                if not wait:
                    raise
                wait(e)
        spots, problem = [], None
        for drive in drives:
            try:
                spots.append(stack.enter_context(on_drive(*drive)))
            except Problem as e:  # perhaps the other one can be used
                problem = problem or e
        if not spots:
            raise problem
        yield spots


def takes_nothing(card):
    """Why files cannot go into the own storage of the player that runs Nocturne, and everything that helps. card: there is one in the player"""
    version = usb.version()
    never = tuple(int(n) for n in version.split(".")[:2] if n.isdigit()) < WRITES
    why = f"Nocturne {version} does not write into the player's own storage yet" if never else "The player's own storage takes no files at the moment"
    original = "Settings, System, Original system" if never else "Settings, System, Other systems, Original system"
    ways = ["Leave out --player: then everything goes onto the memory card in the player." if card else
            "Put a memory card (microSD) into the player, and run the same command again: everything goes onto the card.",
            f"Or use the original system, which is still on the player and takes files into its own storage. Choose {original} there, and if it asks what the "
            "cable is for, Charge & transfer. Then run the same command again. Afterwards switch the player off and on: Nocturne is back, and has everything."]
    ways += [] if never else ["Or switch the player off and on, and run the same command again: it puts its storage in order when it starts."]
    return Problem("\n  - ".join([why + ("" if card else ", and there is no memory card in it") + ". This helps:", *ways]))


def those_here(which, stack):
    """What on_drive() needs for each of the drives. What has to stay open for them goes onto the stack."""
    there, end = originals(), time.time() + WAIT
    while there is not None and not there and time.time() < end:
        time.sleep(.3)
        there = originals()
    names = {"storage": ("the player", "it"), "card": ("the card in the player", "the player")}
    if there is not None:
        found = [(there[kind], name, SLOW, f"You can unplug {unplug}. To get back to Nocturne, switch it off and on.") for kind, (name, unplug) in names.items() if kind in there and which in (None, kind)]
        if found or which != "card":
            if not found:
                raise Problem("This computer does not find the player's drives. Unplug the player, plug it in again, and run the same command.")
            return found
    here, state, why = cards() if which != "storage" else [], None, Nobody(NOWHERE, "Connect it to this computer with its cable.", "Switch it on.")
    try:
        state = usb.plugged() if there is None else None
    except Problem as e:  # nothing to ask with. A card may be here all the same
        why = e
    if state == usb.RECOVERY:
        raise Problem("The player is in USB recovery. Start Nocturne on it, then run the same command again.")
    if state == usb.RUNNING and not (which and here):
        if not sys.platform.startswith("linux"):
            raise Problem('Choose "Copy files" on the player. When its drive appears on this computer, run the same command again with --to and the folder of the drive.')
        has = {d.name: d for d in stack.enter_context(usb.drives())}
        found = [(has[kind].device, name, CABLE if kind == "card" else SLOW, "You can unplug the player.") for kind, (name, _) in names.items()
                 if kind in has and has[kind].writable and which in (None, kind)]
        if not found:
            raise Problem("There is no memory card in the player, or it is locked.") if which == "card" else takes_nothing("card" in has and has["card"].writable)
        return found
    if not here:
        raise why if which != "card" else Nobody("There is no memory card of a player in this computer. Name its folder instead, for example\n  nocturne add film.mp4 --to /media/anna/CARD",
                                                 "Put the card into this computer, or into the player.", "If it is in the player, connect that with its cable, and switch it on.")
    return [only(here, "Say which one is meant with --to and its folder.")]


def only(here, how):
    """What on_drive() needs for the card in this computer. how: what to do if there are several of them"""
    if len(here) > 1:
        raise Problem("There are several cards of a player: " + ", ".join(str(mounts()[d][0]) for d in here) + f". {how}")
    return here[0], f"the card {mounts()[here[0]][0].name}", FAST, "You can take it out and put it into the player."


@contextmanager
def card():
    """A card of a player that is in this computer, as the only Place"""
    here = cards()
    if not here:
        raise Problem("There is no memory card of a player in this computer. Put it in, or name its folder, for example\n  nocturne lists /media/anna/CARD")
    with on_drive(*only(here, "Name the folder of the one that is meant.")) as place:
        yield [place]


@contextmanager
def folder(name):
    """A folder that stands for the player, as the only Place. Who names its folder Videos, or one inside it, means just that one: then `top` is its
    path in the player."""
    path = Path(name)
    if not path.is_dir():
        raise Problem(f"There is no folder {path}.")
    top = path = path.resolve()
    if not os.access(path, os.W_OK):
        raise Problem(f"This computer does not let you write into {path}.")
    while plain(top.name) not in OURS and not os.path.ismount(top):
        top = top.parent
    within = not os.path.ismount(top)  # a drive may have any name
    root = top.parent if within else path
    drive = any(kind in FAT[:-1] and at != Path("/") and (at == root or at in root.parents) for at, kind, _ in mounts().values())
    yield [Place(root, str(root), FAST, "in", path.relative_to(root) if within else None, "Eject the drive before you unplug it." if drive else "",
                 drive or any(plain(n) in SIGNS for n in os.listdir(root)))]
