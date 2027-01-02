#!/usr/bin/env python3
"""Runs the boot loader in an emulator against a finished firmware image (needs the unicorn package). Without updates: these have
their own test, test_update.py, which also starts the boot record itself.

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
import bootlogo
from emulator import watch
import image
import storage_sim
from test_update import INSTALLED_ONCE, M, NEXT, ORIGINAL_ONCE, OUTLIVES, THERE, past

BREC, READ, CHECK, PRINT = 0x10E900, 0x11485E, 0x118AE8, 0x115216
REPORTED = 0x20369A  # 0xffff: the original system has not been told yet that a page of the image had to be read from its second copy
FILL = b"\xaa" * 0x8000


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
    for a, n in ((0, 0x1000), (0x100000, 0x38000), (0x200000, 0x10000), (0x300000, 0x8000), (0xC0000000, 0x1D0000), (0xE000E000, 0x1000),
                 (0xE0001000, 0x1000)):
        u.mem_map(a, n)
    u.mem_write(0x100000, b"\xa5" * 0x38000)
    u.mem_write(0x300000, FILL)  # as the boot record leaves it
    u.mem_write(0x201E00, b"kernel data" * 90)
    u.mem_write(0, u32(0x100100))
    u.mem_write(0x20361C, bytes(4))
    u.mem_write(BREC, brec)
    return u


def boot(img, brec, good, ladder=835, play=0, notes=bytes(16), clock=1, spoil=None, hang=None, first=0x120000):
    """One start, up to the first line of Nocturne, or to another one. Returns (outcome, problems, notes left in memory, startup picture intact)."""
    u, bad, st = machine(brec), [], {"end": None, "t": 0xFFFFFF, "reads": 0, "started": False}
    u.mem_write(0x108000, body(good, b"KER_INITBIN"))
    u.mem_write(OUTLIVES, THERE)
    u.mem_write(0x137FF0, notes)
    u.mem_write(REPORTED, b"\xff\xff")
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
        if uc.mem_read(REPORTED, 2) == b"\xff\xff":
            bad.append("if this could not be read, the boot record would call a system that is not there")
        if not 0 < n <= 32 or dst <= 0x104000 < dst + n * 512 or dst < BREC + len(brec) and dst + n * 512 > BREC or not 0x104000 < dst <= OUTLIVES // 512 * 512 - n * 512:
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
    u.hook_add(UC_HOOK_CODE, lambda *_: finish("nocturne"), begin=first, end=first + 1)
    watch(u, UC_HOOK_MEM_READ, tick, 0xE000E018, 0xE000E01B)
    watch(u, UC_HOOK_MEM_WRITE, lambda uc, t, a, n, v, _: finish({0x5F: "recovery", 0x11: "restart"}[v]) if v in (0x5F, 0x11) else None, 0xC003001C, 0xC003001F)
    for r, v in ((UC_ARM_REG_SP, 0x101700), (UC_ARM_REG_R0, 0x1234), (UC_ARM_REG_LR, 0x1198B5)):
        u.reg_write(r, v)
    try:
        u.emu_start(0x108001, 0, count=400_000_000)
    except UcError as e:
        bad.append(f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}")

    def mem(a, n):
        return bytes(u.mem_read(a, n))

    def want(ok, what):
        if not ok:
            bad.append(what)


    end, art = st["end"], None
    if end == "nocturne":
        for name, at in ((b"A02OS   BIN", 0x120000), (b"NOCMORE BIN", 0x300000), (b"NOCSIDE BIN", 0x200000)):
            part = body(good, name)
            want(mem(at, len(part)) == part, "a damaged system was started")
        want(u.reg_read(UC_ARM_REG_SP) == 0x11FF00, "stack")
        want(mem(0xE000ED08, 4) == bytes(4), "vector table")
        want(mem(0xC003001C, 4) == u32(0x1B), "watchdog")
        want(mem(0xC0000114, 4) == u32(0x88), "clock")
        p = body(good, b"NOCBOOT ART")
        art = mem(0x10A000, len(p)) == p
        want(art or mem(0x10A000, 4) == bytes(4), "a damaged picture was handed over")
    elif end == "original":
        want(mem(0x108000, 0xA00) == body(good, b"KER_INITBIN")[0x800:0x1200], "original start code")
        want([u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR)] == [0x1234, 0x101700, 0x1198B5], "registers")
        want(mem(BREC, len(brec)) == brec and mem(REPORTED, 2) == b"\xff\xff", "boot record changed")
        want(mem(0x300000, 0x8000) == FILL and mem(0x201E00, 990) == b"kernel data" * 90, "memory of the original system changed")
        want(mem(0x119F80, 0x4000) == b"\xa5" * 0x4000, "kernel overwritten")
        want(mem(0x137FF0, 16) == bytes(16), "notes not cleared")
        want(mem(0xC003001C, 4)[0] & 0x3E == 0x2E, "watchdog changed")
    elif end == "recovery":
        want(mem(0x130000, 4) == u32(0xADF0ADF0), "recovery mark")
    elif end == "restart":
        want(mem(0x130000, 4) == bytes(4), "recovery mark")
    elif end != "hang":
        bad.append("no outcome")
    want(mem(OUTLIVES, len(THERE)) == THERE, "what outlives a restart is lost: the notes of the net, the steps, the health record")
    return end, bad, mem(0x137FF0, 16), art


def accepted(img, brec, sectors=None):
    """The boot record's own check of the whole firmware: 0 = accepted. sectors: the size that it was made for"""
    u = machine(brec)

    def read(uc, *_):
        sec, dst, n = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        uc.mem_write(dst, bytes(img[sec * 512:(sec + n) * 512]).ljust(n * 512, b"\xff"))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, read, begin=READ, end=READ + 1)
    u.hook_add(UC_HOOK_CODE, lambda uc, *_: uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)), begin=PRINT, end=PRINT + 1)
    for r, v in ((UC_ARM_REG_SP, 0x101700), (UC_ARM_REG_R0, sectors or len(img) // 512), (UC_ARM_REG_R1, 0), (UC_ARM_REG_R2, 0), (UC_ARM_REG_LR, 0x101)):
        u.reg_write(r, v)
    u.emu_start(CHECK | 1, 0x100, count=400_000_000)
    return u.reg_read(UC_ARM_REG_R0)


def clear(brec, rng):
    """The boot record's own reading function on a model of the storage: does each part arrive where the loader (os/boot/stub.c)
    wants it, and does nothing else change in the memory?"""
    pages_of = 64                                                # in a block, so that the four of the image hold enough
    f, wrong = storage_sim.factory(16, pages_of, 1, 600, {}, brec), []
    for at in [(b, p) for b in f.table for p in range(pages_of)]:
        f.p[at] = rng.randbytes(len(f.p[at][0])), f.p[at][1]

    class Player(storage_sim.Player):
        def system(self, _):
            self.w(0x20370C, u32(BREC + 1))
            self.w(PRINT, b"\x70\x47")
            pages = b"".join(f.p[b, p][0] for b in f.table for p in range(pages_of))
            for to, sectors, most in ((0x10A000, 15, 15), (0x120000, 190, 32), (0x104200, 64, 24), (0x104200, 24, 24), (0x11A000, 43, 32), (0x10A800, 32, 32), (0x102000, 16, 16)):
                for first in (1, 14, rng.randrange(1000)):
                    self.w(to, rng.randbytes(sectors * 512))
                    before = [(a, self.r(a, n)) for a, n in ((0x100000, 0x38000), (0x200000, 0x3000), (0x204800, 0x3800))]
                    for s in range(0, sectors, most):
                        n, at = min(most, sectors - s), to + (0 if most == 24 else s * 512)
                        self.call(READ, storage_sim.IMG_AT + first + s, at, n, 0)
                        wrong.extend([hex(at)] * (self.r(at, n * 512) != pages[(storage_sim.IMG_AT + first + s) * 512:][:n * 512]))
                    for a, was in before:
                        now = self.r(a, len(was))
                        wrong.extend(hex(a + i) for i in range(0, len(was), 256) if now[i:i + 256] != was[i:i + 256]
                                     and not to <= a + i < to + sectors * 512 and not storage_sim.STACK - 1024 <= a + i < storage_sim.STACK + 256)
            raise storage_sim.Off
    try:
        Player(f, {}, brec, None, 1, 600)
    except storage_sim.Off:
        return wrong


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

    def longer(size):
        """The system with zeros behind it"""
        return image.build(img[:512], [(name, e, data.ljust(size, b"\0") if name == "A02OS   BIN" else data) for name, e, data in image.parse(img)])

    for clock in (1, 3):
        check(f"normal start, clock source {clock}", boot(img, brec, img, clock=clock), "nocturne", True)
        check("M held", boot(img, brec, img, ladder=M, clock=clock), "original")
        check("another button held", boot(img, brec, img, ladder=NEXT, clock=clock), "nocturne", True)
        check("Play held", boot(img, brec, img, play=1, clock=clock), "recovery")
    check("Original system chosen", boot(img, brec, img, notes=past(note=ORIGINAL_ONCE)), "original")
    check("the installed version chosen", boot(img, brec, img, notes=past(note=INSTALLED_ONCE)), "nocturne", True)
    check("damaged system", boot(damaged(b"A02OS   BIN", 700), brec, img), "original")
    for what, at in ("its fourth part", 0xC000), ("what only the start needs", 0xF000), ("what unpacks both", 0xFF60):  # os/src/start.s
        check(f"  {what} is damaged", boot(damaged(b"A02OS   BIN", at), brec, img), "original")
    most = OUTLIVES // 512 * 512 - 0x120000
    full = longer(most)
    check(f"a system of {most} bytes", boot(full, brec, full), "nocturne", True)
    check("one that is a sector longer, which would go over what outlives a restart", boot(longer(most + 512), brec, img), "original")
    check("damaged second part", boot(damaged(b"NOCMORE BIN", 700), brec, img), "original")
    check("damaged third part", boot(damaged(b"NOCSIDE BIN", 700), brec, img), "original")
    check("damaged startup picture", boot(damaged(b"NOCBOOT ART", 700), brec, img), "nocturne", False)
    check("unknown boot record", boot(img, brec[:READ - BREC] + bytes(8) + brec[READ - BREC + 8:], img), "original")
    check("random memory in the notes", boot(img, brec, img, notes=rng.randbytes(16)), "nocturne", True)

    notes, seen = bytes(16), []
    for _ in range(8):
        r = boot(img, brec, img, notes=notes)
        seen.append(r[0])
        failed += bool(r[1])
        notes = r[2]
    ok = seen == (["nocturne"] * 3 + ["original"]) * 2
    failed += not ok
    print("PASS" if ok else "FAIL", "starts that always fail ->", *seen)
    # The sums are additions: two sectors that have changed places do not show in them. The system looks for itself at what it unpacks
    notes, seen, at, other = bytes(16), [], entry(img, b"A02OS   BIN")[1] * 512 + 0xF000, bytearray(img)
    other[at:at + 1024] = img[at + 512:at + 1024] + img[at:at + 512]
    for _ in range(4):
        r = boot(other, brec, img, notes=notes, first=0x12B000)
        seen.append(r[0])
        failed += bool(r[1])
        notes = r[2]
    ok = seen == ["restart"] * 3 + ["original"]
    failed += not ok
    print("PASS" if ok else "FAIL", "two sectors of what is packed have changed places ->", *seen)
    notes, seen = bytes(16), []
    for _ in range(4):
        r = boot(img, brec, img, notes=notes, hang=rng.randrange(12))  # a start has 16 reads or so
        seen.append(r[0])
        notes = r[2]
    ok = seen == ["hang"] * 3 + ["original"]
    failed += not ok
    print("PASS" if ok else "FAIL", "storage that stops answering ->", *seen)
    wrong = clear(brec, rng)
    failed += bool(wrong)
    print("FAIL" if wrong else "PASS", "each part arrives in its waiting place, and nothing else changes in the memory", *wrong[:8])
    seen = set()
    for i in range(40):
        reads = iter(range(1000))
        r = boot(img, brec, img, spoil=lambda b: rng.randbytes(len(b)) if next(reads) == i else b)
        seen.add(r[0])
        failed += bool(r[1])
    ok = seen == {"nocturne"}
    failed += not ok
    print("PASS" if ok else "FAIL", "one read of the storage goes wrong ->", *sorted(seen))
    three = past(installed=3)
    check("M held after three failures", boot(img, brec, img, notes=three, ladder=M), "original")
    check("another button held after three failures", boot(img, brec, img, notes=three, ladder=NEXT), "original")
    check("Play held after three failures", boot(img, brec, img, notes=three, play=1), "recovery")

    count = {}
    for i in range(a.rounds):
        d, kind = bytearray(img), ("A02OS   BIN", "NOCMORE BIN", "NOCSIDE BIN", "NOCBOOT ART", "directory", "reads")[i % 6]
        spoil = None
        if kind == "directory":
            at = 0x200 + 32 * rng.randrange(len(image.parse(img)) + 1) if rng.random() < .5 else entry(img, rng.choice((*image.SYSTEM, image.PICTURE, image.OURS)).encode())[0]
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
    for name in (*image.SYSTEM, image.PICTURE, image.OURS, "KER_INITBIN"):
        checks.append((f"{name} damaged", damaged(name.encode(), rng.randrange(1000)), False))
    for what, d, good in checks:
        ok = (accepted(d, brec) == 0) == good
        failed += not ok
        print("PASS" if ok else "FAIL", "boot record's own check:", what, "->", "accepted" if good == ok else "refused")
    usual = len(orig) // 512
    for sectors in (usual, usual + 1, bootlogo.MOST, usual - 3000):  # for players that came with another version of the original system
        d = image.make(orig, sectors, "0123456789abcdef" * 4)
        ok = [accepted(d, brec, sectors + i) == 0 for i in (-1, 0, 1)] == [False, True, False]
        failed += not ok
        print("PASS" if ok else "FAIL", f"an image of {sectors} sectors is accepted where this is the right size, and only there")
        check("  and it starts", boot(d, brec, d), "nocturne", True)
    d = image.fitted(orig, usual + 5000)
    ok = accepted(d, brec) == 0 and body(d, b"KER_INITBIN") == body(orig, b"KER_INITBIN")
    failed += not ok
    print("PASS" if ok else "FAIL", "the original system alone in another size is accepted")
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
