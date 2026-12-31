#!/usr/bin/env python3
"""Runs os/boot/shot.bin in an emulator (needs the unicorn package) with a model of the display: the picture has to come back
although some of its points are read wrong, the display must not be asked for anything but reading, and everything else has to be
as it was before."""
import random
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emulator import watch
import shot

PADS = {0xC01C0004 + 4 * n: n for n in range(64)}
WIRES = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 43]
RESET, CLOCK, CTL, FIFO, OUT_OF_RESET = 0xC01C0004 + 4 * 21, 0xC0001034, 0xC01A0000, 0xC01A0014, 1 << 13
OURS = {0xC0000000, 0xC0001008, CLOCK, CTL, 0xC01A0008, 0xC01A000C, 0xC01A0010, FIFO, *(0xC01C0004 + 4 * n for n in WIRES)}


class Player:
    """What tools/shot.py needs of a player: memory, and calls."""

    def __init__(self, picture, regs, wrong, rng):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0x100000, 0x40000)
        u.mem_map(0xC0000000, 0x200000)
        for a, v in regs.items():
            u.mem_write(a, struct.pack("<I", v))
        self.picture, self.wrong, self.rng = picture, wrong, rng
        self.command, self.values, self.window, self.at, self.asked = None, [], {}, None, set()
        watch(u, UC_HOOK_MEM_WRITE, self.wrote, 1, 0)
        watch(u, UC_HOOK_MEM_READ, self.reads, FIFO, FIFO + 3)

    def reg(self, a):
        return struct.unpack("<I", self.u.mem_read(a, 4))[0]

    def meant(self):
        """The display hears what is sent: the controller runs, its bus is taken, and the wires are switched over."""
        assert self.reg(0xC0000000) & OUT_OF_RESET and self.reg(0xC0001008) & OUT_OF_RESET, "the controller is off"
        assert not self.reg(CTL) & 0x10000000, "the display is not meant"
        assert all(self.reg(0xC01C0004 + 4 * p) & 31 == 2 for p in WIRES), "wires not switched over"

    def wrote(self, _u, _kind, a, n, v, _data):
        if a < 0xC0000000:
            assert 0x100800 <= a < 0x101000 or shot.CODE <= a < shot.CODE + 0x400 or 0x121000 <= a < 0x121000 + 4096, f"memory of others: {a:#x}"
            return
        assert n == 4 and a in OURS, f"register {a:#x}"
        if a != FIFO:
            return
        self.meant()
        if self.reg(CTL) & 0x40:  # a number that belongs to the last command
            self.window.setdefault(self.command, []).append(v)
            return
        assert v in (0x2A, 0x2B, 0x2E), f"command {v:#x}"
        self.asked.add(v)
        self.command = v
        if v == 0x2E:
            (_, x0, _, x1), (_, y0, _, y1) = self.window.pop(0x2A), self.window.pop(0x2B)
            self.cells = [(x, y, c) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) for c in range(3)]
            self.at = -1

    def reads(self, u, _kind, a, n, _v, _data):
        self.meant()
        assert a == FIFO and n == 1 and self.command == 0x2E and self.reg(CTL) & 0x40, "nothing to read"
        v = 0xA5  # the first one means nothing
        if self.at >= 0:
            x, y, c = self.cells[self.at]
            p = self.picture[y * shot.W + x]
            v = ((p >> 11) << 3, (p >> 5 & 63) << 2, (p & 31) << 3)[c]
            if self.rng.random() < self.wrong:
                v ^= 1 << self.rng.randrange(8)
        self.at += 1
        u.mem_write(FIFO, bytes([v]))

    def write(self, a, data):
        self.u.mem_write(a, bytes(data))

    def call(self, a):
        self.u.reg_write(UC_ARM_REG_SP, 0x101000)
        self.u.reg_write(UC_ARM_REG_LR, 0x13F001)
        self.u.emu_start(a, 0x13F000, count=80_000_000)
        at, size = struct.unpack("<II", self.u.mem_read(self.u.reg_read(UC_ARM_REG_R0), 8))
        return bytes(self.u.mem_read(at, size))


def main():
    rng, bad = random.Random(3), 0

    def check(what, ok):
        nonlocal bad
        bad += not ok
        print("PASS" if ok else "FAIL", what)

    picture = [rng.getrandbits(16) for _ in range(shot.W * shot.H)]
    for title, running, wrong, times in (("controller in reset, as in USB recovery", False, 0.001, 5), ("controller running", True, 0, 1)):
        regs = {a: rng.getrandbits(32) for a in OURS | set(PADS)}
        for a in (0xC0000000, 0xC0001008):
            regs[a] = regs[a] | OUT_OF_RESET if running else regs[a] & ~OUT_OF_RESET
        p = Player(picture, regs, wrong, rng)
        check(f"{title}: the picture{', though some points were read wrong' if wrong else ''}", shot.read(p, times) == picture)
        check("  the display was only asked to be read", p.asked == {0x2A, 0x2B, 0x2E})
        check("  it was not reset", p.reg(RESET) == regs[RESET])
        check("  everything is as it was", all(p.reg(a) == v for a, v in regs.items() if a != FIFO))
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
