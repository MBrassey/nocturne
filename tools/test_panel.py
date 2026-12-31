#!/usr/bin/env python3
"""Runs os/boot/panel.bin in an emulator (needs the unicorn package): the pixels must arrive as sent, and everything the
storage driver uses must be as it was before. The time limit for the maker's programs has a test of its own:
os/host/watch_test.c."""
import random
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emulator import watch
import screen

IO = 0xC0000000
PADS = {0xC01C0004 + 4 * n: n for n in range(64)}
SHARED = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11]  # wires of the storage chip and the screen
OURS = {0xC0000000, 0xC0001008, 0xC0001034, 0xC0001060, 0xC003001C, 0xC0190400, 0xC0190414, 0xC0190418,
        *(0xC01A0000 + i for i in range(0, 0x18, 4)), 0xC01C0204, 0xC01C0210, 0xC01C0220, *(0xC01C0004 + 4 * n for n in SHARED + [21, 22, 43])}
CPU = {0xE000E40C: 0x55, 0xE000ED20: 0xE0000011}  # interrupt priorities
SELECT = 0xC01C0004 + 4 * 43  # the wire that tells the screen that it is meant
LIGHT = 0xC01C0004 + 4 * 22


def call(job, pixels, regs, count=80_000_000):
    """One call. Returns the registers, the numbers sent to the screen as (is_pixel, value), and memory written."""
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x100000, 0x40000)
    u.mem_map(IO, 0x200000)
    u.mem_map(0xE000E000, 0x1000)
    for a, v in regs.items():
        u.mem_write(a, struct.pack("<I", v))
    u.mem_write(screen.CODE, call.code)
    u.mem_write(screen.JOB, job)
    u.mem_write(screen.PIXELS, pixels)
    sent, wrote, touched = [], [], set()

    def write(_u, _k, a, n, v, _d):
        if a >= IO:
            assert n == 4 and (a in OURS or a in CPU), f"register {a:#x}"
            touched.add(a)
            if a == 0xC01A0014:
                assert all(struct.unpack("<I", u.mem_read(0xC01C0004 + 4 * p, 4))[0] & 31 == 2 for p in SHARED), "wires not switched over"
                sent.append((struct.unpack("<I", u.mem_read(0xC01A0000, 4))[0] & 0x100101, v & 0xFFFFFFFF))
        else:
            wrote.append((a, n))
    watch(u, UC_HOOK_MEM_WRITE, write, 1, 0)
    u.reg_write(UC_ARM_REG_SP, 0x101000)
    u.reg_write(UC_ARM_REG_LR, 0x13F001)
    u.emu_start(screen.CODE | 1, 0x13F000, count=count)
    call.back = u.reg_read(UC_ARM_REG_PC) == 0x13F000
    r = u.reg_read(UC_ARM_REG_R0) if call.back else 0x100000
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
    now[SELECT] = 0x3040  # off, and the storage driver's start has it held high
    for n, (x, y, w, h, start) in enumerate([(0, 0, 128, 64, screen.SCREEN_ON), (0, 64, 128, 64, 0), (5, 9, 1, 1, 0), (0, 0, 0, 0, 0), (120, 150, 8, 10, 0)]):
        pix = rng.randbytes(w * h * 2)
        now, sent = call(struct.pack("<IHHHH", start, x, y, w, h), pix, now)
        colors = struct.unpack(f">{w * h}H", pix)
        want = [(c >> 11) << 19 | (c >> 5 & 63) << 10 | (c & 31) << 3 for c in colors]
        got = [v for _k, v in sent]
        check(f"picture {n}: {w * h} pixels arrive", not want or got[-len(want):] == want)
        window = [v for v in got[:len(got) - len(want)]]
        check(f"picture {n}: place", not want or window[-11:] == [0x2A, 0, x, 0, x + w - 1, 0x2B, 0, y, 0, y + h - 1, 0x2C])
        check(f"picture {n}: the screen is {'set up first' if n == 0 else 'left as it is'}", (len(window) > 11) == (n == 0))
        check(f"picture {n}: wires handed back", all(now[0xC01C0004 + 4 * p] == 0x3001 for p in SHARED))
        check(f"picture {n}: others untouched", all(now[a] == regs[a] for a in PADS if PADS[a] not in SHARED + [21, 22, 43]))
        check(f"picture {n}: bus released", now[0xC01A0000] & 0x10000000)
        check(f"picture {n}: answer", 0 < len(call.answer) <= 4096 and call.answer[6:7] != b"N" and call.answer[8:12] != b"FWSC")
    # Nocturne leaves its picture on the screen when it goes to USB recovery: no new start, no flash
    now, sent = call(struct.pack("<IHHHH", screen.SCREEN_ON, 0, 0, 2, 2), bytes(8), now)
    check("a screen that is on already is not set up again", len(sent) == 11 + 4)

    wd = 0xC003001C
    dark = {**now, SELECT: 0x3000, LIGHT: 0, 0xC01C0204: 0x100}
    for start, before, after, regs, same in (
            (screen.GUARD_ON, 0, 0x1B, now, 0), (screen.GUARD_ON, 0x2E, 0x1B, dark, 0), (screen.GUARD_ON, 0x1C, 0x1B, now, 0), (screen.GUARD_ON, 0x1A, 0x1B, now, 1),
            (screen.GUARD_OFF, 0x1B, 0, now, 0), (screen.GUARD_OFF, 0x1A, 0, dark, 0), (screen.GUARD_OFF, 1, 0, now, 1), (screen.GUARD_OFF, 0, 0, now, 1)):
        on = start == screen.GUARD_ON
        start_regs = {**regs, **CPU, wd: before}
        end, sent = call(struct.pack("<IHHHH", start, 0, 0, 0, 0), b"", start_regs)
        want = {**start_regs, wd: after}
        if on:
            want.update({0xE000E40C: 0x80, 0xE000ED20: 0x11})  # the timer before the loader's interrupt
        if on and regs is dark:
            want.update({SELECT: 0x3040, 0xC01C0204: 0x100 | 1 << 11})  # high: the screen is not meant
        check(f"watchdog {'on' if on else 'off'} from {before:#x}, screen {'off' if regs is dark else 'on'}, nothing else", not sent and end == want)
        check(f"  it says {'that it was so already' if same else 'that it was not so before'}", call.answer[:6] == b"panel" + bytes([same]))
    for before in (0, 0x1A, 0x1C, 0x2E, 0xFFFFFFFF):
        start_regs = {**now, 0xC0000000: 0xFFFFFFFF, wd: before}
        end, sent = call(struct.pack("<IHHHH", screen.RESTART, 0, 0, 0, 0), b"", start_regs, 100_000)
        check(f"restart from {before:#x}: USB off, the shortest time, nobody comes back", not call.back and not sent and
              end == {**start_regs, 0xC0000000: 0xFFFFFFFF & ~0x18000, wd: before & ~0x2E | 0x11})
    print(bad, "failed")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
