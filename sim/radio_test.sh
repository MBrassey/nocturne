#!/bin/bash
# The radio, on the model of its chip (os/host/rda5807.h): its screen, its keys, and what it has to share the player with.
# Stations: 88.3 (WAVE 88), 91.5, 101.9 (NIGHT FM), 107.1; ladder:700 = headphones in, their cable is the antenna.
# Its list and the search through the band are tried by stations_test.py, recordings by tape_test.py.
cd "$(dirname "$0")" || exit 1
. ./checks.sh
export REDRAW=1 BTPAIRED=1
python3 - "$D" <<'P'
import struct, sys
n = 22050 * 2 * 600
for f in "ab":
    open(f"{sys.argv[1]}/{f}.wav", "wb").write(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
P
truncate -s 200M "$D/card.img" && mkfs.fat -F 32 "$D/card.img" >/dev/null || exit 1
ffmpeg -v error -f lavfi -i "anoisesrc=seed=1:d=60:a=.1:r=44100" -ac 2 -b:a 128k "$D/1.mp3" -y "$D/2.flac" || exit 1
./sim "$D/card.img" put "$D/a.wav" /Music/Test/a.wav "$D/b.wav" /Music/Test/b.wav "$D/1.mp3" /Music/Two/1.mp3 "$D/2.flac" /Music/Two/2.flac >/dev/null || exit 1
t() { WANT=done: check "$1" "" "wait:3500,$2"; }
n() { for ((i = 0; i < $1; i++)); do printf '%s,wait:120,' "$2"; done; }
TILE="$(n 4 next)expect:sel=4,"
OPEN="${TILE}play,wait:300,expect:screen=10,"
FIRST="ladder:700,${OPEN}wait:4000,expect:khz=88300,expect:air=3,expect:wired,"
SONG="play,wait:300,play,wait:300,play,wait:400,expect:screen=100,"
HOME="back,wait:300,expect:screen=0,"

# A piece of the text that comes while the player draws is missed until it is sent again: with bad luck all of it takes 18 s.
t "the first time it looks for a station" "ladder:700,${OPEN}wait:300,expect:text=Searching\$,expect:notext=Menu,wait:3700,expect:khz=88300,expect:text=Menu\$,wait:8000,forget,wait:12000,expect:notext=Menu,expect:text=WAVE 88\$,expect:text=Jazz at night"
t "next, next, previous" "${FIRST}next,wait:3000,expect:khz=91500,next,wait:6500,expect:khz=101900,prev,wait:6500,expect:khz=91500"
t "one without a name says how it comes in" "${FIRST}next,wait:3500,expect:khz=91500,expect:text=Weak signal\$,expect:notext=91.5 MHz,prev,wait:6500,expect:khz=88300,prev,wait:9000,expect:khz=107100,wait:20000,forget,wait:1000,expect:text=Good signal\$,expect:notext=107.1 MHz"
t "around the end of the scale" "${FIRST}prev,wait:9000,expect:khz=107100,next,wait:9000,expect:khz=88300"
t "held keys turn the dial" "${FIRST}fwd,wait:100,fwd,wait:100,fwd,wait:300,expect:khz=88600,rwd,wait:300,expect:khz=88500"
t "the dial turns while paused" "${FIRST}play,wait:300,fwd,wait:200,expect:khz=88400,fwd,wait:200,expect:khz=88500,expect:air=0,expect:quiet,play,wait:2500,expect:khz=88500,expect:wired,play,wait:200,fwd,wait:200,${HOME}play,wait:2500,expect:khz=88600"
t "in the dark a key is heard first, then the light comes" "${FIRST}wait:33000,expect:dark,play,wait:900,expect:hush<40,expect:lit<180,expect:air=0,wait:33000,expect:dark,play,wait:900,expect:lit<180,wait:2500,expect:wired,expect:khz=88300"
t "volume" "${FIRST}volup,wait:200,expect:text=13\$,voldn,wait:200,expect:text=12\$,expect:khz=88300"
t "M is the menu, VOL the list" "${FIRST}m,wait:300,expect:screen=12,expect:text=Signal,back,wait:300,expect:screen=10,down,wait:300,expect:screen=12,expect:text=No stations yet\$,expect:notext=headphones,expect:text=Find them all\$,back,wait:300,expect:screen=10,expect:khz=88300,expect:air=3"
NOVOL="wait:3500,${FIRST}m,wait:200,expect:text=13\$,down,wait:200,expect:text=12\$,expect:khz=88300,expect:screen=10,"
WANT=done: check "without volume buttons they are those" NOVOL=1 "${NOVOL%,}"
WANT=done: check "..but not while it is paused" NOVOL=1 "${NOVOL}play,wait:300,expect:text=Menu,m,wait:300,expect:text=Signal,back,wait:200,down,wait:300,expect:text=No stations yet,back,wait:200,play,wait:2500,m,wait:200,expect:text=13\$"
t "pause and on again" "${FIRST}play,wait:300,expect:air=0,play,wait:2500,expect:air=3,expect:khz=88300"
t "a search that is broken off: back to the station" "${FIRST}next,wait:500,expect:air=4,play,wait:300,expect:khz=88300,play,wait:2500,expect:khz=88300,expect:wired,next,wait:500,expect:air=4,power,wait:300,m,wait:200,play,wait:2500,expect:khz=88300,expect:wired"
t "the first search, broken off: once more" "ladder:700,${OPEN}wait:900,expect:air=4,play,wait:300,expect:text=No station\$,expect:text=Find one\$,play,wait:4000,expect:khz=88300,expect:wired"
t "next while it is paused" "${FIRST}play,wait:300,next,wait:4000,expect:khz=91500,expect:wired,play,wait:300,prev,wait:4000,expect:khz=88300,expect:air=3"
t "next at once after the dial" "${FIRST}fwd,rwd,next,wait:4000,expect:khz=91500,fwd,wait:200,fwd,next,wait:7000,expect:khz=101900"
t "back closes a paused one" "${FIRST}play,wait:300,$HOME""expect:sel=4,expect:text=Choose a song"
t "it plays on under other screens" "${FIRST}wait:6000,$HOME""expect:sel=2,expect:air=3,expect:text=WAVE 88\$,play,wait:300,expect:screen=10,$HOME""next,wait:200,next,wait:200,play,wait:300,expect:screen=10,$HOME""back,wait:300,expect:screen=10"
t "without headphones" "${OPEN}wait:12000,expect:air=3,expect:text=Plug in headphones\$,expect:text=as the antenna\$,expect:quiet,ladder:700,wait:4000,expect:khz=88300"
t "on the speaker by hand" "${OPEN}wait:12000,expect:quiet,fwd,wait:1000,expect:khz=87600,expect:speaker"
t "the amplifier rests while it is paused" "${OPEN}wait:12000,fwd,wait:1000,expect:speaker,expect:amp=1,play,wait:3000,expect:air=0,expect:amp=0,play,wait:2500,expect:amp=1,expect:speaker"
t "headphones pulled out: silence" "${FIRST}ladder:837,wait:500,expect:air=0,expect:quiet,expect:text=Plug in headphones,wait:3000,expect:quiet,play,wait:2500,expect:speaker"
t "headphones put in: on in them" "${OPEN}wait:12000,fwd,wait:1000,expect:speaker,ladder:700,wait:1000,expect:air=3"
t "a song ends it" "${FIRST}$HOME""prev,wait:150,prev,wait:150,$SONG""expect:air=0,wait:2000,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,expect:air=0"
t "it ends a song, which goes on after it" "$SONG""wait:3000,back,wait:200,back,wait:200,back,wait:300,next,wait:120,next,wait:120,next,wait:120,next,wait:120,play,wait:500,expect:screen=10,wait:13000,expect:air=3,play,wait:300,back,wait:300,expect:sel=2,expect:text=Continue your song,play,wait:700,expect:screen=100,expect:speaker,gaps:0"
t "a recording ends it, its list does not" "${FIRST}$HOME""next,wait:200,expect:sel=3,$REC,wait:1500,expect:screen=12,expect:air=3,play,wait:2000,expect:screen=4,expect:air=0,back,wait:1500,expect:screen=12,expect:air=0,back,wait:300,expect:screen=11,back,wait:300,expect:screen=0,expect:air=0"
t "power menu and back" "${FIRST}power,wait:300,expect:air=0,m,wait:200,play,wait:2500,expect:screen=10,expect:air=3,expect:khz=88300"
WANT='POWER OFF' check "switched off with the radio on" "" "wait:3500,${FIRST}power,wait:300,play,wait:5000"
WANT='POWER OFF' check "the sleep timer ends it" "" "wait:3500,${FIRST}${HOME}prev,wait:150,prev,wait:150,$(n 5 next)play,wait:300,$(to sleep)play,wait:1000000"
t "a restart while it plays: its chip is switched off" "${FIRST}reset,wait:3500,expect:air=0"
t "the station is remembered" "${FIRST}next,wait:3000,next,wait:6500,expect:khz=101900,wait:4000,play,wait:200,$HOME""play,wait:2500,expect:khz=101900,expect:air=3"
t "the chip stops answering for a while" "${FIRST}fm:gone,wait:1500,fm:back,wait:4000,expect:air=3,expect:khz=88300"
t "it stops answering during a search" "${FIRST}next,wait:200,fm:gone,wait:600,fm:back,wait:6000,expect:air=3,expect:khz=88300"
t "and during the first search" "${OPEN}wait:2500,fm:gone,wait:600,fm:back,wait:12000,expect:air=3,expect:text=Plug in headphones,expect:quiet,ladder:700,wait:4000,expect:khz=88300"
t "no such chip" "fm:gone,${OPEN}wait:5000,expect:air=5,expect:text=No answer\$,expect:text=Try again\$,$HOME""expect:sel=4,expect:air=0"
t "it is there after all" "ladder:700,fm:gone,${OPEN}wait:5000,expect:air=5,play,wait:5000,expect:air=5,fm:back,play,wait:5000,expect:air=3,expect:khz=88300,expect:wired"
t "it forgets everything for a moment" "${FIRST}fm:dip,wait:4000,expect:air=3,expect:khz=88300,expect:wired"
t "a station that fades" "${FIRST}fm:fading,wait:60000,expect:khz=88300,expect:air=3,expect:screen=10"
t "Home meanwhile, a search from the headphones" "ladder:700,next,wait:150,play,wait:4500,expect:bt=5,back,wait:300,$(n 3 next)play,wait:4300,expect:khz=88300,back,wait:300,btkey:4b,wait:3500,expect:khz=91500,btkey:4b,wait:3000,expect:text=Searching,wait:6000,expect:text=NIGHT FM,expect:khz=101900"
t "in the dark" "${FIRST}wait:70000,expect:dark,next,wait:3000,expect:khz=91500"
t "another text" "${FIRST}wait:9000,fm:text,wait:20000,expect:text=Another song now"
t "off and on quickly" "${FIRST}$(n 9 play)wait:3000,expect:air=0,play,wait:50,back,wait:50,play,wait:50,back,wait:3000"
t "card in and out" "${FIRST}cardout,wait:4000,expect:screen=10,expect:air=3,cardin,wait:4000,expect:screen=10,expect:air=3"
BT="next,wait:150,play,wait:4500,expect:bt=5,back,wait:300,"
OPENBT="${BT}$(n 3 next)expect:sel=4,play,wait:300,expect:screen=10,"
t "in Bluetooth headphones" "ladder:700,${OPENBT}wait:4000,expect:khz=88300,expect:headphones"
t "Bluetooth, and a cable put in as the antenna" "${OPENBT}wait:12000,expect:text=Plug in headphones,expect:quiet,ladder:700,wait:4000,expect:khz=88300,expect:headphones,ladder:837,wait:1000,expect:text=Plug in headphones,expect:headphones"
t "a key on the headphones" "ladder:700,${OPENBT}wait:4000,btkey:46,wait:500,expect:air=0,expect:quiet,btkey:46,wait:3000,expect:headphones,btkey:4b,wait:3000,expect:khz=91500,back,wait:300,btkey:4b,wait:6500,expect:khz=101900"
t "connection lost and back" "ladder:700,${OPENBT}wait:4000,btdrop,wait:300,expect:air=0,expect:quiet,wait:20000,expect:bt=5,expect:headphones"
# What it needs is read when it is opened, and lies where a song has its decoder; sim.c looks whether it is there. TWO: an MP3, a FLAC
TWO="play,wait:300,next,wait:200,play,wait:300," LATER="back,wait:200,back,wait:200,back,wait:300,$TILE"
# and after the radio they play on without a gap. Before it there may be one if a page takes so long: the wallpaper comes back after Music.
AGAIN="play,wait:300,${HOME}expect:sel=2,expect:text=Continue your song,gaps:new,play,wait:900,expect:screen=100,expect:wired,wait:3000,expect:wired,gaps:0,"
NOT="play,wait:500,expect:screen=0,expect:sel=4,expect:air=0,expect:text=Can't open: try again,wait:3000,expect:quiet,"
UNREAD="expect:text=Can't open: try again,wait:3000,expect:screen=1,expect:quiet,"
part() { WANT=done: check "$1" "$2" "wait:3500,ladder:700,${3%,}"; }
NOSCREEN="NOPROGRAM=$((10 + $(entry radio)))" # only that program cannot be read
for slow in 1000 60000 150000; do
	part "songs with other decoders before and after it, $((slow / 1000)) ms a page" SYSREAD=$slow "${TWO}play,wait:2500,expect:wired,${LATER}play,wait:6000,expect:air=3,${AGAIN}next,wait:3000,expect:screen=100,expect:wired,${HOME}expect:sel=2,$(n 2 next)expect:sel=4,play,wait:6000,expect:air=3,$AGAIN"
done
part "the recorder before it" "" "next,wait:120,next,wait:120,next,wait:120,$REC,wait:1500,expect:screen=12,play,wait:2000,expect:screen=4,back,wait:1500,expect:text=Memo 1\$,back,wait:300,back,wait:300,next,wait:120,play,wait:6000,expect:air=3,expect:khz=88300"
part "it cannot be read, and then it can" NOPART=RADIO "${TILE}${NOT}${NOT}set:NOPART=,play,wait:6000,expect:screen=10,expect:air=3,expect:khz=88300"
part "it cannot be read: songs play" NOPART=RADIO "${TILE}${NOT}$(n 4 prev)${TWO}play,wait:3000,expect:screen=100,expect:wired,next,wait:3000,expect:wired,gaps:0"
part "its screen cannot be read: songs play" $NOSCREEN "${TILE}${NOT}$(n 4 prev)${TWO}play,wait:3000,expect:screen=100,expect:wired,next,wait:3000,expect:wired,gaps:0"
part "nothing has to be read twice while it is on" "" "${TILE}play,wait:6000,expect:air=3,set:NOPART=RADIO,${HOME}play,wait:500,expect:screen=10,expect:air=3,play,wait:300,expect:air=0,m,wait:300,back,wait:300,play,wait:3000,expect:air=3,next,wait:3500,expect:khz=91500"
part "..and it plays on if its screen cannot be read" "" "${TILE}play,wait:6000,expect:air=3,${HOME}set:$NOSCREEN,play,wait:500,expect:screen=0,expect:text=Can't open: try again,expect:air=3,wait:3000,set:NOPROGRAM=,play,wait:500,expect:screen=10,expect:air=3,expect:khz=88300"
# Its screens are three parts of a program. One that cannot be read ends them, the radio goes on, and they can be opened again.
# 0-1: only the first one to be read from now on.
GONE="expect:screen=0,expect:text=Can't open: try again,wait:5000,expect:air=3,play,wait:500,expect:screen=10,expect:khz=88300,m,wait:300,expect:screen=12,"
part "a part of it cannot be read: its own screen" "" "${TILE}set:NOPART=0-1,play,wait:500,${GONE}expect:text=Signal"
part "..the menu" "" "${TILE}play,wait:6000,set:NOPART=0-1,m,wait:300,${GONE}expect:text=Signal"
part "..and its own screen when a recording begins" "" "${TILE}play,wait:6000,m,wait:300,down,wait:200,set:NOPART=0-1,play,wait:900,${GONE}expect:text=Stop\$"
for nth in 2 3 4 5 6 7; do
	part "..number $nth on a long way" "" "${TILE}play,wait:6000,set:NOPART=$nth-$nth,m,wait:300,play,wait:3000,back,wait:900,back,wait:600,m,wait:300,prev,wait:300,m,wait:300,m,wait:200,play,wait:900,back,wait:300,down,wait:200,down,wait:200,play,wait:4000,play,wait:900,back,wait:900,back,wait:900"
done
part "a song after it whose decoder cannot be read, and then it can" "" "${TILE}play,wait:6000,expect:air=3,set:NOPART=MP3,${HOME}$(n 2 prev)${TWO}play,wait:200,${UNREAD}set:NOPART=,play,wait:3000,expect:screen=100,expect:wired,back,wait:200,back,wait:200,back,wait:300,$(n 4 next)play,wait:6000,expect:air=3"
WANT='POWER OFF' check "switched off with another decoder in its place" "" "wait:3500,ladder:700,${TILE}play,wait:6000,expect:air=3,${HOME}$(n 2 prev)${TWO}play,wait:3000,expect:wired,power,wait:300,play,wait:5000"
# A song whose decoder cannot be read says so, and no other one is tried instead. But music that plays goes on with what it can.
part "nothing can be read, as when started over USB: it says so" "NOPART=1 NOPROGRAM=1" "${TILE}${NOT}$(n 4 prev)play,wait:300,play,wait:300,play,wait:200,${UNREAD}play,wait:200,${UNREAD}back,wait:200,next,wait:200,play,wait:300,play,wait:200,${UNREAD}gaps:0"
part "one among others: it says so and goes on with the next" "" "${SONG}next,wait:3000,expect:wired,set:NOPART=MP3,next,wait:200,expect:text=Can't open: try again,wait:3000,expect:screen=100,expect:wired,expect:text=2\$"
t "lost: on the speaker instead" "${OPENBT}wait:12000,fwd,wait:1000,expect:headphones,btaway:1,wait:500,expect:quiet,play,wait:300,expect:screen=7,expect:text=The radio waits,down,wait:200,play,wait:3000,expect:screen=10,expect:speaker"
finish
