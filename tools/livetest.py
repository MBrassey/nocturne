#!/usr/bin/env python3
"""The running system on a real player, tested through its own USB (os/src/usbdev.c). For developers, on a computer with Linux.

  livetest.py [music]        starts the system built here, from the player's memory, tests it and leaves the player in USB recovery
  livetest.py there [music]  tests the Nocturne that is running already, and leaves it running
music: also while the last song plays. It is turned down to nothing before, and up again afterwards.

Nothing is installed. If the player does not appear, or is lost on the way, it goes to USB recovery by itself after LIMIT seconds."""
import ctypes
import random
import subprocess
import sys
import time

import flash
import player
from usb import RECOVERY, RUNNING, NoReply, Problem, Refused, Running, plugged, version, wait_for

LIMIT = 240
N = 100  # how often things are done
DEVICE = bytes.fromhex("1201 0002 ff0000 40 d610 0111")  # then the version
CONFIG = bytes.fromhex("0902 1200 0101 00c0fa 0904 0000 00ff 0000 00")
NAME = "Nocturne".encode("utf-16le")
results = []


def check(what, ok, more=""):
    results.append(bool(ok))
    print(f"{'ok   ' if ok else 'BAD  '} {what}" + (f": {more}" if more != "" else ""), flush=True)
    return ok


def refused(ask, *a):
    try:
        ask(*a)
        return False
    except Refused:
        return True


def symbol(name):
    """Where something is in the memory of the system built here. A file may have something of its own with the same name: that does not count"""
    lines = subprocess.run(["arm-none-eabi-nm", player.ROOT / "os/a02os.elf"], capture_output=True, text=True, check=True).stdout.splitlines()
    found = [x.split() for x in lines if x.endswith(f" {name}")]
    (at, *_), = [x for x in found if x[1].isupper()] or found
    return int(at, 16)


class Player(Running):
    timeout = 2000

    def state(self):
        s = player.fields(self)
        if s["magic"] != 0x4E4F4354:
            raise Problem(f"its state cannot be right: {s}")
        return s

    def record(self):
        """the longest time between two looks at the sound in ms, and how often it was not ready (struct record in crash.h)"""
        v = self.words(player.RECORD, 32)
        return v[5] / 96000, v[12]


def found(secs):
    """Waits for the running player, and opens it"""
    t = time.time()
    if not wait_for(secs, RUNNING):
        raise Problem("the running player does not appear")
    t = time.time() - t
    for _ in range(20):  # the permission arrives a little later
        u = Player()
        if u.open(RUNNING):
            return u, t
        time.sleep(0.2)
    raise Problem("it cannot be opened")


def settled(u):
    """Waits until it has reached Home: before that it has no state."""
    for _ in range(100):
        if u.words(u.STATE, 2)[0] == 0x4E4F4354:
            return
        time.sleep(0.1)
    raise Problem("it does not reach Home")


def start():
    """The system built here, from memory. The list of buttons only waits: at its end the player goes to USB recovery by itself."""
    flash.connect()
    m = player.Memory(player.kit())
    try:
        m.write(player.RECORD, bytes(4))
        m.write(player.LAST, bytes(4))
        for addr, data in player.build():
            m.write(addr, data)
        player.leave(m, [4000 << 4] * (LIMIT // 80) + [0], 0)
        m.jump(0x120001)
    finally:
        m.close()
    if not flash.gone(15):
        raise Problem("the system does not start")


def speed(u):
    return {1: 1.5, 2: 12, 3: 480}.get(u.l.libusb_get_device_speed(u.l.libusb_get_device(u.h)))


def described(u):
    get = lambda what, size, index=0: u.control(0x80, 6, what, index, size)
    d = get(0x100, 64)
    check("its description", len(d) == 18 and d[:12] == DEVICE, f"{d.hex(' ')}, version {version()}")
    check("  in pieces, as the systems ask", get(0x100, 8) == d[:8] and get(0x200, 9) == CONFIG[:9] and get(0x200, 255) == CONFIG)
    check("  its name", get(0x300, 255) == bytes((4, 3, 9, 4)) and get(0x301, 255, 0x409) == bytes((18, 3)) + NAME)
    check("  what it has not is refused", all(refused(get, w, 64) for w in (0x302, 0x3EE, 0x600, 0x700, 0xF00, 0x2100, 0x201)))
    check("  its state for the computer", u.control(0x80, 0, size=2) == b"\1\0" and u.control(0x80, 8, size=1) == b"\1")


def memory(u, own):
    """Returns whether the system built here is the one that runs."""
    parts, same = [(0x120000, (player.ROOT / "os/a02os.bin").read_bytes()[:0xA000]), (0x300000, (player.ROOT / "os/more.bin").read_bytes()),
                   (0x200000, (player.ROOT / "os/side.bin").read_bytes())], []
    for at, right in parts:
        t = time.time()
        got = u.peek(at, len(right))
        t = time.time() - t
        same.append(sum(a == b for a, b in zip(got, right)) / len(right))
        print(f"      memory at {at:#x}: {same[-1]:.1%} as in the file (the rest are variables), {len(right) / t / 1000:.0f} KB/s")
    if own:
        check("memory is as in the files", min(same) > 0.97)
    rng, wrong = random.Random(1), 0
    at, right = 0x120000, u.peek(0x120000, 0x8000)
    for _ in range(3 * N):
        a, n = rng.randrange(0x7000), rng.randrange(513)
        wrong += n and u.control(0xC0, 0x52, at + a & 0xFFFF, at + a >> 16, n) != right[a:a + n]
    check(f"  {3 * N} pieces of any length", not wrong, wrong or "")
    look = lambda a, n: u.control(0xC0, 0x52, a & 0xFFFF, a >> 16, n)
    ends = [(a, 4) for a in (0, 0xFFFFC, 0x138000, 0x157FFC, 0x160000, 0x208000, 0x308000, 0xC0020000, 0xC0140100, 0xE000ED08, 0xFFFFFFFC)]
    check("  nothing but memory", all(refused(look, a, n) for a, n in ends + [(0x137FFE, 4), (0x15FFFF, 2), (0x207FFF, 2), (0x307F00, 512), (0x120000, 513)]))
    return min(same) > 0.97


def pace(u, what, secs=2.0):
    gap, late = u.record()
    times, end = [], time.time() + secs
    while time.time() < end:
        t = time.perf_counter()
        u.control(0xC0, 0x52, 0x2000, 0x10, 64)
        times.append(time.perf_counter() - t)
    times.sort()
    gap2, late2 = u.record()
    check(f"{what}: {len(times) / secs:.0f} requests a second", late2 == late,
          f"one takes {times[len(times) // 2] * 1e6:.0f} us, at most {times[-1] * 1e3:.1f} ms; longest time between two looks at the sound {gap:.1f} ms before, "
          f"{gap2:.1f} after; sound gaps {late2 - late}")


def resets(u, n):
    lost, t0, slow = 0, time.time(), 0
    for i in range(n):
        t = time.time()
        if u.l.libusb_reset_device(u.h):
            u.close()
            lost += 1
            u, _ = found(10)
        u.state()
        slow = max(slow, time.time() - t)
    check(f"{n} bus resets", not lost, f"{(time.time() - t0) / n * 1000:.0f} ms each, at most {slow * 1000:.0f}" + (f"; {lost} times it came back as a new one" if lost else ""))
    return u


def broken_off(u, n):
    buf, cut = ctypes.create_string_buffer(512), 0
    for i in range(n):
        cut += u.l.libusb_control_transfer(u.h, 0xC0, 0x52, 0, 0x12, buf, 512, 1) == -7
        u.state()
    check(f"{n} long answers with 1 ms of time", True, f"{cut} were broken off, and it goes on")


def nonsense(u):
    # the last three bits make it longer than Linux allows: it never gets as far as the player
    wrong = [b for b in range(61) if b != 32 and not refused(lambda: raw(u, 0x0000_5452_4F4E_4740 ^ 1 << b))]
    check("the request for USB recovery with one wrong bit", not wrong, wrong or "")
    rng, taken = random.Random(2), []
    for _ in range(4 * N):
        what = rng.choice((0x40, 0xC0, 0x41, 0xC1, 0x42, 0xC2, 0x43, 0xC3, 0xA1, 0x21)), rng.randrange(256), rng.randrange(65536), rng.randrange(65536), rng.choice((0, 0, 1, 64, 512))
        if what[0] & 0x7F == 0x21:  # to an interface, by the class's rules: Linux wants one that is there
            what = *what[:3], what[3] & 0xFF00, what[4]
        if what[:2] not in ((0xC0, 0x52), (0x40, 0x4B)) and not refused(u.control, *what):
            taken.append(what)
    check(f"{4 * N} requests that nobody knows", not taken, taken or "")
    lost = []  # their data may be on the way already when the refusal comes
    for _ in range(4 * N):
        what = rng.choice((0x40, 0x41, 0x42, 0x43)), rng.randrange(0x60, 256), rng.randrange(65536), rng.randrange(65536), rng.choice((1, 8, 64, 65, 128, 512, 512, 4096))
        if not refused(u.control, *what):
            lost.append(what)
    check(f"{4 * N} more of them, with up to 4096 bytes for the player", not lost, lost or "")
    s = u.state()
    check("  nothing has come of them", not s["wish"], f"screen {s['screen']}, {s['keys']} buttons")


def raw(u, w):
    return u.control(w & 255, w >> 8 & 255, w >> 16 & 0xFFFF, w >> 32 & 0xFFFF, w >> 48)


def home(u):
    """To Home. In the dark the first button only lights the screen, and at Home Back does nothing else, unless a song plays."""
    for _ in range(9):
        u.key("back")
        time.sleep(0.5)
        if not u.state()["screen"]:
            return
    raise Problem("it does not go back to Home")


def buttons(u):
    home(u)
    a = u.state()
    for k in ("next", "prev", "prev", "next"):
        u.key(k)
        time.sleep(0.4)
    b = u.state()
    at = [y for _, y in player.trail(u, b["keys"])[-4:]] + [b["sel"]]
    check("four buttons", b["keys"] - a["keys"] == 4 and b["last_key"] == 1 and at[0] == at[2] == at[4] == a["sel"] and len({*at}) == 3,
          f"{b['keys'] - a['keys']} seen, places {at}")
    check("  not one that does not exist", all(refused(u.control, 0x40, 0x4B, k) for k in (0, len(u.KEYS) + 1, len(u.KEYS) + 2, 255, 0x4000)))


def turn(u, at, to):
    """The volume to this, by its buttons. True if it is there"""
    for _ in range(99):
        now = u.peek(at, 1)[0]
        if now == to:
            break
        u.key("volup" if now < to else "voldn")
        time.sleep(0.15)
    return now == to


def with_music(u):
    at = symbol("set")  # struct settings: the volume comes first
    was = u.peek(at, 1)[0]
    try:
        if not check("the volume goes down to nothing", was <= 30 and turn(u, at, 0), f"from {was}"):
            return
        home(u)
        while u.state()["sel"] != 2:  # the last song
            u.key("next")
            time.sleep(0.4)
        u.key("play")
        time.sleep(6)
        s = u.state()
        if check("a song plays", s["playing"], "" if s["playing"] else "no: the last song is not there"):
            pace(u, "while it plays", 5)
            t = u.state()["secs"]
            check("  and it has gone on", t >= s["secs"] + 4, f"{s['secs']} -> {t} s")
            u.key("play")
            time.sleep(0.5)
    finally:
        try:
            check("the volume is as before", turn(u, at, was), was)
        except Problem:
            check("the volume is as before", False, f"no: it was {was}. Set it on the player")


def said_no(u):
    u.recover()
    time.sleep(1.5)
    check("it is asked to go to USB recovery", u.state()["wish"] == u.ASKED)
    u.key("back")
    time.sleep(1)
    s = u.state()
    check("  Back says no, and it goes on", s["wish"] == u.SAID_NO and plugged() == RUNNING, f"screen {s['screen']}")


def tests(u, own, music):
    print(f"      {speed(u)} Mbit/s")
    described(u)
    settled(u)
    player.state(u)
    if not memory(u, own) and music:
        print("      This is not the system that is built here, so it is not tested with music.")
        music = False
    pace(u, "at rest")
    u = resets(u, N)
    broken_off(u, N)
    nonsense(u)
    buttons(u)
    if music:
        with_music(u)
    said_no(u)
    pace(u, "at the end")
    return u


def main(a):
    there, music = "there" in a, "music" in a
    if set(a) - {"there", "music"}:
        print(__doc__)
        return 2
    if not there:
        start()
    u = None
    try:
        u, t = found(60)
        check("the player appears", True, f"{t:.1f} s after its start" if not there else "")
        u = tests(u, not there, music)
    except (Problem, NoReply) as e:
        check("the tests", False, str(e))
    if u:
        u.close()
    if there:
        return not all(results)
    t = time.time()
    try:
        if plugged() == RUNNING:
            flash.take_over(True)
            check("at once to USB recovery", wait_for(20, RECOVERY), f"after {time.time() - t:.1f} s")
    except Problem as e:
        check("at once to USB recovery", False, str(e))
    if not player.back_to_recovery(LIMIT + 60):
        print("The player has started its original system.")
        return 1
    m = player.Memory(player.kit())
    try:
        m.write(player.TRIAL, bytes(4))
        player.state(m)
        player.report(m)
    finally:
        m.close()
    print(f"{sum(results)} of {len(results)} went well")
    return not all(results)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Problem, KeyboardInterrupt, OSError) as e:
        sys.exit(flash.reason(e))
