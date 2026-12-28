#!/usr/bin/env python3
"""Rehearses permanent installation against a simulated player: interruptions at every step, bad reads, bad writes.

  test_flash.py [--parts FOLDER] [--rounds N] [--seed N]

Uses a small made-up firmware; with --parts (the folder made by 'nocturne install') also the real one. The
simulated storage behaves like the maker's driver: writing the first sector also spoils the second copy, and finishing
a damaged firmware erases the boot records."""
import argparse
import builtins
import hashlib
import random
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash
import image
import parts
import usb

ERASED = b"\xff"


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

    # ---- power
    def valid(self, copy):
        try:
            image.parse(bytes(copy))
            return len(copy) == len(self.main)
        except (image.Bad, struct.error):
            return False

    def start(self, mark=False):
        self.ram, self.driver, self.error, self.back = {}, None, False, self.now + 2
        if not self.boot_records:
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

    # ---- what the computer sees
    def plugged(self):
        self.now += 0.01
        return None if self.now < self.back or self.state == "nocturne" else "normal" if self.state == "normal" else "recovery"

    def step(self):
        self.ops += 1
        if self.cut is not None and self.ops >= self.cut:
            self.cut = None
            if self.how == "computer":
                raise Cut
            self.start()
            raise usb.Problem("the cable came off")

    def command(self, cdb, out=None, size=0):
        interrupted = None
        try:
            self.step()
        except (Cut, usb.Problem) as e:
            interrupted = e
        if interrupted:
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
            if self.obeys and self.driver:  # without the storage driver the watchdog is not armed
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
            assert self.state == "recovery" and self.holds(flash.LOADER, "loader.bin")
            self.state = "loader"
        elif cmd == 0x21:
            assert self.state == "loader"
            if addr == flash.CODE:
                assert self.holds(flash.CODE, "scan.bin")
                self.answer = b"HW" + bytes(14) + self.chip_id + struct.pack("<I", flash.CHIP_AT) + bytes(8)
            else:
                assert self.holds(flash.CHIP_AT, "chip.bin")
                self.driver = next(d for d in ("read.bin", "write.bin") if self.holds(flash.CODE, d))
                self.answer = bytes(6) + b"NAFWSC\1" + bytes(20)
        elif cmd == 0x22:
            return struct.pack("<I", len(self.answer))
        elif cmd == 0x23:
            return self.answer
        elif cmd == 0x10:
            what, sec = addr >> 24, addr & 0xFFFFFF
            assert self.state == "loader" and self.driver and n <= 32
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


def rehearse(player, home, restore=False, person=True):
    """One run of the command. Returns None or the problem it ended with."""
    lines = []

    def say(*a, **k):
        text = " ".join(map(str, a))
        lines.append(text)
        if person and ("Switch the player off, then on again" in text):
            player.start()
        if person and "Waiting for the player" in text and player.state == "nocturne":
            player.state, player.back = "recovery", player.now + 8

    def opened(self, product):
        assert player.plugged() == ("normal" if product == usb.NORMAL else "recovery")
        self.h = True
        return True

    U = usb.Usb
    U.__init__ = lambda self: setattr(self, "h", None)
    U.open, U.close = opened, lambda self: None
    U.command = lambda self, cdb, out=None, size=0, status=True: player.command(cdb.ljust(16, b"\0"), out, size)
    flash.plugged, flash.eject, flash.time, flash.print = player.plugged, lambda: None, Clock(player), say
    flash.wait_for = lambda what, secs: [None for _ in iter(player.plugged, what)] is None or True
    try:
        flash.run(home, restore, "test")
        return None, lines
    except usb.Problem as e:
        return str(e), lines
    except Cut:
        return "computer stopped", lines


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
        KIT["original.lfi"] = orig
        parts.prepare = lambda *_, **__: dict(KIT)

        p, home, own, new = scene(orig)
        r, _ = rehearse(p, home)
        ops = p.ops
        check("first installation", r is None and p.main == new and p.finished == 1 and p.boot_records, r)
        p.start()
        check("it starts Nocturne", p.state == "nocturne" and p.second == new)
        done = p.finished
        r, lines = rehearse(p, home)
        check("installing the same version again changes nothing", r is None and p.finished == done and "already" in lines[-1], r)
        r, _ = rehearse(p, home, restore=True)
        check("restore", r is None and p.main == own and p.boot_records, r)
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

        # every single step, cut both ways, then the same command again
        bad, runs = [], 0
        for start in ("original", "nocturne"):
            for how in ("cable", "computer"):
                for k in range(1, ops + 1):
                    p, home, own, new = scene(orig)
                    if start == "nocturne":
                        assert rehearse(p, home)[0] is None
                        p.start()
                        p.ops = 0
                    p.cut, p.how, p.obeys = k, how, rng.random() < .8
                    r, _ = rehearse(p, home, restore=start == "nocturne")
                    good = own if start == "nocturne" else new
                    if r is not None:
                        r, _ = rehearse(p, home, restore=start == "nocturne")
                    runs += 1
                    if r is not None or p.main != good or not p.boot_records:
                        bad.append((start, how, k, r))
        check(f"cut at each of {ops} steps, installing and restoring, cable and computer ({runs} runs)", not bad, bad[:5])

        bad, attempts, twice = [], 0, 0
        for i in range(a.rounds):
            p, home, own, new = scene(orig)
            for attempt in range(12):
                faulty = attempt < 9
                p.bad_reads = rng.choice((0, .002, .02)) if faulty else 0
                p.bad_writes = rng.choice((0, .01, .05)) if faulty else 0
                p.cut, p.how, p.obeys = p.ops + rng.randrange(2 * ops) if faulty and rng.random() < .7 else None, rng.choice(("cable", "computer")), rng.random() < .8
                r, _ = rehearse(p, home)
                attempts += 1
                if not p.boot_records:
                    break
                if r is None:
                    break
            twice += attempt > 0
            if r is not None or p.main != new or not p.boot_records:
                bad.append((i, attempt, r))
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
