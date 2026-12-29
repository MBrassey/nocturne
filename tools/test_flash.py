#!/usr/bin/env python3
"""Rehearses permanent installation against a simulated player: interruptions at every step, bad reads, bad writes.

  test_flash.py [--parts FOLDER] [--rounds N] [--seed N]

Uses a small made-up firmware; with --parts (the folder made by 'nocturne install') also the real one. The
simulated storage behaves like the maker's driver: writing the first sector also spoils the second copy, and finishing
a damaged firmware erases the boot records."""
import argparse
import errno
import functools
import hashlib
import multiprocessing
import random
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash
import bootlogo
import image
import nocturne
import parts
import screen
import usb

ERASED = b"\xff"
PROGRAM, LOGO = random.Random(7).randbytes(bootlogo.PROGRAM), random.Random(8).randbytes(bootlogo.PICTURE)
bootlogo.KNOWN, bootlogo.MAKERS = hashlib.sha256(PROGRAM).hexdigest(), hashlib.sha256(LOGO).hexdigest()
OURS = bootlogo.picture()
image.sum32 = functools.lru_cache(20000)(image.sum32)  # the same contents are summed over and over


class Cut(BaseException):
    """The computer stops in the middle."""


class Player:
    def __init__(self, firmware, rng):
        self.main, self.second = bytearray(firmware), bytearray(firmware)
        self.rng, self.boot_records, self.state, self.back = rng, True, "normal", 0
        self.ram, self.driver, self.ops, self.cut, self.how = {}, None, 0, None, None
        self.bad_reads = self.bad_writes = 0
        self.model, self.chip_id, self.mark = 0x3051, parts.CHIP, False
        self.now, self.answer, self.error, self.first_write = 0.0, b"", False, None
        self.finished, self.obeys = 0, True
        self.count, self.allowed, self.busy = 1, True, False
        self.lost = False  # until it is opened again
        self.hangs, self.guard, self.stuck = [], False, 0  # hangs: at which calls of the maker's programs (1, 2, ...)
        self.starts, self.hang_feeds = 0, False
        self.order, self.areas = bytes(rng.sample(range(40), 11)), {}
        for b in sorted(rng.sample(range(1, 30), 2)):
            d = PROGRAM + LOGO + bootlogo.BEHIND + bytes(1000)
            self.areas[b] = [d.ljust(11 * 8192, b"\0")[i:i + 8192] for i in range(0, 11 * 8192, 8192)]
        self.never_starts, self.area_writes, self.logo_fails = False, 0, 0
        self.pictures, self.screen_breaks = 0, 0  # it breaks at that picture

    # ---- power
    def valid(self, copy):
        try:
            image.parse(bytes(copy))
            return len(copy) == len(self.main)
        except (image.Bad, struct.error):
            return False

    def start(self, mark=False):
        self.ram, self.driver, self.error, self.back = {}, None, False, self.now + 2
        self.lit, self.hung, self.guard, self.no_drawing = 0, False, False, False
        if not any(self.starts_from(b) for b in self.areas):
            self.never_starts = True
        if not self.boot_records or self.never_starts:
            self.state = "recovery"
            return
        if self.valid(self.main):
            self.second = bytearray(self.main)
        elif self.valid(self.second):
            self.main = bytearray(self.second)
        else:
            self.state = "recovery"
            return
        self.state = "recovery" if mark else "nocturne" if b"A02OS   BIN" in self.main[0x200:0x2000] else "normal"

    def area(self, b):
        return b"".join(self.areas[b])[:bootlogo.SECS * 512]

    def starts_from(self, b):
        return self.areas[b] is not None and bootlogo.known(self.area(b))

    def logos(self):
        return [bootlogo.shown(self.area(b)) for b in self.areas]

    def store_area(self, block, sec, data, power_lost=False):
        others = [b for b in self.areas if b != block]
        assert len(others) == 1 and self.starts_from(others[0]), "the other copy would not start"
        self.area_writes += 1
        x = bytearray(data)
        if not sec:
            h, k = struct.unpack_from("<HH", x)
            struct.pack_into("<H", x, 0, (h + 2 * k) & 0xFFFF)
            self.areas[block] = [ERASED * 8192] * 11
        if power_lost:
            x = x[:self.rng.randrange(len(x) + 1)]
        if self.logo_fails and self.rng.random() < self.logo_fails and x:
            x[self.rng.randrange(len(x))] ^= 4
        for i in range(0, len(x), 8192):
            if sec // 16 + i // 8192 < 11:
                self.areas[block][sec // 16 + i // 8192] = bytes(x[i:i + 8192]).ljust(8192, ERASED)

    # ---- what the computer sees
    def plugged(self):
        self.now += 0.01
        return None if self.now < self.back or self.state == "nocturne" else "normal" if self.state == "normal" else "recovery"

    def found(self):
        return [self.plugged()] * self.count if self.plugged() else []

    def step(self):
        self.ops += 1
        if self.cut is not None and self.ops >= self.cut:
            self.cut = None
            if self.how == "computer":
                raise Cut
            self.start()
            self.lost = True
            raise usb.Problem("the cable came off")

    def command(self, cdb, out=None, size=0):
        interrupted = None
        if self.lost or self.hung:
            raise usb.Problem("no answer")
        try:
            self.step()
        except (Cut, usb.Problem) as e:
            interrupted = e
        if interrupted:
            if cdb[0] == 0xCD and out and isinstance(self.driver, int) and struct.unpack_from("<I", cdb, 1)[0] == 0x10:
                self.store_area(self.driver, struct.unpack_from("<I", cdb, 9)[0] & 0xFFFFFF, out, power_lost=True)
                if self.how != "computer":
                    self.start()
            if cdb[0] == 0xCD and out and self.driver == "write.bin" and struct.unpack_from("<I", cdb, 1)[0] == 0x10:
                self.store(struct.unpack_from("<I", cdb, 9)[0], out[:self.rng.randrange(len(out) + 1)], power_lost=True)
                if self.how != "computer":
                    self.start()
            raise interrupted
        if self.state == "normal":
            if cdb[0] == 0xCC:
                return b"ACTIONSUSBD"
            self.state, self.back = "recovery", self.now + 2
            return bytes(2)
        if cdb[0] == 0xB0:
            if self.obeys and (self.driver or self.guard):  # without the storage driver the watchdog is not armed
                self.start(self.ram.get(flash.MARK) == flash.STAY)
            return b""
        if cdb[0] == 0xCC:
            if self.state == "loader":  # it ignores this one: no answer at all
                raise usb.Problem("no answer")
            return b"\0CADFUD" + struct.pack(">H", self.model) + bytes(9)
        assert cdb[0] == 0xCD, cdb
        cmd, n, addr = struct.unpack("<BIII3x", cdb)[1:]
        if cmd == 0x13:
            for a in [a for a in self.ram if addr < a < addr + len(out)]:
                del self.ram[a]
            for a in sorted(self.ram):
                if a + len(self.ram[a]) == addr:
                    self.ram[a] += out
                    return b""
            self.ram[addr] = out
        elif cmd == 0x20:
            assert self.state == "recovery"
            if addr == nocturne.ENTRY:
                assert all(self.ram.get(a, b"").startswith((nocturne.ROOT / f).read_bytes()) for a, f in nocturne.IMAGE)
                self.state = "nocturne"
                return b""
            assert self.holds(flash.LOADER, "loader.bin")
            self.state = "loader"
        elif cmd == 0x21:
            assert self.state == "loader"
            if addr == screen.CODE and self.ram[screen.JOB][0] in (2, 3):
                assert self.ram[addr] == (screen.ROOT / "os/boot/panel.bin").read_bytes() and len(self.ram[screen.JOB]) == 12
                self.guard = self.ram[screen.JOB][0] == 2
                assert not self.guard or self.ram[flash.MARK] == flash.STAY
                return b""
            if addr == bootlogo.CODE:
                assert self.driver is not None and self.ram[addr] == (screen.ROOT / "os/boot/page.bin").read_bytes()
                what, block, page, at = struct.unpack("<4H", self.ram[bootlogo.JOB])
                if what == 0:
                    self.answer = struct.pack("<3H", 2, 32, 128).ljust(16, b"\0") + struct.pack("<2H", *self.areas).ljust(16, b"\0") + self.order.ljust(16, b"\77")
                elif what == 1:
                    self.page = self.areas[block][self.order.index(page)]
                    self.answer = struct.pack("<II", 1, 16).ljust(48, b"\0")
                else:
                    self.answer = self.page[at:at + 2048]
                return b""
            if addr != screen.CODE:
                assert self.guard, "nothing gets the player out of a hang"
                self.starts += 1
                if self.starts in self.hangs:
                    self.stuck += 1
                    if self.hang_feeds:
                        self.obeys, self.hung = False, True  # only a person can restart it
                    else:
                        self.start(True)
                        self.lost = True
                    raise usb.NoReply("no answer")
            if addr == screen.CODE:
                assert not self.no_drawing, "the player hangs here"
                assert self.driver and self.ram[addr] == (screen.ROOT / "os/boot/panel.bin").read_bytes()
                start, x, y, w, h = struct.unpack("<I4H", self.ram[screen.JOB])
                assert start == (self.lit == 0) and x + w <= 128 and y + h <= 160
                assert not w or len(self.ram[screen.PIXELS]) == 2 * w * h <= screen.ROOM
                self.lit += 1
                self.pictures += 1
                if self.pictures == self.screen_breaks:
                    self.obeys, self.hung = False, True
                    raise usb.Problem("no answer")
                return b""
            if addr == flash.CODE:
                assert self.ram[flash.CODE][:700] == flash.guarded(KIT["scan.bin"])[:700]
                self.answer = b"HW" + bytes(14) + self.chip_id + struct.pack("<I", flash.CHIP_AT) + bytes(8)
            else:
                assert self.holds(flash.CHIP_AT, "chip.bin")
                self.driver = next((d for d in ("read.bin", "write.bin") if self.holds(flash.CODE, d)), None)
                if self.driver is None:
                    self.driver = next(b for b in self.areas if self.ram[flash.CODE] == bootlogo.locked(KIT["write.bin"], b))
                self.answer = bytes(6) + b"NAFWSC\1" + bytes(20)
        elif cmd == 0x22:
            return struct.pack("<I", len(self.answer))
        elif cmd == 0x23:
            return self.answer
        elif cmd == 0x10:
            what, sec = addr >> 24, addr & 0xFFFFFF
            assert not self.guard, "the watchdog could end this"
            assert self.state == "loader" and self.driver is not None and n <= 32
            if isinstance(self.driver, int) and what == bootlogo.WRITE:
                assert len(out) in (16 * 512, 32 * 512)
                self.no_drawing = True
                self.store_area(self.driver, sec, out)
                return b""
            if what == flash.READ:
                got = bytearray(self.main[sec * 512:(sec + n) * 512])
                if self.rng.random() < self.bad_reads:
                    got[self.rng.randrange(len(got))] ^= 1 << self.rng.randrange(8)
                return bytes(got)
            assert self.driver == "write.bin", "write with the reading driver"
            if what == flash.WRITE:
                assert sec % 32 == 0 and len(out) == n * 512
                self.store(addr, out)
            else:
                assert what == flash.FINISH and n == 1 and out[510:] == b"\xaa\xbb"
                self.finished += 1
                self.no_drawing = True
                self.boot_records &= self.valid(self.main)
        else:
            raise AssertionError(cmd)
        return b""

    def holds(self, addr, name):
        return addr in self.ram and self.ram[addr] == KIT[name]

    def store(self, addr, data, power_lost=False):
        at = (addr & 0xFFFFFF) * 512
        if addr >> 24 != flash.WRITE:
            return
        if self.first_write:
            self.first_write()
        if at == 0:
            self.second[:512] = ERASED * 512
        size = min(16384, len(self.main) - at)
        if power_lost:
            self.main[at:at + size] = ERASED * size
        self.main[at:at + len(data)] = data
        if data and self.rng.random() < self.bad_writes:
            self.main[at + self.rng.randrange(len(data))] ^= 0x10


class Clock:
    def __init__(self, player):
        self.p = player

    def time(self):
        return self.p.now

    def sleep(self, s):
        self.p.now += s


def rehearse(player, home, restore=False, person=True, only_try=False):
    """One run of the command. Returns None or the problem it ended with."""
    lines = []

    def say(*a, **k):
        text = " ".join(map(str, a))
        lines.append(text)
        if person and flash.HOLD in text:
            player.start()
        if person and "Waiting for the player" in text and player.state == "nocturne":
            player.state, player.back = "recovery", player.now + 8

    def opened(self, product):
        assert player.plugged() == ("normal" if product == usb.NORMAL else "recovery")
        if not player.allowed:
            return False
        if player.busy:
            raise usb.Problem("Another program is using the player.")
        self.h, player.lost = True, False
        return True

    U = usb.Usb
    U.__init__ = lambda self: setattr(self, "h", None)
    U.open, U.close = opened, lambda self: setattr(self, "h", None)
    U.command = lambda self, cdb, out=None, size=0, status=True: player.command(cdb.ljust(16, b"\0"), out, size)
    flash.plugged, flash.found, flash.eject, flash.time, flash.print = player.plugged, player.found, lambda: None, Clock(player), say
    nocturne.plugged, nocturne.time, nocturne.print, nocturne.allow = player.plugged, Clock(player), say, lambda: None
    flash.progress.shown = None
    flash.wait_for = lambda what, secs: [None for _ in iter(player.plugged, what)] is None or True
    try:
        nocturne.start() if only_try else flash.run(home, restore, "test")
        return None, lines
    except usb.Problem as e:
        return str(e), lines
    except Cut:
        return "computer stopped", lines


def spread(items, work):
    """[work(x) for x in items], on several processors."""
    ctx, n, items = multiprocessing.get_context("fork"), 8, list(items)
    q = ctx.Queue()

    def part(i):
        try:
            q.put((i, [work(x) for x in items[i::n]]))
        except BaseException as e:
            q.put((i, repr(e)))
            raise
    jobs = [ctx.Process(target=part, args=(i,)) for i in range(n)]
    for j in jobs:
        j.start()
    got = dict(q.get() for _ in jobs)
    for j in jobs:
        j.join()
    for v in got.values():
        assert isinstance(v, list), v
    return [got[i % n][i // n] for i in range(len(items))]


def made_up(rng):
    """A small firmware with the files the image builder looks for."""
    names = ["KER_TEXTBIN", "KER_DATABIN", "KER_INITBIN", "MUSIC   AP ", *image.DONORS, "LAST    BIN"]
    files = [[n, bytes(32), rng.randbytes(0xA00 if n == "KER_INITBIN" else 36864 if n in image.DONORS else 5 * 512)] for n in names]
    head = bytearray(rng.randbytes(512))
    struct.pack_into("<I", head, 0, image.MAGIC)
    return image.build(bytes(head), files)


def main():
    global KIT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parts", type=Path)
    ap.add_argument("--rounds", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rng, failed = random.Random(a.seed), 0

    def check(what, ok, more=""):
        nonlocal failed
        failed += not ok
        print("PASS" if ok else "FAIL", what, "" if ok else more)

    def scene(orig, start=None):
        """A player with its own header fields and an empty computer."""
        head = bytearray(orig[:512])
        for s, e in flash.OWN:
            head[s:e] = rng.randbytes(e - s)
        own = flash.personal(orig, head)
        home = Path(tempfile.mkdtemp(dir=tmp))
        p = Player(flash.personal(start, head) if start else own, rng)

        def before_writing():
            saved = [f.read_bytes() for f in (home / "player").glob("original-*.lfi")]
            assert any(flash.kind(b, orig) == "original" for b in saved), "written without a copy of the original"
            p.first_write = None
        p.first_write = before_writing
        p.start()
        p.back = 0
        return p, home, own, flash.personal(image.make(orig), head)

    with tempfile.TemporaryDirectory() as tmp:
        orig = made_up(rng)
        image.KER_INIT = hashlib.sha256(image.parse(orig)[2][2]).hexdigest()
        KIT = {n: rng.randbytes(700) for n in parts.PARTS}
        KIT["scan.bin"] = KIT["scan.bin"][:0x1E] + bytes.fromhex("1a49c861") + KIT["scan.bin"][0x22:]
        w = bytearray(rng.randbytes(1500))
        for at, code in ((0x534, "3af81110"), (0x560, "0078"), (0x5A0, "2de9f74f")):
            w[at:at + len(code) // 2] = bytes.fromhex(code)
        KIT["write.bin"] = bytes(w)
        KIT["original.lfi"] = orig
        parts.prepare = lambda *_, **__: dict(KIT)

        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        ops = p.ops
        check("first installation", r is None and p.main == new and p.finished == 1 and p.boot_records and p.logos() == [OURS] * 2, r)
        p.start()
        check("it starts Nocturne", p.state == "nocturne" and p.second == new)
        done = p.finished
        r, lines = rehearse(p, home)
        check("installing the same version again changes nothing", r is None and p.finished == done and any("already" in x for x in lines), r)
        r, _ = rehearse(p, home, restore=True)
        check("restore", r is None and p.main == own and p.boot_records and p.logos() == [LOGO] * 2, r)
        files = image.parse(image.make(orig))
        files[-3][2] = rng.randbytes(len(files[-3][2]))
        p, home, own, new = scene(orig, image.build(orig[:512], files))
        r, _ = rehearse(p, home)
        check("upgrade on another computer", r is None and p.main == new, r)

        def refused(what, change, start=None):
            p, home, *_ = scene(orig, start)
            change(p, home)
            before = bytes(p.main)
            r, _ = rehearse(p, home)
            check(f"refused: {what}", r is not None and p.main == before and not p.finished and p.boot_records, r)

        def nothing(p, home):
            pass

        refused("other chip", lambda p, h: setattr(p, "model", 0x3052))
        refused("other storage", lambda p, h: setattr(p, "chip_id", bytes.fromhex("8984643ca50c0001")))
        files = image.parse(orig)
        files[3][2] = rng.randbytes(len(files[3][2]))
        refused("other firmware of the same size", nothing, image.build(orig[:512], files))
        files[3][2] += bytes(512)
        refused("larger firmware", nothing, image.build(orig[:512], files))

        def ruin(p, home=None):
            p.main[:512] = p.second[:512] = bytes(512)
            p.start()
        refused("damaged system, nothing known about it", ruin)

        def lose_copy(p, home):
            real = parts.save

            def save(path, data):
                real(path, data[:-1] + b"\0" if path.name.startswith("original-") else data)
            parts.save = save
        real_save = parts.save
        refused("the saved copy is damaged", lose_copy)
        parts.save = real_save
        p, home, *_ = scene(orig)
        ruin(p)
        r, _ = rehearse(p, home, restore=True)
        check("restore of a damaged player on another computer", r is None and p.valid(p.main), r)

        # the startup picture
        p, home, own, new = scene(orig)
        first = next(iter(p.areas))
        p.areas = {b: [rng.randbytes(8192)] + d[1:] for b, d in p.areas.items()}
        p.starts_from = lambda b: True  # another program that works too
        r, lines = rehearse(p, home)
        check("another boot program: its picture stays, Nocturne is installed", r is None and p.main == new and not p.area_writes and
              any("picture stays" in x for x in lines), (r, lines[-3:]))
        for which in (0, 1):
            p, home, own, new = scene(orig)
            b = list(p.areas)[which]
            p.areas[b] = [ERASED * 8192] * 11
            r, _ = rehearse(p, home)
            check(f"copy {which + 1} was bad before", r is None and p.logos() == [OURS] * 2 and not p.never_starts, r)
        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        n = p.area_writes
        r, lines = rehearse(p, home)
        check("the picture is there already: nothing is written", r is None and n == p.area_writes == 12, (r, n, p.area_writes))
        other = Path(tempfile.mkdtemp(dir=tmp))
        r, lines = rehearse(p, other, restore=True)
        check("restore on another computer: the picture stays", r is None and p.main == own and p.logos() == [OURS] * 2 and any("no copy" in x for x in lines), r)
        p, home, own, new = scene(orig)
        p.logo_fails = 1
        r, _ = rehearse(p, home)
        check("it is never kept correctly: the first copy is left alone", str(r).endswith(flash.PICTURE) and p.main == new and
              sorted(x == LOGO for x in p.logos()) == [False, True] and not p.never_starts, r)

        # what the person is told
        p, home, *_ = scene(orig)
        p.count = 2
        r, _ = rehearse(p, home)
        check("two players", "Two players" in str(r) and flash.UNCHANGED in str(r) and not p.ops, r)
        for state in ("normal", "recovery"):
            p, home, *_ = scene(orig)
            p.state, p.allowed = state, False
            r, _ = rehearse(p, home)
            check(f"no access to the player ({state})", "nocturne setup" in str(r) and p.now < 30, (r, p.now))
            p, home, *_ = scene(orig)
            p.state, p.busy = state, True
            r, lines = rehearse(p, home)
            check(f"another program uses the player ({state})", "Another program" in str(r) and not any(flash.HOLD in x for x in lines), r)
        p, home, own, new = scene(orig, image.make(orig))
        r, lines = rehearse(p, home, person=False)
        check("Nocturne runs and nobody opens USB recovery", "No player found" in str(r) and flash.WAITING in lines, r)
        for finished in (False, True):
            p, home, own, new = scene(orig, image.make(orig) if finished else None)
            p.obeys = False
            r, lines = rehearse(p, home)
            check(f"a player that has to be restarted by hand ({'finished' if finished else 'original'})",
                  r is None and p.main == new and any(flash.HOLD in x for x in lines), r)

        first, second = (f"Step {i + 1} of 4: {flash.STEPS[i][0]}" for i in (0, 1))
        for stage in (first, second):
            for error, text in ((KeyboardInterrupt(), "Stopped."), (OSError(errno.ENOSPC, "x"), "disk is full")):
                p, home, *_ = scene(orig)
                shown = flash.progress

                def stop(what, f, stage=stage, error=error):
                    if what == stage and f > .3:
                        raise error
                flash.progress = stop
                stop.shown = None
                r, _ = rehearse(p, home)
                flash.progress = shown
                check(f"{text} ({stage})", r is not None and r.startswith((text, "This computer's " + text)) and
                      r.endswith(flash.UNFINISHED if stage == second else flash.UNCHANGED), r)
                r, _ = rehearse(p, home)
                check("  and again", r is None and p.valid(p.main), r)

        for state in ("normal", "recovery", "loader"):
            p, home, own, _ = scene(orig)
            p.state = state
            r, _ = rehearse(p, home, only_try=True)
            check(f"only trying it ({state})", r is None and p.state == "nocturne" and p.main == own, r)
        p, home, own, _ = scene(orig)
        p.model = 0x3052
        r, _ = rehearse(p, home, only_try=True)
        check("only trying it: other chip", "different chip" in str(r) and p.state != "nocturne", r)

        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        shown = p.pictures
        check("the player shows progress, and starts by itself afterwards", r is None and shown > 20 and p.state == "nocturne", (r, shown, p.state))

        bad = []
        for feeds in (False, True):
            for hangs in ([1], [2], [3], [4], [1, 2, 3, 4], [1, 3, 5, 6], [2, 5, 6]):
                p, home, own, new = scene(orig)
                p.hangs, p.hang_feeds = hangs, feeds
                r, lines = rehearse(p, home)
                if r is not None or p.main != new or not p.stuck:
                    bad.append((feeds, hangs, p.stuck, r))
        check("the maker's programs hang: it goes on after the restart", not bad, bad)
        p, home, own, new = scene(orig)
        p.hangs, p.hang_feeds = list(range(1, 99)), False
        r, _ = rehearse(p, home)
        check("they hang every time: it gives up, nothing changed", r is not None and "storage chip" in r and p.main == own and p.stuck == flash.START_TRIES, r)

        def broken(k):
            rng.seed(f"screen {a.seed} {k}")
            p, home, own, new = scene(orig)
            p.screen_breaks = k
            r, _ = rehearse(p, home)
            if r is None:  # the very last one: all was done
                return None if p.main == new else (k, "not installed")
            before, p.obeys = p.pictures, True
            r, _ = rehearse(p, home)
            ok = r is None and p.main == new and p.pictures == before and not (home / "player/no-screen").exists()
            return None if ok else (k, r)
        bad = list(filter(None, spread(range(1, shown + 1), broken)))
        check("a screen that breaks the connection: the next run does without", not bad, bad[:5])

        # interrupted here, continued on a computer that knows nothing
        def elsewhere(k):
            rng.seed(f"other {a.seed} {k}")
            p, home, own, new = scene(orig)
            p.cut, p.how, asked = k, "cable", 0
            if rehearse(p, home)[0] is None:
                return None, 0
            other = Path(tempfile.mkdtemp(dir=tmp))
            p.first_write = None  # it looks into the first computer
            r, _ = rehearse(p, other)
            if "nocturne restore" in str(r):
                asked = 1
                r = rehearse(p, other, restore=True)[0] or rehearse(p, other)[0]
                ok = r is None and p.valid(p.main) and p.state != "normal"
            else:
                ok = r is None and p.main == new
            return None if ok and p.boot_records else (k, r), asked
        got = spread(range(1, ops + 1), elsewhere)
        bad, asked = [x for x, _ in got if x], sum(n for _, n in got)
        check(f"continued on another computer ({asked} times by way of restore)", not bad and asked <= 1, (bad[:5], asked))

        # one computer, two players: the first is left unfinished, the second installed, then the first continued
        p, home, own, new = scene(orig)
        p.first_write = lambda: setattr(p, "cut", p.ops)
        p.how = "cable"
        r = rehearse(p, home)[0]
        assert flash.UNFINISHED in r
        p.first_write, p.main[:512], p.second[:512] = None, ERASED * 512, ERASED * 512
        p.start()
        q, _, _, new_q = scene(orig)
        q.first_write = None
        r = rehearse(q, home)[0]
        check("a second player in between", r is None and q.main == new_q, r)
        r = rehearse(p, home)[0]
        check("the first one keeps its own header fields", r is None and p.main == new and not list((home / "player").glob("job*")), r)

        # every single step, cut both ways, then the same command again
        def cut_at(case):
            start, how, k = case
            rng.seed(f"cut {a.seed} {case}")
            p, home, own, new = scene(orig)
            if start == "nocturne":
                assert rehearse(p, home)[0] is None
                p.start()
                p.ops = 0
            p.cut, p.how, p.obeys = k, how, rng.random() < .8
            r, _ = rehearse(p, home, restore=start == "nocturne")
            if r is not None:
                r, _ = rehearse(p, home, restore=start == "nocturne")
            return None if r is None and not p.never_starts and p.main == (own if start == "nocturne" else new) and p.boot_records and p.logos() == [LOGO if start == "nocturne" else OURS] * 2 else (case, r)
        cases = [(start, how, k) for start in ("original", "nocturne") for how in ("cable", "computer") for k in range(1, ops + 1)]
        bad, runs = list(filter(None, spread(cases, cut_at))), len(cases)
        check(f"cut at each of {ops} steps, installing and restoring, cable and computer ({runs} runs)", not bad, bad[:5])

        def unlucky(i):
            rng.seed(f"random {a.seed} {i}")
            p, home, own, new = scene(orig)
            for attempt in range(12):
                faulty = attempt < 9
                p.bad_reads = rng.choice((0, .002, .02)) if faulty else 0
                p.bad_writes = rng.choice((0, .01, .05)) if faulty else 0
                p.logo_fails = rng.choice((0, .05, .3)) if faulty else 0
                p.cut, p.how, p.obeys = p.ops + rng.randrange(2 * ops) if faulty and rng.random() < .7 else None, rng.choice(("cable", "computer")), rng.random() < .8
                r, _ = rehearse(p, home)
                if not p.boot_records or p.never_starts or r is None:
                    break
            return None if r is None and p.main == new and p.boot_records and p.logos() == [OURS] * 2 and not p.never_starts else (i, attempt, r), attempt + 1
        got = spread(range(a.rounds), unlucky)
        bad, attempts, twice = [x for x, _ in got if x], sum(n for _, n in got), sum(n > 1 for _, n in got)
        check(f"random interruptions, bad reads and bad writes ({a.rounds} players, {attempts} runs, {twice} needed more than one)", not bad, bad[:5])

        if a.parts:
            KIT = parts.load(a.parts)
            if not KIT:
                raise SystemExit("the parts are not complete")
            orig = KIT["original.lfi"]
            image.KER_INIT = hashlib.sha256(next(f[2] for f in image.parse(orig) if f[0] == "KER_INITBIN")).hexdigest()
            p, home, own, new = scene(orig)
            r, _ = rehearse(p, home)
            check("real firmware: installation", r is None and p.main == new and p.boot_records, r)
            p.cut, p.how = p.ops + 2700, "cable"
            p.start()
            r, _ = rehearse(p, home, restore=True)
            check("real firmware: interrupted restore leaves it in recovery", r is not None and p.state == "recovery" and p.boot_records, r)
            r, _ = rehearse(p, home, restore=True)
            check("real firmware: restored exactly", r is None and p.main == own, r)
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
