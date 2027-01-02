#!/usr/bin/env python3
"""The finished system in an emulator, with the program that shows its storages as drives (needs the unicorn package, a C compiler and
mkfs.fat): tools/drivetest.py runs against it as it does against a real player, with all of the computer's side but libusb. As in
test_live.py, the chip and its USB controller are models. The storages are files here: the drivers for the flash and the card have
tests of their own, and what the screen shows is tested by sim/drive_test.py.

  test_drive.py [NAME...]    only these runs; -v shows what each of them prints"""
import contextlib
import ctypes
import functools
import io
import multiprocessing
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as A

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drivetest
import image
import livetest
import player
import test_live
import usb
import usbtest
from test_live import Chip, Computer, prepared
from test_usbtest import Model
from usbtest import OUT, Failed

sys.path.insert(0, str(player.ROOT / "sim"))
import drive_test  # noqa: E402
import fat  # noqa: E402
import wakes  # noqa: E402

SVC, ARGUMENTS = 2, (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)  # 2: what the emulator calls it
SHIFT = 8  # the sectors before the first page of the flash that begins with a block
NAMES = "own", "card"
STUB = bytes.fromhex("00df7047")  # svc 0; bx lr
STAYS = 0x137DA0  # what a restart leaves in the main memory, from here on


class Player(Chip):
    """With storages. Each function of their drivers is a call of this one."""

    def __init__(self, library, own, card, writes):
        super().__init__(library)
        self.own, self.card, self.writes = own, card, writes
        self.there, self.log, self.slow = card is not None, [], 1
        self.may_restart, self.restarts = False, 0
        self.parts = image.build(bytes(512), [[name, bytes(32), body] for name, body in image.added(self.files())])
        ours = next(at for name, at, *_ in image.listing(self.parts) if name == image.OURS)
        self.names = {ours + at: name for name, at, *_ in image.listing(self.parts[ours * 512:])}
        self.has_read, self.reads = [], 0  # parts of the system, in this order; and so often anything of it
        self.at = {n: livetest.symbol(n) for n in ("nand_sectors", "nand_writes", "sd_sectors", "sd_locked", "sd_id")}
        self.does = {  # name: how many arguments it takes, and what it does
            "nand_init": (0, self.nand_init), "nand_read": (3, lambda *a: self.move(self.own, 0, *a)), "nand_write": (3, lambda *a: self.move(self.own, 1, *a)),
            "nand_system": (3, self.nand_system),
            "nand_block": (1, lambda at: (at + 16383 - SHIFT) // 16384 * 16384 + SHIFT), "nand_writable": (0, lambda: self.writes),
            **{n: (0, lambda: 0) for n in ("nand_closed", "nand_tidy", "nand_due", "nand_flush", "nand_lend", "nand_room", "nand_leave")},
            "sd_init": (0, self.sd_init), "sd_here": (0, lambda: self.there), "sd_read": (3, lambda *a: self.move(self.card, 0, *a)),
            "sd_write": (3, lambda *a: self.move(self.card, 1, *a)), "sd_flow": (4, lambda at, n, buf, write: self.move(self.card, write, at, n, buf)),
            "sd_end": (0, lambda: 0)}

    def files(self):
        """What the system reads of itself"""
        return image.built(image.ADD)

    def put(self, at, data):
        """Into the memory. The emulator keeps what it has made of the code there, and does not notice by itself that there is another one now."""
        self.u.mem_write(at, data)
        self.u.ctl_remove_cache(at, at + len(data))

    def nand_system(self, at, n, to):
        self.reads += 1
        self.has_read += [self.names[at]] if at in self.names else []
        self.put(to, self.parts[at * 512:(at + n) * 512].ljust(n * 512, b"\0"))

    def nand_init(self):
        self.replace()  # once more: some of them lie in a part of the system that it has only just copied to its place
        self.u.mem_write(self.at["nand_sectors"], struct.pack("<I", len(self.own) // 512))
        self.u.mem_write(self.at["nand_writes"], bytes((self.writes,)))

    def sd_init(self):
        if not self.there:
            return 1
        for n, v in ("sd_sectors", struct.pack("<I", len(self.card) // 512)), ("sd_id", b"card"), ("sd_locked", b"\0"):
            self.u.mem_write(self.at[n], v)

    def move(self, store, write, at, n, buf):
        if store is self.card and not self.there or (at + n) * 512 > len(store):
            return 1
        assert 0x100000 <= buf and buf + n * 512 <= 0x138000, f"the DMA does not reach {buf:#x}"
        self.l.board_time(int((100 + n * 25) * self.slow))
        if write:
            store[at * 512:(at + n) * 512] = self.u.mem_read(buf, n * 512)
            self.log.append((store is self.card, at, n))
        else:
            self.put(buf, bytes(store[at * 512:(at + n) * 512]))

    def replace(self):
        """The first instruction of each of these functions calls this program, the second returns."""
        self.calls = {(livetest.symbol(name) & ~1) + 2: does for name, does in self.does.items()}
        for at in self.calls:
            self.put(at - 2, STUB)

    def replaced(self):
        """But for the one that lies where decoders go later"""
        return all(self.u.mem_read(at - 2, len(STUB)) == STUB for at, does in self.calls.items() if does is not self.does["nand_init"])

    def jump(self, entry):
        """What only the start needs is packed in the system's file, and has a sum (tools/mkstart.py). So its first lines run before anything
        is replaced, up to the first one that they have unpacked."""
        self.entry = livetest.symbol("__codec_start") & ~1
        self.u.emu_start(entry | 1, self.entry)
        self.replace()
        self.loaded = [(at, bytes(self.u.mem_read(at, n))) for at, n in ((0x100000, STAYS - 0x100000), (0x158000, 0x8000))]
        super().jump(self.entry)

    def step(self, us=100, count=9600):
        if self.end == "a restart" and self.may_restart:
            self.boot()
        super().step(us, count)

    def boot(self):
        """After a restart the boot loader brings the system back into the memory, and USB is off. It is as if it had been installed: one that is
        only tried would go to USB recovery."""
        self.restarts += 1
        now, kept = self.us.value, {at: self.io[at // 4] for at in (0x10020, 0x10028, 0x1002C, 0x10040, 0x10064, 0x1C0234)}
        self.l.board_start()
        self.us.value = self.fed.value = now
        kept[0x10028] &= 1 << 30  # only the cable: on the player the other bits, what has woken it, are cleared by what the system writes there
        for at, v in kept.items():
            self.io[at // 4] = v
        for at, data in (*self.loaded, (player.TRIAL, bytes(8))):
            self.put(at, data)
        super().jump(self.entry)

    def trap(self, u, n, _):
        pc = u.reg_read(A.UC_ARM_REG_PC) & ~1
        if n != SVC or pc not in self.calls:
            return super().trap(u, n, _)
        count, f = self.calls[pc]
        u.reg_write(A.UC_ARM_REG_R0, int(f(*(u.reg_read(r) for r in ARGUMENTS[:count])) or 0))


class Desk(Computer):
    """A computer that uses the drives as well"""

    def __init__(self, chip):
        super().__init__(chip)
        self.config, self.claimed = b"", False

    def enumerate(self):
        super().enumerate()
        for t in self.toggles.values():
            t.value = 0
        self.config = self.control(0x80, 6, 0x200, size=255)

    def poll(self):
        if not self.about[4] and not self.claimed:
            Model.poll(self)

    def system_drives(self):
        """usb.system_drives()"""
        there = self.looks()
        if not there or len(there["drives"]) < 2:
            return None
        return [usb.Drive(name, f"/dev/{x[0]}", x[1] * 512, block, not x[2]) for n, (name, block) in enumerate((("storage", 1024), ("card", 512))) for x in [there["drives"][n]] if x[1]]

    # ---- libusb
    def libusb_open_device_with_vid_pid(self, _, vendor, product):
        self.hub()
        return self.number

    def libusb_get_config_descriptor(self, dev, n, to):
        """Of one interface"""
        c, ends = self.config, []
        for i in range(18, len(c), 7):
            ends.append(usb.Endpoint(length=7, type=5, address=c[i + 2], attributes=c[i + 3], max_packet=struct.unpack_from("<H", c, i + 4)[0]))
        self.keep = ends = (usb.Endpoint * max(len(ends), 1))(*ends)
        alt = usb.Alt(number=0, endpoints=c[13], cls=c[14], sub=c[15], protocol=c[16], endpoint=ends)
        self.keep2 = usb.Interface(alt=ctypes.pointer(alt), alts=1), alt
        self.about_config = usb.Config(interfaces=1, value=1, interface=ctypes.pointer(self.keep2[0]))
        ctypes.cast(to, ctypes.POINTER(ctypes.POINTER(usb.Config)))[0] = ctypes.pointer(self.about_config)
        return 0

    def libusb_free_config_descriptor(self, _):
        pass

    def libusb_detach_kernel_driver(self, h, n):
        self.claimed = True
        return 0

    def libusb_claim_interface(self, h, n):
        return 0

    def libusb_release_interface(self, h, n):
        return 0

    def libusb_attach_kernel_driver(self, h, n):
        self.claimed, self.drives = False, {}
        return 0

    def libusb_bulk_transfer(self, h, endpoint, buf, n, done, ms):
        if h != self.number:
            return -4
        r, e = self.move(endpoint, buf.raw[:n], limit=ms) if not endpoint & 0x80 else self.move(endpoint, size=n, limit=ms)
        if endpoint & 0x80:
            ctypes.memmove(buf, r, len(r))
            r = len(r)
        done._obj.value = r
        return e

    def libusb_clear_halt(self, h, endpoint):
        try:
            self.clear(endpoint)
        except Failed as e:
            return e.code
        return 0


class Cable(drivetest.Cable):
    """The other thread of a real computer cannot run beside the emulator."""

    def both(self, transfer, ask):
        return self.l.both(transfer, ask)


def images():
    """As the simulator's test makes them: with songs, and as they are when a computer has copied more to them"""
    with tempfile.TemporaryDirectory() as d:
        drive_test.prepare(d)
        return {n: Path(d, n).read_bytes() for n in ("own.img", "own.new", "card.img", "card.new")}


def ready(chip):
    computer = Desk(chip)
    prepared(chip, computer)
    for m in usbtest, drivetest:
        m.time = computer
    drivetest.Cable, Cable.looks = Cable, staticmethod(computer.looks)
    drivetest.N, drivetest.eject, usbtest.eject = 6, lambda: None, lambda: None
    drivetest.files_read = None  # there is no system here that could mount them
    usb.system_drives, usb.eject = computer.system_drives, lambda: None
    return computer


def begun():
    livetest.start()
    u, _ = livetest.found(20)
    livetest.settled(u)
    return drivetest.opened(u)


def whole(chip, computer, check):
    """tools/drivetest.py from the first line to the last. It does not write."""
    livetest.start()
    usbtest.computer = lambda: ["nothing"]
    check("drivetest.py is content", drivetest.main([]) == 0)
    check("nothing was written", chip.card or not chip.log, chip.log[:5])  # the system itself saves something on a card

def some(chip, computer, check):
    """Single tests of it, by their names"""
    before = computer.now()
    out = test_live.said(drivetest.main, ["given up", "no such test"])[0]
    check("a name that it does not know: it says which there are, and leaves the player alone", "requests that are given up; " in out and computer.now() == before, out)
    check("files are only written when it is told so", "files are read" in (out := test_live.said(drivetest.main, ["files are written"])[0]) and "are written" not in out.split("The tests:")[1], out)
    livetest.start()
    usbtest.computer = lambda: ["nothing"]
    for words, names in (["given up", "broken off"], ["the two drives", "broken off", "requests that are given up"]), (["card: "], ["the two drives", "card: speed", "card: places", "card: refused", "the system finds them"]):
        out = test_live.said(drivetest.main, words)[0]
        check(f"only {words}", [x for x in drivetest.TESTS if f"\nok    {x}: " in out] == names and "BAD" not in out, out)


def slow(chip, computer, check):
    """At a port that is no faster than 12 Mbit/s"""
    computer.high = 0
    whole(chip, computer, check)


def writer(chip, u):
    """The drives, opened by the computer itself"""
    c = drivetest.Cable()
    c.take()
    d = drivetest.Drives(c, u)
    d.who()
    d.free = [unit for unit in (0, 1) if d.size[unit] and not d.locked[unit]]
    return c, d


def put(d, unit, at, data):
    """at in sectors"""
    b = d.block[unit]
    d.sure(struct.pack(">BBIBHB", 0x2A, 0, at * 512 // b, 0, len(data) // b, 0), unit=unit, out=data)


def differences(old, new, step):
    """[(sector, bytes)] in pieces of up to 120 KB"""
    out, at = [], 0
    while at < len(new):
        n = 0
        while at + n < len(new) and n < 122880 and old[at + n:at + n + step] != new[at + n:at + n + step]:
            n += step
        if n:
            out.append((at // 512, new[at:at + n]))
        at += n or step
    return out


def to_copy(chip, d):
    """[(drive, sector, bytes)]: what a computer writes to put the new songs there"""
    now = {unit: bytes((chip.own, chip.card)[unit]) for unit in d.free}  # the system may have saved something since the start
    work = [(unit, *x) for unit in d.free for x in differences(now[unit], chip.images[NAMES[unit] + ".new"], d.block[unit])]
    random.Random(1).shuffle(work)
    return work


def copied(chip, computer, check):
    """New songs on each that can be written, as a computer copies them, while the other one is read; then the player goes on with them."""
    u, files = begun(), chip.images
    c, d = writer(chip, u)
    check("both can be written", d.free == [0, 1], d.locked)
    for k, (unit, at, data) in enumerate(to_copy(chip, d)):
        put(d, unit, at, data)
        if not k % 5:
            d.read(1 - unit, k * 65536, 65536)
    for unit in 0, 1:
        d.sure((0x35, *bytes(9)), unit=unit)
    stores = [(NAMES[unit], (chip.own, chip.card)[unit]) for unit in d.free]
    check("everything is in the storages as soon as the computer is told so", all(store == files[n + ".new"] for n, store in stores))
    d.ejected()
    c.give_back()
    u.close()
    u, _ = livetest.found(5)
    drivetest.left(u, True)
    for n, store in stores:
        with tempfile.NamedTemporaryFile() as f:
            f.write(store)
            f.flush()
            wrong = drive_test.look(f.name, True, True)
        check(f"the new songs are on it, and it is in order: {n}", not wrong, wrong)


def alarm(chip, computer, check, gone=False):
    """An alarm rings while songs are copied. What it needs for that is a part of the firmware image: it has to be in the memory before the computer has the
    storages, and to stay there. gone: when it is time the card is out, and nothing of the image can be read any more. What is to be seen, and every
    other case: sim/drive_test.py"""
    path, kept = "/A02OS.ALM", wakes.alm(wakes.wake("7:00", wakes.EVERY))
    with tempfile.NamedTemporaryFile() as f:
        def with_file(image):
            Path(f.name).write_bytes(image)
            v = fat.Volume(fat.opened(f.name))
            v.add(path, kept)
            v.settle()
            return Path(f.name).read_bytes()
        chip.own[:], chip.images = with_file(chip.own), {**chip.images, "own.new": with_file(chip.images["own.new"])}
    chip.l.board_clock(("2026-12-30 06:58:00" + wakes.chip("2026-12-30 07:00")).encode())  # what is to ring is worked out before the computer has the storages
    u = begun()
    c, d = writer(chip, u)
    work, rng, played = to_copy(chip, d), random.Random(2), ctypes.c_uint32.in_dll(chip.l, "board_played")
    at = {n: livetest.symbol(n) for n in ("ringing", "keys_lock", "chime_n", "audio_underruns")}
    value = lambda n: chip.words(at[n] & ~3, 1)[0] >> 8 * (at[n] & 3) & (0xFF if n == "ringing" else 0xFFFFFFFF)
    stays, reads = (player.ROOT / "os/parts/usb_stays.bin").read_bytes(), chip.reads

    def copies(secs, until=lambda: False):
        """The songs go there, again and again, and what has arrived is read. The longest time that the computer waits for one of them"""
        longest, end, there = 0, computer.now() + secs, []
        while computer.now() < end and not until():
            for one in rng.choices(work, k=3):
                t = computer.now()
                put(d, *one)
                longest = max(longest, computer.now() - t)
                there.append(one)
            unit, sector, data = rng.choice(there)
            t = computer.now()
            if d.read(unit, sector * 512, len(data)) != data:
                raise Failed(f"drive {unit}, sector {sector}: it reads something else than was written")
            longest = max(longest, computer.now() - t)
            computer.sleep(rng.choice((0, 0, 0.02, 0.1)))
        return longest

    chip.u.mem_write(at["keys_lock"], b"\1\0\0\0")
    before = copies(1)
    if gone:
        chip.there, chip.parts, work = False, bytes(len(chip.parts)), [x for x in work if not x[0]]
    chip.l.board_clock(("2026-12-30 06:59:59" + wakes.chip("2026-12-30 07:00")).encode())
    t = computer.now()
    began = copies(3, lambda: value("ringing"))
    check("it rings while songs are copied", value("ringing") and computer.now() - t < 1.5, computer.now() - t)
    t, n, gaps = computer.now(), played.value, value("audio_underruns")
    rings = copies(4)
    t, n = computer.now() - t, played.value - n
    check("  without a gap", value("audio_underruns") == gaps and abs(n * 0.048 - t) < 0.2, (value("audio_underruns") - gaps, n, t))
    check("  and the computer waits no longer than usual", max(began, rings) < before + 0.1, (before, began, rings))
    chip.button(0x100)
    t = computer.now()
    copies(3, lambda: not value("ringing"))
    check("any button ends it, also a locked one", not value("ringing") and value("chime_n") == 0xFFFFFFFF and computer.now() - t < 1, (value("ringing"), value("chime_n"), computer.now() - t))
    copies(1)
    check("  the buttons are locked again, and it does not ring once more", value("keys_lock") == 1 and not value("ringing"), (value("keys_lock"), value("ringing")))
    check("  what it needs was there before, and is there unchanged", "NOCCOPY1APP" in chip.has_read and chip.reads == reads and
          chip.u.mem_read(livetest.symbol("usb_stays_part"), len(stays)) == stays, (chip.has_read, chip.reads - reads))
    if gone:
        c.give_back()
        return u.close()
    for one in work:
        put(d, *one)
    d.ejected()
    check("everything is in the storages", chip.own == chip.images["own.new"] and chip.card == chip.images["card.new"])
    c.give_back()
    u.close()
    u, _ = livetest.found(5)
    chip.u.mem_write(at["keys_lock"], bytes(4))
    drivetest.left(u, True)
    there = {}
    for name, storage in (("own", chip.own), ("card", chip.card)):
        with tempfile.NamedTemporaryFile() as f:
            Path(f.name).write_bytes(storage)
            there[name] = fat.Volume(fat.opened(f.name)).files().get(path, b"")
    again = wakes.moment("2026-12-30 07:08")  # the player keeps its files on the card while there is one
    told = wakes.alm(wakes.wake("7:00", wakes.EVERY, later=1), next=again, nap=again)
    check("the file of the alarms says that it rings again in eight minutes", there["card"] == told[:len(there["card"]) or 1], there["card"][:40].hex())
    check("  the one in the other storage is as it was", there["own"] == kept, there["own"][:40].hex())
    check("  and so says the clock, with the minute before that", chip.words(0xC0030008, 1)[0] == 7 << 16 | 7 << 8 | 2, hex(chip.words(0xC0030008, 1)[0]))


def pulled(chip, computer, check):
    """The cable comes out while something is written: what the computer was told to be there is there."""
    u = begun()
    for k in range(6):
        c, d = writer(chip, u)
        rng, sure = random.Random(k), {}
        chip.later(rng.randrange(20, 400), chip.cable, False)
        chip.slow = rng.choice((0.3, 1, 4))
        try:
            while True:
                unit, n = rng.choice(d.free), rng.choice((2, 8, 128, 240))
                at, data = rng.randrange(1000 // n + 1, 60000 // n) * n, rng.randbytes(n * 512)
                for i in range(n):  # until it is said that they are written nobody knows
                    sure[unit, at + i] = None
                put(d, unit, at, data)
                sure.update({(unit, at + i): data[i * 512:i * 512 + 512] for i in range(n)})
        except Failed as e:
            code = e.code
        c.close()
        computer.computer = False
        computer.sleep(1)
        lost = [x for x, v in sure.items() if v and (chip.own, chip.card)[x[0]][x[1] * 512:x[1] * 512 + 512] != v]
        check(f"pulled out: {sum(v is not None for v in sure.values())} sectors are there", not lost and code, (lost[:5], code))
        computer.computer = True
        chip.cable(True)
        if not k % 2:  # some seconds later it is a new one
            computer.sleep(0.3)
        check("  and it goes on", drivetest.until(lambda: drivetest.shows() == 2, 15) is not None, drivetest.shows())
        u, _ = livetest.found(5)
    u.key("power")
    computer.sleep(0.5)
    u.key("play")
    computer.sleep(3)
    chip.cable(False)
    computer.computer = False
    computer.sleep(3)
    check("it can be switched off", chip.end == "off", chip.end)


def asked(chip, computer, check):
    """A program on the computer has the drives come and go, as "nocturne add" does, and nobody touches the player."""
    livetest.start()
    u, _ = livetest.found(20)
    livetest.settled(u)
    light = (player.ROOT / "os/parts/light.bin").read_bytes()
    check("the light of the start was read over what the start had done with", chip.has_read.count("NOCLIGHTCOD") == 1 and chip.u.mem_read(chip.entry, len(light)) == light, chip.has_read)
    can = "can" if chip.writes else "cannot"
    out = test_live.said(player.main, ["state"])[0]
    check("before that it says what can be written", f"storages: the built-in one, {can} be written; the card, can be written\n" in out and "asked for" not in out, out)
    u.close()

    def goes(what, block=lambda c, d: None, end=5):
        """Shows them, has the block use them, and looks whether the player is in its menus afterwards"""
        t = computer.now()
        with usb.drives() as found:
            sizes = [("storage", len(chip.own), 1024, bool(chip.writes)), ("card", len(chip.card), 512, True)]
            check(f"{what}: the drives are there", [(d.name, *d[2:]) for d in found] == sizes, found)
            t = computer.now() - t
            u = usb.Running()
            assert u.open(usb.RUNNING)
            c, d = writer(chip, u)
            block(c, d)
            c.give_back()
            c.close()
            u.close()
            left = computer.now()
        u, _ = livetest.found(20)
        s = player.fields(u)
        check(f"  it is back in its menus: {t:.1f} s to them, {computer.now() - left:.1f} s back", s["screen"] == 0 and not s["wish"] and computer.now() - left < end, (s["screen"], s["wish"]))
        return u

    def copies(c, d):
        for unit in d.free:
            for at, data in differences(bytes((chip.own, chip.card)[unit]), chip.images[NAMES[unit] + ".new"], d.block[unit]):
                put(d, unit, at, data)
            d.sure((0x35, *bytes(9)), unit=unit)

    goes("copying", copies).close()
    wrong = [n for n, store in (("own", chip.own), ("card", chip.card)) if (n == "card" or chip.writes) and store != chip.images[n + ".new"]]
    check("  the new songs are there", not wrong, wrong)
    goes("ejecting", lambda c, d: d.ejected()).close()
    drivetest.opened(goes("once more")).close()
    e = test_live.said(usb.show, False)[1]
    u, _ = livetest.found(20)
    s = player.fields(u)
    check("somebody has opened them at the player: they go, too", not e and s["screen"] == 0 and not s["wish"], (e, s["screen"], s["wish"]))
    livetest.home(u)
    u.key("power")
    computer.sleep(0.5)
    u.key("play")
    u.close()
    computer.sleep(4)
    chip.may_restart = True
    goes("switched off at the cable").close()
    check("  it had to start for that, once", chip.restarts == 1, chip.restarts)
    chip.may_restart = False
    busy = livetest.symbol("app_busy")
    chip.u.mem_write(busy, b"\2")  # as while a copy goes on in Files
    e, out = test_live.said(usb.show, True)[1], test_live.said(player.main, ["state"])[0]
    check("not while something is going on: it is said so, and nothing changes", "busy just now" in e and "but it is busy" in out and usb.shows() == 1, (e, out, usb.shows()))
    chip.u.mem_write(busy, b"\0")
    usb.show(True)
    computer.sleep(1)
    out = test_live.said(player.main, ["state"])[0]
    check("the state tells of the drives", f"storage as drive /dev/sda, {can} be written; card as drive /dev/sdb, can be written\n" in out and "they are there" in out, out)
    computer.sleep(20)
    check("a program that is gone: it waits for a while", usb.shows() == 2, usb.shows())
    computer.sleep(20)
    check("  and goes back by itself", usb.shows() == 1, usb.shows())
    computer.computer = False
    chip.cable(False)
    computer.sleep(1)
    e = test_live.said(usb.show, True)[1]
    check("without a player it is said so", "No Nocturne is running" in e, e)


def given_up(chip, computer, check, seed):
    """A program that gives up on its requests, at both speeds and at ever other moments. This computer does one thing at a time: as long as it waits for
    an answer it fetches nothing from the drives, and in the middle of a transfer it asks."""
    c, d = writer(chip, begun())
    for high in 1, 0:
        computer.high = high
        c.restart()
        d.who()
        for k in range(2):
            try:
                more = d.given_up(1000 * seed + k)
            except Failed as e:
                return check(f"{computer.speed} Mbit/s, round {k + 1}", False, e)
            check(f"{computer.speed} Mbit/s, round {k + 1}: {more}", True)


def noted(chip, computer, check):
    """What the player remembers of its last events, for whoever looks for a mistake"""
    livetest.start()
    u, _ = livetest.found(20)
    livetest.settled(u)
    check("nothing before it has shown its drives", u.happened() == [])
    u.close()
    usb.show(True)
    computer.sleep(2)
    u, _ = livetest.found(10)
    c = drivetest.Cable()
    c.take()
    drivetest.Drives(c, u).who()
    lines = u.happened()
    check("the last 48 events", len(lines) == 48 and lines[-1].split()[:4] == ["0", "us", "request", "f00052c0"], lines[-3:])
    check("  among them the commands as they came", sum(" 31 bytes came: " in x and " 55534243 " in x for x in lines) >= 6, lines)
    check("  and what was said to them", any(" status 0x0 " in x for x in lines), lines)
    check("  nothing had to be said twice", u.troubles()[1] == 0, u.troubles())
    c.move(OUT, b"nonsense" * 4)
    computer.sleep(0.1)
    shown = test_live.said(player.main, ["state"])[0]
    check("the state shows them, too: nonsense, and the halt after it", " 32 bytes came: " in shown and " 6e6f6e73 656e7365 6e6f6e73 " in shown and
          " the computer is to begin again, time 1 " in shown and "EP_IN=a00 EP_OUT=a00" in shown.split("what happened at its drives last:")[1].split("request f00052c0")[-1], shown)
    check("  and it is counted", u.troubles()[1] == 1, u.troubles())
    failed = test_live.said(drivetest.last_events, u)[0]
    check("a test that fails shows them, and the variables of the program", " 32 bytes came: " in failed and " wedged: 1\n" in failed, failed)
    c.close()
    u.close()


def cut_off(chip, computer, check):
    """The cable comes out when the name of a new song has arrived, but not yet that its place is taken. The player takes it, on both storages, as soon as the page
    is left, and before anything else"""
    u, song = begun(), drive_test.NEW_SONG
    c, d = writer(chip, u)
    with tempfile.TemporaryDirectory() as folder:
        now, new = Path(folder, "now"), Path(folder, "new")
        for unit in d.free:
            now.write_bytes((chip.own, chip.card)[unit])
            drive_test.copies(now, new)
            for at, data in differences(now.read_bytes(), new.read_bytes(), d.block[unit]):
                put(d, unit, at, data)
        c.close()
        chip.cable(False)
        computer.computer = False
        computer.sleep(1.5)
        check("nothing happens while it says so", "NOCCOPY2APP" not in chip.has_read)
        n = len(chip.log)
        chip.button(600)
        computer.sleep(4)
        check("both are put in order", chip.has_read.count("NOCCOPY2APP") == 2, chip.has_read[-5:])
        for unit in d.free:
            new.write_bytes((chip.own, chip.card)[unit])
            v = fat.Volume(fat.opened(new))
            said = [str(w) for w in v.check()]
            first = next(at for card, at, _ in chip.log[n:] if card == unit) * 512 - v.base
            check(f"the song is damaged, but its place is taken: {NAMES[unit]}", [w.partition(": ")[0] for w in said] == [song] and "instead of" in said[0], said)
            check("  that came first", v.fat_at * v.ss <= first < v.data_at * v.ss, (first, v.fat_at, v.data_at))


def checked(chip, computer, check):
    """Files looks whether the card is good: it writes marks all over it, and later it puts back what was there. A controller reaches nothing but the main
    memory, so what it is to read has to come there first: move() says so if it does not"""
    texts, at = set(), livetest.symbol("g_text") & ~1

    def draws(cpu, *_):
        texts.add(bytes(cpu.mem_read(cpu.reg_read(A.UC_ARM_REG_R3), 64)).split(b"\0")[0])
    chip.u.hook_add(UC_HOOK_CODE, draws, begin=at, end=at)
    livetest.start()
    u, _ = livetest.found(20)
    livetest.settled(u)
    livetest.home(u)
    before = bytes(chip.card)
    for key in (*["next"] * 3, "play", *["next"] * 8, "play", "next", "down", "play"):  # More, Files, the card's menu, its second row
        u.key(key)
        computer.sleep(0.5)
    check("the card is looked at", b"Check card" in texts, texts)
    check("  it is fine", drivetest.until(lambda: b"The card is fine" in texts, 60) is not None, texts)
    u.close()
    there = []
    for data in before, chip.card:
        with tempfile.NamedTemporaryFile() as f:
            Path(f.name).write_bytes(data)
            there.append(fat.Volume(fat.opened(f.name)).files())
    marks = {at for card, at, n in chip.log if card and n == 1}
    check("  marks were written, and all files are as they were", len(marks) > 3 and all(there[1].get(name) == data for name, data in there[0].items()), (marks, [*there[1]]))


# name: what is done, whether the built-in storage can be written, whether there is a card
RUNS = {"asked": (asked, 1, True), "asked, read only": (asked, 0, True), "reads": (whole, 0, False), "some": (some, 0, True), "slow": (slow, 0, True), "copied": (copied, 1, True), "alarm": (alarm, 1, True), "alarm, and nothing can be read": (functools.partial(alarm, gone=True), 1, True),
        "pulled": (pulled, 1, True), "cut off": (cut_off, 1, True),
        "noted": (noted, 0, True), "checked": (checked, 1, True), **{f"given up {k}": (functools.partial(given_up, seed=k), 0, True) for k in range(1, 9)}}


def one(job):
    name, library, files, verbose = job
    f, writes, card = RUNS[name]
    log, chip = [], Player(library, bytearray(files["own.img"]), bytearray(files["card.img"]) if card else None, writes)
    chip.images, computer = files, ready(chip)

    def check(what, ok, more=""):
        log.append(("ok    " if ok else "FAIL  ") + f"{what}" + ("" if ok or not more else f": {more}"))
        if verbose:
            print(log[-1], flush=True)
    said = io.StringIO()
    try:
        with contextlib.nullcontext() if verbose else contextlib.redirect_stdout(said):
            f(chip, computer, check)
    except Exception as e:  # noqa: whatever it is, the others go on
        import traceback
        check(f"{type(e).__name__}: {e}", False, "".join(traceback.format_exc().splitlines(True)[-8:]))
    check("it still runs", chip.end in (None, "off"), chip.end)
    check("the storages were those of this test all the time", chip.replaced())
    check("nothing that the chip does not allow", not chip.complaint(), chip.complaint())
    return name, log + (said.getvalue().splitlines() if any(x.startswith("FAIL") for x in log) else []), computer.now()


def main(a):
    verbose = "-v" in a
    names, bad, files = [n for n in a if not n.startswith("-")] or list(RUNS), 0, images()
    with tempfile.TemporaryDirectory() as d:
        library, root = Path(d) / "chip.so", test_live.ROOT
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-o", library, "-I", root / "os/host", root / "os/host/usbhw.c", root / "os/host/usbboard.c"], check=True)
        with multiprocessing.Pool(1 if verbose else int(os.environ.get("JOBS", 4))) as pool:
            for name, log, secs in pool.imap(one, [(n, str(library), files, verbose) for n in names], 1):
                print(f"{name}: {secs:.0f} s of the player's time")
                for x in log if not verbose else ():
                    print(x)
                bad += any(x.startswith("FAIL") for x in log)
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
