#!/usr/bin/env python3
"""A computer at the cable while the player is in use (os/src/usbdev.c): it looks into the player, presses its buttons, and wants it in
USB recovery, which is asked wherever the player is just then. The computer is pc.c, the controller os/host/usbhw.c.
usb_test.py [part of a name]...   JOBS processes at a time (4)."""
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import fat
from recorded import Mp3
from rows import RECORDER

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import kept  # noqa: E402

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
W = "wait:300,"
NEXT = "next,wait:120,"
SONG = f"play,{W}play,{W}play,{W}{W}expect:screen=100,"
HOME = "expect:screen=0,"
LIQUID = "expect:screen=12,expect:light,"  # ten seconds after the last button on Home, as the cable is in (chargeapp.c); as long as that is there the light stays on..
DARK = {"CHARGING": "Dark"}  # ..but somebody may have chosen that it goes dark all the same
MEMOS = f"down,wait:120,down,wait:120,{RECORDER}wait:1300,expect:screen=12,"
RADIO = f"ladder:700,{NEXT * 4}play,wait:4300,expect:screen=10,expect:air=3,expect:wired,"
WANTED = 8  # USB_ASKS in os/src/usbdev.h
ASKED = f"wait:400,expect:wish={WANTED},expect:light,expect:text=The computer does the rest$,expect:text=Not now$,"
ASKS = "pc:go," + ASKED
NO = f"back,{W}expect:wish=1,expect:notext=The computer,"
NEVER = "expect:screen=99"  # it does not get here: it is in USB recovery
GOES = "wait:5500," + NEVER
SCENES = {
    # name: steps, how the player is in the end ("" = still running), other variables
    "it is seen, and nothing changes": (f"wait:2000,expect:bus=1,expect:answers>3,{HOME}wait:60000,{LIQUID}expect:answers>50,", ""),
    "..also in the dark": (f"wait:2000,expect:bus=1,expect:answers>3,{HOME}wait:60000,expect:dark,expect:answers>50,", "", DARK),
    "its buttons": (f"wait:500,pc:next,{W}expect:sel=1,pc:prev,{W}expect:sel=0,pc:play,{W}expect:screen=1,pc:back,{W}{HOME}", ""),
    "many buttons in a row": ("wait:500," + "pc:next,wait:60," * 40 + f"{W}expect:sel=5,", ""),
    "USB recovery": (ASKS + f"wait:3000,expect:wish={WANTED}," + GOES, "USB RECOVERY"),
    "USB recovery at once": ("wait:500,pc:now,wait:1500," + NEVER, "USB RECOVERY"),
    "no": (f"{ASKS}{NO}{HOME}expect:text=Music$,wait:20000,{LIQUID}", ""),
    "no, and once more": (f"{ASKS}{NO}{ASKS}{NO}{ASKS}{GOES}", "USB RECOVERY"),
    "not asked any more": (f"{ASKS}wait:1000,pc:now,wait:1500,{NEVER}", "USB RECOVERY"),
    "another button is not an answer": (f"{ASKS}play,{W}expect:wish={WANTED},down,{W}expect:wish={WANTED},{GOES}", "USB RECOVERY"),
    "in the dark": (f"wait:60000,expect:dark,{ASKS}{NO}{HOME}expect:light,wait:60000,expect:dark,{ASKS}{GOES}", "USB RECOVERY", DARK),
    "over the liquid": (f"wait:20000,{LIQUID}{ASKS}{NO}{LIQUID}wait:20000,{LIQUID}{ASKS}{GOES}", "USB RECOVERY"),
    "with locked buttons": (f"power,{W}down,play,{W}{W}m,{W}expect:text=Hold \ue001 to unlock$,{ASKS}{NO}next,{W}expect:text=Hold \ue001 to unlock$,expect:sel=0,", ""),
    "locked in the dark": (f"power,{W}down,play,wait:60000,expect:dark,{ASKS}{NO}wait:60000,expect:dark,next,{W}expect:text=Hold \ue001 to unlock$,", "", DARK),
    "in the power menu": (f"power,{W}expect:text=Stay on$,{ASKS}{NO}{HOME}expect:notext=Stay on,", ""),
    "in the settings": (f"{NEXT * 5}play,{W}expect:screen=6,play,{W}{ASKS}{NO}expect:screen=6,back,{W}back,{W}{HOME}", ""),
    "while a song plays": (f"{SONG}{ASKS}expect:speaker,{NO}expect:screen=100,expect:speaker,wait:3000,gaps:0,{ASKS}{GOES}", "USB RECOVERY"),
    "a song beside Home": (f"{SONG}back,{W}back,{W}back,{W}{HOME}{ASKS}{NO}{HOME}expect:speaker,gaps:0,", ""),
    "a song in the dark": (f"{SONG}wait:60000,expect:dark,{ASKS}expect:speaker,{NO}expect:screen=100,expect:speaker,gaps:0,", ""),
    "a song that stands still": (f"{SONG}play,{W}{W}expect:quiet,{ASKS}{NO}expect:screen=100,wait:2000,expect:quiet,play,{W}{W}expect:speaker,", ""),
    "the radio": (f"{RADIO}{ASKS}{W}expect:quiet,expect:air=0,{NO}wait:3000,expect:screen=10,expect:air=3,expect:wired,gaps:0,{ASKS}{GOES}", "USB RECOVERY"),
    "the power menu over the radio": (f"{RADIO}power,{W}{W}expect:quiet,{ASKS}{W}expect:quiet,expect:air=0,{NO}wait:3000,expect:air=3,expect:wired,gaps:0,", ""),
    "the recorder": (f"{MEMOS}{ASKS}{NO}expect:screen=12,play,wait:3000,play,{W}back,wait:900,", "", {}, (2, 4)),
    "a recording goes on": (f"{MEMOS}play,wait:3000,{ASKS}wait:1000,{NO}expect:screen=4,wait:3000,play,{W}back,wait:900,", "", {}, (7, 9)),
    "a recording is saved": (f"{MEMOS}play,wait:3000,{ASKS}{GOES}", "USB RECOVERY", {}, (6, 9)),
    "a recording is saved at once": (f"{MEMOS}play,wait:3000,pc:now,wait:1500,{NEVER}", "USB RECOVERY", {}, (2, 4)),
    "the cable comes out meanwhile": (f"{ASKS}wait:1000,usb:0,{W}{HOME}expect:wish=1,expect:bus=0,wait:9000,{HOME}usb:1,wait:1500,expect:bus=1,{ASKS}{GOES}", "USB RECOVERY"),
    "in and out, for all sorts of times": ("wait:500," + "".join(f"usb:0,wait:{n},usb:1,wait:{n * 7 % 2300}," for n in (1, 7, 40, 90, 99, 100, 101, 130, 300, 1000, 40, 7, 90))
                                          + f"wait:1500,expect:answers>30,{ASKS}{NO}{LIQUID}", ""),
    "in and out while a song plays": (f"{SONG}" + "usb:0,wait:170,usb:1,wait:1400," * 20 + "expect:speaker,gaps:0,", ""),
    "only a charger": (f"{HOME}wait:3000,{HOME}wait:60000,{LIQUID}next,{W}{HOME}", "", {"PC": None}),
    "a computer that never stops asking": (f"{SONG}back,{W}back,{W}back,{W}{NEXT * 5}{NEXT * 7}wait:3000,expect:speaker,expect:answers>1500,gaps:0,", "", {"ASK": "3000"}),
}


def card(at):
    with open(at, "wb") as f:
        f.truncate(36 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", at], check=True, capture_output=True)
    v, n = fat.Volume(fat.opened(at)), 22050 * 2 * 120
    song = b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)
    v.add("/Music")
    v.add("/Music/Test")
    for name in "ab":
        v.add(f"/Music/Test/{name}.wav", song)
    v.settle()


def run(name, d, steps, end, more=None, memo=None):
    """What is wrong. memo: from how many to how many seconds the recording has to be that is on the card afterwards"""
    at = f"{d}/{abs(hash(name))}.img"
    subprocess.run(["cp", "--sparse=always", f"{d}/card.img", at], check=True)
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "ASK": "10", **(more or {})}
    if env.pop("CHARGING", ""):
        env["KEPT"] = f"{at}.kept"
        Path(env["KEPT"]).write_bytes(struct.pack("<4I", *kept.pack({"look": 7, "vol": 12, "scr_off": 2, "charge_dark": 1})))
    r = subprocess.run([SIM, at, "wait:3500," + steps.rstrip(",")], capture_output=True, text=True, env={k: v for k, v in env.items() if v is not None})
    out, wrong = r.stdout + r.stderr, []
    if r.returncode or "FAILED" in out or (end or "done: ") not in out.splitlines()[-1]:
        wrong.append(out[-500:])
    v = fat.Volume(fat.opened(at))
    wrong += [str(x) for x in v.check()]
    if memo:
        there = [Mp3(b, d, "nothing") for p, b in v.files().items() if p.startswith("/REC/") and p.endswith(".MP3")]
        if len(there) != 1 or not there[0].says or not memo[0] <= there[0].secs <= memo[1]:
            wrong.append(f"recordings: {[str(m) for m in there]}")
    os.remove(at)
    return wrong


def main():
    bad = 0
    names = [n for n in SCENES if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        card(f"{d}/card.img")
        for n, wrong in zip(names, pool.map(lambda n: run(n, d, *SCENES[n]), names)):
            print(("FAIL  " if wrong else "ok    ") + n + "".join("\n      " + w for w in wrong), flush=True)
            bad += bool(wrong)
    print(f"{bad} failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
