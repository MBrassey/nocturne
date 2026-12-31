#!/usr/bin/env python3
"""Tries the USB controller of a real player, for developers: what a driver may rely on, and how fast it is.

  usbtest.py [FOLDER]        the whole test: two to four minutes
  usbtest.py stop [FOLDER]   only breaks off transfers to the computer, in many ways and at many places: about a minute
  usbtest.py reach [FOLDER]  only looks which memory the controller reads and writes: half a minute
  usbtest.py log [FOLDER]    only fetches what a run that broke off has left in the player's memory

The player has to be in USB recovery or in its original menus, connected to a computer with Linux. A small program
(os/boot/usbtest.c) goes into its memory and appears as a small drive that cannot be written. Nothing is written to the player's
storage or to a card. Some of the tests make the controller hang on purpose: then the program switches it off and on, or restarts
the player, is loaded again and goes on. Whatever happens, the player goes back to USB recovery by itself, at the latest after four
minutes; then its own system is started. FOLDER gets the log (~/.local/share/nocturne/player)."""
import array
import ctypes
import re
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import flash
import player
from usb import NORMAL, PRODUCTS, VENDOR, Problem, Usb, eject

PROGRAM = Path(__file__).resolve().parent.parent / "os/boot/usbtest.bin"
CODE, LIST, ROOM = 0x120000, 0x102000, 0x5000  # os/boot/usbtest.ld
OLD_DMA = 0xC01401C8
SECONDS = 240  # LIMIT in usbtest.c
IN, OUT = 0x81, 0x02
STALL, SILENT, GONE = -9, -7, -4  # libusb's names: PIPE, TIMEOUT, NO_DEVICE
ERRORS = {-1: "broken off", STALL: "refused", SILENT: "no answer in time", GONE: "the player is gone", -8: "more than asked for", -5: "not there"}
WAYS = "armed fifos half refuse toggles by_interrupt host_reg by_packet abort cure sends resets".split()
PROVEN = {"armed": 0, "fifos": 0x220626, "refuse": 4, "toggles": 1, "by_interrupt": 0, "by_packet": 1, "abort": 0x3B1, "cure": 0,
          "sends": 0x43B65, "resets": 0}  # as the original's disk program works; but it does not stop anything
SECTORS, DATA = 16384, 97  # the small drive; from DATA on its sectors carry their own numbers
STOPPING = {  # how the program may stop a transfer that waits for the computer: the digits, from the lowest on, are the steps in give_up()
    "it stays, and takes the next command": 0xF,
    "the older form's abort, until it stands, flags, FIFO emptied": 0x3BA7,
    "the older form's abort, channel off, flags, FIFO emptied": 0x3B17,
    "FIFO emptied, channel off, flags": 0xB13,
    "DMA off and on": 0x3B65,
    "DMA off, channel off, FIFO emptied, flags, DMA on": 0x6B315,
    "nothing left to do for it, until it stands, flags, FIFO emptied": 0x3BAD,
    "FIFO off, channel off, flags, FIFO on, emptied": 0x39B18,
    "only the start bit off, flags, FIFO emptied": 0x3B2,
    "channel off, a pause, flags, FIFO emptied": 0x3BE1,
    "channel off, flags, all FIFOs emptied": 0x4B1,
    "channel off, flags, packets counted afresh, FIFO emptied": 0x3CB1,
    "channel off, flags, FIFO not emptied": 0xB1,
    "channel off, flags, FIFO emptied": 0x3B1,  # known to be bad
    "the same, then the controller's own reset (it helps if this goes on with the drive's own reset)": 0x3B1,
}

NEW_START, MUTE = 1, 2  # what else happens at a bus reset: usbtest.c
BREAKING = {  # how it may stop one that is on its way to the computer: the steps in stop_sending()
    "DMA off and on, flags, both FIFOs emptied": 0x43B65,
    "DMA off, channel off, both FIFOs emptied, flags, DMA on": 0x6B4315,
    "thrown away until it ends, flags, both FIFOs emptied": 0x43BC,
    "channel off, flags, both FIFOs emptied": 0x43B1,  # these three are known to be bad: its start bit cannot be taken away
    "only the start bit off, flags, both FIFOs emptied": 0x43B2,
    "the older form's abort, until it stands, flags, both FIFOs emptied": 0x43BA7,
}


class Failed(Problem):
    def __init__(self, what, code=0):
        super().__init__(f"{what}: {ERRORS.get(code, code)}" if code else what)
        self.code = code


def words(count, f):
    return array.array("I", (f(i) & 0xFFFFFFFF for i in range(count))).tobytes()


def pattern(size, seed=0, made={}):
    """What the program sends and expects, as fill() makes it: pieces with the same contents"""
    if (size, seed) not in made:
        made[size, seed] = words((size + 3) // 4, lambda i: (i + seed) * 0x9E3779B1)[:size]
    return made[size, seed]


def flow(size, piece, seed=0):
    return (pattern(piece, seed) * (size // piece + 1))[:size]


# ---------- the player at the end of a real cable ----------

def looks(name="USB test"):
    """What the system knows about the test program, or another one with drives: its speed, and
    {number of the drive: (name, sectors, write protected)}"""
    for d in Path("/sys/bus/usb/devices").glob("*-*"):
        try:
            if (d / "idVendor").read_text().strip() != "10d6" or (d / "product").read_text().strip() != name:
                continue
            drives = {int(b.parent.parent.name.rsplit(":", 1)[1]): (b.name, int((b / "size").read_text()), int((b / "ro").read_text()))
                      for b in d.glob("*/host*/target*/*/block/*")}
            return {"speed": (d / "speed").read_text().strip(), "number": (d / "devnum").read_text().strip(), "drives": drives}
        except (OSError, ValueError):
            pass  # it is just coming or going
    return None


class Cable(Usb):
    """The test program over libusb. test_usbtest.py has a model with the same functions."""
    limit, mode = 2500, NORMAL  # ms; as what it shows up

    def __init__(self):
        super().__init__()
        p = ctypes.c_void_p
        self.l.libusb_open_device_with_vid_pid.restype = p
        self.l.libusb_open_device_with_vid_pid.argtypes = [p, ctypes.c_uint16, ctypes.c_uint16]
        self.l.libusb_clear_halt.argtypes = [p, ctypes.c_uint8]

    now, sleep, looks = staticmethod(time.monotonic), staticmethod(time.sleep), staticmethod(looks)

    @staticmethod
    def left():
        """The program has ended: the player is in USB recovery."""
        return flash.plugged() == "recovery"

    def take(self):
        """From the system's own driver"""
        end = self.now() + 15  # somebody may just be looking at the drive, and the permission may arrive later than the player
        while True:
            why = "The test program cannot be opened."
            try:
                eject()
                if self.open(self.mode):
                    return
            except Problem as e:
                why = str(e)
            if self.now() > end:
                raise Failed(why)
            self.sleep(0.2)

    def there(self):
        if not self.h:
            raise Failed("not connected", GONE)

    def control(self, kind, request, value=0, index=0, data=b"", size=0):
        """Also while the system's own driver has the player"""
        n = size if kind & 0x80 else len(data)
        buf = ctypes.create_string_buffer(data, max(n, 1))
        h = self.h or self.l.libusb_open_device_with_vid_pid(None, VENDOR, PRODUCTS[NORMAL])
        if not h:
            raise Failed("The test program cannot be opened.")
        r = self.l.libusb_control_transfer(h, kind, request, value, index, buf, n, self.limit)
        if not self.h:
            self.l.libusb_close(h)
        if r < 0:
            raise Failed(f"request {kind:02x} {request:02x} {value:04x} {index:04x} {n}", r)
        return buf.raw[:r]

    def move(self, endpoint, data=None, size=0, limit=None):
        """Returns what came, or how much went, and an error's number."""
        self.there()
        buf = ctypes.create_string_buffer(data, max(len(data), 1)) if data is not None else ctypes.create_string_buffer(size)
        done = ctypes.c_int()
        r = self.l.libusb_bulk_transfer(self.h, endpoint, buf, len(data) if data is not None else size, ctypes.byref(done), limit or self.limit)
        return (done.value if data is not None else buf.raw[:done.value]), r

    def clear(self, endpoint):
        self.there()
        r = self.l.libusb_clear_halt(self.h, endpoint)
        if r:
            raise Failed(f"clearing the halt of {endpoint:#x}", r)

    def restart(self):
        """A bus reset"""
        self.there()
        r = self.l.libusb_reset_device(self.h)
        if r:
            raise Failed("bus reset", r)

    def both(self, transfer, ask):
        """Asks again and again while the transfer is under way."""
        end, n, trouble = threading.Event(), [0], []

        def other():
            while not end.is_set() and not trouble:
                try:
                    ask()
                    n[0] += 1
                except Failed as e:
                    trouble.append(e)
        t = threading.Thread(target=other)
        t.start()
        try:
            r = transfer()
        finally:
            end.set()
            t.join()
        if trouble:
            raise trouble[0]
        return r, n[0]


# ---------- the list that the program keeps ----------

KINDS = "VALUE BUS SETUP COMMAND RESULT TROUBLE WAY PHASE FAULT END LOOK WRONG STREAM FREE STOPS".split()  # os/boot/usbtest.c
PHASES = {0: "started, inside exception {b}, active {c:#x}", 1: "computer or charger?", 2: "plugged in, as the original's disk program", 3: "plugged in, with the ROM's settings",
          4: "plugged in, as the ROM, 48 MHz", 8: "configured", 9: "plugged in again", 10: "the DMA hung: USB switched off and on", 11: "the DMA hung: the controller's own reset"}
TROUBLES = {1: "transfer failed, FIFO", 2: "transfer does not end, FIFO", 3: "control transfer", 4: "unknown interrupt", 5: "the reset of the controller does not end",
            6: "the FIFO does not get empty", 7: "the halt was not cleared", 8: "transfers by interrupt, moved", 9: "the waiting transfer does not end, left",
            10: "no command, bytes"}
ENDS = {0: "told to", 1: "time over", 2: "no computer", 3: "nothing happens any more", 4: "cable pulled out", 5: "the DMA does not come back"}


def told(raw):
    """The list as text"""
    if len(raw) < 16 or raw[:4] != b"USBT":
        return ["no list"]
    count, head, tail = struct.unpack_from("<3I", raw, 4)
    order = list(range(min(count, head)))
    if count > head:
        first = max(head, count - tail)
        if first > head:
            order.append(None)
        order += [head + (n - head) % tail for n in range(first, count)]
    out, values = [f"{count} lines"], []

    def flush():
        for i in range(0, len(values), 6):
            out.append("            " + "  ".join(values[i:i + 6]))
        values.clear()
    for i in order:
        if i is not None and 32 + 16 * i > len(raw):  # noted while the list was read
            continue
        if i is None:
            flush()
            out.append("  ... (more than there is room for)")
            continue
        t, what, a, b, c = struct.unpack_from("<IHHII", raw, 16 + 16 * i)
        kind = KINDS[what] if what < len(KINDS) else str(what)
        if kind == "VALUE":
            values.append(f"{b & 0xFFF if a else b:03x}={c:08x}")
            continue
        flush()
        if kind == "BUS" and a >> 15:
            text = f"  (the same {b} times more, up to {c / 1000:.3f} s)"
        elif kind == "BUS":
            names = [n for k, n in enumerate("reset suspend resume iso iso sent-empty got-empty dma dma-error idle supply".split()) if a >> k & 1]
            text = f"bus: {' '.join(names) or a}  control={b:x}  frame={c & 0x7FF} microframe={c >> 11 & 7} address={c >> 16:x}"
        elif kind == "SETUP":
            n, state = a & 0x3FF, a >> 10
            text = f"request {b & 255:02x} {b >> 8 & 255:02x} value={b >> 16:04x} index={c & 0xFFFF:04x} length={c >> 16}: " + (
                "refused" if n == 0x3FF else "failed" if n == 0x3FE else f"{n} bytes") + (f"  state={state:x}" if state != 1 else "")
        elif kind == "COMMAND":
            text = f"command {a & 255:02x}{f' ({a >> 8:x})' if a >> 8 else ''} {b:#x}, {c & 0xFFFFFFF} bytes" + (f", drive {c >> 28}" if c >> 28 else "")
        elif kind == "RESULT":
            text = f"  {b} bytes in {c} us" + (", refused" if a & 1 else "") + (", void" if a & 2 else "") + (", WRONG CONTENTS" if a & 4 else "")
        elif kind == "TROUBLE":
            text = f"TROUBLE: {TROUBLES.get(a, a)} {b:#x}, dma {c:#x}"
        elif kind == "WAY":
            text = f"way {WAYS[a]} = {b:#x}"
        elif kind == "PHASE":
            text = PHASES.get(a, str(a)).format(b=b, c=c) + (f"  control={b:x} line={c:x}" if a else "")
        elif kind == "FAULT":
            text = f"CRASH {a:#x}: {b:#x} {c:#x}  (exception, pc, lr; then cfsr, bfar; 0x200: hung at pc, lr; then psr, pending)"
        elif kind == "END":
            text = f"end: {ENDS.get(a, a)}; {b} interrupts, {c} commands"
        elif kind == "STREAM":
            text = f"  {c} bytes in pieces of {1 << (a & 255)} (way {a >> 8}) in {b} us: {c / max(b, 1):.2f} MB/s"
        elif kind == "FREE":
            text = f"  {a}% of the processor's time was free, {b} interrupts in {c} us"
        elif kind == "WRONG":
            text = f"  WRONG at {a:#x}: {b:08x}, should be {c:08x}"
        elif kind == "LOOK":
            text = f"  {a:03x}: {c:x} -> {b:x}"
        elif kind == "STOPS":
            text = (f"  {'stop' if a >> 1 == 255 else f'place {a >> 1}'}, {'after' if a & 1 else 'before'}: channel {b:x}, {c & 0x7FF} and {c >> 11 & 0x7FF} bytes in the FIFOs, "
                    f"empty {c >> 22 & 15:x}" + ", over" * (c >> 26 & 1))
        else:
            text = f"{kind} {a:#x} {b:#x} {c:#x}"
        out.append(f"{t / 1000:11.3f} {text}")
    flush()
    return out


# ---------- the tests ----------

class Talk:
    """Commands, as a system's driver sends them"""

    def __init__(self, cable):
        self.c, self.tag, self.halts = cable, 0, 0

    def put(self, cdb, size, away, unit=0):
        self.tag += 1
        n, e = self.c.move(OUT, struct.pack("<4sIIBBB16s", b"USBC", self.tag, size, 0 if away else 0x80, unit, len(cdb), cdb))
        if e or n != 31:
            raise Failed(f"command {cdb.hex()}", e or -1)

    def status(self, limit=None):
        st, e = self.c.move(IN, size=512, limit=limit)
        if e == STALL:
            self.halts += 1
            self.c.clear(IN)
            st, e = self.c.move(IN, size=512, limit=limit)
        if e or len(st) != 13:
            raise Failed(f"status, {len(st)} bytes", e)
        sign, tag, rest, bad = struct.unpack("<4sIIB", st)
        if sign != b"USBS" or tag != self.tag:
            raise Failed(f"status {st.hex()} for command {self.tag}")
        return bad, rest

    def command(self, cdb, out=None, size=0, unit=0, limit=None, pause=0):
        """Returns what came, the status and how much is missing. self.halts: how often it was refused on the way. pause: seconds
        before it asks for the status"""
        self.halts, data = 0, b""
        self.put(cdb, len(out) if out is not None else size, out is not None or not size, unit)
        if out:
            n, e = self.c.move(OUT, out, limit=limit)
            if e or n != len(out):
                raise Failed(f"command {cdb.hex()}: {n} of {len(out)} bytes sent", e)
        elif size:
            data, e = self.c.move(IN, size=size, limit=limit)
            if e == STALL:
                self.halts += 1
                self.c.clear(IN)
            elif e:
                raise Failed(f"command {cdb.hex()}: {len(data)} of {size} bytes came", e)
        if pause:
            self.c.sleep(pause)
        return data, *self.status(limit)

    def drive_reset(self):
        self.c.control(0x21, 0xFF)
        self.c.clear(IN)
        self.c.clear(OUT)


class Test(Talk):
    def __init__(self, cable, say, again):
        """say(text, raw=None): a line for the log. again(): waits for USB recovery and loads the program once more"""
        super().__init__(cable)
        self.say, self.again, self.loads = say, again, 1
        self.full, self.bad, self.good, self.number, self.can_stop = False, [], 0, None, []
        self.now_ways, self.want, self.start = dict(PROVEN), dict(PROVEN), cable.now()  # want: for the next test

    def quick(self, n=1, limit=None):
        """Does it still work?"""
        t = self.c.now()
        for _ in range(n):
            _, bad, rest = self.command(b"\xcc", size=11, limit=limit)
            if bad or rest:
                raise Failed(f"status {bad}, {rest} missing")
        return (self.c.now() - t) / n * 1e6

    def peek(self, at):
        return struct.unpack("<I", self.c.control(0xC0, 0x50, at & 0xFFFF, at >> 16, size=4))[0]

    def poke(self, at, value):
        self.c.control(0x40, 0x56, value & 0xFFFF, value >> 16)
        self.c.control(0x40, 0x57, at & 0xFFFF, at >> 16)

    def way(self, name, value):
        self.c.control(0x40, 0x56, value & 0xFFFF, value >> 16)
        self.c.control(0x40, 0x59, WAYS.index(name))

    def own(self, op, how=0, piece=65536, wait=0, value=0):
        return struct.pack(">BBBBI", op, how, piece.bit_length() - 1, wait, value)

    def ways(self, **new):
        """How the program works from now on"""
        old = dict(self.now_ways)

        def put(names):
            for name in names:
                if name in new and self.now_ways.get(name) != new[name]:
                    self.way(name, new[name])
                    self.now_ways[name] = new[name]
        put(("armed", "by_packet"))
        if old["armed"] != 0 or not old["by_packet"]:
            self.quick()  # a transfer may still wait: it takes this one, and need not be stopped
        put(WAYS)
        if old["fifos"] != self.now_ways["fifos"]:
            self.c.restart()  # they are set up when it is configured

    # ---- what is tried
    def requests(self, pieces):
        for n in (1, 63, 64, 65, 127, 128, 129, 512):
            if self.c.control(0xC0, 0x44, 5, pieces, size=n) != bytes((k * 7 + 5) & 255 for k in range(n)):
                raise Failed(f"an answer of {n} bytes is wrong")
        return "answers of 1 to 512 bytes"

    def refusals(self):
        done = []
        for kind, request, value, data, size in ((0x80, 6, 0x3EE, b"", 18), (0xC0, 0x7F, 0, b"", 8), (0x40, 0x7F, 0, b"", 0), (0x40, 0x7F, 0, bytes(8), 0),
                                                 (0x40, 0x7F, 0, bytes(100), 0), (0xC0, 0x7F, 0, b"", 0)):
            name = f"{kind:02x}, {len(data) or size} bytes"
            try:
                self.c.control(kind, request, value, data=data, size=size)
                raise Failed(f"{name}: not refused")
            except Failed as e:
                if e.code != STALL:
                    raise Failed(f"after {done}: {e}", e.code)
            try:
                if self.c.control(0x80, 0, size=2) != b"\0\0":
                    raise Failed("wrong answer")
            except Failed as e:
                raise Failed(f"after the refusal of {name} it does not answer the next one: {e}", e.code)
            done.append(name)
        return "refused, and the next one is answered: " + "; ".join(done)

    def reading(self):
        """As a computer reads files"""
        self.c.control(0x40, 0x4D, 1)
        self.command(bytes(6))  # "there is a new card"
        for at in range(DATA, DATA + 1024, 128):
            data, bad, rest = self.command(struct.pack(">BBIBHB", 0x28, 0, at, 0, 128, 0), size=65536)
            want = b"".join(words(128, lambda i: n * 0x9E3779B1 ^ i * 0x01000193) for n in range(at, at + 128))
            if bad or rest or data != want:
                raise Failed(f"sectors from {at} are wrong ({len(data)} bytes, status {bad})")
        self.c.control(0x40, 0x4D, 0)
        return "512 KB in 8 commands"

    def one(self, size, piece, out, how=0, wait=0, seed=0):
        """Returns seconds"""
        data = flow(size, piece, seed)
        cdb, limit = self.own(0xF1 if out else 0xF0, how, piece, wait, seed), 4000 + size // (200 if self.full else 2000) + wait * (size // piece)
        t = self.c.now()
        got, bad, rest = self.command(cdb, data, limit=limit) if out else self.command(cdb, size=size, limit=limit)
        t = self.c.now() - t
        name = f"{size} bytes {'to' if out else 'from'} the player in pieces of {piece}"
        if rest or not out and len(got) != size:
            raise Failed(f"{name}: {rest} are missing")
        if bad or not out and got != data:
            raise Failed(f"{name}: wrong contents")
        return t

    def lengths(self):
        sizes = (1, 2, 13, 31, 63, 64, 65, 511, 512, 513, 1023, 1024, 1025, 4097, 65535, 65536, 65537)
        by = self.now_ways["by_interrupt"]
        for n in sizes:
            for out in (False, True):
                self.one(n, 65536, out, 3 if by else 2, seed=n)
                self.one(n, 4096, out, 3 if by else 2, seed=n)
        return f"{len(sizes)} lengths from 1 to 65537 bytes, both ways"

    def speeds(self, by_interrupt=0, pieces=(512, 4096, 16384, 65536)):
        out = []
        for piece in pieces:
            size = min(piece * 64, 1 << 18) if self.full else min(piece * 256, 1 << 22)
            out.append(f"{piece}: " + " / ".join(f"{size / self.one(size, piece, o, by_interrupt) / 1e6:.2f}" for o in (False, True)))
        return "MB/s from / to the player in pieces of " + ", ".join(out)

    def small_pieces(self):
        """Is a packet closed at the end of each transfer? And can two transfers take one packet?"""
        self.halts, out = 0, []
        self.put(self.own(0xF0, 0, 256), 1024, False)
        while sum(out) < 1024 and len(out) < 9:
            data, e = self.c.move(IN, size=1024 - sum(out))
            if e:
                raise Failed(f"packets of {out}", e)
            out.append(len(data))
        self.status()
        self.one(2048, 256, True, 2)
        return f"four transfers of 256 bytes make packets of {out}; packets of 512 can be taken in two transfers"

    def longer(self):
        """Does a short packet end a transfer that could take more?"""
        for n, room in ((31, 512), (512, 512), (543, 4096), (100, 65536), (1, 512)):
            _, bad, rest = self.command(self.own(0xF3, value=room), bytes(n), limit=8000)
            if rest:
                raise Failed(f"a transfer of {room} does not end after {n} bytes")
        return "a short packet ends a transfer that could take more, and what is left can be read"

    def empty_packets(self):
        n, e = self.c.move(OUT, b"")
        self.quick()
        data, bad, rest = self.command(self.own(0xF2, 4, value=512), size=1024)
        if rest != 512 or len(data) != 512:
            raise Failed(f"from the player: {len(data)} bytes came, {rest} missing")
        self.quick()
        return f"to the player ({ERRORS.get(e, 'taken')}) and from it"

    def halting(self):
        """The status is sent when the computer has cleared the halt."""
        for done in (0, 13, 512, 1024, 1536):
            data, bad, rest = self.command(self.own(0xF2, 1, value=done), size=4096)
            if len(data) != done or rest != 4096 - done or bad or self.halts != 1:
                raise Failed(f"{done} bytes and a halt: {len(data)} came, {self.halts} halts, {rest} missing")
            self.quick()
        for size, out in ((36, None), (0, None), (0, bytes(1000)), (0, bytes(512))):
            _, bad, rest = self.command(b"\xfe", out, size)
            sense = self.command(struct.pack("6B", 3, 0, 0, 0, 18, 0), size=18)[0]
            if bad != 1 or rest != (size or len(out or b"")) or sense[2] != 5 or sense[12] != 0x20:
                raise Failed(f"unknown command: status {bad}, {rest} missing, reason {sense.hex()}")
        return "a halt after 0 to 1536 bytes, and unknown commands"

    def early_status(self):
        """The status is put in while the endpoint is halted. Does it arrive?"""
        out = []
        for done, wait, pause in ((0, 0, 0), (13, 0, 0), (13, 5, 0), (13, 1, 0.02), (512, 0, 0), (512, 1, 0.02), (1024, 0, 0)):
            name = f"{done} bytes" + (f", status {wait} ms after the halt" if wait else "") + (f", asked for {pause * 1000:.0f} ms later" if pause else "")
            try:
                data, bad, rest = self.command(self.own(0xF2, 3, wait=wait, value=done), size=4096, limit=300, pause=pause)
                self.quick(2, 300)
                out.append(f"{name}: yes")
            except Failed as e:
                out.append(f"{name}: no ({e})")
                self.recover()
        return "; ".join(out)

    def stopping(self):
        """Transfers that wait for the computer are stopped in every way. Notes those that work."""
        out, self.can_stop = [], []
        for n, (name, steps) in enumerate(STOPPING.items()):
            if self.loads > 3 or self.left() < 100:
                out.append("\n        the others are left out")
                break
            self.want.update(abort=steps, cure=int(n == len(STOPPING) - 1))
            done = 0
            try:
                self.ways(**self.want)
                self.poke(OLD_DMA, self.peek(OLD_DMA) & ~0x18)  # the one before may have left them set
                for part, reset in ((0, self.drive_reset), (0, self.drive_reset), (1024, self.drive_reset), (0, self.c.restart), (1024, self.c.restart)):
                    self.put(self.own(0xF1), 1 << 20, True)
                    if part:
                        self.c.move(OUT, bytes(part))
                    self.c.sleep(0.002)
                    reset()
                    self.quick(3, 400)
                    self.one(3000, 65536, True, 2, seed=part)
                    self.quick(1, 400)
                    done += 1
                self.can_stop.append(steps)
                out.append(f"\n        {steps:#07x} good: {name} ({self.peek(OLD_DMA):#x})")
            except Problem as e:
                out.append(f"\n        {steps:#07x} bad after {done} of 5: {name}: {e}")
                self.say(f"      {steps:#07x}: {name}: {e}")
                self.recover()
            self.fetch()
        return "".join(out)

    def cut(self, real):
        """A transfer to the computer is broken off: in the middle of a packet, and by the drive's reset and a bus reset while it waits. real: (bytes
        the computer has fetched before, how many microseconds late the program looks after a bus reset)"""
        for look in 0, 0, 1, 1:  # each time the other half of the double FIFO is the first
            _, bad, _ = self.command(self.own(0xF6, look, wait=24, value=28), pause=0.1)  # nothing may be fetched meanwhile
            if bad:
                raise Failed("it does not stop in the middle of a packet")
            self.quick(1, 1000)
            self.one(40000, 16384, False, seed=look)
        for part, late in real:
            self.ways(resets=late << 8)
            for reset in self.drive_reset, self.c.restart:
                self.put(self.own(0xF0, 0, 16384), 1 << 20, False)
                if part:
                    self.c.move(IN, size=part)
                t = self.c.now()
                reset()
                t = self.c.now() - t
                self.quick(2, 1000)
                self.one(40000, 16384, False, seed=part)
                if t > 3:
                    raise Failed(f"the computer needed {t:.0f} s for a reset")
        self.ways(resets=0)

    def stops(self):
        """What the list says about them. Begins a new list. Returns a sentence, and how many were none"""
        raw = self.listed()
        self.c.control(0x40, 0x4C)
        self.say(None, raw)
        rows = [struct.unpack_from("<IHHII", raw, at) for at in range(16, len(raw) - 15, 16)]
        after = [r for r in rows if r[1] == KINDS.index("STOPS") and r[2] & 1]
        works, left = sum(r[3] & 1 for r in after), sum(r[4] >> 22 & 3 != 3 or r[4] & 0x3FFFFF > 0 for r in after)
        return f"{len(after)} stops" + f", after {works} it was still at work" * (works > 0) + f", after {left} a FIFO was not empty" * (left > 0), works + left

    def breaking(self):
        """Transfers to the computer are stopped in every way. Then 20 times by the best one."""
        out, best = [], None
        for name, steps in BREAKING.items():
            if self.left() < 80:
                out.append("\n        the others are left out")
                break
            self.want["sends"], why = steps, ""
            try:
                self.ways(**self.want)
                self.cut(((0, 0), (512, 0), (1024, 3000), (1536, 0), (0, 500)))
            except Problem as e:
                why = f": {e}"
                self.say(f"      {name}{why}")
                self.recover()
            text, bad = self.stops()
            out.append(f"\n        {steps:#x} {'bad' if why or bad else 'good'}: {name}: {text}{why}")
            best = best or (None if why or bad else (name, steps))
        if not best:
            raise Failed("no way is good:" + "".join(out))
        self.want["sends"] = best[1]
        self.ways(**self.want)
        self.cut([(part, late) for late in (0, 100, 1000, 5000, 20000) for part in (0, 512, 1024, 1536)])
        text, bad = self.stops()
        if bad:
            raise Failed(f"{best[0]}: {text}" + "".join(out))
        return "".join(out) + f"\n        20 times more, {best[0]}: {text}\n       "

    def rescued(self, how):
        """If the DMA hangs after a bus reset all the same: how long is the player away for the computer?"""
        self.way("resets", how)
        self.put(self.own(0xF0, 0, 16384), 1 << 20, False)
        t, same = self.c.now(), "the same device"
        try:
            self.c.restart()
        except Failed as e:
            same = f"a new device ({e})"
            self.comeback(60)
        self.quick(2)
        return f"it answers after {self.c.now() - t:.1f} s: {same}"

    def clearing(self):
        """A computer may clear halts that are not there. The packets are counted afresh then, on both sides."""
        for k in range(4):
            for e in (IN, OUT):
                self.c.clear(e)
                self.quick(1 + k % 2)
        return "halts that are not there"

    def nonsense(self):
        good = struct.pack("<4sIIBBB16s", b"USBC", 1, 0, 0, 0, 6, bytes(6))
        for what in (b"X" + good[1:], good[:30], good + b"\0", bytes(512), good[:14] + b"\0" + good[15:]):
            self.c.move(OUT, what)
            for k in range(2):
                data, e = self.c.move(IN, size=512)
                if e != STALL:
                    raise Failed(f"{len(what)} bytes of nonsense, look {k + 1}: {data.hex()}", e)
                self.c.clear(IN)
            self.drive_reset()
            self.quick()
        return "halted until the drive is reset"

    def broken_off(self):
        """The computer changes its mind."""
        for out in (False, True):
            for part in (0, 512, 65536, 65636):
                for reset in (self.drive_reset, self.c.restart):
                    self.put(self.own(0xF1 if out else 0xF0), 1 << 20, out)
                    if part:
                        self.c.move(OUT, bytes(part)) if out else self.c.move(IN, size=(part + 511) // 512 * 512)
                    reset()
                    self.quick(2)
        return "in the middle of a transfer, both ways, by the drive's reset and by a bus reset"

    def slow_player(self):
        self.one(4 * 65536, 65536, False, 0, 250)
        self.one(4 * 65536, 65536, True, 0, 250)
        self.one(64 * 512, 512, True, 0, 5)
        return "the computer waits"

    def together(self):
        """Requests while data flows"""
        asks = []
        for out in (False, True):
            _, n = self.c.both(lambda: self.one(1 << 18 if self.full else 1 << 22, 16384, out), lambda: self.c.control(0x80, 0, size=2))
            asks.append(n)
        return f"{asks[0]} and {asks[1]} requests while data flowed"

    # ---- the order
    def proven(self):
        """Back to the original's ways, without any command"""
        for name, value in PROVEN.items():
            self.way(name, value)
        self.now_ways = dict(PROVEN)

    def arrived(self, seen):
        self.c.take()
        self.full, self.number = seen["speed"] == "12", seen["number"]
        self.now_ways["armed"] = None  # it may have given that up

    def comeback(self, secs=8):
        """The program switches USB off and on when the DMA hangs. Then it is another device for the computer."""
        self.c.close()
        end = self.c.now() + secs
        while self.c.now() < end:
            seen = self.c.looks()
            if seen and seen["number"] != self.number:
                self.arrived(self.appear(5))
                return self.proven()
            if self.c.left():
                raise Failed("it has gone to USB recovery")
            self.c.sleep(0.05)
        self.c.take()  # it was not away at all
        raise Failed("it does not come back")

    def away(self):
        """It has gone, or is about to go, if it does not even answer requests."""
        try:
            self.c.control(0x80, 0, size=2)
            return False
        except Failed:
            return True

    def recover(self):
        """Whatever has happened, the next test begins with a program that answers."""
        def afresh():
            self.proven()
            self.c.restart()
        steps = [("the drive's own reset", self.drive_reset), ("a bus reset", self.c.restart), ("the original's ways and a bus reset", afresh),
                 ("plugging in again", self.plug), ("waiting", lambda: self.c.sleep(5))]
        while steps and not self.c.left():
            for name, f in (steps.pop(0), ("the program has restarted USB", self.comeback)):
                try:
                    f()
                    self.quick(2, 1000)
                    self.say(f"      goes on: {name}")
                    return
                except Problem as e:
                    self.say(f"      no help: {name}: {e}")
                if self.c.left() or not self.away():
                    break
        if self.loads > 5 or self.left() < 60:
            raise Failed("The test program does not answer any more.")
        self.c.close()
        self.loads += 1
        self.again()
        self.arrived(self.appear(40))
        self.now_ways = dict(PROVEN)
        self.quick(2)
        self.say("      goes on: the program was loaded once more")

    def listed(self):
        """The list so far"""
        n = min(ROOM, 16 + 16 * self.peek(LIST + 4))
        try:
            return self.command(self.own(0xF4, value=LIST), size=n)[0]
        except Problem:
            return b"".join(self.c.control(0xC0, 0x50, LIST + i & 0xFFFF, LIST + i >> 16, size=64) for i in range(0, n, 64))

    def fetch(self):
        """The same, and begins a new one"""
        try:
            raw = self.listed()
            self.c.control(0x40, 0x4C)
        except Problem as e:
            self.say(f"      no list: {e}")
            return
        self.say(None, raw)

    def left(self):
        return SECONDS - (self.c.now() - self.start)

    def group(self, name, f, *a, **k):
        """One of the tests. The test goes on if it fails."""
        if self.left() < 25:
            return self.say(f"left out, no time: {name}")
        t = self.c.now()
        try:
            self.ways(**self.want)
            r = f(*a, **k)
        except (Problem, LookupError, ValueError, struct.error) as e:
            self.bad.append(name)
            self.say(f"BAD   {name}: {e or type(e).__name__}")
            self.recover()
            self.fetch()
            return False
        self.good += 1
        self.say(f"ok    {name}: {r}  ({self.c.now() - t:.1f} s)")
        self.fetch()
        return True

    def core(self, name, **ways):
        """What a driver has to do, in these ways. True if everything worked."""
        self.want = {**PROVEN, **ways}
        self.say(f"{name}: " + ", ".join(f"{k} {v:#x}" for k, v in self.want.items()))
        before = len(self.bad)
        for what, f, a in (("small commands", lambda: f"{self.quick(300):.0f} us for one", ()), ("lengths", self.lengths, ()), ("halts", self.halting, ()),
                           ("speed", self.speeds, (self.want["by_interrupt"],)), ("cleared halts", self.clearing, ()), ("nonsense", self.nonsense, ()),
                           ("broken off", self.broken_off, ())):
            if len(self.bad) - before > 1:
                self.say(f"      The rest is left out: {name}.")
                break
            self.group(f"{name}: {what}", f, *a)
        return len(self.bad) == before

    def appear(self, secs):
        end = self.c.now() + secs
        while self.c.now() < end:
            seen = self.c.looks()
            if seen:
                return seen
            self.c.sleep(0.05)
        raise Failed("The test program does not appear.")

    def plug(self, full=False, ms=300):
        """It unplugs itself, and comes back"""
        self.c.control(0x40, 0x46, int(full), ms)
        t = self.c.now()
        self.c.close()
        while self.c.looks() and self.c.now() - t < 3:
            self.c.sleep(0.01)
        away = self.c.now() - t
        seen = self.appear(15)
        t = self.c.now() - t
        self.arrived(seen)
        return f"away for {ms} ms: noticed after {away * 1000:.0f} ms, back after {t * 1000:.0f} ms with {seen['speed']} Mbit/s"

    def system(self):
        """What the computer's own driver makes of it"""
        t = self.c.now()
        seen = self.appear(40)
        self.say(f"      it appeared after {self.c.now() - t:.1f} s: {seen['speed']} Mbit/s, number {seen['number']}")
        self.full, self.number = seen["speed"] == "12", seen["number"]

        def until(f, secs):
            t = self.c.now()
            while self.c.now() - t < secs:
                d = (self.c.looks() or {"drives": {}})["drives"]
                if f(d):
                    return f"{self.c.now() - t:.1f} s {d}"
                self.c.sleep(0.1)
            raise Failed(f"after {secs} s: {d}")
        self.group("system: a drive, and one without a card", until, lambda d: len(d) == 2 and d[0][1] == SECTORS and d[0][2] == 1 and d[1][1] == 0, 15)
        self.c.sleep(2)
        try:
            self.c.control(0x40, 0x4D, 3)
            self.group("system: it gets a card", until, lambda d: len(d) == 2 and d[1][1] == SECTORS, 10)
            self.c.control(0x40, 0x4D, 1)
            self.group("system: it loses the card", until, lambda d: len(d) == 2 and d[1][1] == 0, 10)
            self.c.control(0x40, 0x4D, 0)
        except Failed as e:
            self.say(f"      {e}")

    def reach(self):
        """Which memory does the DMA get at? It writes only where nothing is now (os/boot/usbtest.ld)."""
        out, limit = [], 8000
        for at, cpu in ((0x108000, 0x108000), (0x158000, 0x158000), (0x10000000, 0x200000), (0x18000000, 0x300000), (0x200000, 0x200000), (0x300000, 0x300000)):
            seen = b"".join(self.c.control(0xC0, 0x50, cpu + i & 0xFFFF, cpu + i >> 16, size=64) for i in range(0, 512, 64))
            try:
                data, bad, _ = self.command(self.own(0xF4, value=at), size=512, limit=limit)
                out.append(f"{at:#x} {'yes' if data == seen else 'no' if bad else 'no, other contents: ' + data[:16].hex() + ' for ' + seen[:16].hex()}")
            except Failed as e:
                out.append(f"{at:#x} no ({e})")
                self.recover()
        for at, cpu in (0x107000, 0x107000), (0x119200, 0x119200), (0x12FC00, 0x12FC00), (0x158000, 0x158000), (0x10000000, 0x200000):
            mark = pattern(512, 0x1000000 + (at >> 8))
            self.command(self.own(0xF5, value=at), mark, limit=limit)
            seen = b"".join(self.c.control(0xC0, 0x50, cpu + i & 0xFFFF, cpu >> 16, size=64) for i in range(0, 512, 64))
            out.append(f"to {at:#x} {'yes' if seen == mark else 'no'}")
            if seen != mark:  # has it gone to another place?
                main = b"".join(self.command(self.own(0xF4, value=0x100000 + i), size=0x1C000, limit=limit)[0] for i in (0, 0x1C000))
                out[-1] += f", it lies at {0x100000 + main.index(mark[:64]):#x}" if mark[:64] in main else ", and nowhere else"
        return "; ".join(out)

    def everything(self):
        def group(name, f, *a, ways=PROVEN, **k):
            self.want = {**PROVEN, **ways}
            return self.group(name, f, *a, **k)
        self.system()
        self.c.take()
        # what went wrong on a real player at first
        group("halts", self.halting)
        group("broken off", self.broken_off)
        group("a status that is there before the halt is cleared", self.early_status)
        group("stopping a transfer that waits for the computer", self.stopping, ways={"by_packet": 0})
        group("requests, a transfer for each packet", self.requests, 1)
        group("requests, one transfer for each answer", self.requests, 0)
        group("refusals with 'refused'", self.refusals)
        group("refusals with 'refused' and 'done'", self.refusals, ways={"refuse": 5})
        group("reading as computers do", self.reading)
        self.core("as the original")
        best = {"by_interrupt": 1} if self.core("by interrupt", by_interrupt=1) else {}
        by = best.get("by_interrupt", 0)
        group("requests while data flows", self.together, ways=best)
        group("the player takes its time", self.slow_player, ways=best)
        group("a transfer for each piece from the computer: longer than what comes", self.longer, ways={"by_packet": 0})
        group("smaller than a packet", self.small_pieces, ways={"by_packet": 0})
        group("a transfer for each piece from the computer: speed", self.speeds, by, ways={"by_packet": 0, **best})
        if self.can_stop:
            self.core("in advance", armed=1, by_packet=0, abort=self.can_stop[0], **best)
        self.core("all FIFOs double", fifos=0x06260626, **best)
        group("single FIFOs: speed", self.speeds, by, ways={"fifos": 0x220022, **best})
        group("unplugged by itself, slow FIFOs", self.plug, ways={"half": 1, **best})
        group("slow FIFOs: speed", self.speeds, by, ways=best)
        group("full speed", self.plug, full=True, ways={"half": 0, **best})
        self.core("full speed", **best)
        group("requests while data flows, full speed", self.together, ways=best)
        for ms in (1000, 100, 1):
            group("unplugged by itself", self.plug, ms=ms)
        group("halts, packets not counted afresh", self.halting, ways={"toggles": 0})
        group("cleared halts, packets not counted afresh", self.clearing, ways={"toggles": 0})
        group("empty packets", self.empty_packets)
        group("memory that the DMA reaches", self.reach)

    def only(self, what):
        self.arrived(self.appear(40))
        self.want = dict(PROVEN)
        if what == "reach":
            return self.group("memory that the DMA reaches", self.reach)
        self.group("stopping a transfer that is on its way to the computer", self.breaking)
        for name, how in ("a new start at once", NEW_START), ("no answer for 2 s, then away for longer than the computer waits", MUTE):
            self.want = dict(PROVEN)
            self.group(f"a bus reset, {name}", self.rescued, how)

    def run(self, only=None):
        """Everything, or only one thing, and the way back"""
        try:
            self.only(only) if only else self.everything()
        except Problem as e:
            self.bad.append("the end")
            self.say(f"BAD   the test ends here: {e}")
        try:
            self.command(struct.pack("<BB5xB8x", 0xCB, 0x21, 2), size=2)
        except (Problem, TypeError):
            self.say("      It is not told to go back. It does that by itself.")
        self.c.close()
        self.say(f"{self.good} went well, {len(self.bad)} did not{': ' + '; '.join(self.bad) if self.bad else ''}")


# ---------- a run on a real player ----------

def computer():
    """What the system noted about USB, if this user may read it"""
    r = subprocess.run(["journalctl", "-k", "-b", "-n", "400", "--no-pager", "-o", "short-monotonic"], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if re.search(r"usb|scsi|\bsd\b|sd[a-z]|hci", x, re.I)][-200:] or [r.stderr.strip()[:200]]


def main(a):
    only = a[0] if a[:1] and a[0] in ("log", "reach", "stop") else None
    folder = Path(a[-1]) if len(a) > bool(only) else player.HOME.parent / "player"
    built = all((PROGRAM.parent / x).exists() for x in ("usbtest.bin", "panel.bin"))  # the second one restarts the player at the end
    if a[:1] and a[0].startswith("-") or not built:
        print(__doc__ if built else "Build it first: make -C os")
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    name = folder / f"usbtest-{datetime.now():%Y%m%d-%H%M%S}"
    log, raws = open(f"{name}.txt", "w", buffering=1), open(f"{name}.bin", "wb", buffering=0)

    def say(text, raw=None):
        if text:
            print(text, flush=True)
            log.write(text + "\n")
        if raw:
            raws.write(struct.pack("<I", len(raw)) + raw)
            log.write("\n".join("    | " + x for x in told(raw)) + "\n")

    def memory():
        flash.connect()
        return player.Memory(player.kit())

    def left_over(m):
        say("The rest of the list, from the player's memory:")
        say(None, m.peek(LIST, ROOM))

    def load(first=True):
        m = memory()
        try:
            if not first:
                left_over(m)
            m.write(LIST, bytes(16))
            m.write(CODE, PROGRAM.read_bytes())
            say("The test program starts." + " Leave the cable in: the player comes back by itself, after four minutes at the latest." * first)
            m.jump(CODE | 1)
        finally:
            m.close()
        flash.gone(5)

    def home(secs):
        t = time.time()
        while flash.plugged() != "recovery" and time.time() - t < secs:
            time.sleep(0.2)
        say(f"USB recovery after {time.time() - t:.1f} s")
        time.sleep(1)

    def again():
        home(60)
        load(False)
    test = None
    if only != "log":
        load()
        test = Test(Cable(), say, again)
        try:
            test.run(only)
        finally:
            test.c.close()
        home(SECONDS + 60)
    m = memory()
    try:
        left_over(m)
    finally:
        flash.end_loader(m, False)  # its own system starts
        m.close()
    log.write("What the computer noted:\n" + "\n".join("    " + x for x in computer()) + "\n")
    print(f"The log is in {name}.txt. The player starts its own system now.")
    return bool(test and test.bad)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        sys.exit(flash.reason(e))
