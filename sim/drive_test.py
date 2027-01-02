#!/usr/bin/env python3
"""Copying files over the cable (os/src/usbapp.c): what the player shows while a computer has its storages as drives, the choice when the
cable goes in, and what is in the storages afterwards: every file that was copied, and nothing damaged, whatever happens in between. The
computer is pcdisk.c; the drives themselves are tested by os/host/usbdisk_test.c.
drive_test.py [part of a name]...   JOBS processes at a time (4), SEED for the random scenes (1), MANY: how many of these (6). "anything N" is
any single one of them."""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import fat
from rows import ENTRY, RECORDER, ROW
from wakes import BELLS, EVERY, NEVER, WEEKDAYS, alm, chip, moment, wake

SIM = Path(__file__).resolve().parent / "sim"
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
W = "wait:300,"
NEXT = "next,wait:120,"
OPEN = NEXT * 5 + "play,wait:300," + "down,wait:200," * ROW["copy"] + "play,"
THERE = "until:text=Connected$,"
READY = OPEN + THERE
SONG = f"play,{W}play,{W}play,{W}{W}expect:screen=100,"
RADIO = f"ladder:700,{NEXT * 4}play,wait:4300,expect:screen=10,expect:air=3,"
CHOICE = "until:text=Just charge$,"
CARD, OWN = "pc:card=CARD,", "pc:own=OWN,"  # the computer copies the new songs
DONE_COPYING = "until:text=then unplug it$,"
UNPLUG = "wait:500,pc:eject,until:text=Unplug now$,wait:300,pc:kept,"
EJECT = DONE_COPYING + UNPLUG
OUT = "usb:0,wait:3000,"
MUSIC = "expect:screen=1,expect:text=New$,"  # the new folder is there
HOME = "expect:screen=0,"
LIQUID = "expect:screen=12,"  # it shows how full the battery is, and any button leads back to Home (looks_test.py)
NO_LIQUID = NEXT * 5 + f"play,{W}" + "down,wait:200," * ROW["charge"] + f"play,{W}expect:text=Dark$,back,{W}back,{W}{HOME}"
ALL = CARD + EJECT + OUT + MUSIC
LEFT = "wait:2000,pc:kept,play,wait:1500,expect:screen=1,"  # what came before the cable was out is there
TORN = "until:text=Too early$,"
STOPS = "pc:hang,m,until:text=One moment$,"  # in the middle of a transfer the computer says nothing any more. The key: nothing counts that was on the screen before
AGAIN = "wait:1000,m,usb:1,until:text=Connected$,wait:500,"
BOTH = {"BUILTIN": "own", "BUILTIN_WRITE": "0"}
LOCKED = {"BUILTIN": "own"}  # the built-in storage can only be read
ONLY = {"BUILTIN": "own", "CARDS": "none"}
RUNS, CLOSED = "done: ", "RESTART"  # CLOSED: the player starts anew, as its own storage has closed
RINGS, RECORDS, SERVES = 2, 3, 5  # USB_* in os/src/usbdev.h
ASKS = f"pc:show,{THERE}expect:wish={SERVES},expect:screen=12,"
BACK = f"{HOME}expect:wish=0,"
DONE = f"pc:done,wait:2500,{BACK}"
MEMOS = f"down,wait:120,down,wait:120,{RECORDER}wait:1300,expect:screen=12,"  # its list
CLOCK = "2026-12-30 06:59:"
SEVEN = "clock:2026-12-30 07:00:01,"
COMES = f"{SEVEN}wait:1000,expect:rings=1,expect:light,expect:text=Alarm$,expect:text=7:00$,expect:text=Any button: later$,expect:text=Hold \ue001 Off$,"
RINGS_NOW, RINGS_24 = COMES + "expect:text=am$,", COMES + "expect:notext=am$,"  # the second: with 24 hours chosen
SILENT = "wait:900,expect:rings=0,expect:quiet,expect:text=Copy files$,"  # after a key: the page is what it was
IT_RINGS = "expect:rings=1,expect:text=First light$,ladder:560,wait:1300,ladder:837,wait:4000,expect:rings=0,"  # all the rest is done by the program that rings elsewhere
ANSWERED = "expect:rings=0,expect:armed=1,expect:alarm=07:07:02,"  # it comes again in eight minutes; the clock has the minute before that
ALL_OFF = "expect:rings=0,expect:armed=1,expect:alarm=06:59:02,"
AT_SEVEN = {"CLOCK": CLOCK + "00"}  # each storage has the file with the alarm
SLOWLY = {"PCSLOW": "300", **AT_SEVEN}
OFF = f"ladder:560,wait:1500,ladder:837,{SILENT}"
SWAP = {**AT_SEVEN, "CARDS": "swap"}  # the alarm is at seven, and =CARD puts a file there that says eight
EIGHT = "expect:rings=0,expect:armed=1,expect:alarm=07:59:02,"
LATER = "clock:2026-12-30 07:07:58,until:rings=1,wait:2000,"  # eight minutes later
CROWD = [f"{6 + i // 12:02}:{i % 12 * 5:02}" for i in range(24)]  # from six on, every five minutes
TIMER = "down,wait:120," * 2 + f"play,{W}" + NEXT * ENTRY["clock"] + f"play,{W}" + "next,wait:150," * 3 + "down,wait:120," * 5 + "play,wait:120," + "back,wait:200," * 4  # for half a minute
MONKEY = ["back", "play", "next", "down", "m", "prev", "power", "usb:0", "usb:1", "usb:1", "cardout", "cardin", "cardin", CARD[:-1], CARD[:-1], OWN[:-1], "pc:eject", "pc:leave",
          "pc:sleep", "pc:wake", "pc:reset", "pc:read=own", "pc:read=card", "pc:back", "pc:play", SEVEN[:-1], "wait:50", "wait:300", "wait:300", "wait:1000", "wait:3000", "wait:9000"]

SCENES = {
    # name: steps, which storages have the new songs then, how the simulator ends, other variables
    "a card": (READY + "expect:drives=1," + ALL, "card"),
    "what begins it is read the third time": (OPEN + f"{W}expect:screen=6,expect:text=Can't open: try again$,wait:3000,play,{W}expect:screen=6,expect:drives=0,play,{THERE}" + ALL, "card", RUNS, {"NOPART": "1-2"}),
    "both storages": (READY + "expect:drives=2,expect:text=Player or SD card$,expect:text=Copy songs to the folder Music$," + OWN + CARD + "until:pc=0," + EJECT + OUT + MUSIC, "card own", RUNS, BOTH),
    "the built-in storage only": (READY + "expect:drives=1,expect:text=Copy songs to the folder Music$,expect:notext=SD card," + OWN + EJECT + OUT + MUSIC, "own", RUNS, {**ONLY, "BUILTIN_WRITE": "0"}),
    "the built-in storage can only be read": (READY + "expect:text=Use the SD card$,pc:read=own," + CARD + "until:pc=0," + EJECT + OUT + MUSIC, "card", RUNS, LOCKED),
    "nothing can be written": (READY + "expect:text=You can only copy from the player$,expect:drives=1,pc:read=own,until:text=Reading$,until:pc=0,"
                               f"back,{W}expect:text=Still in use$,down,{W}play,wait:1500,expect:screen=6,", "", RUNS, ONLY),
    "nothing is there": (READY + "expect:text=Insert an SD card to copy files to it$,expect:drives=0,back,wait:1500,expect:screen=6,", "", RUNS, {"CARDS": "none"}),
    "a locked card": (READY.replace(OPEN, "readonly:2,cardout,wait:2000,cardin,wait:2000," + OPEN) + "expect:drives=2,expect:text=The card is locked$,expect:text=Copy songs to the folder Music$," + OWN + EJECT + OUT + MUSIC, "own", RUNS, BOTH),
    "a locked card, and nothing else can be written": (READY.replace(OPEN, "readonly:2,cardout,wait:2000,cardin,wait:2000," + OPEN) + "expect:text=The card is locked$,expect:text=You can only copy from the player$,", "", RUNS, LOCKED),
    "M and Play stop nothing": (READY + W + f"back,{W}expect:text=Still in use$,m,{W}play,{W}expect:text=Connected$," * 3 + "expect:screen=12,", "", RUNS, BOTH),
    **{f"{k} alone stops nothing": (READY + f"back,{W}expect:text=Still in use$," + f"{k},{W}" * 7 + f"back,{W}{k},{W}" * 4 + "expect:screen=12,expect:drives=2,", "", RUNS, BOTH) for k in ("next", "prev", "play", "back", "m")},
    "a card that is put in after all": (f"cardout,wait:2000,{READY}expect:text=You can only copy from the player$,cardin,until:drives=2,expect:text=Connected$,wait:600,expect:text=Use the SD card$," + ALL, "card", RUNS, LOCKED),
    "Windows": (READY + ALL, "card", RUNS, {"PCAS": "windows", **LOCKED}),
    "Windows, and nothing ejected": (READY + OWN + "until:text=Unplug now$," + OUT + MUSIC, "own", RUNS, {"PCAS": "windows", **BOTH}),
    "macOS": (READY + OWN + CARD + "until:pc=0," + EJECT + OUT + MUSIC, "card own", RUNS, {"PCAS": "mac", **BOTH}),
    "a slow card": (READY + CARD + "until:text=Copying$," + EJECT + OUT + MUSIC, "card", RUNS, {"WRITE": "1500", "SECTOR": "3000"}),
    "let go without ejecting": (READY + CARD + "until:pc=0," + DONE_COPYING + "pc:leave,until:text=Unplug now$," + OUT + MUSIC, "card"),
    "not let go at all": (READY + CARD + "until:pc=0," + DONE_COPYING + "wait:3000,usb:0,until:text=Unplugged$,wait:300,expect:text=the player first$,wait:9000," + MUSIC, "card"),
    "only looked at": (READY + "pc:read=card,until:text=Reading$,until:pc=0,wait:3000,expect:text=Connected$,usb:0,wait:2500,expect:screen=6,", ""),
    "a computer that sleeps": (READY + CARD + "until:pc=0,pc:sleep,until:text=Unplug now$,wait:20000,pc:wake," + DONE_COPYING + "until:pc=0,pc:eject,until:text=Unplug now$," + OUT + MUSIC, "card"),
    "it is pulled out while it sleeps": (READY + CARD + "until:pc=0,pc:sleep,until:text=Unplug now$," + OUT + MUSIC, "card"),
    "it begins afresh in the middle": (READY + CARD + "wait:500,pc:reset,wait:700,pc:reset,wait:400,expect:notext=No computer$," + EJECT + OUT + MUSIC, "card"),
    "out and in again": (READY + CARD + "until:text=Copying$,wait:100,usb:0," + TORN + "expect:drives=0,wait:1000,usb:1,until:drives=1," + CARD + EJECT + OUT + MUSIC, "card"),
    "ejected, and in again": (READY + CARD + EJECT + "usb:0,wait:600,usb:1," + "until:pc=0,until:drives=1,wait:500,pc:read=card,until:pc=0,pc:eject,until:pc=0," + OUT + MUSIC, "card"),
    "the computer stops in the middle": (READY + CARD + "until:text=Copying$,pc:hang,m,wait:4000,expect:text=Copying$,expect:notext=One moment,wait:2500,expect:text=One moment$,"
                                         "m,wait:30000,expect:notext=Copying,expect:pc=1,pc:on,until:text=Copying$," + EJECT + OUT + MUSIC, "card"),
    "it stops, and the cable comes out": (READY + CARD + f"until:text=Copying$,{STOPS}usb:0,until:text=Not all saved$,wait:300,expect:text=Reconnect the player and copy the last files again$,expect:notext=Too early,"
                                          f"expect:text=OK$,{AGAIN}" + CARD + EJECT + OUT + MUSIC, "card"),
    "it stops, and never goes on": (READY + CARD + f"until:text=Copying$,{STOPS}m,wait:55000,expect:notext=Not all saved,expect:drives=1,until:text=Not all saved$,wait:300,"
                                    f"expect:text=Reconnect the player and copy the last files again$,wait:9000,usb:0,{AGAIN}" + CARD + EJECT + OUT + MUSIC, "card"),
    "it stops while it reads": (READY + f"pc:read=card,until:text=Reading$,{STOPS}m,wait:55000,expect:drives=1,until:text=Connected$,wait:3000,expect:drives=1,expect:notext=Not all saved,", ""),
    "a loose contact": (OPEN + "usb:0,wait:20,usb:1," * 9 + THERE + ALL, "card"),
    "stopped at the player": (READY + CARD + f"until:text=Copying$,back,{W}expect:text=Still in use$,play,{W}expect:screen=12,back,{W}down,{W}play,wait:1500,expect:screen=1,", ""),
    "Back when nobody needs it": (READY + CARD + EJECT + f"back,wait:1500,{MUSIC}", "card"),
    "Back without a computer": (OPEN + f"{W}expect:text=Plug it in$,back,{W}expect:screen=6,", "", RUNS, {"USB": None}),
    "the cable comes later": (OPEN + f"{W}expect:text=Plug it in$,wait:4000,usb:1,{THERE}" + ALL, "card", RUNS, {"USB": None}),
    "nobody comes": (OPEN + f"until:text=No computer$,wait:310000,next,{W}expect:screen=6,", "", RUNS, {"PC": None}),
    "the power menu": (READY + CARD + f"until:text=Copying$,power,{W}expect:text=Stay on$,until:pc=0,back,{W}" + EJECT + OUT + MUSIC, "card"),
    "the power menu, and the storage in the player": (READY + OWN + f"until:text=Copying$,power,{W}expect:text=Stay on$," + f"down,{W}" * 6 + f"until:pc=0,back,{W}" + EJECT + OUT + MUSIC, "own", RUNS, BOTH),
    "the power menu while the storage in the player is read": (READY + "pc:read=own,until:text=Reading$," + f"power,{W}expect:text=Stay on$," + f"down,{W}" * 6 + f"back,{W}until:pc=0,", "", RUNS, LOCKED),
    "switched off meanwhile": (READY + CARD + f"until:text=Copying$,power,{W}play,wait:9000,", "", "POWER OFF"),
    "in the dark": (READY + "wait:45000," + CARD + "wait:15000,expect:pc=1,expect:dark,wait:25000,expect:pc=0,expect:light,", "card", RUNS, {"PCSLOW": "1300"}),
    "it lights up when it is done": (READY + "wait:60000,expect:dark," + CARD + "wait:3000,expect:pc=0,expect:dark,wait:4000,expect:light,", "card"),
    "an alarm while it copies": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "expect:text=Copying$,expect:pc=1,wait:1000,next," + SILENT + "expect:text=Copying$,expect:pc=1," + EJECT + OUT + MUSIC
                                 + ANSWERED + f"reset,wait:5000,{HOME}" + ANSWERED, "card", RUNS, SLOWLY),
    "an alarm while it copies to the player": (READY + OWN + "until:text=Copying$," + RINGS_NOW + "wait:1000,play," + SILENT + "expect:pc=1," + EJECT + OUT + MUSIC + ANSWERED, "own", RUNS, {**SLOWLY, **BOTH}),
    "an alarm while it copies as fast as it can": (READY + OWN + CARD + "until:text=Copying$," + RINGS_NOW + "wait:1000,down," + SILENT + "until:pc=0," + EJECT + OUT + MUSIC + ANSWERED, "card own", RUNS, {**AT_SEVEN, **BOTH}),
    "an alarm while it reads": (READY + "pc:read=own,until:text=Reading$," + RINGS_NOW + "expect:text=Reading$,expect:pc=1,wait:1000,m," + SILENT + "until:pc=0,wait:2500,expect:text=Connected$," + ANSWERED, "", RUNS, {**AT_SEVEN, **LOCKED, "NAND": "1500"}),
    "an alarm while nothing happens": (READY + "wait:60000,expect:dark," + RINGS_NOW + f"wait:1000,back,{SILENT}expect:screen=12,expect:text=Connected$,wait:3000,{ANSWERED}", "", RUNS, {"CLOCK": "2026-12-30 06:50:00"}),
    "an alarm on the day before one that is left out": (READY + RINGS_NOW + f"wait:1000,back,{SILENT}" + ANSWERED, "", RUNS, {**AT_SEVEN, "CARDS": "skip"}),
    "an alarm with numbers that this version does not know": (READY + RINGS_NOW + f"expect:aloud,wait:20000,expect:rings=1,expect:aloud,back,{SILENT}" + ANSWERED, "", RUNS, {**AT_SEVEN, "CARDS": "later"}),
    "an alarm that only the clock knows": ("clock:2026-12-30 06:50:00" + chip("2026-12-30 07:00", 0) + "," + READY + RINGS_NOW + f"wait:1000,back,{SILENT}" + ANSWERED, "", RUNS, {"CARDS": "bare"}),
    "an alarm that only the clock knows, as loud as it was chosen": ("clock:2026-12-30 06:50:00" + chip("2026-12-30 07:00", 0, vol=6) + "," + READY + RINGS_NOW + f"expect:loud<150,wait:1000,back,{SILENT}", "", RUNS, {"CARDS": "bare"}),
    "an alarm that only the clock knows stays on its day": ("clock:2027-01-15 19:05:10" + chip("2027-01-18 07:00") + f",{READY}back,{W}expect:text=Still in use$,down,{W}play,wait:1500,expect:screen=6,back,{W}back,{W}expect:screen=0,"
                                                           + "prev,wait:120," * 2 + f"play,{W}" + NEXT * ENTRY["clock"] + "play,wait:900,expect:text=Mon 7:00 am$,", "", RUNS, {"CARDS": "bare"}),
    # the file could not be saved then, and still says 7:00, or a day that has been
    "an alarm that was put off, which the file does not know": (
        READY + ANSWERED + "clock:2026-12-30 07:08:01,wait:1000,expect:rings=1," + OFF + ALL_OFF, "", RUNS,
        {"CLOCK": "2026-12-30 07:01:00" + chip("2026-12-30 07:08")}),
    "two for a single day, and the clock was set since the file was written": (
        "readonly:2,cardout,wait:2000,cardin,wait:2000,clock:2027-01-05 06:50:00" + chip("2027-01-05 07:00", 0, set_before=1) + "," + READY
        + "expect:armed=1,clock:2027-01-05 07:00:01,wait:1000,expect:rings=1," + OFF + "expect:alarm=07:09,expect:armed=1,"
        + "clock:2027-01-05 07:10:01,wait:1000,expect:rings=1," + OFF + "expect:armed=0,", "", RUNS, {"CARDS": "older"}),
    "an alarm that nobody knew of before": (READY + SEVEN.rstrip(",") + chip("2026-12-30 07:00") + ",wait:1000,expect:rings=1,expect:text=Alarm$,expect:amp=1,wait:1000,back," + SILENT + "expect:screen=12", "", RUNS, {"CARDS": "bare"}),
    "an alarm while the computer sleeps": (READY + CARD + "until:text=Copying$,wait:300,pc:sleep,wait:100," + SEVEN + f"wait:7000,expect:rings=1,wait:1500,play,{SILENT}pc:wake," + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "a press when the alarm begins is no answer": (READY + SEVEN + "down,wait:100," * 7 + "wait:1500,expect:rings=1," + "voldn,wait:900,expect:rings=0,expect:text=Connected$,", "", RUNS, AT_SEVEN),
    "a button that was down before the alarm": (READY + "ladder:400,wait:400," + SEVEN + "wait:4500,expect:rings=1,expect:text=Any button: later$,wait:6000,expect:rings=1,ladder:837,wait:600,expect:rings=1,m,wait:900,expect:rings=0,expect:screen=12,", "", RUNS, AT_SEVEN),
    "a button held during the alarm": (READY + RINGS_NOW + "ladder:560,wait:4000,expect:text=Copy files$,ladder:837,wait:100,expect:rings=1,wait:500,expect:screen=12,expect:text=Connected$," + ALL_OFF, "", RUNS, AT_SEVEN),
    "an alarm, and the buttons are locked": (READY + f"power,{W}down,{W}play,wait:4000," + RINGS_NOW + f"wait:1000,m,{SILENT}down,{W}expect:text=Hold \ue001 to unlock$,", "", RUNS, AT_SEVEN),
    "the power menu while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "wait:1000,pc:power,wait:3000,expect:quiet,expect:text=Stay on$,until:pc=0,back," + SILENT + EJECT + OUT + MUSIC, "card", RUNS, AT_SEVEN),
    "an alarm in the power menu": (READY + f"power,{W}expect:text=Stay on$," + RINGS_NOW + f"wait:1000,back,{SILENT}expect:text=Connected$,", "", RUNS, AT_SEVEN),
    "an alarm while it asks whether to stop": (READY + CARD + f"until:text=Copying$,back,{W}expect:text=Still in use$," + RINGS_NOW + "wait:1000,back," + SILENT + "expect:notext=Still in use," + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "nobody hears the alarm": (READY + RINGS_NOW + "expect:loud>200,expect:amp=1,wait:170000,expect:rings=1,wait:12000,expect:rings=0,expect:text=Copy files$,expect:alarm=07:10:02,wait:450000,expect:rings=0,wait:40000,expect:rings=1,"
                               "wait:184000,expect:rings=0,wait:480000,expect:rings=1,wait:185000,expect:rings=0,expect:screen=12,expect:text=Connected$,wait:400000,expect:rings=0,expect:screen=12,expect:text=Connected$,"
                               f"back,{W}back,{W}down,{W}play,wait:1500,expect:screen=12,expect:text=Missed$,{ALL_OFF}", "", RUNS, AT_SEVEN),
    "nobody hears one, and the next one comes three times as well": (READY + RINGS_NOW + "".join(f"wait:184000,expect:rings=0,clock:2026-12-30 {t}:58,wait:4000,expect:rings=1," for t in ("07:10", "07:21"))
                               + "wait:184000,expect:rings=0,clock:2026-12-30 07:29:58,wait:4000,expect:rings=1,wait:184000,expect:rings=0,expect:alarm=07:40:02,", "", RUNS, {**AT_SEVEN, "CARDS": "two"}),
    "nobody hears one that takes three minutes to get loud": (READY + RINGS_NOW + "expect:loud<120,wait:200000,expect:rings=1,expect:loud>200,wait:150000,expect:rings=1,wait:15000,expect:rings=0,expect:alarm=07:13:02,",
                                                              "", RUNS, {**AT_SEVEN, "CARDS": "slow"}),
    "24 alarms, one after the other": (READY + "".join(f"clock:2026-12-30 {t}:01,wait:1000,expect:rings=1,wait:900,{OFF}" for t in CROWD), "", RUNS, {"CLOCK": "2026-12-30 05:59:00", "CARDS": "many"}),
    "nine working days": (READY + "".join(f"clock:2026-12-{d:02} {t}:01,wait:1000,expect:rings=1,wait:900,{OFF}" for d in (7, 8, 9, 10, 11, 14, 15, 16, 17) for t in ("07:00", "07:30"))
                          + "clock:2026-12-19 07:00:01,wait:3000,expect:rings=0,", "", RUNS, {"CLOCK": "2026-12-07 06:59:00", "CARDS": "two"}),
    "it is pulled out while the second one rings": (READY + RINGS_NOW + "wait:900," + OFF + "clock:2026-12-30 07:30:01,wait:2000,expect:rings=1,usb:0,wait:15000,expect:screen=12,expect:aloud," + IT_RINGS + ALL_OFF, "", RUNS, {**AT_SEVEN, "CARDS": "two"}),
    "the alarm in headphones": ("ladder:660,wait:500," + READY + SEVEN + "wait:2500,expect:rings=1,expect:amp=1,expect:loud<177,play," + SILENT + "expect:amp=0,", "", RUNS, AT_SEVEN),
    "the timer": (TIMER + f"{ASKS}{CARD}wait:9000,expect:rings=0,until:rings=1,wait:300,expect:text=Timer$,expect:text=Press any button$,wait:1500,play,{SILENT}until:pc=0,{DONE}wait:3000,expect:rings=0,", "card"),
    "it is pulled out while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "usb:0,wait:1500,expect:text=Too early$,expect:text=Any button: later$,expect:rings=1,play," + SILENT + "expect:text=Too early$,"
                                               + "usb:1,until:drives=1," + CARD + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "it is over while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + EJECT + "usb:0,wait:4000," + IT_RINGS + "expect:screen=0," + ALL_OFF, "card", RUNS, AT_SEVEN),
    "the program is done while the alarm rings": (f"{ASKS}{CARD}until:text=Copying$,{RINGS_NOW}until:pc=0,pc:done,wait:3000,expect:wish=0,expect:drives=0,{IT_RINGS}{BACK}{ALL_OFF}", "card", RUNS, AT_SEVEN),
    "USB recovery while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "pc:go,until:text=The computer$,wait:1500,expect:quiet,back,wait:2500,expect:rings=1,play," + SILENT + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "switched off while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "pc:now,wait:1500,expect:screen=99", "", "USB RECOVERY", SLOWLY),
    "other alarms come from the computer, and one rings": (READY + CARD + "until:pc=0," + RINGS_NOW + "wait:1000," + OFF + UNPLUG + OUT + EIGHT, "", RUNS, SWAP),
    "other alarms come from the computer, and one is put off": (
        READY + RINGS_NOW + "wait:1000,m," + SILENT + CARD + "until:pc=0," + UNPLUG + OUT + ANSWERED + LATER + IT_RINGS + EIGHT, "", RUNS, SWAP),
    "other alarms come from the computer, and it is pulled out while one rings": (
        READY + CARD + "until:pc=0," + RINGS_NOW + "usb:0,wait:12000," + IT_RINGS + EIGHT, "", RUNS, SWAP),
    "other alarms come from the computer, and nobody hears one": (
        READY + CARD + "until:pc=0," + RINGS_NOW + "wait:184000,expect:rings=0,wait:480000,expect:rings=1," * 2 + "wait:185000,expect:rings=0,"
        + UNPLUG + OUT + "expect:text=Missed$,expect:text=7:00$," + EIGHT, "", RUNS, SWAP),
    "other alarms come from the computer, and none rings": (  # the clock knows the old one, and that rings once more
        READY + CARD + "until:pc=0," + UNPLUG + OUT + ALL_OFF + "clock:2026-12-30 06:59:58,until:rings=1,wait:2000," + IT_RINGS + EIGHT, "", RUNS,
        {**SWAP, "CLOCK": "2026-12-30 06:50:00"}),
    "the first alarms come from the computer": (
        READY + "expect:armed=0," + CARD + "until:pc=0," + UNPLUG + OUT + EIGHT, "", RUNS, {**AT_SEVEN, "CARDS": "bare"}),
    "an older copy comes from the computer, and one is put off": (  # it is in there, too: so it comes again with its own sound
        READY + RINGS_NOW + "wait:1000,m," + SILENT + CARD + "until:pc=0," + UNPLUG + OUT + ANSWERED + LATER + "expect:text=Bells$,", "", RUNS,
        {**AT_SEVEN, "CARDS": "bells"}),
    "what it needs cannot be read, and an alarm": (OPEN + f"{W}expect:text=Can't open: try again$,expect:drives=0,{SEVEN}wait:3000,{IT_RINGS}{ALL_OFF}", "", RUNS, {**AT_SEVEN, "NOPART": "2-99"}),
    "a card that takes nothing more": (READY + CARD + "until:text=Copying$,wait:400,readonly:1,until:text=Not all saved$,wait:300,expect:text=Reconnect the player and copy the last files again$,"
                                       "expect:notext=Unplug now,wait:60000,expect:text=Not all saved$,usb:0,wait:9000,expect:text=Not all saved$,expect:text=OK$,readonly:0,usb:1," + THERE + ALL, "card", RUNS, {"PCSLOW": "300"}),
    "the same with a computer that ejects it": (READY + CARD + "until:text=Copying$,wait:400,readonly:1,until:text=Not all saved$,until:pc=0,pc:eject,until:pc=0,wait:2500,expect:text=Not all saved$,expect:notext=Unplug now,readonly:0,back,"
                                                "wait:1500,expect:screen=1,", "", RUNS, {"PCSLOW": "300"}),
    "it takes the last of it no more": (READY + CARD + f"until:text=Copying$,back,{W}down,{W}readonly:1,play,until:text=Not all saved$,expect:screen=1,", "", RUNS, {"WRITE": "1500"}),
    "the player's storage takes nothing more": (READY + OWN + "until:text=Not all saved$,wait:300,expect:text=Reconnect the player and copy the last files again$,until:pc=0,wait:20000,expect:text=Not all saved$,usb:0,"
                                                "wait:9000,expect:text=Not all saved$,expect:text=OK$,usb:1,wait:9000,", "", CLOSED, {**BOTH, "BUILTIN_WRITE": "40"}),  # with a new start it does
    "the same, and somebody presses OK": (READY + OWN + f"until:text=Not all saved$,wait:300,usb:0,wait:2000,play,until:screen=1,until:text=Not all saved$,usb:1,{CHOICE}play,wait:9000,", "", CLOSED, {**BOTH, "BUILTIN_WRITE": "40"}),
    "the same, and a program copies": (f"{NO_LIQUID}{ASKS}{OWN}until:text=Not all saved$,until:pc=0,pc:done,until:text=Not all saved$,wait:90000,expect:dark,usb:0,wait:90000,", "", CLOSED, {**BOTH, "BUILTIN_WRITE": "40"}),  # not while the computer is there
    "and so do the drives": (f"{SONG}shut,usb:1,{CHOICE}expect:speaker,play,wait:9000,", "", CLOSED, {**BOTH, "USB": None}),
    "after such a start it asks": (f"{CHOICE}play,{THERE}", "", RUNS, {"LASTHOW": "9"}),
    "a storage that stays closed": ("shut," + READY + "expect:text=Use the SD card$,pc:read=own," + ALL + "wait:9000," + MUSIC, "card", RUNS, {**BOTH, "LASTHOW": "9:3"}),
    "the card comes out": (READY + CARD + "until:text=Copying$,cardout,wait:6000,expect:drives=1,cardin,wait:4000,until:drives=2,pc:read=own,until:pc=0,expect:screen=12,", "", RUNS, LOCKED),
    "buttons over the cable": (READY + CARD + f"wait:300,pc:down,{W}pc:back,until:text=Still in use$,pc:back,{W}" + EJECT + OUT + MUSIC, "card"),
    "USB recovery": (READY + CARD + "until:text=Copying$,wait:200,pc:go,until:text=The computer$,wait:5500,expect:screen=99", "", "USB RECOVERY"),
    "USB recovery refused": (READY + CARD + "until:text=Copying$,wait:200,pc:go,until:text=The computer$,back,wait:300," + EJECT + OUT + MUSIC, "card"),

    "the choice": (f"{HOME}wait:1000,usb:1,{CHOICE}play,{THERE}" + ALL, "card", RUNS, {"USB": None}),
    "just charge": (f"usb:1,{CHOICE}down,{W}play,{W}{LIQUID}play,{W}{HOME}wait:20000,{LIQUID}expect:notext=Just charge,usb:0,wait:1500,{HOME}usb:1,{CHOICE}back,{W}{LIQUID}", "", RUNS, {"USB": None}),
    "nobody chooses": (f"usb:1,{CHOICE}wait:13000,{LIQUID}next,{W}{HOME}wait:5000,{HOME}", "", RUNS, {"USB": None}),
    "the cable is out before anybody chooses": (f"usb:1,{CHOICE}usb:0,{W}{HOME}next,{W}prev,{W}usb:1,{CHOICE}play,{THERE}", "", RUNS, {"USB": None}),
    "a charger": (f"usb:1,wait:5000,{HOME}expect:notext=Just charge,", "", RUNS, {"USB": None, "PC": None}),
    "a cable that was in at the start": (f"wait:5000,{HOME}expect:notext=Just charge,", ""),
    "it has switched the player on": (f"{CHOICE}play,{THERE}", "", RUNS, {"LASTHOW": "1"}),
    "the choice in the dark": (f"wait:60000,expect:dark,usb:1,{CHOICE}expect:light,wait:13000,{LIQUID}", "", RUNS, {"USB": None}),
    "the choice with locked buttons": (f"power,{W}down,play,{W}usb:1,{CHOICE}wait:13000,next,{W}expect:text=Hold \ue001 to unlock$,{HOME}", "", RUNS, {"USB": None}),
    "the choice while a song plays": (f"{SONG}usb:1,{CHOICE}expect:speaker,wait:13000,expect:screen=100,expect:speaker,gaps:0,usb:0,{W}forget,usb:1,{CHOICE}play,{THERE}expect:quiet,{ALL}", "card", RUNS, {"USB": None}),
    "the choice in a list": (f"play,{W}play,{W}expect:screen=1,usb:1,{CHOICE}play,{THERE}{ALL}", "card", RUNS, {"USB": None}),
    "the radio goes on": (f"{RADIO}usb:1,wait:5000,expect:screen=10,expect:air=3,expect:notext=Just charge,gaps:0,", "", RUNS, {"USB": None}),
    "a recording goes on": (f"{MEMOS}play,wait:2000,expect:screen=4,usb:1,wait:4000,expect:screen=4,expect:notext=Just charge,play,{W}back,wait:900,expect:screen=12,", "", RUNS, {"USB": None}),
    "without any song": (f"play,{W}play,{THERE}expect:text=Copy songs to the folder Music$," + ALL, "card", RUNS, {"CARDS": "empty"}),

    # a program on the computer wants the drives, and nobody touches the player (usb.py)
    "a program copies": (f"{HOME}{ASKS}expect:text=The computer is copying$,{CARD}until:text=Copying$,until:pc=0,until:text=The computer says when it is done$,wait:9000,expect:screen=12,{DONE}play,{W}expect:text=New$,", "card"),
    "a program copies to both": (f"{ASKS}{OWN}{CARD}until:pc=0,wait:2500,expect:text=The computer says when it is done$,{DONE}", "card own", RUNS, BOTH),
    "it ejects them instead": (f"{ASKS}{CARD}until:pc=0,pc:eject,until:pc=0,wait:1500,{BACK}", "card"),
    "it is ended, and leaves them": (f"{ASKS}pc:leave,until:pc=0,wait:26000,expect:screen=12,wait:9000,{BACK}", ""),
    "it takes its time": (f"{ASKS}wait:50000,expect:screen=12,{CARD}until:pc=0,wait:50000,expect:screen=12,expect:notext=Unplug now,{DONE}", "card"),
    "it only wants to read": (f"{ASKS}expect:drives=1,pc:read=own,until:pc=0,{DONE}", "", RUNS, ONLY),
    "it asks twice": (f"pc:done,{W}expect:wish=0,{ASKS}pc:show,wait:3000,expect:wish={SERVES},expect:drives=1,{CARD}until:pc=0,{DONE}{ASKS}{DONE}", "card"),
    "it asks while the Library shows a letter": (NEXT * 3 + f"play,{W}" + NEXT * ENTRY["library"] + f"play,{W}until:done,play,wait:900,next,wait:100,expect:text=U$,{ASKS}{CARD}until:pc=0,{DONE}", "card"),  # that lies in its memory
    "it asks while the drives are there": (f"{READY}{CARD}until:pc=0,pc:show,{W}expect:wish={SERVES},until:text=The computer says when it is done$,{DONE}", "card"),
    "it asks while the choice is there": (f"usb:1,{CHOICE}{ASKS}{DONE}", "", RUNS, {"USB": None}),
    "it asks in the power menu": (f"power,{W}expect:text=Stay on$,{ASKS}{DONE}", ""),
    "it asks in the dark": (f"{NO_LIQUID}wait:60000,expect:dark,{ASKS}expect:light,{DONE}", ""),
    "it asks while the liquid shows the battery": (f"wait:14000,{LIQUID}{ASKS}expect:text=The computer is copying$,{DONE}", ""),
    "it asks in the settings": (f"{NEXT * 5}play,{W}expect:screen=6,{ASKS}{DONE}", ""),
    "it asks while a song plays": (f"{SONG}expect:speaker,{ASKS}expect:quiet,pc:read=card,until:pc=0,{DONE}expect:text=Continue your song?$,play,{W}{W}expect:speaker,", ""),
    "it asks while the radio plays": (f"{RADIO}{ASKS}expect:air=0,{DONE}", ""),
    "it asks in the recorder": (f"{MEMOS}{ASKS}{DONE}", ""),
    "it asks while somebody looks at that page": (f"{READY}expect:text=Copy songs to$,pc:show,{W}expect:wish={SERVES},expect:text=The computer$,expect:text=is copying$,{CARD}until:pc=0,{DONE}", "card"),
    "not while something is recorded": (f"{MEMOS}play,wait:2000,pc:show,{W}expect:wish={RECORDS},expect:screen=4,wait:1000,play,{W}pc:show,{W}expect:wish={RECORDS},back,wait:900,expect:screen=12,{ASKS}{DONE}", ""),
    "not while an alarm rings": (f"clock:2026-12-30 07:00:01,wait:3000,expect:rings=1,pc:show,{W}expect:wish={RINGS},expect:rings=1,back,wait:4000,{ASKS}{DONE}", "", RUNS, AT_SEVEN),
    "it says twice that they may go": (f"{ASKS}{CARD}until:pc=0,pc:done,wait:60,pc:done,wait:2500,{BACK}", "card"),
    "it sends them away that somebody else opened": (f"{READY}{CARD}until:pc=0,wait:1500,pc:done,wait:2500,{BACK}", "card"),
    "it is pulled out while a program copies": (f"{ASKS}{CARD}until:text=Copying$,wait:300,usb:0,{TORN}wait:60000,expect:text=Too early$,play,{W}play,wait:2500,{BACK}", ""),
    "the same, and what puts the card in order cannot be read": (f"{ASKS}{CARD}until:text=Copying$,wait:300,usb:0,{TORN}pc:kept,play,wait:2500,{BACK}play,{W}expect:screen=1,", "",
                                                                 RUNS, {"NOPART": "COPY2"}),
    "somebody stops the program": (f"{ASKS}{CARD}until:text=Copying$,back,{W}expect:text=Still in use$,down,{W}play,wait:1500,{BACK}", ""),
    "a program copies, then USB recovery": (f"{ASKS}{CARD}until:text=Copying$,wait:200,pc:now,wait:1500,expect:screen=99", "", "USB RECOVERY"),
}


def songs():
    r = random.Random(5)
    return {f"/Music/New/New song {i + 1}.mp3": r.randbytes(n) for i, n in enumerate((1_300_000, 700_001, 40_000))}


def image(at, mb, sector, music, alarm=(("7:00", EVERY),), rise=0, day=0, next=NEVER):
    with open(at, "wb") as f:
        f.truncate(mb << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-S", str(sector), "-s", "1", at], check=True, capture_output=True)
    v, n = fat.Volume(fat.opened(at)), 22050 * 2 * 120
    song = b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)
    if music:
        for folder in "/Music", "/Music/Test":
            v.add(folder)
        for name in "ab":
            v.add(f"/Music/Test/{name}.wav", song)
    if alarm:
        # as long as the clock is not set, they wait
        v.add("/A02OS.ALM", alm(*(wake(t, days, rise=rise, day=day) for t, days in alarm), next=next))
    v.settle()


def copy(a, b):
    subprocess.run(["cp", "--sparse=always", a, b], check=True)


def prepare(d):
    image(f"{d}/card.img", 36, 512, True)
    image(f"{d}/own.img", 72, 1024, True)
    image(f"{d}/empty.img", 36, 512, False)
    image(f"{d}/blank.img", 72, 1024, False)
    image(f"{d}/bare.img", 36, 512, True, ())
    image(f"{d}/two.img", 36, 512, True, (("7:00", WEEKDAYS), ("7:30", WEEKDAYS)))
    image(f"{d}/slow.img", 36, 512, True, rise=3)
    image(f"{d}/skip.img", 36, 512, True, day=moment("2026-12-31 00:00") // 1440)
    image(f"{d}/older.img", 36, 512, True, (("7:00", 0), ("7:10", 0)), day=moment("2026-12-30 07:00") // 1440, next=moment("2026-12-30 07:00"))
    image(f"{d}/many.img", 36, 512, True, [(t, EVERY) for t in CROWD])
    bells = wake("7:00", EVERY, tune=BELLS)
    swapped = alm(wake("8:00", EVERY), wake("21:00", EVERY))
    files = {"swap.img": alm(wake("7:00", EVERY)), "swap.new": swapped, "bare.new": swapped, "bells.img": alm(bells, next=moment("2026-12-30 07:00")), "bells.new": alm(bells), "later.img": alm(wake("1087:00", 128, vol=200, rest=0, tune=7, rise=9, song=200))}
    for name, data in files.items():  # a computer puts another file of the alarms there
        copy(f"{d}/bare.img", f"{d}/{name}")
        v = fat.Volume(fat.opened(f"{d}/{name}"))
        v.add("/A02OS.ALM", data)
        v.settle()
    for name in "card", "own", "empty":  # as a computer leaves them that has copied the new songs
        copy(f"{d}/{name}.img", f"{d}/{name}.new")
        v = fat.Volume(fat.opened(f"{d}/{name}.new"))
        for folder in "/Music", "/Music/New":
            if folder != "/Music" or name == "empty":
                v.add(folder)
        for path, data in songs().items():
            v.add(path, data)
        v.settle()


def look(at, new, whole):
    """What is wrong with a storage: with the new songs, if they were to be copied, or perhaps not all of them"""
    v = fat.Volume(fat.opened(at))
    wrong = [str(x) for x in v.check()] if whole else []
    if new:
        there = v.files()
        wrong += [f"{path} is not as it was sent" for path, data in songs().items() if there.get(path) != data]
    return wrong


def run(name, d, steps, new, end="done: ", more=None):
    more = dict(more or {})
    at = f"{d}/{re.sub('[^a-z0-9]', '_', name)}"
    kind = more.pop("CARDS", "card")
    used = {"card": f"{at}.card"} if kind != "none" else {}
    if "BUILTIN" in more:
        used["own"] = more["BUILTIN"] = f"{at}.own"
    for which, file in used.items():
        copy(f"{d}/{kind if which == 'card' else which}.img", file)
    steps = steps.replace("=CARD", f"={d}/{kind}.new").replace("=OWN", f"={d}/own.new")
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "WRITE": "60", "SECTOR": "300", "NANDWRITE": "600", "NAND": "300", **more}
    r = subprocess.run([SIM, used.get("card", "none"), "wait:3500," + steps.rstrip(",")], capture_output=True, text=True, errors="replace",
                       env={k: v for k, v in env.items() if v is not None})
    said, wrong = "".join(x for x in r.stderr.splitlines(True) if "makecontext" not in x), []  # that is how pcdisk.c works
    if r.returncode or "FAILED" in r.stdout or not re.search(end, (r.stdout.splitlines() or [""])[-1]):
        wrong.append((r.stdout + said)[-700:].strip() if "ERROR" not in said else said[said.index("ERROR"):][:1800])
    for which, file in used.items():
        wrong += [f"{which}: {w}" for w in look(file, which in new.split(), which in new.split() or f"{which}=" not in steps)]
        os.remove(file)
    return wrong


KINDS = {"Music": "songs", "Photos": "photos", "Videos": "videos", "Books": "books"}


def folders_made(kind, place):
    """Before the computer looks, an empty storage has the four folders. One that has some of them gets the one that the page names. One that cannot be
    written stays as it is"""
    def scene(d):
        own, card = f"{d}/{kind}_{place}.own", f"{d}/{kind}_{place}.card"
        copy(f"{d}/blank.img", own)
        copy(f"{d}/{'bare' if place == 'some there' else 'empty'}.img", card)
        way = "" if kind == "Music" else NEXT * 3 + f"play,{W}" + NEXT * ENTRY[kind.lower()]
        says = f"expect:text=No {'music' if kind == 'Music' else KINDS[kind]} yet$,"
        env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "BUILTIN": own, **({} if place == "only read" else {"BUILTIN_WRITE": "0"})}
        r = subprocess.run([SIM, "none" if place == "no card" else card, f"wait:3500,{way}play,{W}{says}play,{THERE}expect:text=Copy {KINDS[kind]} to the folder {kind}$,pc:read=own,until:pc=0,usb:0,wait:2500"],
                           capture_output=True, text=True, errors="replace", env=env)
        wrong = [] if not r.returncode and r.stdout.splitlines()[-1].startswith("done: ") else [(r.stdout + r.stderr)[-700:].strip()]
        for at, should in (own, [] if place == "only read" else [*KINDS]), (card, [] if place == "no card" else ["Music", kind] if place == "some there" else [*KINDS]):
            there = fat.Volume(fat.opened(at))
            made = [n for n in KINDS if f"/{n}" in there.files()]
            wrong += [str(x) for x in there.check()] + [f"{at[-4:]}: {made}"] * (made != should)
            os.remove(at)
        return wrong
    return scene


def speed(d):
    """How fast a copy goes is told after half a second of it, and right from the first number on, whatever went over the cable before. Until then there is only how much it is"""
    at = f"{d}/speed.card"
    copy(f"{d}/card.img", at)
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "WRITE": "1500", "SECTOR": "3000"}
    steps = f"wait:3500,{READY}wait:3000,{CARD}until:text=Copying$,wait:4000,texts".replace("=CARD", f"={d}/card.new")
    r = subprocess.run([SIM, at, steps], capture_output=True, text=True, errors="replace", env=env)
    os.remove(at)
    said = [t for line in re.findall(r"^texts (.*)", r.stdout, re.M)[-1:] for t in line.split("|")]
    alone = [t for t in said if re.fullmatch(r"[\d.]+ [KM]B", t)]
    rates = [float(n) * (1000 if k == "M" else 1) for n, k in re.findall(r", ([\d.]+) ([KM])B/s", "|".join(said))]
    if r.returncode or len(rates) < 6:
        return [(r.stdout + r.stderr)[-700:].strip()]
    usual = sorted(rates)[len(rates) // 2]
    return [f"no sum without a speed before the first one: {said}"] * (not alone) + [f"it goes with {usual} KB/s, and says {rates[:6]}"] * (min(rates[:6]) < .7 * usual)


def first_what(d):
    """Somebody new reads first what to do, and then where that can be done. But if the card is locked that comes first"""
    wrong = []
    for kind, before, in_order in (
            ("both", "", ("the folder Music", "Player or SD card")),
            ("locked", "readonly:2,cardout,wait:2000,cardin,wait:2000,", ("The card is locked", "the folder Music"))):
        card, own = f"{d}/order_{kind}.card", f"{d}/order_{kind}.own"
        copy(f"{d}/card.img", card)
        copy(f"{d}/own.img", own)
        env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "BUILTIN": own, "BUILTIN_WRITE": "0"}
        r = subprocess.run([SIM, card, f"wait:3500,{before}{READY}wait:600,texts"], capture_output=True, text=True, errors="replace", env=env)
        said = (re.findall(r"^texts (.*)", r.stdout, re.M) or [""])[-1]
        places = [said.find(t) for t in in_order]
        if r.returncode or min(places) < 0 or places != sorted(places):
            wrong.append(f"{kind}: {said or (r.stdout + r.stderr)[-500:]}")
        os.remove(card)
        os.remove(own)
    return wrong


# what the computer has, and how large and of which kind the storage is
STORY = {"FAT12": (8, "mkfs.fat -F 12 -s 8"), "FAT16": (64, "mkfs.fat -F 16 -s 4"), "FAT32": (40, "mkfs.fat -F 32 -s 1"), "exFAT": (64, "mkfs.exfat -c 32K"),
         "in the player": (2400, "mkfs.fat -F 32 -S 1024 -s 32")}
NEW_SONG = "/Evening.mp3"


def in_more(was, to):
    """Home and More are where they were left: from that entry to this one"""
    n = ENTRY[to] - ENTRY[was]
    return "play,wait:500,expect:screen=11," + ("next,wait:120," if n > 0 else "prev,wait:120,") * abs(n) + "play,wait:900,expect:screen=12,"


def copies(present, new):
    """The computer in the story: it copies a song onto what is there. The first time it is cut off: then the name has arrived, and the song, but not that its
    place is taken. Nor where the next free one is"""
    copy(present, new)
    v = fat.Volume(fat.opened(new))
    is_first = not any("MEMO" in name for name in v.files())
    hint = v.get(v.ss, v.ss)
    e = v.add(NEW_SONG, random.Random(7).randbytes(700_000))
    v.settle()
    if not is_first:
        return
    e = next(e for e in v.tree() if e.path == NEW_SONG)
    for c in v.chain(e.start, e.whole, e.size):
        v.fat_set(c, 0)
        if v.ex:
            v.bit(c, 0)
    if v.kind == "FAT32":
        v.put(v.ss, hint)


def story(kind):
    """The cable comes out while a song is copied. Somebody records a memo, deletes the damaged song, records one more, and copies the song once more: all three are
    there and whole. The place that the song had was free for the table, and would be given to the first memo, and then to the second one, too"""
    def scene(d):
        import files_test  # noqa: PLC0415
        at, own = f"{d}/story_{kind}".replace(" ", "_"), kind == "in the player"
        with open(at, "wb") as f:
            f.truncate(STORY[kind][0] << 20)
        subprocess.run([*STORY[kind][1].split(), at], check=True, capture_output=True)
        record = f"play,wait:7000,back,until:text=Saved$,wait:2500,back,{W}back,{W}back,{W}{HOME}"
        copied = f"pc:{'own' if own else 'card'}={at}.new,until:pc=0,"
        menu = files_test.in_menu("delete").replace("down", "expect:text=Evening.mp3$,down", 1)
        delete = f"play,wait:900,{files_test.downs(5)}{menu}wait:900,down,{W}play,until:text=Deleted$,wait:3000," + f"back,{W}" * 3 + HOME
        steps = (f"wait:3500,{ASKS}{copied}wait:300,usb:0,{TORN}play,wait:2500,{HOME}{MEMOS}{record}{in_more('recorder', 'files')}{delete}{in_more('files', 'recorder')}{record}"
                 f"usb:1,wait:1500,{ASKS}{copied}wait:500,pc:eject,{DONE}{OUT}").rstrip(",")
        env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "REDRAW": "1", "USB": "1", "PC": "1", "WRITE": "60", "SECTOR": "300", "NANDWRITE": "600", "NAND": "300", "MIC": "1", "QUALITY": "2",
               "PCMAKES": f"'{sys.executable}' '{Path(__file__).resolve()}' --copies", **({"BUILTIN": at, "BUILTIN_WRITE": "0"} if own else {})}
        r = subprocess.run([SIM, "none" if own else at, steps], capture_output=True, text=True, errors="replace", env=env)
        v = fat.Volume(fat.opened(at))
        wrong = [] if not r.returncode and "FAILED" not in r.stdout and r.stdout.splitlines()[-1].startswith("done: ") else [(r.stdout + r.stderr)[-700:].strip()]
        wrong += [str(x).encode(errors="replace").decode() for x in v.check()][:12]
        there = v.files()
        memos = [data for name, data in there.items() if "MEMO" in name]
        for data in memos:  # the microphone of the simulator counts
            sound = struct.unpack(f"<{(len(data) - 16384) // 2}H", data[16384:])
            if len(sound) < 100_000 or any(b - a & 0xFFFF != 1 for a, b in zip(sound, sound[1:])):
                wrong.append(f"a memo of {len(data)} bytes is not what was heard")
        os.remove(at)
        return wrong + [f"{len(memos)} memos"] * (len(memos) != 2) + ["the song is not as it was sent"] * (there.get(NEW_SONG) != random.Random(7).randbytes(700_000))
    return scene


def large_and_cut_off(d):
    """The table of a large card takes more than a second. Meanwhile the page says "One moment", a light runs along the upper edge, and a button that is pressed
    does what it always does on the page that comes next"""
    at = f"{d}/large.card"
    with open(at, "wb") as f:
        f.truncate(8000 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "8", at], check=True, capture_output=True)
    steps = (f"wait:3500,{ASKS}pc:card={at}.new,until:pc=0,wait:300,usb:0,{TORN}wait:500,forget,film:{d}/large:100:20,play,wait:800,next,expect:screen=0,expect:stare<350,"
             f"wait:900,{NEXT * 4}play,{W}expect:screen=6")
    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "USB": "1", "PC": "1", "SECTOR": "1000", "WRITE": "60", "PCMAKES": f"'{sys.executable}' '{Path(__file__).resolve()}' --copies"}
    r = subprocess.run([SIM, at, steps], capture_output=True, text=True, errors="replace", env=env)
    wrong = [] if not r.returncode and "FAILED" not in r.stdout and r.stdout.splitlines()[-1].startswith("done: ") else [(r.stdout + r.stderr)[-700:].strip()]
    v = fat.Volume(fat.Sparse(at))
    wrong += [str(x) for x in v.check() if NEW_SONG not in str(x)]  # that one is shorter than it says
    edges = [p.read_bytes()[-128 * 160 * 3:][128 * 3:2 * 128 * 3] for p in sorted(Path(d).glob("large*.ppm"))]
    os.remove(at)
    return wrong + [f"the light at the upper edge: {sum(max(e) > 200 for e in edges)}"] * (len({e for e in edges if max(e) > 200}) < 5)


def pulled(i):
    """The cable comes out at some moment: what was said to be written is there, and the player can read its storages."""
    return READY + OWN + CARD + f"wait:{i * 97 % 1900 + 40},usb:0,wait:1800,pc:kept,play,wait:1500,expect:screen=1,usb:1,wait:3000,", "", RUNS, BOTH


def anything(seed):
    """Whatever comes: nothing that was said to be written is lost."""
    r = random.Random(seed)
    steps = []
    for _ in range(40):
        steps += [r.choice(MONKEY), r.choice(("wait:20", "wait:120", "wait:400", "wait:1500"))]
    return READY + ",".join(steps) + ",", "", "done: |POWER OFF|RESTART", {**BOTH, **AT_SEVEN, "PCAS": r.choice(("linux", "windows", "mac")), "PCSLOW": r.choice(("0", "20", "300")), "SEED": str(seed)}


def main():
    seed = int(os.environ.get("SEED", 1))
    scenes = {**SCENES, "how fast it goes": speed, "first what, then where": first_what, "cut off, and it takes a while": large_and_cut_off, **{f"pulled out {i}": pulled(i + seed * 31) for i in range(6)},
              **{f"anything {seed * 1000 + i}": anything(seed * 1000 + i) for i in range(int(os.environ.get("MANY", 6)))},
              **{f"the folders are there, {kind}, {place}": folders_made(kind, place) for kind, place in
                 (("Music", "both"), ("Music", "no card"), ("Music", "only read"), ("Photos", "some there"), ("Videos", "both"), ("Books", "no card"))},
              **{f"cut off, and nothing is lost by it, {kind}": story(kind) for kind in STORY}}
    for n in sys.argv[1:]:
        if re.fullmatch(r"anything \d+", n):
            scenes[n] = anything(int(n.split()[1]))
    names = [n for n in scenes if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
    bad = 0
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        prepare(d)
        for n, wrong in zip(names, pool.map(lambda n: scenes[n](d) if callable(scenes[n]) else run(n, d, *scenes[n]), names)):
            print(("FAIL  " if wrong else "ok    ") + n + "".join("\n      " + w for w in wrong), flush=True)
            bad += bool(wrong)
    print(f"{bad} failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(copies(*sys.argv[2:]) if sys.argv[1:2] == ["--copies"] else main())
