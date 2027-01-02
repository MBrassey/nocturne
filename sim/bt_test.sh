#!/bin/bash
# Bluetooth scenarios on a small card made on the spot. bt_test.sh [seconds of random stress per run]
# Screens: 0 home, 1 music, 2 Bluetooth, 3 device, 4 recorder, 7 play on, 11 more, 100 now playing. States: 0 off, 2 idle, 3 searching,
# 4 connecting, 5 connected, 6 error.
cd "$(dirname "$0")" || exit 1
. ./checks.sh
python3 - "$D" <<'P'
import struct, sys
n = 22050 * 2 * 600  # ten minutes, mono
for f in "abc":
    open(f"{sys.argv[1]}/{f}.wav", "wb").write(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
P
truncate -s 200M "$D/card.img" && mkfs.fat -F 32 "$D/card.img" >/dev/null || exit 1
./sim "$D/card.img" put "$D/a.wav" /Music/Test/a.wav "$D/b.wav" /Music/Test/b.wav "$D/c.wav" /Music/Test/c.wav >/dev/null || exit 1
t() { check "$1" "$2" "wait:3500,$3"; }
SONG="play,wait:300,play,wait:300,play,wait:400,expect:screen=100"        # home > Music > folder > first song
ON="next,play,wait:4500,expect:bt=5,back,wait:200,prev"                   # Bluetooth on and connected, back to Music
BT="$ON,$SONG,expect:headphones"
P=BTPAIRED=1
t "connects by itself"           $P "next,play,wait:300,expect:screen=2,wait:4200,expect:bt=5,expect:sel=1"
t "connects by itself, busy"     "$P DRAW=80000" "next,wait:300,play,wait:9000,expect:screen=2,expect:bt=5"
for ms in 266 278 286; do # switched on, and they call before the module has said whom it knows; Play on their row, which has just come, is no second call
	t "they call at its start, $ms"  $P "next,play,wait:4500,m,wait:200,play,wait:500,expect:bt=0,play,wait:$ms,btcall,wait:75,play,wait:2500,expect:bt=5,expect:screen=2"
done
t "drop pauses at once"          $P "$BT,btaway:1,wait:200,expect:quiet,expect:bt=2,expect:away=1,expect:retry=1"
t "reconnect resumes"            $P "$BT,btdrop,wait:200,expect:quiet,wait:1000,expect:quiet,wait:3500,expect:bt=5,expect:away=0,expect:headphones"
t "two drops in a row"           $P "$BT,btdrop,wait:4500,expect:headphones,btdrop,wait:200,expect:quiet,wait:4500,expect:headphones"
t "drop while trying"            $P "$BT,btdrop,wait:2900,expect:bt=4,btaway:1,wait:300,btaway:0,wait:26000,expect:headphones"
t "drop while paused stays paused" $P "$BT,play,wait:300,expect:quiet,btdrop,wait:5000,expect:bt=5,expect:quiet,play,wait:300,expect:headphones"
t "headphones call back"         $P "$BT,btaway:1,wait:300,btaway:0,btcall,wait:1200,expect:headphones"
t "Play while reconnecting asks" $P "$BT,btaway:1,wait:300,play,wait:300,expect:screen=7,expect:quiet,back,wait:200,expect:screen=100,play,wait:200,play,wait:300,expect:screen=100,expect:quiet,expect:retry=1,btaway:0,wait:9000,expect:headphones"
t "choice closes when back"      $P "$BT,btaway:1,wait:300,btaway:0,play,wait:200,expect:screen=7,wait:9000,expect:screen=100,expect:headphones"
t "speaker on purpose"           $P "$BT,btaway:1,wait:300,play,wait:200,down,play,wait:500,expect:speaker,expect:away=0,expect:retry=0,wait:30000,expect:speaker,expect:bt=2"
t "speaker chosen during a try"  $P "$BT,btaway:1,wait:3000,expect:bt=4,play,wait:200,down,play,wait:1000,expect:speaker,btaway:0,wait:20000,expect:speaker"
t "never back: gives up and asks" $P "$BT,btaway:1,wait:575000,expect:away=1,expect:retry=0,expect:screen=7,expect:quiet,wait:62000,expect:bt=2,expect:dark,play,wait:200,play,wait:500,expect:retry=1,expect:screen=100,btaway:0,wait:30000,expect:headphones"
t "never back, then speaker"     $P "$BT,btaway:1,wait:575000,down,play,wait:500,expect:speaker"
t "never back, not playing"      $P "next,play,wait:4500,back,btaway:1,wait:300,expect:away=1,wait:575000,expect:away=3,expect:retry=0,volup,wait:300,expect:notext=Waiting,prev,${SONG%100}7,expect:quiet"
t "another song while away"      $P "$BT,btaway:1,wait:300,back,wait:200,down,play,wait:600,expect:quiet,expect:screen=100,btaway:0,wait:14000,expect:headphones" # the first try may still fail
t "next song while away"         $P "$BT,btaway:1,wait:300,next,wait:500,expect:quiet,btaway:0,wait:9000,expect:headphones"
t "drop while browsing"          $P "$BT,back,wait:200,back,wait:200,back,wait:200,expect:screen=0,btdrop,wait:300,expect:quiet,expect:screen=0,wait:4500,expect:headphones,expect:screen=0"
t "reconnect by hand"            $P "$BT,btaway:1,wait:4000,btaway:0,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,expect:screen=2,expect:sel=1,play,wait:6000,expect:bt=5,expect:headphones"
t "asked disconnect stays off"   $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,next,wait:200,expect:screen=3,play,wait:500,expect:quiet,expect:away=0,wait:20000,expect:bt=2,expect:quiet"
t "switched off stays off"       $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,m,wait:200,play,wait:500,expect:quiet,expect:bt=0,expect:away=0,wait:20000,expect:bt=0"
t "Next on the switch does nothing" $P "next,play,wait:4500,m,wait:200,expect:sel=0,next,wait:300,expect:bt=5,expect:screen=2,play,wait:500,expect:bt=0"
t "other device in one step"     BTPAIRED=2 "next,play,wait:1500,expect:bt=2,expect:sel=1,play,wait:3000,expect:bt=5,back,wait:200,prev,$SONG,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,down,play,wait:300,expect:quiet,wait:3000,expect:bt=5,expect:headphones"
t "Play on them: on to the song"  $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,expect:screen=2,expect:sel=1,play,wait:300,expect:screen=100,expect:headphones"
t "Play on them: on to the radio" $P "$ON,next,next,next,next,wait:150,expect:sel=4,play,wait:12000,fwd,wait:1000,expect:headphones,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,expect:sel=2,prev,wait:150,expect:sel=1,play,wait:300,expect:screen=2,play,wait:500,expect:screen=10,expect:headphones"
t "Play on them: a song to pick"  $P "next,play,wait:4500,expect:bt=5,play,wait:500,expect:screen=1,back,wait:300,expect:screen=0,expect:sel=0"
t "find while connected"         $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,down,play,wait:600,expect:bt=3,expect:quiet,wait:1500,play,wait:3500,expect:bt=5,expect:headphones"
t "find, then nothing chosen"    $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,down,play,wait:2000,expect:bt=3,back,wait:5000,expect:bt=5,expect:headphones"
t "first device"                 X=1 "next,play,wait:3500,expect:bt=3,expect:sel=1,play,wait:300,expect:bt=4,wait:2500,expect:bt=5"
t "connecting fails"             "BTPAIRED=1 BTFAIL=1" "next,play,wait:8000,expect:bt=2,expect:sel=1,expect:retry=0,play,wait:7000,expect:bt=2"
t "headset keys on home"         $P "$BT,back,wait:100,back,wait:100,back,wait:200,btkey:44,wait:300,expect:quiet,expect:screen=0,btkey:44,wait:300,expect:headphones,expect:screen=0,btkey:4b,wait:300,btkey:4c,wait:500,expect:screen=0,expect:bt=5,expect:headphones"
t "headset keys on Bluetooth"    $P "$BT,back,wait:100,back,wait:100,back,wait:200,next,play,wait:300,btkey:46,wait:300,expect:quiet,expect:screen=2,btkey:46,wait:300,expect:headphones,expect:screen=2,expect:bt=5"
t "headset keys in the dark"     $P "$BT,wait:62000,expect:dark,btkey:46,wait:300,expect:quiet,expect:dark,btkey:44,wait:300,expect:headphones,btkey:4b,wait:500,expect:headphones,expect:dark"
t "drop lights the screen"       $P "$BT,wait:62000,expect:dark,btdrop,wait:300,expect:light,wait:4500,expect:headphones"
t "pause key just before a drop" $P "$BT,btkey:46,btdrop,wait:400,expect:quiet,wait:5000,expect:bt=5"
t "pause key together with a drop" $P "$BT,btkeydrop,wait:400,expect:quiet,wait:1500,expect:quiet,wait:3500,expect:bt=5"
t "headset Play starts a song"   $P "$BT,back,wait:100,btkey:44,wait:200,btkey:44,wait:200,expect:headphones"
t "module restarts"              $P "$BT,btreset,wait:600,expect:quiet,expect:away=1,wait:5000,expect:bt=5,expect:headphones"
t "module falls silent"          $P "$BT,btmute:1,btdrop,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,next,wait:300,play,wait:9000,expect:quiet,btmute:0,wait:20000,expect:bt=2,play,wait:3000,expect:bt=5"
t "silent module, by hand again"  $P "$ON,wait:200,expect:sel=0,next,play,wait:300,next,wait:200,play,wait:1000,expect:bt=2,btmute:1,play,wait:15000,expect:bt=6,btmute:0,m,wait:100,m,wait:100,play,wait:6000,expect:bt=5"
t "a song, and no module at all" BTDEAD=1 "$SONG,back,wait:100,back,wait:100,back,wait:100,next,play,wait:7000,expect:bt=6,expect:speaker,gaps:0"
t "no module at all"             BTDEAD=1 "next,play,wait:7000,expect:bt=6,btmute:0,play,wait:2000"
t "recording while connected"    $P "$ON,down,down,$REC,wait:500,expect:screen=12,play,wait:3000,expect:screen=4,btdrop,wait:6000,expect:bt=5,back,wait:500,back,wait:500"
t "headset key during a recording" $P "$BT,back,wait:100,back,wait:100,back,wait:200,expect:screen=0,down,down,$REC,wait:900,expect:screen=12,play,wait:1500,expect:screen=4,btkey:44,wait:2000,expect:screen=4,expect:quiet,back,wait:1500,expect:screen=12,expect:quiet"
t "news of the loss is lost"     $P "$BT,btloss:100,btdrop,wait:300,btloss:0,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,next,wait:200,play,wait:3500,expect:quiet,expect:bt=2,play,wait:3000,expect:bt=5"
t "buttons only, no sound"      $P "$SONG,wait:500,back,wait:100,back,wait:100,back,wait:100,next,play,wait:4500,expect:bt=5,next,wait:300,play,wait:7000,expect:bt=2,btlink:2,wait:200,btlink:3,wait:5000,expect:bt=4,wait:16000,expect:bt=2"
t "called off as it came through" $P "$BT,btaway:1,wait:3000,expect:bt=4,play,wait:200,down,play,wait:100,btlink:0,wait:20,btlink:2,wait:20,btlink:1,wait:7000,expect:speaker,expect:bt=2,btlink:5,wait:500,expect:bt=4,expect:speaker"
t "disconnected, module restarts" $P "$BT,back,wait:100,back,wait:100,back,wait:100,next,play,wait:300,next,wait:200,play,wait:7000,expect:bt=2,btreset,wait:6000,expect:bt=2"
t "speaker chosen, module restarts" $P "$BT,btaway:1,wait:300,play,wait:200,down,play,wait:500,expect:speaker,btaway:0,wait:7000,btreset,wait:6000,expect:speaker"
# lost while a song or the radio played, and never back: whatever is played next has to ask where, too
LOST="back,wait:200,back,wait:200,back,wait:300,expect:screen=0,btaway:1,wait:700000,expect:away=1,expect:retry=0,expect:quiet,next,wait:300" # Next: the light
t "never back, then the radio"   $P "$BT,$LOST,expect:sel=0,next,wait:150,next,wait:150,next,wait:150,next,wait:150,expect:sel=4,play,wait:2500,expect:quiet,expect:screen=7"
t "never back, then a memo and the song" $P "$BT,$LOST,expect:sel=0,next,wait:150,next,wait:150,next,wait:150,expect:sel=3,$REC,wait:900,expect:screen=12,play,wait:1500,expect:screen=4,back,wait:900,expect:screen=12,back,wait:900,expect:screen=11,back,wait:300,expect:screen=0,expect:sel=2,play,wait:2500,expect:quiet,expect:screen=7"
t "radio, never back, then a song" $P "$ON,next,next,next,next,wait:150,expect:sel=4,play,wait:12000,fwd,wait:1000,expect:headphones,$LOST,expect:sel=2,prev,wait:150,prev,wait:150,expect:sel=0,play,wait:300,play,wait:300,play,wait:2500,expect:quiet,expect:screen=7"
for s in 1 2 3 4 5 6; do
	t "stress, seed $s" $P "$SONG,stress:${1:-1200}:$s,expect:bt=5"
done
finish
