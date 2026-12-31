#!/usr/bin/env python3
"""The Clock: the time, the alarm (which switches the player on), stopwatch, timer and calendar, on a model of the clock's registers
that is at least as strict as the chip (os/host/rtc.h). clock_test.py [part of a check's name]
OWN=1: everything without a card, from the built-in storage"""
import ctypes, datetime, math, os, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from memo_test import Memo
from rows import AT_RECORDER, ENTRY, RECORDER, ROW

HERE = Path(__file__).resolve().parent
SIM = HERE / "sim"
T = tempfile.TemporaryDirectory()
D = Path(T.name)
only = sys.argv[1] if len(sys.argv) > 1 else ""
WITHOUT = os.environ.pop("OWN", "")
pool = ThreadPoolExecutor(int(os.environ.get("JOBS", 4)))
results = []


def wav(secs):
    n = int(22050 * secs) * 2
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + b"\1\2" * (n // 2)


def card(kind):
    img = D / f"{kind}.img"
    with open(img, "wb") as f:
        f.truncate(40 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", img], check=True, stdout=subprocess.DEVNULL)
    (D / "a.wav").write_bytes(wav(300))
    (D / "b.wav").write_bytes(wav(1))
    (D / "c").write_text("Once upon a time\n")
    noise = {"flac": ["-i", "anoisesrc=seed=1:d=60:a=0.004:r=96000:c=white", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"],  # what decodes slowest
             "m4a": ["-i", "anoisesrc=seed=1:d=60:a=0.4:r=48000", "-c:a", "aac", "-aac_pns", "0", "-aac_ms", "0", "-aac_tns", "0", "-b:a", "320k"]}
    if kind != "wav":
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", *noise[kind], "-ac", "2", D / f"a.{kind}"], check=True)
    files = (D / f"a.{kind}", f"/Music/A/one.{kind}"), (D / "b.wav", "/Music/A/two.wav"), (D / "c", "/Books/a.txt")
    subprocess.run([SIM, img, "put", *(x for f in files for x in f)], check=True, stdout=subprocess.DEVNULL, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    own = D / f"{kind}.own"  # the built-in storage has sectors of 1024 bytes
    with open(own, "wb") as f:
        f.truncate(160 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", "1024", "-s", "2", own], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["mmd", "-i", own, "::/Music", "::/Music/A", "::/Books"], check=True)
    for src, dst in files:
        subprocess.run(["mcopy", "-i", own, src, "::" + dst], check=True)


def run(name, steps, ends, look, env):
    """ends: how the last line of the output begins; look: is called with the storage (the card, if there are both), and says what is
    wrong with it. STORE: the card, the player's own, both, or none. CLK: what is in the Clock's file beforehand"""
    store, kind, junk = env.pop("STORE", "own" if WITHOUT else "card"), env.pop("SONG", "wav"), env.pop("CLK", None)
    with tempfile.TemporaryDirectory(dir=D) as d:
        img = {"card": f"{d}/card.img", "own": f"{d}/own.img"}
        there = [s for s in img if store in (s, "both")]
        for s in there:
            subprocess.run(["cp", "--reflink=auto", D / f"{kind}.{'img' if s == 'card' else s}", img[s]], check=True)
            if junk is not None:
                subprocess.run(["mcopy", "-i", img[s], "-", "::/A02OS.CLK"], input=junk, check=True)
        if "own" in there:
            env = {"BUILTIN": img["own"], "BUILTIN_WRITE": "0", **env}
        p = subprocess.run(["nice", SIM, img["card"] if "card" in there else "none", "wait:3500," + steps], capture_output=True, text=True,
                           env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "KEPT": f"{d}/kept", "REDRAW": "1", **env, **({"WLOG": f"{d}/log"} if "WLOG" in env else {})})
        out = "".join(x for x in (p.stdout + p.stderr).splitlines(True) if "makecontext" not in x).strip()  # that is how pcdisk.c works
        wrong = "" if out.split("\n")[-1].startswith(ends) and not any(w in out for w in ("FAILED", "Sanitizer", "runtime error")) else out[-600:]
        return name, wrong or (look(img[there[0]]) if look else "")


def check(name, steps, clock="", ends="done:", look=None, **env):
    if only in name and not (WITHOUT and "cardout" in steps):
        results.append(pool.submit(run, name, steps.strip(","), ends, look, {**env, **({"CLOCK": clock} if clock else {})}))


def fine(name, wrong=""):
    if only in name:
        results.append(pool.submit(lambda: (name, wrong)))


# ---------- where things are ----------

OPEN = "play,wait:500,expect:screen=11," + "next,wait:120," * ENTRY["clock"] + "play,wait:700,expect:screen=12,"  # with More highlighted on Home,
AGAIN = "play,wait:500,expect:screen=11,play,wait:700,expect:screen=12,"                           # where it is found once it has been used
CLOCK = "down,wait:120,down,wait:120," + OPEN
ALARM, WATCH, TIMER, DATES = (CLOCK + "next,wait:150," * i for i in range(1, 5))
UP, DOWN, NEXT, PREV, PLAY, BACK = (k + ",wait:120," for k in ("m", "down", "next", "prev", "play", "back"))
HOME = BACK * 4 + "expect:screen=0,"
SONG = "play,wait:300,play,wait:300,play,wait:900,expect:screen=100,"
HOLD_BACK = "ladder:560,wait:1300,ladder:837,wait:200,"   # off
HOLD_PLAY = "playflag:1300,wait:1500,"
SLEEP = NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["sleep"] + "play,wait:300,expect:text=Off in 15 min$,back,wait:300,back,wait:300,"
OVER = "wait:3500,expect:rings=0,"
OFF = "power,wait:300,play,wait:9000,"                    # the last wait never ends: the player is off
WAKES = "wait:700,expect:rings=1,"
# CLOCK_BITS: os/src/alarm.h
KNOWN, EVERY, WEEKDAYS, WEEKEND, BELLS, SIGNAL, LAST_SONG, LOUD, SOFT = 2, 4, 8, 12, 16, 32, 48, 64, 128


# ---------- every day of this century ----------

def moon_phases():
    """when the moon is new, half, full and half again, from 2000 to 2099, in days since the beginning of 2000 (Meeus, Astronomical
    Algorithms, chapter 49, without the smallest terms: good to some minutes)"""
    s, c = (lambda x: math.sin(math.radians(x))), (lambda x: math.cos(math.radians(x)))
    for n in range(-4, 4960):
        k, q = n / 4, n % 4
        t = k / 1236.85
        e = 1 - 0.002516 * t - 0.0000074 * t * t
        sun = 2.5534 + 29.10535670 * k - 0.0000014 * t * t
        own = 201.5643 + 385.81693528 * k + 0.0107582 * t * t
        node = 160.7108 + 390.67050284 * k - 0.0016118 * t * t
        if q in (0, 2):
            x = [(-.40720, own), (.17241 * e, sun), (.01608, 2 * own), (.01039, 2 * node), (.00739 * e, own - sun), (-.00514 * e, own + sun),
                 (.00208 * e * e, 2 * sun), (-.00111, own - 2 * node), (-.00057, own + 2 * node), (.00056 * e, 2 * own + sun)]
            w = 0
        else:
            x = [(-.62801, own), (.17172 * e, sun), (-.01183 * e, own + sun), (.00862, 2 * own), (.00804, 2 * node), (.00454 * e, own - sun),
                 (.00204 * e * e, 2 * sun), (-.00180, own - 2 * node), (-.00070, own + 2 * node), (-.00040, 3 * own)]
            w = (.00306 - .00038 * e * c(sun) + .00026 * c(own)) * (1 if q == 1 else -1)
        jd = 2451550.09766 + 29.530588861 * k + 0.00015437 * t * t + sum(a * s(b) for a, b in x) + w
        yield jd - 2451544.5, q


def days():
    exe = D / "dates"
    src = HERE.parent / "os/src"
    subprocess.run(["gcc", "-DSIM", "-O1", "-Wall", "-Wno-unused", "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", f"-I{src}", f"-I{src}/../lib/fatfs", f"-I{src}/../lib/minimp3",
                    HERE / "dates.c", src / "alarm.c", "-o", exe], check=True)
    rows = [l.split() for l in subprocess.check_output([exe], text=True).splitlines()]
    first = datetime.date(2000, 1, 1)
    fine("each date and weekday from 2000 to 2099",
         next((f"{r} {d}" for r, d in ((r, first + datetime.timedelta(i)) for i, r in enumerate(rows)) if r[0] != str(d) or int(r[1]) - int(rows[0][1]) != (d - first).days or int(r[1]) % 7 != d.weekday()), "")
         or ("" if rows[-1][0] == "2099-12-31" else rows[-1][0]))
    # the reference itself, against what the almanacs say
    for when, phase in (("2000-01-06 18:14", 0), ("2000-01-21 04:40", 2), ("2024-04-08 18:21", 0), ("2026-08-12 17:37", 0), ("2026-08-28 04:18", 2), ("2027-08-02 10:05", 0)):
        t = (datetime.datetime.fromisoformat(when) - datetime.datetime(2000, 1, 1)).total_seconds() / 86400
        near = min(moon_phases(), key=lambda p: abs(p[0] - t))
        assert near[1] == phase and abs(near[0] - t) < .01, (when, near, t)
    worst, marks, wrong = 0, {}, []
    for t, q in moon_phases():
        if 0 <= t < len(rows):
            a, b = (int(x) for x in rows[int(t)][2:])
            at = a + (b - a) % 65536 * (t % 1)
            off = (at - q * 16384 + 32768) % 65536 - 32768
            worst = max(worst, abs(off) / 65536 * 29.53)
            marks[int(t)] = q
    for i, (_, _, a, b) in enumerate(rows):  # the days that the calendar marks
        a, b = int(a), int(b)
        q = 0 if b < a else 2 if a < 32768 <= b else None
        if q is not None and not any(marks.get(i + k) == q for k in (-1, 0, 1)):
            wrong.append(rows[i])
    fine(f"the moon from 2000 to 2099: at most {worst * 24:.1f} hours off", "" if worst < .5 and not wrong else f"{worst} {wrong[:3]}")


# ---------- setting ----------

MODEL = r'''#include <string.h>
#include "rtc.h"
void begin(int four) { memset(&rtc, 0, sizeof rtc); rtc_long = four; rtc_restore("0 0 20016 70000 6 0 1 2 3 4", 1); }
void poke(unsigned at, unsigned v, unsigned us) { rtc_write((at - 0xc0030000u) / 4, v, us); }
unsigned peek(unsigned at, unsigned us) { return *rtc_look((at - 0xc0030000u) / 4, us); }
unsigned held(int i) { return rtc.held[i] & (i ? ~0u : ~0x80u); } /* that is the clock's own sign for a leap year */
int misused(void) { return rtc.wrong != 0; }
'''


def installer():
    """tools/clock.py, on the same model of the clock. Time passes only while the program waits, and `slow` seconds with each access"""
    sys.path.insert(0, str(HERE.parent / "tools"))
    import clock
    (D / "model.c").write_text(MODEL)
    subprocess.run(["gcc", "-shared", "-fPIC", "-w", f"-I{HERE.parent}/os/host", D / "model.c", "-o", D / "model.so"], check=True)
    model = ctypes.CDLL(str(D / "model.so"))
    model.peek.restype = model.held.restype = ctypes.c_uint

    class Time:
        """this computer's"""
        localtime = staticmethod(time.localtime)
        def __init__(self, at): self.at, self.passed = datetime.datetime.fromisoformat(at).timestamp(), 0.0
        def time(self): return self.at + self.passed
        def sleep(self, s): self.passed += s

    class Memory:
        slow = 0
        def us(self):
            clock.time.passed += self.slow
            return int(clock.time.passed * 1e6) + 2
        def poke(self, at, v): model.poke(ctypes.c_uint(at), ctypes.c_uint(v), self.us())
        def peek(self, at, n): return struct.pack("<I", model.peek(ctypes.c_uint(at), self.us()))[:n]

    m, wrong = Memory(), []
    for four in 0, 1:
        for m.slow in 0, .015:
            for when in "2026-12-31 23:59:57.99", "2028-02-28 23:59:58.2", "2027-03-28 02:30:00", "2026-07-09 05:06:07.5", "2099-12-31 23:59:00":
                clock.time = Time(when)
                model.begin(four)
                done, date, at = clock.set_clock(m), *(struct.unpack("<I", m.peek(a, 4))[0] for a in (clock.DATE, clock.TIME))
                now = datetime.datetime.fromtimestamp(clock.time.time())
                right = (date >> 16) - 2000 * four == now.year % 100 and date & 0xffff == now.month << 8 | now.day and at == now.hour << 16 | now.minute << 8 | now.second
                kept = [model.held(i) for i in (0, 2, 5, 6, 7, 12, 13, 14, 15)] == [0x20016, 0x70000, 6, 0, 0, 1, 2, 3, 4]
                if not (done and right and kept) or model.misused() or clock.time.passed > 4:
                    wrong.append(f"{when} {four} {m.slow}: {done} {right} {kept} {date:x} {at:x} {clock.time.passed}")
    m.slow = 0
    clock.time = Time("2003-01-01")
    if clock.set_clock(m):
        wrong.append("a computer whose own clock is wrong")
    clock.time, clock.PAUSE = Time("2027-01-01"), 0
    if clock.set_clock(m):
        wrong.append("the model lets writes without a pause pass")
    fine("the installer sets it", "\n".join(wrong))


def setting():
    asks = CLOCK + "expect:text=What time is it?,"
    check("never set: it says so, and helps", asks + PLAY + "expect:text=Set the time$," + UP + NEXT + DOWN + NEXT + "expect:text=24 hours$," + PLAY + "expect:text=Set the date$," + UP * 4 + NEXT + UP + NEXT + UP + PLAY +
          "expect:clock=13:59:0,expect:date=2028-02-05,wait:3000,expect:clock=13:59:0,expect:text=Sat 5 February$," + HOME + "expect:text=13:59$")
    check("it goes on while the player is off", asks + PLAY + PLAY + PLAY + HOME + "expect:text=12:00$," + OFF + "off:86400,wait:4000,expect:text=12:00$,expect:date=2027-01-02")
    check("Back changes nothing", CLOCK + PLAY + UP + BACK + "expect:clock=19:05,expect:date=2026-12-29,expect:text=19:05$," + PLAY + UP + PLAY + UP + BACK + "expect:date=2026-12-29,expect:clock=19:05", "2026-12-29 19:05:10")
    check("only the day: the seconds go on", CLOCK + PLAY + PLAY + UP + "wait:4000," + PLAY + "expect:date=2026-12-30,expect:clock=19:05:1", "2026-12-29 19:05:05")
    check("only the hour: so does the minute", CLOCK + PLAY + UP + "wait:20000," + PLAY + "wait:10000," + PLAY + "expect:clock=20:06", "2026-12-29 19:05:35")
    check("a new minute begins with Play", CLOCK + PLAY + NEXT + UP + "wait:20000," + PLAY + "wait:10000," + PLAY + "expect:clock=19:06:1", "2026-12-29 19:05:35")
    check("midnight passes meanwhile", CLOCK + PLAY + PLAY + "wait:20000," + PLAY + "wait:1500,expect:clock=00:00:0,expect:date=2027-01-01", "2026-12-31 23:59:40")
    check("the day fits the month", CLOCK + PLAY + PLAY + NEXT + DOWN + "expect:text=November$,expect:text=30$," + PLAY + "expect:date=2027-11-30", "2027-12-31 10:00:00")
    check("29 February", CLOCK + PLAY + PLAY + NEXT + DOWN + "expect:text=29$," + NEXT + UP + "expect:text=28$," + PLAY + "expect:date=2029-02-28", "2028-03-31 10:00:00")
    check("the last day of the century", CLOCK + "wait:10000,expect:date=2000-01-01", "2099-12-31 23:59:55")
    for k, wire in ("M", 290), ("VOL", 400):
        check(k + " held changes the face once, however long", CLOCK + "".join(f"expect:text=19:05$,ladder:{wire},wait:{ms},ladder:837,wait:300,forget,wait:1500,expect:notext=19:05$,m,wait:300," for ms in (200, 640, 730, 820, 2300)),
              "2026-12-29 19:05:02")
    check("am and pm, kept while it is off", CLOCK + PLAY + NEXT * 2 + UP + PLAY + "expect:text=7:05$,expect:text=pm$," + BACK + HOME + "expect:text=7:05$," + OFF + "off:20,wait:4000,expect:text=7:0", "2026-12-29 19:05:10")
    check("so it is without a card", CLOCK + PLAY + NEXT * 2 + UP + PLAY + BACK + UP + HOME + OFF + "off:20,wait:4000,expect:text=7:0," + CLOCK + "expect:notext=pm$", "2026-12-29 19:05:10", STORE="none")
    check("noon and midnight with am and pm", CLOCK + PLAY + NEXT * 2 + UP + BACK + "expect:text=12:30$,expect:text=am$,clock:2026-12-29 12:30:00,wait:300,expect:text=12:30$,expect:text=pm$", "2026-12-29 00:30:10")
    check("no clock goes forward in spring", "wait:3000,expect:clock=02:00:0,expect:date=2027-03-28", "2027-03-28 01:59:57")
    check("a new year at midnight", CLOCK + "wait:4000,expect:text=Fri 1 January$,expect:date=2027-01-01", "2026-12-31 23:59:55")
    check("a year of four digits", CLOCK + "expect:text=Tue 29 December$," + PLAY + PLAY + UP + PLAY + "expect:date=2026-12-30," + HOME + "expect:text=19:05$", "2026-12-29 19:05:10", YEAR4="1")
    check("a clock whose battery was empty", "expect:text=Nocturne$," + CLOCK + "expect:text=What time is it?," + NEXT + "expect:text=Set the clock$," + PLAY + "expect:text=Set the time$", "2000-01-01 00:00:10")
    check("..and in which a day is left that no calendar has", "expect:text=Nocturne$," + CLOCK + "expect:text=What time is it?," + NEXT * 4 + "expect:text=Full moon", RTC="-17280000 0 10 0 0 0 0 0 0 0")


# ---------- the alarm ----------

def alarm():
    seven = "2026-12-29 06:59:55 07:00 "
    rings = "wait:300,expect:rings=0,wait:1600,expect:rings=1,"
    check("set, and it rings the next day", ALARM + "expect:text=Off$,expect:text=7:00$," + UP + PLAY + UP + NEXT + DOWN + "expect:text=8:59$," + PLAY + "expect:text=On$,expect:text=In 13 h 54 min,expect:alarm=08:59:00,expect:armed=1," +
          HOME + OFF + "off:90000," + WAKES + "expect:clock=08:59:0,expect:date=2026-12-30," + HOLD_BACK + OVER + "expect:armed=0", "2026-12-29 19:05:10")
    check("switched on with one press", ALARM + PLAY + "expect:armed=1,expect:alarm=07:00:00,expect:text=On$," + PLAY + "expect:armed=0,expect:text=Off$", "2026-12-29 19:05:10")
    for name, at in (("midnight", "2026-12-31 23:59:55 00:00 "), ("a minute before", "2026-12-31 23:58:55 23:59 "), ("noon", "2027-02-28 11:59:55 12:00 "), ("a leap day", "2028-02-28 23:59:55 00:00 ")):
        check("it rings: " + name, rings + HOLD_BACK + OVER, at + str(KNOWN | EVERY))
    check("once", rings + HOLD_BACK + "expect:text=The alarm is off$," + OVER + "expect:armed=0", seven + str(KNOWN))
    check("every day", rings + HOLD_PLAY + OVER + "expect:armed=1,expect:alarm=07:00:00," + OFF + "off:90000," + WAKES + "expect:clock=07:00:0,expect:date=2026-12-30," + HOLD_PLAY + OVER + "expect:armed=1", seven + str(KNOWN | EVERY))
    for when, bits in (("Mon to Fri", WEEKDAYS), ("Weekend", WEEKEND)):
        steps = ""
        for i in range(7):  # 21 December 2026 is a Monday
            on = (i > 4) == (bits == WEEKEND)
            steps += f"clock:2026-12-{21 + i} 06:59:58 07:00 {KNOWN | bits},wait:3000,expect:rings={int(on)},expect:armed=1," + ((HOLD_BACK + OVER) if on else "wait:3500,expect:rings=0,")
        check(when + ", one day after the other", steps)
    check("a weekend goes by while it is off", OFF + "off:90000,off:90000,off:90000," + WAKES + "expect:clock=07:00:0,expect:date=2026-12-28", f"2026-12-25 23:00:00 07:00 {KNOWN | WEEKDAYS}")
    check("a week goes by while it is off", OFF + "off:90000," * 5 + WAKES + "expect:date=2027-01-02", f"2026-12-28 10:00:00 07:00 {KNOWN | WEEKEND}")
    check("the days until then", ALARM + "expect:text=On Monday$,clock:2026-12-27 06:00:00 07:00 10,wait:300,expect:text=On Monday$,clock:2026-12-28 06:00:00 07:00 10,wait:300,expect:text=In 1 h 0 min$", f"2026-12-25 19:00:00 07:00 {KNOWN | WEEKDAYS}")
    # snooze
    check("any button: later", "".join(f"clock:2026-12-29 06:59:59 07:00 {KNOWN | EVERY},wait:3500,expect:rings=1,{k},wait:200,expect:text=Rings again at$,expect:text=7:09$,{OVER}expect:alarm=07:09:03,expect:armed=1," for k in ("m", "down", "prev", "next", "play", "back", "volup", "voldn")))
    check("later, and later, and off", rings + "wait:1500,m," + OVER + "clock:2026-12-29 07:08:58,wait:3000,expect:rings=1,wait:1500,m," + OVER + "expect:alarm=07:18:06,clock:2026-12-29 07:17:58,wait:3500,expect:rings=1," + HOLD_BACK + OVER + "expect:alarm=07:00:00,expect:armed=1", seven + str(KNOWN | EVERY))
    check("it waits for nine minutes", rings + "wait:1500,m," + OVER + "wait:530000,expect:rings=0,wait:6000,expect:rings=1,expect:clock=07:09", seven + str(KNOWN))
    check("later: over midnight, into a Saturday", "wait:3000,expect:rings=1,wait:1500,m," + OVER + "expect:alarm=00:04:03,clock:2026-12-26 00:03:58,wait:3000,expect:rings=1," + HOLD_BACK + OVER + "expect:alarm=23:55:00,expect:armed=1", f"2026-12-25 23:54:58 23:55 {KNOWN | WEEKDAYS}")
    check("later, and switched off meanwhile", rings + "wait:1500,m," + OVER + OFF + "off:900," + WAKES + "expect:clock=07:09:0," + HOLD_BACK + OVER, seven + str(KNOWN))
    check("a press at the very moment is not an answer", "down,wait:100," * 19 + "until:rings=1," + "down,wait:100," * 4 + "expect:rings=1,expect:notext=Rings again at", "2026-12-29 06:59:52 07:00 2")
    check("Back let go before a second is over: later", rings + "wait:1500,ladder:560,wait:700,ladder:837,wait:200,expect:text=Rings again at$," + OVER + "expect:armed=1", seven + str(KNOWN))
    check("held for three seconds: no power menu", rings + "ladder:560,wait:3000,expect:screen=12,ladder:837,wait:300,expect:notext=Switch off," + OVER + "expect:armed=0", seven + str(KNOWN))
    # nobody
    check("nobody there: three times, then it says so", rings + "wait:185000,expect:rings=0,expect:alarm=07:12:04,wait:532000,expect:rings=0,wait:10000,expect:rings=1,wait:180000,expect:rings=0,wait:540000,expect:rings=1,wait:190000,expect:rings=0,"
          "expect:screen=12,expect:text=Missed at 7:00$,expect:armed=1,expect:alarm=07:00:00,m,wait:100,m,wait:300,expect:notext=Missed", seven + str(KNOWN | EVERY), OFFSECS="0")
    check("nobody there, switched on by it: off again", OFF + "off:90000," + WAKES + "wait:200000,off:900," + WAKES + "expect:clock=07:12,wait:200000,off:900," + WAKES + "expect:clock=07:24,wait:200000,off:90000," + WAKES + "expect:clock=07:00,expect:date=2026-12-31",
          f"2026-12-29 23:00:00 07:00 {KNOWN | EVERY}")
    check("switched on by it, off: it stays on", OFF + "off:90000," + WAKES + HOLD_BACK + OVER + "wait:5000,expect:screen=0,expect:light,expect:text=7:00$", f"2026-12-29 23:00:00 07:00 {KNOWN}")
    check("switched on by it, later: off until then", OFF + "off:90000," + WAKES + "wait:1500,m,wait:9000,off:900," + WAKES + "expect:clock=07:09", f"2026-12-29 23:00:00 07:00 {KNOWN}")
    check("switched on by hand a little later: missed", OFF + "off:27000,wait:4000,expect:screen=12,expect:rings=0,expect:text=Missed at 7:00$,expect:armed=0", f"2026-12-29 23:55:00 07:00 {KNOWN}", NOWAKE="1")
    check("switched on by hand just after: it rings", OFF + "off:25800,wait:4000,expect:rings=1", f"2026-12-29 23:55:00 07:00 {KNOWN}", NOWAKE="1")
    # what is to be heard
    check("it grows louder", rings + "expect:loud>110,expect:loud<130,expect:amp=1,wait:15000,expect:loud>160,wait:20000,expect:loud>210,expect:loud<220", seven + str(KNOWN))
    check("soft, and loud", f"clock:2026-12-29 06:59:59 07:00 {KNOWN | SOFT},wait:60000,expect:loud>170,expect:loud<180," + HOLD_BACK + OVER + f"clock:2026-12-29 06:59:59 07:00 {KNOWN | LOUD},wait:60000,expect:loud>250")
    check("the player's volume is back afterwards", "expect:loud>130,expect:loud<150," + rings + "wait:30000,expect:loud>200," + HOLD_BACK + OVER + "expect:loud>130,expect:loud<150", seven + str(KNOWN))
    for name, bits in (("bells", BELLS), ("a signal", SIGNAL)):
        check("it rings: " + name, rings + "wait:60000,expect:rings=1,expect:amp=1,gaps:0", seven + str(KNOWN | bits))
    check("also when sounds are off and the volume is 0", "voldn,wait:200," * 14 + "expect:loud<1,clock:2026-12-29 06:59:59 07:00 2,wait:3000,expect:rings=1,expect:amp=1,expect:loud>100")
    check("in headphones, after a while also out loud", "ladder:660,wait:500," + rings + "expect:amp=0,wait:20000,expect:amp=0,expect:loud<150,wait:12000,expect:amp=1,expect:loud<180," + HOLD_PLAY + OVER + "expect:amp=0", "2026-12-29 06:59:54 07:00 2")
    check("in headphones, with the lowest volume limit", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["limit"] + PLAY * 3 + "expect:text=15$," + BACK * 2 + "volup,wait:60," * 9 + "expect:loud>158,ladder:660,wait:500,"
          + "clock:2026-12-29 06:59:59 07:00 2," + "wait:3000,expect:rings=1,expect:loud<160," * 13 + "expect:loud>158,expect:amp=1")
    check("headphones pulled out while it rings", "ladder:660,wait:500," + rings + "ladder:837,wait:32000,expect:rings=1,expect:amp=1", f"2026-12-29 06:59:54 07:00 {KNOWN}")
    check("in Bluetooth headphones", "next,play,wait:4500,expect:bt=5," + BACK + "clock:2026-12-29 06:59:59 07:00 2,wait:4000,expect:rings=1,expect:amp=0,wait:30000,expect:amp=1,btkey:44,wait:300,expect:text=Rings again at$," + OVER + "expect:bt=5,expect:amp=0", BTPAIRED="1")
    check("Bluetooth headphones lost while it rings", "next,play,wait:4500,expect:bt=5," + BACK + "clock:2026-12-29 06:59:59 07:00 2,wait:4000,expect:rings=1,btaway:1,wait:32000,expect:rings=1,expect:amp=1", BTPAIRED="1")
    check("the sounds can be heard while choosing", ALARM + DOWN * 2 + PLAY + "wait:300,expect:text=Bells$,expect:amp=1," + PLAY + "wait:300,expect:text=Beeps$,expect:amp=1,wait:5000,expect:amp=0," + PLAY + "wait:300,expect:text=Last song$,expect:amp=0," + PLAY + "expect:text=Nocturne$,expect:amp=1," +
          HOME + "wait:300,expect:amp=0,expect:bits=0", "2026-12-29 19:05:10")
    check("no gap in them while the choice is saved", ALARM + DOWN * 2 + (PLAY + "wait:900,") * 4 + DOWN + PLAY + "wait:900,gaps:0", "2026-12-29 19:05:10", STORE="own", DRAW="14000", FLASHWRITE="40000")
    check("not while music plays", SONG + BACK * 3 + ALARM + DOWN * 2 + PLAY + "wait:300,expect:text=Bells$,expect:playing=1,gaps:0", "2026-12-29 19:05:10")
    song = SONG + "wait:2000,play,wait:300,expect:quiet," + BACK * 3
    check("with the last song", song + "clock:2026-12-29 06:59:59 07:00 50,wait:3000,expect:rings=1,expect:playing=1,wait:5000,expect:playing=1,m,wait:300,expect:quiet," + OVER + "expect:quiet")
    for store in "card", "own":
        check(f"switched on by it, with the last song: {store}", song + OFF + "off:90000," + WAKES + "wait:2000,expect:playing=1,expect:amp=1,wait:3000,expect:playing=1," + HOLD_BACK + OVER + "expect:quiet", f"2026-12-29 23:00:00 07:00 {KNOWN | LAST_SONG}", STORE=store)
    check("the last song, but the card is not there", song + "cardout,wait:500,clock:2026-12-29 06:59:59 07:00 50,wait:6000,expect:rings=1,expect:amp=1,wait:20000,expect:amp=1")
    check("the card goes while its song rings", song + "clock:2026-12-29 06:59:59 07:00 50,wait:5000,expect:playing=1,cardout,wait:9000,expect:rings=1,expect:amp=1,wait:3000,expect:amp=1," + HOLD_BACK + OVER)
    check("no last song at all", rings + "wait:2500,expect:amp=1", seven + str(KNOWN | LAST_SONG))
    # whatever else is going on
    check("the light is out", "wait:70000,expect:dark,wait:8000,expect:rings=1,expect:light,wait:1500,m,wait:300,expect:text=Rings again at$", "2026-12-29 06:58:44 07:00 2")
    check("buttons are locked, and are again afterwards", "power,wait:300," + DOWN + "play,wait:500,expect:text=Hold \ue001 to unlock$,wait:4000,expect:rings=1,m,wait:300,expect:text=Rings again at$," + OVER + "m,wait:300,expect:text=Hold \ue001 to unlock$", "2026-12-29 06:59:53 07:00 2")
    lock, again = "power,wait:300," + DOWN + "play,wait:4500,", "m,wait:200,expect:text=Hold \ue001 to unlock$,wait:3000,"
    check("locked: any button is an answer", lock + "".join(f"clock:2026-12-29 06:59:59 07:00 {KNOWN | EVERY},wait:3500,expect:rings=1,{k},wait:200,expect:text=Rings again at$," + OVER + again
                                                            for k in ("m", "down", "prev", "next", "play", "back", "volup", "voldn")))
    check("locked: Back or Play held ends it", lock + "".join(f"clock:2026-12-29 06:59:59 07:00 {KNOWN},wait:3500,expect:rings=1,{k}expect:text=The alarm is off$," + OVER + "expect:armed=0," + again for k in (HOLD_BACK, HOLD_PLAY)))
    check("the power menu is open", "power,wait:3000,expect:rings=1", "2026-12-29 06:59:55 07:00 2")
    check("just after switching off", OFF + "off:900," + WAKES, "2026-12-29 06:59:54 07:00 2")
    for signless in "", "1":
        check("in the middle of switching off" + ", without a sign" * bool(signless), OFF + "off:5," + WAKES + "expect:clock=07:00:0", "2026-12-29 06:59:55 07:00 2", ends="done:", **({"SIGNLESS": "1"} if signless else {}))
    check("the player waits for a cable to go into USB recovery", NEXT * 5 + PLAY + DOWN * ROW["usb"] + PLAY + DOWN + PLAY + "expect:text=Plug it in$,clock:2026-12-29 06:59:59 07:00 2,wait:3000,expect:rings=1," + HOLD_BACK + OVER + "expect:screen=0")
    check("the Clock itself is open", CLOCK + "clock:2026-12-29 06:59:59 07:00 2,wait:3000,expect:rings=1,wait:1500,m," + OVER + "wait:500,expect:screen=12,expect:text=Tue 29 December$")
    check("it comes while the Clock is being opened", CLOCK + "wait:3000,expect:rings=1,wait:1500,m," + OVER + "wait:500,expect:screen=0", "2026-12-29 06:59:55 07:00 2")
    check("on USB power, only seemingly off", "usb:1," + OFF + "off:90000," + WAKES + "expect:clock=07:00:0," + HOLD_BACK + OVER, "2026-12-29 23:00:00 07:00 2")
    check("no sign from the chip, on USB power", "usb:1," + OFF + "off:90000," + WAKES + "expect:clock=07:00:0", "2026-12-29 23:00:00 07:00 2", SIGNLESS="1")
    check("no sign from the chip", rings + HOLD_BACK + OVER + "expect:armed=1," + OFF + "off:90000," + WAKES + HOLD_BACK + OVER, seven + str(KNOWN | EVERY), SIGNLESS="1")
    for held in HOLD_BACK, HOLD_PLAY:
        check("a new start just after the answer: once is enough" + (", Play" if held == HOLD_PLAY else ""), rings + held + OVER + "reset,wait:4000,expect:rings=0,expect:screen=0,expect:armed=1", seven + str(KNOWN | EVERY))
    check("..also if it was for one day", rings + HOLD_BACK + OVER + "reset,wait:4000,expect:rings=0,expect:screen=0,expect:light", seven + str(KNOWN))
    check("..or not for today", "wait:3000,expect:rings=0,reset,wait:4000,expect:rings=0,expect:screen=0,expect:light", f"2027-01-02 06:59:58 07:00 {KNOWN | WEEKDAYS}")
    check("a new start while it rings: it goes on", rings + "wait:3000,reset," + WAKES + HOLD_BACK + OVER + "expect:armed=1", seven + str(KNOWN | EVERY))
    check("Play in the moment of one that is not for today", "expect:rings=0,expect:screen=0,expect:light", f"2027-01-02 07:00:01 07:00 {KNOWN | WEEKDAYS}", WOKEN="0x12")
    # its crystal is broken: it stands still, here at 7 on 29 December 2026, when the alarm comes. The first two: is that known, and is it on?
    still = f"{(datetime.datetime(2026, 12, 29, 7) - datetime.datetime(2000, 1, 1)).total_seconds():.0f} {{}} 1{{}} 70000 {KNOWN | EVERY} 0 0 0 0 0"
    check("the clock stands still when it rings: that ends all the same", "expect:rings=1," + HOLD_BACK + "wait:3000," + OVER + "expect:screen=0", RTC=still.format(1, 2))
    check("..and it is set for that very time", ALARM + PLAY + "wait:3000,expect:armed=1," + HOME, RTC=still.format(0, 0))
    check("..and the timer rings", TIMER + DOWN * 5 + PLAY + "wait:27000,expect:rings=0,wait:4000,expect:rings=1", RTC=still.format(1, 0))
    check("one of the original system does not count", "wait:3000,expect:rings=0,expect:armed=0," + OFF + "off:9,wait:3500,expect:rings=0", "2026-12-29 06:59:55 07:00 0")
    check("for the minute that is now: tomorrow", ALARM + UP + PLAY + PLAY + "wait:3000,expect:rings=0,expect:armed=1,expect:text=On Wednesday$," + OFF + "off:90000," + WAKES + "expect:date=2026-12-30", "2026-12-29 07:00:20")
    check("for the second that is now: tomorrow", ALARM + UP + PLAY + "wait:1950," + PLAY + "wait:5000,expect:rings=0,expect:armed=1", "2026-12-29 06:59:52")
    check("the program cannot be read: it does not try for ever", "wait:9000,expect:rings=0,expect:text=Can't open,wait:3000,m,wait:3000,expect:screen=0,expect:notext=Can't,expect:rings=0", "2026-12-29 06:59:55 07:00 2", NOPROGRAM="1")
    check("the clock is set past the alarm: silence", CLOCK + PLAY + UP + PLAY + PLAY + "wait:3000,expect:clock=07:5,expect:rings=0,expect:armed=1", "2026-12-29 06:55:10 07:00 6")
    check("the sleep timer ends meanwhile", SLEEP + "wait:880000,clock:2026-12-29 06:59:59 07:00 2,wait:40000,expect:rings=1,expect:loud>200,m,wait:200,expect:text=Rings again at$,wait:9000,off:900," + WAKES)


# ---------- what is there again after the player was off, or its battery empty ----------

def clk(img):
    return subprocess.run(["mtype", "-i", img, "::/A02OS.CLK"], capture_output=True).stdout


def whole(data):
    """struct kept in clockapp.c, as it was saved at one moment: the laps are together as long as they should be"""
    if len(data) != 420 or data[:4] != b"CLK1":
        return False
    split, length, _, laps = struct.unpack_from("<IHBB", data, 16)
    return 30 <= length <= 7200 and laps <= 99 and sum(struct.unpack_from(f"<{laps}I", data, 24)) == split


def kept():
    three = WATCH + PLAY + "wait:1000,m,wait:2000,m,wait:3000,m,wait:700,"
    listed = "expect:text=Lap 3$,expect:text=Lap 1$,expect:text=0:02.,expect:text=0:03.,expect:text=Go on$"
    there = OFF + "off:20,wait:4000," + WATCH + listed
    for store, file in ("card", True), ("own", True), ("both", False):  # with both it is not the card that has the file
        check(f"laps after it was off: {store}", three + PLAY + HOME + there, STORE=store, look=lambda img, file=file: "" if whole(clk(img)) == file else str(clk(img)))
        check(f"laps, switched off right after one: {store}", three + there, STORE=store)
    check("laps beside a song, switched off then", SONG + BACK * 3 + three + "expect:playing=1," + OFF + "off:20,wait:4000," + UP + WATCH + listed)  # Home begins with that song
    check("laps, and the alarm in between", three + PLAY + HOME + OFF + "off:90000," + WAKES + HOLD_BACK + OVER + "expect:screen=0," + DOWN * 2 + AGAIN + NEXT * 2 + listed, "2026-12-29 23:00:00 07:00 2")
    check("the card goes: the laps stay as long as the page", three + "cardout,wait:300,m,wait:900,expect:text=Lap 4$,expect:text=Lap 1$," + HOME + "wait:900," + AGAIN + "expect:text=Lap$,expect:notext=Lap 1$")
    check("a length that is none of the choices", TIMER + PLAY + "expect:text=Until 19:21$," + PLAY + UP * 2 + PLAY + "expect:text=Until 19:30$," + PLAY + UP + DOWN + PLAY + "expect:text=Until 19:25$", "2026-12-29 19:05:10", CLK=struct.pack("<4sHH3IHBB", b"CLK1", 420, 2, 0, 0, 0, 1000, 0, 0) + bytes(396))
    check("laps when the page is left and opened again", three + HOME + "wait:1000," + AGAIN + "expect:text=Lap 3$,expect:text=0:02.")
    check("a card that is locked: the laps on it are known", three + PLAY + HOME + OFF + "off:20,wait:4000,readonly:2,cardout,wait:2000,cardin,wait:3000," + WATCH + listed)
    check("nowhere to save: the stopwatch runs on without its list", three + HOME + "wait:1000," + AGAIN + "expect:text=Stopwatch$,expect:notext=Lap 1$,expect:notext=Lap 3$,m,wait:200,expect:text=Lap 1$", STORE="none")
    check("a lap does not wait for a storage that is busy", WATCH + PLAY + "m,wait:150," * 5 + HOME, STORE="own", DUE="1", FLASHWRITE="600000",
          look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 5 and max(struct.unpack_from("<5I", clk(img), 24)) < 50 else str(struct.unpack_from("<5I", clk(img), 24)))
    check("..and is not lost when the player is switched off then", three + there, STORE="own", DUE="1")
    for name, before in ("", ""), (" beside a song", SONG + BACK * 3):
        check("a lap is safe as soon as it is taken" + name, before + WATCH + PLAY + "m,wait:300," * 3, look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 3 else str(clk(img)[:32]))
    check("the length of the timer", TIMER + DOWN * 5 + HOME + OFF + "off:20,wait:4000," + TIMER + PLAY + "wait:27000,expect:rings=0,wait:4000,expect:rings=1")

    def torn(img):
        """the power goes after any single write: the old file, or the new one, or none"""
        base, log, bad, good = Path(img).parent / "base", (Path(img).parent / "log").read_bytes(), [], 0
        subprocess.run(["cp", "--reflink=auto", D / "wav.img", base], check=True)
        with open(base, "r+b") as f:
            for i in range(0, len(log), 516):
                f.seek(struct.unpack_from("<I", log, i)[0] * 512)
                f.write(log[i + 4:i + 516])
                f.flush()
                data = clk(base)
                good += whole(data)
                bad += [i // 516] if data and not whole(data) else []
        return "" if good >= 4 and not bad else f"{good} {bad}"  # three laps, and the end: each is one write
    check("the power goes while it is saved", three + PLAY + HOME, STORE="card", WLOG="1", look=torn)
    damaged = [struct.pack("<4sHH3IHBB", b"CLK1", 420, 2, 0, 0, 0, length, 0, laps) + bytes(396) for length, laps in ((60000, 0), (300, 200))]
    for i, junk in enumerate((b"", b"x" * 100, bytes(420), b"\5\xaa\x37" * 140, b"\xff" * 5000, *damaged)):
        check(f"a file with something else in it, {i}", WATCH + "expect:notext=Lap,expect:text=Start$," + NEXT + PLAY + "wait:297000,expect:rings=0,wait:5000,expect:rings=1,m,wait:4000," + HOME, "2026-12-29 19:05:10",
              CLK=junk, look=lambda img: "" if whole(clk(img)[:420]) else str(clk(img)))

    # the alarm is in the clock's registers, which forget everything with the battery empty
    chosen = ALARM + (DOWN + PLAY) * 4 + UP + NEXT + DOWN + PLAY + "expect:alarm=08:59:00,expect:armed=1,expect:bits=86,"
    asks = "off:empty,wait:4000,expect:text=Nocturne$,expect:armed=0,expect:bits=0," + CLOCK + "expect:text=What time is it?,expect:armed=0,expect:bits=0,"
    back = "expect:alarm=08:59:00,expect:bits=86,"
    now = "2026-12-29 19:05:10"
    for store in "card", "own":
        check(f"the battery was empty: the alarm is back with the time, {store}", chosen + HOME + OFF + asks + PLAY * 3 + back + "expect:armed=1," + NEXT + "expect:text=In 20 h 59 min$,expect:text=Every day$,expect:text=Bells$,expect:text=Loud$", now, STORE=store)
    check("..also when the clock is set only later", chosen + HOME + OFF + asks + (BACK + "play,wait:400,expect:screen=12,expect:bits=0,") * 2 + PLAY * 3 + back + "expect:armed=1", now)
    check("..and by the installer", chosen + HOME + OFF + "off:empty,wait:4000,clock:2027-01-05 10:00:00,wait:200," + CLOCK + back + "expect:armed=1", now)
    check("..one that was off stays off", chosen + PLAY + "expect:armed=0," + HOME + OFF + asks + PLAY * 3 + back + "expect:armed=0", now)
    check("..one that has rung stays off", "wait:3000,expect:rings=1," + HOLD_BACK + OVER + OFF + asks + PLAY * 3 + "expect:alarm=07:00:00,expect:bits=2,expect:armed=0", "2026-12-29 06:59:58 07:00 2")
    for store in "card", "own":  # there is no way to its file as long as a computer has the storages
        check(f"..also one that has rung in Copy files, {store}", ALARM + PLAY + "expect:armed=1," + HOME + "pc:show,until:text=Connected$,clock:2026-12-30 07:00:01,wait:2600,expect:rings=1,m,wait:900,expect:rings=0,expect:armed=0,"
              "pc:done,wait:3000,expect:screen=0,usb:0," + OFF + asks + PLAY * 3 + "expect:alarm=07:00:00,expect:bits=2,expect:armed=0", now, STORE=store, PC="1", USB="1")
    check("..one that waited for later rings at its own time", "wait:3000,expect:rings=1,wait:1500,m," + OVER + "expect:alarm=07:09:03," + OFF + asks + PLAY * 3 + "expect:alarm=07:00:00,expect:bits=6,expect:armed=1", "2026-12-29 06:59:58 07:00 6")
    check("..without a place to save it is unknown", chosen + HOME + OFF + asks + PLAY * 3 + "expect:armed=0,expect:bits=0," + NEXT + "expect:text=Off$,expect:text=Once$", now, STORE="none")

    # the storage closes because it could not be written: the player starts anew, but not before what runs is over
    for n in range(1, 9):
        check(f"the storage closes at write {n}: first the timer rings", TIMER + DOWN * 5 + PLAY + HOME + "wait:26000,expect:rings=0,wait:5000,expect:rings=1,m,wait:9000", ends="RESTART", STORE="own", BUILTIN_WRITE=str(n))
    check("the storage closes: the stopwatch goes on", WATCH + PLAY + "m,wait:500," * 3 + HOME + "wait:20000," + AGAIN + "expect:text=Stopwatch$,expect:text=Lap$", STORE="own", BUILTIN_WRITE="3")
    check("..and what it shows can be read when it is stopped", WATCH + PLAY + "m,wait:500," * 2 + PLAY + "wait:5000,expect:text=Go on$,expect:text=Lap 2$," + BACK + "wait:5000", ends="RESTART", STORE="own", BUILTIN_WRITE="2")
    check("..and a missed alarm is told first", OFF + "off:27000,wait:9000,expect:screen=12,expect:text=Missed at 7:00$," + BACK + "wait:5000", f"2026-12-29 23:55:00 07:00 {KNOWN}", ends="RESTART", STORE="own", BUILTIN_WRITE="1", NOWAKE="1")
    check("the storage closes when it has rung: later is later", "wait:3000,expect:rings=1,wait:1500,m,wait:9000,off:900," + WAKES + "expect:clock=07:09:0", "2026-12-29 06:59:58 07:00 6", STORE="own", BUILTIN_WRITE="1")


def beside():
    """what plays or records when it rings"""
    rings = "clock:2026-12-29 06:59:59 07:00 {},wait:3000,expect:rings=1,"
    r = rings.format(KNOWN)
    check("music on the speaker goes on after the answer", SONG + r + "expect:amp=1,wait:1000,m," + OVER + "wait:500,expect:playing=1,expect:amp=1")
    check("music on the speaker, nobody there: silence", SONG + r + "wait:190000,expect:rings=0,expect:quiet")
    check("music in headphones goes on in any case", "ladder:660,wait:500," + SONG + r + "wait:190000,expect:rings=0,expect:playing=1,expect:amp=0")
    check("music in headphones that are gone afterwards", "ladder:660,wait:500," + SONG + r + "ladder:837,wait:1000,m," + OVER + "expect:quiet,expect:amp=0")
    check("music that is paused stays so", SONG + "play,wait:300,expect:quiet," + r + "wait:1000,m," + OVER + "expect:quiet")
    check("music in Bluetooth headphones", "next,play,wait:4500,expect:bt=5," + BACK + PREV + SONG + r + "wait:1000,m," + OVER + "wait:500,expect:headphones", BTPAIRED="1")
    radio = "ladder:700,wait:300," + NEXT * 4 + "play,wait:4500,expect:screen=10,expect:air=3,expect:khz=88300,"
    check("the radio goes on", radio + r + "expect:air=0,wait:1000,m," + OVER + "wait:2500,expect:air=3,expect:khz=88300,expect:wired")
    check("the radio, paused, stays so", radio + "play,wait:300,expect:air=0," + r + "wait:1000,m," + OVER + "wait:500,expect:air=0,expect:quiet")
    check("..also if it is to ring with the last song", SONG + BACK * 3 + radio + "play,wait:300,expect:air=0," + rings.format(KNOWN | 48) + "wait:1000,m," + OVER + "wait:500,expect:screen=10,expect:air=0,expect:quiet,play,wait:2500,expect:air=3,expect:khz=88300")
    check("a program is open", CLOCK + BACK + PREV * (ENTRY["clock"] - ENTRY["books"]) + "play,wait:400,play,wait:400,expect:screen=12," + r + "wait:1000,m," + OVER + "wait:500,expect:screen=12,expect:text=\u034fOnce upon a time$")  # each line of a book begins with a sign for its direction

    def memos(n, least):
        def look(img):
            m = [Memo(subprocess.run(["mtype", "-i", img, f"::/REC/MEMO{i:04}.WAV"], capture_output=True).stdout) for i in range(1, 5)]
            ok = all(x.whole and len(x.parts) == 1 for x in m[:n]) and not any(x.secs for x in m[n:]) and m[0].secs > least
            return "" if ok else "; ".join(map(str, m))
        return look
    rec = "down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,play,wait:6000,expect:screen=4,"
    check("a recording is saved, and goes on in a second one", rec + r + "wait:1000,m," + OVER + "wait:6000,expect:screen=4,back,wait:900", look=memos(2, 5), MIC="1")
    check("a recording, nobody there: half a minute, no more", rec + r + "wait:37000,expect:rings=0,expect:screen=4,wait:9000,back,wait:900", look=memos(2, 5), MIC="1")
    check("a recording, and the card is gone", rec + "cardout,wait:300," + r + "expect:amp=1,wait:1000,m," + OVER + "wait:500", MIC="1")
    check("the recorder without a recording", "down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12," + r + "wait:1000,m," + OVER + "wait:500,expect:screen=12", look=memos(0, 0) and None, MIC="1")
    check("a timer interrupts a recording", TIMER + DOWN * 5 + PLAY + HOME + "play,wait:300,expect:screen=11," + PREV * (ENTRY["clock"] - ENTRY["recorder"]) + rec[len("down,wait:120,down,wait:120," + AT_RECORDER):] + "wait:22000,expect:rings=1,wait:1500,m,wait:4000,expect:rings=0,expect:screen=4,back,wait:900", look=memos(2, 5), MIC="1")


# ---------- stopwatch, timer, calendar ----------

def rest():
    check("stopwatch: laps, and on in the dark", WATCH + "expect:text=Stopwatch$," + PLAY + "wait:2000,m,wait:3000,m,wait:1000,expect:text=Lap 2$,expect:text=0:03.,wait:70000,expect:dark,m,wait:300,m,wait:300,expect:text=Lap 3$,expect:text=1:1", "2026-12-29 19:05:10")
    check("stopwatch: it runs without its page", WATCH + PLAY + HOME + "wait:20000," + AGAIN + "expect:text=Stopwatch$,expect:text=Lap$," + PLAY + "expect:text=Reset$," + UP + "expect:text=Start$")
    check("stopwatch: a dozen laps", WATCH + PLAY + "m,wait:400," * 12 + "expect:text=Lap 12$," + DOWN * 8 + "expect:text=Lap 1$," + DOWN + "expect:text=Lap 12$")
    check("stopwatch: 99 laps, and no more", WATCH + PLAY + "m,wait:130," * 101 + "expect:text=Lap 99$," + "down,wait:30," * 95 + "expect:text=Lap 1$,expect:notext=Lap 5$," + PLAY + UP + "expect:notext=Lap,expect:text=Start$")
    check("stopwatch: more than an hour", WATCH + PLAY + "wait:3700000,m,wait:300,m,wait:400,expect:text=1:01:4")
    short = TIMER + "expect:text=Timer$," + DOWN * 5 + "expect:text=Longer$," + PLAY
    check("timer: it rings at its end", short + "wait:27000,expect:rings=0,wait:4000,expect:rings=1,expect:text=Time's up$,wait:1000,m,wait:300,expect:rings=0")
    check("timer: on Home, any button", short + HOME + "wait:30000,expect:rings=1,wait:1500,play,wait:400,expect:rings=0,expect:screen=0", "2026-12-29 19:05:10")
    check("timer: while music plays, which goes on", short + HOME + UP * 2 + SONG + "wait:28000,expect:rings=1,wait:1500,play,wait:900,expect:rings=0,expect:playing=1")
    check("timer: in the dark", TIMER + DOWN * 3 + PLAY + HOME + "wait:115000,expect:dark,wait:7000,expect:rings=1,expect:light")
    check("timer: a minute more, one less", short + UP + "expect:text=Until 19:06$," + UP + "expect:text=Until 19:07$," + DOWN + "wait:60000,expect:rings=0,wait:32000,expect:rings=1", "2026-12-29 19:05:01")
    check("timer: stopped, on, and reset", short + "wait:5000," + PLAY + "wait:26000,expect:rings=0,expect:text=Go on$," + PLAY + "wait:10000," + PLAY + UP + "expect:text=Longer$,expect:text=Start$,wait:40000,expect:rings=0")
    check("timer: nobody there, and it says so", short + HOME + "wait:215000,expect:rings=0,expect:screen=12,expect:text=Time's up$")
    check("timer: it is waited for when the sleep timer ends", SLEEP + PREV * 2 + OPEN + NEXT * 3 + UP * 8 + PLAY + HOME + "wait:1000000,expect:rings=0,wait:210000,expect:rings=1,m,wait:9000,off:5,wait:3500,expect:rings=0")
    check("timer: the power menu warns", short + "power,wait:300,expect:text=The timer stops$")
    check("timer: around the choices", TIMER + UP * 18 + PLAY + "expect:text=Timer$,wait:27000,expect:rings=0,wait:4000,expect:rings=1")
    check("timer and alarm at the same moment", TIMER + DOWN * 5 + "clock:2026-12-29 06:59:30 07:00 2,play,wait:32000,expect:rings=1,wait:1000,m,wait:5500,expect:rings=1,m,wait:4000,expect:rings=0")
    check("calendar: month by month, and back to today", DATES + "expect:text=December 2026$," + DOWN + "expect:text=January 2027$," + DOWN + "expect:text=February 2027$," + PLAY + "expect:text=December 2026$," + UP * 12 + "expect:text=December 2025$", "2026-12-29 19:05:10")
    check("calendar: its first and last month", DATES + DOWN * 2 + "expect:text=December 2099$," + DOWN + "expect:text=January 2000$," + UP + "expect:text=December 2099$," + PLAY + "expect:text=October 2099$", "2099-10-29 19:05:10")
    months, away = "expect:text=Earlier$,expect:text=Later$,expect:notext=Today,", "expect:text=Today$,expect:notext=Earlier,expect:notext=Later,"
    check("calendar: what its buttons do", DATES + months + DOWN + away + PLAY + months + UP * 2 + away + UP * 2 + "expect:text=August 2026$,expect:notext=Today", "2026-12-29 19:05:10")  # six weeks leave no room
    check("calendar: without a clock", DATES + "expect:text=January 2027$,expect:text=Full moon: 22$," + months + DOWN + months)
    full = [datetime.datetime(2000, 1, 1) + datetime.timedelta(t) for t, q in moon_phases() if q == 2]
    for y, first, last in (2028, 1, 12), (2037, 1, 3):  # what the pale disc is: the first of these years has two in December, the second none in February
        steps = DATES
        for m in range(first, last + 1):
            days = [d for d in full if (d.year, d.month) == (y, m)]
            if all(1.5 < d.hour + d.minute / 60 < 22.5 for d in days):  # not where an hour makes it another day
                steps += f"expect:text=Full moon: {days[0].day}{'$' * (len(days) == 1)}," if days else "expect:text=Calendar$,"
            steps += DOWN
        check(f"calendar: the days of the full moon, {y}", steps, f"{y}-01-15 12:00:00")
    for kind in "wav", "flac", "m4a":  # a strip takes up to 12 ms, and some to send
        check(f"every page while a song plays, {kind}: no gap", SONG + BACK * 3 + CLOCK + (NEXT + "wait:2500,") * 5 + UP + "wait:2500," + (PLAY + "wait:1500,") * 3 + "expect:playing=1,gaps:0",
              "2026-12-29 19:05:10 07:00 2", DRAW="14000", SONG=kind)
        laps = PLAY + "expect:text=Lap$," + "m,wait:900," * 4 + "expect:text=Lap 4$," + PLAY + "wait:900," + BACK * 2 + "wait:900,expect:screen=0,expect:playing=1,gaps:0"
        check(f"laps are saved while a song plays, {kind}: no gap", WATCH + PLAY + "m,wait:300," + PLAY + UP + HOME + UP * 2 + SONG + BACK * 3 + DOWN * 2 + AGAIN + NEXT * 2 + "expect:text=Stopwatch$," + laps,
              DRAW="14000", SONG=kind, STORE="own", FLASHWRITE="13000")  # and 12 ms for the page itself
        check(f"..for the first time, {kind}: no gap", SONG + BACK * 3 + WATCH + "expect:text=Stopwatch$," + laps, DRAW="14000", SONG=kind, STORE="own", FLASHWRITE="10000")
        # A song with so much to read has next to nothing in memory: then all is saved when the Clock is left, and that may be heard on such a card
        heavy = kind == "flac"
        for page, way, then in (("laps", WATCH + "expect:text=Stopwatch$," + PLAY + "expect:text=Lap$," + "m,wait:900," * 4 + "expect:text=Lap 4$," + PLAY + "wait:900,", 0),
                                ("alarm", ALARM + (DOWN + PLAY + "wait:900,") * 4, 11)):
            check(f"..on a slow card, {page}, {kind}: no gap", SONG + BACK * 3 + way + ("gaps:0," + BACK * 2 + "wait:900," if heavy else BACK * 2 + "wait:900,gaps:0,") + f"expect:screen={then},expect:playing=1",
                  "2026-12-29 19:05:10 07:00 2", look=(lambda img: "" if whole(clk(img)) and clk(img)[23] == 4 else str(clk(img)[:24])) if page == "laps" else None, DRAW="14000", SONG=kind, SECTOR="4000", WRITE="60000")
        check(f"it rings with a song, {kind}: no gap", SONG + "wait:1000,play,wait:300,clock:2026-12-29 06:59:59 07:00 50,wait:9000,expect:rings=1,expect:playing=1,gaps:0", DRAW="14000", SONG=kind)
    check("the bedside: dim on USB power, dark without", CLOCK + "usb:1,wait:90000,expect:light,expect:glow<2,expect:glow>0,m,wait:300,expect:glow>5,wait:90000,expect:glow<2,usb:0,wait:1000,expect:dark", "2026-12-29 19:05:10")
    for name, page, on in ("alarm", ALARM, 0), ("stopwatch", WATCH + PLAY, 1), ("timer", TIMER, 1), ("calendar", DATES, 0):
        check(f"the bedside: the {name} goes {'dim' if on else 'dark'}", page + "usb:1,wait:90000," + ("expect:light,expect:glow<2" if on else "expect:dark"), "2026-12-29 19:05:10")
    for i in range(6):
        seed = int(os.environ.get("SEED", 1)) * 100 + i
        check(f"random keys {seed}", "rand:500,state", ("2026-12-31 23:58:00 00:00 {}", "2027-01-01 06:59:30 07:00 {}", "")[i % 3].format(KNOWN | EVERY | (i * 16 & 0xf0)), ends="", SEED=str(seed), EVENTS="1", BTPAIRED="1",
              KEYS="4,4,4,3,3,6,6,6,5,2,1,1,2,3,6,6", STORE=("card", "own")[i // 3])


for kind in "wav", "flac", "m4a":
    card(kind)
for part in (days, installer, setting, alarm, kept, beside, rest):
    part()
bad = 0
for r in results:
    name, wrong = r.result()
    print(("ok    " if not wrong else "FAIL  ") + name + ("" if not wrong else "\n" + wrong), flush=True)
    bad |= bool(wrong)
sys.exit(bad)
