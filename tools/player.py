#!/usr/bin/env python3
"""Tests on a real player over USB, for developers.

While Nocturne runs, plugged in, whatever it is doing:
  player.py state            where it is now
  player.py report           how it has been, and the run before
  player.py peek ADDR [N]    N words of memory
  player.py load [SECONDS]   how much the processor has to do meanwhile (10)
  player.py key KEY...       presses these buttons; a number: seconds to wait
  player.py recover [--now]  sends it to USB recovery. Whoever is at the player may say no, but not with --now
  player.py drives [off]     it shows its storages to this computer, like Copy files in its settings, or goes back
All others change to USB recovery by themselves; the player may also be there already, or in its original menus:
  player.py report, state, peek  the same from there: how the last run ended, and where the system was
  player.py poke ADDR VALUE  write one word
  player.py try STEP...      start the installed system, press buttons, come back to USB recovery, report
  player.py run STEP...      the same with the system built here; it runs from memory, nothing is installed
  player.py original         start the original system
  player.py storage [FILE]   what a run with "look" or "dry" has left in memory, or in FILE
  player.py motion [FILE]    what the motion sensor feels while somebody walks with the player for two minutes, as a table: for whoever
                             improves the step counter (sim/gait.py FILE counts the steps in it)
  player.py hung [FILE]      the note of a storage driver that did not start during an installation (without FILE: the newest)
KEY, STEP: next prev m down back play power volup voldn fwd rwd, or a number: seconds to wait (without one 0.6 between two buttons).
Before the steps, one or more of these:
  soak    the endurance test, music goes on for ever once a song has been chosen
  look    at the end all tables of the built-in storage are copied, and shown here
  dry     the same; and at the start and at the end the storage is written, but only as a trial: it is noted what would have been
          written. These notes lie in the memory of the decoders, so no song may be played
  write   the same, and it is really written: what the start puts right, and at the end a small file, which is read back and deleted,
          and the settings. Only on a player that has the safety net in its boot program, others stay as they are
  sums    at the end every file of the built-in storage is read, which takes minutes, and compared with the last time. With this at
          the end of the line also with a folder of this computer: --with FOLDER

Memory survives a restart, but the USB loader takes 0x118000-0x11e000. A run that crashes or hangs comes back to USB
recovery by itself; after three in a row in the first minute the player starts its original system."""
import struct
import sys
import time
from pathlib import Path

import flash
import parts
import storage_notes
import usb
from usb import NOBODY, RECOVERY, RUNNING, Problem, Running, plugged

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home() / ".local/share/nocturne/parts"
STATE, RECORD, LAST, TRIAL, NOTE = 0x102000, 0x137E00, 0x137E80, 0x137F00, 0x137FF8
STUB = 0x12F000  # in the middle of the system's code, which nobody needs to read back
MAGIC, STEPS = 0x4C414952, 114
KEYS = Running.KEYS
WORDS = {"soak": 1, "look": 2, "dry": 4, "sums": 8, "write": 16}  # TRIAL_* in os/src/trial.h
MORE = "next next next m next play".split()  # from Home, wherever it stands: with a song to go on with that is not at its beginning
TAPE, SOUNDS = b"Nocturne motion\0", 0x10A000  # struct tape in os/src/stepsapp.c lies in the 32 KB from there

# struct tele in os/src/main.c
FIELDS = ("magic beat cmd ladder gpio1 pmukey screen sel nent last_key keys mount sectors sd_retries sd_errors underruns timeouts "
          "have_vol battery usb ms raw0 raw1 poke_addr poke_val bt_state bt_ndev bt_cur bt_abs " + " ".join(f"bt{i}" for i in range(8)) +
          " playing secs " + " ".join(f"crash{i}" for i in range(14)) + " step pictures radio_state radio_khz radio_chip radio_at radio_got radio_lost effort").split()
HEX = ("gpio1", "pmukey", "mount", "radio_chip", "radio_at", "effort", *(f"bt{i}" for i in range(8)))
SCREENS = {0: "home", 1: "music", 2: "bluetooth", 3: "device", 4: "recorder", 5: "style", 6: "settings", 7: "output", 8: "song", 9: "sure?",
           10: "radio", 11: "more", 12: "program", 100: "playing"}

# struct record in os/src/crash.h
WOKEN = ((1, "a long press of Play"), (2, "a short press of Play"), (4, "a reset"), (0x10, "an alarm"), (0x800, "the slide switch"))
HOW = ("still running, or ended without notice (watchdog, power loss)", "switched off", "original system chosen", "USB recovery chosen",
       "Back held for 8 s", "crashed", "first start after an installation", "USB recovery, cable pulled out", "USB recovery, no computer",
       "a new start to put the built-in storage in order", "the alarm started it on USB power")
PHASE = "starting|menus|reading a file|decoding|waiting for the sound|drawing|buttons|card transfer".split("|")
FAULT = "exception r0 r1 r2 r3 r12 lr pc psr cfsr hfsr addr".split()


class Memory(flash.Loader):
    def peek(self, addr, size):
        """Bytes from memory: a function that returns the place where the loader then finds the address and the size."""
        out = b""
        while len(out) < size:
            n = min(4096, size - len(out))
            self.write(STUB, struct.pack("<HHIII", 0x4800, 0x4770, STUB + 8, addr + len(out), n))  # ldr r0, [pc]; bx lr
            out += self.call(STUB | 1)
        return out

    def words(self, addr, n):
        return struct.unpack(f"<{n}I", self.peek(addr, 4 * n))


def back_to_recovery(secs):
    """Waits for the player to come back there. False: it has started the original system."""
    end = time.time() + secs
    while time.time() < end:
        mode = plugged()
        if mode and mode != RUNNING:
            time.sleep(1)
            return mode == RECOVERY
        time.sleep(0.2)
    raise Problem("The player did not come back.")


def running():
    u = flash.opened(RUNNING) if plugged() == RUNNING else None
    if not u:
        raise Problem(NOBODY)
    return u


def kit():
    return parts.prepare(HOME)


def fields(m):
    s = dict(zip(FIELDS, m.words(STATE, len(FIELDS))))
    s["wish"], s["usb"] = s["usb"] >> 8, s["usb"] & 255  # USB_* in os/src/usbdev.h: what has become of the computer's last wish
    return s


WISHES = ("refused at the player", "its drives, but an alarm rings", "its drives, but it records", "its drives, but it is busy", "its drives, they are there",
          "its drives, they may go", "its drives, not seen to yet", *["USB recovery, not seen to yet"] * 2)  # from USB_REFUSED on (os/src/usbdev.h)


def state(m):
    s = fields(m)
    if s["magic"] != 0x4E4F4354:
        print("state: nothing left of it")
        return
    print("state: " + "  ".join(f"{k}={v:#x}" if k in HEX else f"{k}={v}" for k, v in s.items()
                                if v and not k.startswith(("crash", "raw", "poke", "magic", "cmd", "beat"))))
    can = lambda yes: "can be written" if yes else "cannot be written"
    there = [f"{name}, {can(s['mount'] >> 16 + n & 1)}" for n, name in ((1, "the built-in one"), (0, "the card")) if s["mount"] >> n & 1]  # OWN, CARD
    if usb.shows() == 2:
        there = [f"{d.name} as drive {d.device}, {can(d.writable)}" for d in usb.system_drives() or () if d.device]
    print("storages: " + ("; ".join(there) or "none"))
    if s["wish"]:
        print("the computer has asked for: " + (WISHES[s["wish"] - 1] if s["wish"] <= len(WISHES) else hex(s["wish"])))
    if STATE < s["effort"] < 0x10A000:  # older versions have nothing there
        print("processor: " + shares(worked(m, s)))
    if usb.shows() == 2:
        print("\n".join(["what happened at its drives last:"] + ["  " + x for x in m.happened()]))
    last = trail(m, s["keys"])
    if last:
        print("buttons pressed on: " + ", ".join(f"{SCREENS.get(a, a)} {b}" for a, b in last))


def worked(m, s):
    """For how many seconds since the start it worked at 96, 144 and 192 MHz, and had nothing to do: struct effort in os/src/hw.h"""
    secs = [n * 4096 / 96e6 for n in m.words(s["effort"] + 16, 3)]
    return secs + [max(0, s["ms"] / 1000 - sum(secs))]


def shares(secs):
    total = sum(secs) or 1
    parts = [f"{100 * s / total:.0f} % {what}" for s, what in zip(secs, ("work at 96 MHz", "at 144 MHz", "at 192 MHz", "nothing to do")) if s]
    return f"in {total:.0f} s it had work for {sum(s * mhz for s, mhz in zip(secs, (96, 144, 192))) / total:.0f} MHz: " + ", ".join(parts)


def load(m, secs):
    before = worked(m, fields(m))
    time.sleep(secs)
    print(shares([b - a for a, b in zip(before, worked(m, fields(m)))]))


def trail(m, keys):
    """The screen and the place on it at each of the last buttons, 64 at most. keys: how many there were"""
    t = m.peek(STATE + 4 * len(FIELDS), 128)
    return [(t[2 * (i % 64)], t[2 * (i % 64) + 1]) for i in range(max(1, keys - 63), keys + 1)]


def report(m):
    for title, at in (("this run", RECORD), ("the one before", LAST)):
        v = m.words(at, 32)
        if v[0] != 0x4E4F4352:
            print(f"{title}: no record")
            continue
        name = lambda t, i: t[i] if i < len(t) else hex(i)
        print(f"{title}: {name(HOW, v[1])}, after {v[4] / 1000:.0f} s" + ("; the power was lost, this is what was saved last" if v[17] else ""))
        if v[30] & 0xFFFF:
            print("  switched on by " + ", ".join(n for b, n in WOKEN if v[30] & b))
        mhz = (v[2] >> 8 & 0xFF) * 48  # older versions did not write it down, and always had 96
        print(f"  last doing: {name(PHASE, v[2] & 0xFF)}, at {mhz or 96} MHz; last watchdog feed from {v[3]:#x} (arm-none-eabi-addr2line -fe os/a02os.elf)")
        print(f"  longest time between feeds {v[5] / 96000:.1f} ms; stack never used {v[11]} bytes; endurance test {'on' if v[15] else 'off'}")
        print(f"  lowest readings: buttons at rest {v[6]}, battery {v[7]}; battery at the end {v[16]}")
        print(f"  button readings too short for a finger: {v[8]}" + (f", lowest {v[9]} with battery {v[10]}" if v[8] else ""))
        print(f"  sound gaps {v[12]}, sound stalls {v[13]}, card errors {v[14]}")
        if v[2] >> 16:
            print(f"  built-in storage: {v[2] >> 16 & 0xFF} pages needed the slower clock" + (", and it went on with that" if v[2] >> 31 else ""))
        if v[31] and v[31] != v[0]:  # in one that an older version has saved the next record begins here
            print(f"  the display's DMA did not end after {v[31] / 1000:.1f} s: from then on the processor sent the pictures")
        if v[1] == 5:
            print("  " + "  ".join(f"{n}={x:#x}" for n, x in zip(FAULT, v[18:30])))


def trial(steps):
    """struct trial in os/src/trial.h, and the seconds it takes"""
    what, out, wait, total = 0, [], None, 0
    while steps[:1] and steps[0] in WORDS:
        what, steps = what | WORDS[steps[0]], steps[1:]
    for s in steps + [""]:
        if s and s not in KEYS:
            try:
                wait = (wait or 0) + float(s)
            except ValueError:
                raise Problem(f"Not a button and not a number: {s}")
            continue
        ticks = round((0.6 if wait is None else wait) * 50)
        total, wait = total + ticks / 50, None
        while ticks > 4095:  # more than fits: steps that only wait
            out.append(4095 << 4)
            ticks -= 4095
        out.append(ticks << 4 | (KEYS.index(s) + 1 if s else 0))
    return out, what, total


def hung(path):
    """struct report in os/boot/watch.h"""
    v = list(struct.unpack("<251I", path.read_bytes()))
    what, ticks, _exc, sp = [v.pop(0) for _ in range(5)][1:]
    take = lambda n: [v.pop(0) for _ in range(n)]
    fault, saved, kept, storage, dma, pads, pins, clocks, stack = map(take, (4, 8, 8, 24, 8, 48, 2, 16, 128))
    rows = lambda title, w: print(f"{title}:" + "".join(("\n  " if i % 8 == 0 else " ") + f"{x:08x}" for i, x in enumerate(w)))
    print(path.name)
    print(f"{'time over' if fault[0] == 15 else f'crashed (exception {fault[0]}, {fault[1]:#x} {fault[2]:#x} at {fault[3]:#x})'} after {ticks / 100:.2f} s")
    print("  " + "  ".join(f"{n}={x:#x}" for n, x in zip(["r0", "r1", "r2", "r3", "r12", "lr", "pc", "psr"] + [f"r{i}" for i in range(4, 12)], saved + kept)) + f"  sp={sp:#x}")
    print("called from: " + " ".join(f"{x - 1:#x}" for x in stack if 0x11E000 <= x < 0x125400 and x & 1))
    for title, w in (("storage controller", storage), ("its transfers", dma), ("pins", pads), ("levels", pins), ("clocks", clocks)):
        rows(title, w)


def storage(m, folder=None):
    """What the system has noted about the built-in storage: printed, and kept as a file"""
    raw = storage_notes.fetch(m.peek)
    if not raw:
        print("storage: nothing left of its notes")
        return
    print(storage_notes.text(raw))
    sums = storage_notes.sums(raw)
    to = HOME.parent / "player" / f"{'sums' if sums else 'storage'}-{time.strftime('%Y%m%d-%H%M%S')}.bin"
    to.parent.mkdir(parents=True, exist_ok=True)
    before = sorted(to.parent.glob("sums-*.bin"))[-1:] if sums else []
    to.write_bytes(raw)
    print(f"kept in {to}")
    names = storage_notes.folder(folder) if sums and folder else {}
    for other, title in [(storage_notes.sums(p.read_bytes())[0], p.name) for p in before] + [(list(names), folder)] * bool(names):
        print(storage_notes.compare(sums[0], other, names, f"Compared with {title}"))


def leave(m, steps, what):
    if len(steps) > STEPS:
        raise Problem("Too many steps.")
    m.write(TRIAL + 12, struct.pack(f"<{STEPS}H", *steps, *[0] * (STEPS - len(steps))))
    m.write(TRIAL, struct.pack("<II4B", MAGIC, ~MAGIC & 0xFFFFFFFF, 0, 0, what, 0))


def build():
    """The system as built here: [(address, bytes)]. A restart of it leads to USB recovery."""
    system = bytearray((ROOT / "os/a02os.bin").read_bytes())
    system[0x10000:0x10004] = flash.STAY
    return [(0x10A000, (ROOT / "os/more.bin").read_bytes()), (0x112000, (ROOT / "os/side.bin").read_bytes()), (0x120000, bytes(system))]


def attempt(steps, own, folder=None):
    """One run. Returns (went through, buttons pressed, seconds until it was back)."""
    steps, what, secs = trial(steps)
    flash.connect()
    m, t = Memory(kit()), time.time()
    try:
        m.write(RECORD, bytes(4))
        m.write(LAST, bytes(4))
        if own:
            for addr, data in build():
                m.write(addr, data)
            leave(m, steps, what)
            m.jump(0x120001)
        else:
            leave(m, steps, what)
            m.arm()
            flash.end_loader(m, False)
    finally:
        m.close()
    if not flash.gone(15):
        raise Problem("The player did not start.")
    if not back_to_recovery(secs + (900 if what & WORDS["sums"] else 60)):
        print("The player started its original system: the installed one failed three times.")
        return False, 0, time.time() - t
    t = time.time() - t
    m = Memory(kit())
    try:
        magic, _, info = m.words(TRIAL, 3)
        m.write(TRIAL, bytes(4))
        at, end = info >> 8 & 255, info >> 24
        print(f"{'went through' if end == 1 else 'ENDED BY A RESTART' if end == 2 or magic == MAGIC else 'no trace of the list'}"
              f" after {at} of {len(steps)} steps, {t:.0f} s")
        state(m)
        report(m)
        if what & ~WORDS["soak"]:
            storage(m, folder)
    finally:
        m.close()
    return end == 1, at, t


def tape(m):
    """What the motion sensor has felt: [(ms, x, y, z)], 1 = 1 g, and the steps that were counted meanwhile."""
    memory = m.peek(SOUNDS, 0x8000)
    at = memory.find(TAPE)
    n, first, steps, more = struct.unpack_from("<4I", memory, at + 16) if at >= 0 else (0,) * 4
    if not 1 < n < 10000:
        raise Problem("The player has recorded nothing.")
    looks = m.peek(SOUNDS + at + 32, 8 * min(n, first)) + m.peek(more, 8 * max(0, n - first))
    out, ms, before = [], 0, None
    for x, y, z, t in struct.iter_unpack("<3hH", looks):  # its clock has 16 bits here
        ms += 0 if before is None else (t - before) & 0xFFFF
        before = t
        out.append((ms, x / 4096, y / 4096, z / 4096))
    return out, steps >> 8


def way_to_tape():
    """The buttons that lead to it. The last one is on no player, only on headphones."""
    sys.path.insert(0, str(ROOT / "sim"))
    from rows import ENTRY
    return MORE + ["next"] * ENTRY["steps"] + ["play", "fwd", "135"]


def motion(path):
    steps, soak, _ = trial(way_to_tape())
    flash.connect()
    m = Memory(kit())
    try:
        leave(m, steps, soak)
        m.arm()
        flash.end_loader(m, False)
    finally:
        m.close()
    print("When the player says \"Walk with me\", pull the cable out and put the player where you usually carry it.\n"
          "Walk for two minutes, and count your steps. Then plug it in again.")
    if not flash.gone(15):
        raise Problem("The player did not start.")
    if not back_to_recovery(1800):
        raise Problem("The player started its original system: the installed one failed three times.")
    m = Memory(kit())
    try:
        looks, counted = tape(m)
    finally:
        m.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("ms,x,y,z\n" + "".join(f"{t},{x:.4f},{y:.4f},{z:.4f}\n" for t, x, y, z in looks))
    print(f"{len(looks)} times in {looks[-1][0] / 1000:.0f} s, and the player has counted {counted} steps in them: {path}")


def press(m, keys):
    for k in keys:
        if k in m.KEYS:
            m.key(k)
            time.sleep(0.1)
        else:
            time.sleep(float(k))


def main(a):
    c, a = (a[0], a[1:]) if a else ("", [])
    if c == "recover" and a in ([], ["--now"]):
        flash.connect(at_once=bool(a))
        return 0
    if c == "drives" and a in ([], ["off"]):
        usb.show(not a)
        return 0
    if c == "key" and a and all(k in Running.KEYS or k.replace(".", "", 1).isdigit() for k in a):
        m = running()
        try:
            press(m, a)
        finally:
            m.close()
        return 0
    if c in ("try", "run") and a:
        folder = a.pop() if a[-2:-1] == ["--with"] else None
        if folder and not (a.pop() and Path(folder).is_dir()):
            raise Problem(f"There is no folder {folder}")
        return not attempt(a, c == "run", folder)[0]
    if c == "motion":
        motion(Path(a[0]) if a else HOME.parent / "player" / f"motion-{time.strftime('%Y%m%d-%H%M%S')}.csv")
        return 0
    if c == "load" and len(a) < 2:
        m = running()
        try:
            load(m, float(a[0]) if a else 10)
        finally:
            m.close()
        return 0
    if c == "hung":
        found = [Path(a[0])] if a else sorted((HOME.parent / "player").glob("hung-*.bin"))
        print("There is none.") if not found else hung(found[-1])
        return 0
    if c == "storage" and a:
        print(storage_notes.text(Path(a[0]).read_bytes()))
        return 0
    if c not in ("report", "state", "storage", "peek", "poke", "original"):
        print(__doc__)
        return 2
    m = running() if plugged() == RUNNING and c in ("report", "state", "peek") else None
    if not m:
        flash.connect()
        m = Memory(kit())
    try:
        if c == "peek":
            addr, n = int(a[0], 0), int(a[1], 0) if len(a) > 1 else 1
            for i, w in enumerate(m.words(addr, n)):
                print(f"{addr + 4 * i:08x}: {w:08x}")
        elif c == "poke":
            m.write(int(a[0], 0), struct.pack("<I", int(a[1], 0)))
        elif c == "original":
            m.write(NOTE, struct.pack("<II", 0x57C0B007, ~0x57C0B007 & 0xFFFFFFFF))
            m.arm()
            m.restart()
        else:
            {"report": report, "state": state, "storage": storage}[c](m)
    finally:
        m.close()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        sys.exit(flash.reason(e))
