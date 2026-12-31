#!/usr/bin/env python3
"""The first lines of the system (os/src/start.s) in an emulator, however it is started: by the boot loader, with nocturne start
or by tools/player.py, and how it switches the radio's chip off. And before that, the one that is replaced: what goes on in it during USB
recovery (os/src/recovery.c).
Needs the unicorn package and arm-none-eabi-nm."""
import random
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emulator import watch
import nocturne
import player

ROOT = nocturne.ROOT
SYSTEM, MORE, SIDE = ((ROOT / "os" / name).read_bytes() for name in ("a02os.bin", "more.bin", "side.bin"))
SYMBOLS = {n: int(a, 16) for a, _, n in (l.split() for l in subprocess.check_output(
    ["arm-none-eabi-nm", str(ROOT / "os/a02os.elf")], text=True).splitlines() if len(l.split()) == 3)}
AT, PLACE, THIRD, STACK = 0x120000, 0x300000, 0x200000, 0x107E80  # STACK: the ROM's, which calls us
MOVED, TO, MOVED_END = 0x113900, 0x205000, 0x1163D0  # the boot program's storage functions
rng, bad = random.Random(3), 0


def player_memory():
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for a, n in ((0x100000, 0x38000), (0x158000, 0x8000), (0x200000, 0x8000), (PLACE, 0x8000), (0xC0000000, 0x1D0000), (0xE0000000, 0x100000)):
        u.mem_map(a, n)
    for a, n in ((0x100000, 0x38000), (0x158000, 0x8000), (0x200000, 0x3000)):
        u.mem_write(a, rng.randbytes(n))  # whatever was there
    u.mem_write(PLACE, b"\xaa" * 0x8000)
    return u


def start(name, u, pieces, system=SYSTEM, more=MORE, side=SIDE, storage=None):
    global bad
    for a, data in pieces:
        assert not (a < STACK + 0x80 and a + len(data) > 0x107000), f"{name}: {a:#x} lies on the stack of the ROM"
        u.mem_write(a, data)
    if storage:
        u.mem_write(MOVED, storage)
    wrong = []

    def write(_u, _k, a, n, v, _d):
        if 0xC0000000 <= a < 0xE0000000 and not 0xC0040010 <= a < 0xC0040020 or AT <= a < AT + len(system):
            wrong.append(f"writes to {a:#x}")
    watch(u, UC_HOOK_MEM_WRITE, write, 1, 0)
    u.reg_write(UC_ARM_REG_SP, STACK)
    main = SYMBOLS["main"] & ~1
    u.emu_start(nocturne.ENTRY, main, count=3_000_000)
    read = lambda a, n: bytes(u.mem_read(a, n))
    for what, ok in (
            ("main() is reached", u.reg_read(UC_ARM_REG_PC) == main), ("the second part is in its place", read(PLACE, len(more)) == more), ("so is the third", read(THIRD, len(side)) == side),
            ("the system is as it was", read(AT, len(system)) == system),
            ("its stack", SYMBOLS["__stack_top"] - 64 <= u.reg_read(UC_ARM_REG_SP) <= SYMBOLS["__stack_top"]),
            ("empty variables", not any(any(read(SYMBOLS[s], SYMBOLS[e] - SYMBOLS[s])) for s, e in ((f"__{n}_start", f"__{n}_end") for n in ("bss", "xbss", "extra")))),
            ("the pictures are as sent", all(read(a, len(d)) == d for a, d in pieces if a in (SYMBOLS["art_boot"], SYMBOLS["art_wall"]) and d[:4] != MORE[:4])),
            ("no mark is left behind", not any(read(a, 4) == MORE[:4] for a in range(0x100000, AT, 4))),
            ("the storage functions are moved", not storage or read(TO, len(storage)) == storage)):
        if not ok:
            wrong.append("not: " + what)
    print(("FAIL  " if wrong else "ok    ") + name + "".join(f"\n        {w}" for w in wrong[:5]))
    bad |= bool(wrong)


def replaced():
    """While the computer sends another system to where this one is, the timer that looks after the ROM's routine goes on. While USB
    is on nothing may touch the clock, nor the voltage"""
    global bad
    rom, back, usb, watchdog, how = 0x114C, 0x137000, 0xC0010028, 0xC003001C, 0x137E04
    u = player_memory()
    u.mem_map(0, 0x2000)
    for a, data in ((rom, struct.pack("<II", 0xFFEEF7FF, 0xFCF4F003)), (AT, SYSTEM), (PLACE, MORE), (THIRD, SIDE), (usb, struct.pack("<I", 1 << 30)), (0xC0000000, struct.pack("<I", 0x18000))):
        u.mem_write(a, data)
    touched = []
    for a in (0xC0001000, 0xC0000110, 0xC0010000):
        u.hook_add(UC_HOOK_MEM_WRITE, lambda u, _k, a, n, v, _d: touched.append(a) if u.mem_read(0xC0000002, 1)[0] & 1 or u.mem_read(0xC0000001, 1)[0] & 0x80 else 0, begin=a, end=a + 3)
    word = lambda a: struct.unpack("<I", u.mem_read(a, 4))[0]
    u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
    u.emu_start(SYMBOLS["recovery_start"] | 1, rom, count=10_000)
    tick, came_back = word(word(0xE000ED08) + 4 * 15), 0
    u.mem_write(AT, rng.randbytes(len(SYSTEM)))
    try:
        for i in range(200):
            if i == 50:
                u.mem_write(usb, bytes(4))  # the cable is pulled out
            u.reg_write(UC_ARM_REG_SP, STACK)
            u.reg_write(UC_ARM_REG_LR, back | 1)
            u.emu_start(tick, back, count=40_000)  # a change of the speed takes 15,000
            if u.reg_read(UC_ARM_REG_PC) != back:
                break
            came_back += 1
        end = "a restart" if word(watchdog) == 0x11 and word(how) == 7 else "nothing"  # CABLE_OUT in crash.h
    except UcError as e:
        end = f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}"
    if touched:
        end += f", but {touched[0]:#x} is written while USB is on"
    ok = came_back == 150 and end == "a restart"
    print(f"{'ok    ' if ok else 'FAIL  '}another system is sent over this one, and the cable pulled out" + ("" if ok else f"\n        after {came_back} looks: {end}"))
    bad |= not ok


def radio_off():
    """A restart leaves the radio's chip on, and the start switches it off, although the radio's own code is not in memory then. The chip
    listens to the two wires, holds one of them down at first, and does not answer the first two times."""
    global bad
    out, inp, pad, timer, back = 0xC01C0200, 0xC01C0230, 0xC01C0004 + 4 * 25, 0xC0030168, 0x137000
    u, heard, now = player_memory(), [], 0
    # pull: the chip holds the data wire down, held: at first, for so many clocks; bits: of this byte, None = nobody is talking to it
    line = {"clock": 1, "data": 0, "pull": 1, "held": 5, "bits": None}
    for a, data in ((AT, SYSTEM), (PLACE, MORE), (THIRD, SIDE), (out, bytes(16)), (pad, struct.pack("<I", 0x40))):
        u.mem_write(a, data)
    word = lambda a: struct.unpack("<I", u.mem_read(a, 4))[0]

    def write(_u, _k, a, n, v, _d):
        levels, ours = v if a == out else word(out), (v if a == pad else word(pad)) & 0x40
        clock, data = levels >> 24 & 1, 0 if line["held"] else levels >> 25 & 1 if ours else 1 - line["pull"]
        if line["held"] and line["clock"] and not clock:
            line["held"] -= 1
            line["pull"] = int(line["held"] > 0)
        if clock and line["clock"] and data != line["data"]:  # start and stop
            if data:
                heard[-1].append("stop")
            else:
                heard.append([])
            line.update(bits=None if data else [], pull=0)
        elif clock and not line["clock"] and line["bits"] is not None:
            line["bits"].append(data)
        elif line["clock"] and not clock and line["bits"] is not None:
            line["pull"] = 0
            if len(line["bits"]) == 8:
                heard[-1].append(int("".join(map(str, line["bits"])), 2))
                line["pull"] = int(len(heard) > 2)
            elif len(line["bits"]) == 9:
                line["bits"] = []
        line.update(clock=clock, data=data)

    def read(_u, _k, a, n, v, _d):
        nonlocal now
        now += 24  # a microsecond
        u.mem_write(timer, struct.pack("<I", -now & 0xFFFFFFFF))
        u.mem_write(inp, struct.pack("<I", line["data"] << 25 | line["clock"] << 24))
    watch(u, UC_HOOK_MEM_WRITE, write, pad, out + 3)
    watch(u, UC_HOOK_MEM_READ, read, 0xC0000000, 0xC01CFFFF)
    end = ""
    for function in "wires_free", "chip_off_start":
        u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
        u.reg_write(UC_ARM_REG_LR, back | 1)
        try:
            u.emu_start(SYMBOLS[function] | 1, back, count=1_000_000)
            end += "" if u.reg_read(UC_ARM_REG_PC) == back else f"{function} does not come back"
        except UcError as e:
            end += f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}"
    ok = not end and heard == [[0x20, "stop"], [0x20, "stop"], [0x20, 0, 0, "stop"]]
    print(f"{'ok    ' if ok else 'FAIL  '}the radio's chip is switched off, even if it holds a wire and does not hear that at once" + ("" if ok else f"\n        {end} {heard}"))
    bad |= not ok


def known():
    """What is known of the last run when the player was off only for a moment: the memory has forgotten a bit here and there"""
    global bad
    record, last, magic, repaired, size = 0x137E00, 0x137E80, 0x4E4F4352, 9, 124  # crash.h
    run, before = (struct.pack("<II", magic, how) + rng.randbytes(size - 8) for how in (1, repaired))
    for name, now, then in (("the record of the last run is kept", run, run), ("one that is damaged says nothing, nor does an older one", b"\0" + run[1:], bytes(size))):
        u = player_memory()
        u.mem_map(0, 0x2000)
        for a, data in ((AT, SYSTEM), (PLACE, MORE), (THIRD, SIDE), (record, now), (last, before)):
            u.mem_write(a, data)
        u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
        u.reg_write(UC_ARM_REG_LR, 0x137001)
        u.reg_write(UC_ARM_REG_R0, SYMBOLS["tele"])
        u.emu_start(SYMBOLS["crash_init"] | 1, 0x137000, count=10_000)
        ok = bytes(u.mem_read(last, size)) == then and struct.unpack("<II", u.mem_read(record, 8)) == (magic, 0)
        print(("ok    " if ok else "FAIL  ") + name)
        bad |= not ok


replaced()
radio_off()
known()
picture = [(0x10A000, (ROOT / "os/art/boot.art").read_bytes())]
from_memory = [(a, (ROOT / f).read_bytes()) for a, f in nocturne.IMAGE]
functions = struct.pack("<I", 0x7A024991) + rng.randbytes(MOVED_END - MOVED - 4)
start("by the boot loader", player_memory(), [(PLACE, MORE), (THIRD, SIDE), (AT, SYSTEM), *picture], storage=functions)
u = player_memory()
start("nocturne start", u, from_memory)
other, third = MORE[:4] + rng.randbytes(len(MORE) - 4), rng.randbytes(len(SIDE))
start("and then the installed one, another version", u, [(PLACE, other), (THIRD, third), (AT, SYSTEM), *picture], more=other, side=third)
start("tools/player.py", player_memory(), player.build(), system=dict(player.build())[AT])
u = player_memory()
start("the installed one, without its picture", u, [(PLACE, MORE), (THIRD, SIDE), (AT, SYSTEM)])
sys.exit(bad)
