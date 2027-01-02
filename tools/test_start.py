#!/usr/bin/env python3
"""The first lines of the system (os/src/start.s) in an emulator, however it is started: by the boot loader, with nocturne start
or by tools/player.py, and how it switches the radio's chip off. And before that, the one that is replaced: what goes on in it during USB
recovery (os/src/recovery.c), and when something goes wrong in the middle of a page (os/src/crash.c).
Needs the unicorn package and arm-none-eabi-nm."""
import random
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emulator import system as in_place
from emulator import watch
import nocturne
import player

ROOT = nocturne.ROOT
SYSTEM, MORE, SIDE = ((ROOT / "os" / name).read_bytes() for name in ("a02os.bin", "more.bin", "side.bin"))
SYMBOLS = {n: int(a, 16) for a, _, n in (l.split() for l in subprocess.check_output(
    ["arm-none-eabi-nm", str(ROOT / "os/a02os.elf")], text=True).splitlines() if len(l.split()) == 3)}
AT, PLACE, THIRD, STACK = 0x120000, 0x300000, 0x200000, 0x107E80  # STACK: the ROM's, which calls us
BACK = 0x137D00  # where a function returns to: between the last code and what survives a restart (os/link.ld)
FIRST, FOURTH = SYMBOLS["__codec_start"], SYMBOLS["__fourth_start"]  # where what only the start needs is unpacked to, and where the fourth part goes..
ONLY_START, PART = (subprocess.check_output(["arm-none-eabi-objcopy", "-O", "binary", "-j", s, str(ROOT / "os/a02os.elf"), "/dev/stdout"]) for s in (".start", ".fourth"))  # ..and both
TOLD, UPDATE = 0x137D80, struct.pack("<II", 0x27000, 0xFFFD8FFF)  # by the boot loader, that this is an update (update.h)
MOVED, TO, MOVED_END = 0x113900, 0x205000, 0x1163D0  # the boot program's storage functions
rng, bad = random.Random(3), 0


def player_memory():
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for a, n in ((0x100000, 0x38000), (0x158000, 0x8000), (0x200000, 0x8000), (PLACE, 0x8000), (0xC0000000, 0x1D0000), (0xE0000000, 0x100000)):
        u.mem_map(a, n)
    for a, n in ((0x100000, 0x38000), (0x158000, 0x8000), (0x200000, 0x8000)):
        u.mem_write(a, rng.randbytes(n))  # whatever was there
    u.mem_write(PLACE, b"\xaa" * 0x8000)
    return u


def start(name, u, pieces, system=SYSTEM, more=MORE, side=SIDE, storage=None, over_usb=False):
    global bad
    u.mem_write(TOLD, UPDATE)
    for a, data in pieces:
        assert not (a < STACK + 0x80 and a + len(data) > 0x107000), f"{name}: {a:#x} lies on the stack of the ROM"
        u.mem_write(a, data)
    if storage:
        u.mem_write(MOVED, storage)
    wrong = []

    def write(_u, _k, a, n, v, _d):
        if 0xC0000000 <= a < 0xE0000000 and not 0xC0040010 <= a < 0xC0040020 or AT <= a < AT + len(system) and not FIRST <= a < FIRST + len(ONLY_START):
            wrong.append(f"writes to {a:#x}")
    watch(u, UC_HOOK_MEM_WRITE, write, 1, 0)
    u.reg_write(UC_ARM_REG_SP, STACK)
    main = SYMBOLS["main"] & ~1
    u.emu_start(nocturne.ENTRY, main, count=3_000_000)
    read = lambda a, n: bytes(u.mem_read(a, n))
    for what, ok in (
            ("main() is reached", u.reg_read(UC_ARM_REG_PC) == main), ("the second part is in its place", read(PLACE, len(more)) == more), ("so is the third", read(THIRD, len(side)) == side),
            ("the system is as it was, but for what is unpacked", read(AT, len(system)) == system[:FIRST - AT] + ONLY_START + system[FIRST - AT + len(ONLY_START):]),
            ("the fourth part is in its place", len(PART) > 1000 and read(FOURTH, len(PART)) == PART),
            ("its stack", SYMBOLS["__stack_top"] - 64 <= u.reg_read(UC_ARM_REG_SP) <= SYMBOLS["__stack_top"]),
            ("empty variables", not any(any(read(SYMBOLS[s], SYMBOLS[e] - SYMBOLS[s])) for s, e in ((f"__{n}_start", f"__{n}_end") for n in ("bss", "xbss", "extra", "gap")))),
            ("the pictures are as sent", all(read(a, len(d)) == d for a, d in pieces if a in (SYMBOLS["art_boot"], SYMBOLS["art_wall"]) and d[:4] != MORE[:4])),
            ("no mark is left behind", not any(read(a, 4) == MORE[:4] for a in range(0x100000, AT, 4))),
            ("the storage functions are moved", not storage or read(TO, len(storage)) == storage),
            ("what the boot loader has told counts only for what it has started", (read(TOLD, 8) == UPDATE) == (not over_usb))):
        if not ok:
            wrong.append("not: " + what)
    print(("FAIL  " if wrong else "ok    ") + name + "".join(f"\n        {w}" for w in wrong[:5]))
    bad |= bool(wrong)


ROM = 0x114C  # its routine for USB recovery


def at_work():
    """A player whose system has started, with a page on show: and a boot ROM, which has its interrupt table at 0"""
    u = player_memory()
    u.mem_map(0, 0x2000)
    in_place(u, ROOT / "os", FIRST)
    for a, data in ((0, struct.pack("<I", 0x1001) * 64), (0x1000, b"\x70\x47"), (ROM, struct.pack("<II", 0xFFEEF7FF, 0xFCF4F003)), (0xC003001C, struct.pack("<I", 0x1B))):
        u.mem_write(a, data)
    word = lambda a: struct.unpack("<I", u.mem_read(a, 4))[0]

    def interrupt(n, count=40_000, sp=STACK):  # a change of the speed takes 15,000
        """what the table says for this one. True: it comes back"""
        u.reg_write(UC_ARM_REG_SP, sp)
        u.reg_write(UC_ARM_REG_LR, BACK | 1)
        u.emu_start(word(word(0xE000ED08) + 4 * n), BACK, count=count)
        return u.reg_read(UC_ARM_REG_PC) == BACK
    u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
    u.reg_write(UC_ARM_REG_LR, BACK | 1)
    u.reg_write(UC_ARM_REG_R0, SYMBOLS["tele"])
    u.emu_start(SYMBOLS["crash_init"] | 1, BACK, count=10_000)
    u.mem_write(SYMBOLS["__lists_start"], rng.randbytes(SYMBOLS["__lists_end"] - SYMBOLS["__lists_start"]))  # the variables of a page
    return u, word, interrupt


def replaced():
    """While the computer sends another system to where this one is, the timer that looks after the ROM's routine goes on. While USB is on nothing may touch the
    clock, nor the voltage. The interrupt table lies where the page on show has had its variables: what a computer sends cannot get there"""
    global bad
    usb, watchdog, how, command, timer = 0xC0010028, 0xC003001C, 0x137E04, 0x100AE8, 0xE000E010
    u, word, interrupt = at_work()
    for a, data in ((usb, struct.pack("<I", 1 << 30)), (0xC0000000, struct.pack("<I", 0x18000))):
        u.mem_write(a, data)
    touched = []
    for a in (0xC0001000, 0xC0000110, 0xC0010000):
        u.hook_add(UC_HOOK_MEM_WRITE, lambda u, _k, a, n, v, _d: touched.append(a) if u.mem_read(0xC0000002, 1)[0] & 1 or u.mem_read(0xC0000001, 1)[0] & 0x80 else 0, begin=a, end=a + 3)
    u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
    u.emu_start(SYMBOLS["recovery_start"] | 1, ROM, count=10_000)
    table, came_back, end = word(0xE000ED08), 0, ""
    if u.reg_read(UC_ARM_REG_PC) != ROM or table & 255 or not 0x158000 <= table <= 0x15FF00 or [word(table + 4 * n) == 0x1001 for n in range(64)].count(False) != 2:
        end = f"the table at {table:#x}, "
    u.mem_write(AT, rng.randbytes(len(SYSTEM)))
    try:
        for i in range(200):
            if i == 50:
                u.mem_write(usb, bytes(4))  # the cable is pulled out
            if not interrupt(15):
                break
            came_back += 1
        end += "a restart" if word(watchdog) == 0x11 and word(how) == 7 else "nothing"  # CABLE_OUT in crash.h
    except UcError as e:
        end += f"{e} at {u.reg_read(UC_ARM_REG_PC):#x}"
    if touched:
        end += f", but {touched[0]:#x} is written while USB is on"
    ok = came_back == 150 and end == "a restart"
    print(f"{'ok    ' if ok else 'FAIL  '}another system is sent over this one, and the cable pulled out" + ("" if ok else f"\n        after {came_back} looks: {end}"))
    bad |= not ok

    u, word, interrupt = at_work()
    u.emu_start(SYMBOLS["recovery_start"] | 1, ROM, count=10_000)
    u.mem_write(AT, rng.randbytes(len(SYSTEM)))
    seen = []
    for what in 0x08CD, 0x20CD:  # a piece of it has come, and: start it
        u.mem_write(command, struct.pack("<I11xH", 0x43425355, what))
        seen.append((interrupt(28), word(timer), word(0xE000ED08)))
    ok = seen == [(True, 7, table), (True, 0, 0)]
    print(f"{'ok    ' if ok else 'FAIL  '}and started: the timer and the interrupt table have gone by then" + ("" if ok else f"\n        {seen}"))
    bad |= not ok


def crashes():
    """The same table of a page on show, and something goes wrong in the middle of it: that is noted, and the player restarts"""
    global bad
    wrong, timer = [], 0xC0030168

    def passes(u, _k, a, *_):  # a millisecond from one look to the next
        u.mem_write(timer, struct.pack("<I", struct.unpack("<I", u.mem_read(timer, 4))[0] - 24000 & 0xFFFFFFFF))
    for n, name in enumerate(("a fault", "memory that is not there", "on the bus", "no instruction"), 3):
        u, word, interrupt = at_work()
        frame = [rng.randrange(1 << 32) for _ in range(5)] + [SYMBOLS["app_draw"], SYMBOLS["art_wall"] + 2 * rng.randrange(0x1500), 1 << 24]
        sp = SYMBOLS["__stack_top"] - 0x400
        u.mem_write(sp, struct.pack("<8I", *frame))
        watch(u, UC_HOOK_MEM_READ, passes, timer, timer + 3)
        u.reg_write(UC_ARM_REG_LR, 0xFFFFFFF9)
        try:
            u.reg_write(UC_ARM_REG_SP, sp)
            u.emu_start(word(word(0xE000ED08) + 4 * n), BACK, count=400_000)
            if (word(0xC003001C) & 0x3F, word(0x137E04)) != (0x11, 5) or [word(0x137E00 + 72 + 4 * i) for i in range(1, 9)] != frame:  # FAULT, and where its eight words are: crash.h
                wrong.append(f"{name}: {word(0xC003001C):#x}, {word(0x137E04)}")
        except UcError as e:
            wrong.append(f"{name}: {e} at {u.reg_read(UC_ARM_REG_PC):#x}")
    print(("FAIL  " if wrong else "ok    ") + "something goes wrong in the middle of a page: it is noted, and the player restarts" + "".join(f"\n        {w}" for w in wrong))
    bad |= bool(wrong)


def radio_off():
    """A restart leaves the radio's chip on, and the start switches it off, although the radio's own code is not in memory then. The chip
    listens to the two wires, holds one of them down at first, and does not answer the first two times."""
    global bad
    out, inp, pad, timer, back = 0xC01C0200, 0xC01C0230, 0xC01C0004 + 4 * 25, 0xC0030168, BACK
    u, heard, now = player_memory(), [], 0
    # pull: the chip holds the data wire down, held: at first, for so many clocks; bits: of this byte, None = nobody is talking to it
    line = {"clock": 1, "data": 0, "pull": 1, "held": 5, "bits": None}
    in_place(u, ROOT / "os", FIRST)
    for a, data in ((out, bytes(16)), (pad, struct.pack("<I", 0x40))):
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
        in_place(u, ROOT / "os", FIRST)
        for a, data in ((record, now), (last, before)):
            u.mem_write(a, data)
        u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
        u.reg_write(UC_ARM_REG_LR, BACK | 1)
        u.reg_write(UC_ARM_REG_R0, SYMBOLS["tele"])
        u.emu_start(SYMBOLS["crash_init"] | 1, BACK, count=10_000)
        ok = bytes(u.mem_read(last, size)) == then and struct.unpack("<II", u.mem_read(record, 8)) == (magic, 0)
        print(("ok    " if ok else "FAIL  ") + name)
        bad |= not ok


def damaged():
    """The boot loader adds up the words of the system's file, so it does not see everything. The first lines look more closely at what they unpack,
    and at all in front of it, as that is needed for it: if a bit of these is wrong the player restarts, and nothing has been written or run by then"""
    global bad
    begin, end, watchdog = FIRST - AT, SYMBOLS["packed"] - AT, 0xC003001C  # up to where the packed bytes begin there is nothing
    packed = struct.unpack_from("<I", SYSTEM, end)[0] - AT
    ways = {f"a bit at {i:#x}": ((i, bytes([SYSTEM[i] ^ 1 << rng.randrange(8)])),)
            for i in (4, begin - 1, begin, packed - 1, packed, end - 1, *range(end, end + 8), *(rng.randrange(4, end) for _ in range(40)))}
    for i in (512, begin >> 1 & ~511, packed + 511 & ~511, packed + end >> 1 & ~511, end - 1536 & ~511):  # the sum of the boot loader stays the same
        ways[f"two sectors at {i:#x} have changed places"] = ((i, SYSTEM[i + 512:i + 1024] + SYSTEM[i:i + 512]),)
    wrong = []
    for what, changes in ways.items():
        u, writes = player_memory(), []
        for a, data in ((AT, SYSTEM), (PLACE, MORE), (THIRD, SIDE), (watchdog, struct.pack("<I", 0x1B)), *((AT + i, data) for i, data in changes)):
            u.mem_write(a, data)
        watch(u, UC_HOOK_MEM_WRITE, lambda u, _k, a, n, v, _d: writes.append((a, v)), 1, 0)
        try:
            u.emu_start(nocturne.ENTRY, FIRST, count=200_000)
            stops = ""
        except UcError as e:
            stops = f"{e}, "
        if stops or writes != [(watchdog, 0x11)] or not AT + end < u.reg_read(UC_ARM_REG_PC) < AT + end + 256:
            wrong.append(f"{what}: {stops}{len(writes)} writes, {u.reg_read(UC_ARM_REG_PC):#x}")
    print(f"{'FAIL  ' if wrong else 'ok    '}if what is packed is damaged the player restarts: {len(ways)} ways" + "".join(f"\n        not: {w}" for w in wrong[:5]))
    bad |= bool(wrong)


def tables():
    """Right behind the last table of the storage's driver lie variables of the system. The boot program says where the tables are: is one that
    would reach that far noticed?"""
    global bad
    said = {0x203684: 0x203E00, 0x20368C: 0x203A00, 0x203798: 0x204000, 0x2037A4: 0x204200, 0x2037B0: 0x204400, 0x2037BC: 0x203800}
    ours, end, most = SYMBOLS["__gap_start"], SYMBOLS["__gap_end"], 1024  # over so much of each table the driver makes its check sum
    u = player_memory()
    in_place(u, ROOT / "os", FIRST)

    def beyond(there):
        for a, to in there.items():
            u.mem_write(a, struct.pack("<I", to))
        u.reg_write(UC_ARM_REG_SP, SYMBOLS["__stack_top"])
        u.reg_write(UC_ARM_REG_LR, BACK | 1)
        u.emu_start(SYMBOLS["tables_beyond"] | 1, BACK, count=1000)
        return u.reg_read(UC_ARM_REG_R0)
    wrong = [f"{a:#x} at {to:#x}" for a in said for to in (ours - most, ours - most + 4, ours, (ours + end) // 2 & ~3, end - 4, 0x204FFC) if beyond(said | {a: to}) != (to > ours - most)]
    ok = not wrong and not beyond(said) and said[0x2037B0] + most <= ours < end <= TO
    print(f"{'ok    ' if ok else 'FAIL  '}a table of the storage that lies where variables are is noticed" + "".join(f"\n        not: {w}" for w in wrong[:5]))
    bad |= not ok


replaced()
crashes()
radio_off()
known()
damaged()
tables()
picture = [(0x10A000, (ROOT / "os/art/boot.art").read_bytes())]
from_memory = [(a, (ROOT / f).read_bytes()) for a, f in nocturne.IMAGE]
functions = struct.pack("<I", 0x7A024991) + rng.randbytes(MOVED_END - MOVED - 4)
start("by the boot loader", player_memory(), [(PLACE, MORE), (THIRD, SIDE), (AT, SYSTEM), *picture], storage=functions)
u = player_memory()
start("nocturne start", u, from_memory, over_usb=True)
other, third = MORE[:4] + rng.randbytes(len(MORE) - 4), rng.randbytes(len(SIDE))
start("and then the installed one, another version", u, [(PLACE, other), (THIRD, third), (AT, SYSTEM), *picture], more=other, side=third)
start("tools/player.py", player_memory(), player.build(), system=dict(player.build())[AT], over_usb=True)
u = player_memory()
start("the installed one, without its picture", u, [(PLACE, MORE), (THIRD, SIDE), (AT, SYSTEM)])
sys.exit(bad)
