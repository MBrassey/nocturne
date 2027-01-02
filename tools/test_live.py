#!/usr/bin/env python3
"""The finished system in an emulator, with a computer at its cable (needs the unicorn package and a C compiler): tools/livetest.py runs
against it as it does against a real player, with all of the computer's side but libusb. The chip is os/host/usbboard.c, its USB
controller os/host/usbhw.c, which also notices what would freeze a real player.

  test_live.py [NAME...]    only these runs; -v shows what each of them prints, -a all of them"""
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
import flash
import livetest
import player
import usb
from test_usbtest import RECOVERY, ROM_WORDS, Model
from usbtest import Failed

ROOT = player.ROOT
flash.eject = lambda: None  # the drives of a player that is connected to this computer are left alone
ROM_TABLE = [0x2001 + 16 * i for i in range(64)]  # of interrupts
FAST = 4  # microseconds from one look at the time to the next: the emulator is slower than the player


class Chip:
    """A player in USB recovery, which waits for a program."""

    def __init__(self, library):
        self.l = l = ctypes.CDLL(library)
        word = lambda n: ctypes.c_uint32.in_dll(l, n)
        self.us, self.fed, self.wd = word("board_us"), word("board_fed"), word("board_wd")
        self.io = (ctypes.c_uint32 * 0x80000).in_dll(l, "board_io")
        self.sys = (ctypes.c_uint32 * 0x400).in_dll(l, "board_sys")
        l.board_start()
        ctypes.c_int.in_dll(l, "board_look").value = FAST
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(A.UC_CPU_ARM_CORTEX_M4)
        self.ram = []
        for at, size, dma in (0, 0x10000, None), (0x100000, 0x38000, l.uh_ram), (0x158000, 0x8000, l.uh_ram_read), (0x200000, 0x8000, None), (0x300000, 0x8000, None):
            b = ctypes.create_string_buffer(random.Random(at).randbytes(size) if at else size, size)
            self.ram.append(b)
            u.mem_map_ptr(at, size, UC_PROT_ALL, ctypes.addressof(b))
            if dma:  # as tools/usbtest.py has found it on a real player
                dma(at, size, ctypes.byref(b))
        core, p = ctypes.CDLL(uclib._name), ctypes.c_void_p
        core.uc_mmio_map.argtypes = [p, ctypes.c_uint64, ctypes.c_size_t, p, p, p, p]
        for at, size, r, w in ((0xC0000000, 0x200000, l.board_read, l.board_write), (0xE000E000, 0x1000, l.board_sys_read, l.board_sys_write)):
            assert core.uc_mmio_map(u._uch, at, size, ctypes.cast(r, p), None, ctypes.cast(w, p), None) == 0
        u.hook_add(UC_HOOK_INTR, self.trap)
        u.mem_write(0, struct.pack("<64I", *ROM_TABLE))
        u.mem_write(RECOVERY, struct.pack("<2I", *ROM_WORDS))
        u.mem_write(0x137E00, bytes(0x200))
        self.write, self.end, self.trapped, self.only_mhz = u.mem_write, "recovery", None, None
        self.plan = []  # what happens later: (microseconds, function)
        self.cable(True)
        for at, v in ((0x10020, 0x1F7), (0x1002C, 0x34C), (0x10064, 0x3FF), (0x1C0234, 0xFFFFFFFF)):  # it is on, and no button is pressed
            self.io[at // 4] = v
        self.io[0], self.io[0x1008 // 4], self.io[0x1000 // 4] = 0x18000, 0x8001, 0x3000002  # USB is on, as the ROM leaves it
        l.uh_power(1)

    def cable(self, there):
        self.io[0x10028 // 4], self.io[0x10040 // 4] = there << 30, 0x347 if there else 0x60

    def trap(self, u, n, _):
        self.trapped = n
        u.emu_stop()

    def jump(self, entry):
        """The maker's loader starts a program."""
        self.u.reg_write(A.UC_ARM_REG_SP, 0x107E80)
        self.u.reg_write(A.UC_ARM_REG_LR, 0x118001)
        self.pc, self.end, self.wd.value = entry & ~1, None, 0

    def later(self, ms, f, *a):
        self.plan.append((self.us.value + ms * 1000, f, a))

    def button(self, level):
        """Pressed for 0.1 s: what it makes of the measured voltage (os/src/keys.c)"""
        self.io[0x10064 // 4] = level
        self.later(100, self.io.__setitem__, 0x10064 // 4, 0x3FF)

    def step(self, us=100, count=9600):
        for x in [x for x in self.plan if x[0] <= self.us.value]:
            self.plan.remove(x)
            x[1](*x[2])
        if self.end:
            self.l.board_time(us)
            return
        try:
            self.u.emu_start(self.pc | 1, RECOVERY, count=count)
        except UcError as e:
            self.end = f"{e} at {self.u.reg_read(A.UC_ARM_REG_PC):#x}"
        self.l.board_time(max(us // 8, 1))
        self.pc = self.u.reg_read(A.UC_ARM_REG_PC)
        if self.trapped:
            self.end = f"exception {self.trapped} at {self.pc:#x}"
        elif self.pc == RECOVERY:
            self.end = "recovery"
        elif not self.io[0x10020 // 4] & 1:
            self.end = "off"
        elif self.wd.value & 0x10 and self.us.value - self.fed.value > (5_000_000 if self.wd.value & 0xE == 0xA else 100_000):
            self.end = "a restart"

    # ---- what the tests look at. The tools have Recovery for that, below
    def peek(self, at, n):
        return bytes(self.u.mem_read(at, n))

    def words(self, at, n):
        return struct.unpack(f"<{n}I", self.peek(at, 4 * n))

    def close(self):
        pass

    def chip(self):
        return 0x3051

    def complaint(self):
        n, astray = ctypes.c_int.in_dll(self.l, "uh_complaints").value, ctypes.c_uint.in_dll(self.l, "uh_astray").value
        return (n and f"{n}: " + (ctypes.c_char * 120).in_dll(self.l, "uh_complaint").value.decode()) or (
            astray and f"{astray} pieces from or to memory that the DMA does not reach")


class Recovery(player.Memory):
    """What the tools have of a player in USB recovery with the maker's loader on it: they write to its memory, and it runs small programs"""

    def __init__(self, chip):
        self.b = chip

    def write(self, at, data):
        self.b.write(at, data)
        self.b.u.ctl_remove_cache(at, at + len(data))  # the emulator does not notice that there is another program now

    def jump(self, entry):
        self.b.jump(entry)

    def call(self, at):
        """The program returns where an address and a size lie, and the loader sends that. Of the address it only takes the lower 20 bits, as a real
        player has shown: for a register it sends what lies in the main memory there, and zeros where there is none"""
        u = self.b.u
        u.reg_write(A.UC_ARM_REG_SP, 0x107E80)
        u.reg_write(A.UC_ARM_REG_LR, RECOVERY | 1)
        u.emu_start(at | 1, RECOVERY, count=100000)
        where, n = struct.unpack("<2I", u.mem_read(u.reg_read(A.UC_ARM_REG_R0), 8))
        where = 0x100000 | where & 0xFFFFF
        return self.b.peek(where, n) if where + n <= 0x138000 or 0x158000 <= where and where + n <= 0x160000 else bytes(n)

    def close(self):
        pass


class Computer(Model):
    """What a computer with Linux does by itself, and the few functions of libusb that tools/usb.py calls"""

    def __init__(self, chip):
        super().__init__(chip)
        self.about, self.high = b"", 1
        for n in dir(self):
            if n.startswith("libusb_"):
                setattr(self, n, Call(getattr(self, n)))

    def wait(self, ms):
        end = self.b.us.value + ms * 1000
        while self.b.us.value < end:
            self.b.step()

    def poll(self):
        pass

    def enumerate(self):
        self.resets, self.address = self.resets + 1, 0
        self.l.uh_reset(self.high)
        self.wait(20)
        self.speed = "480" if self.l.uh_high() else "12"
        d = self.control(0x80, 6, 0x100, size=64)
        self.l.uh_reset(self.high)
        self.wait(20)
        self.control(0, 5, 42)
        self.address = 42
        self.wait(10)
        d2 = self.control(0x80, 6, 0x100, size=18)
        assert d == d2 and len(d) == 18, "device descriptor"
        c = self.control(0x80, 6, 0x200, size=9)
        self.control(0x80, 6, 0x200, size=struct.unpack_from("<H", c, 2)[0])
        for n in (0, 2, 1):
            with contextlib.suppress(Failed):  # not every text is there
                self.control(0x80, 6, 0x300 | n, 0x409 if n else 0, size=255)
        self.control(0, 9, 1)
        self.about = d

    # ---- the time, for the tools
    time = perf_counter = Model.now

    def sleep(self, secs):
        end = self.b.us.value + secs * 1e6
        while self.b.us.value < end:
            self.b.step(2000, 20000)
            self.hub()

    # ---- libusb
    def mode(self):
        """(number, descriptor) of what is at the bus"""
        self.b.step()
        if self.b.end:
            return (99, struct.pack("<4B4B3H4B", 18, 1, 0, 2, 0, 0, 0, 64, 0x10D6, 0x10D6, 0x100, 0, 0, 0, 1)) if self.b.end == "recovery" else None
        self.hub()
        return (self.number, self.about) if (self.number or 0) > 0 else None

    def libusb_get_device_list(self, _, to):
        self.there_now = self.mode()
        self.list = (ctypes.c_void_p * 2)(7, None)
        ctypes.c_void_p.from_buffer(to._obj).value = ctypes.addressof(self.list)
        return 1 if self.there_now else 0

    def libusb_get_device_descriptor(self, dev, to):
        assert dev == 7
        ctypes.memmove(to, self.there_now[1], 18)

    def libusb_free_device_list(self, *_):
        pass

    def libusb_open(self, dev, to):
        assert dev == 7
        to._obj.value = self.handle = self.there_now[0]
        return 0

    def libusb_get_device(self, h):
        return 7

    def libusb_get_bus_number(self, dev):
        return 1

    def libusb_get_device_address(self, dev):
        return self.there_now[0]

    def libusb_get_device_speed(self, dev):
        return {"480": 3, "12": 2}[self.speed]

    def libusb_release_interface(self, *_):
        return -5

    def libusb_close(self, h):
        self.handle = None

    def libusb_control_transfer(self, h, kind, request, value, index, buf, n, ms):
        self.b.step(20, 500)
        self.hub()
        if h != self.number:
            return -4
        if n > 4096 or kind & 0x7F == 0x21 and index & 0xFF:  # Linux does not send these
            return -2 if n > 4096 else -5
        self.limit = ms
        try:
            got = self.control(kind, request, value, index, b"" if kind & 0x80 else buf.raw[:n], n if kind & 0x80 else 0)
        except Failed as e:
            return e.code
        ctypes.memmove(buf, got, len(got))
        return len(got) if kind & 0x80 else n

    def libusb_reset_device(self, h):
        assert h == self.number
        try:
            self.restart()
        except Failed:
            return -5
        return 0


class Call:
    """A function of a library: something may be noted at it."""

    def __init__(self, f):
        self.f = f

    def __call__(self, *a):
        return self.f(*a)


def prepared(chip, computer):
    """The tools, with this computer and this player instead of real ones"""
    for m in (usb, flash, player, livetest):
        m.time = computer
    usb.Usb.__init__ = lambda self: (setattr(self, "l", computer), setattr(self, "h", None))[0]
    opened = flash.opened
    flash.opened = lambda mode: opened(mode) if mode == usb.RUNNING else chip  # in USB recovery the ROM would answer
    player.kit, player.Memory = lambda: None, lambda _: Recovery(chip)


def begun():
    livetest.start()
    u, _ = livetest.found(20)
    livetest.settled(u)
    return u


def beats(u):
    return u.words(u.STATE, 2)[1]


def said(what, *a, **k):
    """What a tool prints, and the problem it ends with"""
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            what(*a, **k)
        return out.getvalue(), ""
    except usb.Problem as e:
        return out.getvalue(), str(e)


def whole(chip, computer, check):
    """tools/livetest.py from the first line to the last"""
    livetest.N = 12
    check("livetest.py is content", livetest.main([]) == 0)
    check("it is in USB recovery", chip.end == "recovery", chip.end)


def slow(chip, computer, check):
    """The same at a port that is no faster than 12 Mbit/s"""
    computer.high = 0
    whole(chip, computer, check)


def cable(chip, computer, check):
    def plug(there):
        chip.cable(there)
        computer.computer = there
    on, clocks = lambda: bool(chip.io[0] & 0x18000), set()
    chip.jump_was = chip.jump
    chip.jump = lambda entry: (chip.jump_was(entry), plug(False))
    livetest.start()
    computer.sleep(1)  # the ROM's clock is another one
    for _ in range(3000):
        computer.sleep(0.002)
        clocks.add(chip.io[0x1000 // 4] & 3)
    check("without a cable USB stays off, and the processor rests on the crystal's clock", not on() and clocks == {1, 3}, (on(), clocks))
    plug(True)
    t = computer.now()
    u, _ = livetest.found(5)
    check("it is found as soon as the cable is in", computer.now() - t < 0.6, computer.now() - t)
    clocks.clear()
    for _ in range(500):
        computer.sleep(0.002)
        clocks.add(chip.io[0x1000 // 4] & 3)
    check("  from then on the clock is left alone", clocks == {3}, clocks)
    for ms in (0, 3, 40, 90, 150, 1000):
        plug(False)
        computer.sleep(ms / 1000)
        plug(True)
        u, _ = livetest.found(5)
        check(f"out for {ms} ms: it is there again", u.state()["magic"] == 0x4E4F4354)
    refused = u.recover()
    computer.sleep(1.5)
    check("it is asked to go to USB recovery", u.state()["wish"] == u.ASKED)
    plug(False)
    computer.sleep(1)
    check("  the cable is pulled out meanwhile: it stays", chip.end is None and not on(), chip.end)
    plug(True)
    u, _ = livetest.found(5)
    check("  and it says that it did not go", u.state()["wish"] == u.SAID_NO)
    u.recover()
    computer.sleep(6)
    check("the next time it goes", chip.end == "recovery" and refused, chip.end)


def charger(chip, computer, check):
    """Nobody ever talks to it."""
    computer.computer = False
    livetest.start()
    computer.sleep(6)
    b = chip.words(0x102000, 2)[1]
    computer.sleep(20)
    check("at a charger it goes on as ever", chip.end is None and chip.words(0x102000, 2)[1] - b > 5000, (chip.end, chip.words(0x102000, 2)[1] - b))
    computer.computer = True
    u, _ = livetest.found(5)
    check("a computer that comes later finds it", u.state()["magic"] == 0x4E4F4354)
    chip.l.uh_sleep(1)
    computer.sleep(10)
    chip.l.uh_sleep(0)
    computer.sleep(0.1)
    check("the computer has slept for 10 s", u.state()["ms"] > 30000)
    u.recover(True)
    computer.sleep(1)
    check("it goes to USB recovery at once", chip.end == "recovery", chip.end)


def person(chip, computer, check):
    """Somebody is at the player, and tools/player.py at the computer"""
    begun()
    lock = livetest.symbol("keys_lock")
    out, e = said(player.main, ["state"])
    check("player.py state", "keys=0" not in out and "pmukey=0x34c" in out and not e, out + e)
    out, e = said(player.main, ["key", "next", "0.3", "down", "0.3", "m", "back", "0.3"])
    out, e = said(player.main, ["state"])
    check("player.py key", "keys=4" in out and "home 0, home 1" in out, out + e)
    out, e = said(player.main, ["report"])
    check("player.py report", "still running" in out, out + e)
    out, e = said(player.main, ["peek", "0x102000", "2"])
    check("player.py peek", out.startswith("00102000: 4e4f4354\n00102004: ") and not e, out + e)
    out, e = said(player.main, ["peek", "tele"])
    check("  by name", out == "00102000: 4e4f4354\n" and not e, out + e)
    out, e = said(player.main, ["peek", "no_such_variable"])
    check("  which there has to be", not out and "nothing of the name no_such_variable" in e, out + e)
    chip.u.mem_write(lock, b"\1\0\0\0")
    chip.later(1500, chip.button, 600)
    t = computer.now()
    out, e = said(player.main, ["recover"])
    check("the buttons are locked, and Back says no all the same", e == flash.SAID_NO and computer.now() - t < 3 and chip.end is None, (e, computer.now() - t))
    computer.sleep(0.5)
    check("  they are locked again", chip.words(lock, 1) == (1,))
    chip.later(1500, chip.button, 100)
    t = computer.now()
    out, e = said(player.main, ["recover"])
    check("another button says nothing: it goes after four seconds", not e and chip.end == "recovery" and 4 < computer.now() - t < 7, (e, chip.end, computer.now() - t))
    check("  as from its own menu", chip.words(player.RECORD, 2)[1] == 3, chip.words(player.RECORD, 2))
    table = chip.sys[0xD08 // 4]
    ours = [(i, hex(v)) for i, v in enumerate(chip.words(table, 64)) if v != ROM_TABLE[i]]
    check("  the ROM's interrupt table, but for two of ours, lies where a computer cannot write", 0x158000 <= table <= 0x15FF00 and not table & 255 and
          [i for i, _ in ours] == [15, 28] and all(v[:4] == "0x30" for _, v in ours), (hex(table), ours))
    out, e = said(player.main, ["report"])
    check("player.py report from there", "USB recovery chosen" in out and not e, out + e)
    out, e = said(player.main, ["state"])
    check("player.py state", "pmukey=0x34c" in out and "nothing to do" in out and not e, out + e)
    out, e = said(player.main, ["peek", hex(player.RECORD), "2"])
    check("player.py peek", out == "00137e00: 4e4f4352\n00137e04: 00000003\n" and not e, out + e)
    out, e = said(player.main, ["peek", "0xc0030000", "7"])
    check("  a register is not reached from there, and it says so", not out and "Only memory can be reached" in e, out + e)
    was = bytes(chip.ram[1].raw)
    out, e = said(player.main, ["poke", "0xc0030008", "0x1"])
    check("  nor written", not out and "Only memory can be reached" in e and chip.ram[1].raw == was, out + e)


def dark(chip, computer, check):
    """Nobody has touched it for a while."""
    u = begun()
    lit = lambda: chip.io[0x190418 // 4] & 0xFFFF
    was = lit()
    computer.sleep(50)
    check("the screen goes dark", was and not lit(), (was, lit()))
    for k in ("next", "prev", "down", "m"):
        u.key(k)
        computer.sleep(0.4)
    s = u.state()
    check("the first button only lights it", [y for _, y in player.trail(u, s["keys"])] == [0, 0, 6, 0] and lit() == was, player.trail(u, s["keys"]))
    computer.sleep(50)
    livetest.buttons(u)
    check("  which livetest.py knows", livetest.results[-1] and lit())
    computer.sleep(50)
    check("it is dark again", not lit())
    u.recover()
    computer.sleep(1)
    check("  and lit for the question whether the computer may take over", lit() == was, lit())
    computer.sleep(5)
    check("  after which it goes to USB recovery", chip.end == "recovery", chip.end)


def off(chip, computer, check):
    """Switched off with the cable in, it only looks so."""
    u = begun()
    u.key("power")
    computer.sleep(0.5)
    u.key("play")
    computer.sleep(1.5)
    check("the screen is dark", not chip.io[0x190418 // 4] & 0xFFFF)
    u, _ = livetest.found(5)
    check("  and the computer still finds it", u.words(0x102000, 1) == (0x4E4F4354,))
    chip.cable(False)
    computer.computer = False
    computer.sleep(3)
    check("without the cable it goes off", chip.end == "off", chip.end)
    chip.io[0x10020 // 4], computer.computer = 0x1F7, True
    chip.end = "recovery"
    chip.cable(True)
    u = begun()
    u.key("power")
    computer.sleep(0.5)
    u.key("play")
    computer.sleep(1.5)
    t = computer.now()
    out, e = said(player.main, ["recover"])
    check("from there it goes to USB recovery without a word", not e and chip.end == "recovery" and computer.now() - t < 2, (e, chip.end, computer.now() - t))


def caught(chip, computer, check):
    """The system never comes back from something that it does, but the watchdog is fed."""
    u, at = begun(), livetest.symbol("powermenu") & ~1
    code = bytes.fromhex("dff80480 c047 fde7") if at % 4 == 0 else bytes.fromhex("dff80880 c047 fde7 0000")
    chip.u.mem_write(at, code + struct.pack("<I", livetest.symbol("wdt_feed") | 1))  # ldr r8, [pc]; again: blx r8; b again
    chip.u.ctl_remove_cache(at, at + 16)
    u.recover()
    computer.sleep(25)
    check("caught for 25 s, it still answers", u.words(0x102000, 1) == (0x4E4F4354,) and chip.end is None, chip.end)
    computer.sleep(7)
    check("  after 30 s it goes to USB recovery all the same", chip.end == "recovery", chip.end)


RUNS = {"live": whole, "slow": slow, "cable": cable, "charger": charger, "person": person, "dark": dark, "off": off, "caught": caught}


def one(job):
    name, library, verbose = job
    log, chip = [], Chip(library)
    computer = Computer(chip)
    prepared(chip, computer)

    def check(what, ok, more=""):
        log.append(("ok    " if ok else "FAIL  ") + f"{what}" + ("" if ok or not more else f": {more}"))
        if verbose:
            print(log[-1], flush=True)
    said = io.StringIO()
    try:
        with contextlib.nullcontext() if verbose else contextlib.redirect_stdout(said):
            RUNS[name](chip, computer, check)
    except Exception as e:  # whatever it is, the others go on
        import traceback
        check(f"{type(e).__name__}: {e}", False, "".join(traceback.format_exc().splitlines(True)[-8:]))
    check("USB is off at the end", not chip.io[0] & 0x18000)
    check("nothing that the chip does not allow", not chip.complaint(), chip.complaint())
    return name, log + (said.getvalue().splitlines() if any(x.startswith("FAIL") for x in log) else []), computer.now()


def main(a):
    verbose = "-v" in a
    names, bad = [n for n in a if not n.startswith("-")] or list(RUNS), 0
    with tempfile.TemporaryDirectory() as d:
        library = Path(d) / "chip.so"
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-o", library, "-I", ROOT / "os/host", ROOT / "os/host/usbhw.c", ROOT / "os/host/usbboard.c"], check=True)
        with multiprocessing.Pool(1 if verbose else int(os.environ.get("JOBS", 4))) as pool:
            for name, log, secs in pool.imap(one, [(n, str(library), verbose) for n in names], 1):
                print(f"{name}: {secs:.0f} s of the player's time")
                for x in log if not verbose else ():
                    print(x)
                bad += any(x.startswith("FAIL") for x in log)
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
