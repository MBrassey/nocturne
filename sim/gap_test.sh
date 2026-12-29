#!/bin/bash
# The sound must never run out while the interface works: every screen, folders of 185 and 3000 songs, settings and
# their file, Bluetooth on and off, during a 320 kbit/s, 48 kHz song.
# gap_test.sh [random keys per run [exfat | fat32 | fat16]]   READS="6 7": ms per card read to try
cd "$(dirname "$0")" || exit 1
export ASAN_OPTIONS=detect_leaks=0 CARD=0
D=$(mktemp -d) && trap 'rm -rf "$D"' EXIT
ffmpeg -v error -f lavfi -i "anoisesrc=d=200:a=0.4:r=48000" -ac 2 -b:a 320k -ar 48000 "$D/long.mp3" || exit 1
ffmpeg -v error -f lavfi -i "color=red:s=96x96" -frames:v 1 -pix_fmt bgr24 "$D/cover.bmp" || exit 1
head -c 1600000 "$D/long.mp3" >"$D/short.mp3"
truncate -s 700M "$D/card.img" && case ${2:-exfat} in exfat) mkfs.exfat "$D/card.img" ;; *) mkfs.fat -F "${2#fat}" "$D/card.img" ;; esac >/dev/null || exit 1
f=()
for i in $(seq -w 185); do f+=("$D/$([ "$i" -lt 3 ] && echo long || echo short).mp3" "/Music/Big folder/$i - A rather long song title number $i.mp3"); done
for a in "Big folder" "Album B" "Album C" "Album D" "Album E"; do f+=("$D/cover.bmp" "/Music/$a/cover.bmp"); done
for a in B C D E; do f+=("$D/long.mp3" "/Music/Album $a/one.mp3"); done
ffmpeg -v error -f lavfi -i "sine=d=5:r=24000" -ac 1 "$D/memo.wav" || exit 1
f+=("$D/memo.wav" /REC/MEMO0001.WAV)
./sim "$D/card.img" put "${f[@]}" >/dev/null || exit 1
truncate -s 200M "$D/huge.img" && mkfs.exfat "$D/huge.img" >/dev/null || exit 1
f=("$D/long.mp3" "/Music/Album B/one.mp3") # the huge folder comes into sight only while the song plays
for a in C D E; do f+=("$D/cover.bmp" "/Music/Album $a/one.mp3"); done
for i in $(seq -w 3000); do f+=("$D/cover.bmp" "/Music/Huge folder/$i - A rather long song title number $i.mp3"); done
./sim "$D/huge.img" put "${f[@]}" >/dev/null || exit 1
rep() { for ((i = 0; i < $1; i++)); do printf '%s' "$2"; done; }
w=wait:500,
start="wait:3500,play,${w}m,${w}play,${w}play,wait:3000,play,wait:300,play,wait:2000,"
lists="back,${w}expect:screen=1,$(rep 200 down,wait:90,)$(rep 3 "back,${w}play,$w")back,$w$(rep 4 "m,$w")back,$w"
screens="$(rep 7 "next,$w")next,${w}play,wait:2500,expect:screen=2,$(rep 2 "m,${w}expect:sel=0,play,wait:1000,expect:bt=0,play,wait:2500,")play,wait:4000,expect:bt=5,back,$w" # Bluetooth on, off, connected
setup="expect:screen=0,down,${w}next,${w}next,${w}play,${w}expect:screen=5,$(rep 5 "down,${w}play,$w")back,${w}next,${w}play,${w}expect:screen=6,$(rep 6 "play,${w}down,$w")back,wait:1000,"
# the song's options with "show in folder", fast scrolling, the recordings, the questions at the end of the settings
own="wait:1000,m,${w}expect:screen=8,$(rep 6 "play,$w")down,$w$(rep 6 "play,$w")down,$w$(rep 4 "play,$w")down,${w}play,${w}expect:screen=1,$(rep 60 down,wait:90,)$(rep 60 m,wait:90,)back,$w$(rep 6 "next,$w")m,${w}back,${w}expect:screen=0,play,${w}expect:nent=6,expect:sel=4,next,${w}expect:sel=5,play,wait:1500,expect:nent=1,back,${w}back,${w}expect:screen=0,m,${w}next,${w}next,${w}play,${w}expect:screen=6,m,${w}m,${w}play,${w}expect:screen=9,back,${w}m,${w}play,${w}expect:screen=9,play,${w}expect:screen=6,back,wait:1000,"
huge="wait:3500,play,${w}play,${w}play,wait:2500,back,${w}back,${w}down,${w}down,wait:3000,expect:sel=4,play,wait:2500,expect:screen=1,m,wait:2500,$(rep 400 m,wait:90,)$(rep 3 "wait:1000,down,")back,wait:1500,play,wait:2500,back,wait:1000,"
bad=0
C=card
t() { # name, variables, steps
	cp --reflink=auto "$D/$C.img" "$D/run.img"
	if out=$(env $2 timeout 300 ./sim "$D/run.img" "$3" 2>&1); then
		printf 'ok    %-26s %s\n' "$1" "$(tail -1 <<<"$out")"
	else
		printf 'FAIL  %s\n%s\n' "$1" "$(tail -4 <<<"$out")"
		bad=1
	fi
}
t "every screen" "" "$start$lists${screens}gaps:0"
t "settings" "" "$start$(rep 3 "back,$w")${setup}gaps:0"
t "settings, slow" "DRAW=14000 SECTOR=4000 WRITE=60000" "$start$(rep 3 "back,$w")${setup}gaps:0"
t "Next held on a new song" "" "${start}back,${w}down,${w}ladder:40,wait:800,ladder:837,wait:2000,gaps:0"
t "slow drawing" "DRAW=14000" "$start$lists${screens}gaps:0"
t "slow card" "SECTOR=4000 WRITE=60000" "$start$lists${screens}gaps:0"
case ${2:-exfat} in exfat) reads="6 10 15" ;; fat16) reads="6 10" ;; *) reads=6 ;; esac # a long scattered folder costs more on FAT
for ms in ${READS:-$reads}; do t "$ms ms a read" "SECTOR=${ms}000 WRITE=60000" "$start$lists${screens}gaps:0"; done
t "new screens" "" "$start${own}gaps:0"
t "new screens, slow card" "SECTOR=4000 WRITE=60000" "$start${own}gaps:0"
C=huge
t "3000 songs" "" "${huge}gaps:0"
t "3000 songs, slow card" "SECTOR=4000" "${huge}gaps:0"
t "3000 songs, slow drawing" "DRAW=14000" "${huge}gaps:0"
C=card
for s in 1 2 3; do t "random keys, seed $s" "SEED=$s KEYS=2,3,4,5,6,6,5,3,4,8,9,2,4,4,4" "${start}rand:${1:-600},wait:1000,gaps:0"; done
exit $bad
