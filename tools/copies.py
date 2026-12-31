"""What this computer keeps of the players: the system that each one came with, its startup picture, and a note about every
player that is not finished.

  original-<12 digits>.lfi    a complete original system. The digits are the beginning of the file's SHA-256
  startup-original.pic        the startup picture that these players usually come with
  startup-<8>-<12>.pic        another one. First the beginning of the SHA-256 of the system that its player came with ("usual" if
                              that was the usual one), then that of the picture
  boot-<12 digits>.bin        the program that starts a player, without anything of Nocturne's but the picture. Nothing here uses it:
                              it is for a repair by hand, should both copies on the player ever be lost
  job-<number>.json           a player that is not finished"""
import hashlib
import json
import os
import re
from pathlib import Path

import bootlogo
import parts
from usb import Problem

SEC = 512


def digits(b):
    return hashlib.sha256(b).hexdigest()


def intact(path):
    """The contents of a file that has the beginning of its SHA-256 at the end of its name, or None if they are not right."""
    try:
        b = path.read_bytes()
    except OSError:
        return None
    name = path.stem.rpartition("-")[2]
    return b if len(name) == 12 and digits(b).startswith(name) else None


class Copies:
    def __init__(self, place):
        self.place = place

    # ---- original systems
    def saved(self, came=""):
        """Files that should hold it. `came`: the beginning of the SHA-256"""
        return sorted(self.place.glob(f"original-{came[:12]}*.lfi"))

    def system(self, came="", start=b""):
        """The original system whose SHA-256 begins with the digits `came`, or the one that begins with the bytes `start`. None if it
        is not on this computer."""
        for path in self.saved(came):
            with open(path, "rb") as f:
                same = f.read(len(start)) == start
            b = intact(path) if same else None
            if b:
                return b
        return None

    def path(self, system):
        return self.place / f"original-{digits(system)[:12]}.lfi"

    def has(self, system):
        return intact(self.path(system)) == system

    def keep(self, system):
        """Saves an original system. Returns where, after the file has been read again and compared."""
        path = self.path(system)
        if not self.has(system):
            parts.save(path, system)
        self.check(path, system)
        return path

    @staticmethod
    def check(path, system):
        try:
            same = path.read_bytes() == system
        except OSError:
            same = False
        if not same:
            raise Problem("The saved copy of the original system could not be checked.")

    # ---- startup pictures
    def keep_picture(self, pic, came):
        """The one that a player came with. `came`: the SHA-256 of its system, None for the usual one"""
        name = "original" if digits(pic) == bootlogo.MAKERS else f"{came[:8] if came else 'usual'}-{digits(pic)[:12]}"
        path = self.place / f"startup-{name}.pic"
        try:
            if path.read_bytes() == pic:
                return
        except OSError:
            pass
        parts.save(path, pic)
        if path.read_bytes() != pic:
            raise Problem("The saved copy of the startup picture could not be checked.")

    def picture(self, came):
        """The startup picture that a player came with, or None if it is not on this computer."""
        others = sorted(self.place.glob(f"startup-{came[:8] if came else 'usual'}-*.pic"), key=lambda f: f.stat().st_mtime)
        found = [b for b in map(intact, others) if b and len(b) == bootlogo.PICTURE][:1]
        try:
            usual = [(self.place / "startup-original.pic").read_bytes()]
        except OSError:
            usual = []
        usual = [b for b in usual if digits(b) == bootlogo.MAKERS]
        return next(iter(found + usual if came else usual + found), None)

    def keep_program(self, d):
        """The boot program of a player, as bootlogo.Boot reads it. It is the same file whatever picture it has at the moment."""
        d = bootlogo.goal(bootlogo.makers(d), bootlogo.picture())
        path = self.place / f"boot-{digits(d)[:12]}.bin"
        if intact(path) != d:
            parts.save(path, d)
        if intact(path) != d:
            raise Problem("The saved copy of the program that starts the player could not be checked.")

    # ---- players that are not finished
    def notes(self):
        """(file, the player's first sector, everything that note() was told), the latest first"""
        out = []
        for path in sorted(self.place.glob("job*.json"), key=lambda f: f.stat().st_mtime_ns, reverse=True):
            try:
                note = json.loads(path.read_text())
                head, came = bytes.fromhex(note["head"]), note.get("came")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
            if len(head) == SEC and (came is None or re.fullmatch("[0-9a-f]{8,64}", str(came))):
                out.append((path, head, note))
        return out

    def note(self, head, path=None, **more):
        """From now on this player is not finished. Returns the file; whoever finishes the player removes it. head: its first sector.
        more: size (bytes of its system), came (the SHA-256 of the one it came with, None for the usual one), boot (whether its boot
        program is the known one) and what is being installed. Older notes have only the last, as `for`: they are about the usual system"""
        if not path:
            taken = {f.name for f in self.place.glob("job*.json")}
            path = self.place / next(n for n in (f"job-{i}.json" for i in range(1, len(taken) + 2)) if n not in taken)
        parts.save(path, json.dumps({"head": head.hex(), **more}).encode())
        return path


def documents():
    """The folder in which people look for their own files."""
    home, named = Path.home(), None
    try:
        text = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config", "user-dirs.dirs").read_text("utf-8")
        named = re.search(r'^\s*XDG_DOCUMENTS_DIR="(?:\$HOME/)?([^"]+)"', text, re.M)
    except (OSError, ValueError):
        pass
    for folder in ([home / named[1]] if named else []) + [home / "Documents"]:
        if folder.is_dir():
            return folder
    return home
