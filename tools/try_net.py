#!/usr/bin/env python3
"""The safety net (os/boot/net.c) on a real player, before it is written to one, and when it is there. For developers.

  try_net.py [--as-is] [--quiet] [--picture FILE] [--leave ADDRESS]... STAGE RECORD.bin
  try_net.py --stored [--quiet] own|net|failed|asked|last|cable|play|hard

own      the player's own boot program as it is. Everything looks as with every start
net      the same with the net, byte for byte as the installer writes it
picture  with the net and the startup picture in the colour that is chosen on the player
failed   what the net does after three starts that came to nothing
asked    what it does after Play was held down
cable    the same without a cable: somebody has to pull it out and put it in again
last     after six starts that came to nothing: its first instructions lead to USB recovery by themselves, without words
stands   the boot program stands still
dead     the same with a dead timer: only the player's watchdog ends that
play     somebody holds Play down

RECORD.bin is the second boot record of this player (tools/bootlogo.py). Its program runs from memory (os/boot/cold.c), its picture is not
needed.
Nothing is written to the player's storage. Every stage ends in USB recovery by itself: within seconds if all is right, else after five
minutes at the latest, for the net lets no start go on for longer. Two are different: in the stage own there is no net, and in the stage cable
somebody has to put the cable in again. The last line says whether all was right. If the player does not come back at all: pull the cable out,
hold Play for 30 seconds, let go, and it starts as it always has.

The player is restarted first, so that it is as after switching on. With --as-is it stays as it was before USB recovery, whatever that
was: after 30 seconds of Play, after Nocturne has run, after Play was held down while it started. --quiet: with the net that is written
first (net_quiet.bin), which only takes part if a number is in memory. In the stage net there is none, so everything has to be as in own.
--picture: the startup picture in nine colours (os/src/startup.h), if it is not the one in os/art. Only the stages picture and play show
it. --leave: a register (0xc0150018) that is not to be set back to what it is after switching on, if a stage says that this stops the player.

--stored: with the net that has been written to the player's storage: it really starts, and only the notes that starts leave to each other are
put into memory before. --quiet if that is the quiet one. Then own is a start without a number in memory: as if there was no net.
hard     what is told to everybody whose player hangs: pull the cable out, and hold Play for half a minute. The player hangs indeed: it runs
         a few instructions that look at no button. After four minutes they end by themselves. Which net there is does not matter much
         here, for Play ends this by the chip alone, and a player that was off has forgotten all numbers."""
import argparse
import os
import struct
import sys
import time
from pathlib import Path

import bootlogo
import clock
import flash
import kept
import mknet
import player
import screen
import shot
from usb import Problem

ROOT = Path(__file__).resolve().parent.parent
TAIL, TAIL_AT, PICTURE_AT = 0x118000, 0x120000, 0x124000  # os/boot/cold.ld
COLD, JOB = 0x134000, 0x134400
NOTES, NOTE = 0x137DA0, 0x57C0DE00  # os/boot/net.h
WISH = 0x130000  # whoever wants USB recovery after a restart leaves a word here
HOW_FAR, FAR = NOTES + 24, 0xC01D  # os/boot/cold.c: how far the preparation has come, until the net writes there
TRIES = 0x137FF0  # the boot loader counts starts as well (os/boot/stub.c), and trials are not to add up there
SPOT = 0x101200  # the first boot record comes to lie here with every restart, and nothing else ever does
HOLD = "Pull the cable out and hold Play for 30 seconds, then let go: the player starts as it always has."
AT_ONCE, CABLE_OUT, PLAY_DOWN = range(3)  # os/boot/cold.c
ASKED, FAILED, ONCE_MORE = 1, 2, 3  # what a start is for: os/boot/net.c
STILL, HELD = 200, 550
PATIENCE = 330  # seconds: the net ends every start after five minutes, and the way back takes a while
PMU_KEY = 0xC001002C  # bit 1: Play is down
TURNS = 1000000000  # so long stands() (cold.c) waits for somebody to end it: a minute at 96 MHz, two at 48, four at 24
VOLTS, FULL_ENOUGH = 512, 700  # a cable gives more than this; with less than this in the battery it might switch off without a cable
COUNTS = {"failed": 3, "cable": 3, "asked": 1, "last": 6}  # so many starts came to nothing before this one
SECTORS = 50  # of the startup picture
RUN = 0x4E4F4352  # REC_MAGIC in os/src/crash.h: a run of Nocturne has left its record
KNOWN = 9  # the word of that record in which a number is left here: dip_low, which counts for nothing without dips
LONGEST, SOONEST = 240, 12  # seconds: how long the player hangs at most, and how long it is away at least if somebody has held Play for that long
TO_HOLD = 50  # of that are left for somebody who pulls the cable out late: Play has to be down for half a minute before the player ends it itself
HANDS = 240  # so long somebody has to pull the cable out or to press Play. The player waits for ever as long as a computer has found it
# A player that hangs. No interrupt comes through any more, so nothing looks at a button or at the cable. The watchdog is fed, or it would end this.
# When the clock has gone on by LONGEST seconds, it leaves a number and stops with that: then the watchdog restarts the player after 11 s.
HANGS_AT, HANGS = 0x12F000, struct.pack(
    "<16H", 0xB672,  # cpsid i
    0x4C07, 0x4B07, 0x211D, 0x6822,  # ldr r4, =clock.TIME; ldr r3, =LONGEST; movs r1, #0x1d; ldr r2, [r4]
    0x6121, 0x6820, 0x4290, 0xD0FB,  # 1: str r1, [r4, #16], the watchdog; ldr r0, [r4]; cmp r0, r2; beq 1b
    0x4602, 0x3B01, 0xD1F8,  # mov r2, r0; subs r3, #1; bne 1b
    0x4803, 0x4904, 0x6001, 0xE7FE)  # ldr r0, =the place; ldr r1, =the number; str r1, [r0]; b .
THEMES = "teal", "blue", "purple", "pink", "red", "orange", "yellow", "green", "grey"

# What differs between a player that has just been switched on, when its second boot record begins, and one in USB recovery with the maker's
# USB loader: (register, what stays of it, what is set). First of all USB off, for the clock must not change while that is at work.
# Seven more may differ: 0xC0040004, 0xC0040010 to 0xC004001C, 0xC0040300 and 0xC0040308. They belong to the memory at 0x200000 and 0x300000,
# which those two parts hold, and stay as they are: set to 0 at the end of this list, they stopped a player until its watchdog came. Most
# likely nothing answers there once the parts have no clock. The boot program switches the parts on before it sets six of these itself, and
# the net does not use that memory before that.
COLD_AGAIN = (
    (0xC0000000, ~0x18600, 3),        # held in reset: USB, and two parts with memory that the boot program has started already
    (0xC0001000, 0, 0x3000001),       # the processor's clock: 24 MHz
    (0xC0001008, ~0x8600, 3),         # clocks for the same three parts
    (0xC0001010, 0, 0x10),            # and for the storage
    (0xC0150000, 0, 0x101), (0xC0150008, 0, 0x122), (0xC0150018, 0, 0x609),  # its controller
    (0xC01C002C, 0, 0x3001), (0xC01C0030, 0, 0x3001),  # two of its pins
    (0xE000ED24, 0, 0),               # the processor's faults
    (0xC003001C, 0, 0x1D),            # the watchdog
)
# What the registers of a player held before that, when it had come to USB recovery by a restart. None: not always the same, or it says nothing
EXPECTED = {
    0xC0000000: 0x18603, 0xC00000A0: None, 0xC0000100: 0x80806321, 0xC0000110: 0x9E, 0xC0000114: 0x88, 0xC0001000: 0x23000002, 0xC0001008: 0x8008603,
    0xC0001010: 0x211, 0xC0001034: None, 0xC0001060: None, 0xC00010B0: 0x3FE8FF, 0xC00010B8: 0, 0xC0001100: None, 0xC0010000: 0x32E75118,
    0xC0010018: 0x1B4D, 0xC0010028: None, 0xC001002C: None, 0xC001003C: None, 0xC0010040: None, 0xC003001C: 0x1C, 0xC0040004: 0xFF,
    0xC0040010: 0x200000, 0xC0040014: 0x200000, 0xC0040018: 0x300000, 0xC004001C: 0x300000, 0xC0150000: 0x105, 0xC0150004: None,
    0xC0150008: 0x122, 0xC015000C: 0x400, 0xC0150018: 0, 0xC0150020: 0x90, 0xC0150024: 0x29, 0xC0150038: 0x9C, 0xC015003C: None, 0xC015005C: 0,
    **{0xC01C0000 + 4 * i: v for i, v in enumerate((None, 0x2001, 0x2001, 0x2001, 0x2001, 0x2001, 0x2001, 0x2001, 0x2001, 0x1001, 0x1001, 0x2001,
                                                    0x2001, 0x1001, None, None, None, 0x1101, 0x3001, None, None, None, None, None))},
    0xC01C00B0: None, 0xC01C0210: None, 0xC01C0220: None, 0xC01C0304: None, 0xE000E010: None, 0xE000E014: None, 0xE000ED08: 0x119400,
    0xE000ED24: 0x40000, 0xE000ED88: None,
}
STAGES = {  # what to say first; what to wait for; how long it may take
    "own": ("The display shows the startup picture that is on the player now, then Nocturne. After a few seconds it is in USB recovery.",
            AT_ONCE, 60),
    "net": ("The display stays black until Nocturne shows its picture: the startup picture on the player still has the old form, which the "
            "net does not know.\nThen Nocturne, as always. After a few seconds it is in USB recovery.", AT_ONCE, 60),
    "picture": ("The display shows the startup picture in {theme}, and keeps it.", AT_ONCE, 40),
    "failed": ('The display says in {theme}: "The start failed 3 times", "USB recovery", "Ready for the computer", "Or hold Play to start".',
               AT_ONCE, 20),
    "asked": ('The display shows a computer, a cable and a player, and says in {theme}: "USB recovery", "Ready for the computer", "Or hold Play to '
              'start".', AT_ONCE, 20),
    "cable": ('Pull the cable out now. Then the display says in {theme}: "The start failed 3 times", "USB recovery", "Connect the USB cable", '
              '"Or hold Play to start".\nPut the cable in again after that: the player restarts with a dark display.\nIt may also say "Ready '
              'for the computer" then, or at once. That is good as well, and worth to be known.', CABLE_OUT, 300),
    "last": ("The display stays dark or shows what it did before. The player is in USB recovery at once, that of the boot ROM alone: as after six "
             "starts that failed.", AT_ONCE, 20),
    "stands": ("The display stays dark or shows what it did before. After two seconds the player restarts, into USB recovery.", AT_ONCE, 30),
    "dead": ("The display stays dark or shows what it did before. After about eleven seconds the watchdog restarts the player, into USB recovery.",
             AT_ONCE, 40),
    "play": ("Press Play now and keep it down until this program says that you may let go. The display shows the startup picture in {theme}.\n"
             "After about six seconds the player restarts, and shows the picture that is on it now. Some fifteen seconds later it is in USB "
             "recovery.", PLAY_DOWN, 90),
}
STORED = {  # the same for a net that is in the storage. How it begins is told by somebody's hands in two of them
    "own": ("The display shows the startup picture, then Nocturne, as with every start. After a few seconds it is in USB recovery.", None, 60),
    "net": ("The display shows the startup picture in {theme}, then Nocturne. After a few seconds it is in USB recovery.", None, 60),
    "failed": (STAGES["failed"][0], None, 20),
    "asked": (STAGES["asked"][0], None, 20),
    "last": (STAGES["last"][0], None, 20),
    "cable": ('The display says in {theme}: "The start failed 3 times", "USB recovery", "Ready for the computer", "Or hold Play to start".',
              None, 20),
    "play": ("Press Play now and keep it down until this program says that you may let go. The player starts then.\nAfter about six seconds it "
             'restarts, shows a computer, a cable and a player, and says in {theme}: "USB recovery".', None, 60),
    "hard": ("The player is made to hang now. Leave the cable in until this program says something else.", None, LONGEST + 90),
}
BY_HAND = ("Pull the cable out now.\n"
           "Then press Play and keep it down until the display goes dark or shows something else: that can take 30 seconds. Let go.\n"
           "If it is still dark after ten seconds, hold Play once more, for 3 seconds.\n"
           'Put the cable in again when the display shows a menu, or the words "USB recovery".')
BLACK = "With a number in memory the quiet net shows black instead of the startup picture, until Nocturne shows its own."


def pair(v):
    v = NOTE + v if v else 0
    return struct.pack("<II", v, ~v & 0xFFFFFFFF)


def symbol(name):
    """(address, bytes) of something in the net, from the list of names in net.elf"""
    elf = (ROOT / "os/boot/net.elf").read_bytes()
    size, count = struct.unpack_from("<HH", elf, 46)
    sections = [struct.unpack_from("<10I", elf, struct.unpack_from("<I", elf, 32)[0] + i * size) for i in range(count)]
    _, _, _, _, begin, length, texts, *_ = next(s for s in sections if s[1] == 2)
    for text, at, size in (struct.unpack_from("<3I", elf, i) for i in range(begin, begin + length, 16)):
        if elf[sections[texts][4] + text:].startswith(name.encode() + b"\0"):
            return at, size
    raise Problem(f"os/boot/net.elf does not say where {name} is.")


def places():
    """The functions of cold.c that take the place of others"""
    return struct.unpack_from("<4I", (ROOT / "os/boot/cold.bin").read_bytes(), 4)


def prepared(stage, record, picture, net):
    """The program that runs, and what cold.c has to know of it"""
    if stage == "own":
        return record[:bootlogo.PROGRAM], 0, 0
    P = bootlogo.PROGRAM
    program = bytearray(bootlogo.patched(record[:P] + picture + record[P + bootlogo.PICTURE:], net)[:P])
    if stage == "net":
        return bytes(program), 0, 0
    shown, stands, reached, dead = places()
    words = bootlogo.NET + 20  # record: in net_entry.S
    picture_at, show, loader_at = struct.unpack_from("<3I", program, words + 4)

    def instead(place, word, function):  # both the boot program's word and what the net knows of it
        struct.pack_into("<I", program, place - bootlogo.BASE, function)
        struct.pack_into("<I", program, words + word, function)
    instead(picture_at, 8, {"stands": stands, "dead": dead}.get(stage, shown))
    instead(loader_at, 16, reached)
    at, size = symbol("g")  # its variables. The last word of them is the function that reads the boot area
    return bytes(program), at + size - 4, show


def look(m):
    """The registers that matter to the boot program, as they are"""
    r = screen.Registers(m)
    return {at: struct.unpack("<I", r.peek(at))[0] for at in EXPECTED}, [struct.unpack("<I", r.peek(at))[0] for at in kept.REGISTERS]


def tell(registers, place):
    """Which are not as usual after a restart. All of them go into a file"""
    odd = [(at, v) for at, v in registers.items() if EXPECTED[at] is not None and v != EXPECTED[at]]
    print("Registers that are not as usual after a restart:" if odd else "The registers are as usual after a restart.")
    for at, v in odd:
        print(f"  {at:#010x}: {v:#x} and not {EXPECTED[at]:#x}")
    path = place / f"registers-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{at:#010x} {v:#010x}\n" for at, v in registers.items()))
    print(f"All of them are in {path}")


def power(stage, registers):
    """What the player says of the cable and of its battery. A cable that is in from the beginning only shows in the first sign. Without that one
    the net would ask for the cable for ever, with the cable in: so no stage that leads to USB recovery begins then."""
    first, volts, battery = registers[0xC0010028] >> 30 & 1, registers[0xC0010040] & 0x3FF, registers[0xC001003C] & 0x3FF
    says = "there is one", "there is none"
    print(f"The cable: its first sign says that {says[not first]}; its voltage reads {volts}, which says that {says[volts <= VOLTS]}. "
          f"The battery reads {battery}.")
    if not first and stage in ("failed", "asked", "last", "cable"):
        raise Problem("The first sign does not show the cable, although it is in. The net would ask for the cable then, and start again every five "
                      "minutes. So this stage does not begin.")
    if stage == "cable" and 0 < battery < FULL_ENOUGH:
        raise Problem(f"The battery is too low for a start without a cable. Charge it until it reads {FULL_ENOUGH}.")


def differs(m, want, place, name):
    """How many points of the display are not as they should be. What is on it goes into a file"""
    got = shot.read(m)
    path = place / f"display-{name}.ppm"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"P6 128 160 255\n" + shot.rgb(got))
    print(f"What is on the display is in {path}")
    return sum(a != b for a, b in zip(got, want))


def left_before(m, stage, theme, quiet):
    """What starts leave to each other, and a list for Nocturne: it is to go to USB recovery after three seconds"""
    notes = pair(started(stage, quiet) - 1) + pair(ASKED if stage == "asked" else 0) + struct.pack("<4I", NOTE + theme, 0, 0, 0)
    steps, soak, _ = player.trial(["3"])
    m.write(player.RECORD, bytes(4))
    m.write(player.LAST, bytes(4))
    m.write(TRIES, bytes(8))
    player.leave(m, steps, soak)
    return notes


def restarted(m):
    """Whether the player restarts, with all notes in its memory. m.restart() wipes away how many starts have come to nothing before."""
    m.timeout = 3000
    try:
        m.write(WISH, bytes(4))
        screen.restart(m)
    except Problem:  # as it should be: it does not answer any more
        pass
    m.close()
    return flash.gone(15)


def begin_stored(m, stage, theme, quiet):
    """The player starts as it does by itself. Returns what has been left to it."""
    notes = left_before(m, stage, theme, quiet)
    if stage == "own":
        notes = os.urandom(16) + bytes(16)
    m.write(NOTES, notes)
    if stage == "play":
        r, end = screen.Registers(m), time.monotonic() + HANDS
        while not struct.unpack("<I", r.peek(PMU_KEY))[0] & 2:
            if time.monotonic() > end:
                raise Problem("Nobody has pressed Play.")
            time.sleep(0.2)
    if not restarted(m):
        raise Problem("The player did not restart.")
    return notes


def hang(m, theme, quiet):
    """From now on the player hangs, until somebody holds Play down or it ends that itself. Returns the number by which its memory is known again"""
    number, r = 1 << 24 | int.from_bytes(os.urandom(3), "little"), screen.Registers(m)
    before = r.peek(clock.TIME)
    time.sleep(1.2)
    if r.peek(clock.TIME) == before:
        raise Problem("The player's clock stands still, and by that it would know when to end this. So this stage does not begin.")
    m.write(player.TRIAL, bytes(4))  # there is no list for Nocturne: it starts as always
    m.write(player.RECORD, struct.pack("<32I", RUN, *[0] * (KNOWN - 1), number, *[0] * (31 - KNOWN)))
    m.write(NOTES, pair(started("hard", quiet) - 1) + pair(0) + struct.pack("<4I", NOTE + theme, 0, 0, 0))
    m.write(WISH, bytes(4))
    m.write(TRIES, bytes(8))
    m.write(HANGS_AT, HANGS + struct.pack("<4I", clock.TIME, LONGEST, player.RECORD + 4 * KNOWN, number + 1))
    m.timeout = 3000
    m.jump(HANGS_AT | 1)
    try:
        m.peek(SPOT, 4)
    except Problem:  # as it should be: it does not answer any more
        return number
    raise Problem("The player still answers, so it does not hang.")


def by_hand(number, theme, place, quiet):
    """Somebody pulls the cable out, holds Play and puts the cable in again. What has become of the player?"""
    if flash.gone(6):  # with those before it is long enough for the watchdog, if the player does something else than to hang
        raise Problem("The player has gone, and nobody was told to pull the cable out yet.")
    print(BY_HAND, flush=True)
    if not flash.gone(LONGEST - TO_HOLD):
        raise Problem(f"Nobody has pulled the cable out. The player starts again by itself after {LONGEST // 60} minutes.")
    out = time.monotonic()
    while not flash.plugged():
        if time.monotonic() - out > STORED["hard"][2]:
            return False, ["The player did not come back.", HOLD]
        time.sleep(.2)
    away = time.monotonic() - out
    flash.connect()
    m = player.Memory(player.kit())
    try:
        ok, said = verdict_hard(m, number, theme, place, quiet)
        said.append(f"It was away from the computer for {away:.0f} s{', which is too short for that' if away < SOONEST else ''}.")
        player.report(m)
        m.write(NOTES, bytes(32))
        m.write(WISH, bytes(4))
    finally:
        m.close()
    return ok and away >= SOONEST, said


def verdict_hard(m, number, theme, place, quiet):
    """(right, what there is to say about it). Three things show that it was Play: the memory was without power; or it was not, and the
    program that hung was ended by somebody else; or the net tells of it, as Play was still down when the chip started the player again."""
    run, before = m.words(player.RECORD, 32), m.words(player.LAST, 32)
    notes, (took, where, when) = m.peek(NOTES, 16), m.words(NOTES + 20, 3)
    known = [v[KNOWN] for v in (run, before) if v[0] == RUN]
    if number + 1 in known:
        return False, [f"The player has ended this by itself, after {LONGEST // 60} minutes: Play was not held for long enough, "
                       "or that does nothing."]
    said = ["The player's memory was kept: its chip has restarted it." if number in known else "The player's memory was empty: it was really off."]
    if run[0] == RUN and run[KNOWN] != number:
        by = [n for b, n in player.WOKEN if run[30] & b]
        return True, said + ["Nocturne has started after that" + (f", switched on by {', '.join(by)}." if by else ".")]
    ticks, odd = when & 0xFFFFFF, differs(m, mknet.drawn(mknet.ASKED | mknet.PLUGGED, theme), place, "hard")
    ok = odd < 20 and notes[8:] == pair(ONCE_MORE) and HELD <= ticks < HELD + 200
    said += [f"Play was still down when it started. The net restarted it after {ticks / 100:.2f} s, into USB recovery."] if ok else [
        "Neither Nocturne nor the net tells of a start after that.",
        f"What the net has left in memory: {notes.hex(' ', 4)}, {took:#x}, {where:#x}, {when:#x}"]
    return ok, said + [f"{odd} of {shot.W * shot.H} points of the display are not as they should be in USB recovery after Play was held."]


def begin(m, stage, ready, picture, theme, quiet, leave):
    """Leaves everything in memory and starts it. Returns the mark that a restart would wipe away, and the registers that are set before."""
    (program, read_at, show), cold = ready
    _, wait, _ = STAGES[stage]
    notes = left_before(m, stage, theme, quiet)
    if stage == "net" and quiet:
        notes = os.urandom(32)  # as after switching on
    registers = [r for r in COLD_AGAIN if r[0] not in leave]
    mark = os.urandom(16)
    m.write(SPOT, mark)
    m.write(NOTES, notes)
    here = TAIL - bootlogo.BASE
    m.write(bootlogo.BASE, program[:here])
    m.write(TAIL_AT, program[here:])
    m.write(PICTURE_AT, picture[:SECTORS * 512])
    m.write(COLD, cold)
    m.write(JOB, struct.pack("<11I", TAIL, TAIL_AT, len(program) - here, wait, PICTURE_AT, read_at, show, TURNS, 0, 0, len(registers)) +
            b"".join(struct.pack("<3I", at, keep & 0xFFFFFFFF, value) for at, keep, value in registers))
    if m.peek(SPOT, 16) != mark or m.peek(bootlogo.BASE, here) != program[:here] or m.peek(TAIL_AT, len(program) - here) != program[here:]:
        raise Problem("The player's memory does not keep what is written.")
    m.jump(struct.unpack_from("<I", cold)[0])
    return mark, [at for at, _, _ in registers]


def started(stage, quiet):
    """The number of this start among those that come to nothing. The quiet net wants one before it, or it takes no part"""
    return max(COUNTS.get(stage, 0), int(quiet)) + 1


def paces(took):
    return f"The boot loader's turn came after {(took & 0xFFFF) / 100:.2f} s; the storage was left alone for {(took >> 16) / 100:.2f} s at most."


def last_resort(notes, took, when):
    """(right, what there is to say about it): the first instructions leave zeros there before they go to the boot ROM, and nobody else does"""
    ok = notes == bytes(8) + pair(0) and not took and not when
    return ok, [f"The first instructions {'led' if ok else 'did not lead'} to the boot ROM's USB recovery."]


def standstill(where, registers):
    """Where the player stood still, if that was before the net or anybody else has taken part in the start; else nothing"""
    n = where & 0xFFFF
    if where >> 16 != FAR or n > len(registers) + 1:
        return []
    if n < len(registers):
        return [f"The player stood still when the register {registers[n]:#x} was set, before the start. Try again with --leave {registers[n]:#x}."]
    return ["The start had not begun yet." if n == len(registers) else "The start had begun, but whoever ended it has left no note of where it was."]


def verdict(m, stage, mark, registers, picture, theme, place, quiet):
    """(right, what there is to say about it)"""
    kept_mark = m.peek(SPOT, 16) == mark
    notes = m.peek(NOTES, 16)
    took, where, when = m.words(NOTES + 20, 3)
    begun = where == (FAR << 16) + len(registers) + 1  # and nobody has ended this start: only the watchdog, if it was not the stage itself
    said, n = [], started(stage, quiet)

    def left(count, wish):
        return notes == pair(count) + pair(wish)
    if stage in ("own", "net"):
        magic, _, info = m.words(player.TRIAL, 3)
        m.write(player.TRIAL, bytes(4))
        through = info >> 24 == 1
        if left(0, 0) and took and stage == "net" and not quiet:
            said.append(paces(took))
        said.append("It came to Nocturne without a restart." if kept_mark and through else
                    "There was a restart on the way." if through else "Nocturne did not come to its end.")
        return kept_mark and through, said + ([] if kept_mark else standstill(where, registers))
    ticks = when & 0xFFFFFF
    if stage == "picture":
        odd = differs(m, colours(picture, theme), place, stage)
        ok = kept_mark and left(0, 0) and odd < 20 and 0 < took & 0xFFFF < 6000
        said.append(paces(took))
        said.append(f"{odd} of {shot.W * shot.H} points of the display are not as in the picture in {THEMES[theme]}.")
    elif stage == "cable" and not kept_mark:
        ok = left(n, FAILED)
        said.append("The first sign of a cable follows it: the player restarted when the cable was put in.")
    elif stage in ("failed", "asked", "cable"):
        odd = differs(m, mknet.drawn((mknet.ASKED if stage == "asked" else mknet.FAILED) | mknet.PLUGGED, theme), place, stage)
        ok = kept_mark and left(n, ONCE_MORE) and odd < 20
        said.append(f"{odd} of {shot.W * shot.H} points of the display are not as they should be.")
        if stage == "cable":
            said.append("The first sign of a cable does not follow it, only the voltage does.")
        if left(n, 0):
            said.append("The net's timer beside USB recovery has not noticed that a program came from the computer.")
    elif stage == "stands":
        stands = places()[1]
        ok = not kept_mark and left(n, 0) and stands - 1 <= where < stands + 48 and STILL <= ticks < STILL + 100
        said.append(f"It was at {where:#x} for {ticks / 100:.2f} s, part {when >> 24} of the start.")
    elif stage == "last":
        ok, said = last_resort(notes, took, when)
        ok = ok and kept_mark and begun
    elif stage == "dead":
        ok = not kept_mark and left(n, 0) and begun and not when
        said.append(f"The number of this start is {'still' if left(n, 0) else 'not'} in memory after the watchdog's restart.")
    else:
        ok = not kept_mark and left(n, ASKED) and HELD <= ticks < HELD + 200
        said.append(f"The net restarted the player after {ticks / 100:.2f} s." if ok else "The net has left no note that Play was held.")
    if stage == "cable":
        signs, = m.words(JOB + 36, 1)
        first, volts = signs >> 16, signs & 0xFFFF
        if first and volts > VOLTS:
            return False, ["Nobody has pulled the cable out."]
        said.append(f"Without the cable its first sign said that there is {'one' if first else 'none'}, and its voltage read {volts}.")
    if stage in ("stands", "dead") and not kept_mark and m.words(JOB + 32, 1)[0] == 1:
        ok = False
        who = "neither the net nor the watchdog came" if stage == "stands" else "the watchdog did not come"
        said.append(f"But {who}: the trial has ended itself.")
    if stage != "cable" and kept_mark == (stage in ("stands", "dead", "play")):
        said.append("There was no restart." if kept_mark else "There was a restart on the way.")
    if not ok:
        said += standstill(where, registers)
        said.append(f"What the net has left in memory: {notes.hex(' ', 4)}, {took:#x}, {where:#x}, {when:#x}")
    return ok, said


def verdict_stored(m, stage, before, theme, place, quiet):
    """The same for a start from the storage. The notes tell everything there, as every start wipes the mark away."""
    notes, (took, where, when) = m.peek(NOTES, 16), m.words(NOTES + 20, 3)
    through = m.words(player.TRIAL, 3)[2] >> 24 == 1
    m.write(player.TRIAL, bytes(4))
    alone, n, said = notes == before[:16], started(stage, quiet), []
    if stage in ("own", "net"):
        said.append("It came to Nocturne." if through else "Nocturne did not come to its end.")
        if stage == "own":
            ok = through and alone
            said.append("The net has left its notes in memory as they were." if alone else "Somebody has changed the notes in memory.")
        else:
            ok = through and notes == pair(0) * 2 and took and not when
            said += [paces(took)] * bool(took)
    elif stage == "last":
        ok, said = last_resort(notes, took, when)
    else:
        odd = differs(m, mknet.drawn((mknet.FAILED if stage in ("failed", "cable") else mknet.ASKED) | mknet.PLUGGED, theme), place, stage)
        # with a restart when the cable goes out, and one when it comes; with the start that Play has ended
        counts = {"cable": (n, n + 1, n + 2), "play": (n + 1,)}.get(stage, (n,))
        ok = odd < 20 and any(notes == pair(count) + pair(ONCE_MORE) for count in counts)
        said.append(f"{odd} of {shot.W * shot.H} points of the display are not as they should be.")
        if stage == "cable" and ok:
            said.append("The first sign of a cable " + ("does not follow it, and only the voltage does." if notes[:8] == pair(n + 1) else
                        "follows it: a restart when it went out, and one when it came." if notes[:8] == pair(n + 2) else
                        "goes on saying that there is one. So the player stayed in USB recovery without it."))
        ticks = when & 0xFFFFFF
        if stage == "play":
            held = HELD <= ticks < HELD + 200
            ok = ok and held
            said.append(f"The net restarted the player after {ticks / 100:.2f} s." if held else "The net has left no note that Play was held.")
        elif when:
            ok = False
            said.append(f"A start has come to nothing on the way: at {where:#x} after {ticks / 100:.2f} s, in its part {when >> 24}.")
    if not ok:
        if alone and stage != "own":
            said.append("Nothing has changed in its notes: is this net in the first copy of the boot record?")
        said.append(f"What the net has left in memory: {notes.hex(' ', 4)}, {took:#x}, {where:#x}, {when:#x}")
    return ok, said


def startup(path):
    """The startup picture as it lies in the boot record"""
    b = path.read_bytes()
    if not b.startswith(bootlogo.PACKED):
        raise Problem(f"{path} is not a startup picture in nine colours.")
    return b[:SECTORS * 512].ljust(bootlogo.PICTURE, b"\0")


def colours(picture, theme):
    palette = struct.unpack_from("<256H", picture, 512 * (1 + theme))
    return [palette[b] for b in picture[10 * 512:SECTORS * 512]]


def back(stage, secs):
    """Waits until the player is in USB recovery. False: it has started its original system"""
    try:
        return player.back_to_recovery(secs)
    except Problem:
        if stage in ("own", "cable"):
            raise
    print(f"It should have been back after {secs} seconds. Please go on waiting: every start ends after five minutes at the latest.", flush=True)
    return player.back_to_recovery(PATIENCE - secs)


def run_stored(stage, quiet, place):
    flash.connect()
    m = player.Memory(player.kit())
    try:
        registers, four = look(m)
        power({"play": "asked", "hard": "cable"}.get(stage, stage), registers)  # there the words come from the storage as well
        theme, (text, _, secs) = kept.theme(four), STORED[stage]
        print(f"\n{text.format(theme=THEMES[theme])}\n" + (BLACK + "\n") * (quiet and stage in ("net", "play")), flush=True)
        before = hang(m, theme, quiet) if stage == "hard" else begin_stored(m, stage, theme, quiet)
    finally:
        m.close()
    if stage == "hard":
        return by_hand(before, theme, place, quiet)
    return ending(stage, secs, lambda m: verdict_stored(m, stage, before, theme, place, quiet), stage == "cable")


def run(stage, record, picture, as_is, quiet, leave, place):
    # first of all: if a file is missing, the player is not touched
    ready = prepared(stage, record, picture, "net_quiet.bin" if quiet else "net.bin"), (ROOT / "os/boot/cold.bin").read_bytes()
    flash.connect()
    if not as_is:
        m = player.Memory(player.kit())
        if not m.restart(stay=True):
            raise Problem("The player did not restart. " + HOLD)
        flash.connect(15)
    m = player.Memory(player.kit())
    try:
        registers, four = look(m)
        tell(registers, place)
        power(stage, registers)
        theme = kept.theme(four)
        text, wait, secs = STAGES["own" if stage == "net" and quiet else stage]
        print(f"\n{text.format(theme=THEMES[theme])}\n", flush=True)
        mark, registers = begin(m, stage, ready, picture, theme, quiet, leave)
    finally:
        m.close()
    if not flash.gone(60 if wait else 15):
        return False, ["The player did not begin. " + HOLD]
    return ending(stage, secs, lambda m: verdict(m, stage, mark, registers, picture, theme, place, quiet))


def ending(stage, secs, judge, hands=False):
    """The player has begun. Waits until it is in USB recovery, and has a look at what is left in its memory then. hands: somebody pulls the
    cable out there and puts it in again"""
    began = time.monotonic()
    try:
        there = back(stage, secs)
        if hands and there:
            print('Pull the cable out now. The player restarts, and says "Connect the USB cable" instead of "Ready for the computer".\n'
                  "Put the cable in again after that.", flush=True)
            u = flash.opened(player.RECOVERY)  # to know it when it goes
            if u:
                u.close()
            if not flash.gone(HANDS):
                return False, ["Nobody has pulled the cable out."]
            secs, began = 300, time.monotonic()
            there = back(stage, secs)
    except Problem:
        return False, [f"After {time.monotonic() - began:.0f} s the player is still not in USB recovery.",
                       *["If the cable was out for five minutes, the net has switched the player off, as it should. Then put the cable in, "
                         "switch the player on and begin again. If not:"] * (stage == "cable"), HOLD]
    took = time.monotonic() - began
    if stage == "play":
        print("You may let go of Play now.")
    if not there:
        return False, ["The player started its original system."]
    m = player.Memory(player.kit())
    try:
        ok, said = judge(m)
        said.append(f"{took:.0f} s after the beginning it was in USB recovery{', which is too late' if took > secs else ''}.")
        ok = ok and took <= secs
        if not ok:
            player.report(m)
        m.write(NOTES, bytes(32))  # so that nothing of this is left for the next start
        m.write(WISH, bytes(4))
    finally:
        m.close()
    return ok, said


def main(a):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stage", choices=[*STAGES, "hard"])
    p.add_argument("record", type=Path, nargs="?")
    p.add_argument("--stored", action="store_true")
    p.add_argument("--as-is", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--picture", type=Path, default=ROOT / "os/art/startup.pic")
    p.add_argument("--leave", type=lambda s: int(s, 0), action="append", default=[])
    a = p.parse_args(a)
    if a.stored:
        if a.stage not in STORED or a.stage == "own" and not a.quiet:
            p.error(f"there is no stage {a.stage} for a net that is in the storage")
        return told(*run_stored(a.stage, a.quiet, player.HOME.parent / "player"), a)
    if a.stage not in STAGES or not a.record:
        p.error("this stage is only there with --stored" if a.record else "the boot record is missing")
    record = a.record.read_bytes()
    picture = startup(a.picture) if a.stage in ("picture", "play") else bytes(bootlogo.PICTURE)
    if not bootlogo.starts(bootlogo.bare(record)):
        raise Problem("This is not the second boot record of a player that Nocturne knows.")
    return told(*run(a.stage, bootlogo.bare(record), picture, a.as_is, a.quiet, a.leave, player.HOME.parent / "player"), a)


def told(ok, said, a):
    print(*said, sep="\n")
    print(f"{'RIGHT' if ok else 'NOT RIGHT'}: stage {a.stage}{', the quiet net' if a.quiet else ''}{', from the storage' if a.stored else ''}")
    return not ok


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        print(flash.reason(e))
        print("NOT RIGHT: it did not come to its end. Nothing was written to the player's storage. " + HOLD)
        sys.exit(1)
