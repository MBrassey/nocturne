#!/usr/bin/env python3
"""The drives of a real player, for developers: what a computer finds while "Copy files" is open on it (os/src/usbapp.c,
os/src/usbdisk.c), whether it survives everything that computers do, and how fast it is.

  drivetest.py                   reads only
  drivetest.py write             also copies files into a folder of its own, on each drive that can be written, and deletes them again
  drivetest.py [write] NAME...   only the tests that have this in their names, such as "given up" "broken off"

The player is on, with Nocturne, at a computer with Linux. Nobody has to press anything: the buttons are pressed over USB. It takes
a few minutes. No window should show the player's drives meanwhile. At the end the player is back in its menus."""
import ctypes
import hashlib
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import flash
import livetest
import player
import usbtest
from livetest import check
from usb import RUNNING, NoReply, Problem, eject, shows, version
from usbtest import IN, OUT, SILENT, STALL, Failed, Talk

sys.path.insert(0, str(player.ROOT / "sim"))
from rows import MAIN, ROW, names  # noqa: E402: where the settings are

DEVICE = bytes.fromhex("1201 0002 000000 40 d610 0111")  # then the version, and which names it has
CONFIG = "0902 2000 0101 00c0fa 0904 0000 0208 0650 00 0705 8102 {0} 00 0705 0202 {0} 00"
MB, UNITS = 1 << 20, ("built-in storage", "card")
LONG = 3  # s. A bus reset takes half a second; if the player does not hear the first request after it, it takes most of a minute.
N = 100  # how much is read, and how often things are done
FOLDER = "Nocturne test"
TESTS = ("what it says about itself", "the two drives", "small commands", *(f"{x}: {y}" for x in UNITS for y in ("speed", "places", "refused")),
         "the player answers while it reads", "lengths that do not agree", "cleared halts", "nonsense", "broken off", "begun afresh",
         "requests that are given up", "the system finds them", *(f"{x}: files are {y}" for x in UNITS for y in ("read", "written")), "ejected")


class Cable(usbtest.Cable):
    mode, drives = RUNNING, True
    looks = staticmethod(lambda: usbtest.looks("Player"))

    def give_back(self):
        """The system has the drives again."""
        if self.h:
            self.l.libusb_release_interface(self.h, self.iface)
            self.l.libusb_attach_kernel_driver(self.h, self.iface)
            self.l.libusb_close(self.h)
            self.h = None


def until(what, secs):
    """How long it took, or None"""
    t = time.time()
    while time.time() - t < secs:
        if what():
            return time.time() - t
        time.sleep(0.05)
    return None


# ---------- the way there and back ----------

def choose(u, place, key):
    """Highlights the entry with this number, and opens it."""
    for _ in range(20):
        if u.state()["sel"] == place:
            break
        u.key(key)
        time.sleep(0.3)
    else:
        raise Problem(f"entry {place} cannot be reached on screen {u.state()['screen']}")
    u.key("play")
    time.sleep(0.6)


def opened(u):
    """Settings, Storage, Copy files. Returns the player as it is found then."""
    row = ROW["copy"]
    livetest.home(u)
    choose(u, names(MAIN, "H").index("SETTINGS"), "next")
    choose(u, row.tile, "next")
    choose(u, int(row), "down")
    t = until(lambda: shows() == 2, 10)
    if t is None and u.state()["screen"] != 12:
        raise Problem(f"the program does not open: screen {u.state()['screen']}")
    u.close()
    if not check("the player shows its drives", t is not None, "" if t is None else f"after {t:.1f} s"):
        raise Problem("the drives do not appear")
    u, _ = livetest.found(10)
    return u


def left(u, wrote):
    """Back to the menus"""
    began, t = time.time(), None
    for keys in ("back",), ("down", "play"), ("back",), ("down", "play"):  # the second: "Stop anyway", if a computer still seems to use it
        try:
            for k in keys:
                u.key(k)
                time.sleep(0.4)
        except NoReply:  # it is on its way
            pass
        if until(lambda: shows() == 1, 3) is not None:
            t = time.time() - began
            break
    if not check("Back ends it, and the player is at the cable as before", t is not None, "" if t is None else f"after {t:.1f} s"):
        return
    u.close()
    u, _ = livetest.found(10)
    time.sleep(3)
    s = u.state()
    check("  it shows " + ("Music" if wrote else "Settings"), s["screen"] == (1 if wrote else 6), f"screen {s['screen']}, storages {s['mount']:#x}")
    livetest.home(u)
    player.report(u)
    u.close()


# ---------- what is tried ----------

class Drives(Talk):
    def __init__(self, cable, u):
        super().__init__(cable)
        self.u, self.size, self.block, self.locked, self.known = u, [0, 0], [512, 512], [1, 1], {}

    def reason(self, unit):
        """Why the last command was refused"""
        s = self.command(bytes((3, 0, 0, 0, 18, 0)), size=18, unit=unit)[0]
        return s[2], s[12]

    def sure(self, cdb, size=0, unit=0, out=None):
        """A command that has to work"""
        data, bad, rest = self.command(bytes(cdb), out, size, unit)
        if bad or rest:
            raise Failed(f"command {bytes(cdb).hex()}: status {bad}, {rest} missing" + (f", reason {self.reason(unit)}" if bad == 1 else ""))
        return data

    def refuses(self, cdb, why, size=0, unit=0, out=None):
        """One that has to be refused, for this reason"""
        _, bad, rest = self.command(bytes(cdb), out, size, unit)
        said = self.reason(unit) if bad == 1 else ()
        if said != why or rest != (len(out) if out else size):
            raise Failed(f"command {bytes(cdb).hex()}: status {bad}, reason {said}, {rest} missing")

    def read(self, unit, at, size):
        """at, size: in bytes"""
        b = self.block[unit]
        return self.sure(struct.pack(">BBIBHB", 0x28, 0, at // b, 0, size // b, 0), size, unit)

    def right(self, unit, at, data):
        """The same bytes as when they were read first"""
        for i in range(0, len(data), 65536):
            sum_ = zlib.crc32(data[i:i + 65536])
            if len(data) - i >= 65536 and self.known.setdefault((unit, at + i), sum_) != sum_:
                raise Failed(f"at {at + i} it reads something else than before")

    def fine(self):
        """Does it still work?"""
        self.sure(bytes(6))
        self.right(0, MB, self.read(0, MB, 65536))

    # ---- one after the other
    def who(self):
        out = []
        for unit, name in enumerate(UNITS):
            d = self.sure((0x12, 0, 0, 0, 36, 0), 36, unit)
            if d[:2] != b"\0\x80" or d[8:16] != b"Nocturne":
                raise Failed(f"the {name} says it is {d.hex()}")
            for _ in range(3):  # "there is a new card" may come first
                bad = self.command(bytes(6), unit=unit)[1]
                why = self.reason(unit) if bad else ()
                if why != (6, 0x28):
                    break
            if why == (2, 0x3A) and unit:
                out.append("no card")
                continue
            if bad:
                raise Failed(f"the {name} is not ready: {why}")
            last, self.block[unit] = struct.unpack(">2I", self.sure((0x25, *bytes(9)), 8, unit))
            self.size[unit] = (last + 1) * self.block[unit]
            self.locked[unit] = self.sure((0x1A, 0, 0x3F, 0, 4, 0), 4, unit)[2] >> 7
            out.append(f"{name}: {self.size[unit] / 1e9:.2f} GB in blocks of {self.block[unit]}, {'read only' if self.locked[unit] else 'can be written'}")
        if not self.size[0]:
            raise Failed("there is no built-in storage")
        return "; ".join(out)

    def small(self):
        t = self.c.now()
        for _ in range(5 * N):
            self.sure(bytes(6))
        return f"{(self.c.now() - t) / N * 2e5:.0f} us for one"

    def speeds(self, unit):
        out = []
        for piece in (65536, 4096, 16384, 122880, MB):  # Linux and Windows ask for 65536 to 122880, macOS for 1 MB
            total = min(piece * 256, N * MB // 4, self.size[unit] - MB) // piece * piece
            t, longest = self.c.now(), 0
            for at in range(MB, MB + total, piece):
                t1 = self.c.now()
                data = self.read(unit, at, piece)
                longest = max(longest, self.c.now() - t1)
                if piece % 65536 == 0:
                    self.right(unit, at, data)
            out.append(f"{piece}: {total / (self.c.now() - t) / 1e6:.2f} (at most {longest * 1000:.0f} ms)")
        return "MB/s in pieces of " + ", ".join(sorted(out, key=lambda x: int(x.split(":")[0])))

    def places(self, unit):
        rng, out, n = random.Random(3), [], N
        for size in 4096, 65536:
            at = [rng.randrange(self.size[unit] // size) * size for _ in range(n)]
            t = self.c.now()
            first = [zlib.crc32(self.read(unit, a, size)) for a in at]
            out.append(f"{size} bytes {(self.c.now() - t) / n * 1000:.1f} ms")
            rng.shuffle(order := list(range(n)))
            if any(zlib.crc32(self.read(unit, at[i], size)) != first[i] for i in order):
                raise Failed("the second time something else is read")
        return f"{n} anywhere, twice: " + ", ".join(out)

    def together(self, unit):
        """The player answers its own requests meanwhile."""
        def flow():
            t = self.c.now()
            for at in range(MB, MB + N * 65536, 65536):
                self.right(unit, at, self.read(unit, at, 65536))
            return N * 65536 / (self.c.now() - t) / 1e6
        speed, n = self.c.both(flow, self.u.state)
        return f"{n} looks into its memory while {speed:.2f} MB/s flowed"

    def refusals(self, unit):
        b, blocks, done = self.block[unit], self.size[unit] // self.block[unit], ["what nobody knows", "beyond the end"]
        for size, out in ((0, None), (36, None), (0, bytes(512)), (0, bytes(1000))):
            self.refuses((0xFE, *bytes(5)), (5, 0x20), size, unit, out)
        for at, n in (blocks, 1), (blocks - 1, 2), (0xFFFFFFFF, 1), (0, 65535 if blocks < 65535 else 0):
            if n:
                self.refuses(struct.pack(">BBIBHB", 0x28, 0, at, 0, n, 0), (5, 0x21), n * b, unit)
        if self.locked[unit]:
            for n in 1, 8, 128:
                self.refuses(struct.pack(">BBIBHB", 0x2A, 0, MB // b, 0, n, 0), (7, 0x27), 0, unit, bytes(n * b))
            done.append("writing")
        self.fine()
        return ", ".join(done)

    def disagree(self):
        """The computer expects more or less than the command gives."""
        b = self.block[0]
        for want, blocks in (4 * b, 1), (4 * b, 4), (65536 + 512, 65536 // b), (65536, 65536 // b + 1):
            data, bad, rest = self.command(struct.pack(">BBIBHB", 0x28, 0, MB // b, 0, blocks, 0), size=want)
            n = min(want, blocks * b)
            if len(data) != n or rest != want - n or bad != (2 if blocks * b > want else 0) or data[:65536] != self.read(0, MB, 65536)[:n]:
                raise Failed(f"{want} bytes expected, {blocks * b} in the command: {len(data)} came, status {bad}, {rest} missing")
        for want in 5, 36, 255:
            data, bad, rest = self.command(bytes((0x12, 0, 0, 0, want, 0)), size=want)
            if bad or len(data) != min(want, 36) or rest != want - len(data):
                raise Failed(f"{want} bytes about itself: {len(data)} came, status {bad}, {rest} missing")
        self.fine()
        return "more, less, and just as much"

    def nonsense(self):
        good = struct.pack("<4sIIBBB16s", b"USBC", 1, 0, 0, 0, 6, bytes(6))
        for what in (b"X" + good[1:], good[:30], good + b"\0", bytes(512), good[:14] + b"\0" + good[15:], good[:13] + b"\5" + good[14:]):
            self.c.move(OUT, what)
            for k in range(2):
                data, e = self.c.move(IN, size=512)
                if e != STALL:
                    raise Failed(f"{len(what)} bytes of nonsense, look {k + 1}: {data.hex()}", e)
                self.c.clear(IN)
            self.drive_reset()
            self.fine()
        return "halted until the drive is reset"

    def cleared(self):
        for k in range(6):
            for e in (IN, OUT):
                self.c.clear(e)
                if k % 2:
                    self.fine()
        return "halts that are not there"

    def back(self):
        """After a failure: does it still answer? It may also have gone off and on by itself, which takes it up to eight seconds."""
        try:
            self.drive_reset()
            self.fine()
            return
        except Problem:
            pass
        for x in self.c, self.u:
            x.close()
        t = until(lambda: shows() == 2, 15)
        print("      The player does not come back." if t is None else f"      The player is there again after {t:.1f} s.")
        if t is not None:
            time.sleep(2)
            self.c.take()
            self.u.open(RUNNING)
            self.who()

    def reset_by(self, reset, what):
        """Returns how long that took."""
        t = self.c.now()
        reset()
        t = self.c.now() - t
        if t > LONG:
            raise Failed(f"{what} took {t:.1f} s")
        return t

    def broken_off(self):
        """The computer changes its mind in the middle of something. Whatever comes next, short or long, has to be as always."""
        b, longest = self.block[0], 0
        ways = [(False, part) for part in (0, 512, 1024, 1536, 65536, 300032)]
        if self.locked[0]:  # what is sent for it goes nowhere
            ways += [(True, part) for part in (0, 512, 65536)]
        for k in range(max(2, N // 25)):
            for out, part in ways:
                for name, reset in ("the drive's reset", self.drive_reset), ("a bus reset", self.c.restart):
                    self.put(struct.pack(">BBIBHB", 0x2A if out else 0x28, 0, MB // b, 0, MB // b, 0), MB, out)
                    if part:
                        self.c.move(OUT, bytes(part)) if out else self.c.move(IN, size=part)
                    try:
                        longest = max(longest, self.reset_by(reset, "that"))
                        if k < 1:
                            stopped = [x for x in self.u.happened() if "all is stopped" in x][-1]
                            if " to=0 from=0 FIFO0=0 FIFO1=0 " not in stopped:
                                raise Failed(f"it was not stopped: {stopped}")
                        if k % 2:
                            self.right(0, MB, self.read(0, MB, 65536))
                        self.fine()
                    except Failed as e:
                        raise Failed(f"after {part} bytes {'to' if out else 'from'} the player and {name}, round {k + 1}: {e}")
        return f"by the drive's reset and by a bus reset, which took at most {longest:.1f} s"

    def resets(self):
        n, all_ = N // 3, []
        for k in range(n):
            all_.append(self.reset_by(self.c.restart, f"bus reset {k + 1}"))
            self.fine()
        return f"{n} times, {sum(all_) / n * 1000:.0f} ms each, at most {max(all_) * 1000:.0f} ms"

    def given_up(self, seed=5):
        """A program on the computer gives up on a request while the player still answers it. What is asked next gets its own answer, and what flows from the drives is right. But a command
        that comes just at such a moment may be something old (docs/dev/usb.md), and nothing tells: then the player wants it said once more, after a reset of the drive, as every computer
        does it by itself. That may only be a few."""
        n, rng, buf, more = [0, 0], random.Random(seed), ctypes.create_string_buffer(512), [0]

        def asks():
            r = self.c.l.libusb_control_transfer(self.c.h, 0xC0, 0x52, 0, 0x12, buf, 512, rng.randrange(1, 5))  # ms
            if r not in (512, SILENT):
                raise Failed("looking into its memory", r)
            n[r == SILENT] += 1
            if self.c.control(0x80, 6, 0x100, size=18)[:12] != DEVICE:
                raise Failed("the next request gets the answer to the one before")

        def once_more(f, *a):
            for tries in range(9):
                try:
                    if tries:
                        self.drive_reset()
                    return f(*a)
                except Failed as e:
                    if "refused" not in str(e) or tries == 8:
                        raise
                    more[0] += 1

        def flows():
            for at in range(MB, MB + N * 65536, 65536):
                self.right(0, at, once_more(self.read, 0, at, 65536))
        for _ in range(2 * N):
            asks()
            once_more(self.sure, bytes(6))
        rests = n[1]
        self.c.both(flows, asks)
        once_more(self.fine)
        if more[0] > 5 + n[1] // 20:
            raise Failed(f"{more[0]} commands had to be said once more, with {n[1]} requests that were given up")
        return (f"{rests} times while nothing flowed, and {n[1] - rests} times while it was read; {n[0]} times the answer was faster, "
                f"and {more[0]} commands had to be said once more")

    def ejected(self):
        for unit in 0, 1:
            if self.size[unit]:
                self.sure((0x1E, *bytes(5)), unit=unit)
                self.sure((0x1B, 0, 0, 0, 2, 0), unit=unit)
                self.refuses(bytes(6), (2, 0x3A), unit=unit)
        self.sure((0x1B, 0, 0, 0, 3, 0))  # in again, and out
        self.fine()
        self.sure((0x1B, 0, 0, 0, 2, 0))
        return "and taken in again"


def described(c):
    get = lambda what, size=255, index=0: c.control(0x80, 6, what, index, size=size)
    d, high = get(0x100, 64), (c.looks() or {}).get("speed", "480") == "480"
    ends = [CONFIG.format(x) for x in ("0002", "4000")]
    if d[:12] != DEVICE or d[14:] != b"\1\2\3\1" or get(0x200).hex() != ends[not high].replace(" ", ""):
        raise Failed(f"{d.hex(' ')}; {get(0x200).hex(' ')}")
    if high and (get(0x700).hex() != ends[1].replace(" ", "").replace("0902", "0907", 1) or len(get(0x600)) != 10):
        raise Failed("what it says about the slower speed")
    told = [get(0x300 | i, 255, 0x409)[2:].decode("utf-16le") for i in (1, 2, 3)]
    if told[:2] != ["Nocturne", "Player"] or len(told[2]) != 16 or c.control(0xA1, 0xFE, size=1) != b"\1":
        raise Failed(str(told))
    return f"{'480' if high else '12'} Mbit/s, version {version()}"


def last_events(u):
    """What happened at the drives, and the program's own variables"""
    try:
        print("\n".join("      " + x for x in u.happened() or ["The player has no list of what happened at its drives."]))
        variables(u)
    except Problem as e:
        print(f"      {e}")


def one_of_them(u, name, f, *a):
    """One of the tests. The others go on if it fails."""
    t = time.time()
    try:
        before = u.troubles()
        r = f(*a)
        t = f"{time.time() - t:.1f} s"
        freed, again = (now - x for now, x in zip(u.troubles(), before))
    except (Problem, LookupError, ValueError, struct.error, OSError) as e:
        check(name, False, f"{e or type(e).__name__}")
        last_events(u)
        return False
    check(name, True, f"{r}  ({t})" + (f"; the player freed its DMA {freed} times" if freed else "") + (f"; {again} times it told the computer to begin again" if again else ""))
    return True


# ---------- as the system uses them ----------

def seen(c, d):
    """What the computer's own driver makes of it"""
    want = {i: d.size[i] // 512 for i in (0, 1)}
    fits = lambda s: s and len(s["drives"]) == 2 and all(s["drives"][i][1] == want[i] for i in want)
    t = until(lambda: fits(c.looks()), 20)
    s = c.looks()
    if t is None:
        raise Failed(f"expected {want}, but there is {s}")
    if any(want[i] and s["drives"][i][2] != d.locked[i] for i in want):
        raise Failed(f"read only or not: {s['drives']}")
    return f"after {t:.1f} s: {s['drives']}"


def mounted(name):
    """Where the system has this drive, or its first partition. It is mounted if nobody has done that."""
    parts = sorted(p.name for p in Path(f"/sys/block/{name}").glob(name + "*")) or [name]
    dev = f"/dev/{parts[0]}"
    for k in range(20):
        for line in Path("/proc/mounts").read_text().splitlines():
            if line.split()[0] == dev:
                return dev, Path(re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), line.split()[1]))
        if k % 5 == 4:
            subprocess.run(["udisksctl", "mount", "-b", dev, "--no-user-interaction"], capture_output=True)
        time.sleep(0.3)
    raise Problem(f"{dev} cannot be mounted here")


def forget(path):
    """The computer reads it from the drive the next time, not from its own memory."""
    with open(path, "rb") as f:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def sum_of(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha1").hexdigest() if sys.version_info >= (3, 11) else hashlib.sha1(f.read()).hexdigest()


def files_read(name, most=100 * MB):
    """Files from the player, twice"""
    _, at = mounted(name)
    files, n = [], 0
    for p in sorted(p for p in at.rglob("*") if p.is_file()):
        if n < most:
            files.append(p)
            n += p.stat().st_size
    for p in files:
        forget(p)
    t = time.time()
    first = {p: sum_of(p) for p in files}
    t = time.time() - t
    for p in files:
        forget(p)
    wrong = [p.name for p in files if sum_of(p) != first[p]]
    if wrong:
        raise Problem(f"the second time these are different: {len(wrong)} of {len(files)}")
    return f"{len(files)} files, {n / 1e6:.1f} MB with {n / max(t, 0.01) / 1e6:.2f} MB/s, and once more with the same contents"


def files_written(name):
    """Copies files, takes the drive out of the system and in again, compares, deletes."""
    dev, at = mounted(name)
    free, rng = os.statvfs(at), random.Random(7)
    room = min(free.f_bavail * free.f_bsize // 3, 160 * MB)
    if room < 20 * MB:
        raise Problem("too little room")
    sizes = [("Empty", 0), ("One byte.txt", 1), ("A sector.bin", 512), ("A sector and more.bin", 513), ("Lied Ä ö 漢字 é.mp3", 3_000_001)]
    sizes += [(f"Small/{i:03}.txt", rng.randrange(1, 9000)) for i in range(120)] + [(f"Songs/{i:02} Song.mp3", rng.randrange(2_000_000, 5_000_000)) for i in range(4)]
    sizes += [("Large.bin", room - sum(n for _, n in sizes))]
    files, folder = {k: rng.randbytes(n) for k, n in sizes}, at / FOLDER
    subprocess.run(["rm", "-rf", "--", folder], check=True)
    free = os.statvfs(at).f_bavail
    t = time.time()
    for k, data in files.items():
        (folder / k).parent.mkdir(parents=True, exist_ok=True)
        (folder / k).write_bytes(data)
    subprocess.run(["sync", "-f", folder], check=True)
    t = time.time() - t
    for again in 0, 1:
        subprocess.run(["udisksctl", "unmount", "-b", dev, "--no-user-interaction"], check=True, capture_output=True)
        _, at = mounted(name)
        folder = at / FOLDER
        if not again:
            t2 = time.time()
            wrong = [k for k, data in files.items() if (folder / k).read_bytes() != data]
            t2 = time.time() - t2
            subprocess.run(["rm", "-rf", "--", folder], check=True)
    n = sum(map(len, files.values()))
    if wrong:
        raise Problem(f"not as they were sent: {wrong[:9]}")
    if folder.exists() or os.statvfs(at).f_bavail < free:
        raise Problem("they are not deleted")
    return f"{len(files)} files, {n / 1e6:.0f} MB written with {n / t / 1e6:.2f} MB/s, read with {n / t2 / 1e6:.2f} MB/s, all as sent, deleted"


# ---------- all of it ----------

def symbols():
    """[(address, size, name)] of the program's variables in the system built here. Other programs have theirs at the same place."""
    if not shutil.which("arm-none-eabi-nm"):
        return []
    r = subprocess.run(["arm-none-eabi-nm", "-nSl", player.ROOT / "os/a02os.elf"], capture_output=True, text=True)
    return [(int(x[1], 16), int(x[2], 16), x[3]) for x in re.finditer(r"^(\w+) (\w+) [bB] (\S+)\t.*/usb(?:disk|app)\.c:", r.stdout, re.M)]


# What is under way, as it lies in `u` of usbdisk.c. Behind it are the pipes
UNDER_WAY = "<6B2x4I7Bx9IIBB2x"
ITS_NAMES = ("phase unit status halt late sure at n waste moved lent all_sure wedged epoch stands asks spoken came came_t last_t rests look_t gap card_t turns own_t "
             "reader_at reader_unit reader_times").split()


def variables(u):
    """What the program has in mind. It only means something if the player runs the system built here."""
    for at, n, name in symbols():
        b = u.peek(at, n)
        if name == "u":
            size = struct.calcsize(UNDER_WAY)
            print("\n".join(f"      {x}: {value:x}" for x, value in zip(ITS_NAMES, struct.unpack(UNDER_WAY, b[:size]))))
            b, name = b[size:], "pipes"
        print(f"      {at:06x} {name}: " + (" ".join(f"{x:x}" for x in struct.unpack(f"<{len(b) // 4}I", b)) if len(b) % 4 == 0 else f"{int.from_bytes(b, 'little'):x}"))


def chosen(words):
    """The tests with one of these in their names, or all, and what those need"""
    out = {x for x in TESTS if not words or any(w in x for w in words)}
    return out | {"the two drives"} | {"the system finds them" for x in out if ": files" in x}


def tests(u, write, names):
    """Returns whether something was written"""
    c, wrote = Cable(), False

    def group(name, f, *a):
        return name not in names or one_of_them(u, name, f, *a)
    assert names <= set(TESTS)
    check("the running system still answers", u.state()["screen"] == 12, f"version {version()}")
    d = Drives(c, u)
    c.take()
    try:
        group("what it says about itself", described, c)
        if not group("the two drives", d.who):
            return
        group("small commands", d.small)
        for unit in (i for i in (0, 1) if d.size[i]):
            group(f"{UNITS[unit]}: speed", d.speeds, unit)
            group(f"{UNITS[unit]}: places", d.places, unit)
            group(f"{UNITS[unit]}: refused", d.refusals, unit)
        group("the player answers while it reads", d.together, 0)
        group("lengths that do not agree", d.disagree)
        group("cleared halts", d.cleared)
        group("nonsense", d.nonsense)
        for name, f in ("broken off", d.broken_off), ("begun afresh", d.resets), ("requests that are given up", d.given_up):
            if not group(name, f):
                d.back()
        c.give_back()
        if "the system finds them" in names and group("the system finds them", seen, c, d) and files_read:
            time.sleep(2)
            for i in (i for i in (0, 1) if d.size[i]):
                name, writes = c.looks()["drives"][i][0], f"{UNITS[i]}: files are written"
                group(f"{UNITS[i]}: files are read", files_read, name)
                if write and not d.locked[i] and writes in names:
                    wrote = group(writes, files_written, name) or wrote
            eject()
        c.take()
        group("ejected", d.ejected)
    finally:
        c.close()
    return wrote


def main(a):
    write, words = "write" in a, [x for x in a if x != "write"]
    can = [x for x in TESTS if write or "written" not in x]
    if any(not any(w in x for x in can) for w in words):
        print(__doc__ + "\n\nThe tests: " + "; ".join(can))
        return 2
    u, _ = livetest.found(60)
    if shows() == 1:
        livetest.settled(u)
        print(f"Nocturne {version()}, {livetest.speed(u)} Mbit/s")
        u = opened(u)
    wrote = False
    try:
        wrote = tests(u, write, chosen(words))
    except (Problem, NoReply) as e:
        check("the tests", False, str(e))
    u.close()
    u, _ = livetest.found(20)
    left(u, wrote)
    print(f"{sum(livetest.results)} of {len(livetest.results)} went well")
    if not all(livetest.results):
        print("What the computer noted:\n" + "\n".join("    " + x for x in usbtest.computer()[-60:]))
    return not all(livetest.results)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        sys.exit(flash.reason(e))
