#!/usr/bin/env python3
"""Runs the boot loader in an emulator against a finished firmware image (needs the unicorn package).

  test_boot.py ORIGINAL.lfi BOOTRECORD.bin [--rounds N] [--seed N]

BOOTRECORD.bin is the unpacked second boot record (loaded at 0x10e900). Both files come from the player's own
firmware and are not part of this repository."""
import argparse
import random
import struct
import sys
from pathlib import Path

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UcError)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                               UC_CPU_ARM_CORTEX_M4)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import image

BREC, READ, CHECK, PRINT, TAG = 0x10E900, 0x11485E, 0x118AE8, 0x115216, 0x57C07100
NOTE = struct.pack("<II", 0x57C0B007, 0x57C0B007 ^ 0xFFFFFFFF)


def u32(v):
    return struct.pack("<I", v)


def entry(img, name):
    for i in range(0x200, 0x2000, 32):
        if img[i:i + 11] == name:
            return i, *struct.unpack_from("<II", img, i + 16)
    raise SystemExit(f"{name} is not in the image")


def body(img, name):
    _, sec, size = entry(img, name)
    return bytes(img[sec * 512:sec * 512 + size])


def machine(brec):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for a, n in ((0, 0x1000), (0x100000, 0x38000), (0x200000, 0x10000), (0xC0000000, 0x1D0000), (0xE000E000, 0x1000), (0xE0001000, 0x1000)):
        u.mem_map(a, n)
    u.mem_write(0x100000, b"\xa5" * 0x38000)
    u.mem_write(0, u32(0x100100))
    u.mem_write(0x20361C, bytes(4))
    u.mem_write(BREC, brec)
    return u


def boot(img, brec, good, ladder=835, play=0, notes=bytes(16), clock=1, spoil=None, hang=None):
    """One start. Returns (outcome, problems, notes left in memory, pictures intact)."""
    u, bad, st = machine(brec), [], {"end": None, "t": 0xFFFFFF, "reads": 0, "started": False}
    u.mem_write(0x108000, body(good, b"KER_INITBIN"))
    u.mem_write(0x137FF0, notes)
    for a, v in ((0xC0010064, ladder), (0xC001002C, play * 2), (0xC0001000, clock), (0xC0000110, 16), (0xC003001C, 0x2E)):
        u.mem_write(a, u32(v))

    def finish(what):
        st["end"] = what
        u.emu_stop()

    def read(uc, *_):
        sec, dst, n = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        if hang is not None and st["reads"] >= hang:
            return finish("hang")
        if bytes(uc.mem_read(BREC, len(brec))) != brec:
            bad.append("boot record damaged before a read")
        if not 0 < n <= 32 or dst <= 0x104000 < dst + n * 512 or dst < BREC + len(brec) and dst + n * 512 > BREC or not 0x104000 < dst <= 0x137E00 - n * 512:
            bad.append(f"read of {n} to {dst:#x}")
            return finish("bad read")
        data = bytes(img[sec * 512:(sec + n) * 512]).ljust(n * 512, b"\xff")
        uc.mem_write(dst, spoil(data) if spoil else data)
        st["reads"] += 1
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def entered(uc, *_):
        if st["started"]:
            finish("original")
        st["started"] = True

    def tick(uc, _, a, *__):
        st["t"] = (st["t"] - 3000) & 0xFFFFFF
        uc.mem_write(a, u32(st["t"]))

    u.hook_add(UC_HOOK_CODE, read, begin=READ, end=READ + 1)
    u.hook_add(UC_HOOK_CODE, entered, begin=0x108000, end=0x108001)
    u.hook_add(UC_HOOK_CODE, lambda *_: finish("nocturne"), begin=0x120000, end=0x120001)
    u.hook_add(UC_HOOK_MEM_READ, tick, begin=0xE000E018, end=0xE000E01B)
    u.hook_add(UC_HOOK_MEM_WRITE, lambda uc, t, a, n, v, _: finish("recovery") if v == 0x5F else None, begin=0xC003001C, end=0xC003001F)
    for r, v in ((UC_ARM_REG_SP, 0x101700), (UC_ARM_REG_R0, 0x1234), (UC_ARM_REG_LR, 0x1198B5)):
        u.reg_write(r, v)
    try:
        u.emu_start(0x108001, 0, timeout=50_000_000, count=400_000_000)
    except UcError as e:
        bad.append(f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}")

    def mem(a, n):
        return bytes(u.mem_read(a, n))

    def want(ok, what):
        if not ok:
            bad.append(what)

    end, art = st["end"], None
    if end == "nocturne":
        system = body(good, b"A02OS   BIN")
        want(mem(0x120000, len(system)) == system, "a damaged system was started")
        want(u.reg_read(UC_ARM_REG_SP) == 0x11FF00, "stack")
        want(mem(0xE000ED08, 4) == bytes(4), "vector table")
        want(mem(0xC003001C, 4) == u32(0x1B), "watchdog")
        want(mem(0xC0000114, 4) == u32(0x88), "clock")
        art = []
        for name, at in ((b"NOCBOOT ART", 0x10A000), (b"NOCWALL ART", 0x10F600)):
            p = body(good, name)
            art.append(mem(at, len(p)) == p)
            want(art[-1] or mem(at, 4) == bytes(4), "a damaged picture was handed over")
    elif end == "original":
        want(mem(0x108000, 0xA00) == body(good, b"KER_INITBIN")[0x800:0x1200], "original start code")
        want([u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR)] == [0x1234, 0x101700, 0x1198B5], "registers")
        want(mem(BREC, len(brec)) == brec, "boot record changed")
        want(mem(0x137FF0, 16) == bytes(16), "notes not cleared")
        want(mem(0xC003001C, 4)[0] & 0x3E == 0x2E, "watchdog changed")
    elif end == "recovery":
        want(mem(0x130000, 4) == u32(0xADF0ADF0), "recovery mark")
    elif end != "hang":
        bad.append("no outcome")
    return end, bad, mem(0x137FF0, 16), art


def accepted(img, brec):
    """The boot record's own check of the whole firmware: 0 = accepted."""
    u = machine(brec)

    def read(uc, *_):
        sec, dst, n = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        uc.mem_write(dst, bytes(img[sec * 512:(sec + n) * 512]).ljust(n * 512, b"\xff"))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, read, begin=READ, end=READ + 1)
    u.hook_add(UC_HOOK_CODE, lambda uc, *_: uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)), begin=PRINT, end=PRINT + 1)
    for r, v in ((UC_ARM_REG_SP, 0x101700), (UC_ARM_REG_R0, len(img) // 512), (UC_ARM_REG_R1, 0), (UC_ARM_REG_R2, 0), (UC_ARM_REG_LR, 0x101)):
        u.reg_write(r, v)
    u.emu_start(CHECK | 1, 0x100, timeout=50_000_000)
    return u.reg_read(UC_ARM_REG_R0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original", type=Path)
    ap.add_argument("bootrecord", type=Path)
    ap.add_argument("--rounds", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    orig, brec, rng = a.original.read_bytes(), a.bootrecord.read_bytes(), random.Random(a.seed)
    img, failed = image.make(orig), 0

    def check(what, r, end, art=None):
        nonlocal failed
        ok = r[0] == end and not r[1] and (art is None or r[3] == art)
        failed += not ok
        print("PASS" if ok else "FAIL", what, "->", r[0], "" if ok else r[1:])

    def damaged(name, off):
        d = bytearray(img)
        d[entry(img, name)[1] * 512 + off] ^= 0xFF
        return d

    for clock in (1, 3):
        check(f"normal start, clock source {clock}", boot(img, brec, img, clock=clock), "nocturne", [True, True])
        check("a button held", boot(img, brec, img, ladder=100, clock=clock), "original")
        check("Play held", boot(img, brec, img, play=1, clock=clock), "recovery")
    check("Original system chosen", boot(img, brec, img, notes=bytes(8) + NOTE), "original")
    check("damaged system", boot(damaged(b"A02OS   BIN", 700), brec, img), "original")
    check("damaged startup picture", boot(damaged(b"NOCBOOT ART", 700), brec, img), "nocturne", [False, True])
    check("damaged wallpaper", boot(damaged(b"NOCWALL ART", 700), brec, img), "nocturne", [True, False])
    check("unknown boot record", boot(img, brec[:READ - BREC] + bytes(8) + brec[READ - BREC + 8:], img), "original")
    check("random memory in the notes", boot(img, brec, img, notes=rng.randbytes(16)), "nocturne", [True, True])

    notes, seen = bytes(16), []
    for _ in range(8):
        r = boot(img, brec, img, notes=notes)
        seen.append(r[0])
        failed += bool(r[1])
        notes = r[2]
    ok = seen == (["nocturne"] * 3 + ["original"]) * 2
    failed += not ok
    print("PASS" if ok else "FAIL", "starts that always fail ->", *seen)
    notes, seen = bytes(16), []
    for _ in range(4):
        r = boot(img, brec, img, notes=notes, hang=rng.randrange(20))
        seen.append(r[0])
        notes = r[2]
    ok = seen == ["hang"] * 3 + ["original"]
    failed += not ok
    print("PASS" if ok else "FAIL", "storage that stops answering ->", *seen)
    three = struct.pack("<II", TAG | 3, ~(TAG | 3) & 0xFFFFFFFF) + bytes(8)
    check("a button held after three failures", boot(img, brec, img, notes=three, ladder=100), "original")
    check("Play held after three failures", boot(img, brec, img, notes=three, play=1), "recovery")

    count = {}
    for i in range(a.rounds):
        d, kind = bytearray(img), ("A02OS   BIN", "NOCBOOT ART", "NOCWALL ART", "directory", "reads")[i % 5]
        spoil = None
        if kind == "directory":
            at = 0x200 + 32 * rng.randrange(len(image.parse(img)) + 1) if rng.random() < .5 else entry(img, rng.choice([n.encode() for n, *_ in image.ADD]))[0]
            for _ in range(rng.choice((1, 4, 32))):
                d[at + rng.randrange(32)] = rng.randrange(256)
        elif kind == "reads":
            chance = rng.random() * .3
            spoil = lambda b: rng.randbytes(len(b)) if rng.random() < chance else b
        else:
            _, sec, size = entry(img, kind.encode())
            n = rng.choice((1, 16, 512, 2048))
            at = sec * 512 + rng.randrange(size - n)
            d[at:at + n] = rng.randbytes(n)
        r = boot(d, brec, img, spoil=spoil)
        ok = not r[1] and r[0] in ("nocturne", "original")
        failed += not ok
        count[kind, r[0]] = count.get((kind, r[0]), 0) + 1
        if not ok:
            print("FAIL", kind, r)
    print("random damage:", ", ".join(f"{k} -> {e} {n}" for (k, e), n in sorted(count.items())))

    checks = [("original", orig, True), ("with Nocturne", img, True)]
    for name in ("A02OS   BIN", "NOCBOOT ART", "NOCWALL ART", "KER_INITBIN"):
        checks.append((f"{name} damaged", damaged(name.encode(), rng.randrange(1000)), False))
    for what, d, good in checks:
        ok = (accepted(d, brec) == 0) == good
        failed += not ok
        print("PASS" if ok else "FAIL", "boot record's own check:", what, "->", "accepted" if good == ok else "refused")
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
