#!/usr/bin/env python3
"""The alarms: Alarms (os/src/alarmsapp.c), what rings (ringapp.c), and that there is a sound whatever happens. On a model of the clock's registers that is
at least as strict as the chip (os/host/rtc.h). The rules that are checked here stand in docs/dev/clock.md. alarms_test.py [part of a check's name, or several: this|that]"""
import datetime, os, random, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from memo_test import Memo
from recorded import Mp3
from rows import ENTRY, IN_SONG, RECORDER, ROW
from wakes import BEEPS, BELLS, EVERY, NEVER, NOCTURNE, RISING, SAT, SUN, TUE, WED, WEEKDAYS, alm, chip, moment, told, wake

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import kept as keep  # noqa: E402
from silent_alarms import silent as unheard  # noqa: E402
SIM = HERE / "sim"
subprocess.run(["make", "-s", "-C", HERE, "sim"], check=True)
T = tempfile.TemporaryDirectory()
D = Path(T.name)
only = sys.argv[1] if len(sys.argv) > 1 else ""
pool = ThreadPoolExecutor(int(os.environ.get("JOBS", 4)))
results = []
QUIET = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}

# ---------- storages, and how a check runs ----------

def wav(secs, loud=0x201):
    n = int(22050 * secs) * 2
    return b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + struct.pack("<h", loud) * (n // 2)


def made(name, source, *how):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, *how, D / name], check=True)
    return (D / name).read_bytes()


SONGS = {"/Music/A/one.wav": wav(400, 9000), "/Music/A/two.wav": wav(4, 9000), "/Music/B/three.mp3": made("tone.mp3", "sine=f=440:d=240:r=44100", "-ac", "2", "-b:a", "128k"), "/Music/B/broken.mp3": b"\x55\xaa" * 40000, "/Music/B/empty.mp3": b"",
         "/Music/B/what.xyz": b"\1\2\3" * 9000, "/Music/B/silent.wav": wav(400, 100),
         # what is hardest to decode, and one that is longer than a quarter of an hour
         "/Music/B/try.flac": made("noise.flac", "anoisesrc=seed=1:d=60:a=0.1:r=96000:c=white", "-ac", "2", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"),
         "/Music/B/try.m4a": made("noise.m4a", "anoisesrc=seed=1:d=60:a=0.4:r=48000", "-ac", "2", "-c:a", "aac", "-aac_pns", "0", "-aac_ms", "0", "-aac_tns", "0", "-b:a", "320k"),
         "/Music/B/vast.mp3": made("set.mp3", "sine=f=330:d=1000:r=22050", "-ac", "1", "-b:a", "32k"), "/Books/a.txt": b"Once upon a time\n"}


def storages():
    for kind in "card", "own":
        img, args = D / f"{kind}.img", ["-S", "1024", "-s", "2"] if kind == "own" else ["-s", "1"]
        with open(img, "wb") as f:
            f.truncate((160 if kind == "own" else 64) << 20)
        subprocess.run(["mkfs.fat", "-F", "32", *args, img], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["mmd", "-i", img, "::/Music", "::/Music/A", "::/Music/B", "::/Books"], check=True)
        for path, data in SONGS.items():
            subprocess.run(["mcopy", "-i", img, "-", "::" + path], input=data, check=True)


def run(name, steps, ends, look, env):
    """STORE: the card, the player's own, or both (own, then: the alarms are kept there). ALM: their file beforehand; CLK: that of the Clock; MIX: a playlist;
    HIGH: the name of a song of 15 s in B, whatever its letters.
    Steps that begin with off: are for a player that goes off by itself as soon as it has started"""
    store, high, files = env.pop("STORE", "both"), env.pop("HIGH", None), {"/A02OS.ALM": env.pop("ALM", None), "/A02OS.CLK": env.pop("CLK", None), "/Music/Mix.m3u8": env.pop("MIX", None)}
    with tempfile.TemporaryDirectory(dir=D) as d:
        img = {s: f"{d}/{s}.img" for s in ("own", "card") if store in (s, "both")}
        for s in img:
            subprocess.run(["cp", "--reflink=auto", D / f"{s}.img", img[s]], check=True)
        first = next(iter(img.values()), None)
        for path, data in files.items():
            if data is not None and first:
                subprocess.run(["mcopy", "-i", first, "-", "::" + path], input=data, check=True)
        if high:
            Path(d, "high").write_bytes(wav(15, 9000))
            subprocess.run([SIM, first, "put", d + "/high", "/Music/B/" + high], check=True, stdout=subprocess.DEVNULL, env=QUIET)
        if "own" in img:
            env = {"BUILTIN": img["own"], "BUILTIN_WRITE": "0", **env}
        p = subprocess.run(["nice", SIM, img.get("card", "none"), ("" if steps.startswith("off:") else "wait:3500,") + steps.strip(",")], capture_output=True, text=True, errors="replace",
                           env={k: v.replace("{d}", d) for k, v in {**QUIET, "KEPT": f"{d}/kept", "REDRAW": "1", "HOURS": "24", **env}.items() if v is not None})
        out = "".join(x for x in (p.stdout + p.stderr).splitlines(True) if "makecontext" not in x).strip()
        wrong = "" if out.split("\n")[-1].startswith(ends) and not any(w in out for w in ("FAILED", "Sanitizer", "runtime error")) else out[-700:]
        return name, wrong or (look(first) if look else "") or ""


def submit(name, what, *rest):
    if any(o in name for o in only.split("|")):
        results.append(pool.submit(what, name, *rest))


def check(name, steps, clock="", ends="done:", look=None, **env):
    submit(name, run, steps, ends, look, {**env, **({"CLOCK": clock} if clock else {})})


def says(**want):
    """look= : what the file has to say afterwards. a0_on=1 is about the first alarm"""
    def look(img):
        t = told(img)
        if t is None:
            return "there is no file of the alarms"
        for k, v in want.items():
            have = t["alarms"][int(k[1])][k[3:]] if k[0] == "a" and k[1:2].isdigit() else t[k]
            if have != v:
                return f"{k} is {have}, not {v}: {t}"
    return look


# ---------- where things are ----------

PROGRAM = {n.lower(): i for i, n in enumerate(re.findall(r"\bAPP_(\w+)", re.search(r"enum \{ APP_LIBRARY[^}]*\}", re.sub(r"/\*.*?\*/|= APPS", "", (HERE.parent / "os/src/app.h").read_text()))[0]))}
UP, DOWN, NEXT, PREV, PLAY, BACK = (k + ",wait:120," for k in ("m", "down", "next", "prev", "play", "back"))
MORE = "down,wait:120,down,wait:120,play,wait:500,expect:screen=11,"
ALARMS = MORE + "next,wait:120," * ENTRY["alarms"] + "play,wait:900,expect:screen=12,"
ALARMS_AGAIN = "play,wait:900,expect:screen=12,"  # from More, where it was left
CLOCK = MORE + "next,wait:120," * ENTRY["clock"] + "play,wait:700,expect:screen=12,"
HOME = BACK * 5 + "expect:screen=0,"
SONG = "play,wait:300,play,wait:300,play,wait:900,expect:screen=100,"
HOLD_BACK = "ladder:560,wait:1300,ladder:837,wait:200,"
HOLD_PLAY = "playflag:1300,wait:1500,"
OFF = "power,wait:300,play,wait:9000,"  # the last wait never ends: the player is off
OVER = "wait:3600,expect:rings=0,"
LATER = "m,wait:200,expect:text=Rings again$,"
# At 6:59:50 or so; the alarm is at 7:00
SEVEN = "2026-12-29 06:59:55"           # a Tuesday
RINGS = "wait:300,expect:rings=0,until:clock=07:00,wait:900,expect:rings=1,"  # by its own minute: it stands while an alarm is written, which costs the second that has begun
ONE = ("/Music/A", "one.wav")
REGISTERS = str(3 | (moment(SEVEN) // 1440 & 15) << 2 | 64)  # CLOCK_BITS for that day
FULL = "until:clock=07:00,"             # from the full minute on
SOUNDS = "expect:rings=1,expect:aloud,expect:amp=1,"
FIRST = "expect:playing=0," + SOUNDS    # a tune, and no song


def days():
    """The right minute of the right day"""
    every = {"ALM": alm(wake("7:00", EVERY))}
    for name, now, at in (("midnight", "2026-12-31 23:59:55", "0:00"), ("a minute before", "2026-12-31 23:58:55", "23:59"), ("noon", "2027-02-28 11:59:55", "12:00"), ("a leap day", "2028-02-28 23:59:55", "0:00"), ("the end of the century", "2099-12-31 23:58:55", "23:59")):
        for often, week in ("every day", EVERY), ("once", 0):
            check(f"it rings, {often}: {name}", "wait:300,expect:rings=0,wait:2600,expect:rings=1," + HOLD_BACK + OVER + f"expect:armed={int(bool(week))}", now, look=says(a0_on=int(bool(week))), ALM=alm(wake(at, week, day=0 if week else (moment(now) + 1) // 1440)))
    for name, week in ("Mon to Fri", WEEKDAYS), ("the weekend", SAT | SUN), ("Wednesday", WED):
        steps = ""
        for i in range(8):  # 21 December 2026 is a Monday
            on = week >> i % 7 & 1
            steps += f"clock:2026-12-{21 + i} 06:59:57,wait:4500,expect:rings={on},expect:armed=1," + (HOLD_BACK + OVER if on else "wait:3600,expect:rings=0,")
        check(name + ", one day after the other", steps, "2026-12-20 22:00:00", ALM=alm(wake("7:00", week)))
    wakes = "until:rings=1,until:clock=07:00,wait:900," + SOUNDS
    check("a week goes by while it is off", OFF + "off:90000," * 5 + wakes + "expect:date=2027-01-02", "2026-12-28 10:00:00", ALM=alm(wake("7:00", SAT)))
    check("set by hand, and it rings the next day", ALARMS + PLAY + HOME + OFF + "off:90000," + wakes + "expect:date=2026-12-30," + HOLD_BACK + OVER + "expect:armed=0", "2026-12-29 19:05:10", look=says(a0_on=0))
    check("set for the minute that is now: tomorrow", ALARMS + PLAY + "wait:3000,expect:rings=0,expect:armed=1," + BACK + "expect:text=Wed$," + HOME + OFF + "off:90000," + wakes + "expect:date=2026-12-30", "2026-12-29 07:00:15")
    check("set for the next minute, and the page is still open", ALARMS + PLAY + "expect:text=In 1 min$,until:clock=07:00,wait:900," + SOUNDS + "expect:text=Any button: later$," + HOLD_BACK + OVER + "expect:screen=12,expect:text=First light$,expect:text=Alarms$", "2026-12-29 06:59:20")
    check("one that is not for today, and a new start in its minute", "wait:3000,expect:rings=0,reset,wait:4000,expect:rings=0,expect:screen=0,expect:light", "2027-01-02 06:59:55", ALM=alm(wake("7:00", WEEKDAYS)))
    check("one that is not for today, and somebody switches the player on in its minute", "expect:rings=0,expect:screen=0,expect:light", "2027-01-02 06:59:01" + chip("2027-01-04 07:00"), WOKEN="0x12", ALM=alm(wake("7:00", WEEKDAYS)))
    check("no sign from the chip", RINGS + HOLD_BACK + OVER + "expect:armed=1," + OFF + "off:90000," + wakes + HOLD_BACK + OVER, SEVEN, SIGNLESS="1", **every)
    for tune, name in enumerate("First light,Nocturne,Orbit,Bells,Rising,Beeps".split(",")):
        check(f"a tune for a minute, and no gap: {name}", FULL + f"wait:1500,expect:text={name}$," + SOUNDS + "wait:58000,expect:rings=1,expect:amp=1,gaps:0", SEVEN, DRAW="14000", ALM=alm(wake("7:00", EVERY, tune=tune)))


def silent():
    """It is never silent: whatever is wrong with the song, First light is there within a second"""
    def rung(song, **more): return {"ALM": alm(wake("7:00", WEEKDAYS, song=1, **more), songs=[song])}
    for store, where in ("card", "/Music/A"), ("own", "1:/Music/A"):
        check(f"a song rings: {store}", FULL + "wait:1000,expect:playing=1,expect:text=one$,expect:notext=Can't," + SOUNDS + "wait:20000,expect:playing=1," + SOUNDS + HOLD_BACK + "expect:text=Good morning$," + OVER + "expect:screen=0,expect:quiet,expect:armed=1", SEVEN,
              look=says(a0_lost=0), **rung((where, "one.wav")))
    check("a short song begins again", FULL + "wait:14000,expect:playing=1," + SOUNDS + "wait:9000,expect:playing=1," + SOUNDS + HOLD_PLAY + OVER, SEVEN, look=says(a0_lost=0), **rung(("/Music/A", "two.wav")))
    for why, name, lost in (("damaged", "broken.mp3", 1), ("empty", "empty.mp3", 1), ("gone", "nothing.mp3", 0), ("of an unknown kind", "what.xyz", 1)):
        check(f"the song is {why}", FULL + "wait:1000,expect:text=Can't play file$," + FIRST + "wait:60000," + FIRST + HOLD_BACK + OVER + "wait:4000," + ALARMS.replace("down,wait:120,down,wait:120,", DOWN * 2) + "expect:text=Song missing$", SEVEN,
              look=says(a0_lost=lost), **rung(("/Music/B", name)))
    check("the song is silence, or so soft that nobody hears it", FULL + "wait:7500,expect:text=Can't play file$," + FIRST, SEVEN, **rung(("/Music/B", "silent.wav")))
    check("the card is out", "cardout,wait:300," + FULL + "wait:1000,expect:text=Card removed$," + FIRST + "wait:30000," + FIRST + HOLD_BACK + OVER, SEVEN, look=says(a0_lost=0), **rung(ONE))
    check("the card goes while its song plays", FULL + "wait:3000,expect:playing=1,cardout,wait:4000,expect:text=Card removed$," + FIRST + "wait:30000," + FIRST + HOLD_BACK + OVER, SEVEN, look=says(a0_lost=0), **rung(ONE))
    for ms in 5, 20, 60, 200:
        check(f"the card answers slowly: {ms} ms each time", f"set:SECTOR={ms * 1000}," + FULL + "wait:1100," + SOUNDS + "wait:30000," + SOUNDS + HOLD_BACK + OVER, SEVEN, look=says(a0_lost=0), **rung(ONE))
    check("..and the alarms themselves are on it", "set:SECTOR=100000," + FULL + "wait:1100," + SOUNDS + "expect:text=Slow card$," + HOLD_BACK + OVER, SEVEN, STORE="card", look=says(a0_lost=0), **rung(ONE))
    def unwritten(img): return "" if told(img) is None else "a file was written"
    check("the file of the alarms is gone: as the clock knows it", "expect:rings=0," + FULL + "wait:1000," + FIRST + HOLD_BACK + OVER + "expect:armed=1", SEVEN + " 06:59 " + REGISTERS, look=unwritten)
    check("..one for a single day, and the player is off", "expect:armed=1," + OFF + "off:300000,until:rings=1,until:clock=07:00,wait:2000,expect:loud<180," + FIRST + HOLD_BACK + OVER + "expect:armed=0," + ALARMS + "expect:text=No alarm$," + BACK * 2,
          "2026-12-29 06:55:00" + chip("2026-12-29 07:00", 0, 18), look=unwritten)
    check("..the list has it, and it is written once somebody has changed something", ALARMS + "expect:text=7:00$,expect:text=Wed$,expect:text=Off$," + BACK + ALARMS_AGAIN + PLAY + "wait:1500,expect:armed=0," + BACK,
          "2026-12-29 19:05:10" + chip("2026-12-30 07:00", 0, 18), look=says(n=1, a0_at=420, a0_on=0, a0_days=0, a0_vol=18))


def chosen_then(name):
    """"Play all" begins its first song when the list is there. If an alarm comes before that it rings with its own tune, and nothing else is heard"""
    def sounds(ms, goes_on):
        steps = MORE + "play,wait:6000," + PLAY + "wait:900," + PLAY + f"wait:900,expect:text=Play all$,wait:{ms},play,until:clock=07:00,wait:1500," + SOUNDS + "expect:playing=0," + HOLD_BACK + OVER + f"expect:playing={goes_on}"
        return run("", steps, "done:", None, {"CLOCK": "2026-12-29 06:59:45", "ALM": alm(wake("7:00", EVERY)), "STORE": "card"})[1]
    before, after = 0, 3000  # the song has begun, and goes on behind the alarm; the alarm was first
    while after - before > 1:
        half = (before + after) // 2
        if not sounds(half, 1):
            before = half
        elif wrong := sounds(half, 0):
            return name, f"{half} ms: {wrong}"
        else:
            after = half
    return name, "" if before and after < 3000 else "the moment was not found"


def clashes():
    """Two alarms, and an alarm whose time comes otherwise than by the clock going on"""
    def two(a, b, **more): return {"ALM": alm(wake("7:00", **a), wake("7:01" if more.get("next") else more.get("at", "7:00"), **b))}
    every, once, tomorrow = {"days": EVERY}, {"day": moment("2026-12-29 00:00") // 1440}, "expect:armed=1,expect:alarm=06:59:02"
    check("two at the same minute ring once", FULL + "wait:2000," + SOUNDS + HOLD_BACK + "expect:text=The alarm is off$," + OVER + "wait:120000,expect:rings=0," + tomorrow, SEVEN, look=says(a0_on=1, a1_on=0), **two(every, once))
    check("what says that it is off tells the next one of the same day", FULL + "wait:2000," + HOLD_BACK + "expect:text=Good morning$,expect:text=Next alarm$,expect:text=9:30 pm$,expect:notext=The alarm is off," + OVER, SEVEN, **{"HOURS": None}, **two(every, once, at="21:30"))
    check("two at the same minute, later: one comes again", FULL + "wait:2000," + LATER + OVER + "clock:2026-12-29 07:08:50,until:rings=1,wait:60," + SOUNDS + HOLD_BACK + OVER + "expect:armed=0", SEVEN, look=says(a0_on=0, a1_on=0, a0_later=0, a1_later=0), **two(once, once))
    check("one comes while another one rings: the answer is for both", FULL + "wait:90000," + SOUNDS + HOLD_BACK + OVER + "wait:60000,expect:rings=0," + tomorrow, SEVEN, look=says(a0_on=1, a1_on=0), **two(every, once, next=1))
    check("one comes while another one is put off: it rings by itself, and its answer is for both", FULL + "wait:2000," + LATER + OVER + "wait:90000,expect:rings=0,clock:2026-12-29 07:04:55,until:clock=07:05,wait:900," + SOUNDS + HOLD_BACK + OVER
          + "clock:2026-12-29 07:07:50,wait:20000,expect:rings=0," + tomorrow, SEVEN, look=says(a0_on=1, a0_later=0, a1_on=0), **two(every, once, at="7:05"))
    check("..and put off, too: both come again together", FULL + "wait:2000," + LATER + OVER + "clock:2026-12-29 07:04:55,until:rings=1,wait:1600," + LATER + "expect:text=7:13$," + OVER + "clock:2026-12-29 07:07:50,wait:20000,expect:rings=0,clock:2026-12-29 07:12:55,until:rings=1,wait:60," + SOUNDS, SEVEN,
          **two(every, once, at="7:05"))
    submit('"Play all", and an alarm before its first song has begun', chosen_then)
    for k in "m", "down", "prev", "next", "play", "back", "volup", "voldn", "fwd", "power":
        check(f"any button: later, and it says when: {k}", FULL + f"wait:2000,{k},wait:200," + ("expect:text=Rings again$,expect:text=7:08$," + OVER + "expect:alarm=07:07:02" if k != "power" else SOUNDS), SEVEN, **two(every, every))
    # the clock is set, by the Clock itself: Play, up (an hour), Play, Play
    hour = CLOCK + PLAY + "{}" + PLAY + PLAY + "wait:500,"
    check("the clock is set past an alarm: silence, and nothing is missed", hour.format(UP) + "wait:3000,expect:rings=0,expect:notext=Missed,expect:clock=07:5," + tomorrow + ",wait:3000," + HOME + "reset,wait:4000,expect:screen=0", "2026-12-29 06:55:10", look=says(a0_on=1, a1_on=1, missed=0), **two(every, once, next=1))
    check("the clock is set back: it rings again", hour.format(DOWN) + "expect:armed=1,expect:alarm=06:59:02,clock:2026-12-29 06:59:55,until:rings=1,wait:60," + SOUNDS, "2026-12-29 07:30:10", **two(every, every))
    check("the clock is set while one is put off: it waits as long once more", FULL + "wait:2000," + LATER + OVER + hour.format(UP) + "expect:clock=08:00,expect:alarm=08:07:02,wait:380000,expect:rings=0,until:clock=08:08,wait:1000," + SOUNDS, SEVEN, **two(every, every))
    check("the date is set past a day that is left out", CLOCK + PLAY * 2 + DOWN * 9 + PLAY + "wait:500,expect:date=2026-12-20,expect:armed=1,expect:alarm=06:59:02,clock:2026-12-21 06:59:55,until:rings=1,wait:60," + SOUNDS, "2026-12-29 07:30:10",
          ALM=alm(wake("7:00", EVERY, day=moment("2026-12-30 00:00") // 1440)))
    # a day that is left out is that day alone: the ones before it ring
    before_it = CLOCK + PLAY * 2 + DOWN * 2 + PLAY + "wait:500,expect:date=2026-12-27," + HOME + "".join(f"clock:{day} 06:59:55,until:rings=1,until:clock=07:00,wait:1500," + SOUNDS + HOLD_BACK + OVER for day in ("2026-12-28", "2026-12-29"))
    check("the date is set back by two days, and tomorrow was left out", before_it + "clock:2026-12-30 06:59:55,wait:20000,expect:rings=0,clock:2026-12-31 06:59:55,until:rings=1", "2026-12-29 07:30:10",
          ALM=alm(wake("7:00", EVERY, day=moment("2026-12-30 00:00") // 1440), next=moment("2026-12-31 07:00")))
    check("..and nothing can be saved", "battery:650," + before_it + "expect:armed=1", "2026-12-29 07:30:10", SHUT="1", ALM=alm(wake("7:00", EVERY, day=moment("2026-12-30 00:00") // 1440), next=moment("2026-12-31 07:00")))
    check("12 or 24 hours: that changes nothing", CLOCK + PLAY + NEXT * 2 + "expect:text=24 hours$," + DOWN + "expect:text=12 hours$," + PLAY + PLAY + "wait:300," + HOME + "expect:armed=1,expect:alarm=12:59:02,clock:2026-12-29 12:59:55,until:clock=13:00,wait:900," + SOUNDS + "expect:text=1:00$",
          "2026-12-29 07:30:10", ALM=alm(wake("13:00", EVERY)))
    check("another day is left out", "expect:armed=1," + FULL + "wait:3000,expect:rings=0,expect:alarm=06:59:02," + OFF + "off:90000,until:clock=07:00,wait:500,expect:rings=1,expect:date=2026-12-30", SEVEN, ALM=alm(wake("7:00", EVERY, day=moment("2026-12-29 00:00") // 1440)))
    # off at the time
    for secs, then in ((25500, "expect:rings=1,wait:1500," + SOUNDS), (30000, "expect:rings=0,expect:screen=12,expect:text=Missed$,expect:text=7:00$,reset,wait:4000,expect:text=Missed$,play,wait:400,expect:screen=0,reset,wait:4000,expect:screen=0,expect:notext=Missed")):
        for name, first in ("every day", every), ("once", {"day": moment("2026-12-30 00:00") // 1440}):
            check(f"the player was off at the time, {(secs - 25200) // 60} minutes ago: {name}", OFF + f"off:{secs},wait:4000," + then, "2026-12-29 23:59:50", NOWAKE="1", **({} if "Missed" not in then else {"look": says(a0_on=int(name[0] == "e"), missed=0)}),
                  ALM=alm(wake("7:00", **first)))


def rises(_):
    """The figures of the time have been brighter in each of these pictures than in the one before, and hardly to be seen in the first"""
    light = [sum((D / f"dawn{i}.ppm").read_bytes()[-128 * 160 * 3:][20 * 384:64 * 384]) for i in range(24)]
    return "" if light[0] * 2 < light[-1] and all(a < b for a, b in zip(light, light[1:])) else str(light)


def nobody():
    """Nobody is there, or the player is off"""
    every = {"ALM": alm(wake("7:00", EVERY, rest=5))}
    again = "wait:185000,expect:rings=0,expect:armed=1,"
    check("nobody there: three times, then it says so until somebody has seen it", FULL + "wait:2000," + SOUNDS + again + "until:clock=07:08,wait:1000," + SOUNDS + again + "until:clock=07:16,wait:1000," + SOUNDS + again + "expect:screen=12,expect:text=Missed$,expect:text=7:00$,expect:alarm=06:59:02,"
          "m,wait:300,m,wait:500,expect:screen=0", SEVEN, look=says(missed=0, naps=0, a0_on=1), OFFSECS="0", **every)
    check("nobody there twice, and then it is switched off: the next one comes three times as well", FULL + "wait:2000," + again + "until:clock=07:08,wait:1000," + again + "back,wait:300," + ALARMS + "expect:text=Until 7:16$," + PLAY + "wait:1500," + HOME
          + "clock:2026-12-29 08:59:58,until:rings=1,wait:1000," + again + "expect:alarm=09:07:02,until:clock=09:08,wait:1000," + SOUNDS + again + "expect:alarm=09:15:02,until:clock=09:16,wait:1000," + SOUNDS + again + "expect:text=Missed$,expect:text=9:00$", SEVEN,
          OFFSECS="0", ALM=alm(wake("7:00", EVERY, rest=5), wake("9:00", EVERY, rest=5)))
    longer = "wait:216000,expect:rings=0,expect:armed=1,"  # it is one that fades in
    check("nobody there, and no file can be kept: that ends as well", FULL + "wait:2000," + SOUNDS + longer + "clock:2026-12-29 07:11:57,until:rings=1,wait:1000," + SOUNDS + longer + "clock:2026-12-29 07:23:57,until:rings=1,wait:1000," + SOUNDS + "wait:216000,expect:rings=0,expect:text=Missed$,"
          "clock:2026-12-29 07:35:57,wait:9000,expect:rings=0,expect:text=Missed$", SEVEN + " 06:59 " + REGISTERS, OFFSECS="0", STORE="none")
    wakes = "until:rings=1,wait:62000,"
    check("switched on by it, dark before that: the light rises, then the sound", OFF + "off:90000,wait:1500,expect:rings=1,expect:clock=06:59,expect:light,expect:glow<3,expect:quiet,wait:30000,expect:glow>3,expect:quiet,until:clock=07:00,wait:1000,expect:glow>8," + SOUNDS + HOLD_BACK + OVER + "wait:3000,expect:screen=0,expect:light",
          "2026-12-29 23:00:00", **every)
    check("nobody there, switched on by it: off again until it comes again, and it says so at last", OFF + "off:90000," + wakes + "wait:200000,off:900," + wakes + "wait:200000,off:900," + wakes + "wait:200000,off:900,wait:4000,expect:rings=0,expect:text=Missed$", "2026-12-29 23:00:00", **every)
    check("switched on by it, later: off until then", OFF + "off:90000," + wakes + LATER + "wait:9000,off:900,until:rings=1,wait:62000,expect:clock=07:0," + SOUNDS + HOLD_BACK + OVER + "wait:5000,expect:screen=0", "2026-12-29 23:00:00", **every)
    check("it is held while the light rises: this day is left out", OFF + "off:90000,until:rings=1,wait:9000,expect:clock=06:59," + HOLD_BACK + "expect:text=The alarm is off$," + OVER + "wait:70000,expect:rings=0,expect:armed=1," + OFF + "off:90000,until:rings=1,expect:date=2026-12-31", "2026-12-29 23:00:00", look=says(a0_on=1), **every)
    check("a button while the light rises: only light", OFF + "off:90000,until:rings=1,wait:9000,m,wait:300,expect:notext=Rings again,until:clock=07:00,wait:1000," + SOUNDS, "2026-12-29 23:00:00", **every)
    check("..and the page comes out of the dark as evenly", OFF + "off:90000,until:rings=1," + "".join(f"shot:{D}/dawn{i}.ppm,wait:500," for i in range(24)), "2026-12-29 23:00:00", look=rises, **every)
    # a button that is down all the time, as under a pillow or in a bag, has nothing to say until it was let go
    night, goes_on = "2026-12-28 23:00:00", "expect:clock=07:00," + SOUNDS + "wait:20000," + SOUNDS
    for name, raw in ("Back", 560), ("M", 300), ("down", 400):
        check(f"{name} is down all night: it rings", f"ladder:{raw},wait:3000,clock:2026-12-29 06:59:55,wait:15000," + goes_on, night, **every)
    check("..and when it has been let go, it is a button like any other", "ladder:560,wait:3000,clock:2026-12-29 06:59:55,wait:15000," + goes_on + "ladder:837,wait:500," + HOLD_BACK + OVER + "expect:armed=1", night, **every)
    check("..it was down before the light rose", "wait:200000,expect:dark,clock:2026-12-29 06:58:50,ladder:560,wait:85000," + goes_on, night, **every)
    check("..the player was off", OFF + "off:90000,ladder:560,wait:70000," + goes_on, night, **every)
    check("a weekend goes by while it is off", OFF + "off:90000,off:90000,off:90000,until:rings=1,expect:date=2026-12-28", "2026-12-25 23:00:00", ALM=alm(wake("7:00", WEEKDAYS)))
    check("the light is out", "wait:70000,expect:dark,wait:5000,expect:rings=1,expect:clock=06:59,expect:light,expect:glow<3,until:clock=07:00,wait:1500," + SOUNDS + LATER, "2026-12-29 06:57:44", **every)
    check("..while a song plays: it rings at the full minute", SONG + "wait:70000,expect:dark,expect:playing=1,wait:6000,expect:rings=0,wait:60000,expect:clock=07:00,expect:rings=1," + SOUNDS + HOLD_BACK + OVER + "wait:1000,expect:playing=1", "2026-12-29 06:57:40", **every)


def busy():
    """Whatever else is going on, it rings, and that goes on afterwards"""
    every, comes = {"ALM": alm(wake("7:00", EVERY))}, "clock:2026-12-29 06:59:58,until:rings=1,wait:1700," + SOUNDS
    song, card = {"ALM": alm(wake("7:00", EVERY, song=1), songs=[("/Music/B", "three.mp3")])}, "expect:text=three$,expect:playing=1,"
    off, later = HOLD_BACK + OVER, LATER + OVER
    day = "2026-12-28 09:00:00"
    # music
    check("music goes on after the answer", SONG + comes + off + "wait:900,expect:playing=1,expect:speaker,expect:text=one$", day, **every)
    high = "Ễ and no other one so high.wav"  # its first letter stands out above the line
    check("a long name moves along, and nothing of a high letter stays behind", FULL + "wait:12000,expect:playing=1,expect:text=" + high[:-4] + "$," + SOUNDS, SEVEN, STORE="card", HIGH=high, ALM=alm(wake("7:00", EVERY, song=1), songs=[("/Music/B", high)]))
    check("music goes on after an alarm with another song, and from where it was", SONG + "wait:9000," + comes + card + later + "wait:1500,expect:playing=1,expect:speaker,expect:text=one$,expect:text=0:1", day, **song)
    check("music on the speaker, nobody there: silence", SONG + comes + "wait:190000,expect:rings=0,expect:quiet", day, **every)
    check("music in headphones goes on in any case", "ladder:660,wait:500," + SONG + comes + "wait:190000,expect:rings=0,expect:playing=1,expect:amp=0", day, **every)
    check("music in headphones that are gone afterwards", "ladder:660,wait:500," + SONG + comes + "ladder:837,wait:1000," + later + "expect:quiet,expect:amp=0", day, **every)
    check("music that is paused stays so, and its place", SONG + "wait:9000,play,wait:300,expect:quiet," + comes + card + off + "wait:900,expect:quiet,expect:playing=0," + DOWN + "play,wait:1500,expect:text=one$,expect:text=0:1", day, **song)
    check("music that is paused, and a new start while the song of the alarm plays", SONG + "wait:9000,play,wait:300," + BACK * 3 + comes + card + "wait:9000,reset,wait:4000,expect:rings=1,wait:1500," + SOUNDS + off + "play,wait:1500,expect:text=one$,expect:text=0:1", day, **song)
    check("music in Bluetooth headphones", "next,play,wait:4500,expect:bt=5," + BACK + PREV + SONG + comes + off + "wait:500,expect:headphones,expect:amp=0", day, BTPAIRED="1", **song)
    check("Bluetooth headphones lost while it rings", "next,play,wait:4500,expect:bt=5," + BACK + comes + "btaway:1,wait:5000," + SOUNDS + "wait:32000," + SOUNDS, day, BTPAIRED="1", **song)
    check("a button of the headphones", "next,play,wait:4500,expect:bt=5," + BACK + comes + "btkey:44,wait:300,expect:text=Rings again$," + OVER + "expect:bt=5,expect:amp=0", day, BTPAIRED="1", **every)
    # its own volume
    check("its own volume, and the player's afterwards", "voldn,wait:200," * 14 + "wait:2000,expect:loud<65,clock:2026-12-29 06:59:58,until:clock=07:00,wait:2000,expect:loud>250,wait:20000,expect:loud>250," + off + "expect:loud<65", day, ALM=alm(wake("7:00", EVERY, vol=30)))
    check("quiet", FULL + "wait:2000," + SOUNDS + "expect:loud>80,expect:loud<100", SEVEN, ALM=alm(wake("7:00", EVERY, vol=5)))
    for secs, n in (30, 1), (60, 2), (180, 3):
        check(f"it rises for {secs} seconds", FULL + f"wait:800,expect:loud<100,wait:{secs * 500},expect:loud>140,expect:loud<180,wait:{secs * 500},expect:loud>210,expect:loud<224" + ",wait:1000," + SOUNDS, SEVEN, ALM=alm(wake("7:00", EVERY, rise=n)))
    check("in headphones: on the loudspeaker, too, but never too loud for the ears", "ladder:660,wait:500," + FULL + "wait:2000," + SOUNDS + "expect:loud>150,expect:loud<177," + HOLD_PLAY + OVER + "expect:amp=0", SEVEN, ALM=alm(wake("7:00", EVERY, vol=30)))
    check("in headphones, with the lowest limit", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["limit"] + PLAY * 3 + "expect:text=15$," + BACK * 2 + "ladder:660,wait:500," + comes + "expect:loud>150,expect:loud<160", day, ALM=alm(wake("7:00", EVERY, vol=30)))
    check("headphones pulled out while it rings", "ladder:660,wait:500," + comes + "ladder:837,wait:5000," + SOUNDS, day, **song)
    # the radio
    radio = "ladder:700,wait:300," + NEXT * 4 + "play,wait:4500,expect:screen=10,expect:air=3,expect:khz=88300,"
    check("the radio goes on", radio + comes + "expect:air=0," + later + "wait:2500,expect:air=3,expect:khz=88300,expect:wired", day, **every)
    check("the radio, paused, stays so", radio + "play,wait:300,expect:air=0," + comes + later + "wait:500,expect:air=0,expect:quiet", day, **every)
    check("the radio, and an alarm with a song", radio + comes + card + HOLD_PLAY + OVER + "wait:4500,expect:screen=10,expect:air=3,expect:khz=88300,expect:wired", day, **song)
    # headphones that were gone before: what went on unheard, or waits for them, is not to begin on the speaker afterwards, however long ago that was
    gone = "ladder:837,wait:15000,"
    check("the radio, its headphones gone before", radio + gone + comes + later + "wait:2500,expect:quiet,wait:9000,expect:quiet", day, **every)
    plays_on = NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["guard"] + PLAY + "wait:300," + BACK * 2 + PREV * 5
    check("music plays on unheard, its headphones gone before", "ladder:660,wait:500," + plays_on + SONG + gone + "expect:playing=1,expect:amp=0," + comes + later + "wait:2500,expect:quiet,wait:9000,expect:quiet", day, **every)
    check("..and they are put in again while it rings", "ladder:660,wait:500," + plays_on + SONG + gone + comes + "ladder:660,wait:900," + later + "wait:2500,expect:playing=1,expect:wired", day, **every)
    check("the plug has just come out: it rings, and again after the rest", "ladder:660,wait:500," + SONG + "clock:2026-12-29 06:59:57,wait:1500,ladder:837,until:rings=1,wait:1700," + SOUNDS + later + "wait:2500,expect:quiet,"
          "until:clock=07:08,wait:1000," + SOUNDS, day, **every)
    check("..and then somebody presses Play", "ladder:660,wait:500," + plays_on + SONG + gone + comes + later + "wait:2500,expect:quiet," + BACK * 3 + "play,wait:2500,expect:speaker", day, **every)
    # its headphones were lost, and come back: then it would go on, as if Play had been pressed. But that is no answer
    phones = {"BTPAIRED": "1", **every}
    away = NEXT + "play,wait:4500,expect:bt=5," + BACK + "ladder:700,wait:300," + NEXT * 3 + "play,wait:6000,expect:air=3,ladder:837,wait:900,btaway:1,wait:4000,expect:air=0," + comes + "btaway:0,until:bt=5,wait:1500,"
    check("headphones that were lost come back while it rings: nobody has pressed a button", away + "expect:notext=Rings again," + SOUNDS + "wait:900," + later + "wait:500,expect:air=0", day, **phones)
    check("..but a button of theirs is one", away + "btkey:44,wait:400,expect:text=Rings again$," + OVER, day, **phones)
    def tape(img):
        m = Mp3(subprocess.run(["mtype", "-i", str(Path(img).parent / "card.img"), "::/REC/WAVE 88.MP3"], capture_output=True).stdout, D, "nothing")
        return "" if m.says and m.secs > 5 else str(m)
    check("the radio is being recorded: that is saved, and the radio goes on", radio + "until:text=WAVE 88$," + UP + DOWN + "play,wait:6000,expect:text=0:05$," + comes + later + "wait:4000,expect:screen=10,expect:air=3,expect:wired", day, look=tape, STORE="card", **every)
    # programs
    for name, i in ENTRY.items():
        files = name in ("photos", "videos")  # there is nothing for these: a list says so, and from a list the way leads to Home
        check(f"a program is open: {name}", MORE + "next,wait:120," * i + f"play,wait:2500,expect:screen={1 if files else 12}," + comes + later + f"wait:1500,expect:screen={0 if files else 12}", day, **every)
    check("a program is open: this player", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["about"] + "play,wait:2500,expect:screen=12,expect:text=Battery$," + comes + later + "wait:1500,expect:screen=12,expect:text=Battery$", day, **every)
    book = MORE + "next,wait:120," * ENTRY["books"] + "play,wait:400,play,wait:400,expect:screen=12,"
    check("a program is open, and where one was in it", book + comes + later + "wait:500,expect:screen=12,expect:text=\u034fOnce upon$", day, **every)
    filed = MORE + "next,wait:120," * ENTRY["files"] + "play,wait:900,expect:screen=12," + ("play,wait:900," * 3) + "expect:text=\u034fOnce upon$,"
    check("a book that was opened in Files: there it is again, and then Files", filed + comes + off + "wait:900,expect:screen=12,expect:text=\u034fOnce upon$,texts,back,wait:900,expect:screen=12,expect:text=Books$,expect:text=a.txt$", day, STORE="card", **every)
    check("..nobody there: that is told, and then comes Home", filed + comes + "wait:190000,expect:rings=0,clock:2026-12-29 07:08:01,until:rings=1,wait:190000,expect:rings=0,clock:2026-12-29 07:17:01,until:rings=1,wait:190000,expect:rings=0,expect:text=Missed$,play,wait:900,expect:screen=0", day, STORE="card", **every)
    check("Alarms itself is open", ALARMS + comes + later + "wait:500,expect:screen=12,expect:text=Until 7:08$", day, **every)
    check("..with am and pm", ALARMS + comes + "expect:text=7:00$,expect:text=am$," + later + "wait:500,expect:screen=12,expect:text=Until 7:08 am$", day, HOURS=None, **every)
    check("the clock is being set", CLOCK + PLAY + "expect:text=Set the time$," + comes + off + "wait:500,expect:screen=12,expect:clock=07:00", day, **every)
    check("a song is chosen for an alarm", ALARMS + NEXT + DOWN * 2 + PLAY + UP + PLAY + "wait:900,expect:text=Choose a song$," + comes + off + "wait:500,expect:rings=0", day, **every)
    check("a song is chosen for an alarm when one with a song comes: that alarm is open again", ALARMS + NEXT + DOWN * 2 + PLAY * 2 + "wait:900,expect:text=Choose a song$," + comes + card + off + "wait:500,expect:screen=12,expect:text=three$,expect:text=On Wednesday$," + PLAY * 2 + "wait:900,expect:screen=1,expect:text=Choose a song$", day, **song)
    check("the player waits for the cable: that ends", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["usb"] + "play,wait:1000,expect:text=Plug it in$," + comes + later, day, **every)
    check("a song is tried for an alarm", ALARMS + NEXT + DOWN * 2 + PLAY + UP + PLAY + "wait:2500,play,wait:600,play,wait:2500,expect:text=Alarm sound$,expect:playing=1," + comes + later + "wait:900,expect:screen=12,expect:quiet," + HOME + "expect:quiet", day, **every)
    check("Alarms are being opened", "clock:2026-12-29 06:59:57," + ALARMS.replace("expect:screen=12,", "") + "until:rings=1,wait:1700," + SOUNDS + later + "wait:500,expect:screen=12", day, **every)

    # the recorder
    def memos(n, least):
        def look(img):
            card = str(Path(img).parent / "own.img")
            m = [Memo(subprocess.run(["mtype", "-i", card, f"::/REC/MEMO{i:04}.WAV"], capture_output=True).stdout) for i in range(1, 5)]
            ok = all(x.whole and len(x.parts) == 1 for x in m[:n]) and not any(x.secs for x in m[n:]) and m[0].secs > least
            return "" if ok else "; ".join(map(str, m))
        return look
    def coded(img):
        card = str(Path(img).parent / "own.img")
        m = [Mp3(subprocess.run(["mtype", "-i", card, f"::/REC/MEMO{i:04}.MP3"], capture_output=True).stdout, D, "nothing") for i in (1, 2)]
        return "" if all(x.says and x.secs > 5 for x in m) else "; ".join(map(str, m))
    rec = "down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12,play,wait:6000,expect:screen=4,"
    own = {"STORE": "own", "MIC": "1", "QUALITY": "2", **every}  # as WAV
    check("a recording is saved, and goes on in a second one", rec + comes + later + "wait:6000,expect:screen=4,back,wait:900", day, look=memos(2, 5), **own)
    check("the same as MP3", rec + comes + later + "wait:6000,expect:screen=4,back,wait:900", day, look=coded, STORE="own", MIC="2", **every)
    check("a recording, nobody there: half a minute, no more", rec + comes + "wait:37000,expect:rings=0,expect:screen=4,wait:9000,back,wait:900", day, look=memos(2, 5), **own)
    check("the recorder without a recording", "down,wait:120,down,wait:120," + RECORDER + "wait:900,expect:screen=12," + comes + later + "wait:500,expect:screen=12", day, **own)
    check("..and Play, held for so long that the page would go meanwhile, does not record there", "down,wait:120,down,wait:120," + RECORDER
          + "wait:900,expect:screen=12," + comes + LATER + "wait:1500,playflag:1800,wait:2500,expect:screen=12,expect:app=4", day, **own)
    # locked, in the dark, on the way out
    lock = "power,wait:300," + DOWN + "play,wait:500,expect:text=Hold \ue001 to unlock$,wait:4000,"
    check("buttons are locked, and are again afterwards", lock + comes + later + "m,wait:300,expect:text=Hold \ue001 to unlock$", day, **every)
    check("locked: Back held ends it", lock + comes + off + "m,wait:200,expect:text=Hold \ue001 to unlock$", day, **every)
    check("the power menu is open", "power,wait:300," + comes + later, day, **every)
    check("the minute before: the page promises nothing that a button does not do yet", OFF + "off:900,until:rings=1,wait:3000,expect:text=Hold \ue001 Off$,expect:notext=Any button: later,m,wait:500,expect:rings=1,expect:quiet,"
          "until:clock=07:00,wait:2500,expect:text=Any button: later$," + SOUNDS, "2026-12-29 06:50:44", **every)
    check("just after switching off", OFF + "off:900,until:rings=1,until:clock=07:00,wait:900," + SOUNDS, "2026-12-29 06:59:44", **every)
    for signless in {}, {"SIGNLESS": "1"}:
        check("in the middle of switching off" + ", without a sign" * bool(signless), "clock:2026-12-29 06:58:55,power,wait:300,play,wait:9000,off:5,until:clock=07:00,wait:900," + SOUNDS, day, **signless, **every)
        check("on USB power, only seemingly off" + ", without a sign" * bool(signless), "usb:1," + OFF + "off:90000,until:rings=1,until:clock=07:00,wait:900," + SOUNDS + off, "2026-12-28 23:00:00", **signless, **every)
        check("off, on the battery" + ", without a sign" * bool(signless), OFF + "off:90000,until:rings=1,until:clock=07:00,wait:900," + SOUNDS + off, "2026-12-28 23:00:00", **({"SIGNLESS": "1", "NOWAKE": ""} if signless else {}), **every) if not signless else None
    check("the sleep timer ends meanwhile", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["sleep"] + "play,wait:300,expect:on=15 min$,back,wait:300,back,wait:300,wait:880000,clock:2026-12-29 06:59:58,wait:44000," + SOUNDS + LATER + "wait:9000,off:900,until:rings=1", day, OFFSECS="0", **every)
    # starts
    for held in HOLD_BACK, HOLD_PLAY:
        check("a new start just after the answer: once is enough" + ", Play" * (held == HOLD_PLAY), FULL + "wait:2000," + held + OVER + "reset,wait:4000,expect:rings=0,expect:screen=0,expect:armed=1", SEVEN, **every)
    check("a new start while it rings: it goes on", FULL + "wait:5000,reset,wait:3000,expect:rings=1,wait:1500," + SOUNDS + off + "expect:armed=1", SEVEN, **song)
    for ms in 100, 500, 900:
        check(f"it comes {ms} ms after a new start has begun", f"clock:2026-12-29 06:59:59,wait:{1000 - ms},reset,wait:5000," + SOUNDS + off + "expect:armed=1", SEVEN, **song)
    check("a new start while it waits: it comes again", FULL + "wait:2000," + later + "reset,wait:4000,expect:rings=0,expect:screen=0,expect:alarm=07:07:02,until:clock=07:08,wait:900," + SOUNDS, SEVEN, **every)
    check("..also if that could not be saved, as the storage had closed; and after that tomorrow's is there", FULL + "wait:2000,shut," + later + "reset,wait:4000,expect:rings=0,expect:screen=0,expect:alarm=07:07:02,until:clock=07:08,wait:900,"
          + FIRST + off + "expect:armed=1,expect:alarm=06:59:02", SEVEN, STORE="own", **every)
    check("..and the start that repairs a closed storage, in the dark, does not lose it either", FULL + "wait:2000,shut," + later + "wait:9000,expect:light,wait:90000,off:900,until:rings=1,until:clock=07:08,wait:900," + FIRST, SEVEN, STORE="own", **every)
    still = f"{(datetime.datetime(2026, 12, 29, 7) - datetime.datetime(2000, 1, 1)).total_seconds():.0f} 1 12 63b02 {int(REGISTERS):x} 0 0 0 0 0"
    check("the clock stands still when it rings: that ends all the same", "expect:rings=1," + HOLD_BACK + "wait:3000," + OVER + "expect:screen=0", RTC=still)
    check("one of the original system does not count", "wait:3000,expect:rings=0,expect:armed=0," + OFF + "off:9,wait:3500,expect:rings=0", "2026-12-29 06:59:55 07:00 0")
    check("Alarms cannot be read: the clock's registers still know it", FULL + "wait:900," + SOUNDS, "2026-12-29 06:58:55 06:59 " + REGISTERS, NOPROGRAM=str(10 + PROGRAM["alarms"]))



def afterwards():
    """Something went wrong, and the next one rings all the same. Without until: where it is dark: that presses a button"""
    def start(now, was, again=1): return {"clock": now + chip(was, again), "WOKEN": "0x10"}  # the clock's chip has just switched it on
    every, first = {"ALM": alm(wake("7:00", EVERY))}, moment("2026-12-29 07:00") // 1440
    late, today = "2026-12-30 06:59:02", "wait:65000," + SOUNDS + HOLD_BACK + OVER
    # the last one could not ring: the player did not start, or the power went while it rang. That was on the 29th, a Tuesday
    for days, now in (1, late), (2, "2026-12-31 06:59:02"), (7, "2027-01-05 06:59:02"):
        check(f"one could not ring {days} days ago, and the clock switches the player on: today's rings", today + "expect:armed=1", look=says(a0_on=1, missed=first * 1440 + 420), **start(now, "2026-12-29 07:00"), **every)
    check("..today's is at nine: off until then", "off:90000,wait:62000,expect:clock=09:00," + SOUNDS, **start(late, "2026-12-29 07:00"), ALM=alm(wake("7:00", TUE), wake("9:00", WED)))
    check("..there is none until Tuesday: off, and then it rings", "off:90000," * 6 + "wait:62000,expect:date=2027-01-05," + SOUNDS, **start(late, "2026-12-29 07:00"), ALM=alm(wake("7:00", TUE)))
    check("..none was missed, as one was left out, and the next is in twelve days", "off:90000," * 12 + "wait:62000,expect:date=2027-01-12," + SOUNDS, look=says(missed=0), **start("2026-12-31 06:59:02", "2027-01-12 07:00"),
          ALM=alm(wake("7:00", TUE, day=first + 7), next=moment("2027-01-12 07:00")))
    check("..it was for a single day: off, and whoever switches the player on is told", "off:30000,wait:4000,expect:text=Missed$,expect:text=7:00$,expect:armed=0,play,wait:900,expect:screen=0", look=says(a0_on=0, missed=0), **start(late, "2026-12-29 07:00", 0),
          ALM=alm(wake("7:00", 0, day=first), next=first * 1440 + 420))
    check("..two at the same minute, one of them for that day: today rings one", today + "wait:70000,expect:rings=0,expect:armed=1,expect:alarm=06:59:02", look=says(a0_on=0, a1_on=1), **start(late, "2026-12-29 07:00"),
          ALM=alm(wake("7:00", 0, day=first), wake("7:00", EVERY), next=first * 1440 + 420))
    check("..two for that day, one 25 minutes ago and one 5: that rings, and both are off", "wait:4000," + SOUNDS + HOLD_BACK + "wait:3600,expect:text=Missed$,play,wait:900,expect:screen=0,expect:armed=0", "2026-12-29 07:25:10" + chip("2026-12-29 07:00", 0),
          look=says(a0_on=0, a1_on=0), ALM=alm(wake("7:00", 0, day=first), wake("7:20", 0, day=first), next=first * 1440 + 420))
    check("..without a file: one that repeats rings today", today + "expect:armed=1", STORE="none", **start(late, "2026-12-29 07:00"))
    check("..one for a single day does not", "off:90000,wait:4000,expect:rings=0,expect:armed=0", STORE="none", **start(late, "2026-12-29 07:00", 0))
    nolist = {"NOPROGRAM": str(10 + PROGRAM["alarms"])}
    check("..and Alarms cannot be read: what repeats rings today", today, **start(late, "2026-12-29 07:00"), **nolist, **every)
    check("Friday's rang without its file, which is there again at the next start: not on Saturday", "wait:900,expect:armed=1,clock:2027-01-02 06:59:50,wait:20000,expect:rings=0,clock:2027-01-04 06:59:50,wait:12000," + SOUNDS, "2027-01-01 12:00:02" + chip("2027-01-02 07:00"),
          ALM=alm(wake("7:00", WEEKDAYS), next=moment("2027-01-01 07:00")))
    # nobody has answered, and the page that says so is still there when the next one comes: on USB power the player never goes off
    alone = FULL + "wait:2000,expect:rings=1,wait:1560000,expect:text=Missed$,expect:rings=0,expect:dark,"  # three times three minutes, and twice eight
    seven = "clock:2026-12-30 06:59:55,wait:9000," + SOUNDS + "expect:text=Any button: later$,"
    check("'Missed' is still on the screen: the next one rings, three times if nobody is there", alone + seven + "wait:1560000,expect:text=Missed$,expect:rings=0,clock:2026-12-31 06:59:55,wait:9000," + SOUNDS, SEVEN, **every)
    unheard, tells = {"ALM": alm(wake("7:00", EVERY), next=moment("2026-12-30 07:00"), missed=moment("2026-12-29 07:00"))}, "2026-12-30 06:50:00" + chip("2026-12-30 07:00")
    check("..since a new start: and after the answer that page is there again", "expect:text=Missed$," + seven + HOLD_BACK + "wait:3600,expect:text=Missed$,play,wait:900,expect:screen=0,expect:armed=1,expect:rings=0", tells, look=says(missed=0), **unheard)
    check("..later: it comes again", "expect:text=Missed$," + seven + LATER + "wait:483000," + SOUNDS, tells, **unheard)
    # what rings (ringapp.c) cannot be read: the signal that is always there
    unread = f"set:NOPROGRAM={10 + PROGRAM['ring']},"
    signal = unread + FULL + "wait:900,expect:aloud,expect:amp=1,"
    silence = "wait:700,expect:quiet,expect:amp=0,expect:rings=0,expect:playing=0,expect:screen=0,expect:armed=1,"
    for name, key in ("Play", "play,"), ("Back, held", HOLD_BACK), ("volume", "volup,"), ("down", "down,"):
        check(f"what rings cannot be read: a signal until a button is pressed: {name}", signal + "wait:60000,expect:aloud," + key + silence + "set:NOPROGRAM=,clock:2026-12-30 06:59:50,wait:12000," + SOUNDS, SEVEN, **every)
    check("..the buttons are locked: any of them", "power,wait:300," + DOWN + "play,wait:500,expect:text=Hold \ue001 to unlock$,wait:4000,clock:2026-12-29 06:59:55," + signal + "m," + silence, "2026-12-28 23:00:00", **every)
    check("..nobody there: more than six minutes, and the next day it comes again", signal + "wait:380000,expect:aloud,wait:20000," + silence + "clock:2026-12-30 06:59:50,wait:12000,expect:aloud", SEVEN, **every)
    check("..switched on by it in the dark", unread + OFF + "off:90000,wait:9000,expect:aloud,expect:light,play," + silence + "wait:60000,expect:quiet,set:NOPROGRAM=," + OFF + "off:90000,wait:69000,expect:date=2026-12-30," + SOUNDS, "2026-12-28 23:00:00", **every)
    check("..for a single day: then it is off", signal + "play,wait:900,expect:quiet,expect:armed=0", SEVEN, look=says(a0_on=0), ALM=alm(wake("7:00", 0, day=first)))
    day = "2026-12-28 09:00:00"
    check("..the player's own sounds are off", NEXT * 5 + "play,wait:300,expect:screen=6," + DOWN * ROW["sounds"] + PLAY + BACK * 3 + "clock:2026-12-29 06:59:55," + signal, day, **every)
    check("..the volume is at 0", "voldn,wait:120," * 32 + "clock:2026-12-29 06:59:55," + signal + "expect:loud>200", day, **every)
    check("..it was to be quiet", signal + "expect:loud>80,expect:loud<110", SEVEN, ALM=alm(wake("7:00", EVERY, vol=5)))
    check("..headphones are in: no louder than they may be", "ladder:660,wait:500," + signal + "expect:loud>150,expect:loud<177", SEVEN, ALM=alm(wake("7:00", EVERY, vol=30)))
    check("..it is the timer: once, and the alarm stays", CLOCK + NEXT * 3 + DOWN * 5 + PLAY + HOME + unread + "wait:31000,expect:aloud,play," + silence + "wait:9000,expect:quiet,expect:alarm=06:59:02", "2026-12-29 12:00:00", **every)
    check("no program at all can be read: the signal, and the next day again", "set:NOPROGRAM=1," + OFF + ("off:90000,wait:69000,expect:aloud,play,wait:900,expect:quiet," + OFF) * 2 + "off:90000,wait:69000,expect:aloud,expect:date=2026-12-31", "2026-12-28 23:00:00", **every)


def without():
    """The card with the file is out for a while: the clock's registers know the next one, and nothing else. It comes back without a new start"""
    eve, gone, lates = "2026-12-28 09:00:00", "cardout,wait:2500,", LATER + OVER
    every, at = {"ALM": alm(wake("7:00", EVERY)), "STORE": "card"}, "wait:1500," + FIRST
    seven, off = "clock:2026-12-29 06:59:55," + FULL + at, HOLD_BACK + OVER
    check("later, and the card is out: seven again the next day", gone + seven + lates + "expect:alarm=07:07:18,until:clock=07:08," + at + off + "expect:armed=1,expect:alarm=06:59:02", eve, **every)
    looks = PLAY + "expect:screen=1," + HOME  # whoever looks for songs looks for the card, and the alarms are worked out anew
    check("..also if somebody looks for songs meanwhile", gone + seven + lates + looks + "expect:alarm=07:07:18,until:clock=07:08," + at + off
          + "expect:armed=1,expect:alarm=06:59:02", eve, **every)
    check("..nobody is there, and somebody looks for songs: it comes three times, and no more", gone + seven + "wait:216000,expect:rings=0," + looks
          + "expect:alarm=07:07:22,until:clock=07:08," + at + "wait:216000,expect:rings=0,until:clock=07:16," + at
          + "wait:216000,expect:text=Missed$", eve, **every)
    check("..a minute later, and then once more", gone + seven + "wait:50000," + lates + "until:clock=07:08," + at + lates + "expect:alarm=07:15:34,until:clock=07:16," + at + off + "expect:alarm=06:59:02,clock:2026-12-30 06:59:55," + FULL + at, eve, **every)
    check("..nobody is there, three times", gone + seven + "wait:216000,expect:rings=0,until:clock=07:08," + at + "wait:216000,expect:rings=0,until:clock=07:16," + at + "wait:216000,expect:text=Missed$,expect:text=7:00$,expect:alarm=06:59:02", eve, **every)
    check("..beyond midnight", gone + "clock:2026-12-29 23:57:55,until:clock=23:58," + at + lates + "until:clock=00:06," + at + off + "expect:armed=1,expect:alarm=23:57:02,expect:date=2026-12-30", "2026-12-29 09:00:00", ALM=alm(wake("23:58", EVERY)), STORE="card")
    check("..beyond midnight, for a single day: it is off", gone + "clock:2026-12-29 23:57:55,until:clock=23:58," + at + lates + "until:clock=00:06," + at + off + "expect:armed=0", "2026-12-29 09:00:00", ALM=alm(wake("23:58", day=moment("2026-12-29 23:58") // 1440)), STORE="card")
    check("..the card is back before it comes again", gone + seven + LATER + "cardin,wait:5000," + "until:clock=07:08," + at + off + "expect:armed=1,expect:alarm=06:59:02", eve, **every)
    back = "cardin,wait:4000,"
    once = {"ALM": alm(wake("7:00", day=moment("2026-12-29 00:00") // 1440)), "STORE": "card"}
    check("for a single day, and the card comes back after it rang: it is off, and nothing was missed", gone + seven + off + "expect:armed=0," + back + "expect:notext=Missed,expect:armed=0", eve, look=says(a0_on=0, missed=0), **once)
    # put off while the file was there, which says so still when the card comes back
    for name, kept, then in ("every day", every, "expect:armed=1,expect:alarm=06:59:02,"), ("for a single day", once, "expect:armed=0,"):
        again = seven + lates + "expect:alarm=07:07:02,cardout,wait:2500,until:clock=07:08," + at
        over = "expect:rings=0,expect:notext=Missed," + then
        check(name + ", put off, then the card is out, it rings again and is off: that stays so with the card", again + off + back + over + "wait:9000," + over, eve, look=says(a0_later=0, missed=0), **kept)
        check("..and after a new start with it", again + off + "set:X=1,cardin,wait:300,reset,wait:5000," + over, eve, look=says(a0_later=0, missed=0), **kept)
        check("..put off once more there: it comes again when the page has said", again + lates + back + "expect:rings=0,until:clock=07:12,expect:rings=0,until:clock=07:16," + at + off + then, eve, look=says(a0_later=0, missed=0), **kept)
    check("Monday to Friday, Friday's was put off, rang without the card, and that comes back: not on Saturday", "clock:2027-01-01 06:59:55," + FULL + at + lates + "cardout,wait:2500,until:clock=07:08," + at + off + "expect:armed=1," + back
          + "clock:2027-01-02 07:07:55,wait:9000,expect:rings=0,clock:2027-01-04 06:59:55," + FULL + at, "2026-12-31 09:00:00", ALM=alm(wake("7:00", WEEKDAYS)), STORE="card")
    check("Monday to Friday, Friday's rang, and the card comes back: not on Saturday", gone + "clock:2027-01-01 06:59:55," + FULL + at + off + back + "clock:2027-01-02 06:59:55,wait:9000,expect:rings=0,clock:2027-01-04 06:59:55," + FULL + at,
          "2026-12-31 09:00:00", ALM=alm(wake("7:00", WEEKDAYS)), STORE="card")
    both = {"ALM": alm(wake("7:00", EVERY), wake("7:30", EVERY, tune=BELLS)), "STORE": "card"}
    half_past = "expect:alarm=07:29:02,clock:2026-12-29 07:29:55,until:clock=07:30,wait:1500,expect:text=Bells$," + SOUNDS
    check("two, and the card comes back after the first: the second one rings", gone + seven + off + back + half_past, eve, **both)
    check("..while a program is open: as soon as it is closed", gone + seven + off + CLOCK + back + HOME + half_past, eve, **both)
    check("..while the first one rings", gone + seven + back + off + half_past, eve, **both)


def unsaved():
    """The clock is set, and that can't be saved, as the storage is closed for now: the file has other days than the clock then, and a sign in the registers
    tells it (unheard() in alarms.h)"""
    seven, late = moment("2026-12-30 07:00"), moment(SEVEN) // 1440 * 1440 + 420
    day, off = seven // 1440, HOLD_BACK + OVER
    fri, sat, sun = ("2027-01-01", "2027-01-02", "2027-01-03")
    bells, beeps = "expect:text=Bells$,", "expect:text=Beeps$,"
    to_alarms = "play,wait:500,expect:screen=11," + "next,wait:120," * (ENTRY["alarms"] - ENTRY["clock"]) + "play,wait:900,expect:screen=12,"
    noon = "battery:650," + CLOCK + "expect:text=What time is it?$," + PLAY * 3 + HOME  # it was empty for some days: that is January 1, 2027, a Friday
    opens, looks = "shuts:0,battery:950,reset,wait:5000,", "wait:2500,expect:armed=1,expect:alarm=06:59,expect:text=Tomorrow$," + HOME

    def at(date, time, then=off, rings=1):
        """From a little before that minute on"""
        lead = moment(f"{date} {time}") % 1440 - 1
        return f"clock:{date} {lead // 60:02}:{lead % 60:02}:55," + (f"until:clock={time},wait:1500,{FIRST}{then}" if rings else "wait:9000,expect:rings=0,")

    def shut(*wakes, next=seven):
        return {"SHUT": "1", "ALM": alm(*wakes, next=next)}

    one = shut(wake("7:00", day=day, tune=BELLS))
    morning = "expect:armed=1," + at(sat, "07:00", bells + off)
    check("the battery was empty, and the clock is set while nothing can be saved: it rings", noon + morning + at(sun, "07:00", rings=0), **one)
    check("..also if somebody looks into the list before that", noon + to_alarms + looks + morning, **one)
    check("..or only after a new start that has opened the storage", noon + opens + ALARMS + looks + morning, look=says(a0_on=0, missed=0), **one)
    check("..and the file knows its day then", noon + opens + ALARMS + looks + "expect:alarm=06:59:02,", look=says(a0_on=1, a0_day=day + 3), **one)
    ago = moment(f"{sat} 07:00") - 16 * 1440  # the registers have only four bits of the day
    check("..also after sixteen days", noon + to_alarms + looks + opens + morning, look=says(a0_on=0, missed=0),
          **shut(wake("7:00", day=ago // 1440, tune=BELLS), next=ago))

    some = shut(wake("7:00", day=day), wake("8:00", day=day, tune=BELLS), wake("6:30", EVERY), wake("9:00", on=0), next=seven - 30)
    all_four = says(a0_on=1, a0_day=day + 3, a1_on=1, a1_day=day + 3, a2_on=1, a3_on=0)
    check("..all of them are there again, not only the next one", noon + opens + ALARMS + HOME, look=all_four, **some)
    once_more = HOME + "shut:0,play,wait:500,play,wait:900," + DOWN * 3 + PLAY + "wait:1500," + PLAY + "wait:1500," + HOME + "expect:alarm=06:29:02,"
    check("..also if the storage opens without a new start", noon + to_alarms + "wait:2500," + once_more, look=all_four, **some)
    check("..they ring one after the other, though nothing can be saved for days, and those for a single day only once",
          noon + at(sat, "06:30") + at(sat, "07:00") + at(sat, "08:00", bells + off)
          + at(sun, "06:30") + at(sun, "07:00", rings=0) + at(sun, "08:00", rings=0) + "expect:armed=1,expect:alarm=06:29:02", **some)
    check("..some of them on the same day: these come once more the day after, as the registers do not know the hour, and no more",
          noon + at(fri, "13:00", bells + off) + at(fri, "14:00") + at(sat, "08:00", beeps + off) + at(sat, "13:00") + at(sat, "14:00") + "expect:armed=0",
          **shut(wake("8:00", day=day, tune=BEEPS), wake("13:00", day=day, tune=BELLS), wake("14:00", day=day), next=seven + 60))

    two = shut(wake("7:00", EVERY, tune=BELLS), wake("9:00", day=day, tune=BEEPS))
    second, nobody = at(sat, "09:00", beeps + off) + "expect:armed=1,", "wait:216000,expect:rings=0,"

    def again(time):
        return f"until:clock={time},wait:1500,{FIRST}"
    check("..the first is put off twice, and the second one rings all the same", noon + at(sat, "07:00", bells + LATER + OVER) + again("07:08") + LATER + OVER
          + again("07:16") + off + second + at(sun, "07:00", bells + off) + at(sun, "09:00", rings=0), **two)
    check("..nobody hears the first: it comes three times, and then the second one rings", noon + at(sat, "07:00", nobody) + again("07:11") + nobody
          + again("07:19") + "wait:216000,expect:text=Missed$,play,wait:500," + second, **two)
    both = shut(wake("7:00", day=day), wake("8:00", day=day))
    set_back = "battery:650," + CLOCK + PLAY * 2 + DOWN * 2 + PLAY + "wait:500,expect:date=2026-12-27," + HOME
    check("the clock is set back by two days, and nothing can be saved: both of them ring, also if somebody looks into the list",
          set_back + to_alarms + HOME + at("2026-12-28", "07:00") + at("2026-12-28", "08:00"), "2026-12-29 19:05:10", **both)

    # a card that takes nothing, and that somebody takes out
    locked = "readonly:2,cardout,wait:2000,cardin,wait:3000," + noon
    every = {"STORE": "card", "ALM": alm(wake("7:00", EVERY, tune=BELLS), next=seven)}
    pair = {"STORE": "card", "ALM": alm(wake("7:00", EVERY), wake("9:00", day=day, tune=BEEPS), next=seven)}
    check("the card takes nothing when the clock is set: it rings every day, with its own sound",
          locked + "".join(at(d, "07:00", bells + off) for d in (sat, sun, "2027-01-04")), **every)
    alone = f"clock:{sat} 07:10:55" + chip(f"{sat} 07:11", set_before=1, nobody=1) + "," + again("07:11") + nobody + "expect:alarm=07:18:42," + again("07:19")
    check("..then it is out, and nobody was there once: it comes again twice, and no more",
          alone + "wait:216000,expect:text=Missed$,play,wait:600000,expect:rings=0,expect:armed=1", STORE="none")
    first = locked + at(sat, "07:00", nobody) + "expect:alarm=07:10:26,cardout,wait:30000,expect:alarm=07:10:26,"
    check("..nobody hears it, then the card is out: three times in all", first + again("07:11") + nobody + "expect:alarm=07:18:42," + again("07:19")
          + "wait:216000,expect:text=Missed$", **every)
    check("..then the card is out: it rings every day", locked + "cardout,wait:2000," + "".join(at(d, "07:00") for d in (sat, sun, "2027-01-04")), **every)
    back = "cardout,wait:2000," + at(sat, "07:00") + "{0}cardin,wait:5000,"
    check("..it is out when the first one rings, and back before the second", locked + back.format("") + second, **pair)
    check("..and takes something again", locked + back.format("readonly:0,") + "expect:alarm=08:59:02," + second, look=says(a0_on=1, a1_on=0, missed=0), **pair)

    # one that refuses every write without a word, as a worn one does, and can still be read
    worn = {"STORE": "card", "ALM": alm(wake("7:00", EVERY, tune=BELLS), wake("8:00", day=day, tune=BEEPS), next=seven)}
    wed, thu = "2026-12-30", "2026-12-31"
    check("the card refuses every write: both of them ring, and the next day the daily one rings again, each with its own sound",
          "readonly:1," + at(wed, "07:00", bells + off) + at(wed, "08:00", beeps + off) + at(thu, "07:00", bells + off) + at(thu, "08:00", rings=0),
          "2026-12-29 19:05:10", **worn)
    jolt = at(wed, "07:00", bells + off).replace("until:", "once:1:2,until:", 1)  # diskio.c itself asks twice
    check("the card fails for a moment, just when one rings: it has its own sound, and all of them ring the next time",
          jolt + at(wed, "08:00", beeps + off) + at(thu, "07:00", bells + off), "2026-12-29 19:05:10", **worn)

    for name, week in ("every day", EVERY), ("for a single day", 0):
        put_off = shut(wake("7:00", week, day=0 if week else late // 1440), next=late)
        later = "battery:650," + RINGS + "wait:900," + LATER + OVER  # with a weak battery no new start opens the storage
        listed = "wait:2500,expect:armed=1,expect:alarm=07:07:02," + HOME
        comes = again("07:08") + off + f"expect:armed={int(bool(week))},"
        check(f"{name}: put off while nothing can be saved", later + "expect:alarm=07:07:02," + comes, SEVEN, **put_off)
        check("..and somebody looks into the list: it comes again all the same", later + ALARMS + listed + comes, SEVEN, **put_off)
        check("..after a new start that has opened the storage", later + opens + ALARMS + listed + comes, SEVEN, **put_off)


def pages():
    """Setting them: the list with its switches, one alarm, its sound, how loud it is"""
    now = "2026-12-29 19:05:10"
    seven = {"ALM": alm(wake("7:00", WEEKDAYS, rise=1), wake("9:30", on=0))}
    check("an empty list leads to a new one, and that is on", ALARMS + "expect:text=Alarms$,expect:text=New alarm$,expect:armed=0," + PLAY + "expect:text=7:00$,expect:text=In 11 h 55 min$,expect:text=First light$," + UP * 2 + NEXT + DOWN + "expect:text=9:59$," + NEXT + BACK
          + "expect:text=9:59$,expect:text=Wed$,expect:text=Off$,wait:1200,expect:armed=1,expect:alarm=09:58:02," + BACK, now, look=says(n=1, a0_at=599, a0_days=0, a0_on=1, a0_vol=24, a0_day=moment("2026-12-30 00:00") // 1440))
    check("one press switches it off and on, and it says when it rings", ALARMS + "expect:sel=0,expect:armed=1,expect:text=Off$,expect:text=Edit$," + PLAY + "expect:text=On$,expect:text=Off$,wait:2500,expect:armed=0,expect:text=Alarms$," + PLAY + "expect:text=In 11 h 55 min$,wait:2500,expect:armed=1,expect:text=Alarms$," + PLAY + BACK + "expect:armed=0",
          now, look=says(n=2, a0_on=0, a1_on=0), **seven)
    for name, more in ("", {}), (", which was put off", {"later": 1}):
        check("the list opens on the one that comes next" + name, ALARMS + PLAY + "wait:1200,expect:armed=1,expect:alarm=21:59:02," + BACK, now, look=says(a0_on=1, a1_on=0, a1_later=0, a2_on=1),
              ALM=alm(wake("7:00", EVERY), wake("19:00" if more else "20:00", EVERY, **more), wake("22:00", EVERY), nap=moment("2026-12-29 19:20") if more else 0))
    check("another day of the week: which one", ALARMS + DOWN + PLAY + "expect:text=In 14 h 25 min$," + NEXT + DOWN + NEXT * 2 + PLAY + "expect:text=On Friday$," + BACK * 2, now, look=says(a1_on=1, a1_days=16), **seven)
    for more, days in enumerate((0, 0, 0, WED, 0)):  # who does not know the buttons presses Play until nothing changes any more
        check(f"a new one, and Play {more} times after that: it rings tomorrow", ALARMS + PLAY * (1 + more) + BACK + "expect:text=In 11 h 55 min$,wait:1200,clock:2026-12-30 06:59:55," + RINGS + HOLD_BACK + OVER, now,
              look=says(a0_at=420, a0_on=int(bool(days)), a0_days=days))
    check("Play pressed too often where some days are chosen: one is added", ALARMS + NEXT + PLAY * 4 + BACK + "expect:text=In 11 h 55 min$," + BACK, now, look=says(a0_days=WEEKDAYS | SAT), **seven)
    check("..and one that is off: tomorrow", ALARMS + DOWN + NEXT + "expect:text=Off$," + PLAY * 4 + "expect:text=In 14 h 25 min$," + BACK * 2, now, look=says(a1_on=1, a1_days=WED), **seven)
    check("..and where all are, the last one goes", ALARMS + NEXT + PLAY * 4 + BACK + "expect:text=In 11 h 55 min$," + BACK, now, look=says(a0_days=EVERY & ~TUE), ALM=alm(wake("7:00", EVERY)))
    check("Previous leads from the minutes to the hour, and then out", ALARMS + PLAY + NEXT + DOWN + PREV + UP + "expect:text=8:59$," + PREV * 2 + "expect:text=Edit$,expect:text=8:59$," + BACK, now, look=says(a0_at=539))
    check("the switch while it glides, and three in a row", ALARMS + "play,wait:60,play,wait:60,play,wait:30,down,wait:60,play,wait:900,expect:armed=1," + BACK, now, look=says(a0_on=0, a1_on=1), **seven)
    check("in order of the time of day", ALARMS + NEXT + PLAY + UP * 4 + NEXT * 2 + "expect:text=11:00$," + BACK * 2, now, look=says(n=2, a0_at=570, a1_at=660), **seven)
    check("today, tomorrow", ALARMS + "expect:text=Today$,expect:text=Tomorrow$," + BACK, now, ALM=alm(wake("7:00", tune=BELLS, day=moment("2026-12-30 00:00") // 1440), wake("22:00", day=moment("2026-12-29 00:00") // 1440)))
    check("what a sound is called stands there whole, beside a short day if need be", ALARMS + "expect:text=Tomorrow$,expect:text=Bells$,expect:text=Wed$,expect:text=Nocturne$,expect:text=Until 19:20$," + DOWN * 2 + "expect:text=Until 19:20$," + BACK, now,
          ALM=alm(wake("7:00", tune=BELLS, day=moment("2026-12-30 00:00") // 1440), wake("8:00", tune=NOCTURNE, day=moment("2026-12-30 00:00") // 1440), wake("19:00", EVERY, later=1), nap=moment("2026-12-29 19:20")))
    check("the minutes run faster when a button is held", ALARMS + NEXT * 3 + "ladder:300,wait:2600,ladder:837,wait:300," + BACK * 2 + "expect:armed=1", now, look=lambda img: "" if 20 <= told(img)["alarms"][0]["at"] % 60 <= 59 and told(img)["alarms"][0]["at"] // 60 == 7 else str(told(img)), **seven)
    to_skip = ALARMS + NEXT + DOWN * 6
    check("the next day is left out, and comes back by itself", to_skip + "expect:text=Skip next$,expect:text=On Wednesday$,".replace("On Wednesday", "In 11 h 55 min") + PLAY + "expect:text=On Thursday$," + BACK * 2 + "expect:alarm=06:59:02,clock:2026-12-30 06:59:50,wait:15000,expect:rings=0,clock:2026-12-31 06:59:50,until:rings=1", now,
          look=says(a0_on=1, a0_day=moment("2026-12-30 00:00") // 1440), **seven)
    check("..and not after all", to_skip + PLAY * 2 + "expect:text=In 11 h 55 min$," + BACK * 2, now, look=says(a0_day=0), **seven)
    check("deleting asks first, and No is lit", to_skip + DOWN + PLAY + "expect:text=Delete it$," + PLAY + "expect:text=Skip next$,expect:text=7:00$," + PLAY + DOWN + PLAY + "expect:text=9:30$,expect:notext=7:00$,wait:1200,expect:armed=0," + BACK, now, look=says(n=1, a0_at=570), **seven)
    check("the last one is deleted", ALARMS + NEXT + DOWN * 6 + PLAY + DOWN + PLAY + "expect:text=New alarm$,wait:1200,expect:armed=0," + BACK, now, look=says(n=0), ALM=alm(wake("7:00")))
    check("fade in, snooze", ALARMS + NEXT + DOWN * 4 + "expect:text=Fade in$," + PLAY * 2 + DOWN + "expect:text=Snooze$," + PLAY * 3 + BACK * 2, now, look=says(a0_rise=3, a0_rest=11), **seven)
    check("24 of them, and no more", ALARMS + "expect:text=0:00$," + UP + "expect:text=New alarm$," + PLAY + "expect:text=No more alarms$," + BACK, now, look=says(n=24), ALM=alm(*(wake(f"{h}:00", on=0) for h in range(24))))
    check("what is off has no day to skip", ALARMS + PLAY + "wait:2500," + NEXT + "expect:text=Off$," + UP * 2 + "expect:text=Snooze$,expect:text=Delete$,expect:notext=Skip next,wait:1200," + BACK * 2, now, look=says(a0_on=0, a0_day=0), **seven)
    check("without the time, the page of one says that, too", ALARMS + "expect:text=Set the clock$," + NEXT + "expect:text=7:00$,expect:text=Set the clock$,expect:notext=In 7 h," + BACK * 2, "2000-01-01 00:00:10", **seven)
    check("without the time none can be set", ALARMS + "expect:text=Set the clock$," + PLAY + "wait:500,expect:text=What time is it?," + PLAY * 3 + BACK + "wait:300,expect:text=Alarms$,expect:text=New alarm$")
    # its sound
    sound = ALARMS + NEXT + DOWN * 2 + PLAY + "expect:text=Sound$,"
    check("the songs are in sight when it opens", sound + "expect:text=Songs$,expect:text=First light$", now, **seven)
    check("the tunes are heard while one moves over them", sound + "wait:300,expect:text=First light$," + SOUNDS.replace("rings=1", "rings=0") + "".join(DOWN + "wait:900,expect:aloud," for _ in range(5)) + UP + "wait:300," + PLAY + "expect:text=Rising$,wait:900,expect:quiet," + BACK * 2, now, look=says(a0_tune=RISING, a0_song=0), **seven)
    check("..as loud as the alarm is", sound + "wait:300,expect:loud>250," + BACK * 3 + "expect:loud<200", now, ALM=alm(wake("7:00", vol=30)))
    songs = sound + UP + PLAY + "wait:900,expect:screen=1,expect:text=Choose a song$,"
    tried = "wait:1500,expect:screen=12,expect:text=Alarm sound$,expect:text=Use it$,expect:text=Others$,expect:playing=1,expect:aloud,"
    taken = PLAY + "wait:900,expect:quiet,expect:text=one$," + BACK * 2 + "wait:300,expect:quiet"
    one = says(a0_song=1, songs=[ONE])
    check("a song from the card", songs + PLAY + PLAY + tried + taken, now, look=one, STORE="card", **seven)
    check("a song from the built-in storage", songs + PLAY + PLAY + tried + taken, now, look=says(a0_song=1, songs=[("1:/Music/A", "one.wav")]), STORE="own", **seven)
    check("a song out of a playlist is kept with its own folder", songs + UP * 2 + "expect:text=Mix$," + PLAY + "wait:600,expect:text=two$," + PLAY + tried + PLAY + "wait:900,expect:text=three$," + BACK * 2, now, look=says(songs=[("/Music/B", "three.mp3")]), STORE="card", MIX=b"#EXTM3U\nB/three.mp3\nA/two.wav\n", **seven)
    check("another song after all", songs + PLAY + PLAY + tried + BACK + "wait:900,expect:screen=1,expect:quiet,expect:text=two$," + DOWN + PLAY + tried + PLAY + "wait:900,expect:text=two$," + BACK * 2, now, look=says(songs=[("/Music/A", "two.wav")]), STORE="card", **seven)
    check("no song after all", songs + BACK * 2 + "wait:900,expect:screen=12,expect:text=First light$," + BACK * 3 + "expect:screen=0", now, look=says(a0_song=0), **seven)
    check("one that cannot be played is not taken", songs + DOWN + PLAY + PLAY + "wait:2000,expect:text=Alarm sound$," + PLAY + "expect:text=Can't play file$," + BACK + "wait:900,expect:screen=1", now, look=says(a0_song=0), STORE="card", **seven)
    check("choosing another song begins at the top of Music", ALARMS + NEXT + DOWN * 2 + PLAY + PLAY + "wait:900,expect:text=A$," + PLAY + "wait:300,expect:screen=1,expect:sel=0,expect:text=one$," + BACK * 3 + "wait:300,expect:text=two$", now, STORE="card", look=says(songs=[("/Music/A", "two.wav")]), ALM=alm(wake("7:00", song=1), songs=[("/Music/A", "two.wav")]))
    find = songs + UP + "wait:300,expect:text=Find music$," + PLAY + "wait:6000," + DOWN * 2 + "expect:text=Songs$," + PLAY + "wait:900,"
    check("Find music leads to one, too", find + DOWN * 4 + PLAY + "wait:1500,expect:text=one$,expect:text=Use it$,expect:aloud," + PLAY + "wait:1500,expect:text=one$," + BACK, now, STORE="card", look=says(a0_song=1, songs=[ONE]), **seven)
    check("..and one that cannot be played is not taken", find + DOWN * 2 + PLAY + "wait:1500,expect:text=broken$,expect:text=Can't play file$," + PLAY + "wait:1500,expect:text=Can't play file$," + BACK * 3, now, STORE="card", look=says(a0_song=0, songs=[]), **seven)
    check("another song every morning", ALARMS + NEXT + DOWN * 3 + "expect:text=New daily$," + PLAY + "expect:text=A$," + BACK * 2 + "".join(f"clock:2026-12-{d} 06:59:58,until:clock=07:00,wait:1500,expect:text={s}$," + SOUNDS + HOLD_BACK + OVER for d, s in ((29, "one"), (30, "two"), (31, "one"))), "2026-12-28 19:05:10",
          STORE="card", look=says(a0_each=1, songs=[("/Music/A", "two.wav")]), ALM=alm(wake("7:00", EVERY, song=1), songs=[ONE]))
    check("..and the one whose turn it is is gone: the next day another one", FULL + "wait:1000,expect:text=zero$,expect:text=Can't play file$," + SOUNDS + HOLD_BACK + OVER + "clock:2026-12-30 06:59:58,until:clock=07:00,wait:1500,expect:text=one$,expect:playing=1," + SOUNDS, SEVEN, STORE="card", ALM=alm(wake("7:00", EVERY, song=1, each=1), songs=[("/Music/A", "zero.wav")]))
    # how loud
    loud = ALARMS + NEXT + DOWN * 3 + PLAY + "wait:900,expect:text=Volume$,expect:text=OK$,"
    check("how loud: that is heard", loud + SOUNDS.replace("rings=1", "rings=0") + "expect:loud>210,expect:loud<224," + UP * 6 + "expect:text=Full$,expect:loud>250," + UP + DOWN * 20 + "expect:loud<130,expect:notext=Full," + PLAY + "wait:300,expect:quiet," + BACK * 2, now, look=says(a0_vol=10), **seven)
    check("how loud, with headphones: no louder than their limit", "ladder:660,wait:500," + loud + UP * 6 + "expect:text=Full$,expect:loud<177,expect:amp=0", now, **seven)
    check("how loud, of its song", ALARMS + NEXT + DOWN * 4 + PLAY + "wait:1500,expect:text=Volume$,expect:text=one$,expect:playing=1,expect:aloud," + BACK * 3 + "expect:quiet", now, STORE="card", ALM=alm(wake("7:00", song=1), songs=[ONE]))
    slow = dict(SECTOR="4000", WRITE="60000", DRAW="14000", STORE="card")
    check("..on a slow card: no gap while it is saved", loud + (UP + "wait:1500,") * 3 + "gaps:0," + BACK * 2, now, look=says(a0_vol=27), **slow, **seven)
    check("..nor in its song", loud.replace(DOWN * 3, DOWN * 4) + "expect:playing=1," + (UP + "wait:1500,") * 3 + "gaps:0," + BACK * 2, now, look=says(a0_vol=27), **slow, ALM=alm(wake("7:00", song=1), songs=[ONE]))
    check("music that has played is asked for afterwards", SONG + "wait:3000," + BACK * 3 + sound + "wait:500,expect:playing=0,expect:aloud," + BACK * 4 + "wait:300,expect:screen=0,expect:text=Continue your song?," + PLAY + "wait:900,expect:playing=1,expect:text=one$", now, **seven)
    # the Clock knows the next one
    check("the Clock shows the next one, and leads to all of them", CLOCK + "expect:text=7:00$," + NEXT + "expect:text=In 11 h 55 min$,expect:text=Alarms$," + PLAY + "wait:600,expect:text=9:30$," + BACK + "wait:600,expect:screen=12,expect:text=Tue", now, **seven)
    check("..one on another day", CLOCK + "expect:text=Mon 7:00$," + NEXT + "expect:text=On Monday$", "2027-01-01 19:05:10", **seven)
    check("..or none", CLOCK + "expect:text=Tuesday$," + NEXT + "expect:text=No alarm$," + PLAY + "wait:600,expect:text=New alarm$", now)
    # the sign of a recording takes some of the room of a title: its last word goes, or the long name of the day, but no number
    taped = "ladder:700,wait:300," + NEXT * 4 + "play,wait:4500,expect:screen=10,until:text=WAVE 88$," + UP + DOWN + "play,wait:2000," + BACK + "wait:300,expect:screen=0," + NEXT + CLOCK.replace("down,wait:120,down,wait:120,", "") + NEXT
    check("while the radio is recorded: when it rings, in both", taped + "expect:text=In 11 h 55$," + PLAY + "wait:600," + NEXT + "expect:text=In 11 h 55$," + BACK * 3 + "expect:air=3", now, STORE="card", **seven)
    check("..and the day", taped + "expect:text=On Mon$," + PLAY + "wait:600," + NEXT + "expect:text=On Mon$", "2027-01-01 19:05:10", STORE="card", **seven)
    check("..and the minutes alone have room", taped + "expect:text=In 40 min$," + PLAY + "wait:600," + NEXT + "expect:text=In 40 min$", "2026-12-29 06:20:10", STORE="card", **seven)
    for day, bat, says_it in (("", 1, "Charge it: alarm set$"), ("off", 0, "Battery low")):
        check(f"a weak battery, and {'an' if bat else 'no'} alarm", "battery:650,wait:11500,expect:text=" + says_it, now, ALM=alm(wake("7:00", EVERY, on=bat)))


PLAYS = {kind: "play,wait:300," + DOWN * folder + "play,wait:300," + DOWN * song + "play,wait:900,expect:screen=100," for kind, folder, song in (("wav", 0, 0), ("mp3", 1, 3), ("flac", 1, 4), ("m4a", 1, 5), ("long", 1, 6))}
KINDS = {"wav": ONE, "mp3": ("/Music/B", "three.mp3"), "flac": ("/Music/B", "try.flac"), "m4a": ("/Music/B", "try.m4a")}


def beside():
    """Alarms while a song plays, and the song that plays as an alarm"""
    now = "2026-12-29 19:05:10"
    seven = {"ALM": alm(wake("7:00", WEEKDAYS, rise=1), wake("9:30", on=0))}
    use = "m,wait:300," + DOWN * IN_SONG["alarm"] + "expect:text=Use as alarm$,play,wait:900,expect:screen=12,"
    new = dict(n=1, a0_at=420, a0_days=0, a0_on=1, a0_song=1)
    check("the song that plays becomes an alarm", SONG + use + "expect:text=one$,expect:text=7:00$,expect:text=In 11 h 5,expect:playing=1," + UP + "wait:1500,expect:armed=1," + BACK + "expect:text=New alarm$," + BACK + "wait:300,expect:text=Use as alarm$," + BACK + "expect:screen=100,expect:playing=1", now,
          STORE="card", look=says(a0_secs=0, songs=[ONE], **{**new, "a0_at": 480}))
    check("..and what stands below that in the menu is still there", SONG + "m,wait:300," + DOWN * (IN_SONG["alarm"] + 1) + "expect:text=Delete song$," + PLAY + "wait:300,expect:screen=9", now, STORE="card")
    check("..of the built-in storage", SONG + use + BACK * 2, now, STORE="own", look=says(songs=[("1:/Music/A", "one.wav")], **new))
    check("..and a long one from where it is", PLAYS["long"] + "wait:20000," + use + BACK * 2, now, STORE="card", look=lambda img: "" if 18 <= told(img)["alarms"][0]["secs"] <= 25 and told(img)["songs"] == [("/Music/B", "vast.mp3")] else str(told(img)))
    check("..where there is no room for another alarm", SONG + use + "expect:text=No more alarms$,expect:playing=1," + BACK, now, look=says(n=24, songs=[]), ALM=alm(*(wake(f"{h}:00", on=0) for h in range(24))))
    check("..and it rings with it, from there", FULL + "wait:3000,expect:text=vast$,expect:playing=1,expect:secs>599," + SOUNDS, SEVEN, STORE="card", ALM=alm(wake("7:00", EVERY, song=1, secs=600), songs=[("/Music/B", "vast.mp3")]))
    pages = ALARMS + "wait:900," + DOWN + "wait:900,play,wait:1500,play,wait:1500," + NEXT + "wait:900," + (DOWN + "wait:400,") * 5 + PLAY + "wait:1500," + BACK + "wait:900," + BACK + "wait:900,expect:playing=1,"
    for kind, song in KINDS.items():
        check(f"every page while a song plays, {kind}: no gap", PLAYS[kind] + BACK * 3 + pages + "gaps:0", now, DRAW="14000", STORE="own", FLASHWRITE="10000", look=says(n=2, a1_rest=9), **seven)
        # A song with so much to read has next to nothing in memory: then the file is written when Alarms is left, and that may be heard on such a card
        heavy = kind == "flac"
        check(f"..on a slow card, {kind}: no gap", PLAYS[kind] + BACK * 3 + ALARMS + "play,wait:2500,expect:armed=0,play,wait:2500,expect:armed=1," + ("gaps:0," + BACK if heavy else BACK + "wait:900,gaps:0,") + "expect:playing=1",
              now, DRAW="14000", STORE="card", SECTOR="4000", WRITE="60000", look=says(a0_on=1), **seven)
        check(f"it rings with a song, {kind}: no gap", FULL + "wait:3000,expect:playing=1,wait:30000,expect:playing=1,expect:rings=1,expect:amp=1,gaps:0", SEVEN, DRAW="14000", STORE="card", ALM=alm(wake("7:00", EVERY, rise=2, song=1), songs=[song]))
    for i in range(8):
        seed = int(os.environ.get("SEED", 1)) * 100 + i
        some = alm(wake("0:00", EVERY, song=1, rise=2), wake("0:01", song=2, day=(moment("2027-01-01 00:00")) // 1440), wake("7:00", WEEKDAYS, song=2, each=1), wake("7:00", tune=BELLS, day=moment("2027-01-01 00:00") // 1440), wake("7:02", EVERY, rest=3), songs=[ONE, ("/Music/B", "three.mp3")])
        check(f"random keys {seed}", (ALARMS, "", SONG + BACK * 3 + ALARMS)[i % 3] + "rand:450,state", ("2026-12-31 23:58:00", "2027-01-01 06:59:00")[i % 2], ends="", SEED=str(seed), EVENTS="1", BTPAIRED="1", KEYS="4,4,4,3,3,6,6,6,5,2,1,1,2,3,6,6", STORE=("card", "own", "both", "none")[i // 2], ALM=some)


def drawn(name, theme):
    """Home and the screen of a song, each without an alarm and with one: nothing but the bell is different in the title line, and it stands out from what is behind it"""
    light = lambda p: sum(k * (v / 255) ** 2.2 for k, v in zip((.2126, .7152, .0722), p))
    look = D / f"look{theme}"
    for page, way in ("Home", ""), ("a song", SONG):
        head = []
        for on in 0, 1:
            look.write_bytes(struct.pack("<4I", *keep.pack({"look": theme * keep.LEVELS + 6, "vol": 12})))
            file = D / f"bell{theme}{on}.ppm"
            wrong = run(name, f"{way}expect:bell={on},shot:{file}", "done:", None, {"CLOCK": "2026-12-29 22:10:00", "ALM": alm(wake("7:00", EVERY, on=on)), "KEPT": str(look)})[1]
            if wrong:
                return name, wrong
            pixels = file.read_bytes()[-128 * 160 * 3:]
            head.append([tuple(pixels[3 * i:3 * i + 3]) for i in range(128 * 18)])
        new = [i for i, (a, b) in enumerate(zip(*head)) if a != b]
        clear = sorted((max(light(head[1][i]), light(head[0][i])) + .05) / (min(light(head[1][i]), light(head[0][i])) + .05) for i in new)
        where = [f(i % 128 for i in new) for f in (min, max)] if new else []
        if not (40 < len(new) <= 144 and 88 <= where[0] and where[1] < 102 and clear[len(new) * 2 // 3] >= 3):
            return name, f"{page}: {len(new)} pixels are different, columns {where}, and the clearest third is {clear[len(new) * 2 // 3] if new else 0:.1f} times as light or dark as what is behind it"
    return name, ""


def once(name):
    """The two pages of the Clock that say when it rings have no second bell beside the battery, and that of the stopwatch has it"""
    files = [D / f"once{i}.ppm" for i in range(3)]
    steps = CLOCK + "".join(f"shot:{f},next,wait:400," for f in files)
    wrong = run(name, steps, "done:", None, {"CLOCK": "2026-12-29 22:10:00", "ALM": alm(wake("7:00", EVERY))})[1]
    there = [] if wrong else [sum(max(p[(y * 128 + x) * 3:][:3]) > 150 for y in range(18) for x in range(88, 102)) for p in (f.read_bytes()[-128 * 160 * 3:] for f in files)]
    return name, wrong or ("" if there and not any(there[:2]) and there[2] > 30 else f"bright pixels where the bell would be: {there}")


def bell():
    """Beside the battery: whoever goes to bed sees that one is going to ring within a day, and does not have to open anything for that"""
    night, daily = "2026-12-29 22:10:00", {"ALM": alm(wake("7:00", EVERY))}
    single = {"ALM": alm(wake("7:00", day=moment(SEVEN) // 1440), next=moment("2026-12-29 07:00"))}
    for theme in range(keep.NTHEMES):
        submit(f"a bell in each theme: {theme}", drawn, theme)
    submit("a bell: not a second one where the Clock says when it rings", once)
    check("a bell: none without an alarm", "wait:1500,expect:bell=0", night)
    check("a bell: switched on by hand", "expect:bell=0," + ALARMS + PLAY + HOME + "expect:bell=1", night, ALM=alm(wake("7:00", EVERY, on=0)))
    check("a bell: switched off by hand", "expect:bell=1," + ALARMS + PLAY + HOME + "expect:bell=0", night, **daily)
    check("a bell: once, and it is over", "expect:bell=1," + RINGS + HOLD_BACK + OVER + "expect:bell=0", SEVEN, **single)
    check("a bell: every day, and it is over for today", "expect:bell=1," + RINGS + HOLD_BACK + OVER + "expect:bell=1", SEVEN, **daily)
    check("a bell: it is going to ring again", RINGS + "wait:1200," + LATER + "expect:bell=1", SEVEN, **single)
    weekend = "".join(f"clock:2026-12-{day}:00,wait:1500,expect:bell={on}," for day, on in (("26 12:00", 0), ("27 06:55", 0), ("27 07:02", 1), ("27 23:50", 1), ("28 00:10", 1)))
    check("a bell: Mon to Fri, and the weekend", "expect:bell=1," + RINGS + HOLD_BACK + OVER + "expect:bell=0," + weekend, "2026-12-25 06:59:55", ALM=alm(wake("7:00", WEEKDAYS)))


def kept():
    """What is there again after an empty battery, a power cut, or an update"""
    now = "2026-12-29 19:05:10"
    def clk(at, bits, on): return struct.pack("<4sHH", b"CLK1", at, bits | on << 9) + bytes(412)
    for name, clock, want in (("every day, bells, loud", "07:00 86", dict(a0_at=420, a0_days=127, a0_on=1, a0_tune=BELLS, a0_vol=30)), ("Mon to Fri, soft", "06:45 138", dict(a0_at=405, a0_days=31, a0_on=1, a0_tune=NOCTURNE, a0_vol=12)), ("once", "07:00 2", dict(a0_at=420, a0_days=0, a0_on=1))):
        check(f"the alarm of an earlier version: {name}", "wait:500,expect:armed=1," + ALARMS + BACK, now + " " + clock, look=says(n=1, **want))
    check("..and it rings in the same minute", "wait:300,until:rings=1,until:clock=07:00,wait:1000," + SOUNDS, SEVEN + " 07:00 6")
    check("..one that was switched off", ALARMS + "expect:text=7:00$,expect:text=On$," + BACK, now, CLK=clk(420, 6, 0), look=says(n=1, a0_on=0, a0_days=127))
    check("..with the battery empty: from the file of the Clock", "expect:armed=1,expect:alarm=06:59:02", now, CLK=clk(420, 6, 1), look=says(n=1, a0_on=1, a0_days=127))
    every = {"ALM": alm(wake("7:00", EVERY, vol=20, song=1), wake("9:00"), songs=[ONE])}
    empty = OFF + "off:empty,wait:4000,expect:armed=0,expect:rings=0,expect:notext=Missed,"
    setit = CLOCK + PLAY * 3 + "wait:500,"
    check("the battery was empty: they are back with the time", empty + setit + "expect:armed=1,expect:alarm=06:59:01," + HOME, now, look=says(n=2, a0_song=1, a0_vol=20, missed=0), **every)
    check("..and with the installer's", empty + "clock:2027-01-05 10:00:00,reset,wait:4000,expect:armed=1,expect:alarm=06:59:01", now, **every)
    check("a file that is older than what the clock knows: nothing was missed", "wait:4000,expect:screen=0,expect:armed=1,expect:alarm=06:59:02", now + chip("2026-12-30 07:00"), ALM=alm(wake("7:00", EVERY), next=moment("2026-12-25 07:00")),
          look=says(missed=0, next=moment("2026-12-30 07:00")))
    for i, junk in enumerate((b"", b"x" * 100, bytes(512), b"\5\xaa\x37" * 340, alm(wake("7:00"))[:400] + b"abcd" + bytes(108), b"\xff" * 5000)):
        check(f"a file with something else in it, {i}", "expect:armed=0," + ALARMS + "expect:text=New alarm$," + PLAY + BACK * 2, now, ALM=junk, look=says(n=1, a0_at=420))
    check("nowhere to save: it says so, and rings all the same", ALARMS + PLAY + "wait:1500,texts," + BACK * 2 + "expect:armed=1," + OFF + "off:90000,until:rings=1,until:clock=07:00,wait:900," + SOUNDS, now, STORE="none")
    # Then the clock's registers know the next one, and nothing else. It is Friday; "weekdays" are over until Monday
    friday, monday, title = "2027-01-15 19:05:10", chip("2027-01-18 07:00"), CLOCK + "expect:text=Mon 7:00$,"
    check("only the clock knows it: one that repeats stays on its day", title + NEXT + PLAY + "wait:900,expect:text=New alarm$," + BACK + "wait:900,expect:text=Mon 7:00$,"
          + "clock:2027-01-16 06:59:50,wait:20000,expect:rings=0,clock:2027-01-18 06:59:50,until:rings=1,until:clock=07:00,wait:900," + SOUNDS + HOLD_BACK + OVER + "expect:armed=1,clock:2027-01-19 06:59:50,until:rings=1", friday + monday, STORE="none")
    check("..one for a single day that has passed does not come back", "expect:armed=0", friday + chip("2027-01-13 07:00", 0), STORE="none")
    for name, again in ("one for a single day", 0), ("one that repeats", 1):
        check(f"..and when the date is set, {name} is for the next time that it is so late", CLOCK + PLAY * 2 + DOWN * 9 + PLAY + "wait:500,expect:date=2027-01-06,expect:armed=1,clock:2027-01-07 06:59:55,until:rings=1,wait:60," + SOUNDS,
              friday + chip("2027-01-16 07:00", again), STORE="none")

    def torn(img):
        """the power goes after any single write: the old table, or the new one, and the songs are those that it means"""
        base, log, bad, good = Path(img).parent / "base", (Path(img).parent / "log").read_bytes(), [], 0
        subprocess.run(["cp", "--reflink=auto", D / "card.img", base], check=True)
        subprocess.run(["mcopy", "-i", base, "-", "::/A02OS.ALM"], input=start, check=True)
        with open(base, "r+b") as f:
            for i in range(0, len(log), 516):
                f.seek(struct.unpack_from("<I", log, i)[0] * 512)
                f.write(log[i + 4:i + 516])
                f.flush()
                t = told(base)
                fine = t and t["n"] == 1 and all(not a["song"] or t["songs"][a["song"] - 1] in (ONE, ("/Music/A", "two.wav")) for a in t["alarms"])
                good += bool(fine)
                bad += [] if fine else [i // 516]
        return "" if good >= 3 and not bad else f"{good} {bad}"
    start = alm(wake("7:00", WEEKDAYS, song=1), songs=[ONE])
    check("the power goes while a song is saved", ALARMS + NEXT + DOWN * 2 + PLAY + PLAY + "wait:900," + DOWN + PLAY + "wait:2500," + PLAY + "wait:1500," + BACK * 2, now, STORE="card", WLOG="{d}/log", look=torn, ALM=start)


def trials():
    """The file that tools/silent_alarms.py makes for a player on which nothing may be heard: all of it goes on, and not a sound comes out"""
    now, taken = "2026-12-29 06:58:20", ALARMS + BACK + "forget,"
    still = "expect:rings=1,expect:amp=1,expect:loudest<1,"
    for name, song, says_, plays in (("a tune", "", "First light", 0), ("a song on the card", "=/Music/B/three.mp3", "three", 1), ("a song in the built-in storage", "=1:/Music/A/one.wav", "one", 1),
                                     ("a song that is not there", "=/Music/B/nothing.mp3", "Can't play file", 0)):
        check(f"a trial that nobody hears: {name}", taken + FULL + f"wait:1500,expect:text={says_}$,expect:playing={plays}," + still + "wait:20000," + still + LATER + "wait:4000,expect:loudest<1,until:clock=07:08:01,wait:1500," + still
              + HOLD_BACK + OVER + "expect:loudest<1,expect:armed=0", now, look=says(a0_on=0, missed=0), VOLUME="24", ALM=unheard("2026-12-29", "7:00" + song))
    check("a trial that nobody hears: three of them", taken + "".join(f"until:clock=07:{m},wait:1500," + still + HOLD_BACK + OVER for m in ("00", "02", "04")) + "expect:loudest<1,expect:armed=0", now, look=says(n=3, a0_on=0, a1_on=0, a2_on=0),
          ALM=unheard("2026-12-29", "7:04=1:/Music/A/two.wav", "7:00", "7:02=/Music/A/one.wav"))
    for img, data in ("trial", unheard("2026-12-29", "7:00", "7:30")), ("before", alm(wake("7:00", EVERY), next=moment("2026-12-29 07:00"))):  # as a computer puts it there
        subprocess.run(["cp", "--reflink=auto", D / "card.img", D / f"{img}.img"], check=True)
        subprocess.run(["mcopy", "-i", D / f"{img}.img", "-", "::/A02OS.ALM"], input=data, check=True)
    def other(img): return f"cardout,wait:1500,card:{D}/{img}.img,wait:3000,"
    again = "play,wait:500,expect:screen=11,play,wait:900,expect:screen=12,"  # Home and More are where they were left
    check("a file that a computer has put there counts as soon as its card is in", "expect:armed=0," + other("trial") + "expect:armed=1," + ALARMS + HOME + "wait:1500,expect:armed=1,forget," + FULL + "wait:1500," + still + HOLD_BACK + OVER
          + "expect:loudest<1,expect:armed=1," + again + PLAY + HOME + "wait:1500,expect:armed=0," + other("before") + again + HOME + "wait:1500,expect:alarm=06:59:02", now, STORE="card")


def numbers():
    """A file can have any number in it: of a later version, when somebody has gone back to this one, or of whoever has made it. It rings all the same, and nothing is looked up
    behind a table. A tune and a way to fade in that are not known here stay in the file until somebody chooses others"""
    evening = "2026-12-29 19:05:10"
    for tune in 6, 7, 40, 255:
        later = {"ALM": alm(wake("7:00", EVERY, tune=tune, rise=9))}
        check(f"a tune of a later version: {tune}", FULL + "wait:1500,expect:text=First light$," + SOUNDS + "wait:20000," + SOUNDS + HOLD_BACK + OVER, SEVEN, look=says(a0_tune=tune, a0_rise=9), **later)
        check(f"..and its page: {tune}", ALARMS + NEXT + "expect:text=First light$," + DOWN * 2 + PLAY + "wait:900,expect:aloud,expect:text=First light$," + BACK + DOWN * 2 + "expect:text=30 s$," + PLAY
              + "expect:text=1 min$," + BACK * 2, evening, look=says(a0_tune=tune, a0_rise=2), **later)
    odd = {"ALM": alm(wake("1087:00", 128, vol=200, rest=0, tune=7, rise=4, song=200), naps=200)}  # so many hours are 45 days and seven hours
    check("numbers that no version writes: it rings, and comes again", FULL + "wait:1500," + SOUNDS + LATER + OVER + "clock:2026-12-29 07:07:50,until:clock=07:08,wait:900," + SOUNDS + HOLD_BACK + OVER
          + "expect:armed=1,expect:alarm=06:59:02", SEVEN, look=says(a0_at=420, a0_days=128, a0_tune=7, a0_rise=4, naps=0), **odd)
    check("..and its page", ALARMS + "expect:text=7:00$," + NEXT + "expect:text=First light$," + DOWN * 3 + "expect:text=24$," + DOWN * 2 + "expect:text=8 min$," + BACK * 2, evening, **odd)
    check("..and the clock is set", CLOCK + PLAY + UP + PLAY * 2 + "wait:500,expect:armed=1,expect:alarm=06:59:02", evening, **odd)
    for i in range(8):
        seed = int(os.environ.get("SEED", 1)) * 100 + i
        r = random.Random(seed)
        def any_(most=255): return r.choice((0, most, r.randint(0, most), r.randint(0, 40)))
        def one(*first): return struct.pack("<3H10B", *first, *(any_(65535 if k < 3 else 255) for k in range(len(first), 13)))
        rest = dict(nap=any_(NEVER), naps=any_(), open=any_())
        # held first: some of these tables have an alarm that rings at once. Then a button for "Missed"
        check(f"any numbers {seed}: the pages", HOLD_BACK + "wait:3600," + BACK + ALARMS + "rand:300,state", evening, ends="", SEED=str(seed), EVENTS="1", KEYS="4,4,4,3,3,6,6,6,5,2,1,1,2,3,6,6",
              ALM=alm(*(one() for _ in range(r.randint(1, 24))), next=any_(NEVER), missed=any_(NEVER), **rest))
        seven = one(420 + 1440 * r.randint(0, 45), any_(65535), any_(65535), r.choice((EVERY, 128, 128 | TUE)), r.choice((1, 3, 255)), r.randint(1, 255))
        check(f"any numbers {seed}: it rings", FULL + "wait:1500," + SOUNDS + "wait:20000," + SOUNDS + HOLD_BACK + OVER, SEVEN, ALM=alm(seven, **rest))


storages()
for part in (days, silent, clashes, nobody, busy, afterwards, without, unsaved, pages, beside, bell, kept, trials, numbers):
    part()
bad = 0
for r in results:
    name, wrong = r.result()
    print(("ok    " if not wrong else "FAIL  ") + name + ("" if not wrong else "\n" + wrong), flush=True)
    bad |= bool(wrong)
sys.exit(bad)
