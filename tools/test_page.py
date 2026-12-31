#!/usr/bin/env python3
"""Runs os/boot/page.bin in an emulator (needs the unicorn package) with the maker's page reader replaced: the call must be
the one its driver makes itself, everything must arrive, and the driver's settings must be as before."""
import random
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emulator import watch
import bootlogo

READER, CONF = 0x1229F6, 0x125620


class Player:
    def __init__(self, rng, fails=()):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0x100000, 0x40000)
        self.order = rng.sample(range(64), 16)
        self.blocks = sorted(rng.sample(range(1, 60), 2))
        self.pages = {(b, p): rng.randbytes(bootlogo.PAGE) for b in self.blocks for p in self.order}
        self.conf = rng.randbytes(11) + bytes([32, 7]) + rng.randbytes(7) + struct.pack("<HH", 128, 99) + rng.randbytes(8)
        u.mem_write(CONF, self.conf)
        u.mem_write(0x12548E, b"\2")
        u.mem_write(0x1255B8, struct.pack("<2H", *self.blocks))
        u.mem_write(0x1254BC, b"\1")
        u.mem_write(0x11E100, bytes(self.order))
        u.mem_write(READER, b"\x70\x47")
        self.fails, self.wrote = fails, []
        u.hook_add(UC_HOOK_CODE, self.reader, begin=READER, end=READER + 1)
        watch(u, UC_HOOK_MEM_WRITE, lambda _u, _k, a, n, v, _d: self.wrote.append(a), 1, 0)

    def reader(self, u, *_):
        to, extra, block, page, chip, first, sectors, _ = struct.unpack("<IIHHBBBB", u.mem_read(u.reg_read(UC_ARM_REG_R0), 16))
        conf = u.mem_read(CONF, 32)
        assert (chip, first, sectors, conf[12], struct.unpack_from("<H", conf, 22)[0]) == (0, 0, 16, 16, 128)
        assert bootlogo.CODE <= extra < bootlogo.JOB
        u.mem_write(to, self.pages[block, page])
        u.reg_write(UC_ARM_REG_R0, 255 if (block, page) in self.fails else 1)

    def write(self, addr, data):
        assert bootlogo.CODE <= addr and addr + len(data) <= bootlogo.JOB + 8
        self.u.mem_write(addr, data)

    def call(self, addr):
        u = self.u
        u.reg_write(UC_ARM_REG_SP, 0x101000)
        u.reg_write(UC_ARM_REG_LR, 0x13F001)
        u.emu_start(addr | 1, 0x13F000, count=1_000_000)
        assert u.reg_read(UC_ARM_REG_PC) == 0x13F000
        at, size = struct.unpack("<II", u.mem_read(u.reg_read(UC_ARM_REG_R0), 8))
        assert all(0x100F00 <= a < 0x101000 or bootlogo.CODE <= a < bootlogo.JOB or a in (CONF + 12, CONF + 22) for a in self.wrote), "memory of others"
        return bytes(u.mem_read(at, size))


def main():
    rng, bad = random.Random(3), 0
    for n in range(8):
        p = Player(rng)
        b = bootlogo.Boot(p)
        ok = b.blocks == tuple(p.blocks) and list(b.order) == p.order[:11]
        for c in (0, 1):
            d, unread = b.read(c)
            ok &= not unread and d == b"".join(p.pages[p.blocks[c], i] for i in p.order[:11])[:bootlogo.SECS * 512]
        p.fails = [(p.blocks[1], p.order[4])]
        ok &= [i for i, _ in b.read(1)[1]] == [4] and bytes(p.u.mem_read(CONF, 32)) == p.conf
        bad += not ok
        print("PASS" if ok else "FAIL", "player", n)
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
