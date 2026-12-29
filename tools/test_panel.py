#!/usr/bin/env python3
"""Runs os/boot/panel.bin in an emulator (needs the unicorn package): the pixels must arrive as sent, and everything the
storage driver uses must be as it was before."""
import random
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen

IO = 0xC0000000
PADS = {0xC01C0004 + 4 * n: n for n in range(64)}
SHARED = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11]  # wires of the storage chip and the screen
OURS = {0xC0000000, 0xC0001008, 0xC0001034, 0xC0001060, 0xC003001C, 0xC0190400, 0xC0190414, 0xC0190418,
        *(0xC01A0000 + i for i in range(0, 0x18, 4)), 0xC01C0210, 0xC01C0220, *(0xC01C0004 + 4 * n for n in SHARED + [21, 22, 43])}


def call(job, pixels, regs):
    """One call. Returns the registers, the numbers sent to the screen as (is_pixel, value), and memory written."""
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x100000, 0x40000)
    u.mem_map(IO, 0x200000)
    for a, v in regs.items():
        u.mem_write(a, struct.pack("<I", v))
    u.mem_write(screen.CODE, call.code)
    u.mem_write(screen.JOB, job)
    u.mem_write(screen.PIXELS, pixels)
    sent, wrote, touched = [], [], set()

    def write(_u, _k, a, n, v, _d):
        if a >= IO:
            assert n == 4 and a in OURS, f"register {a:#x}"
            touched.add(a)
            if a == 0xC01A0014:
                assert all(struct.unpack("<I", u.mem_read(0xC01C0004 + 4 * p, 4))[0] & 31 == 2 for p in SHARED), "wires not switched over"
                sent.append((struct.unpack("<I", u.mem_read(0xC01A0000, 4))[0] & 0x100101, v & 0xFFFFFFFF))
        else:
            wrote.append((a, n))
    u.hook_add(UC_HOOK_MEM_WRITE, write)
    u.reg_write(UC_ARM_REG_SP, 0x101000)
    u.reg_write(UC_ARM_REG_LR, 0x13F001)
    u.emu_start(screen.CODE | 1, 0x13F000, count=80_000_000)
    r = u.reg_read(UC_ARM_REG_R0)
    at, size = struct.unpack("<II", u.mem_read(r, 8))
    call.answer = bytes(u.mem_read(at, size))
    call.code = bytes(u.mem_read(screen.CODE, len(call.code)))  # it remembers that the screen is on
    after = {a: struct.unpack("<I", u.mem_read(a, 4))[0] for a in {*regs, *touched}}
    assert all(0x100800 <= a < 0x101000 or screen.CODE <= a < screen.JOB for a, _ in wrote), "memory of others"
    return after, sent


def main():
    rng, bad = random.Random(1), 0

    def check(what, ok):
        nonlocal bad
        bad += not ok
        print("PASS" if ok else "FAIL", what)

    call.code = (screen.ART.parents[1] / "boot/panel.bin").read_bytes()
    regs = {a: rng.getrandbits(32) for a in OURS | set(PADS)}
    for p in SHARED:
        regs[0xC01C0004 + 4 * p] = 0x3001  # as the storage driver sets them
    now = dict(regs)
    for n, (x, y, w, h, start) in enumerate([(0, 0, 128, 64, 1), (0, 64, 128, 64, 0), (5, 9, 1, 1, 0), (0, 0, 0, 0, 0), (120, 150, 8, 10, 0)]):
        pix = rng.randbytes(w * h * 2)
        now, sent = call(struct.pack("<IHHHH", start, x, y, w, h), pix, now)
        colors = struct.unpack(f">{w * h}H", pix)
        want = [(c >> 11) << 19 | (c >> 5 & 63) << 10 | (c & 31) << 3 for c in colors]
        got = [v for _k, v in sent]
        check(f"picture {n}: {w * h} pixels arrive", not want or got[-len(want):] == want)
        window = [v for v in got[:len(got) - len(want)]]
        check(f"picture {n}: place", not want or window[-11:] == [0x2A, 0, x, 0, x + w - 1, 0x2B, 0, y, 0, y + h - 1, 0x2C])
        check(f"picture {n}: wires handed back", all(now[0xC01C0004 + 4 * p] == 0x3001 for p in SHARED))
        check(f"picture {n}: others untouched", all(now[a] == regs[a] for a in PADS if PADS[a] not in SHARED + [21, 22, 43]))
        check(f"picture {n}: bus released", now[0xC01A0000] & 0x10000000)
        check(f"picture {n}: answer", 0 < len(call.answer) <= 4096 and call.answer[6:7] != b"N" and call.answer[8:12] != b"FWSC")
    wd = 0xC003001C
    for start, before, after in ((2, 0, 0x1B), (2, 0x2E, 0x1B), (3, 0x1B, 0)):
        start_regs = {**now, wd: before}
        end, sent = call(struct.pack("<IHHHH", start, 0, 0, 0, 0), b"", start_regs)
        check(f"watchdog {'on' if after else 'off'} ({before:#x}), nothing else", not sent and end == {**start_regs, wd: after})
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
