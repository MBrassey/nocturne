#!/usr/bin/env python3
"""Does every screen use the display? It has 128 x 160 pixels, and none to give away. This opens all of them in the simulator, in many
states, and looks for rows with nothing on them. More than MOST in one piece are too many, unless ALLOWED says how many there may be, and why.
And no text may name a button in words where its sign says it, as in "M: options".

  space_test.py [-o DIRECTORY] [--look [THEME] | --pieces] [--keep DIRECTORY] [NAME]...

-o keeps the pictures, also four times as large. --look takes them as they are in a theme (0 is the first; without a number as it comes)
and judges nothing. --pieces: is each piece of each screen, drawn alone, what it is in the whole? The light from a socket draws such
pieces anew (os/src/shell/ripple.c). --keep: what is on the storages is made once and used again. Names choose screens: every one that
has one of them in its own name; with a $ behind it, only that one.

To be measured, the storages have a style of their own, one flat colour as ground and wallpaper, and the artwork is left out: whatever
differs from that colour was drawn on purpose. Needs Pillow, numpy, ffmpeg, mtools and mkfs.fat."""
import argparse
import datetime
import os
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

import days
import drive_test as cable
import fat
from rows import ENTRY, IN_SONG, ROW, SRC
from wakes import EVERY, ORBIT, SAT, SUN, WEEKDAYS, alm, moment, wake

SIM = Path(__file__).resolve().parent / "sim"
sys.path.insert(0, str(SIM.parent.parent / "tools"))
import image  # noqa: E402
import kept  # noqa: E402
subprocess.run(["make", "-s", "-C", SIM.parent, "sim"], check=True)
T = tempfile.TemporaryDirectory()
RUNS = Path(T.name)
MOST = 16   # empty rows in one piece that nobody minds: a line of text takes as many. 17 at the lower edge were seen at once
FAINT = 24  # so little difference to the ground, of 255, is no more than the edge of a light
GROUND = (32, 48, 64)
W, H = 128, 160
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "LC_ALL": "C.UTF-8", "HOURS": "24"}

NEXT, PREV, DOWN, UP, OPEN, BACK, M = ("next,wait:120,", "prev,wait:120,", "down,wait:120,", "m,wait:120,", "play,wait:400,", "back,wait:400,", "m,wait:400,")
SETTINGS, MORE = NEXT * 5 + OPEN, NEXT * 3 + OPEN
NIGHT, MORNING = {"CLOCK": "2026-12-29 22:08:24"}, {"CLOCK": "2026-12-29 06:59:52"}


def tile(name):
    return MORE + NEXT * ENTRY[name] + "play,wait:1200,"


ALARM = tile("alarms") + "next,wait:600,"  # the one at 7
TUNES = ALARM + DOWN * 2 + "play,wait:900,"


def setting(name):
    return SETTINGS + DOWN * ROW[name]


SONG = "play,wait:900,play,wait:900,play,wait:2500,"               # the first song of the first folder
HOME = "back,wait:300," * 3
FOUND = NEXT + "play,wait:4500,"                                   # Bluetooth, and its search
PHONES = {"BTPAIRED": "1"}
RADIO = "ladder:700,wait:300," + NEXT * 4 + "play,wait:9000,"
FILES = tile("files")
LIBRARY = tile("library") + "until:done,wait:300,"
SECOND = "play,wait:900," + NEXT + "play,wait:900,"                 # into the second folder
WALKS = {**NIGHT, "WALK": "1"}
WRITES = {"BUILTIN_WRITE": "0"}                                    # the built-in storage can be written
LONG = "Sommerliche Fahrt durch die Nacht (Live at the Harbour Hall)"
OUT = {"PC": "1", "SECTOR": "300", "WRITE": "60", "NAND": "300", "NANDWRITE": "600"}  # there is a computer, but the cable is out, or it is in
IN = {**OUT, "USB": "1", **WRITES}
COPIES = cable.READY + cable.CARD

# name: (which storages, the steps there from Home, variables, how a text begins that is on it then)
SCREENS = {
    # Home
    "home": ("both", "", NIGHT, "Choose a song"),
    "home-no-clock": ("both", "", {}, "Nocturne"),
    "home-none": ("none", "", {}, "No card"),
    **{f"home-tile{i}": ("own", NEXT * i, NIGHT, word) for i, word in enumerate(("Bluetooth", "Choose a song", "More", "Radio", "Settings", "Power"), 1)},
    "home-playing": ("own", SONG + "wait:2000," + HOME, NIGHT, "Amber Rooms"),
    "home-playing-more": ("own", SONG + HOME + NEXT * 3, NIGHT, "More"),
    "home-paused": ("own", SONG + "play,wait:300," + HOME, NIGHT, "Amber Rooms"),
    "home-long": ("long", SECOND + DOWN * 5 + "play,wait:3500," + HOME, NIGHT, "Sommerliche Fahrt"),
    "home-radio": ("own", RADIO + "back,wait:500,", NIGHT, "WAVE 88"),
    "home-bt": ("own", FOUND + "back,wait:300," + PREV + "wait:2500,", {**PHONES, **NIGHT}, "Connected"),
    "home-bt-long": ("own", FOUND + "back,wait:300,wait:2500,", {**PHONES, **NIGHT, "BTNAMES": "Bose QuietComfort Ultra Headphones|JBL Flip 6|x"}, "Bose QuietComfort"),
    # Music
    "folders": ("both", "play,wait:3000,", {}, "Drift"),
    "folders-end": ("both", "play,wait:900," + UP + "wait:2500,", {}, "Rain"),
    "folders-one": ("own", "play,wait:2500,", {}, "Night Drive Collection"),
    "folders-one-plain": ("single", "play,wait:2500,", {}, "Kites"),
    "folders-two": ("two", "play,wait:2500,", {}, "Nothing"),
    "folders-long": ("long", "play,wait:2500,", {}, "Antonín"),
    "songs": ("own", "play,wait:900,play,wait:900,", {}, "Bright Water"),
    "songs-playing": ("own", SONG + "back,wait:400,", {}, "Bright Water"),
    "songs-one": ("single", "play,wait:900,play,wait:900,", {}, "Low Tide"),
    "songs-three": ("two", "play,wait:900,play,wait:900,", {}, "Before the Snow"),
    "songs-long": ("long", SECOND, {}, "Another One"),
    "songs-long-moves": ("long", SECOND + DOWN * 5 + "wait:3500,", {}, "Interstellar Overdrive"),
    "songs-fast": ("own", "play,wait:900,play,wait:900,ladder:400,wait:2600,", {}, "Copper Wire"),
    "folder-empty": ("two", "play,wait:900," + NEXT + "play,wait:900,", {}, "No songs here"),
    "music-none": ("blank", "play,wait:900,", {}, "No music yet"),
    "music-no-storage": ("none", "play,wait:900,", {}, "No music yet"),
    "music-message": ("two", "play,wait:900,cardout,wait:2600,", {}, "Card removed"),
    # a song
    "playing": ("own", SONG + "wait:3000,", {}, "Awake in the Rain"),
    "playing-long": ("long", SECOND + DOWN * 5 + "play,wait:2500,", {}, "Sommerliche Fahrt"),
    "playing-long-moves": ("long", SECOND + DOWN * 5 + "play,wait:6500,", {}, "Sommerliche Fahrt"),
    "paused": ("own", SONG + "play,wait:500,", {}, "Amber Rooms"),
    "volume": ("own", SONG + "volup,wait:300,", {}, "Amber Rooms"),
    "playing-volume-screen": ("own", SONG + "voldn,wait:300,", {}, "Amber Rooms"),
    "playing-lost": ("own", FOUND + "back,wait:300," + PREV + SONG + "btaway:1,wait:4500,", PHONES, "Connection lost"),
    "playing-sleep": ("own", SONG + M + DOWN * IN_SONG["sleep"] + "play,wait:3000,back,wait:500,", {}, "15m"),
    "song": ("own", SONG + M, {}, "Equalizer"),
    "song-end": ("two", SONG + M + UP, {}, "Delete song"),
    "song-tone": ("own", SONG + M + DOWN * IN_SONG["tone"] + "play,wait:300," * 5 + "wait:2500,", {}, "Jazz"),
    "song-toast": ("own", SONG + M + DOWN * IN_SONG["tone"] + "play,wait:300,", {}, "\ue003 Edit$"),
    "song-delete": ("two", SONG + M + UP + OPEN, {}, "Keep it"),
    "where": ("own", FOUND + "back,wait:300," + PREV + SONG + "btaway:1,wait:4500,play,wait:600,", PHONES, "Keep waiting"),
    # Bluetooth
    "bt-off": ("own", FOUND + "wait:3000," + UP + "play,wait:3500,", PHONES, "Switch on$"),
    "bt-starts": ("own", NEXT + "play,wait:600,", {"BTDEAD": "1"}, "One moment"),  # the player's own part for it has not answered yet, and here it never will
    "bt-no-answer": ("own", NEXT + "play,wait:9000,", {"BTDEAD": "1"}, "No answer"),
    "bt-starting": ("own", NEXT + "play,wait:300,", {}, "Find devices"),
    "bt-searching": ("own", NEXT + "play,wait:1700,", {}, "Searching"),
    "bt-found": ("own", NEXT + "play,wait:7000,", {}, "WH-1000XM5"),
    "bt-done": ("own", NEXT + "play,wait:22000,", {}, "JBL Flip 6"),
    "bt-connecting": ("own", NEXT + "play,wait:7000,play,wait:500,", {}, "JBL Flip 6"),
    "bt-connected": ("own", FOUND + "wait:3000,", PHONES, "Connected"),
    "bt-connected-long": ("own", FOUND + "wait:3000,", {**PHONES, "BTNAMES": "Bose QuietComfort Ultra Headphones|JBL Flip 6|x"}, "Bose QuietComfort"),
    "bt-failed": ("own", NEXT + "play,wait:7000,btaway:1,play,wait:16000,", {}, "Couldn't connect"),
    "bt-nothing": ("own", "btaway:1," + NEXT + "play,wait:22000,", {}, "Nothing found"),
    "bt-device": ("own", FOUND + "next,wait:600,", PHONES, "Remove it"),
    "bt-device-away": ("own", FOUND + "next,wait:600,play,wait:2600,next,wait:600,", PHONES, "Connect$"),
    "bt-forget": ("own", FOUND + "next,wait:600," + DOWN + "play,wait:600,", PHONES, "Remove "),
    "bt-forgotten": ("own", FOUND + "next,wait:600," + DOWN + "play,wait:600," + DOWN + "play,wait:900,", PHONES, "Removed"),
    # More, Settings, and what they ask
    "more": ("own", MORE, NIGHT, "Photos"),
    "more-end": ("own", MORE + UP, NIGHT, "Files"),
    "settings": ("own", SETTINGS, {}, "Storage"),
    "sound": ("own", SETTINGS + OPEN, {}, "Vol. limit"),
    "sound-chosen": ("own", setting("tone") + "play,wait:300,play,wait:900,", {}, "\ue003 Edit$"),
    "screen": ("own", SETTINGS + NEXT + OPEN, {}, "Screen off"),
    "power-settings": ("own", SETTINGS + NEXT * 2 + OPEN, {}, "Auto off"),
    "storage": ("own", SETTINGS + NEXT * 3 + OPEN, {}, "Copy files"),
    "storage-both": ("both", SETTINGS + NEXT * 3 + OPEN, {}, "Copy files"),
    "style": ("own", setting("style") + OPEN, {}, "Red$"),
    "ask-reset": ("own", setting("reset") + OPEN, {}, "Your songs and"),
    "system": ("own", setting("language"), {}, "This player$"),
    "other-systems": ("own", setting("stay"), {}, "Stay here$"),
    "original-system": ("own", setting("original"), {}, "To come back here"),
    "usb-recovery": ("own", setting("usb"), {}, "For repairs with"),
    "this-player": ("own", setting("about") + "play,wait:1500,", {}, "Battery"),
    "this-player-card": ("own", setting("about") + "play,wait:300,down,down,wait:1500,", {}, "None"),
    "sleep-toast": ("own", setting("sleep") + "play,wait:300,", {}, "15 min$"),
    "limit-toast": ("own", setting("limit") + "play,wait:300,", {}, "25$"),
    "power": ("own", "power,wait:600,", {}, "Power off"),
    "power-lock": ("own", "power,wait:600,down,wait:300,", {}, "Hold \ue001 to unlock"),
    "power-locked": ("own", "power,wait:600,down,wait:200,play,wait:300,", {}, "Hold \ue001 to unlock"),
    "power-recording": ("both", RADIO + M + DOWN + "play,wait:4000,power,wait:600,", {}, "The recording"),
    # Equalizer
    "equalizer": ("own", tile("tone"), {}, "Voices"),
    "equalizer-playing": ("own", SONG + HOME + tile("tone") + "down,wait:300,down,wait:900,", {}, "Rock"),
    "equalizer-without": ("own", SONG + HOME + tile("tone") + "down,wait:300,down,wait:300,play,wait:900,", {}, "Without"),
    "equalizer-silent": ("own", tile("tone") + "down,wait:900,", {}, "Without"),
    "equalizer-fine": ("own", tile("tone") + "next,wait:900,", {}, "Deep bass"),
    # Library
    "library": ("own", LIBRARY, {}, "Search"),
    "library-both": ("both", LIBRARY, {}, "Search"),
    "library-reading": ("both", tile("library")[:-len("wait:1200,")] + "wait:200,", {}, "Still finding songs"),
    "library-none": ("blank", LIBRARY, {}, "No music yet"),
    "artists": ("both", LIBRARY + OPEN, {}, "Juniper Lane"),
    "albums": ("both", LIBRARY + DOWN + OPEN, {}, "Drift"),
    "albums-long": ("long", LIBRARY + DOWN + OPEN, {}, "Die Zauberflöte"),
    "genres": ("both", LIBRARY + DOWN * 2 + OPEN, {}, "Ambient"),
    "library-songs": ("both", LIBRARY + DOWN * 3 + OPEN, {}, "Play all"),
    "library-one": ("single", LIBRARY + OPEN, {}, "Juniper Lane"),
    "library-one-song": ("single", LIBRARY + OPEN * 2 + DOWN * 2, {}, "Kites"),
    "artist": ("both", LIBRARY + OPEN + OPEN, {}, "Play all"),
    "album": ("two", LIBRARY + DOWN + OPEN + DOWN * 2, {}, "Mira Sol"),
    "artist-long": ("long", LIBRARY + OPEN + DOWN + OPEN, {}, "Another One"),
    "search": ("both", LIBRARY + DOWN * 4 + OPEN, {}, "Search$"),
    "search-typed": ("both", LIBRARY + DOWN * 4 + OPEN + "play,wait:600,", {}, "Amber Rooms"),
    "search-row": ("both", LIBRARY + DOWN * 4 + OPEN + "play,wait:600," + DOWN * 5, {}, "Mira Sol"),
    # Photos, Videos, Books
    "photos": ("both", tile("photos"), {}, "Lakes"),
    "photos-grid": ("both", tile("photos") + NEXT + OPEN + "wait:3000,", {}, "After sunset"),
    "photo": ("both", tile("photos") + OPEN + "wait:1500,", {}, "1 of 1"),
    "photo-plain": ("both", tile("photos") + OPEN + "wait:6000,", {}, "1 of 1"),
    "photo-menu": ("both", tile("photos") + OPEN + "wait:1500," + M, {}, "Slideshow"),
    "photo-delete": ("both", tile("photos") + OPEN + "wait:1500," + M + UP + OPEN, {}, "Delete it"),
    "photos-none": ("own", tile("photos"), {}, "No photos yet"),
    "photo-damaged": ("both", tile("photos") + NEXT * 2 + OPEN + "wait:1500,", {}, "Damaged photo"),
    "videos": ("both", tile("videos") + "wait:600,", {}, "Last ferry"),
    "video": ("both", tile("videos") + "play,wait:2500,", {}, "Last ferry"),
    "video-menu": ("both", tile("videos") + "play,wait:2500," + M, {}, "Start over"),
    "video-delete": ("both", tile("videos") + "play,wait:2500," + M + UP + OPEN, {}, "Keep it"),
    "videos-none": ("own", tile("videos"), {}, "No videos yet"),
    "video-damaged": ("both", tile("videos") + UP + "play,wait:1500,", {}, "Can't play this"),
    "books": ("both", tile("books") + "wait:600,", {}, "Edda Fallow"),
    "books-nobody": ("both", tile("books") + DOWN + "wait:900,", {}, "* min$"),
    "book": ("both", tile("books") + "play,wait:1500,", {}, "\u034fThe Sea Road"),
    "book-menu": ("both", tile("books") + "play,wait:1500,play,wait:500,", {}, "Go to"),
    "book-menu-end": ("both", tile("books") + "play,wait:1500,play,wait:500," + UP, {}, "Delete$"),
    "book-goto": ("both", tile("books") + "play,wait:1500,play,wait:500,play,wait:500,", {}, "Page 1 of"),
    "book-chapters": ("both", tile("books") + "play,wait:1500,play,wait:500," + DOWN + "play,wait:900,", {}, "Chapters"),
    "book-marks": ("both", tile("books") + "play,wait:1500,play,wait:500," + DOWN * 2 + "play,wait:900,", {}, "Mark this page"),
    "book-delete": ("both", tile("books") + "play,wait:1500,play,wait:500," + UP + "play,wait:500,", {}, "Keep it"),
    "books-none": ("own", tile("books"), {}, "No books yet"),
    "book-text": ("both", tile("books") + "play,wait:1500,next,wait:900,", {}, "\u034fhe last bus"),  # before it stands the large T
    "photo-wide": ("both", tile("photos") + NEXT + OPEN + NEXT * 2 + "play,wait:6000,", {}, "3 of 3"),
    # Recorder
    "recorder": ("both", tile("recorder"), {}, "Record$"),
    "recorder-runs": ("both", tile("recorder") + "play,wait:6000,", {}, "Mark$"),
    "recorder-paused": ("both", tile("recorder") + "play,wait:4000,play,wait:600,", {}, "Paused"),
    "recorder-saved": ("both", tile("recorder") + "play,wait:4000,back,wait:900,", {}, "Saved"),
    "recorder-plays": ("both", tile("recorder") + "play,wait:6000,back,wait:900,play,wait:1500,", {}, "Memo 1"),
    "recorder-list": ("both", tile("recorder") + ("play,wait:2500,back,wait:900," + UP) * 3 + DOWN * 2 + "wait:2500,", {}, "Memo 1"),
    "recorder-disc": ("both", tile("recorder") + ("play,wait:2500,back,wait:900," + UP) * 3 + "wait:2500,", {}, "Memo 1"),
    "recorder-menu": ("both", tile("recorder") + "play,wait:2500,back,wait:900,next,wait:600,", {}, "New name"),
    "recorder-delete": ("both", tile("recorder") + "play,wait:2500,back,wait:900,next,wait:600,m,wait:200,play,wait:600,", {}, "Keep it"),  # the last row
    "recorder-card-out": ("both", tile("recorder") + "play,wait:4000,cardout,wait:2500,", {}, ""),
    "recorder-none": ("own", tile("recorder"), {}, "Insert an SD card"),
    # Clock
    "clock": ("own", tile("clock"), NIGHT, "Tuesday$"),
    "clock-unset": ("own", tile("clock"), {}, "What time is it?"),
    "clock-hands": ("own", tile("clock") + "down,wait:900,", NIGHT, "Tuesday$"),
    "clock-set": ("own", tile("clock") + "play,wait:600,", NIGHT, "24 hours"),
    "clock-date": ("own", tile("clock") + "play,wait:600,play,wait:600,", NIGHT, "December"),
    "clock-next": ("alarms", tile("clock"), NIGHT, "7:00$"),
    "clock-alarm": ("alarms", tile("clock") + NEXT, NIGHT, "In 8 h"),
    "clock-alarm-none": ("own", tile("clock") + NEXT, NIGHT, "No alarm"),
    "stopwatch": ("own", tile("clock") + NEXT * 2, NIGHT, "Stopwatch$"),
    "stopwatch-laps": ("own", tile("clock") + NEXT * 2 + "play,wait:1200," + "m,wait:900," * 6, NIGHT, "Lap 6"),
    "timer": ("own", tile("clock") + NEXT * 3, NIGHT, "Timer$"),
    "timer-runs": ("own", tile("clock") + NEXT * 3 + "play,wait:30000,", NIGHT, "Until 22:13"),
    "calendar": ("own", tile("clock") + NEXT * 4, NIGHT, "December 2026"),
    "calendar-away": ("own", tile("clock") + NEXT * 4 + "down,wait:300,down,wait:600,", NIGHT, "Today$"),
    "calendar-six": ("own", tile("clock") + NEXT * 4 + "m,wait:300," * 4 + "wait:600,", NIGHT, "August 2026"),
    # Alarms
    "alarms": ("alarms", tile("alarms"), NIGHT, "Alarms$"),
    "alarms-switched": ("alarms", tile("alarms") + "play,wait:900,", NIGHT, "Off$"),
    "alarms-end": ("alarms", tile("alarms") + DOWN * 3 + "wait:600,", NIGHT, "New alarm$"),
    "alarms-none": ("own", tile("alarms"), NIGHT, "New alarm$"),
    "alarms-unset": ("own", tile("alarms"), {}, "Set the clock"),
    "alarm": ("alarms", ALARM, NIGHT, "New daily$"),
    "alarm-days": ("alarms", ALARM + DOWN, NIGHT, "In 8 h"),
    "alarm-end": ("alarms", ALARM + DOWN * 8, NIGHT, "Skip next$"),
    "alarm-delete": ("alarms", ALARM + DOWN * 8 + "play,wait:600,", NIGHT, "Delete it$"),
    "alarm-volume": ("alarms", ALARM + DOWN * 4 + "play,wait:1500,", NIGHT, "OK$"),
    "alarm-full": ("alarms", ALARM + DOWN * 4 + "play,wait:1500," + UP * 7, NIGHT, "Full$"),
    "alarm-tunes": ("alarms", TUNES, NIGHT, "Songs$"),
    "alarm-songs": ("alarms", TUNES + "play,wait:900,", NIGHT, "Choose a song$"),
    "alarm-song": ("alarms", TUNES + "play,wait:900,play,wait:900,play,wait:2500,", NIGHT, "Use it$"),
    "alarm-rings": ("alarms", "wait:9000,", MORNING, "Any button: later$"),
    "alarm-later": ("alarms", "wait:9000,play,wait:900,", MORNING, "Keep sleeping$"),
    "alarm-off": ("alarms", "wait:9000,playflag:1300,wait:1700,", MORNING, "Good morning$"),
    "alarm-missed": ("alarms", "wait:9000,wait:3000000,", MORNING, "Missed$"),
    # Radio
    "radio": ("both", RADIO, {}, "WAVE 88"),
    "radio-plain": ("both", RADIO + "wait:7000,", {}, "WAVE 88"),
    "radio-nameless": ("both", RADIO + "next,wait:4000,", {}, "Weak signal"),  # one that sends neither name nor text
    "radio-nameless-paused": ("both", RADIO + "next,wait:4000,play,wait:900,", {}, "Weak signal"),
    "radio-no-phones": ("both", NEXT * 4 + "play,wait:9000,", {}, "Plug in headphones"),
    "radio-menu": ("both", RADIO + M, {}, "Signal"),
    "radio-none": ("both", RADIO + "down,wait:500,", {}, "Find them all"),
    "radio-finding": ("both", RADIO + "m,wait:500,play,wait:9000,", {}, "Finding stations"),
    "radio-list": ("both", RADIO + "m,wait:500,play,until:text=Find all again,wait:300,", {}, "Find all again"),
    "radio-station": ("both", RADIO + "m,wait:500,play,until:text=Find all again,wait:300,next,wait:500,", {}, "Remove"),
    "radio-area": ("both", RADIO + M + DOWN * 4 + "play,wait:500,", {}, "Automatic"),
    "radio-reception": ("both", RADIO + M + DOWN * 5 + "play,wait:19000,", {}, "Fine-tune"),
    "radio-paused": ("both", RADIO + "play,wait:900,", {}, "WAVE 88"),
    "radio-records": ("both", RADIO + M + DOWN + "play,wait:4000,", {}, "WAVE 88"),
    "radio-recorded": ("both", RADIO + M + DOWN + "play,wait:4000,m,wait:400,down,wait:120,play,wait:700,", {}, "Saved"),
    "home-records": ("both", RADIO + M + DOWN + "play,wait:4000,back,wait:900,", {}, "WAVE 88"),
    # Steps
    "steps": ("both", tile("steps") + "prev,wait:1500,", WALKS, "Today"),  # it opens at the walk
    "steps-day": ("both", tile("steps") + "prev,wait:200,m,wait:200,m,wait:1500,", WALKS, "Sun; Dec 27"),
    "steps-month": ("both", tile("steps") + "prev,wait:200,play,wait:900,", WALKS, "December"),
    "steps-walk": ("both", tile("steps") + "wait:900,", WALKS, "Go on"),
    "steps-walked": ("both", tile("steps") + "m,wait:2000,", WALKS, "time"),
    "steps-goal": ("both", tile("steps") + "next,wait:900,", WALKS, "Counting"),
    "steps-ring": ("both", tile("steps") + "next,wait:300,play,wait:900,", WALKS, "Cancel"),
    "steps-new": ("own", tile("steps") + "wait:900,", WALKS, "Days need a card"),
    "steps-none": ("both", tile("steps"), NIGHT, "No sensor"),
    # Liquid
    "pool": ("own", "hold:0," + tile("liquid"), WALKS, "Tilt or shake it"),
    "pool-calm": ("own", tile("liquid") + "hold:0,wait:7000,", WALKS, ""),
    # Pulse
    "pulse": ("both", tile("pulse"), {}, "Aurora"),
    "pulse-shape": ("both", tile("pulse") + UP * 2 + NEXT + "wait:900,", {}, "Rigel"),
    "pulse-quiet": ("both", tile("pulse") + "play,wait:9000,", {}, "Aurora"),
    "pulse-second": ("both", tile("pulse") + DOWN + "wait:300,", {}, "Melody"),
    "pulse-last": ("both", tile("pulse") + UP + NEXT + DOWN * 10 + "wait:300,", {}, "Delete pattern"),
    "pulse-records": ("both", tile("pulse") + DOWN * 8 + NEXT + "wait:3000,", {}, "Record 1 minute"),
    "pulse-delete": ("both", tile("pulse") + UP + NEXT + DOWN * 10 + NEXT + "wait:600,", {}, "Delete it"),
    "pulse-novol": ("both", tile("pulse") + DOWN * 8 + "wait:300,", {"NOVOL": "1"}, "Volume"),
    # without a card, and all that is in the player can only be read
    "song-end-all": ("all", SONG + M + UP, {}, "Show in folder"),
    "song-favorite-all": ("all", SONG + M + DOWN * IN_SONG["favourite"] + "play,wait:600,", {}, "Insert an SD card"),
    "library-all": ("all", LIBRARY, {}, "Search"),
    "artist-all": ("all", LIBRARY + OPEN + OPEN, {}, "Play all"),
    "search-row-all": ("all", LIBRARY + DOWN * 4 + OPEN + "play,wait:600," + DOWN * 5, {}, "The Harbour Ensemble"),
    "photos-all": ("all", tile("photos"), {}, "Lakes"),
    "photo-menu-all": ("all", tile("photos") + OPEN + "wait:1500," + M, {}, "Slideshow"),
    "photo-menu-end-all": ("all", tile("photos") + OPEN + "wait:1500," + M + UP, {}, "Order"),
    "videos-all": ("all", tile("videos") + "wait:600,", {}, "Last ferry"),
    "video-menu-all": ("all", tile("videos") + "play,wait:2500," + M + UP, {}, "Start over"),
    "video-damaged-all": ("all", tile("videos") + UP + "play,wait:1500,", {}, "Can't play this"),
    "books-all": ("all", tile("books") + "wait:600,", {}, "Edda Fallow"),
    "book-menu-end-all": ("all", tile("books") + "play,wait:1500,play,wait:500," + UP, {}, "Brightness"),
    "book-marks-all": ("all", tile("books") + "play,wait:1500,play,wait:500," + DOWN * 2 + "play,wait:900,", {}, "Mark this page"),
    "book-marked-all": ("all", tile("books") + "play,wait:1500,play,wait:500," + DOWN * 2 + "play,wait:900,play,wait:900,", {}, "\u034fThe Sea Road"),
    "book-closed-all": ("all", tile("books") + "play,wait:1500,next,wait:900,next,wait:900,back,wait:900,", {}, "* min left$"),
    "radio-record-all": ("all", RADIO + M + DOWN + "play,wait:700,", {}, "Insert an SD card"),
    "radio-list-all": ("all", RADIO + "m,wait:500,play,until:text=Find all again,wait:300,", {}, "Find all again"),
    "radio-favorite-all": ("all", RADIO + "m,wait:500,play,until:text=Find all again,wait:300,next,wait:500,down,wait:120,play,wait:600,", {}, "Until you switch off"),
    "files-all": ("all", FILES + OPEN, {}, "Books"),
    "files-file-all": ("all", FILES + OPEN * 2 + "next,wait:500,", {}, "Only a computer"),
    "files-store-all": ("all", FILES + "next,wait:900,", {}, "Open$"),
    "files-details-all": ("all", FILES + OPEN * 2 + "next,wait:500," + UP + "play,wait:900,", {}, "Details"),
    "steps-all": ("all", tile("steps") + "wait:900,", WALKS, "Days need a card"),
    "steps-month-all": ("all", tile("steps") + "play,wait:900,", WALKS, "December"),
    "steps-walk-all": ("all", tile("steps") + NEXT + "wait:900,", WALKS, "Start"),
    "steps-walks-all": ("all", tile("steps") + NEXT + "play,wait:4000,", WALKS, "Pause"),
    "steps-last-all": ("all", tile("steps") + NEXT + "play,wait:4000,play,wait:600,m,wait:1900,", WALKS, "time"),
    "steps-goal-all": ("all", tile("steps") + NEXT * 2 + "wait:900,", WALKS, "Counting"),
    "pulse-all": ("all", tile("pulse") + UP + NEXT + "wait:2000,", {}, "Insert an SD card"),
    # ..and it cannot be written although this version does that: where one finds what helps
    "own-now-closed": ("own", "shut," + setting("own"), WRITES, "switch off and on$"),
    "own-weak-closed": ("own", "shut,battery:740," + setting("own"), WRITES, "player is charged$"),
    "own-worn-closed": ("own", "shut:-1," + setting("own"), WRITES, "Worn out:$"),
    "own-wrong-closed": ("own", "shut:-2," + setting("own"), WRITES, "computer repairs it$"),
    "song-favorite-closed": ("all", "shut:-2," + SONG + M + DOWN * IN_SONG["favourite"] + "play,wait:600,", WRITES, "Built-in: see Settings$"),
    "book-page-closed": ("all", "shut:-2," + tile("books") + "play,wait:1500,next,wait:2500,", WRITES, "Built-in: see Settings$"),
    "radio-record-closed": ("all", "shut:-2," + RADIO + M + DOWN + "play,wait:700,", WRITES, "Built-in: see Settings$"),
    "recorder-closed": ("own", "shut:-2," + tile("recorder"), WRITES, "Built-in: see Settings$"),
    "files-file-closed": ("all", "shut:-2," + FILES + OPEN * 2 + "next,wait:500,", WRITES, "Built-in: see Settings$"),
    "files-folder-closed": ("all", "shut:-2," + FILES + OPEN + DOWN + "play,wait:900,", WRITES, "Built-in: see Settings$"),
    "files-to-closed": ("both", "shut:-2," + FILES + "play,wait:900,next,wait:500," + DOWN + "play,wait:900," + DOWN, WRITES, "Can't be changed$"),
    "pulse-closed": ("all", "shut:-2," + tile("pulse") + UP + NEXT + "wait:2000,", WRITES, "Built-in: see Settings$"),
    "steps-closed": ("all", "shut:-2," + tile("steps") + "wait:900,", {**WALKS, **WRITES}, "Built-in: see Settings$"),
    # what the player says by itself
    "boot": ("own", "^wait:300,", {}, ""),  # later there is light in it
    "goodbye": ("own", "power,wait:600,play,wait:150,", {}, "Goodbye"),
    "plug-it-in": ("own", setting("usb") + "play,wait:900,", {}, "Plug it in"),
    "battery-low": ("own", "battery:720,wait:13000,", NIGHT, "Battery low"),
    "battery-empty": ("own", "battery:690,wait:3000,", NIGHT, "Choose a song"),
    "charging": ("own", "usb:1,wait:2500,", NIGHT, "Choose a song"),
    "liquid": ("own", "usb:1,battery:765,next,wait:18000,", NIGHT, "48"),
    "liquid-low": ("own", "usb:1,battery:655,next,wait:18000,", NIGHT, "1"),
    "liquid-full": ("own", "usb:1,battery:835,next,wait:15000,", NIGHT, "100"),
    "liquid-clock": ("own", "usb:1,battery:835,next,wait:24000,", NIGHT, ""),
    # a player without volume buttons
    "playing-novol": ("own", SONG, {"NOVOL": "1"}, "Awake in the Rain"),
    # playlists, lyrics, a song beside the folders
    "folders-lists": ("lists", "play,wait:2500,", {}, "Others"),
    "folders-lists-end": ("lists", "play,wait:900," + UP + "wait:1500,", {}, "Others"),
    "playing-lyrics": ("lists", "play,wait:900,play,wait:900,play,wait:9000,", {}, "Of everyone I know"),
    # at a computer; what it copies is in the storages with the ending .new
    "cable-choice": ("cable", "usb:1," + cable.CHOICE + "wait:700,", OUT, ""),
    "cable-choice-charge": ("cable", "usb:1," + cable.CHOICE + "down,wait:600,", OUT, ""),
    "cable-plug": ("cable", cable.OPEN + "wait:900,", OUT, "Plug it in"),
    "cable-search": ("cable", cable.OPEN + "wait:1500,", {"USB": "1"}, "One moment"),
    "cable-nobody": ("cable", cable.OPEN + "wait:9000,", {"USB": "1"}, "No computer"),
    "cable-ready": ("cable", cable.READY + "wait:900,", IN, "Player or SD card"),
    "cable-ready-own": ("cable-own", cable.READY + "wait:900,", IN, "Copy songs to"),
    "cable-ready-locked": ("cable", cable.READY + "wait:900,", {**IN, "BUILTIN_WRITE": None}, ""),
    "cable-card-locked": ("cable", "readonly:2,cardout,wait:2000,cardin,wait:2000," + cable.READY + "wait:900,", IN, "The card is locked"),
    "cable-takes": ("cable", COPIES + "until:text=Copying$,wait:900,", {**IN, "PCSLOW": "100"}, "Copying"),
    "cable-gives": ("cable", cable.READY + "pc:read=card,until:text=Reading$,wait:600,", {**IN, "PCSLOW": "100"}, "Reading"),
    "cable-eject": ("cable", COPIES + cable.EJECT.split(",")[0] + ",wait:700,", IN, ""),
    "cable-unplug": ("cable", COPIES + cable.EJECT + "wait:700,", IN, "Unplug now"),
    "cable-unplugged": ("cable", COPIES + "until:pc=0," + cable.EJECT.split(",")[0] + ",wait:3000,usb:0,until:text=Unplugged$,wait:700,", IN, "Unplugged"),
    "cable-torn": ("cable", COPIES + "until:text=Copying$,wait:300,usb:0," + cable.TORN + "wait:700,", IN, ""),
    "cable-failed": ("cable", COPIES + "until:text=Copying$,wait:400,readonly:1,until:text=Not all saved$,wait:700,", {**IN, "PCSLOW": "300"}, ""),
    "cable-alarm": ("cable", cable.READY + cable.RINGS_24, {**IN, **cable.AT_SEVEN}, ""),
    "cable-alarm-takes": ("cable", COPIES + "until:text=Copying$," + cable.RINGS_24, {**IN, **cable.SLOWLY}, ""),
    "cable-alarm-torn": ("cable", COPIES + "until:text=Copying$," + cable.RINGS_24 + "usb:0,wait:1500,", {**IN, **cable.SLOWLY}, ""),
    "cable-timer": ("cable", cable.TIMER + cable.ASKS + "until:rings=1,wait:700,", IN, ""),
    "cable-program": ("cable", cable.ASKS + "wait:700,", IN, ""),
    "cable-program-done": ("cable", cable.ASKS + cable.CARD + "until:text=Copying$,until:pc=0,wait:4000,", IN, ""),
    "cable-in-use": ("cable", COPIES + "until:text=Copying$,back,wait:900,", IN, "Still in use"),
    "cable-nothing": ("none", cable.READY + "wait:900,", IN, "Insert an SD card"),
    "cable-reads-only": ("cable-own", cable.READY + "wait:900,", {**IN, "BUILTIN_WRITE": None}, "You can only copy"),
    # very many
    "songs-many": ("many", "play,wait:2500,play,wait:3000," + DOWN * 9, {}, "0007 Dawn Chorus"),
    "folders-many": ("many", "play,wait:2500," + UP + "wait:900,", {}, "Box 29"),
    "playing-many": ("many", "play,wait:2500,play,wait:3000," + UP + "play,wait:2500,", {}, "1234 Empty Trains"),
    # Files
    "files": ("both", FILES, {}, "Built-in$"),
    "files-no-card": ("own", FILES, {}, "No card"),
    "files-list": ("both", FILES + "play,wait:900,", {}, "Empty"),
    "files-list-own": ("own", FILES + "play,wait:900,", {}, "Music"),
    "files-empty": ("both", FILES + "play,wait:900," + DOWN + "play,wait:600,", {}, "Empty"),
    "files-menu": ("both", FILES + "play,wait:900,next,wait:500,", {}, "Copy to..."),
    "files-menu-own": ("own", FILES + "play,wait:900,next,wait:500,", {}, "Only a computer"),
    "files-details": ("both", FILES + "play,wait:900,next,wait:500," + UP + "play,wait:900,", {}, "Details"),
    "files-name": ("own", FILES + "play,wait:900,play,wait:900,next,wait:500," + DOWN * 3 + "play,wait:900,", WRITES, "New name"),
    "files-name-stays": ("both", FILES + "play,wait:900,next,wait:500," + DOWN * 3 + "play,wait:900,", {}, "The player needs it"),
    "files-new": ("both", FILES + "play,wait:900," + UP + "play,wait:750,", {}, "New folder"),  # while the cursor is dark
    "files-delete": ("both", FILES + "play,wait:900,next,wait:500," + UP * 2 + "play,wait:900,", {}, "Delete"),
    "files-to": ("both", FILES + "play,wait:900,next,wait:500," + DOWN + "play,wait:900,", WRITES, "Copy to$"),
    "files-to-none": ("both", FILES + "play,wait:900,next,wait:500," + DOWN + "play,wait:900,", {}, "Only a computer"),
    "files-to-there": ("both", FILES + "play,wait:900,next,wait:500," + DOWN + "play,wait:900,play,wait:900,", WRITES, "Copy here"),
    "files-store": ("both", FILES + "next,wait:900,", {}, "Check card"),
    "files-store-own": ("both", FILES + DOWN + "next,wait:900,", {}, "Open$"),
    "files-check": ("both", FILES + "next,wait:500," + DOWN + "play,wait:700,", {}, "Checking"),
    "files-checked": ("both", FILES + "next,wait:500," + DOWN + "play,wait:40000,", {}, "Slow to write"),
    "files-format": ("both", FILES + "next,wait:500," + DOWN * 2 + "play,wait:900,", {}, "Keep it"),
    "files-twin": ("both", FILES + "play,wait:900," + DOWN * 2 + "next,wait:500," + DOWN + "play,wait:900,play,wait:900,play,wait:1500,", WRITES, "Keep both"),
    "files-copies": ("both", FILES + "play,wait:900," + DOWN * 2 + "next,wait:500," + DOWN + "play,wait:900,play,wait:900,play,wait:1500,play,wait:900,", {**WRITES, "NANDWRITE": "9000"}, "Copying"),
    "files-copied": ("both", FILES + "play,wait:900,next,wait:500," + DOWN + "play,wait:900,play,wait:900,play,until:text=Copied$,wait:700,", WRITES, "Copied"),
}

# Rows that may stay empty in one piece, and why
ALLOWED = {
    **dict.fromkeys(("music-none", "library-none", "alarms-none", "alarms-unset", "music-no-storage", "music-message", "photos-none", "videos-none", "books-none", "folder-empty", "photo-damaged", "video-damaged", "video-damaged-all", "steps-none", "files-empty", "radio-none", "recorder-none", "recorder-closed", "files-folder-closed"),
                    (43, "a sign and what it means, in the middle")),
    **dict.fromkeys(("bt-off", "bt-starts", "bt-no-answer", "bt-starting", "bt-searching", "bt-connecting", "bt-connected", "bt-connected-long", "bt-failed", "bt-device", "bt-device-away", "power-settings", "power-lock",
                     "sleep-toast", "book-marks", "book-marks-all", "cable-choice", "cable-choice-charge", "own-now-closed", "own-weak-closed"), (45, "a short list, and at the bottom what the chosen row does")),
    "plug-it-in": (38, "what happens above, what can be done below"),
    **dict.fromkeys(("cable-plug", "cable-search"), (56, "the picture stays where it is while the words below it come and go")),
    **dict.fromkeys(("recorder-runs", "recorder-paused"), (31, "the sound swings there")),
    "recorder-menu": (31, "a recording without a date above two rows"),
    "files-new": (25, "the name will stand there"),
    **dict.fromkeys(("book", "book-goto", "book-marked-all"), (88, "a page with the title alone")),
    "songs-one": (33, "the cover or the sign of the only song, in the middle below it"),
    "songs-three": (21, "the cover of the chosen song, in the middle below the list"),
    **dict.fromkeys(("equalizer", "equalizer-playing", "equalizer-without", "equalizer-silent", "equalizer-fine", "radio-reception"), (38, "the curve moves there")),
    "calendar-away": (20, "this month has four weeks, and another may have six"),
    **dict.fromkeys(("photos", "photos-all"), (18, "the last one of an odd number has its name beside it")),
    **dict.fromkeys(("photo-menu-all", "photo-menu-end-all"), (30, "all rows there are: nothing can be deleted")),
    "video-menu-all": (51, "the film goes on below its menu"),
    "library-reading": (37, "a fifth row may still come"),
    "search": (21, "the letters have the whole page, in even rows"),
    **dict.fromkeys(("library-both", "library-all", "artist", "artist-long", "artist-all"), (33, "five rows: a picture would need more room than they leave")),
    **dict.fromkeys(("books", "books-nobody", "books-all"), (36, "the solid of a book without a cover turns: at another moment it is higher")),
    **dict.fromkeys(("clock-unset", "clock-alarm-none"), (19, "sky")),

    "screen": (18, "the row of colors is lower than the pictures of the other rows, and in the middle as they are"),
    **dict.fromkeys(("storage", "storage-both"), (37, "one of less than a gigabyte has no words, and the ring stays where it is for the others")),
    "liquid-low": (56, "sky: the battery is nearly empty"),
    "pool-calm": (88, "air: room to splash in; it is never quite at rest"),
    **dict.fromkeys(("files-file-all", "files-menu-own"), (22, "the name and a sentence of three lines, in the middle between the title and the answers")),
    "files-file-closed": (24, "the name and one line, in the middle between the title and the answers"),
    **dict.fromkeys(("radio-station", "radio-favorite-all"), (37, "no name is known yet, and Listen needs no sentence")),
    "goodbye": (75, "one word, then the display goes dark"),
}
# Not good yet. The line goes with the change that fills the room: the test says so
TO_COME = {}
IN_WORDS = set()
FULL = ("photos-grid", "photo", "photo-plain", "photo-wide", "videos", "videos-all", "video", "video-menu", "boot")  # a picture that fills the display


# ---------- what is on the storages ----------

def sh(*a, env=ENV, **k):
    return subprocess.run([str(x) for x in a], check=True, capture_output=True, env=env, **k)


def bmp(path, im):
    im.convert("RGB").save(path, "BMP")
    return path


def frame(name, text):
    t = b"\1\xff\xfe" + text.encode("utf-16-le")
    return name + struct.pack(">I", len(t)) + b"\0\0" + t


def tagged(body, title, artist, album, genre="Ambient"):
    f = frame(b"TIT2", title) + frame(b"TPE1", artist) + frame(b"TALB", album) + frame(b"TCON", genre)
    n = len(f)
    return b"ID3\3\0\0" + bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127]) + f + body


def cover(i):
    y, x = np.mgrid[0:96, 0:96] / 96
    v = np.sin((x * (2 + i % 3) + y * (3 - i % 2)) * 4 + i) * .5 + .5
    a, b = np.array([[20, 8, 50], [10, 30, 60], [50, 10, 40], [8, 50, 50]][i % 4]), np.array([[230, 150, 255], [120, 200, 255], [255, 150, 190], [150, 255, 220]][i % 4])
    im = a + (b - a) * (v ** 3)[..., None]
    im[np.hypot(x - .5, y - .45) < .2] = b * .9
    return Image.fromarray(im.astype("u1"))


def photo(w, h, i):
    y, x = np.mgrid[0:h, 0:w] / h
    im = np.stack([90 + 140 * y, 60 + 90 * y + 20 * i, 160 - 60 * y], -1)
    im[y > .62 + .06 * np.sin(x * 9 + i)] = (20, 26, 44)
    im[np.hypot(x - .5, y - .3) < .08] = (255, 236, 200)
    return Image.fromarray(im.clip(0, 255).astype("u1"))


NAMES = ["Amber Rooms", "Awake in the Rain", "Before the Snow", "Bright Water", "Bright Water (Remix)", "Cloud Atlas Boulevard at Night", "Copper Wire", "Dawn Chorus", "Distant Radio", "Echo Park",
         "Empty Trains", "Falling Upwards", "Glass Garden", "Half Light", "Harbour Lights", "Homeward", "Ink and Paper", "Juniper", "Kites", "Lanterns", "Low Tide", "Midnight Ferry", "Neon Harbour", "Northern Line",
         "Ocean Floor", "Paper Boats", "Quiet Engine", "Rooftops", "Silver Birch", "Slow Motion City", "Ten Thousand Stars", "Undertow", "Velvet", "Window Seat"]
TALE = "The Sea Road\n\n" + "".join(f"Chapter {i}\n{t}\n\n" + "The last bus had gone, so Mara walked. The road kept close to the water, and the water kept close to the dark. Somewhere behind the dunes a bell was ringing, slowly, as if it had all night.\n\n" * 12
                                    for i, t in enumerate(("The Lamp", "The Letter", "A Boat Called Patience", "What the Bell Said", "Home"), 1))


def storages(d):
    """Images of cards and built-in storages, and what the registers of a player hold that has the style for measuring"""
    y = np.arange(44100 * 24) / 44100
    s = .28 * np.sin(2 * np.pi * 110 * y) + .2 * np.sin(2 * np.pi * 440 * y + 3 * np.sin(y)) + .12 * np.sin(2 * np.pi * 1760 * y) + .1 * np.random.default_rng(1).normal(size=y.size) * (y * 2 % 1 < .2)
    sh("ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", 44100, "-ac", 1, "-i", "-", "-b:a", "96k", "-map_metadata", "-1", "-id3v2_version", "0", "-write_xing", "0", d / "plain.mp3",
       input=(s.clip(-1, 1) * 26000).astype("<i2").tobytes())
    body = (d / "plain.mp3").read_bytes()
    film = b"".join(photo(128, 160, 3 + k // 8).tobytes() for k in range(48))
    sh("ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "128x160", "-r", 12, "-i", "-", "-f", "lavfi", "-i", "sine=f=220:d=4:r=22050", "-shortest", "-c:v", "mjpeg", "-q:v", 4, "-pix_fmt", "yuvj420p",
       "-c:a", "pcm_s16le", "-ac", 1, d / "film.avi", input=film)
    count = iter(range(100000))

    def file(data):
        f = d / f"f{next(count)}"
        f.write_bytes(data) if isinstance(data, bytes) else data.save(f, "JPEG", quality=85) if data.size != (96, 96) else bmp(f, data)
        return f
    style = {"Style/theme.txt": file(("background = #%02x%02x%02x\n" % GROUND).encode()), "Style/wallpaper.bmp": bmp(d / "wall.bmp", Image.new("RGB", (W, H), GROUND))}

    def album(folder, titles, artist="The Harbour Ensemble", pic=None, name=None, genre="Ambient"):
        a = {f"Music/{folder}/{t}.mp3": file(tagged(body, t, artist, name or folder, genre)) for t in titles}
        return a | ({f"Music/{folder}/cover.bmp": file(cover(pic))} if pic is not None else {})
    own = album("Night Drive Collection", NAMES, pic=0)
    many = album("Drift", NAMES[:3], "Mira Sol", 1) | album("Echoes of the Northern Sea", NAMES[3:9], "Orchestra of the Northern Sea", 2) | album("Focus", NAMES[9:12]) | album("Rain", NAMES[12:14], "Mira Sol", 3, genre="Rain") \
        | album("Harbour", NAMES[14:20]) | album("Kites", NAMES[20:22], "Juniper Lane", 0) | album("Long Way Home", NAMES[22:30], "Juniper Lane")
    many |= {f"Photos/{f}/{n}.jpg": file(photo(*size, i)) for i, (f, n, size) in enumerate((("Lakes", "First light", (600, 750)), ("Lakes", "Noon", (900, 600)), ("Lakes", "After sunset", (600, 750)), ("Hills", "Blue hour", (600, 750))))}
    many |= {"Photos/Odd/IMG_20260712_153000.jpg": file(b"\xff\xd8\xff" + bytes(3000)), "Videos/Sunrise.avi": d / "film.avi", "Videos/Last ferry of the summer season.avi": d / "film.avi", "Videos/Zero.avi": file(b"RIFF" + bytes(2000)),
             "Books/The Sea Road.txt": file(TALE.replace("\n\n", "\nby Edda Fallow\n\n", 1).encode()), "Books/Winter Letters.txt": file(TALE.encode()), "Empty": None}
    today = datetime.date(2026, 12, 29)
    many |= {"A02OS.STP": file(days.made(*days.year(today, 6, 3400, 11800)[1], (days.place(today, 0), days.day(today, 6845)), (days.WISHES, days.wish(5, bits=8, held=2537, steps=4730, secs=2520))))}
    two = album("Drift", NAMES[:3], "Mira Sol", 1) | {"Music/Nothing": None}
    lists = album("Drift", NAMES[:3], "Mira Sol", 1) | album("Harbour", NAMES[14:20]) | {"Music/Evening.m3u8": file("\n".join(f"Harbour/{n}.mp3" for n in NAMES[14:18]).encode()),
             "Music/Drift/Amber Rooms.lrc": file("".join(f"[00:{t:02}.00]{line}\n" for t, line in enumerate(("The lamps are on in amber rooms", "And nobody is home", "The rain is writing down the names", "Of everyone I know") * 14)).encode()),
             "Music/One by itself.mp3": file(tagged(body, "One by itself", "Juniper Lane", "Alone"))}
    short = file(body[:120000])
    several = {f"Music/A box of a thousand/{i:04} {NAMES[i % len(NAMES)]}.mp3": short for i in range(1, 1235)} | {f"Music/Box {i:02}/{NAMES[i]}.mp3": short for i in range(1, 30)}
    names = [LONG, LONG + " Part 2", "Édith und die außergewöhnlich langen Straßenbahnen", "A", "Straßenbahnhaltestellenschilder", "Interstellar Overdrive 1967 Remaster", "Several Species of Small Furry Animals Gathered Together in a Cave", "Another One"]
    few = album("Drift", NAMES[:3], "Mira Sol", 1) | {"A02OS.ALM": file(alm(wake("7:00", EVERY)))}
    alarms = few | album("Kites", NAMES[20:22], "Juniper Lane", 0) | {"A02OS.ALM": file(alm(wake("6:15", WEEKDAYS, on=0, tune=ORBIT), wake("7:00", WEEKDAYS, song=1, rise=2), wake("9:30", SAT | SUN, song=2, each=1), wake("9:45", day=moment("2026-12-30 00:00") // 1440),
                                                                                             songs=[("/Music/Drift", f"{NAMES[1]}.mp3"), ("/Music/Kites", f"{NAMES[20]}.mp3")]))}
    long = album("Wolfgang Amadeus Mozart: Die Zauberflöte".replace(":", ","), names, "Wolfgang Amadeus Mozart and the Philharmonic Orchestra", name="Die Zauberflöte, eine große Oper") | album("Antonín Dvořák, Symphony No. 9 From the New World", NAMES[:2], "Antonín Dvořák")
    for name, sector, files in (("own", 1024, own), ("all", 1024, {f: at for f, at in many.items() if f != "A02OS.STP"}), ("card", 512, many), ("two", 512, two), ("single", 1024, album("Kites", ["Low Tide"], "Juniper Lane")), ("long", 512, long), ("lists", 512, lists), ("many", 512, several), ("blank", 512, {}), ("cable", 512, few), ("cable-own", 1024, few), ("alarms", 512, alarms)):
        img, small = d / f"{name}.img", name.startswith("cable")  # the computer at the cable holds them in memory
        sh("truncate", "-s", "72M" if small else "400M", img)
        sh("mkfs.fat", "-F", 32, "-S", sector, "-s", 1 if small else 2 if sector > 512 else 8, "-n", "PLAYER", img)
        files = files | style | ({"Music": None} if not files else {})
        tree = d / f"tree.{name}"
        tree.mkdir()
        for p, f in files.items():
            (tree / p).parent.mkdir(parents=True, exist_ok=True)
            os.link(f, tree / p) if f else (tree / p).mkdir(parents=True, exist_ok=True)
        if files:
            fat.copy(tree, img)
        sh("rm", "-rf", tree)
    (d / "New").mkdir()
    for p, f in album("New", NAMES[3:6], "Mira Sol").items():
        os.link(f, d / "New" / Path(p).name)
    sh("cp", "--sparse=always", d / "cable.img", d / "cable.new")  # and as the computer leaves it
    sh("mmd", "-i", d / "cable.new", "::Music/New")
    sh("mcopy", "-i", d / "cable.new", *sorted((d / "New").iterdir()), "::Music/New")


# the card, and the built-in storage
SETS = {"own": (None, "own"), "all": (None, "all"), "both": ("card", "own"), "two": ("two", None), "single": (None, "single"), "long": ("long", None), "lists": ("lists", None), "many": ("many", None), "blank": ("blank", None), "none": (None, None), "alarms": ("alarms", None),
        "cable": ("cable", "cable-own"), "cable-own": (None, "cable-own")}


def simulate(d, name, look, end=None, settings=None, **more):
    """the picture of that screen; or what went wrong. end: the last steps, instead of a look for its word; settings: what the clock's registers hold"""
    which, steps, env, word = SCREENS[name]
    card, own = SETS[which]
    run = RUNS / name
    run.mkdir()
    env = {**ENV, **({"NOART": "1"} if look is None and name != "boot" else {}), **env, **more}
    for img, there in (("card", card), ("own", own)):
        if there:
            sh("cp", "--sparse=always", d / f"{there}.img", run / img)
            if look is not None:
                sh("mdeltree", "-i", run / img, "::Style")
    if own:
        env["BUILTIN"] = str(run / "own")
    if settings or (RUNS / f"kept.{which}").exists():
        (run / "kept").write_bytes(settings or (RUNS / f"kept.{which}").read_bytes())
        env["KEPT"] = str(run / "kept")
    steps = (steps[1:] if steps[0:1] == "^" else f"wait:3500,{steps}").replace("=CARD", f"={d}/cable.new")
    env = {k: v for k, v in env.items() if v is not None}
    end = end if end is not None else f"expect:text={word}," if word else ""
    p = subprocess.run([SIM, run / "card" if card else "none", f"{steps}{end}shot:{run}/a.ppm"], capture_output=True, text=True, errors="replace", env=env)
    im = Image.open(run / "a.ppm").convert("RGB") if not p.returncode and (run / "a.ppm").exists() else None
    if im:
        im.load()
    sh("rm", "-rf", run)
    return im, (p.stdout + p.stderr).strip()[-400:]


def choose(d, which, way):
    """a style, by these buttons in the list of all; the clock's registers remember it while the player is off"""
    card, own = SETS[which]
    env = {**ENV, "KEPT": str(RUNS / f"kept.{which}")} | ({"BUILTIN": str(d / f"{own}.img")} if own else {})
    img = RUNS / f"{which}.img"
    if card:
        sh("cp", "--sparse=always", d / f"{card}.img", img)
    sh(SIM, img if card else "none", "wait:3500," + setting("style") + OPEN + way + "play,wait:300,back,wait:900,back,wait:900,back,wait:1500", env=env)
    img.unlink(missing_ok=True)


# ---------- in pieces ----------

# They have none: the power menu and what comes after it, and programs that send their picture by themselves
WHOLE = ("power", "power-lock", "power-recording", "goodbye", "plug-it-in", "videos", "videos-all", "video", "video-menu", "video-menu-all", "books", "books-nobody", "books-all",
         "book-closed-all", "pool", "pool-calm", "liquid", "liquid-low", "liquid-full", "liquid-clock", "cable-choice", "cable-choice-charge", "files-checked")
DARK = ("timer-runs", "alarm-missed")  # so long after the last button that the next one only brings the light


def pieces(d, name):
    """simulate() with a look at each piece of that screen. Each has another color, and two of three are in a language that is written to the left, unless a step looks for words"""
    which, steps = SCREENS[name][:2]
    i, there, settings = list(SCREENS).index(name), RUNS / f"kept.{which}", None
    if there.exists():
        language = "en" if re.search("expect:|until:", steps) else ("en", "ar", "he")[i % 3]
        values = kept.unpack(struct.unpack("<4I", there.read_bytes()))[1]
        settings = struct.pack("<4I", *kept.pack({**values, "look": i % kept.NTHEMES * kept.LEVELS + 8, "language": image.LANGUAGES.index(language)}))
    return simulate(d, name, 0, "back,wait:100," * (name in DARK) + "pieces,", settings)


# ---------- measuring ----------

def measure(im, plain, page=False):
    """first and last row with something on them, the largest empty band (its rows, and the first of them), and how much of all that is no ground.
    plain: without the style for measuring; then the ground of a row is what most of it shows. page: of a book, which has its shadow at one of the edges"""
    a = np.asarray(im).astype(int)[:, 6 * page:125 - 3 * page]  # behind that is the scroll bar
    ground = np.median(a, axis=1, keepdims=True) if plain else np.array([GROUND[0] >> 3, GROUND[1] >> 2, GROUND[2] >> 3]) * 255 // (31, 63, 31)
    on = (abs(a - ground) > FAINT).any(-1)
    ends = np.flatnonzero(np.diff(np.r_[0, on.any(1), 0]))
    there = [(y, end) for y, end in zip(ends[::2], ends[1::2]) if end - y > 2] or [(H, H)]  # a line by itself fills nothing
    bands = [(b - a, a) for a, b in zip([0] + [end for _, end in there], [y for y, _ in there] + [H])]
    return there[0][0], there[-1][1] - 1, *max(bands), on.mean()


# Books are read on paper, whatever the style is, and so are their lists
PAPER = ("book", "book-menu", "book-menu-end", "book-menu-end-all", "book-goto", "book-chapters", "book-marks", "book-marks-all", "book-marked-all", "book-text", "book-page-closed")

# Under the lists of programs, and under what is asked over a program, lie waves (style_waves()). A page with a picture of its own has nothing of them
WAVES = ("files", "files-list", "files-menu", "files-details", "files-delete", "files-store", "files-format", "library", "library-songs", "artists", "alarms", "alarm", "alarm-tunes", "radio-menu",
         "radio-list", "radio-station", "radio-area", "recorder-list", "recorder-delete", "book-delete", "photo-delete")
BARE = ("radio", "radio-finding", "clock", "stopwatch", "timer", "calendar", "steps", "steps-day", "steps-month", "steps-walk", "equalizer", "recorder-runs", "book", "book-menu", "book-chapters", "book-marks",
        "photos-grid", "photo", "video", "videos", "videos-all")


def wrong_ground(d, name):
    """what is wrong with the ground of this page, if anything: compared with the same one without artwork"""
    (with_it, a), (without, b) = simulate(d, name, -1), simulate(d, name, -1, NOART="1")
    if not with_it or not without:
        return f"{name}: {a if not with_it else b}"
    differ = (np.asarray(with_it) != np.asarray(without)).any(-1)
    if name in BARE:
        return f"{name}: waves where another picture is" if differ[84:].any() else ""
    edge = np.flatnonzero(differ[:, [0, 1, W - 2, W - 1]].any(1))  # there a list has nothing but its bar
    return f"{name}: no waves" if len(edge) < 20 else f"{name}: waves above the lower half" if edge[0] < 84 else ""


# In the place of the picture below a short list: a sentence of up to four lines
WORDS = ("own-now-closed", "own-weak-closed", "own-worn-closed", "own-wrong-closed")


def over_the_words(im):
    """Is anything below the list that is brighter than words are there?"""
    return (np.asarray(im)[88:].max(-1) > 200).any()


def buttons_in_words():
    """texts in the program like "M: options": the sign of the button is shorter, and is what one sees on it. Or what IN_WORDS need not name any more"""
    return {f"{f.name}: {text}" for f in sorted(SRC.rglob("*.[ch]")) for text in re.findall(r'"((?:M|M / VOL|VOL|Play|Next|Previous|Back): [^"]*)"', f.read_text())} ^ IN_WORDS


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("-o", type=Path, metavar="DIRECTORY")
    p.add_argument("--look", nargs="?", const=-1, type=int, metavar="THEME")
    p.add_argument("--pieces", action="store_true")
    p.add_argument("--keep", type=Path, metavar="DIRECTORY")
    p.add_argument("name", nargs="*")
    a = p.parse_args()
    names = [n for n in SCREENS if not a.name or any(w in n if w[-1:] != "$" else w[:-1] == n for w in a.name)]
    if a.pieces:
        a.look, names = 0, [n for n in names if n not in WHOLE]
    if a.o:
        a.o.mkdir(parents=True, exist_ok=True)
    bad = 0
    d = a.keep or RUNS / "from"
    if not (d / "blank.img").exists():
        d.mkdir(exist_ok=True)
        storages(d)
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        if a.look != -1:  # the last one is that for measuring
            list(pool.map(lambda w: choose(d, w, UP if a.look is None else DOWN * a.look), {SCREENS[n][0] for n in names} - {"none"}))
        for name, (im, out) in zip(names, pool.map(lambda n: pieces(d, n) if a.pieces else simulate(d, n, a.look), names)):
            if a.o and im:
                im.save(a.o / f"{name}.small.png")
                im.resize((W * 4, H * 4), Image.NEAREST).save(a.o / f"{name}.png")
            if not im or a.look is not None:
                bad += not im
                print(f"ok    {name}" if im else f"FAIL  {name}: {out}", flush=True)
                continue
            first, last, empty, at, much = measure(im, SETS[SCREENS[name][0]] == (None, None) or "cardout" in SCREENS[name][1] or name in PAPER, name in PAPER)
            most, why = (TO_COME[name], "not good yet") if name in TO_COME else ALLOWED.get(name, (MOST, ""))
            wrong = "" if name in FULL else "the ground is not flat" if much > .9 else f"more than {most}" if empty > most else "needs no exception any more" if why and empty <= MOST else ""
            if name in WORDS and over_the_words(im):
                wrong = "a picture is drawn over the words"
            bad += bool(wrong)
            print(f"{'FAIL ' if wrong else 'ok   '} {name:22} rows {first:3} to {last:3}, {empty:2} empty from {at:3} on" + f"{': ' * bool(wrong or why)}{wrong or why}", flush=True)
    if not a.name and a.look is None:
        words = buttons_in_words()
        bad += bool(words)
        print("FAIL  a button in words: " + "; ".join(sorted(words)) if words else "ok    buttons by their signs")
        with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
            for name, wrong in zip(WAVES + BARE, pool.map(lambda n: wrong_ground(d, n), WAVES + BARE)):
                bad += bool(wrong)
                print(f"FAIL  the ground of {wrong}" if wrong else f"ok    the ground of {name}", flush=True)
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
