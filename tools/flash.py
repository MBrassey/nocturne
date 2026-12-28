"""Permanent installation: writes the firmware area of the player over USB recovery.

Order of work: read everything and recognise it, save a checked copy, write, read everything back, and only when all
of it is identical tell the player to finish. The player's boot records are never written. The finishing step
must not be sent after a bad write: the maker's driver then erases the boot records.
While writing, the player has no valid system. If that is interrupted it stays in USB recovery, and
running the same command again completes it."""
import hashlib
import json
import struct
import time
from pathlib import Path

import image
import parts
from usb import NORMAL, RECOVERY, Problem, Usb, eject, plugged, wait_for

SEC, STEP = 512, 32
LOADER, CODE, CHIP_AT = 0x118000, 0x11E000, 0x125400
MARK, STAY = 0x130000, struct.pack("<I", 0xADF0ADF0)  # after a restart: back to recovery mode
OWN = ((0x28, 0x38), (0x4F, 0x80))  # header fields that belong to the single player
READ, WRITE, FINISH = 0x80, 0xC0, 0xFF
TRIES = 3


class Session(Usb):
    """The player in recovery mode with the maker's storage driver running."""
    timeout = 60000

    def __init__(self, kit, driver):
        super().__init__()
        if not self.open(RECOVERY):
            raise Problem("The player could not be opened. Run 'nocturne setup' once, then plug it in again.")
        try:
            if self.chip() != 0x3051:
                raise Problem("This player has a different chip. Nothing was changed.")
            self.write(LOADER, kit["loader.bin"])
            self.jump(LOADER)
            time.sleep(0.1)
            self.write(CODE, kit["scan.bin"])
            r = self.call(CODE)
            if len(r) < 0x1C or r[:2] != b"HW" or r[16:24] != parts.CHIP or struct.unpack_from("<I", r, 0x18)[0] != CHIP_AT:
                raise Problem("This player has different storage inside, so it cannot be installed there. Nothing was changed.")
            self.write(CODE, kit[driver])
            self.write(CHIP_AT, kit["chip.bin"])
            r = self.call(CODE + 0x200)
            if len(r) < 26 or r[6:12] != b"NAFWSC" or r[24:26] != bytes(2):
                raise Problem("The player's storage did not start. Switch the player off and on, then try again.")
        except BaseException:
            self.close()
            raise

    def ask(self, cmd, count, addr, **data):
        got = self.command(struct.pack("<BIII3x", 0xCD, cmd, count, addr), **data)
        if len(got) != data.get("size", 0):
            raise Problem("The player's answer was cut short.")
        return got

    def call(self, addr):
        self.ask(0x21, 0, addr)
        n = struct.unpack("<I", self.ask(0x22, 4, 0, size=4))[0]
        if not 0 < n <= 4096:
            raise Problem("The player's answer makes no sense.")
        return self.ask(0x23, n, 0, size=n)

    def read_all(self, size, what):
        out = bytearray()
        for i in range(0, size // SEC, STEP):
            n = min(STEP, size // SEC - i)
            out += self.ask(0x10, n, READ << 24 | i, size=n * SEC)
            progress(what, i * SEC / size)
        progress(what, 1)
        return bytes(out)

    def write_all(self, data, what):
        for i in range(0, len(data) // SEC, STEP):
            part = data[i * SEC:(i + STEP) * SEC]
            self.ask(0x10, len(part) // SEC, WRITE << 24 | i, out=part)
            progress(what, i * SEC / len(data))
        progress(what, 1)

    def finish(self):
        self.ask(0x10, 1, FINISH << 24, out=bytes(510) + b"\xaa\xbb")

    def restart(self, stay=False):
        """The loader ends and the player's watchdog restarts it. False if it did not go away by itself."""
        end_loader(self, stay)
        self.close()
        return gone(15)


def end_loader(u, stay):
    try:
        if stay:
            u.write(MARK, STAY)
        u.command(b"\xb0" + bytes(15))
    except Problem:
        pass


def progress(what, f):
    if progress.shown != (what, int(f * 100)):
        progress.shown = what, int(f * 100)
        print(f"\r{what} {int(f * 100)}%", end="\n" if f == 1 else "", flush=True)


progress.shown = None


def gone(secs):
    end = time.time() + secs
    while time.time() < end:
        if not plugged():
            return True
        time.sleep(0.05)
    return False


def connect(hint=0):
    """Returns with the player waiting in its recovery mode."""
    begin = time.time()
    while time.time() < begin + 300:
        mode = plugged()
        if not mode and hint is not None and time.time() >= begin + hint:
            print("Waiting for the player: connect the cable and switch it on.\n"
                  "If Nocturne is already installed: Power menu, USB recovery (or hold Play 6 seconds while switching on).")
            hint = None
        if mode == "normal":
            time.sleep(3)
            eject()
            u = Usb()
            if u.open(NORMAL):
                try:
                    u.enter_recovery()
                finally:
                    u.close()
                wait_for("recovery", 20)
        elif mode == "recovery":
            time.sleep(0.7)
            u, chip = Usb(), 0
            try:
                chip = u.open(RECOVERY) and u.chip()
            except Problem:  # a loader from an interrupted run does not answer this
                if u.h:
                    end_loader(u, True)
            finally:
                u.close()
            if chip:
                return
            if not gone(8):
                print("Switch the player off, then on again (cable connected).")
                gone(120)
        time.sleep(0.3)
    raise Problem("No player found. Use a USB data cable, connect the player directly and switch it on.")


def again(session):
    if not session.restart(stay=True):
        print("Switch the player off, then on again (cable connected).")
        if not gone(300):
            raise Problem("The player was not restarted. Run the same command again.")
    connect(15)


def plain(lfi):
    """Fingerprint without the fields that differ between players."""
    b = bytearray(lfi)
    for a, e in OWN + ((0x1FE, 0x200),):
        b[a:e] = bytes(e - a)
    return hashlib.sha256(b).hexdigest()


def personal(lfi, head):
    """`lfi` with this player's own header fields."""
    b = bytearray(lfi)
    for a, e in OWN:
        b[a:e] = head[a:e]
    struct.pack_into("<H", b, 0x1FE, image.sum16(bytes(b[:0x1FE])))
    image.parse(bytes(b))
    return bytes(b)


def kind(lfi, orig):
    """original, nocturne, damaged (this model, but incomplete) or unknown (anything else)"""
    if plain(lfi) == plain(orig):
        try:
            image.parse(lfi)
            return "original"
        except image.Bad:
            return "damaged"
    try:
        return "nocturne" if image.made_from(lfi, orig) else "unknown"
    except image.Bad:
        return "unknown" if image.other_directory(lfi, orig) else "damaged"


def checked_backup(path, orig):
    try:
        good = kind(path.read_bytes(), orig) == "original"
    except OSError:
        good = False
    if not good:
        raise Problem("The saved copy of the original system could not be checked, so nothing was written.")


def run(home, restore, version, package=None, loader=None):
    try:
        kit = parts.prepare(home / "parts", package=package)
    except parts.Missing as e:
        raise Problem(str(e))
    if loader:
        kit["loader.bin"] = Path(loader).read_bytes()
    orig = kit["original.lfi"]
    try:
        new = orig if restore else image.make(orig)
    except (image.Bad, KeyError) as e:
        raise Problem(f"The new system could not be put together: {e}")
    place = home / "player"
    job, name = place / "job.json", "the original system" if restore else f"Nocturne {version}"

    connect()
    s = Session(kit, "read.bin")
    try:
        old = s.read_all(len(orig), "Reading the player")
        was = kind(old, orig)
        if was == "damaged":  # a bad read, or an interrupted installation
            old = s.read_all(len(orig), "Reading it again")
            was = kind(old, orig)
        if was == "unknown":
            raise Problem("This player has a different original system. Nothing was changed.")
        if was != "damaged":
            head = old[:SEC]
        else:
            try:
                head = bytes.fromhex(json.loads(job.read_text())["head"])
                if len(head) != SEC:
                    raise ValueError
            except (OSError, ValueError, KeyError):
                if not restore:
                    raise Problem("The system on this player is damaged. Run it on the computer that was used before, or run 'nocturne restore'.")
                head = orig[:SEC]
        target, copy = personal(new, head), personal(orig, head)
        if was == "original" and copy != old:
            raise Problem("The copy of the original system is not exact. Nothing was changed.")
        backup = place / f"original-{hashlib.sha256(copy).hexdigest()[:12]}.lfi"
        parts.save(backup, copy)
        checked_backup(backup, orig)
        print(f"A checked copy of the original system is in {backup}")
        if old == target:
            s.restart()
            job.unlink(missing_ok=True)
            print(f"The player already has {name}.")
            return
        parts.save(job, json.dumps({"head": head.hex(), "for": name}).encode())
        again(s)
    finally:
        s.close()

    s = Session(kit, "write.bin")
    try:
        if s.ask(0x10, 1, READ << 24, size=SEC) != old[:SEC]:
            raise Problem("This is not the player that was read before. Nothing was changed.")
        checked_backup(backup, orig)
        print("Do not unplug or switch off the player now.")
        for i in range(TRIES):
            s.write_all(target, "Writing")
            if s.read_all(len(target), "Checking") == target:
                break
            print("Not everything arrived correctly.", "Writing it again." if i + 1 < TRIES else "")
        else:
            raise Problem("The storage does not keep what is written.")
        s.finish()
        if s.read_all(len(target), "Checking once more") != target:
            raise Problem("The last check failed.")
    except (Problem, KeyboardInterrupt) as e:
        raise Problem(f"{e or 'Stopped.'}\nThe player is not finished. Leave it connected and run the same command again.")
    finally:
        s.close()
    job.unlink(missing_ok=True)
    print(f"{name[0].upper()}{name[1:]} is on the player, and every byte was checked.")
    print("Switch the player off, then on. The first start takes longer.")
