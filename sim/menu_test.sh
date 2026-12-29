#!/bin/bash
# Opens every screen and chooses every entry, with and without music. menu_test.sh [directory for pictures]
# Screens: 0 home, 1 music, 2 Bluetooth, 3 device, 4 recorder, 5 style, 6 settings, 8 this song, 9 are you sure, 100 now playing.
cd "$(dirname "$0")" || exit 1
export ASAN_OPTIONS=detect_leaks=0 REDRAW=1 BTPAIRED=1
D=$(mktemp -d) && trap 'rm -rf "${D:?}"' EXIT
P=${1:-$D}
python3 - "$D" <<'P'
import struct, sys
n = 22050 * 2 * 600  # ten minutes, mono
for f in "abc":
    open(f"{sys.argv[1]}/{f}.wav", "wb").write(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
P
truncate -s 200M "$D/card.img" && mkfs.fat -F 32 "$D/card.img" >/dev/null || exit 1
./sim "$D/card.img" put "$D/a.wav" /Music/Test/a.wav "$D/b.wav" /Music/Test/b.wav "$D/c.wav" /Music/Test/c.wav >/dev/null || exit 1
bad=0
t() { # name, steps
	cp --reflink=auto "$D/card.img" "$D/run.img"
	if out=$(timeout 120 ./sim "$D/run.img" "wait:3500,$2" 2>&1); then
		printf 'ok    %-28s %s\n' "$1" "$(grep -o '[0-9]* checks' <<<"$out")"
	else
		printf 'FAIL  %s\n%s\n' "$1" "$(tail -4 <<<"$out")"
		bad=1
	fi
}
W=wait:1300
down() { for ((i = 0; i < $1; i++)); do printf 'down,wait:120,'; done; }
SONG="play,wait:300,play,wait:300,play,wait:400,expect:screen=100"
for with in silent playing; do
	if [ $with = playing ]; then G="$SONG,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,"; Q="gaps:0,expect:speaker"; else G=; Q=expect:quiet; fi
	tile() { # home, entry $1 highlighted
		echo -n "$G"
		for ((i = 0; i < $1; i++)); do echo -n "next,wait:120,"; done
	}
	for n in 0 1 2 3 4 5 6; do t "$with: home tile $n" "$(tile $n)expect:sel=$n,play,$W,shot:$P/$with-tile$n.ppm,back,wait:500"; done
	SET="$(tile 5)play,wait:300,expect:screen=6"
	for n in 0 1 2 3 4 5 6 7 8 9; do t "$with: setting $n" "$SET,$(down $n)expect:sel=$n,$W,play,$W,expect:screen=6,expect:sel=$n,shot:$P/$with-set$n.ppm,play,$W,play,$W,expect:screen=6,back,wait:300,expect:screen=0,$Q"; done
	for n in 10 11; do t "$with: setting $n asks first" "$SET,$(down $n)expect:sel=$n,play,$W,expect:screen=9,expect:sel=0,shot:$P/$with-set$n.ppm,play,$W,expect:screen=6,expect:sel=$n,back,wait:300,expect:screen=0,$Q"; done
	t "$with: every style" "$(tile 4)play,wait:300,expect:screen=5,play,$W,down,play,$W,down,play,$W,shot:$P/$with-style.ppm,expect:screen=5,back,wait:300,expect:screen=0,$Q"
	t "$with: power menu, cancel" "${G}power,$W,shot:$P/$with-power.ppm,down,wait:200,play,$W,expect:screen=0,$Q"
	t "$with: power menu, Back" "${G}power,$W,back,$W,expect:screen=0,$Q"
	t "$with: power menu closes itself" "${G}power,wait:33000,expect:screen=0,$Q"
	BT="$(tile 1)play,wait:4500,expect:screen=2,expect:bt=5,expect:sel=1"
	t "$with: disconnect, connect" "$BT,play,$W,expect:screen=3,shot:$P/$with-dev.ppm,play,$W,expect:bt=2,expect:screen=2,expect:quiet,play,wait:4500,expect:bt=5"
	t "$with: device menu, back" "$BT,play,$W,back,$W,expect:screen=2,expect:bt=5,next,$W,expect:screen=3,prev,$W,expect:screen=2,expect:bt=5"
	t "$with: forget" "$BT,play,$W,down,wait:200,shot:$P/$with-forget.ppm,play,$W,expect:screen=2,expect:bt=2,expect:quiet,shot:$P/$with-forgot.ppm"
	t "$with: find devices" "$BT,down,wait:200,play,wait:3000,shot:$P/$with-find.ppm,wait:15000,expect:screen=2"
	t "$with: Bluetooth off, on" "$BT,m,wait:200,expect:sel=0,play,$W,expect:bt=0,shot:$P/$with-btoff.ppm,play,wait:4500,expect:bt=5"
done
S="$SONG,m,$W,expect:screen=8"
for n in 0 1 2; do t "this song: entry $n" "$S,$(down $n)expect:sel=$n,play,$W,expect:screen=8,shot:$P/song$n.ppm,play,$W,back,wait:300,expect:screen=100,gaps:0,expect:speaker"; done
t "this song: show in folder" "$S,$(down 3)play,$W,expect:screen=1,shot:$P/song3.ppm,play,$W,expect:screen=100,gaps:0,expect:speaker"
t "song: pause, next, prev, volume" "$SONG,play,$W,expect:quiet,play,$W,expect:speaker,next,$W,expect:speaker,prev,$W,expect:speaker,volup,$W,voldn,$W,shot:$P/song.ppm,expect:screen=100"
t "record, mark, pause, save, listen" "next,next,next,next,wait:200,prev,wait:200,expect:sel=3,play,$W,expect:screen=4,play,$W,m,wait:400,shot:$P/rec1.ppm,play,$W,shot:$P/rec2.ppm,play,$W,back,$W,shot:$P/rec3.ppm,play,$W,shot:$P/rec4.ppm,back,$W,back,$W,back,$W,expect:screen=0"
ON="next,play,wait:4500,expect:bt=5,back,wait:200,prev,$SONG,expect:headphones"
t "power menu on headphones" "$ON,power,$W,down,play,$W,expect:headphones,expect:bt=5,gaps:0"
t "headphones lost under power menu" "$ON,power,$W,btaway:1,wait:300,down,play,$W,expect:quiet,wait:3000,expect:quiet"
t "phones pulled under power menu" "ladder:660,$SONG,power,$W,ladder:837,wait:500,down,play,$W,expect:quiet,wait:3000,expect:quiet,play,$W,expect:speaker"
t "device menu follows a loss" "next,play,wait:4500,expect:bt=5,play,$W,btaway:1,wait:3000,expect:screen=3"
t "paused stays paused" "$SONG,play,$W,power,$W,down,play,$W,expect:quiet"
exit $bad
