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

import bootlogo
import image
import parts
import screen
from usb import NORMAL, RECOVERY, NoReply, Problem, Usb, eject, found, plugged, reason, wait_for

SEC, STEP = 512, 32
LOADER, CODE, CHIP_AT = 0x118000, 0x11E000, 0x125400
MARK, STAY = 0x130000, struct.pack("<I", 0xADF0ADF0)  # after a restart: back to recovery mode
OWN = ((0x28, 0x38), (0x4F, 0x80))  # header fields that belong to the single player
READ, WRITE, FINISH = 0x80, 0xC0, 0xFF
TRIES, START_TRIES = 3, 5
STEPS = (("reading the player", "read"), ("writing", "write"), ("checking", "check"), ("checking once more", "last"))

HOLD = "Hold Play for 30 seconds, then let go. If nothing happens, pull the cable out, do it once more and plug it in again."
WAITING = """Waiting for the player: connect the cable and switch it on.
If Nocturne is already on the player, the computer cannot see it yet. On the player choose Settings, then USB recovery
(near the end of the list), then "Yes, go there". In older versions: hold Back for 2 seconds, then USB recovery.
Or switch the player off, then on again, and keep Play pressed for 10 seconds while it starts.
The screen stays dark in USB recovery. That is right."""
NO_ACCESS = ("This computer does not let you use the player. Run 'nocturne setup', pull the cable out and plug it in again, "
             "then run the same command again.")
UNCHANGED = """Nothing was written to the player. To try again, run the same command.
If the player's screen stays dark, hold Play for 30 seconds, then let go: that restarts it."""
PICTURE = """The new system is complete and the player starts. Only its startup picture is not finished.
To finish that, connect the player and run the same command again."""
UNFINISHED = """The player is not finished and cannot start until it is. That can be put right:
connect it to this computer, leave it connected and run the same command again."""


class Session(Usb):
    """The player in recovery mode with the maker's storage driver running."""
    timeout = 8000  # longer than the watchdog's

    def __init__(self, kit, driver):
        """Without a driver it only restarts the player, into recovery mode again."""
        super().__init__()
        stage = "connecting"
        if not self.open(RECOVERY):
            raise Problem("The player is not connected any more." if not plugged() else NO_ACCESS)
        try:
            if self.chip() != 0x3051:
                raise Problem("This player has a different chip, so Nocturne will not run on it.")
            stage = "starting the loader"
            self.write(LOADER, kit["loader.bin"])
            self.jump(LOADER)
            time.sleep(0.1)
            # The maker's next two programs wait for the storage chip without a limit, and sometimes that never ends. The
            # watchdog then restarts the player into recovery mode, and begin() tries again. It is off before anything is
            # read or written. The chip check would switch it off at once: that instruction is left out.
            self.write(MARK, STAY)
            screen.guard(self, True)
            if not driver:
                if not self.restart(stay=True):
                    raise NoReply("The player did not restart.")
                return
            stage = "looking at the storage chip"
            self.write(CODE, guarded(kit["scan.bin"]))
            r = self.call(CODE)
            if len(r) < 0x1C or r[:2] != b"HW" or r[16:24] != parts.CHIP or struct.unpack_from("<I", r, 0x18)[0] != CHIP_AT:
                raise Problem("This player has different storage inside, so Nocturne cannot be installed on it.")
            stage = "starting the storage driver"
            self.write(CODE, kit[driver])
            self.write(CHIP_AT, kit["chip.bin"])
            r = self.call(CODE + 0x200)
            if len(r) < 26 or r[6:12] != b"NAFWSC" or r[24:26] != bytes(2):
                raise Problem("The player's storage did not start. " + HOLD)
            screen.guard(self, False)
            self.write(MARK, bytes(4))
            self.timeout = 60000
        except NoReply as e:
            self.close()
            raise NoReply(f"{e} It happened while {stage}.") from e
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

    screen = None  # the player's own, once it works

    def show(self, step, f):
        """step: one of STEPS"""
        progress(f"Step {step + 1} of {len(STEPS)}: {STEPS[step][0]}", f)
        if self.screen:
            self.screen.show(STEPS[step][1], (step + f) / 3 * 0.95)  # the fourth is short, and not shown

    def read_all(self, size, step):
        out = bytearray()
        for i in range(0, size // SEC, STEP):
            n = min(STEP, size // SEC - i)
            out += self.ask(0x10, n, READ << 24 | i, size=n * SEC)
            self.show(step, i * SEC / size)
        self.show(step, 1)
        return bytes(out)

    def write_all(self, data, step):
        for i in range(0, len(data) // SEC, STEP):
            part = data[i * SEC:(i + STEP) * SEC]
            self.ask(0x10, len(part) // SEC, WRITE << 24 | i, out=part)
            self.show(step, i * SEC / len(data))
        self.show(step, 1)

    def finish(self):
        self.ask(0x10, 1, FINISH << 24, out=bytes(510) + b"\xaa\xbb")

    def restart(self, stay=False):
        """The loader ends and the player's watchdog restarts it. False if it did not go away by itself."""
        end_loader(self, stay)
        self.close()
        return gone(15)


def end_loader(u, stay):
    u.timeout = 3000
    try:
        u.write(MARK, STAY if stay else bytes(4))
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


def opened(product, mode):
    """The player, or None if it has gone."""
    for _ in range(4):  # the permission may arrive a little later than the player
        u = Usb()
        if u.open(product):
            return u
        time.sleep(1)
        if plugged() != mode:
            return None
    raise Problem(NO_ACCESS)


def connect(hint=0):
    """Returns with the player waiting in its recovery mode."""
    hint, end, switched, told = time.time() + hint, time.time() + 300, 0, False
    while time.time() < end:
        if len(found()) > 1:
            time.sleep(1)
            if len(found()) > 1:
                raise Problem("Two players are connected. Unplug one of them.")
        mode = plugged()
        if not mode and hint is not None and time.time() >= hint:
            print(WAITING)
            hint = None
        if mode == "normal":
            if switched == 3:
                raise Problem("The player does not change to USB recovery. Unplug it, switch it off and on, and plug it in again.")
            time.sleep(3)
            eject()
            u = opened(NORMAL, mode)
            if u:
                try:
                    u.enter_recovery()
                finally:
                    u.close()
                switched += 1
                wait_for("recovery", 20)
        elif mode == "recovery":
            time.sleep(0.7)
            u, chip = opened(RECOVERY, mode), 0
            if u:
                try:
                    chip = u.chip()
                except Problem:  # a loader from an interrupted run does not answer this
                    end_loader(u, True)
                finally:
                    u.close()
            if chip:
                return
            if not gone(8):
                if not told:
                    print("The player does not answer. " + HOLD)
                told = not gone(120)
            hint, end = time.time() + 15, time.time() + 300  # it may start its own system now
        time.sleep(0.3)
    raise Problem("No player found. Use a cable that also carries data (not one only for charging), plug it straight into the computer, "
                  "and switch the player on. If Nocturne is on it, choose Settings, USB recovery on the player.")


def again(session):
    if not session.restart(stay=True):
        print("The player has to be restarted now. " + HOLD)
        if not gone(300):
            raise Problem("The player was not restarted.")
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


def guarded(scan):
    """The maker's chip check without its "str r0, [r1, #28]", which switches the watchdog off."""
    if scan[0x1E:0x22] != bytes.fromhex("1a49c861"):
        raise Problem("The installer's files are damaged.")
    return scan[:0x20] + b"\x00\xbf" + scan[0x22:]


def light(session, skip):
    """Progress on the player's screen. If a run breaks off with it, the next one does without: `skip` stays behind."""
    parts.save(skip, b"")
    session.screen = screen.Screen(session)


def begin(kit, driver, hint=0):
    """A session, however often the player has to be restarted for it."""
    for i in range(START_TRIES):
        connect(hint)
        try:
            if not i and not hint:  # Straight from another system the storage driver often hangs, after this it did not.
                Session(kit, None)
                connect(15)
            return Session(kit, driver)
        except NoReply as e:
            if i + 1 == START_TRIES:
                raise
            print(e)
            if gone(12):
                print("The player restarts by itself. Trying again.")
            else:
                print("Nothing is being written now, so the cable may be pulled out. " + HOLD)
                if not gone(300):
                    raise
            hint = 15


def own_head(old, orig):
    """The first sector, if it is intact: even an unfinished installation has this player's own fields there."""
    b = bytearray(old[:SEC])
    for a, e in OWN + ((0x10, 0x14), (0x1FE, 0x200)):
        b[a:e] = orig[a:e]
    if b == orig[:SEC] and image.sum16(old[:0x1FE]) == struct.unpack_from("<H", old, 0x1FE)[0]:
        return old[:SEC]
    return None


def noted_head(jobs):
    """The first sector of the player that this computer left unfinished most recently."""
    for f in sorted(jobs, key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            head = bytes.fromhex(json.loads(f.read_text())["head"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if len(head) == SEC:
            return head
    return None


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
        raise Problem("The saved copy of the original system could not be checked.")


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
    name = "the original system" if restore else f"Nocturne {version}"
    begun = []  # filled when the first write is sent
    try:
        transfer(kit, home / "player", new, restore, name, begun)
    except (Problem, KeyboardInterrupt, OSError) as e:
        if progress.shown and progress.shown[1] < 100:
            print()
        raise Problem(f"{reason(e)}\n{begun[-1] if begun else UNCHANGED}")


def transfer(kit, place, new, restore, name, begun):
    orig = kit["original.lfi"]
    skip = place / "no-screen"
    dark = skip.exists()
    s = begin(kit, "read.bin")
    try:
        if not dark:
            light(s, skip)
        old = s.read_all(len(orig), 0)
        was = kind(old, orig)
        if was == "damaged":  # a bad read, or an interrupted installation
            old = s.read_all(len(orig), 0)
            was = kind(old, orig)
        if was == "unknown":
            raise Problem("This player has a different original system, so Nocturne cannot be installed on it.")
        head = old[:SEC] if was != "damaged" else own_head(old, orig) or noted_head(place.glob("job*.json"))
        if not head:
            if not restore:
                raise Problem("The system on this player is damaged. If it was left unfinished on another computer, go on there.\n"
                              "Otherwise run 'nocturne restore' here, and after that 'nocturne install'.")
            head = orig[:SEC]
        target, copy = personal(new, head), personal(orig, head)
        if was == "original" and copy != old:
            raise Problem("The copy of the original system is not exact.")
        backup = place / f"original-{hashlib.sha256(copy).hexdigest()[:12]}.lfi"
        if not backup.exists() or backup.read_bytes() != copy:
            parts.save(backup, copy)
        checked_backup(backup, orig)
        print(f"A checked copy of the original system is in {backup}")
        if old == target:
            print(f"The player already has {name}.")
            forget(place, head)
            s = startup(kit, place, s, restore, begun)
            finished(s, skip)
            return
        job = place / f"job-{hashlib.sha256(head).hexdigest()[:12]}.json"
        parts.save(job, json.dumps({"head": head.hex(), "for": name}).encode())
        if not dark:
            skip.unlink(missing_ok=True)
        again(s)
    except (Problem, KeyboardInterrupt, OSError):
        if s.h:  # still connected: let its own system start
            if s.screen:
                stopped(s, skip)
            end_loader(s, False)
        raise
    finally:
        s.close()

    s = begin(kit, "write.bin", 15)
    try:
        if s.ask(0x10, 1, READ << 24, size=SEC) != old[:SEC]:
            raise Problem("This is not the player that was read before. Connect only that one.")
        checked_backup(backup, orig)
        print("Do not unplug or switch off the player now, and do not let the computer go to sleep.")
        if not dark:
            light(s, skip)
        begun.append(UNFINISHED)
        for i in range(TRIES):
            s.write_all(target, 1)
            if s.read_all(len(target), 2) == target:
                break
            print("Not everything arrived correctly.", "Writing it again." if i + 1 < TRIES else "")
        else:
            raise Problem("The storage does not keep what is written.")
        if s.screen:  # after the finishing command, drawing makes the player hang
            s.screen.show("last", 0.95)
            s.screen = None
            skip.unlink(missing_ok=True)
        s.finish()
        if s.read_all(len(target), 3) != target:
            raise Problem("The last check failed.")
        forget(place, head)
        print(f"{name[0].upper()}{name[1:]} is on the player, and every byte was checked.")
        s = startup(kit, place, s, restore, begun)
        finished(s, skip)
    finally:
        s.close()


def startup(kit, place, s, restore, begun):
    """The picture that shows first. Returns the session that is open then. The player starts all the same whatever
    happens here: a copy is only written while the other one has just been read and is right."""
    begun[:] = [PICTURE]
    saved = place / "startup-original.pic"
    try:
        b = bootlogo.Boot(s)
        got = [b.read(c) for c in (0, 1)]
        good = [not bad and bootlogo.known(d) for d, bad in got]
        if not any(good):
            raise bootlogo.Different("the program that starts it is a different one")
        source = got[good.index(True)][0]
        now = bootlogo.shown(source)
        if hashlib.sha256(now).hexdigest() == bootlogo.MAKERS and not saved.exists():
            parts.save(saved, now)
        if not restore:
            want = bootlogo.picture()
        else:
            want = saved.read_bytes() if saved.exists() else now
            if hashlib.sha256(want).hexdigest() != bootlogo.MAKERS:
                print("Its startup picture stays: this computer has no copy of the maker's.")
                want = now
        want = bootlogo.goal(source, want)
        for copy in sorted((1, 0), key=lambda c: good[c]):  # a bad one first, else the second
            if good[copy] and got[copy][0] == want:
                continue
            driver = bootlogo.locked(kit["write.bin"], b.blocks[copy])
            again(s)
            s.close()
            s = begin(dict(kit, **{"one.bin": driver}), "one.bin", 15)
            b2 = bootlogo.Boot(s)
            if b2.blocks != b.blocks or b2.order != b.order or b2.read(1 - copy) != got[1 - copy]:
                raise Problem("This is not the player that was read before. Connect only that one.")
            light_once(s, place / "no-screen", 0.97 if copy else 0.99)
            print(f"Startup picture, copy {copy + 1} of 2: do not unplug the player.")
            for i in range(TRIES):
                for sec, part in bootlogo.requests(want):
                    s.ask(0x10, len(part) // SEC, bootlogo.WRITE << 24 | sec, out=part)
                if b2.read(copy) == (want, []):
                    break
            else:
                raise Problem("The startup picture was not kept correctly.")
            got[copy], good[copy] = (want, []), True
        print("Its startup picture is in place." if bootlogo.shown(want) != now else "Its startup picture is right.")
    except bootlogo.Different as e:
        print(f"The maker's startup picture stays: {e}.")
    except BaseException:
        if s.h:
            end_loader(s, False)
        s.close()
        raise
    begun.clear()
    return s


def light_once(s, skip, part):
    """One picture. Nothing is drawn while and after this area is written."""
    if not skip.exists():
        light(s, skip)
        s.screen.show("logo", part)
        s.screen = None
        skip.unlink(missing_ok=True)


def finished(s, skip):
    """Everything is right: whatever goes wrong now is no problem of the installation."""
    try:
        if s.screen:
            s.screen.show("done", 1)
        skip.unlink(missing_ok=True)
        gone_by_itself = s.restart()
    except (Problem, KeyboardInterrupt):
        gone_by_itself = False
    if gone_by_itself:
        print("The player restarts now, and Nocturne or the original system starts. The first start takes longer. You can unplug it.")
    else:
        print("The player does not restart by itself. " + HOLD + " Then switch it on.")


def stopped(s, skip):
    """The screen was not at fault if it still works."""
    try:
        s.screen.show("stopped", 0)
        skip.unlink(missing_ok=True)
    except Problem:
        pass


def forget(place, head):
    """This player is finished."""
    for f in place.glob("job*.json"):
        noted = noted_head([f])  # of another version perhaps, but with the same fields of its own
        if noted is None or all(noted[a:e] == head[a:e] for a, e in OWN):
            f.unlink(missing_ok=True)
