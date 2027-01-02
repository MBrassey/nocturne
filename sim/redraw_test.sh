#!/bin/bash
# Only what changed is drawn. After any keys, at any speed, the screen must look like a full redraw. redraw_test.sh [first seed [keys per run]]
cd "$(dirname "$0")" || exit 1
make -s sim || exit 1
export ASAN_OPTIONS=detect_leaks=0 CARD=0 REDRAW=1 WAYS=1
D=$(mktemp -d) && trap 'rm -rf "$D"' EXIT
ffmpeg -v error -f lavfi -i "sine=d=60:r=44100" -b:a 128k "$D/s.mp3" && ffmpeg -v error -f lavfi -i "color=red:s=96x96" -frames:v 1 -pix_fmt bgr24 "$D/c.bmp" || exit 1
truncate -s 200M "$D/card.img" && mkfs.fat -F 32 "$D/card.img" >/dev/null || exit 1
f=()
for a in A "Album with a long name" C D E F G; do for i in 1 2 3 4 5 6 7 8 9; do f+=("$D/s.mp3" "/Music/$a/$i - A song title that does not fit $i.mp3"); done; done
f+=("$D/c.bmp" /Music/A/cover.bmp "$D/c.bmp" /Music/D/cover.bmp)
./sim "$D/card.img" put "${f[@]}" >/dev/null || exit 1
run() { # name, environment, steps
	cp --reflink=auto "$D/card.img" "$D/$1.img"
	if o=$(env BAD="$D/$1.ppm" $2 ./sim "$D/$1.img" "$3" 2>&1) || grep -qE '\[(POWER OFF|REBOOT|USB)' <<<"$(tail -1 <<<"$o")"; then echo "ok    $1  $(tail -1 <<<"$o")"; else echo "FAIL  $1  $(tail -1 <<<"$o")"; [ -n "$KEEP" ] && cp "$D/$1".*ppm "$KEEP"; fi
	rm -f "$D/$1.img"
}
set_="wait:3500,m,wait:500,next,wait:500,play,wait:1500,"
{
run quick-down "" "${set_}down,wait:5,down,wait:2500" &
run quick-up "" "${set_}down,wait:500,down,wait:500,down,wait:500,m,wait:5,m,wait:2500" &
run volume-in-slide "" "${set_}down,wait:5,volup,wait:4000" &
walk() { printf 'down,wait:2600,%.0s' 1 2 3 4 5 6 7; printf 'm,wait:2600,%.0s' 1 2 3 4 5 6 7; } # through a list and back: what is said below it, and the picture there
{
for n in 0 1 2 3 4 5; do run "bluetooth-$n" "BTPAIRED=$n" "wait:3500,next,wait:500,play,wait:12000,$(walk)wait:100"; done
run device BTPAIRED=1 "wait:3500,next,wait:500,play,wait:6000,next,wait:2600,expect:screen=3,$(walk)wait:100"
} &
{
to=
for n in 1 2 3 4 5; do
	run "settings-$n" "" "wait:3500,$(printf 'next,wait:120,%.0s' 1 2 3 4 5)play,wait:400,${to}play,wait:2600,expect:screen=6,$(walk)wait:100"
	to+=next,wait:120,
done
} &
s=${1:-1}
for k in 0 1 2 3 4 5 6 7; do
	for n in 0 8 16 24; do run "random-$((s + k + n))" "SEED=$((s + k + n)) $([ $((k % 4)) != 0 ] && echo KEYS=4,4,4,3,3,3,4,6,5,8,1,2)" "wait:3500,rand:${2:-4000},wait:3000"; done &
done
wait
} | sort | tee "$D/out"
! grep -q FAIL "$D/out"
