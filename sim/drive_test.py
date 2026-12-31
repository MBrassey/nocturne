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

SIM = Path(__file__).resolve().parent / "sim"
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
EJECT = DONE_COPYING + "wait:500,pc:eject,until:text=Unplug now$,wait:300,pc:kept,"
OUT = "usb:0,wait:3000,"
MUSIC = "expect:screen=1,expect:text=New$,"  # the new folder is there
HOME = "expect:screen=0,"
ALL = CARD + EJECT + OUT + MUSIC
LEFT = "wait:2000,pc:kept,play,wait:1500,expect:screen=1,"  # what came before the cable was out is there
TORN = "until:text=Too early$,"
BOTH = {"BUILTIN": "own", "BUILTIN_WRITE": "0"}
LOCKED = {"BUILTIN": "own"}  # the built-in storage can only be read
ONLY = {"BUILTIN": "own", "CARDS": "none"}
RUNS = "done: "
RINGS, RECORDS, SERVES = 2, 3, 5  # USB_* in os/src/usbdev.h
ASKS = f"pc:show,{THERE}expect:wish={SERVES},expect:screen=12,"
BACK = f"{HOME}expect:wish=0,"
DONE = f"pc:done,wait:2500,{BACK}"
MEMOS = f"down,wait:120,down,wait:120,{RECORDER}wait:1300,expect:screen=12,"  # its list
CLOCK = "2026-12-30 06:59:"
SEVEN = "clock:2026-12-30 07:00:01,"
RINGS_NOW = f"{SEVEN}wait:1000,expect:rings=1,expect:light,expect:text=Alarm$,expect:text=Alarm off$,"
SILENT = "wait:900,expect:rings=0,expect:quiet,expect:text=Copy files$,"  # after a key: the page is what it was
CLOCK_RINGS = "expect:rings=1,expect:text=Good morning$,ladder:560,wait:1300,ladder:837,wait:4000,expect:rings=0,"  # all the rest is done by the Clock
ANSWERED = "expect:rings=0,expect:armed=1,expect:alarm=07:00:00,"
AT_SEVEN = {"CLOCK": CLOCK + "00 07:00 6"}
SLOWLY = {"PCSLOW": "300", **AT_SEVEN}
TIMER = "down,wait:120," * 2 + f"play,{W}" + NEXT * ENTRY["clock"] + f"play,{W}" + "next,wait:150," * 3 + "down,wait:120," * 5 + "play,wait:120," + "back,wait:200," * 4  # for half a minute
MONKEY = ["back", "play", "next", "down", "m", "prev", "power", "usb:0", "usb:1", "usb:1", "cardout", "cardin", "cardin", CARD[:-1], CARD[:-1], OWN[:-1], "pc:eject", "pc:leave",
          "pc:sleep", "pc:wake", "pc:reset", "pc:read=own", "pc:read=card", "pc:back", "pc:play", SEVEN[:-1], "wait:50", "wait:300", "wait:300", "wait:1000", "wait:3000", "wait:9000"]

SCENES = {
    # name: steps, which storages have the new songs then, how the simulator ends, other variables
    "a card": (READY + "expect:drives=1," + ALL, "card"),
    "what begins it is read the third time": (OPEN + f"{W}expect:screen=6,expect:text=Can't open: try again$,wait:3000,play,{W}expect:screen=6,expect:drives=0,play,{THERE}" + ALL, "card", RUNS, {"NOPART": "1-2"}),
    "both storages": (READY + "expect:drives=2,expect:notext=Use the SD," + OWN + CARD + "until:pc=0," + EJECT + OUT + MUSIC, "card own", RUNS, BOTH),
    "the built-in storage only": (READY + "expect:drives=1," + OWN + EJECT + OUT + MUSIC, "own", RUNS, {**ONLY, "BUILTIN_WRITE": "0"}),
    "the built-in storage can only be read": (READY + "expect:text=Use the SD card$,pc:read=own," + CARD + "until:pc=0," + EJECT + OUT + MUSIC, "card", RUNS, LOCKED),
    "nothing can be written": (OPEN + f"{W}expect:text=Insert an SD card,back,{W}expect:screen=6,play,{W}down,{W}play,{THERE}expect:text=You can only copy from the player$,expect:drives=1,"
                               f"pc:read=own,until:text=Reading$,until:pc=0,back,{W}expect:text=Still in use$,down,{W}play,wait:1500,expect:screen=6,", "", RUNS, ONLY),
    "Next leads nowhere": (OPEN + W + "next,wait:200," * 8 + "expect:screen=12,expect:text=Insert an SD card,down,wait:200,next,wait:200,next,wait:200,expect:screen=12,back,"
                           f"{W}expect:screen=6", "", RUNS, ONLY),
    "Play leads nowhere": (OPEN + W + "play,wait:200," * 9 + "expect:screen=12,expect:text=2  Copy your files$,", "", RUNS, ONLY),
    "M and Play lead nowhere": (OPEN + W + f"play,{W}expect:text=2  Copy your files$," + f"m,{W}" * 3 + f"play,{W}expect:screen=12,expect:text=Insert an SD card,", "", RUNS, ONLY),
    "M and Play stop nothing": (READY + W + f"back,{W}expect:text=Still in use$,m,{W}play,{W}expect:text=Connected$," * 3 + "expect:screen=12,", "", RUNS, BOTH),
    "the way to the original system": (OPEN + f"{W}play,{W}expect:text=2  Copy your files$,play,{W}expect:text=From the player$,play,{W}down,{W}play,{W}wait:3000,expect:screen=99", "", "REBOOT STOCK", ONLY),
    "a card that is put in after all": (f"cardout,wait:2000,{OPEN}{W}expect:text=From the player$,cardin,{THERE}expect:text=Use the SD card$," + ALL, "card", RUNS, LOCKED),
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
    "out and in again": (READY + CARD + "until:text=Copying$,wait:300,usb:0," + TORN + "expect:drives=0,wait:1000,usb:1,until:drives=1," + CARD + EJECT + OUT + MUSIC, "card"),
    "ejected, and in again": (READY + CARD + EJECT + "usb:0,wait:600,usb:1," + "until:pc=0,until:drives=1,wait:500,pc:read=card,until:pc=0,pc:eject,until:pc=0," + OUT + MUSIC, "card"),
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
    "an alarm while nothing happens": (READY + "wait:60000,expect:dark," + RINGS_NOW + f"wait:1000,back,{SILENT}expect:screen=12,expect:text=Connected$,wait:3000,{ANSWERED}", "", RUNS, {"CLOCK": "2026-12-30 06:50:00 07:00 6"}),
    "an alarm while the computer sleeps": (READY + CARD + "until:text=Copying$,wait:300,pc:sleep,wait:100," + SEVEN + f"wait:7000,expect:rings=1,wait:1500,play,{SILENT}pc:wake," + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "a press when the alarm begins is no answer": (READY + SEVEN + "down,wait:100," * 7 + "wait:1500,expect:rings=1," + "voldn,wait:900,expect:rings=0,expect:text=Connected$,", "", RUNS, AT_SEVEN),
    "a button held during the alarm": (READY + RINGS_NOW + "ladder:560,wait:4000,expect:text=Copy files$,ladder:837,wait:100,expect:rings=1,wait:500,expect:rings=0,expect:screen=12,expect:text=Connected$,", "", RUNS, AT_SEVEN),
    "an alarm, and the buttons are locked": (READY + f"power,{W}down,{W}play,wait:4000," + RINGS_NOW + f"wait:1000,m,{SILENT}down,{W}expect:text=Hold \ue001 to unlock$,", "", RUNS, AT_SEVEN),
    "the power menu while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "wait:1000,pc:power,wait:3000,expect:quiet,expect:text=Stay on$,until:pc=0,back," + SILENT + EJECT + OUT + MUSIC, "card", RUNS, AT_SEVEN),
    "an alarm in the power menu": (READY + f"power,{W}expect:text=Stay on$," + RINGS_NOW + f"wait:1000,back,{SILENT}expect:text=Connected$,", "", RUNS, AT_SEVEN),
    "an alarm while it asks whether to stop": (READY + CARD + f"until:text=Copying$,back,{W}expect:text=Still in use$," + RINGS_NOW + "wait:1000,back," + SILENT + "expect:notext=Still in use," + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "nobody hears the alarm": (READY + RINGS_NOW + "expect:loud<130,wait:40000,expect:loud>200,expect:amp=1,wait:141000,expect:rings=0,expect:text=Copy files$,expect:alarm=07:12:04,wait:532000,expect:rings=0,wait:10000,expect:rings=1,"
                               "wait:184000,expect:rings=0,wait:544000,expect:rings=1,wait:185000,expect:rings=0,expect:screen=12,expect:text=Connected$,wait:40000,expect:screen=12,expect:text=Connected$,"
                               f"back,{W}back,{W}down,{W}play,wait:1500,expect:screen=12,expect:text=Missed at 7:00$,{ANSWERED}", "", RUNS, AT_SEVEN),
    "the alarm in headphones": ("ladder:660,wait:500," + READY + SEVEN + "wait:2500,expect:rings=1,expect:amp=0,wait:32000,expect:amp=1,play," + SILENT + "expect:amp=0,", "", RUNS, AT_SEVEN),
    "the timer": (TIMER + f"{ASKS}{CARD}wait:9000,expect:rings=0,until:rings=1,wait:300,expect:text=Timer$,expect:text=Timer off$,wait:1500,play,{SILENT}until:pc=0,{DONE}wait:3000,expect:rings=0,", "card"),
    "it is pulled out while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "usb:0,wait:1500,expect:text=Too early$,expect:text=Alarm off$,expect:rings=1,play," + SILENT + "expect:text=Too early$,"
                                               + "usb:1,until:drives=1," + CARD + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "it is over while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + EJECT + "usb:0,wait:4000," + CLOCK_RINGS + "expect:screen=0," + ANSWERED, "card", RUNS, AT_SEVEN),
    "the program is done while the alarm rings": (f"{ASKS}{CARD}until:text=Copying$,{RINGS_NOW}until:pc=0,pc:done,wait:3000,expect:wish=0,expect:drives=0,{CLOCK_RINGS}{BACK}{ANSWERED}", "card", RUNS, AT_SEVEN),
    "USB recovery while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "pc:go,until:text=The computer$,wait:1500,expect:quiet,back,wait:2500,expect:rings=1,play," + SILENT + EJECT + OUT + MUSIC, "card", RUNS, SLOWLY),
    "switched off while the alarm rings": (READY + CARD + "until:text=Copying$," + RINGS_NOW + "pc:now,wait:1500,expect:screen=99", "", "USB RECOVERY", SLOWLY),
    "what the alarm needs cannot be read": (READY + CARD + f"until:text=Copying$,{SEVEN}wait:3000,expect:rings=0,until:pc=0,wait:34000,expect:rings=1,back,wait:3000,until:text=Connected$,",
                                            "card", RUNS, {**SLOWLY, "NOPART": "2"}),
    "a card that takes nothing more": (READY + CARD + "until:text=Copying$,wait:400,readonly:1,until:text=Not all saved$,wait:300,expect:text=Reconnect the player and copy the last files again$,"
                                       "expect:notext=Unplug now,wait:60000,expect:text=Not all saved$,usb:0,wait:9000,expect:text=Not all saved$,expect:text=OK$,readonly:0,usb:1," + THERE + ALL, "card", RUNS, {"PCSLOW": "300"}),
    "the same with a computer that ejects it": (READY + CARD + "until:text=Copying$,wait:400,readonly:1,until:text=Not all saved$,until:pc=0,pc:eject,until:pc=0,wait:2500,expect:text=Not all saved$,expect:notext=Unplug now,readonly:0,back,"
                                                "wait:1500,expect:screen=1,", "", RUNS, {"PCSLOW": "300"}),
    "it takes the last of it no more": (READY + CARD + f"until:text=Copying$,back,{W}down,{W}readonly:1,play,until:text=Not all saved$,expect:screen=1,", "", RUNS, {"WRITE": "1500"}),
    "the card comes out": (READY + CARD + "until:text=Copying$,cardout,wait:6000,expect:drives=1,cardin,wait:4000,until:drives=2,pc:read=own,until:pc=0,expect:screen=12,", "", RUNS, LOCKED),
    "buttons over the cable": (READY + CARD + f"wait:300,pc:down,{W}pc:back,until:text=Still in use$,pc:back,{W}" + EJECT + OUT + MUSIC, "card"),
    "USB recovery": (READY + CARD + "until:text=Copying$,wait:200,pc:go,until:text=The computer$,wait:5500,expect:screen=99", "", "USB RECOVERY"),
    "USB recovery refused": (READY + CARD + "until:text=Copying$,wait:200,pc:go,until:text=The computer$,back,wait:300," + EJECT + OUT + MUSIC, "card"),

    "the choice": (f"{HOME}wait:1000,usb:1,{CHOICE}play,{THERE}" + ALL, "card", RUNS, {"USB": None}),
    "just charge": (f"usb:1,{CHOICE}down,{W}play,{W}{HOME}wait:20000,{HOME}expect:notext=Just charge,usb:0,{W}usb:1,{CHOICE}back,{W}{HOME}", "", RUNS, {"USB": None}),
    "nobody chooses": (f"usb:1,{CHOICE}wait:13000,{HOME}wait:5000,{HOME}", "", RUNS, {"USB": None}),
    "the cable is out before anybody chooses": (f"usb:1,{CHOICE}usb:0,{W}{HOME}next,{W}prev,{W}usb:1,{CHOICE}play,{THERE}", "", RUNS, {"USB": None}),
    "a charger": (f"usb:1,wait:5000,{HOME}expect:notext=Just charge,", "", RUNS, {"USB": None, "PC": None}),
    "a cable that was in at the start": (f"wait:5000,{HOME}expect:notext=Just charge,", ""),
    "it has switched the player on": (f"{CHOICE}play,{THERE}", "", RUNS, {"LASTHOW": "1"}),
    "the choice in the dark": (f"wait:60000,expect:dark,usb:1,{CHOICE}expect:light,wait:13000,{HOME}", "", RUNS, {"USB": None}),
    "the choice with locked buttons": (f"power,{W}down,play,{W}usb:1,{CHOICE}wait:13000,next,{W}expect:text=Hold \ue001 to unlock$,{HOME}", "", RUNS, {"USB": None}),
    "the choice while a song plays": (f"{SONG}usb:1,{CHOICE}expect:speaker,wait:13000,expect:screen=100,expect:speaker,gaps:0,usb:0,{W}usb:1,{CHOICE}play,{THERE}expect:quiet,{ALL}", "card", RUNS, {"USB": None}),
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
    "it asks while the way is explained": (f"{OPEN}{W}expect:text=From the player$,{ASKS}{DONE}", "", RUNS, ONLY),
    "it asks while the choice is there": (f"usb:1,{CHOICE}{ASKS}{DONE}", "", RUNS, {"USB": None}),
    "it asks in the power menu": (f"power,{W}expect:text=Stay on$,{ASKS}{DONE}", ""),
    "it asks in the dark": (f"wait:60000,expect:dark,{ASKS}expect:light,{DONE}", ""),
    "it asks in the settings": (f"{NEXT * 5}play,{W}expect:screen=6,{ASKS}{DONE}", ""),
    "it asks while a song plays": (f"{SONG}expect:speaker,{ASKS}expect:quiet,pc:read=card,until:pc=0,{DONE}expect:text=Continue your song?$,play,{W}{W}expect:speaker,", ""),
    "it asks while the radio plays": (f"{RADIO}{ASKS}expect:air=0,{DONE}", ""),
    "it asks in the recorder": (f"{MEMOS}{ASKS}{DONE}", ""),
    "it asks while somebody looks at that page": (f"{READY}expect:text=Copy songs to$,pc:show,{W}expect:wish={SERVES},expect:text=The computer$,expect:text=is copying$,{CARD}until:pc=0,{DONE}", "card"),
    "not while something is recorded": (f"{MEMOS}play,wait:2000,pc:show,{W}expect:wish={RECORDS},expect:screen=4,wait:1000,play,{W}pc:show,{W}expect:wish={RECORDS},back,wait:900,expect:screen=12,{ASKS}{DONE}", ""),
    "not while an alarm rings": (f"clock:2026-12-30 07:00:01,wait:3000,expect:rings=1,pc:show,{W}expect:wish={RINGS},expect:rings=1,back,wait:3000,{ASKS}{DONE}", "", RUNS, {"CLOCK": CLOCK + "00 07:00 6"}),
    "it says twice that they may go": (f"{ASKS}{CARD}until:pc=0,pc:done,wait:60,pc:done,wait:2500,{BACK}", "card"),
    "it sends them away that somebody else opened": (f"{READY}{CARD}until:pc=0,wait:1500,pc:done,wait:2500,{BACK}", "card"),
    "the same while the way is explained": (f"{OPEN}{W}expect:text=From the player$,pc:done,{W}expect:wish=0,expect:screen=12,", "", RUNS, ONLY),
    "it is pulled out while a program copies": (f"{ASKS}{CARD}until:text=Copying$,wait:300,usb:0,{TORN}wait:60000,expect:text=Too early$,play,{W}play,wait:2500,{BACK}", ""),
    "somebody stops the program": (f"{ASKS}{CARD}until:text=Copying$,back,{W}expect:text=Still in use$,down,{W}play,wait:1500,{BACK}", ""),
    "a program copies, then USB recovery": (f"{ASKS}{CARD}until:text=Copying$,wait:200,pc:now,wait:1500,expect:screen=99", "", "USB RECOVERY"),
}


def songs():
    r = random.Random(5)
    return {f"/Music/New/New song {i + 1}.mp3": r.randbytes(n) for i, n in enumerate((1_300_000, 700_001, 40_000))}


def image(at, mb, sector, music):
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
    v.settle()


def copy(a, b):
    subprocess.run(["cp", "--sparse=always", a, b], check=True)


def prepare(d):
    image(f"{d}/card.img", 36, 512, True)
    image(f"{d}/own.img", 72, 1024, True)
    image(f"{d}/empty.img", 36, 512, False)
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
    scenes = {**SCENES, **{f"pulled out {i}": pulled(i + seed * 31) for i in range(6)},
              **{f"anything {seed * 1000 + i}": anything(seed * 1000 + i) for i in range(int(os.environ.get("MANY", 6)))}}
    for n in sys.argv[1:]:
        if re.fullmatch(r"anything \d+", n):
            scenes[n] = anything(int(n.split()[1]))
    names = [n for n in scenes if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
    bad = 0
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        prepare(d)
        for n, wrong in zip(names, pool.map(lambda n: run(n, d, *scenes[n]), names)):
            print(("FAIL  " if wrong else "ok    ") + n + "".join("\n      " + w for w in wrong), flush=True)
            bad += bool(wrong)
    print(f"{bad} failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
