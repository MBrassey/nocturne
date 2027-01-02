"""Permanent installation: writes the firmware area of the player over USB recovery.

Order of work: read everything and recognise it, save a checked copy, write, read everything back, and only when all
of it is identical tell the player to finish. The player's boot records are never written. The finishing step
must not be sent after a bad write: the maker's driver then erases the boot records.
While writing, the player has no valid system. If that is interrupted it stays in USB recovery, and
running the same command again completes it.

What has to be known is the inside of the player: its chip, its storage and its boot program. The system on it may be any: what
gets installed does not depend on it, and a system that is not the usual one is saved as it is."""
import contextlib
import os
import signal
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from threading import Timer

import bootlogo
import clock
import kept
import image
import parts
import report
import screen
from copies import Copies, digits
from image import OWN, personal
from usb import NO_ACCESS, NOCTURNE, NORMAL, RECOVERY, RUNNING, NoReply, Problem, Running, Usb, connected, eject, found, plugged, reason, wait_for

SEC, STEP = 512, 32
LOADER, CODE, CHIP_AT = 0x118000, 0x11E000, 0x125400
VARIABLES = (0x108000, 0x118000), (0x12555C, 0x130000)  # of the storage driver, which also uses the memory up to 0x134000
BLOCKS = 0x1250C0, b"\x72\xb6", b"\x00\xbf"  # it stops interrupts there, and with them the timer that ends it; does nothing
MARK, STAY = 0x130000, struct.pack("<I", 0xADF0ADF0)  # after a restart: back to recovery mode
COUNT = 0x137DA0  # two words: there a startup program of Nocturne's own counts the starts that came to nothing. After six comes USB recovery
ONE = 0x57C0DE01  # one so far, and behind it the same with every bit turned round: then one that is only being tried looks after the next start, too
# Is there while the player must not restart (Job.write_copy()). A new loader clears it. It is the end of the memory for pictures: nothing is
# drawn any more by then
HELD = 0x137BE8, b"Nocturne: do not restart"
LIST = image.DIR_END // SEC  # sectors at the beginning of a system: header and list of files
READ, WRITE, FINISH = 0x80, 0xC0, 0xFF
TRIES, START_TRIES, RUNS = 3, 5, 3
# Seconds that a storage driver may take to start: it makes the tables that the original system has not made yet. In a model of the storage
# that took 13 for 11 of them, and there may be more
PATIENT = 60
ENOUGH = 180  # so many lost with programs that had to be ended: then there is no other try
BACK = 150  # seconds in which a player that starts is there again: usually ten, but a minute more if its storage has to be put in order
STEPS = (("reading the player", "read"), ("writing", "write"), ("checking", "check"), ("checking once more", "last"))

SYSTEMS = {"original": "the usual original system", "nocturne": "Nocturne", "other": "another version of the original system"}

# With the cable in, a player that hangs does not react to that
HOLD = "Pull the cable out and hold Play for 30 seconds, then let go and plug it in again."
BY_HAND = "It was the same every time, so the player has to be restarted by hand now. " + HOLD
WAITING = """Waiting for the player: connect the cable and switch it on. If a song is playing, stop it.
If the original system asks what the cable is for, choose "Charge & transfer" on the player.
The computer cannot see a Nocturne that is older than version 0.9. On the player choose Settings, then System, then
USB recovery, then "Yes, go there". Up to version 0.6.1 it is in Settings itself, near the end of the list; in versions
that do not have it there, hold Back for 2 seconds, then choose USB recovery.
Or switch the player off, then on again, and keep Play pressed for 10 seconds while it starts.
With Nocturne 0.5 and older the screen stays dark in USB recovery. That is right."""
SLOW = "The player is putting its storage in order. That can take a minute: please leave it connected."
SAID_NO = "Somebody has pressed Back on the player, so it goes on as before. When it may be used, run the same command again."
IN_ORDER = """Something was being written to this player's storage, and that broke off. So the player restarts now, and puts it in order by itself.
That can take a minute: please leave it connected."""
DAMAGED_TABLES = "it needs a repair"
IN_ORDER_HERE = "Something was not saved to its end in this player's storage. That is put right first."
NOT_READY = """The player's storage does not get ready. So the player restarts now, and puts it in order by itself.
That can take a minute: please leave it connected."""
# How a command ends: Job.closing(). Of what was not read nobody knows whether it is complete: an earlier run can have been broken off, also one on
# another computer
AGAIN = """To try again, connect the player, leave it connected and run the same command.
If its screen still stays dark then, pull the cable out and hold Play for 30 seconds, then let go: that restarts it."""
UNCHANGED = """The player's system is complete, so it works as before. To try again, run the same command.
If its screen stays dark, pull the cable out and hold Play for 30 seconds, then let go: that restarts it."""
INCOMPLETE = "The player's system is not complete, so it cannot start"
PERHAPS = """Something was being written to this player's storage, and that broke off. Perhaps its system is not complete, and then it cannot start.
Leave it connected and {}."""
BEGUN = """An installation that was begun on this computer is not finished. If that was on this player, it cannot start until it is finished.
Leave it connected and {}."""
CHECKING, SEEN = "Restarting once to check, please leave the cable in.", "It has started."
SECOND = "It has started, but not with its new startup program."
UNSEEN = "The player is not back yet: that can take a minute. If its cable is out, please put it in again."
LATER = f"""Everything is on the player. The computer does not see it any more: that is fine if you have pulled the cable out.
One small thing is left, the second copy of what the player starts with. The next '{NOCTURNE} install' does that.
If the player's screen stays dark, hold Play for 40 seconds without the cable, then let go, connect it and run the same command again."""
NOT_BACK = """If the player's screen stays dark now, perhaps it does not start with what is on it. That can be put right:
pull the cable out and hold Play for 40 seconds, then let go. Connect it again, leave it connected and {}."""
DARK = "\nIf its screen stays dark, first pull the cable out and hold Play for 40 seconds, then let go and connect it again."
ALONE = "The player was not seen starting with Nocturne's own startup program. So it works with the one that it came with."
ONCE_MORE = f"To try the other one once more, run '{NOCTURNE} install --startup'."
DOUBT = """The new system is complete. What is left: seeing whether the player starts with it, and the second copy of its startup picture.
If the player's screen stays dark, pull the cable out and hold Play for 40 seconds, then let go.
Then connect it and run the same command again."""
RESCUE = """The player has not got its old startup program back yet. Connect it and run the same command again.
If its screen stays dark, first pull the cable out and hold Play for 40 seconds, then let go and connect it again."""
PICTURE = """The new system is complete. Only its startup picture is not finished.
If the player's screen stays dark, pull the cable out and hold Play for 30 seconds, then let go: that starts it.
To finish the picture, connect the player and run the same command again."""
WAITS = f"""The player waits for this computer now. Leave the cable in, do not press any button on the player, and do not let the
computer go to sleep. Run '{NOCTURNE} {{}}' once more now."""
# The maker's loader does not wait without a cable, or while the computer sleeps: it restarts the player, or stands still for good
BROKE_OFF = f"""The connection to the player broke off, and its startup picture is not finished.
Put the cable in again and leave it in. Then run '{NOCTURNE} {{}}' once more.
If the player's screen stays dark, or shows the same picture for more than a minute, pull the cable out and hold Play for 30 seconds,
then let go and put the cable in again."""
COMES_BACK = """Put the cable in again and leave it in: this goes on by itself.
If the player's screen stays dark, or shows the same picture for more than a minute, pull the cable out and hold Play for 30 seconds,
then let go and put the cable in again."""
ONE_LEFT = """You can use the player. But only one of the two copies of the program that starts it is still there, and this version of
Nocturne cannot put the other one right. Please tell the person who gave you Nocturne."""
NEVER = """Nocturne does not write anything to such a player.
If its screen stays dark, pull the cable out and hold Play for 30 seconds, then let go: that restarts it."""
UNFIT = """The player's system is complete, so it works as before.
If its screen stays dark, pull the cable out and hold Play for 30 seconds, then let go: that restarts it."""
UNREADY = """Until the repair the player may not start, and some of its songs can get lost, 8 MB at a time.
{}"""
REPAIR = """The player works as before. But keep its songs on a computer, too: until the repair some of them can get lost, 8 MB at a time.
{}
If the player's screen stays dark, pull the cable out and hold Play for 30 seconds, then let go: that restarts it."""
INSTALLS = f"'{NOCTURNE} install' does that repair before anything else."
UPDATES = f"'{NOCTURNE} update' gets a new version of Nocturne when there is one. Then run the same command again."
FIRST = """The storage of this player needs a repair, too, and some of its songs can get lost now, 8 MB at a time. But the player does not
start any more before it is finished, so that comes first."""
DAMAGED = f"""The system on this player is damaged. If it was left unfinished on another computer, go on there.
Otherwise run '{NOCTURNE} restore' here, and after that '{NOCTURNE} install'."""
OTHER = "This is not the player that was read before. Connect only that one."
UNSTEADY = "The player's storage does not give the same answer twice, so "
ELSEWHERE = f"""This player came with another version of the original system. The copy of it is not on this computer, but on the
one that installed Nocturne on this player first. Run '{NOCTURNE} restore' there. If that is not possible any more, Nocturne can
stay on the player: '{NOCTURNE} install' sees to it that it is complete."""
SPOILED = f"""The saved copy of this player's original system is damaged, so it cannot be put back. Nocturne can stay on the player:
'{NOCTURNE} install' sees to it that it is complete."""
UNREAD = "The program that starts this player could not be read. Run the same command once more. The rest is for when it says this again."
STRANGE = "This player was made differently: the program that starts it is not the one that Nocturne knows."
GOING_ON = "Going on as soon as the player is there again."
NOT_SEEN = "not-seen"  # a note that is there while a player has a program of which nobody knows whether it starts,
AWAY = b"The player had to be restarted, and has not come back by itself.\n"  # or for that reason
ITS_OWN = "its-own-program"  # a note about the players that work with the startup program that they came with: the first sector of the system of each
UNFINISHED = """The player is not finished and cannot start until it is. That can be put right:
connect it to this computer, leave it connected and run the same command again."""


class Hung(NoReply):
    """A program on the player did not end in time. `report` says where it was (struct report in os/boot/watch.h)."""

    def __init__(self, report, secs):
        super().__init__("The player's storage did not answer in time.")
        self.report, self.secs = report, secs


class Unfit(Problem):
    """This player cannot take Nocturne, however often it is tried. The rest is for the report about it (tools/report.py)."""

    def __init__(self, why, **facts):
        super().__init__(why)
        self.facts = facts


class NotFound(Problem):
    """No player came within the time that a person needs to connect one"""


class Advice(Problem):
    """It says itself what to do."""


class Worn(Problem):
    """The player's storage needs a repair, and this command only looks"""


class Loader(Usb):
    """The player in recovery mode with the maker's USB loader running: it reads, writes and calls memory."""
    timeout = 8000  # longer than the watchdog's
    LIMIT = 12  # seconds for one of the maker's programs. It needs one or two. For the storage drivers there is PATIENT
    stage, running = "connecting", False
    written = False  # True: something was written to the place of the boot program. From then on the player hangs if anything is drawn

    def __init__(self, kit, left=False):
        """left: the one of an earlier run is still there, with its driver, and has to stay (waits())"""
        super().__init__()
        if not self.open(RECOVERY):
            raise Problem(NO_ACCESS) if plugged() == RECOVERY else NoReply("The player is not connected any more.")
        if left:
            self.running = self.held = self.written = True
            self.timeout = 60000
            return
        try:
            if self.chip() != 0x3051:
                raise Problem("This player has a different chip, so Nocturne will not run on it.")
            self.stage = "starting the loader"
            self.write(LOADER, kit["loader.bin"])
            self.jump(LOADER)
            self.running = True
            time.sleep(0.1)
            self.write(HELD[0], bytes(len(HELD[1])))
            self.prepare(kit)
        except NoReply as e:
            self.close()
            raise NoReply(f"{e} It happened while {self.stage}.") from e
        except BaseException:
            if self.running:  # nothing has been written: back to its own system
                end_loader(self, False)
            self.close()
            raise

    def prepare(self, kit):
        """What a session has to do before it is of use."""

    def limited(self, program, secs=None):
        """What one of the maker's programs returns. They wait for the storage chip without a limit of their own: secs, or else LIMIT."""
        secs = secs or self.LIMIT
        self.write(screen.JOB, struct.pack("<III", screen.CALL, program, secs * 100))
        usual, self.timeout = self.timeout, secs * 1000 + 4000
        r = self.call(screen.CODE)
        self.timeout = usual
        if r[:8] == b"HUNG\0\0\0\0":
            raise Hung(r, secs)
        return r

    def arm(self):
        """From now on the player restarts into recovery mode when it hangs for a few seconds."""
        self.write(MARK, STAY)
        screen.guard(self, True)

    def restart(self, stay=False):
        """False if the player did not go away by itself."""
        end_loader(self, stay)
        self.close()
        return gone(15)

    def hold(self, on):
        """on: from now on nothing may restart the player, also no later run of the command"""
        at, mark = HELD
        if on:
            self.write(at, mark)
        self.held = on
        if not on:
            self.write(at, bytes(len(mark)))


class Session(Loader):
    """With the maker's storage driver running as well."""

    reports = None  # a folder for what is known about a start that never ended
    ran = False  # the player's own system was running just before

    def __init__(self, kit, driver, left=False):
        self.driver = driver
        super().__init__(kit, left)

    def prepare(self, kit):
        self.arm()
        self.stage = "looking at the storage chip"
        self.write(CODE, guarded(kit["scan.bin"]))
        try:
            r = self.limited(CODE)
        except Hung as e:
            self.give_up(e)
        if len(r) < 0x1C or r[:2] != b"HW" or r[16:24] != parts.CHIP or struct.unpack_from("<I", r, 0x18)[0] != CHIP_AT:
            raise Unfit("This player has different storage inside, so Nocturne cannot be installed on it.", storage=r)
        self.load(kit, self.driver)

    def load(self, kit, driver, secs=PATIENT):
        """Starts one of the storage drivers. Now and then a start never ends. A timer on the player notices that, after so many seconds, or
        else the watchdog, which is off again before anything is read or written."""
        self.stage = "starting the storage driver"
        self.arm()  # every time: a driver has a buffer where the mark is
        self.write(CODE, timed(kit[driver]))
        for a, b in VARIABLES:  # it reads some of them before it sets them, so it should not find another program's rest
            self.write(a, bytes(b - a))
        self.write(CHIP_AT, kit["chip.bin"])
        late = Timer(self.LIMIT, slow)
        late.daemon = True
        late.start()
        try:
            r = self.limited(CODE + 0x200, secs)
        except Hung as e:
            self.give_up(e)
        finally:
            late.cancel()
        if len(r) < 26 or r[6:12] != b"NAFWSC" or r[24:26] != bytes(2):
            raise Problem("The player's storage did not start.")
        self.write(BLOCKS[0], BLOCKS[1])
        screen.guard(self, False)
        self.write(MARK, bytes(4))
        self.timeout = 60000

    def note(self, hung):
        """The report, and that nobody has seen the player since then: only a start can show whether it comes back"""
        if self.reports:
            parts.save(self.reports / f"hung-{datetime.now():%Y%m%d-%H%M%S-%f}.bin", hung.report)
            if not (self.reports / NOT_SEEN).exists():
                parts.save(self.reports / NOT_SEEN, AWAY)

    @classmethod
    def is_back(cls):
        """It has come back by itself"""
        note = cls.reports and cls.reports / NOT_SEEN
        if note and note.exists() and note.read_bytes() == AWAY:
            note.unlink()

    def give_up(self, hung):
        """The player restarts into recovery mode, for another try from there."""
        self.note(hung)
        end_loader(self, True)
        raise hung

    screen = None  # the player's own, once it works

    def show(self, step, f):
        """step: one of STEPS, or None if the player is only looked at"""
        if self.screen:  # first, as it can break off: then this is not done yet. The fourth step is short, and not shown there
            self.screen.show(*(("read", f) if step is None else (STEPS[step][1], (step + f) / 3 * 0.95)))
        progress("Reading the player" if step is None else f"Step {step + 1} of {len(STEPS)}: {STEPS[step][0]}", f)

    def read_all(self, size, step, first=0, last=1):
        """first, last: which part of the step this is"""
        out = bytearray()
        for i in range(0, size // SEC, STEP):
            n = min(STEP, size // SEC - i)
            out += self.ask(0x10, n, READ << 24 | i, size=n * SEC)
            self.show(step, first + (last - first) * i * SEC / size)
        self.show(step, last)
        return bytes(out)

    def write_all(self, data, step):
        for i in range(0, len(data) // SEC, STEP):
            part = data[i * SEC:(i + STEP) * SEC]
            self.ask(0x10, len(part) // SEC, WRITE << 24 | i, out=part)
            self.show(step, i * SEC / len(data))
        self.show(step, 1)

    def finish(self):
        self.ask(0x10, 1, FINISH << 24, out=bytes(510) + b"\xaa\xbb")


def end_loader(u, stay, watched=False):
    """The player restarts, into recovery mode (stay) or into its own system. Unless it must not: then it goes on waiting. watched: a startup
    program that is only being tried looks after that start as well"""
    if u.held:
        return
    u.timeout = 3000
    try:
        u.write(MARK, STAY if stay else bytes(4))
        u.write(COUNT, struct.pack("<2I", ONE, ~ONE & 0xFFFFFFFF) if watched else bytes(8))
        screen.restart(u)
    except Problem:  # as it should be: it does not answer any more
        pass


def waits(u):
    """The loader there is that of a run that ended before it was sure of what the player would start with: nothing may restart it. It still
    has the driver that can write the first copy of the boot program. None: there is no answer at all."""
    try:
        r, (at, mark) = screen.Registers(u), HELD
        return all(r.peek(at + i) == mark[i:i + 4] for i in range(0, len(mark), 4)) and bootlogo.is_locked(lambda at: r.peek(CODE + at))
    except NoReply:
        return None
    except Problem:
        return False


@contextlib.contextmanager
def undisturbed():
    """Ctrl-C, a window that is closed and the like have to wait until the end of this."""
    asked = []
    usual = {n: signal.signal(n, lambda n, _: asked.append(n)) for n in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for n, what in usual.items():
            signal.signal(n, what)
        for n in asked[:1]:
            signal.raise_signal(n)


def put(session, b, copy, data):
    """Writes this copy of the boot program, with the driver for it. Returns whether it has arrived. b: bootlogo.Boot"""
    for sec, part in bootlogo.requests(data):
        session.ask(0x10, len(part) // SEC, bootlogo.WRITE << 24 | sec, out=part)
    return bootlogo.arrived(b, copy, data)


def slow():
    """A storage driver takes longer than usual to start. That is said once."""
    if not slow.said:
        slow.said = True
        print(SLOW)


slow.said = False


def progress(what, f):
    """In a terminal the number changes in its place. Anywhere else each tenth is a line of its own"""
    live = sys.stdout.isatty()
    now = what, int(f * 100) if live else int(f * 10) * 10
    if progress.shown != now:
        progress.shown = now
        print(f"{chr(13) * live}{what} {now[1]}%", end="" if live and f < 1 else "\n", flush=True)


progress.shown = None


def gone(secs):
    """The player that was opened last goes away. It may be back at once, but then with another number."""
    end = time.time() + secs
    while time.time() < end:
        if Usb.last not in connected():
            return True
        time.sleep(0.05)
    return False


def opened(mode):
    """The player, or None if it has gone."""
    for _ in range(4):  # the permission may arrive a little later than the player
        u = Running() if mode == RUNNING else Usb()
        if u.open(mode):
            return u
        time.sleep(1)
        if plugged() != mode:
            return None
    raise Problem(NO_ACCESS)


def take_over(at_once=False):
    """Asks the Nocturne that runs on the player to go to USB recovery. Whoever is there has four seconds to say no, unless it is to
    go at once. Returns when the player is there again, whatever it does then."""
    u, end = opened(RUNNING), time.time() + 45
    if not u:
        return
    try:
        refused = u.recover(at_once)
        while time.time() < end:
            if refused():
                raise Problem(SAID_NO)
            time.sleep(0.2)
    except NoReply:  # it has gone
        pass
    finally:
        u.close()
    if gone(5):
        wait_for(20, RECOVERY, RUNNING)


def connect(hint=0, at_once=False):
    """Returns with the player waiting in its recovery mode, and whether it came there straight from its own system. None: an earlier run has
    left it with a loader that must not be restarted."""
    hint, end, switched, ran, told, reset = time.time() + hint, time.time() + 300, 0, False, False, False
    dead = "The player does not answer. Nothing is being written now, so the cable may be pulled out. " + HOLD
    while time.time() < end:
        if len(found()) > 1:
            time.sleep(1)
            if len(found()) > 1:
                raise Problem("Two players are connected. Unplug one of them.")
        mode = plugged()
        ran = ran and bool(mode)  # else it may be another player that comes next
        if not mode and hint is not None and time.time() >= hint:
            print(dead if reset and not told else WAITING)
            hint = None
        if mode in (RUNNING, NORMAL) and switched == 3:
            raise Problem("The player does not change to USB recovery. Unplug it, switch it off and on, and plug it in again.")
        if mode == RUNNING:
            eject()  # perhaps somebody is copying files
            print("Nocturne is running on the player. It changes to USB recovery now.")
            switched, ran = switched + 1, True
            take_over(at_once)
        elif mode == NORMAL:
            time.sleep(3)
            eject()
            u = opened(mode)
            if u:
                try:
                    u.enter_recovery()
                finally:
                    u.close()
                switched, ran = switched + 1, True
                wait_for(20, RECOVERY)
        elif mode == RECOVERY:
            time.sleep(0.7)
            u, chip, left = opened(mode), 0, False
            if u:
                try:
                    chip = u.chip()
                except Problem:  # a loader from an interrupted run does not answer this
                    left = waits(u)
                    if left is False:
                        end_loader(u, True)
                finally:
                    u.close()
            if chip:
                return ran
            if left:
                return None
            if left is None or not gone(8):
                u = None if reset or plugged() != RECOVERY else opened(RECOVERY)
                if u:  # stuck in the middle of a transfer perhaps
                    u.reset()
                    u.close()
                    reset = True
                    continue
                if not told:
                    print(dead)
                told = not gone(120)
            hint, end = time.time() + 15, time.time() + 300  # it may start its own system now
        time.sleep(0.3)
    raise NotFound("No player found. Use a cable that also carries data (not one only for charging), plug it straight into the computer, "
                   "and switch the player on. If Nocturne is on it, choose Settings, System, Other systems, USB recovery on the player. "
                   "Before version 1.0 USB recovery is in System itself.")


def again(session, stay=True, hint=15):
    """Into recovery mode afresh. stay: straight there, else its own system starts first, if it is complete. Returns what connect() does"""
    if not session.restart(stay):
        print("The player has to be restarted now. " + HOLD)
        if not gone(300):
            raise Problem("The player was not restarted.")
    return connect(hint)


def alone(session, hint):
    """The player starts its own system, and nobody helps it. Returns what connect() does, and whether that was before somebody was asked to do anything"""
    since = time.time()
    return again(session, False, hint), time.time() < since + hint


def patched(program, at, old, new):
    if program[at:at + len(old)] != old:
        raise Problem("The installer's files are damaged.")
    return program[:at] + new + program[at + len(old):]


def guarded(scan):
    """The maker's chip check without its "str r0, [r1, #28]", which switches the watchdog off."""
    return patched(scan, 0x1E, bytes.fromhex("1a49c861"), bytes.fromhex("1a4900bf"))


def timed(driver):
    """A storage driver that leaves interrupts alone. For its start only: afterwards it is the maker's again."""
    return patched(driver, BLOCKS[0] - CODE, *BLOCKS[1:])


def fitted(kit, sectors):
    """The same for a player that expects a system of that size: the storage drivers have to know it."""
    if sectors * SEC == len(kit["original.lfi"]):
        return kit
    size = struct.pack("<I", len(kit["original.lfi"]) // SEC), struct.pack("<I", sectors)
    return dict(kit, **{name: patched(kit[name], 8, *size) for name in ("read.bin", "write.bin")})


def broken_off(skip):
    """How many runs in a row broke off with progress on the player's screen. After the second one it stays dark."""
    try:
        return len(skip.read_bytes())
    except OSError:
        return 0


def broke_off(skip, n):
    """So many of them, from now on"""
    if n:
        parts.save(skip, bytes(n))
    else:
        skip.unlink(missing_ok=True)


def light(session, skip):
    """Progress on the player's screen. `skip` stays behind if the run breaks off."""
    if not session.screen:
        broke_off(skip, broken_off(skip) + 1)
        session.screen = screen.Screen(session)


def begin(kit, driver, hint=0, session=None, at_once=False, left=False, kind=Session, look=None, always=False):
    """A session with that driver: `session`, if it can change to it, else a new one, however often the player has to be
    restarted for it. left: it may also be the one of a player that must not restart (.held), as it was left: Job.settle()
    look(kit, driver, ran, hung): makes every session, instead of `kind`, once a driver did not come to its end. hung: that was just now. always: it
    makes the first ones, too. ran: what connect() has said"""
    lost, hung, since = 0, [], 0
    for i in range(START_TRIES):
        try:
            if session:
                session.load(kit, driver)
                return session
            ran = connect(hint, at_once)
            if hung and time.time() < since + hint:  # nobody was asked to do anything
                Session.is_back()
            if ran is None and not left:
                raise Problem(OTHER)
            session = look(kit, driver, ran, bool(hung)) if always else kind(kit, driver, ran is None)
            session.ran = session.ran or bool(ran)
            return session
        except NoReply as e:
            if session:
                session.close()
                session = None
            hung = [x.secs for x in (e, e.__cause__) if isinstance(x, Hung)]
            lost, always = lost + sum(hung), always or look and hung
            if i + 1 == START_TRIES or lost >= ENOUGH:
                raise Problem(f"{e}\n{BY_HAND}" if hung else str(e)) from e
            print(e)
            if gone(12):
                print("The player restarts by itself. Trying again.")
            hint, since = 15, time.time()


def the_same(read, before):
    """Somebody may have connected another player meanwhile: read() has to give what it gave `before`. Another player gives the same wrong answer
    more than once"""
    got = []
    for _ in range(TRIES):
        got.append(read())
        if got[-1] == before:
            return
    raise Problem(OTHER if any(x in got[i + 1:] for i, x in enumerate(got)) else UNSTEADY + "this cannot go on.")


def own_head(old, orig):
    """The first sector, if it is intact: even an unfinished installation has this player's own fields there."""
    good = image.common(old) == image.common(orig) and image.sum16(old[:0x1FE]) == struct.unpack_from("<H", old, 0x1FE)[0]
    return old[:SEC] if good else None


def of_one(head, other):
    """Whether these first sectors of two systems are of the same player"""
    return all(head[a:e] == other[a:e] for a, e in OWN)


class Found:
    """What is on a player, and what the player came with."""
    boot, sectors = None, 0  # both copies of its boot program (bootlogo.Boot.both), and the size of system that it expects, 0 if unknown
    system, whose, whole = b"", None, False  # all that lies there, and what image.kind() says of it
    vague = False  # it was never complete, and never the same: nobody knows what is there
    head, came, own = None, None, None  # its first sector, the SHA-256 of what it came with (None: the usual one), and that system
    note = None  # the file that says it is not finished
    theme = 0  # the colours that were chosen on it: kept.theme()
    seen = False  # it has started with the first copy of its boot program as that is now
    tables = None  # how those of its storage are, in words; None: nobody has looked
    alone = False  # it does not start with Nocturne's own program there, and keeps the maker's alone

    def unread(self):
        """Nobody knows what its boot program is, as no copy of it is complete. Perhaps only the reading went wrong."""
        return bool(self.boot) and (all(bootlogo.says(*g) is None for g in self.boot) or bootlogo.unsure(self.boot))


class Job:
    """One run of a command. It goes on if the cable comes off."""

    def __init__(self, home, version, package=None, loader=None, net=None, command="install", once_more=False):
        """net: one of bootlogo.NETS, which goes into the first copy of the boot program and only there. command: the one to run again. once_more: the person
        wants Nocturne's startup program also on a player that was not seen starting with it. So does whoever names one"""
        if net and not (bootlogo.ROOT / "os/boot" / bootlogo.NETS.get(net, "none")).exists():
            raise Problem(f"There is no startup program called '{net}' in this version.")
        try:
            self.usual = parts.prepare(home / "parts", package=package)
        except parts.Missing as e:
            raise Problem(str(e))
        if loader:
            self.usual["loader.bin"] = Path(loader).read_bytes()
        self.orig, self.version, self.new = self.usual["original.lfi"], version, None
        self.copies = Copies(home / "player")
        self.skip = self.copies.place / "no-screen"
        self.unseen, self.its_own = self.copies.place / NOT_SEEN, self.copies.place / ITS_OWN
        self.s, self.begun = None, None  # the session; what to say if it ends now that something is being written
        self.handed = False  # its settings and the time
        self.net, self.command, self.once_more = net, command, once_more or bool(net)
        self.waits = False  # the player must not restart, as far as anybody knows
        self.arrived = False  # the system that this is about is on the player, whole
        self.whole, self.changing = None, False  # is its system complete? None: it was not read yet; something was being written there
        self.started, self.mending = False, False  # it was restarted once, so that it puts its storage in order by itself; that was begun from here
        Session.reports = self.copies.place

    def build(self):
        """The new system for most players, now that no player waits for it"""
        try:
            self.new = image.make(self.orig)
        except (image.Bad, KeyError) as e:
            raise Problem(f"The new system could not be put together: {e}")
        return self

    def run(self, work):
        """work(seconds until it asks for the player)"""
        for i in range(RUNS):
            try:
                return work(15 if i else 0)
            except (Problem, KeyboardInterrupt, OSError) as e:
                if progress.shown and progress.shown[1] < 100 and sys.stdout.isatty():
                    print()
                if not isinstance(e, NoReply) or i + 1 == RUNS:
                    raise Problem(f"{reason(e)}\n{self.reported(e) if isinstance(e, Unfit) else ''}{self.closing(e)}")
                # what is there already is recognised, as in a new run of the command
                print(e, COMES_BACK if self.waits and plugged() != RECOVERY else GOING_ON)

    def closing(self, e):
        """The last sentences of a command that ends with e: how the player is, as far as that is certain, and what to do now"""
        again, facts = "run the same command again", getattr(e, "facts", {})
        if self.waits:
            there = plugged() == RECOVERY  # else it has restarted, or stands still
            return (WAITS if there else BROKE_OFF).format("install" if self.command == "check" else self.command)
        if self.begun:
            return self.begun
        dark = self.unseen.exists() and isinstance(e, NotFound)  # perhaps it does not start with what is on it
        if "storage" in facts:
            return NEVER
        if "tables" in facts or isinstance(e, Worn):
            return (REPAIR if self.whole else UNREADY).format(INSTALLS if isinstance(e, Worn) else UPDATES)
        if self.whole and not dark:
            return UNFIT if isinstance(e, (Unfit, Advice)) else UNCHANGED
        if self.command == "check":
            again = f"run '{NOCTURNE} install'"
        if self.whole is False:
            hopeless = isinstance(e, Unfit) and str(e) != UNREAD
            said = INCOMPLETE + (" until then." if isinstance(e, Advice) else "." if hopeless else f". Leave it connected and {again}.")
        elif self.changing or self.copies.notes():
            said = (PERHAPS if self.changing else BEGUN).format(again)
        else:
            return NOT_BACK.format(again) if dark else AGAIN
        return said + DARK * dark

    def reported(self, e):
        path = report.save(self.version, str(e), **e.facts)
        return f"""What this player is like inside is written down in this file:
  {path}
Please send it to the person who gave you Nocturne, or to {report.WHERE}
""" if path else ""

    # ---- nothing is written yet
    def light(self, session=None):
        if not self.dark:
            light(session or self.s, self.skip)

    def leave(self, e):
        """The player goes back to its own system, or waits for another try if it did not answer."""
        if self.s and self.s.h:
            if self.s.screen and not isinstance(e, NoReply):
                stopped(self.s, self.skip)
            end_loader(self.s, isinstance(e, NoReply))
        if self.s:
            self.s.close()

    def look(self, hint, step=0):
        """Connects, and finds out what is on the player. step=None: only looking, otherwise a system that is not known is read until
        it was the same twice."""
        p, self.s, self.kit, self.dark = Found(), None, self.usual, broken_off(self.skip) >= 2
        self.s = begin(self.kit, "read.bin", hint, left=True, look=self.mended,
                       always=self.mending or bool(self.copies.notes()) or self.unseen.exists())
        self.waits = self.s.held
        if self.waits:
            self.settle(p, step)
        p.seen = self.s.ran
        if p.seen and step is not None:  # it starts with what it has, and that counts whatever becomes of this run
            self.unseen.unlink(missing_ok=True)
        self.light()
        p.theme = kept.chosen(screen.Registers(self.s))
        start = self.s.ask(0x10, LIST, READ << 24, size=LIST * SEC)
        if image.length(start) != len(self.orig):  # only the boot program knows how large the system has to be
            self.look_at_boot(p)
        self.read(p, start, step)
        if p.boot is None:
            self.look_at_boot(p)
            if p.sectors and p.sectors * SEC != len(p.system):
                self.read(p, start, step)
        return p

    def mended(self, kit, driver, ran, hung):
        """For begin(). The driver that can only read waits for ever if an earlier run has broken off while it wrote the system. hung: it did"""
        import mend
        return Session(kit, driver, True) if ran is None else mend.mended(kit, driver, self, not ran, hung)

    def unfinished(self):
        """There is a note here about an installation that was not finished, on whatever player"""
        return self.command != "check" and bool(self.copies.notes())

    def away(self, yes):
        """The player starts by itself now, and nobody knows whether it can: that is noted until it has come back by itself"""
        if yes:
            parts.save(self.unseen, b"")
        else:
            self.unseen.unlink(missing_ok=True)

    def in_doubt(self):
        """A player that waits may be the one that does not start with what is in its first copy. Then way_back() has to come before any restart"""
        return self.command != "check" and self.unseen.exists()

    def look_at_boot(self, p):
        try:
            p.boot = bootlogo.Boot(self.s).both()
            p.sectors = bootlogo.expected(p.boot)
        except bootlogo.Different:
            p.boot = []

    def read(self, p, start, step):
        size = p.sectors * SEC or image.length(start) or len(self.orig)  # with another boot program only the list can tell
        size = min(size // SEC, bootlogo.MOST) * SEC
        if p.boot is not None:  # the driver starts afresh, and knows the size
            self.kit = fitted(self.usual, size // SEC)
            self.s.load(self.kit, "read.bin")
        half = .5 if step is not None and image.whose(start, self.orig) == "other" else 1

        def once(first, last=1):
            p.system = self.s.read_all(size, step, first, last)
            p.whose, p.whole = image.kind(p.system, self.orig)
            return p.system
        now, p.vague = once(0, half), False
        if not p.whole:  # a bad read, or an interrupted installation
            before, now = now, once(1 - half)
            p.vague = not p.whole and now != before
            self.whole = None if p.whole or p.vague else False
        if p.whose == "other" and p.whole and step is not None:
            for _ in range(TRIES):
                before, now = now, once(.5)
                if now == before:
                    return
            raise Problem(UNSTEADY + "its system cannot be copied.")

    def origin(self, p):
        """Finds out what the player came with. False if nothing is known about that."""
        saved = self.copies.system(start=p.system[:LIST * SEC]) if p.whose == "other" else None
        if saved and saved != p.system:  # the list has the sum of every file, so this is what it was, even if no sum shows the damage
            p.whose, p.whole = image.kind(saved, self.orig)[0], False
        self.whole = None if p.vague else p.whole
        if p.whose == "other":
            p.own = p.system if p.whole else saved
            if not p.own:
                return False
            p.head, p.came = p.own[:SEC], digits(p.own)
        elif p.whose:
            p.head, p.came = p.system[:SEC], image.came_with(p.system)
        if not p.whole:
            self.recall(p)
        if p.head and not p.own:
            p.own = self.copies.system(p.came) if p.came else self.usual_system(p)
        return p.head is not None

    def recall(self, p):
        """A player that is not finished: what this computer noted about it, and what its first sector tells"""
        mine = p.head or own_head(p.system, self.orig)
        for path, head, note in self.copies.notes():
            same = not mine or of_one(head, mine)
            same = same and note.get("size", len(self.orig)) == len(p.system) and note.get("boot", bool(p.sectors)) == bool(p.sectors)
            if same and (not p.head or (note.get("came") or "")[:8] == (p.came or "")[:8]):
                p.note, p.head, p.came = path, p.head or head, p.came or note.get("came")
                return
        if not p.head and len(p.system) == len(self.orig):
            p.head = mine

    def usual_system(self, p):
        try:
            return personal(image.fitted(self.orig, len(p.system) // SEC), p.head)
        except image.Bad:
            raise Unfit("There is not enough room on this player for the usual original system.", boot=p.boot, lfi=p.system)

    def plan(self, p, restore=False):
        """What is to be on the player, from the first to the last byte. A Problem if there is a reason against it."""
        known = self.origin(p)
        # What was begun is finished in any case. Else a player that is made differently only keeps what it has: it may need another
        # driver, and its boot program another system.
        begun = p.note or p.whose == "nocturne" or restore and (p.whole or p.whose == "original")
        if not p.sectors and not begun:
            more = {"original": f"\nIts original system is not complete. '{NOCTURNE} restore' puts that right.",
                    None: "\nThe system on it is damaged. The maker's own update for this player can put that right."}
            raise Unfit(UNREAD if p.unread() else STRANGE + ("" if p.whole else more.get(p.whose, "")), boot=p.boot, lfi=p.system)
        if restore:
            if not known:
                print("Nothing is known about the system that was on this player. It gets the usual original system.")
                p.head = p.system[:SEC] if p.whose else self.orig[:SEC]
                p.own = self.usual_system(p)
            if not p.own:
                raise Advice(SPOILED if self.copies.saved(p.came) else ELSEWHERE)
            return p.own
        if not known:
            raise Advice(DAMAGED)
        if len(p.system) == len(self.orig) and not p.came:
            return personal(self.new, p.head)
        try:
            return personal(image.make(self.orig, len(p.system) // SEC, p.came), p.head)
        except image.Bad:
            raise Unfit("There is not enough room on this player for Nocturne.", boot=p.boot, lfi=p.system)

    def look_at_tables(self, p):
        """The driver that can write puts the tables of the storage in order when it starts, and with some of them it loses songs: docs/dev/mend.md.
        So this comes before its first start, and puts them in order without a loss. If it cannot, such a player is refused. Only one that does not
        start any more has to be finished in any case."""
        import mend
        try:
            self.s, p.tables = mend.check(self.kit, self.s, self)
        except (Unfit, Worn, NoReply) as e:
            if not isinstance(e, NoReply):
                p.tables = DAMAGED_TABLES
            if self.whole is not False:
                raise
            self.s = begin(self.kit, "read.bin", 15, self.s)

    # ---- the commands
    def examine(self, hint=0):
        """Says what the player is like and whether it can take Nocturne. The player is as it was before. Returns whether there is something to install"""
        why, target, before = None, None, broken_off(self.skip)
        try:
            p = self.look(hint, None)
            try:
                target = self.plan(p)
                self.look_at_tables(p)
            except NoReply:
                raise
            except Problem as e:
                why = e
            if self.s.screen:
                self.s.screen.show("done", 1)
            broke_off(self.skip, before)
        except (Problem, KeyboardInterrupt, OSError) as e:
            self.leave(e)
            raise
        restarted = self.s.restart()
        for what, how in self.facts(p):
            print(f"  {what + ':':28} {how}")
        print("The player does not restart by itself. " + HOLD if not restarted else "The player restarts now, and is as it was before. You can unplug it."
              if p.whole else "The player goes back to USB recovery now. Please leave it connected.")
        if why:
            raise why
        now = image.version(p.system) if p.whose == "nocturne" and p.whole else ""
        print(f"This player has Nocturne {now} already." if target == p.system else
              f"This player can take Nocturne {self.version}." + (f" It has {now} now." if now else "" if p.whole else
                                                                  f" Its system is not complete now: '{NOCTURNE} install' puts that right."))
        return target != p.system

    def facts(self, p):
        """(what, how it is) in words"""
        yield "Model", "the right one: Nocturne knows its chip and its storage"
        one = sum(map(bootlogo.works, p.boot or [])) < 2
        yield "Program that starts it", ("the right one" + (", but only one of its two copies can start the player" if one else "") if p.sectors else
                                         "it could not be read" if p.unread() else "a different one")
        if p.tables is not None:
            yield "Its storage", p.tables
        if p.whose:
            more = image.version(p.system) if (p.whose, p.whole) == ("nocturne", True) else ""
            yield "System on it", f"{SYSTEMS[p.whose]} {more}".strip() + ("" if p.whole else ", but it is not complete")
        else:
            yield "System on it", "not complete" + (", but this computer knows what it was" if p.head else "")
        if p.own and self.copies.has(p.own):
            yield "Copy of its original system", str(self.copies.path(p.own))
        elif p.own and p.sectors:
            yield "Copy of its original system", "not on this computer yet. Installing makes one first."
        else:
            yield "Copy of its original system", "on the computer that installed Nocturne on it first" if p.came else "not on this computer"

    def transfer(self, restore, hint=0):
        """Returns whether all is done. False: everything is on the player, but it was not seen starting with it"""
        name = "the original system" if restore else f"Nocturne {self.version}"
        try:
            p = self.look(hint)
            target = self.plan(p, restore)
            self.arrived = p.system == target
            if not restore and not self.once_more and self.has_its_own(p):
                self.keeps_its_own(p)
            if p.own:
                copy = self.copies.keep(p.own)
                print(f"A checked copy of the original system is in {copy}")
            else:  # Nocturne was installed there first, and this player's own system is not on it any more
                print("The copy of this player's original system is on the computer that installed Nocturne on it first. Keep it there.")
            for pic in bootlogo.own(p.boot)[:1]:
                self.copies.keep_picture(pic, p.came)
            self.way_back(p, restore)
            self.look_at_tables(p)
            if p.tables == DAMAGED_TABLES:
                print(FIRST)
            if p.system == target:
                print(f"The player already has {name}.")
                done = self.startup(p, restore, p.boot)
                if done:
                    self.finished(restore)
                return done
            self.s = begin(self.kit, "write.bin", 15, self.s)
        except (Problem, KeyboardInterrupt, OSError) as e:
            self.leave(e)
            raise

        try:
            the_same(lambda: self.s.ask(0x10, LIST, READ << 24, size=LIST * SEC), p.system[:LIST * SEC])
            if p.own:
                self.copies.check(copy, p.own)
            print("Do not unplug or switch off the player now, and do not let the computer go to sleep.")
            self.light()
            p.note = self.copies.note(p.head, p.note, size=len(target), came=p.came, boot=bool(p.sectors), what=name)
            self.begun = UNFINISHED
            for i in range(TRIES):
                self.s.write_all(target, 1)
                if self.s.read_all(len(target), 2) == target:
                    break
                print("Not everything arrived correctly.", "Writing it again." if i + 1 < TRIES else "")
            else:
                raise Problem("The storage does not keep what is written.")
            if self.s.screen:  # after the finishing command, drawing makes the player hang
                self.s.screen.show("last", 0.95)
                self.s.screen = None
                self.skip.unlink(missing_ok=True)
            self.s.finish()
            if self.s.read_all(len(target), 3) != target:
                raise Problem("The last check failed.")
            p.note.unlink(missing_ok=True)
            self.whole = self.arrived = True
            print(f"{name[0].upper()}{name[1:]} is on the player, and every byte was checked.")
            done = self.startup(p, restore)
            if done:
                self.finished(restore)
            return done
        except BaseException:
            if self.s.h and not self.begun:  # nothing has been written: back to its own system
                end_loader(self.s, False)
            raise
        finally:
            self.s.close()

    def wanted(self, p, got, restore):
        """What each copy of the boot program is to be: made from what it is, or from the other one if it is not right. got: both"""
        def one(copy):
            both = got[copy], got[1 - copy]
            source = next(d for d, bad in both if bootlogo.right(d, bad))
            if restore:
                saved = self.copies.picture(p.came)
                pic = next(iter(bootlogo.own(both)), None) or saved or bootlogo.picture(p.theme)
                return bootlogo.goal(bootlogo.makers(source), saved if saved and bootlogo.damaged(pic, saved) else pic)
            if not (p.alone or self.net or bootlogo.RELEASED) and bootlogo.right(*both[0]) and bootlogo.modified(source):
                return bootlogo.goal(source, bootlogo.fitting(source, p.theme)) if bootlogo.mixed(source) else source  # it is being tried there
            net = None if p.alone or self.net and copy else self.net or bootlogo.RELEASED and "final"
            new = bootlogo.nocturnes(source, p.theme, net)
            if self.net and net and not bootlogo.modified(new):
                raise Problem("This startup program finds no place on the player.")
            return new
        return [one(0), one(1)]

    def next(self, p, restore, got, changed):
        """bootlogo.next_step(). Both copies can be as they are wanted, and still the player has to be seen starting with what this run has put
        there (changed)."""
        step = bootlogo.next_step(got, self.wanted(p, got, restore), p.seen)
        return step or (bootlogo.RESTART if changed and bootlogo.doubtful(got, p.seen) else None)

    def startup(self, p, restore, got=None):
        """What the player starts with, before any system: the picture that shows first and, where Nocturne has one, its own program.
        The player starts all the same whatever happens here, see bootlogo.next_step(). got: what both copies are known to be. Returns
        whether the player is still there: False if it did not come back from the restart on the way, which is no fault"""
        self.begun = DOUBT if self.unseen.exists() else PICTURE
        try:
            b, ready, changed, chances = bootlogo.Boot(self.s), None, False, 2  # ready: the copy that the driver there can write
            got = got or b.both()
            needed = bootlogo.doubtful(got, p.seen) and bootlogo.vague(*got[1])  # the second one may be all that still starts it
            if needed:
                self.doubt(got, p.seen)
            if needed or bootlogo.unsure(got):
                raise Problem("The place of its startup picture could not be read.")
            if not bootlogo.expected(got):
                raise bootlogo.Different("the program that starts it is a different one")
            if not any(bootlogo.right(*g) for g in got):
                if sum(map(bootlogo.works, got)) == 1:  # this must not end as if all was well
                    self.begun = ONE_LEFT
                    raise Problem("The startup picture could not be put in place.")
                raise bootlogo.Different("its place could not be read completely")
            while True:
                step = self.next(p, restore, got, changed)
                if not step:
                    self.unseen.unlink(missing_ok=True)
                    if not p.alone and bootlogo.modified(got[0][0]) and not bootlogo.doubtful(got, p.seen):
                        self.starts_with_ours(p)
                    break
                self.doubt(got, p.seen)
                if step == bootlogo.RESTART:
                    if not chances:
                        self.keeps_its_own(p)
                        continue
                    chances -= 1
                    p.seen = self.restart_to_check(got[0][0])
                    if p.seen is None:
                        self.begun = None
                        return False
                    self.doubt(got, p.seen)
                    b, ready = self.session_for(1, b, got), 1
                    continue
                copy, want = step
                for d in {d for d, bad in got if bootlogo.right(d, bad)}:
                    self.copies.keep_program(d)
                if ready != copy:
                    again(self.s)
                    self.s.close()
                    b, ready = self.session_for(copy, b, got), copy
                got, changed = self.write_copy(p, restore, b, got, copy, want), True
            if restore and bootlogo.ours(bootlogo.shown(got[0][0])):
                print("Nocturne's startup picture stays: there is no copy of the original one on this computer.")
            else:
                print("Its startup picture is in place." if changed else "Its startup picture is right.")
        except bootlogo.Different as e:
            print(f"Its startup picture stays: {e}.")
        except BaseException:
            if self.s.h:
                end_loader(self.s, False)
            self.s.close()
            raise
        self.begun = None
        return True

    def doubt(self, got, seen):
        """While it is not known whether the player starts with what is in its first copy, any restart may be the last one that the
        computer sees. Whatever happens then, the next run has to know that, and the person what to do. got: what both copies are, or
        will be in a moment"""
        unsure = bootlogo.doubtful(got, seen, self.unseen.exists())
        if unsure:
            parts.save(self.unseen, b"")
        else:
            self.unseen.unlink(missing_ok=True)
        if self.arrived:
            self.begun = DOUBT if unsure else PICTURE
        else:  # settle() and way_back() come before the system: closing() says how that is
            self.begun = RESCUE if unsure else None

    def write_copy(self, p, restore, b, got, copy, want):
        """Writes one copy of the boot program. Returns what both are then. b: a session's, with the driver for it.

        The player takes the first copy as soon as the sum of that is right, whatever is in it. So from the first byte on nothing may
        restart the player before it is certain what it would start with, byte for byte. A copy that is not kept as it was written gets
        a wrong sum in the end: then the player takes the other one, but still the picture of the first. So that gets the other one's."""
        seen, p.seen, other = p.seen, p.seen and copy == 1, got[1 - copy]
        then = [(want, []) if i == copy else g for i, g in enumerate(got)]
        known = [want] + [other[0]] * bootlogo.works(other)  # it may start with these, and with what is there now if that has run
        if bootlogo.works(got[copy]) and not bootlogo.doubtful(got, seen):
            known.append(got[copy][0])
        if not self.s.written:
            restarts = self.next(p, restore, then, True) == bootlogo.RESTART
            light_once(self.s, self.skip, 0.99 if copy else 0.97, restarts)
            self.preflight(b)  # if that does not work, nothing has been written yet
        if bootlogo.doubtful(then, p.seen):
            self.doubt(then, p.seen)
        print(f"Startup picture, copy {copy + 1} of 2: do not unplug the player.")
        with undisturbed():
            self.s.written = True
            if not copy:
                self.s.hold(True)
                self.waits = True
            for data in want, bootlogo.spoiled(want if copy or not bootlogo.works(other) else other[0]):
                kept = any(put(self.s, b, copy, data) for _ in range(TRIES))
                whole = bootlogo.vague(*other) or bootlogo.arrived(b, 1 - copy, other[0])
                sure = bootlogo.startable(b, known) and self.preflight(b)
                if kept and sure or not whole:
                    break
            if sure and not copy:
                self.s.hold(False)
                self.waits = False
        if kept and sure and whole and data == want:
            return then
        now = [b.both()[i] if i == copy else g for i, g in enumerate(got)]
        if self.waits:
            raise Unfit("The player does not keep the program that starts it.", boot=now)
        self.doubt(now, seen and now[0] == got[0])
        raise Problem("The startup picture was not kept correctly.")

    def preflight(self, b):
        """For developers who have the maker's programs that come before this one: NOCTURNE_PREFLIGHT names a program that has an emulator start
        what is on the player now, before the player does. It gets both copies as files, as they were just read, and that of Nocturne's own
        program if this command puts one there. Its last line begins with YES or NO."""
        tool, net = os.environ.get("NOCTURNE_PREFLIGHT"), self.command == "install" and (self.net or bootlogo.RELEASED and "final")
        if not tool:
            return True
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp, f"copy{i + 1}.bin") for i in range(2)]
            for i, f in enumerate(files):
                f.write_bytes(b.read(i)[0])
            files += [bootlogo.ROOT / "os/boot" / bootlogo.NETS[net]] if net else []
            said = subprocess.run([sys.executable, tool, *files], capture_output=True, text=True, start_new_session=True)
        last = (said.stdout.strip().splitlines() or [""])[-1]
        if not last.startswith(("YES", "NO")):
            raise Problem(f"{tool} does not work: {said.stderr.strip()[-300:]}")
        print(said.stdout.strip())
        return last.startswith("YES")

    def only(self, b, copy):
        """The kit with a driver ("one.bin") that can write this copy of the boot program and nothing else"""
        return dict(self.kit, **{"one.bin": bootlogo.locked(self.kit["write.bin"], b.blocks[copy])})

    def settle(self, p, step):
        """A run has left the player waiting, as it was not certain what is in the first copy of the boot program. Before anything else, and
        above all before any restart, that copy gets what is in the second one: with that the player has run."""
        if step is None:
            raise Problem("An installation on this player has not been finished.")
        print("The player has been waiting since the last time. That is put right first.")
        b = bootlogo.Boot(self.s)
        (first, _), second = b.both()
        if not bootlogo.right(*second):
            raise Problem("The place of its startup picture could not be read.")
        self.begun = PICTURE if self.arrived else None
        self.write_copy(p, False, b, [(first, [(0, bootlogo.CHANGES)]), second], 0, second[0])
        again(self.s)
        self.s.close()
        self.s, self.begun = begin(self.kit, "read.bin", 15), None

    def way_back(self, p, restore):
        """The player has got Nocturne's own program, was not seen starting with it, and now waits for the computer. Perhaps it never
        starts with that program. So before anything else, and above all before any restart, it gets the maker's again."""
        if not self.unseen.exists() or p.seen:
            return
        if not bootlogo.unsure(p.boot):  # else it may be that program, and then no system may be written: the player could not start to finish that
            if not bootlogo.expected(p.boot) or not bootlogo.doubtful(p.boot, p.seen, True):
                return
        self.begun, b = RESCUE, bootlogo.Boot(self.s)
        if not any(bootlogo.right(*g) for g in p.boot):
            if self.whole is False or self.changing or self.copies.notes():  # it cannot start, or perhaps not, whatever is there: that says more
                self.begun = None
            raise Problem("The place of its startup picture could not be read.")
        self.keeps_its_own(p)
        want, (_, second) = self.wanted(p, p.boot, restore), p.boot
        for copy in ([] if bootlogo.works(second) or bootlogo.vague(*second) else [1]) + [0]:  # the second one only if it is damaged for certain
            self.s.load(self.only(b, copy), "one.bin")
            p.boot = self.write_copy(p, restore, bootlogo.Boot(self.s), p.boot, copy, want[copy])
        self.unseen.unlink(missing_ok=True)
        again(self.s)
        self.s.close()
        self.s, self.begun = begin(self.kit, "read.bin", 15), None

    def keeps_its_own(self, p):
        """It was not seen starting with Nocturne's startup program, and works with the one that it came with. From now on this computer never gives it the
        other one by itself, wherever this or a later run breaks off. That takes the person's word, which is good for one try"""
        if p.alone:
            return
        print(ALONE)
        if self.command == "install":
            print(ONCE_MORE)
        p.alone, self.once_more = True, False
        if not self.has_its_own(p):
            parts.save(self.its_own, b"".join([*self.with_their_own(), p.head]))

    def with_their_own(self):
        """The first sector of the system of each player that works with the startup program that it came with"""
        data = self.its_own.read_bytes() if self.its_own.exists() else b""
        return [data[i:i + SEC] for i in range(0, len(data) - SEC + 1, SEC)]

    def has_its_own(self, p):
        return any(of_one(head, p.head) for head in self.with_their_own())

    def starts_with_ours(self, p):
        """It was seen starting with Nocturne's startup program: whatever was noted about it before is over"""
        others = [head for head in self.with_their_own() if not of_one(head, p.head)]
        if others:
            parts.save(self.its_own, b"".join(others))
        else:
            self.its_own.unlink(missing_ok=True)

    def session_for(self, copy, b, got):
        """A session with the driver that can write only this copy of the boot program. b, got: what is known of the player"""
        self.s = begin(self.only(b, copy), "one.bin", 15, at_once=True)
        now = bootlogo.Boot(self.s)
        if (now.blocks, now.order) != (b.blocks, b.order):
            raise Problem(OTHER)
        the_same(lambda: now.read(1 - copy), got[1 - copy])
        return now

    @staticmethod
    def took_first(first):
        """Nocturne runs. Did the player start with what is in the first copy? Only Nocturne's final startup program says so: at the end of a
        start it leaves a number there and the same with every bit turned round. After a start with the second copy there are still the two
        zeros of end_loader(). None: no answer yet"""
        if not bootlogo.colourful(first):
            return True
        u = opened(RUNNING)
        try:
            one, other = u.words(COUNT, 2) if u else (0, 0)
            return one ^ other == 0xFFFFFFFF if u else None
        except NoReply:
            return None
        finally:
            if u:
                u.close()

    def restart_to_check(self, first):
        """The player starts as it will from now on. first: what is in the first copy. True: it has been seen running with that. False: it
        waits for the computer instead, or has taken the second copy. None: it did not come back."""
        self.hand_over()
        print(CHECKING)
        if not self.s.restart():
            print("The player does not restart by itself. " + HOLD)
            gone(300)
        end, hint = time.time() + BACK, time.time() + 15
        while time.time() < end:
            mode = plugged()
            took = self.took_first(first) if mode == RUNNING else mode == NORMAL or None
            if took is not None:
                print(SEEN if took else SECOND)
                return took
            if mode == RECOVERY:
                return False
            if hint and time.time() > hint:
                print(UNSEEN)
                hint = None
            time.sleep(0.3)
        print(LATER)
        return None

    def hand_over(self):
        """The new system finds the settings of the old one, and the time. Without them it starts as new, and asks for the time when it
        needs it."""
        if self.handed:
            return
        try:
            registers = screen.Registers(self.s)
            if kept.carry_over(registers):
                print("The player keeps its settings.")
            if clock.set_clock(registers):
                print("The player's clock is set.")
            self.handed = True
        except Problem:
            pass

    def finished(self, restore):
        """Everything is right: whatever goes wrong now is no problem of the installation."""
        s, first = self.s, not self.handed
        try:
            if s.screen:
                s.screen.show("done", 1)
            self.skip.unlink(missing_ok=True)
            self.hand_over()
            gone_by_itself = s.restart()
        except (Problem, KeyboardInterrupt):
            gone_by_itself = False
        if gone_by_itself:
            print(f"The player restarts now, and {'its original system' if restore else 'Nocturne'} starts. " +
                  ("The first start takes longer. " if first else "") + "You can unplug it.")
        else:
            print("The player does not restart by itself. " + HOLD + " Then switch it on.")


def run(home, restore, version, package=None, loader=None, net=None, once_more=False):
    """Returns whether all is done"""
    job = Job(home, version, package, loader, net, "restore" if restore else "install", once_more)
    if not restore:
        job.build()
    return job.run(lambda hint: job.transfer(restore, hint))


def check(home, version, package=None):
    """Returns whether there is something to install"""
    job = Job(home, version, package, command="check").build()
    return job.run(job.examine)


def light_once(s, skip, part, restarts):
    """One picture. Nothing is drawn while and after this area is written. restarts: after that the player restarts to be checked"""
    if s.screen or broken_off(skip) < 2:
        light(s, skip)
        if restarts:
            s.screen.restarting()
        else:
            s.screen.show("logo", part)
        s.screen = None
        skip.unlink(missing_ok=True)


def stopped(s, skip):
    """The screen was not at fault if it still works."""
    try:
        s.screen.show("stopped", 0)
        skip.unlink(missing_ok=True)
    except Problem:
        pass
