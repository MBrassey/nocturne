#!/usr/bin/env python3
"""The Clock: the time, stopwatch, timer and calendar, on a model of the clock's registers that is at least as strict as the chip
(os/host/rtc.h). The alarms are in alarms_test.py. clock_test.py [part of a check's name]
OWN=1: everything without a card, from the built-in storage"""
import ctypes, datetime, os, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from kept import pack  # noqa: E402
from big import FRAMES  # noqa: E402
from memo_test import Memo  # noqa: E402
from rows import AT_RECORDER, ENTRY, RECORDER, ROW  # noqa: E402
from wakes import EVERY, WEEKDAYS, alm, chip, wake  # noqa: E402

HERE = Path(__file__).resolve().parent
SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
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
    if kind in noise:
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", *noise[kind], "-ac", "2", D / f"a.{kind}"], check=True)
    files = (D / f"a.{kind}", f"/Music/A/one.{kind}"), (D / "b.wav", "/Music/A/two.wav"), (D / "c", "/Books/a.txt")
    if kind == "short":
        (D / "six").write_bytes(FRAMES)
        files = [(D / "six", f"/Music/A/{i:02}.mp3") for i in range(40)]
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
    wrong with it. STORE: the card, the player's own, both, or none. CLK, ALM: what is in the file of the Clock beforehand, and in that of the alarms.
    KEEPS: the settings, where they are not those of a new player"""
    store, kind, junk = env.pop("STORE", "own" if WITHOUT else "card"), env.pop("SONG", "wav"), {"/A02OS.CLK": env.pop("CLK", None), "/A02OS.ALM": env.pop("ALM", None)}
    keeps = env.pop("KEEPS", None)
    with tempfile.TemporaryDirectory(dir=D) as d:
        if keeps:
            Path(f"{d}/kept").write_bytes(struct.pack("<4I", *pack(keeps)))
        img = {"card": f"{d}/card.img", "own": f"{d}/own.img"}
        there = [s for s in img if store in (s, "both")]
        for s in there:
            subprocess.run(["cp", "--reflink=auto", D / f"{kind}.{'img' if s == 'card' else s}", img[s]], check=True)
            for path, data in junk.items():
                if data is not None:
                    subprocess.run(["mcopy", "-i", img[s], "-", "::" + path], input=data, check=True)
        if "own" in there:
            env = {"BUILTIN": img["own"], "BUILTIN_WRITE": "0", **env}
        p = subprocess.run(["nice", SIM, img["card"] if "card" in there else "none", "wait:3500," + steps], capture_output=True, text=True,
                           env={k: v for k, v in {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "KEPT": f"{d}/kept", "REDRAW": "1", "HOURS": "24", **env,
                                                  **({"WLOG": f"{d}/log"} if "WLOG" in env else {})}.items() if v is not None})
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
TO_TIME = PREV * 3  # from More to Music: only beside a large tile the title has the time
SONG = "play,wait:300,play,wait:300,play,wait:900,expect:screen=100,"
HOLD_BACK = "ladder:560,wait:1300,ladder:837,wait:200,"   # off
HOLD_PLAY = "playflag:1300,wait:1500,"
SLEEP = NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["sleep"] + "play,wait:300,expect:on=15 min$,back,wait:300,back,wait:300,"
OVER = "wait:3500,expect:rings=0,"
OFF = "power,wait:300,play,wait:9000,"                    # the last wait never ends: the player is off
WAKES = "until:rings=1,until:clock=07:0,wait:900,expect:rings=1,"  # first it only gets light


# ---------- every day of this century ----------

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
          "expect:clock=13:59:0,expect:date=2028-02-05,wait:3000,expect:clock=13:59:0,expect:text=Saturday$,expect:text=February 5$," + HOME + TO_TIME + "expect:text=13:59$")
    check("it goes on while the player is off", asks + PLAY + PLAY + PLAY + HOME + TO_TIME + "expect:text=12:00$," + OFF + "off:86400,wait:4000,expect:text=12:00$,expect:date=2027-01-02")
    check("what sets it cannot be read: it says so, and Play tries again", CLOCK + PLAY + PLAY + UP + "set:NOPART=CLOC0," + PLAY + "expect:text=Can't open: try again$,expect:text=Done$,expect:date=2026-12-29,set:NOPART=," + PLAY +
          "expect:date=2026-12-30,expect:clock=19:05,wait:3000,expect:text=Wednesday$", "2026-12-29 19:05:10")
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
    check("am and pm, kept while it is off", CLOCK + PLAY + NEXT * 2 + UP + PLAY + "expect:text=7:05$,expect:text=pm$," + BACK + HOME + TO_TIME + "expect:text=7:05 pm$," + OFF + "off:20,wait:4000,expect:text=7:0", "2026-12-29 19:05:10")
    check("so it is without a card", CLOCK + PLAY + NEXT * 2 + UP + PLAY + BACK + UP + HOME + OFF + "off:20,wait:4000,expect:text=7:0," + CLOCK + "expect:notext=pm$", "2026-12-29 19:05:10", STORE="none")
    check("noon and midnight with am and pm", CLOCK + PLAY + NEXT * 2 + UP + BACK + "expect:text=12:30$,expect:text=am$,clock:2026-12-29 12:30:00,wait:300,expect:text=12:30$,expect:text=pm$", "2026-12-29 00:30:10")
    check("no clock goes forward in spring", "wait:3000,expect:clock=02:00:0,expect:date=2027-03-28", "2027-03-28 01:59:57")
    check("a new year at midnight", CLOCK + "wait:4000,expect:text=Friday$,expect:text=January 1$,expect:date=2027-01-01", "2026-12-31 23:59:55")
    check("a year of four digits", CLOCK + "expect:text=Tuesday$,expect:text=December 29$," + PLAY + PLAY + UP + PLAY + "expect:date=2026-12-30," + HOME + TO_TIME + "expect:text=19:05$", "2026-12-29 19:05:10", YEAR4="1")
    check("a clock whose battery was empty", "expect:text=Nocturne$," + CLOCK + "expect:text=What time is it?," + NEXT + "expect:text=Set the clock$," + PLAY + "expect:text=Set the time$", "2000-01-01 00:00:10")
    check("..and in which a day is left that no calendar has", "expect:text=Nocturne$," + CLOCK + "expect:text=What time is it?," + NEXT * 4 + "expect:text=Calendar$", RTC="-17280000 0 10 0 0 0 0 0 0 0")


# ---------- the alarms, as far as the Clock has to do with them ----------

def alarm():
    seven = "clock:2026-12-29 06:59:57" + chip("2026-12-29 07:00", 0) + ",wait:5000,expect:rings=1,"  # a button in its first 1.5 s was meant for something else
    day = "2026-12-28 19:05:10"
    check("it rings while the Clock is open", CLOCK + seven + "m," + OVER + "wait:500,expect:screen=12,expect:text=Tue; December 29$", day)
    check("..and while a page of it is", TIMER + seven + HOLD_BACK + OVER + "wait:500,expect:screen=12,expect:text=Tuesday$,expect:text=December 29$", day)
    check("it comes while the Clock is being opened", CLOCK + "wait:3000,expect:rings=1,wait:1500,m," + OVER + "wait:500,expect:screen=0," + TO_TIME + "expect:text=7:00$", "2026-12-29 06:59:55" + chip("2026-12-29 07:00", 0))
    still = f"{(datetime.datetime(2026, 12, 29, 7) - datetime.datetime(2000, 1, 1)).total_seconds():.0f} 1 0 0 0 0 0 0 0 0"
    check("the clock stands still: the timer rings all the same", TIMER + DOWN * 5 + PLAY + "wait:27000,expect:rings=0,wait:4000,expect:rings=1", RTC=still)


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
    check("laps, and the alarm in between", three + PLAY + HOME + OFF + "off:90000," + WAKES + HOLD_BACK + OVER + "expect:screen=0," + WATCH + listed, "2026-12-29 23:00:00" + chip("2026-12-30 07:00", 0))
    check("the card goes: the laps stay as long as the page", three + "cardout,wait:300,m,wait:900,expect:text=Lap 4$,expect:text=Lap 1$," + HOME + "wait:900," + AGAIN + "expect:text=Lap$,expect:notext=Lap 1$")
    check("a length that is none of the choices", TIMER + PLAY + "expect:text=Until 19:21$," + PLAY + UP * 2 + PLAY + "expect:text=Until 19:30$," + PLAY + UP + DOWN + PLAY + "expect:text=Until 19:25$", "2026-12-29 19:05:10", CLK=struct.pack("<4sHH3IHBB", b"CLK1", 420, 2, 0, 0, 0, 1000, 0, 0) + bytes(396))
    check("laps when the page is left and opened again", three + HOME + "wait:1000," + AGAIN + "expect:text=Lap 3$,expect:text=0:02.")
    check("a card that is locked: the laps on it are known", three + PLAY + HOME + OFF + "off:20,wait:4000,readonly:2,cardout,wait:2000,cardin,wait:3000," + WATCH + listed)
    alarm_off = "play,wait:500,next,wait:200,play,wait:900,readonly:1,play,wait:300,back,wait:4000,"
    check("a card that has refused something: the laps on it are known", three + PLAY + HOME + alarm_off + "prev,wait:200,play,wait:700," + NEXT * 2 + listed, "2026-12-29 19:05:10", ALM=alm(wake("7:00", EVERY)))
    check("laps beside a song, on a card that takes nothing any more: it goes on without a gap", SONG + BACK * 3 + "readonly:1,gaps:new," + WATCH + PLAY + "m,wait:700," * 6 + PLAY + HOME
          + "expect:playing=1,gaps:0", SONG="m4a")
    check("nowhere to save: the stopwatch runs on without its list", three + HOME + "wait:1000," + AGAIN + "expect:text=Stopwatch$,expect:notext=Lap 1$,expect:notext=Lap 3$,m,wait:200,expect:text=Lap 1$", STORE="none")
    check("a lap does not wait for a storage that is busy", WATCH + PLAY + "m,wait:150," * 5 + HOME, STORE="own", DUE="1", FLASHWRITE="600000",
          look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 5 and max(struct.unpack_from("<5I", clk(img), 24)) < 50 else str(struct.unpack_from("<5I", clk(img), 24)))
    check("..and is not lost when the player is switched off then", three + there, STORE="own", DUE="1")
    for name, before in ("", ""), (" beside a song", SONG + BACK * 3):
        check("a lap is safe as soon as it is taken" + name, before + WATCH + PLAY + "m,wait:300," * 3, look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 3 else str(clk(img)[:32]))
    check("one press is one lap, however long it lasts", WATCH + PLAY + "wait:1000,ladder:300,wait:3000,ladder:837,wait:900,ladder:300,wait:100,ladder:837,wait:900,expect:text=Lap 2$," + HOME,
          look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 2 else f"{clk(img)[23]} laps")
    again = "voldn,volup,wait:200,m,wait:300,expect:screen=8,down,wait:200,play,wait:300,play,wait:300,expect:text=One$,back,wait:500,next,wait:900,"  # a song of one second
    check("..also while a song ends and begins again", SONG + again + BACK * 3 + WATCH + PLAY + "wait:1000," + "".join(f"ladder:300,wait:700,ladder:837,wait:{500 + 37 * i}," for i in range(30)) + "wait:1500",
          look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 30 else f"{clk(img)[23]} laps")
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

    # the storage closes because it could not be written: the player starts anew, but not before what runs is over, and nobody looks any more
    DARK = "wait:9000,expect:light,wait:90000"
    for n in range(1, 9):
        check(f"the storage closes at write {n}: first the timer rings", TIMER + DOWN * 5 + PLAY + HOME + "wait:26000,expect:rings=0,wait:5000,expect:rings=1,m," + DARK, ends="RESTART", STORE="own", BUILTIN_WRITE=str(n))
    check("the storage closes: the stopwatch goes on", WATCH + PLAY + "m,wait:500," * 3 + HOME + "wait:20000," + AGAIN + "expect:text=Stopwatch$,expect:text=Lap$", STORE="own", BUILTIN_WRITE="3")
    check("..and what it shows can be read when it is stopped", WATCH + PLAY + "m,wait:500," * 2 + PLAY + "wait:5000,expect:text=Go on$,expect:text=Lap 2$," + BACK + DARK, ends="RESTART", STORE="own", BUILTIN_WRITE="2")
    check("..and a missed alarm is told first", OFF + "off:27000,wait:9000,expect:screen=12,expect:text=Missed$,expect:text=7:00$," + BACK + DARK, "2026-12-29 23:55:00" + chip("2026-12-30 07:00", 0), ends="RESTART", STORE="own", BUILTIN_WRITE="1", NOWAKE="1")


def beside():
    """what records when it rings"""
    def memos(n, least):
        def look(img):
            m = [Memo(subprocess.run(["mtype", "-i", img, f"::/REC/MEMO{i:04}.WAV"], capture_output=True).stdout) for i in range(1, 5)]
            ok = all(x.whole and len(x.parts) == 1 for x in m[:n]) and not any(x.secs for x in m[n:]) and m[0].secs > least
            return "" if ok else "; ".join(map(str, m))
        return look
    rec = "down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,play,wait:6000,expect:screen=4,"
    check("a timer interrupts a recording", TIMER + DOWN * 5 + PLAY + HOME + "play,wait:300,expect:screen=11," + PREV * (ENTRY["clock"] - ENTRY["recorder"]) + rec[len("down,wait:120,down,wait:120," + AT_RECORDER):] + "wait:22000,expect:rings=1,wait:1500,m,wait:4000,expect:rings=0,expect:screen=4,back,wait:900", look=memos(2, 5), MIC="1", QUALITY="2")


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
    check("timer and alarm at the same moment", TIMER + DOWN * 5 + "clock:2026-12-29 06:59:30" + chip("2026-12-29 07:00", 0) + ",play,wait:32000,expect:rings=1,wait:1000,m,wait:5500,expect:rings=1,m,wait:4000,expect:rings=0")
    check("calendar: month by month, and back to today", DATES + "expect:text=December 2026$," + DOWN + "expect:text=January 2027$," + DOWN + "expect:text=February 2027$," + PLAY + "expect:text=December 2026$," + UP * 12 + "expect:text=December 2025$", "2026-12-29 19:05:10")
    check("calendar: its first and last month", DATES + DOWN * 2 + "expect:text=December 2099$," + DOWN + "expect:text=January 2000$," + UP + "expect:text=December 2099$," + PLAY + "expect:text=October 2099$", "2099-10-29 19:05:10")
    months, away = "expect:text=Earlier$,expect:text=Later$,expect:notext=Today,", "expect:text=Today$,expect:notext=Earlier,expect:notext=Later,"
    check("calendar: what its buttons do", DATES + months + DOWN + away + PLAY + months + UP * 2 + away + UP * 2 + "expect:text=August 2026$,expect:notext=Today", "2026-12-29 19:05:10")  # six weeks leave no room
    check("calendar: without a clock", DATES + "expect:text=January 2027$," + months + DOWN + months)
    # The first page: what comes next within a day, and the whole date below, or the day, and the date without it. With hands the date is in a window
    at, day = "2027-01-01 19:05:10", "expect:text=Friday$,expect:notext=7:00,"
    for name, days, title, below in ("no alarm", None, day, "January 1$"), ("an alarm tomorrow", EVERY, "expect:text=7:00$,expect:notext=Friday,", "Fri; January 1$"), ("one on Monday", WEEKDAYS, "expect:text=Mon 7:00$,expect:notext=Friday,", "Fri; January 1$"):
        check(f"what comes next: {name}", CLOCK + title + f"expect:text={below}," + UP + title + "expect:text=1$,expect:notext=January", at, ALM=days and alm(wake("7:00", days)))
    for name, more, at, says in ("before the alarm", "", "06:30:00", "expect:text=4:5,expect:notext=7:00"), ("after it", UP * 8, "06:50:00", "expect:text=7:00$,expect:notext=19:"):
        check(f"what comes next: a timer that ends {name}", TIMER + more + PLAY + PREV * 3 + f"wait:1500,{says},wait:3000,{says}," + UP + says, f"2027-01-01 {at}" + chip("2027-01-01 07:00"))
    # The simulator itself says if one is drawn over the other. In the title line the sign of Bluetooth gives way first, then the sleep timer
    air = "next,wait:120,play,wait:4500,expect:bt=5," + BACK + PREV
    for what, before in ("", ""), (", with headphones", air):
        for name, days, says, hours in (("within a day", EVERY, "7:00$,expect:text=15m$", "24"), ("within a day, with am and pm", EVERY, "7:00 am$,expect:text=15m$", None),
                                        ("on Monday", WEEKDAYS, "Mon 7:00$", "24")):
            check(f"what comes next, {name}, and the sleep timer{what}", before + SLEEP + PREV * 2 + OPEN + f"expect:text={says},wait:3000,{UP}" * 2, "2027-01-01 19:05:10",
                  ALM=alm(wake("7:00", days)), BTPAIRED="1", HOURS=hours)
    check("what comes next, and headphones that are away", air + CLOCK + "btaway:1,until:text=Connecting$,wait:500,forget,wait:2500,expect:text=Connecting$,expect:notext=7:00$,btaway:0,wait:30000,expect:text=7:00$", "2027-01-01 19:05:10" + chip("2027-01-02 07:00"), BTPAIRED="1")
    # While the radio is recorded, the sign of that takes 12 pixels of each title. A number is never cut off: the last word goes, or the day is a short one
    taped = "ladder:700,wait:300," + NEXT * 4 + "play,wait:4500,expect:air=3,until:text=WAVE 88$," + UP + DOWN + PLAY + "wait:1500," + BACK + "expect:screen=0," + NEXT + OPEN + NEXT
    for name, days, says in ("within a day", EVERY, "In 18 h 59$"), ("on Monday", WEEKDAYS, "On Mon$"):
        check(f"the page of the next alarm, {name}, while the radio is recorded", taped + f"expect:text={says}", "2027-01-01 12:01:05", ALM=alm(wake("7:00", days)))
    check("what comes next makes room for a message", CLOCK + "expect:text=7:00$,battery:720,until:text=Charge it: alarm set$,wait:3000", "2027-01-01 19:05:10" + chip("2027-01-02 07:00"))
    for kind in "wav", "flac", "m4a":  # a strip takes up to 12 ms, and some to send
        check(f"every page while a song plays, {kind}: no gap", SONG + BACK * 3 + CLOCK + (NEXT + "wait:2500,") * 5 + UP + "wait:2500," + (PLAY + "wait:1500,") * 3 + "expect:playing=1,gaps:0",
              "2026-12-29 19:05:10" + chip("2026-12-30 07:00"), DRAW="14000", SONG=kind)
        laps = PLAY + "expect:text=Lap$," + "m,wait:900," * 4 + "expect:text=Lap 4$," + PLAY + "wait:900," + BACK * 2 + "wait:900,expect:screen=0,expect:playing=1,gaps:0"
        check(f"laps are saved while a song plays, {kind}: no gap", WATCH + PLAY + "m,wait:300," + PLAY + UP + HOME + UP * 2 + SONG + BACK * 3 + DOWN * 2 + AGAIN + NEXT * 2 + "expect:text=Stopwatch$," + laps,
              DRAW="14000", SONG=kind, STORE="own", FLASHWRITE="13000")  # and 12 ms for the page itself
        check(f"..for the first time, {kind}: no gap", SONG + BACK * 3 + WATCH + "expect:text=Stopwatch$," + laps, DRAW="14000", SONG=kind, STORE="own", FLASHWRITE="10000")
        # A song with so much to read has next to nothing in memory: then all is saved when the Clock is left, and that may be heard on such a card
        heavy = kind == "flac"
        way = WATCH + "expect:text=Stopwatch$," + PLAY + "expect:text=Lap$," + "m,wait:900," * 4 + "expect:text=Lap 4$," + PLAY + "wait:900,"
        check(f"..on a slow card, {kind}: no gap", SONG + BACK * 3 + way + ("gaps:0," + BACK * 2 + "wait:900," if heavy else BACK * 2 + "wait:900,gaps:0,") + "expect:screen=0,expect:playing=1",
              "2026-12-29 19:05:10", look=lambda img: "" if whole(clk(img)) and clk(img)[23] == 4 else str(clk(img)[:24]), DRAW="14000", SONG=kind, SECTOR="4000", WRITE="60000")
    # Each song draws the whole page when it begins, and the stars over it move on. With songs of 157 ms, and these times for a strip, sim_settled() came at
    # the same moment of each song, when the lower rows were still to be drawn. They are not out of date then
    for strip in "13000", "14000", "15000":
        check(f"the date is set while short songs follow each other, {strip} us for a strip", SONG + BACK * 3 + CLOCK + "play,wait:300,expect:text=Set the time$,play,wait:300,expect:text=Set the date$,wait:30000,"
              "expect:playing=1,gaps:0", "2026-12-29 19:05:10", SONG="short", DRAW=strip, KEEPS={"look": 8, "vol": 12, "jack_guard": 1, "alone": 1, "order": 1})  # all again and again, and the light stays on
    check("the bedside: dim on USB power, dark without", CLOCK + "usb:1,wait:90000,expect:light,expect:glow<2,expect:glow>0,m,wait:300,expect:glow>5,wait:90000,expect:glow<2,usb:0,wait:1000,expect:dark", "2026-12-29 19:05:10")
    for name, page, on in ("alarm", ALARM, 0), ("stopwatch", WATCH + PLAY, 1), ("timer", TIMER, 1), ("calendar", DATES, 0):
        check(f"the bedside: the {name} goes {'dim' if on else 'dark'}", page + "usb:1,wait:90000," + ("expect:light,expect:glow<2" if on else "expect:dark"), "2026-12-29 19:05:10")
    for i in range(6):
        seed = int(os.environ.get("SEED", 1)) * 100 + i
        check(f"random keys {seed}", "rand:500,state", ("2026-12-31 23:58:00 00:00 {}", "2027-01-01 06:59:30 07:00 {}", "")[i % 3].format(6 | (i * 16 & 0xf0)), ends="", SEED=str(seed), EVENTS="1", BTPAIRED="1",
              KEYS="4,4,4,3,3,6,6,6,5,2,1,1,2,3,6,6", STORE=("card", "own")[i // 3])


for kind in "wav", "flac", "m4a", "short":
    card(kind)
for part in (days, installer, setting, alarm, kept, beside, rest):
    part()
bad = 0
for r in results:
    name, wrong = r.result()
    print(("ok    " if not wrong else "FAIL  ") + name + ("" if not wrong else "\n" + wrong), flush=True)
    bad |= bool(wrong)
sys.exit(bad)
