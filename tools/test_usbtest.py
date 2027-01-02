#!/usr/bin/env python3
"""Runs os/boot/usbtest.bin in an emulator (needs the unicorn package and a C compiler), on a model of the USB controller
(os/host/usbhw.c), with the tests of tools/usbtest.py as the computer: they have to pass, and whatever goes wrong, the player has to get
back to USB recovery by itself.

  test_usbtest.py [NAME...]    only these runs, or all of them: "all" (without a name the most telling ones, in less than a minute);
                               -v shows what each of them prints"""
import contextlib
import ctypes
import io
import multiprocessing
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_INTR, UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_ALL, Uc, UcError
from unicorn import arm_const as A
from unicorn.unicorn_py3.unicorn import uclib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usbtest
from usbtest import Failed

ROOT = Path(__file__).resolve().parent.parent
RECOVERY, ROM_WORDS, STAY = 0x114C, (0xFFEEF7FF, 0xFCF4F003), 0xADF0ADF0
SAVED = [A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3, A.UC_ARM_REG_R12, A.UC_ARM_REG_LR, A.UC_ARM_REG_PC, A.UC_ARM_REG_XPSR]
NONE, NAK, REFUSED, AGAIN, TOO_LONG = -1, -2, -3, -4, -5
NO_SHORT_END, DEAF, NO_DMA_IRQ, NO_EMPTY, ONE_FIFO, NOISE, ONE_PACKET, STUBBORN, HOLDS, DARES = 1, 2, 4, 8, 16, 32, 64, 128, 256, 512


def symbols():
    out = subprocess.run(["arm-none-eabi-nm", ROOT / "os/boot/usbtest.elf"], capture_output=True, text=True, check=True).stdout
    return {n: int(a, 16) for a, _, n in (x.split() for x in out.splitlines())}


class Board:
    """The player with the test program, started as the maker's loader starts it: from inside its USB interrupt"""

    def __init__(self, library, quirks=0, steps=0, only_mhz=None):
        self.l = l = ctypes.CDLL(library)
        for f in ("board_mhz",):
            getattr(l, f).restype = ctypes.c_uint32
        self.us, self.tick, self.active_bits = (ctypes.c_uint32.in_dll(l, n) for n in ("board_us", "board_tick", "board_active"))
        self.fed, self.wd = ctypes.c_uint32.in_dll(l, "board_fed"), ctypes.c_uint32.in_dll(l, "board_wd")
        self.io = (ctypes.c_uint32 * 0x80000).in_dll(l, "board_io")
        self.sys = (ctypes.c_uint32 * 0x400).in_dll(l, "board_sys")
        ctypes.c_int.in_dll(l, "uh_quirks").value, ctypes.c_int.in_dll(l, "uh_steps").value = quirks | DARES, steps
        self.only_mhz = only_mhz
        l.board_start()
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.ram = {}
        for at, size, dma in (0, 0x10000, None), (0x100000, 0x38000, l.uh_ram), (0x158000, 0x8000, l.uh_ram_read), (0x200000, 0x8000, None), (0x300000, 0x8000, None):
            b = self.ram[at] = ctypes.create_string_buffer(random.Random(at).randbytes(size) if at else size, size)
            u.mem_map_ptr(at, size, UC_PROT_ALL, ctypes.addressof(b))
            if dma:  # as tools/usbtest.py has found it on a real player
                dma(at, size, ctypes.byref(b))
        core = ctypes.CDLL(uclib._name)
        p = ctypes.c_void_p
        core.uc_mmio_map.argtypes = [p, ctypes.c_uint64, ctypes.c_size_t, p, p, p, p]
        for at, size, r, w in ((0xC0000000, 0x200000, l.board_read, l.board_write), (0xE000E000, 0x1000, l.board_sys_read, l.board_sys_write)):
            assert core.uc_mmio_map(u._uch, at, size, ctypes.cast(r, p), None, ctypes.cast(w, p), None) == 0
        u.hook_add(UC_HOOK_INTR, self.trap)
        self.start()

    def start(self):
        """After any restart: the maker's loader is there again, and has just started the program."""
        u, l = self.u, self.l
        u.mem_write(0, struct.pack("<64I", *(0x2001 + 16 * i for i in range(64))))
        u.mem_write(RECOVERY, struct.pack("<2I", *ROM_WORDS))
        u.mem_write(usbtest.CODE, usbtest.PROGRAM.read_bytes())
        l.uh_restart()
        ctypes.c_int.in_dll(l, "uh_hung").value = self.wd.value = self.tick.value = 0
        ctypes.memset(ctypes.addressof(self.sys), 0, 0x1000)
        self.io[0], self.io[0x1008 // 4], self.io[0x1000 // 4] = 0x18000, 0x8001, 0x3000002
        self.io[0x10028 // 4] = 1 << 30  # the cable is in
        l.uh_power(1)
        self.active, self.active_bits.value = [28], 1 << 12
        u.reg_write(A.UC_ARM_REG_IPSR, 28)
        u.reg_write(A.UC_ARM_REG_PRIMASK, 0)
        u.reg_write(A.UC_ARM_REG_SP, 0x107E00)
        u.reg_write(A.UC_ARM_REG_LR, 0x118001)
        self.pc, self.end, self.trapped, self.ticks = usbtest.CODE, None, 0, 0

    def trap(self, u, n, _):
        self.trapped = n
        u.emu_stop()

    def enter(self, n):
        """An exception, as the processor does it"""
        u = self.u
        v = [u.reg_read(r) for r in SAVED]
        v[6], sp = self.pc, u.reg_read(A.UC_ARM_REG_SP)
        if sp & 4:
            sp, v[7] = sp - 4, v[7] | 1 << 9
        u.mem_write(sp - 32, struct.pack("<8I", *v))
        u.reg_write(A.UC_ARM_REG_SP, sp - 32)
        u.reg_write(A.UC_ARM_REG_LR, 0xFFFFFFF1 if self.active else 0xFFFFFFF9)
        self.active.append(n)
        u.reg_write(A.UC_ARM_REG_IPSR, n)
        self.pc = struct.unpack("<I", u.mem_read(self.sys[0xD08 // 4] + 4 * n, 4))[0] & ~1
        assert len(self.active) < 5, "exceptions in exceptions"

    def leave(self):
        u, sp = self.u, self.u.reg_read(A.UC_ARM_REG_SP)
        v = struct.unpack("<8I", u.mem_read(sp, 32))
        u.reg_write(A.UC_ARM_REG_SP, sp + 32 + (4 if v[7] & 1 << 9 else 0))
        for r, x in zip(SAVED, v):
            if r != A.UC_ARM_REG_PC:
                u.reg_write(r, x)
        self.active.pop()
        self.active_bits.value = (1 << 12) * (28 in self.active)
        self.pc = v[6]
        assert bool(v[7] & 0x1FF) == bool(self.active), "back to the wrong level"

    def interrupts(self):
        if self.u.reg_read(A.UC_ARM_REG_PRIMASK) or 3 in self.active or 15 in self.active:
            return
        if self.tick.value:
            self.tick.value = 0
            self.ticks += 1
            self.enter(15)
        elif not self.active and self.l.board_usb():
            self.active_bits.value = 1 << 12
            self.enter(28)

    def step(self, us=100, count=700):
        """The program works for a moment, and the time goes on. If it has left, into the ROM's USB recovery or by a restart, nothing
        happens any more."""
        self.l.board_time(us)
        if self.end:
            return
        self.interrupts()
        while True:
            self.trapped = 0
            try:
                self.u.emu_start(self.pc | 1, RECOVERY, count=count)
            except UcError:
                self.trapped = 3
            self.pc = self.u.reg_read(A.UC_ARM_REG_PC)
            if self.trapped in (3, 4):  # no memory there: a fault
                self.sys[0xD28 // 4], self.sys[0xD38 // 4] = 0x8200, 0xBAD
                self.enter(3)
                break
            if self.trapped != 8:
                assert not self.trapped, f"trap {self.trapped} at {self.pc:#x}"
                break
            self.leave()  # the end of an exception: on with what it had interrupted
            self.interrupts()
        if self.pc == RECOVERY:
            self.end = "recovery"
        limit = 5_000_000 if self.wd.value & 0xE == 0xA else 100_000
        if self.wd.value & 0x10 and self.us.value - self.fed.value > limit:
            self.end = "restart"

    def word(self, at):
        return struct.unpack("<I", self.u.mem_read(at, 4))[0]


class Model:
    """The computer: what usbtest.Cable does with a real one"""
    limit = 2500

    def __init__(self, board, computer=True):
        self.b, self.l, self.computer = board, board.l, computer
        self.number, self.since, self.numbers, self.taken, self.drives, self.polled = None, None, 0, False, {}, 0
        self.h, self.aside, self.speed, self.resets = None, None, "", 0
        self.toggles = {usbtest.IN: ctypes.c_int(), usbtest.OUT: ctypes.c_int(), 0: ctypes.c_int()}
        self.kernel = usbtest.Test(self, lambda *_: None, None)

    def now(self):
        return self.b.us.value / 1e6

    def sleep(self, secs):
        end = self.b.us.value + int(secs * 1e6)
        while self.b.us.value < end:
            self.b.step(1000, 500)
            self.hub()

    # ---- what the system does by itself
    def hub(self):
        there = self.l.uh_plugged() and self.computer and (not self.b.only_mhz or self.l.board_mhz() == self.b.only_mhz)
        if not there:
            self.number = self.since = None
        elif self.since is None:
            self.since = self.now()
        elif self.number is None and self.now() - self.since > 0.1:
            self.number = -1  # busy, or given up
            for _ in range(3):
                try:
                    self.enumerate()
                    self.numbers += 1
                    self.number, self.taken, self.drives = self.numbers, False, {}
                    break
                except Failed:
                    self.wait(20)
        if self.number is not None and self.number > 0 and not self.taken and self.now() - self.polled > 1 and self.h is None:
            self.polled = self.now()
            try:
                self.poll()
            except Failed:
                pass

    def wait(self, ms):
        for _ in range(ms):
            self.b.step(1000, 500)

    def enumerate(self):
        self.resets += 1
        self.address = 0
        self.l.uh_reset(1)
        self.wait(60)  # a reset takes 50 ms, and it gives the player another 10
        self.speed = "480" if self.l.uh_high() else "12"
        d = self.control(0x80, 6, 0x100, size=64)
        self.l.uh_reset(1)
        self.wait(60)
        self.control(0, 5, 42)
        self.address = 42
        self.wait(2)
        assert self.control(0x80, 6, 0x100, size=18) == d and len(d) == 18, "device descriptor"
        if self.speed == "480":
            assert len(self.control(0x80, 6, 0x600, size=10)) == 10
        c = self.control(0x80, 6, 0x200, size=9)
        c = self.control(0x80, 6, 0x200, size=struct.unpack_from("<H", c, 2)[0])
        assert struct.unpack_from("<H", c, 22)[0] == (512 if self.speed == "480" else 64), "size of a packet"
        for n in (0, 2, 1, 3):
            self.control(0x80, 6, 0x300 | n, 0x409 if n else 0, size=255)
        self.control(0, 9, 1)
        for t in self.toggles.values():
            t.value = 0

    def poll(self):
        """The computer's driver looks for drives and cards."""
        k = self.kernel
        for unit in range(self.control(0xA1, 0xFE, size=1)[0] + 1):
            if unit not in self.drives:
                assert k.command(struct.pack("6B", 0x12, 0, 0, 0, 36, 0), size=36, unit=unit)[0][8:16] == b"Nocturne"
            for _ in range(3):
                if not k.command(bytes(6), unit=unit)[1]:
                    size, block = struct.unpack(">2I", k.command(bytes([0x25]) + bytes(9), size=8, unit=unit)[0])
                    mode = k.command(struct.pack("6B", 0x1A, 0, 0x3F, 0, 192, 0), size=192, unit=unit)[0]
                    self.drives[unit] = ("sd" + "ab"[unit], (size + 1) * block // 512, mode[2] >> 7)
                    break
                if k.command(struct.pack("6B", 3, 0, 0, 0, 18, 0), size=18, unit=unit)[0][2] == 2:
                    self.drives[unit] = ("sd" + "ab"[unit], 0, 0)
                    break

    # ---- the same functions as Cable's
    def looks(self):
        self.b.step(1000, 500)
        self.hub()
        return {"speed": self.speed, "number": str(self.number), "drives": dict(self.drives)} if (self.number or 0) > 0 else None

    def left(self):
        return self.b.end is not None

    def take(self):
        if not self.looks():
            raise Failed("The test program cannot be opened.")
        self.taken, self.h = True, self.number

    def close(self):
        self.h, self.taken = None, False

    def there(self):
        if self.h and self.h != self.number or not self.l.uh_plugged():
            return False
        return True

    def answer(self, f, end, what):
        """One packet, again and again until the player takes or gives it"""
        errors = 0
        while True:
            r = f()
            if r == NAK or r == AGAIN:
                self.b.step(50, 600)
                if self.now() > end:
                    raise Failed(what, usbtest.SILENT)
            elif r == NONE:
                errors += 1
                self.b.step(50, 600)
                if errors > 2:
                    raise Failed(what, -1 if self.there() else usbtest.GONE)
            elif r == REFUSED:
                raise Failed(what, usbtest.STALL)
            elif r == TOO_LONG:
                raise Failed(what, -8)
            else:
                return r

    def control(self, kind, request, value=0, index=0, data=b"", size=0):
        what, n, end = f"request {kind:02x} {request:02x} {value:04x} {index:04x}", size if kind & 0x80 else len(data), self.now() + self.limit / 1000
        t, buf, out = self.toggles[0], ctypes.create_string_buffer(64), b""
        self.answer(lambda: self.l.uh_setup(self.address, struct.pack("<BBHHH", kind, request, value, index, n)), end, what)
        ask = lambda: self.l.uh_in(self.address, 0, ctypes.byref(t), buf)
        give = lambda part: self.l.uh_out(self.address, 0, ctypes.byref(t), part, len(part))
        if kind & 0x80 and n:
            while len(out) < n:
                r = self.answer(ask, end, what)
                out += buf.raw[:r]
                if r < 64:
                    break
            self.answer(lambda: give(b""), end, what)
        else:
            for i in range(0, n, 64):
                self.answer(lambda: give(data[i:i + 64]), end, what)
            assert self.answer(ask, end, what) == 0, "data where none belongs"
        return out

    def move(self, endpoint, data=None, size=0, limit=None):
        end, packet, t = self.now() + (limit or self.limit) / 1000, 512 if self.speed == "480" else 64, self.toggles[endpoint]
        buf, done, out, n = ctypes.create_string_buffer(1024), 0, [], 0
        self.b.step(50, 600)  # a computer needs that long from one transfer to the next
        try:
            while True:
                n += 1
                if n % 8 == 0:  # packets take time
                    self.b.step(100, 300)
                    if self.aside and n % 64 == 0:
                        self.aside()
                if data is not None:
                    part = data[done:done + packet]
                    self.answer(lambda: self.l.uh_out(self.address, endpoint, ctypes.byref(t), part, len(part)), end, "sending")
                    done += len(part)
                    if done == len(data):
                        return done, 0
                else:
                    r = self.answer(lambda: self.l.uh_in(self.address, endpoint & 15, ctypes.byref(t), buf), end, "receiving")
                    out.append(buf.raw[:r])
                    done += r
                    if r < packet or done >= size:
                        return b"".join(out)[:size], 0 if done <= size else -8
        except Failed as e:
            self.l.uh_enough(endpoint & 15)
            return (done if data is not None else b"".join(out)), e.code

    def clear(self, endpoint):
        self.control(2, 1, 0, endpoint)
        self.toggles[endpoint].value = 0

    def restart(self):
        try:
            self.enumerate()
        except Failed as e:
            raise Failed(f"bus reset: {e}", e.code)

    def both(self, transfer, ask):
        n = [0]

        def aside():
            self.aside = None
            ask()
            n[0] += 1
            self.aside = aside
        self.aside = aside
        try:
            return transfer(), n[0]
        finally:
            self.aside = None


# ---------- the runs ----------

class Run:
    def __init__(self, library, verbose, **board):
        self.log, self.lists, self.failed, self.verbose = [], [], [], verbose
        self.computer = board.pop("computer", True)
        self.b = Board(library, **board)
        self.c = Model(self.b, self.computer)
        self.t = usbtest.Test(self.c, self.say, self.again)

    def again(self):
        """As tools/usbtest.py does it"""
        self.until_end(60)
        self.say(None, bytes(self.b.u.mem_read(usbtest.LIST, usbtest.ROOM)))
        self.b.start()

    def say(self, text, raw=None):
        if text:
            self.log.append(text)
            if self.verbose:
                print(f"{self.b.us.value / 1e6:8.3f} {text}", flush=True)
        if raw:
            self.lists += usbtest.told(raw)
            if self.verbose > 1:
                print("\n".join("    | " + x for x in usbtest.told(raw)), flush=True)

    def check(self, what, ok):
        self.log.append(("PASS " if ok else "FAIL ") + what)
        if self.verbose:
            print(self.log[-1])

    def until_end(self, secs):
        """Seconds until the program has left"""
        t = self.b.us.value
        while self.b.us.value - t < secs * 1e6 and not self.b.end:
            self.c.sleep(0.02)
        return (self.b.us.value - t) / 1e6

    def memory(self):
        return usbtest.told(bytes(self.b.u.mem_read(usbtest.LIST, usbtest.ROOM)))

    def back(self, how, why=None):
        """It went the right way, and left everything as it has to be."""
        b, last = self.b, self.memory()
        if self.verbose:
            print("\n".join("    | " + x for x in last), flush=True)
        self.check(f"ends in {how}", b.end == how)
        if why:
            self.check(f"  and says why: {why}", any(why in x for x in last[-3:]))
        self.check("  USB is off", not b.io[0] & 0x18000)
        if how == "recovery":
            self.check("  the ROM is as at its own start", b.word(0x130000) == 0 and b.u.reg_read(A.UC_ARM_REG_SP) == 0x107F00 and not b.active and
                       b.sys[0x10 // 4] == 7 and b.sys[0x100 // 4] == 0 and b.sys[0xD08 // 4] & 0xFF == 0 and not b.u.reg_read(A.UC_ARM_REG_PRIMASK))
        else:
            self.check("  the next start leads to USB recovery", b.word(0x130000) == STAY)
        wrong = ctypes.c_int.in_dll(b.l, "uh_complaints").value
        self.check("  nothing the controller does not allow" + (": " + (ctypes.c_char * 120).in_dll(b.l, "uh_complaint").value.decode() if wrong else ""), not wrong)

    def whole(self, expect=("not counted afresh",), least=55, loads=1):
        """All tests. `expect`: words in the names of those that this hardware makes fail"""
        self.t.run()
        self.check(f"it was loaded {self.t.loads} times", self.t.loads == loads)
        odd = [n for n in self.t.bad if not any(e in n for e in expect)]
        self.check(f"{self.t.good} tests went well, {len(self.t.bad)} not" + (f": {odd}" if odd else ""), not odd and self.t.good >= least)
        self.check("  those that had to fail did", all(any(e in n for n in self.t.bad) for e in expect))
        self.until_end(300)
        self.back("restart", "told to")


def ready(run):
    run.t.appear(20)
    run.c.take()
    run.t.quick(3)


def variants(run):
    return next((x for x in run.log if "ok    stopping a transfer" in x), "")


def reached(run):
    """What the player itself has shown"""
    line = next((x for x in run.log if "ok    memory that the DMA reaches" in x), "")
    run.check("the DMA reads the extra memory, but does not write there", all(f"{x};" in line + ";" for x in (
        " 0x108000 yes", " 0x158000 yes", " to 0x107000 yes", " to 0x119200 yes", " to 0x12fc00 yes", " to 0x158000 no, and nowhere else")) and
        all(f" {x:#x} no, other contents" in line for x in (0x10000000, 0x18000000, 0x200000, 0x300000)))


def everything(run):
    run.whole()
    reached(run)
    ways = variants(run)
    # of the real one switching the DMA off and on is good as well (0x3B65, 0x6B315)
    run.check("the model has the traps of the real one", all(f"{steps:#07x} {'good' if steps in (0xF, 0x3BA7, 0x3B2) else 'bad'}" in ways for steps in usbtest.STOPPING.values()) and
              any("13 bytes: no" in x for x in run.log))


def slow_dma(run):
    run.whole()


def stubborn(run):
    """Only a restart of the whole player brings a DMA back that hangs. The program is loaded again, and the test goes on."""
    run.whole(loads=4)
    run.check("the other ways to stop are left out", "the others are left out" in variants(run))
    run.check("one that works is tried in everything", any("ok    in advance: broken off" in x for x in run.log))


def no_computer(run):
    t = run.until_end(60)
    run.check(f"gives up after {t:.0f} s", 25 < t < 32)
    run.back("recovery", "no computer")


def only_48(run):
    seen = run.t.appear(40)
    run.c.take()
    run.t.quick(3)
    run.check("found with the ROM's own settings", seen["speed"] == "480" and any("48 MHz" in x for x in run.memory()))
    run.t.run()
    run.until_end(60)
    run.back("restart", "told to")


def told_to(run):
    """The short way back, without a restart"""
    ready(run)
    run.t.command(struct.pack("<BB5xB8x", 0xCB, 0x21, 2), size=2)
    run.until_end(5)
    run.back("recovery", "told to")


def silence(run):
    ready(run)
    run.c.computer = True
    t = run.until_end(80)
    run.check(f"goes after {t:.0f} s without a command", 19 < t < 22)
    run.back("recovery", "nothing happens")


def pulled(run):
    ready(run)
    run.b.io[0x10028 // 4] = 0
    t = run.until_end(20)
    run.check(f"goes {t:.1f} s after the cable", t < 2)
    run.back("recovery", "cable")


def time_over(run):
    ready(run)
    try:
        while run.b.us.value < 300e6:
            run.t.quick()
            run.c.sleep(5)
    except Failed:
        pass
    run.until_end(5)
    run.check(f"goes after {run.b.us.value / 1e6:.1f} s, though the computer still talks to it", 239 < run.b.us.value / 1e6 < 247)
    run.back("recovery", "time over")


def crash(run):
    ready(run)
    run.t.poke(run.symbols["table"] + 4 * 28, 0x40000001)
    try:
        run.c.control(0x80, 0, size=2)
    except Failed:
        pass
    t = run.until_end(20)
    run.check(f"restarts after {t:.1f} s", t < 2)
    run.back("restart", "CRASH")


def hang(run):
    ready(run)
    run.b.u.mem_write(run.symbols["feed"] & ~1, b"\xfe\xe7")
    run.b.u.ctl_remove_cache(run.symbols["feed"] & ~1, (run.symbols["feed"] & ~1) + 2)
    t = run.until_end(20)
    run.check(f"restarts after {t:.1f} s", 3.5 < t < 4.8)
    run.back("restart", "CRASH")


def deaf_hang(run):
    ready(run)
    run.b.u.mem_write(run.symbols["feed"] & ~1, b"\x72\xb6\xfe\xe7")
    run.b.u.ctl_remove_cache(run.symbols["feed"] & ~1, (run.symbols["feed"] & ~1) + 4)
    t = run.until_end(20)
    run.check(f"the watchdog comes after {t:.1f} s", 4.5 < t < 6)
    run.check("  the next start leads to USB recovery", run.b.end == "restart" and run.b.word(0x130000) == STAY)


class Libusb:
    """What usbtest.Cable needs of the real library, on the model"""

    def __init__(self, model):
        self.m = model

    def libusb_open_device_with_vid_pid(self, _, vendor, product):
        assert (vendor, product) == (0x10D6, 0x1101)
        return 1 if self.m.looks() else None

    def libusb_close(self, h):
        assert h == 1

    def libusb_control_transfer(self, h, kind, request, value, index, buf, n, ms):
        assert h == 1 and ms
        try:
            got = self.m.control(kind, request, value, index, b"" if kind & 0x80 else buf.raw[:n], n if kind & 0x80 else 0)
        except Failed as e:
            return e.code
        buf[:len(got)] = got
        return len(got) if kind & 0x80 else n

    def libusb_bulk_transfer(self, h, endpoint, buf, n, done, ms):
        assert h == 1
        if endpoint & 0x80:
            got, e = self.m.move(endpoint, size=n, limit=ms)
            buf[:len(got)] = got
            done._obj.value = len(got)
        else:
            done._obj.value, e = self.m.move(endpoint, buf.raw[:n], limit=ms)
        return e

    def libusb_clear_halt(self, h, endpoint):
        return self.result(self.m.clear, endpoint)

    def libusb_reset_device(self, h):
        return self.result(self.m.restart)

    def result(self, f, *a):
        try:
            f(*a)
        except Failed as e:
            return e.code
        return 0


def broken_off(run):
    """What it says about the ways to stop a transfer to the computer"""
    lines = [x.split(": ")[0].split() for x in run.log if x.startswith("        0x")]
    holds = ctypes.c_int.in_dll(run.b.l, "uh_quirks").value & HOLDS
    good = ["0x43bc"] if holds else ["0x43b65", "0x6b4315", "0x43bc"]  # on the real one, too
    run.check(f"{len(lines)} ways to stop: {lines}", len(lines) == len(usbtest.BREAKING) and [x[0] for x in lines if x[1] == "good"] == good)
    rescued = [float(x.split("it answers after ")[1].split(" ")[0]) for x in run.log if "it answers after" in x]
    run.check(f"a new start takes {rescued} s", len(rescued) == 2 and rescued[0] < 3 and rescued[1] < 12)
    run.check("20 times more", any(x.startswith("        20 times more, " + ("thrown away" if holds else "DMA off and on")) for x in run.log))


def program(run, only=None, look=None, well="1 went well, 0 did not", how="recovery"):
    """All of tools/usbtest.py, with the player's memory and the library replaced"""
    m, b, steps = run.c, run.b, []

    class Cable(usbtest.Cable):
        now, sleep, looks, left = staticmethod(m.now), staticmethod(m.sleep), staticmethod(m.looks), staticmethod(m.left)

        def __init__(self):
            self.l, self.h = Libusb(m), None

        def open(self, product):
            m.take()
            self.h = 1
            return True

        def close(self):
            self.h = None
            m.close()

        def both(self, transfer, ask):  # no threads on the model
            return m.both(transfer, ask)

    class Memory:
        def __init__(self, kit):
            steps.append("loader")

        def write(self, at, data):
            b.u.mem_write(at, data)

        def jump(self, at):
            steps.append(f"jump {at:#x}")

        def peek(self, at, n):
            return bytes(b.u.mem_read(at, n))

        def close(self):
            steps.append("closed")

    def plugged():
        run.until_end(1)
        return "recovery" if b.end == "recovery" or b.end == "restart" and b.word(0x130000) == STAY else None
    usbtest.Cable, usbtest.eject, usbtest.computer = Cable, lambda: None, lambda: ["nothing"]
    usbtest.player.Memory, usbtest.player.kit = Memory, lambda: None
    usbtest.flash.connect, usbtest.flash.gone, usbtest.flash.plugged = lambda: steps.append("recovery"), lambda secs: True, plugged
    usbtest.flash.end_loader = lambda memory, stay: steps.append(f"restart {stay}")
    if only:
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            usbtest.main([only, d])
            run.log += next(Path(d).glob("*.txt")).read_text().splitlines()
        if run.verbose > 1:
            print("\n".join(run.log))
        run.check(f"only this, after {b.us.value / 1e6:.0f} s: " + next((x for x in run.log if "went well" in x), "?"), any(x.startswith(well) for x in run.log))
        look(run)
        return run.back(how, "told to")
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as shown:
        bad = usbtest.main([d])
        text, raw = next(Path(d).glob("*.txt")).read_text(), next(Path(d).glob("*.bin")).read_bytes()
    run.check("all of it, up to the restart", steps == ["recovery", "loader", "jump 0x120001", "closed", "recovery", "loader", "restart False", "closed"])
    n = [x for x in shown.getvalue().splitlines() if "went well" in x]
    run.check(f"the same tests: {n}", bad and len(n) == 1 and all("afresh" in x for x in n[0].split(": ", 1)[1].split("; ")))
    run.check("the log has the lists", text.count(" lines\n") > 40 and "end: told to" in text and "USB recovery after" in text)
    size, at, lists = len(raw), 0, 0
    while at < size:
        at, lists = at + 4 + struct.unpack_from("<I", raw, at)[0], lists + 1
    run.check(f"{lists} lists as they were", at == size and lists > 40)
    run.back("restart", "told to")


RUNS = {
    "everything": (everything, {}), "program": (program, {}), "reach": (lambda r: program(r, "reach", reached), {}),
    "stop": (lambda r: program(r, "stop", broken_off, "3 went well, 0 did not", "restart"), {}),
    "holds": (lambda r: program(r, "stop", broken_off, "3 went well, 0 did not", "restart"), {"quirks": HOLDS}), "slow": (slow_dma, {"steps": 1}), "nobody": (no_computer, {"computer": False}), "48": (only_48, {"only_mhz": 48}),
    "short": (told_to, {}), "silence": (silence, {}), "pulled": (pulled, {}), "limit": (time_over, {}), "crash": (crash, {}), "hang": (hang, {}), "deaf": (deaf_hang, {}),
    "stubborn": (stubborn, {"quirks": STUBBORN}),
    "noend": (lambda r: r.whole(("longer", "afresh"), 50), {"quirks": NO_SHORT_END}),
    "refusals": (lambda r: r.whole(("refusals with 'refused'", "afresh")), {"quirks": DEAF}),
    "noirq": (lambda r: r.whole(("by interrupt", "afresh")), {"quirks": NO_DMA_IRQ}),
    "noempty": (lambda r: r.whole(("empty packets", "afresh")), {"quirks": NO_EMPTY}),
    "onefifo": (lambda r: r.whole(("halts", "afresh"), 25), {"quirks": ONE_FIFO}),
    "noise": (everything, {"quirks": NOISE}), "onepacket": (lambda r: r.whole(("one transfer for each answer", "afresh")), {"quirks": ONE_PACKET}),
}


USUAL = "program reach stop holds nobody 48 short silence pulled crash hang deaf stubborn noirq".split()


def one(job):
    name, library, verbose, names = job
    f, board = RUNS[name]
    r = Run(library, verbose, **board)
    r.symbols = names
    try:
        f(r)
    except Exception as e:  # whatever it is, the others go on
        import traceback
        r.check(f"{type(e).__name__}: {e}\n" + "".join(traceback.format_exc().splitlines(True)[-6:]), False)
    return name, r.log, r.b.us.value / 1e6


def main(a):
    verbose = a.count("-v") + 2 * a.count("-vv")
    names = [n for n in a if not n.startswith("-")] or USUAL
    if names == ["all"]:
        names = list(RUNS)
    with tempfile.TemporaryDirectory() as d:
        library = Path(d) / "usb.so"
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-o", library, "-I", ROOT / "os/host", ROOT / "os/host/usbhw.c", ROOT / "os/host/usbboard.c"], check=True)
        jobs, bad = [(n, str(library), verbose, symbols()) for n in names], 0
        with multiprocessing.Pool(1 if verbose else int(os.environ.get("JOBS", 4))) as pool:
            for name, log, secs in pool.imap(one, jobs, 1):
                print(f"{name}: {secs:.0f} s of the player's time")
                for x in log:
                    if x.startswith(("PASS", "FAIL")):
                        print(x)
                    elif any(y.startswith("FAIL") for y in log) and x.startswith("BAD"):
                        print("      " + x)
                bad += any(x.startswith("FAIL") for x in log)
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
