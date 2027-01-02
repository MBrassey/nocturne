#!/bin/bash
# The sound must never run out while the interface works: every screen, folders of 185 and 3000 songs, settings and
# their file, Bluetooth on and off, a computer at the cable, during a 320 kbit/s, 48 kHz song, an uncompressed one, and FLAC, M4A, WMA, Ogg and APE songs, however much they need.
# gap_test.sh [random keys per run [exfat | fat32 | fat16]]   READS="6 7": ms per card read to try; NOISE=N: what the songs are made of; SEEDS="1 2": other random keys
cd "$(dirname "$0")" || exit 1
. ./checks.sh
export CARD=0
echo "NOISE=${NOISE:=$RANDOM}"
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.4:r=48000" -ac 2 -b:a 320k -ar 48000 "$D/long.mp3" || exit 1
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
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.4:r=44100" -ac 2 "$D/long.wav" || exit 1
truncate -s 300M "$D/wav.img" && mkfs.exfat "$D/wav.img" >/dev/null || exit 1
f=()
for i in $(seq -w 40); do f+=("$D/$([ "$i" -lt 3 ] && echo long.wav || echo short.mp3)" "/Music/Big folder/$i - A rather long song title number $i.$([ "$i" -lt 3 ] && echo wav || echo mp3)"); done
for a in "Big folder" "Album B" "Album C" "Album D" "Album E"; do f+=("$D/cover.bmp" "/Music/$a/cover.bmp"); done
for a in B C D E; do f+=("$D/short.mp3" "/Music/Album $a/one.mp3"); done
./sim "$D/wav.img" put "${f[@]}" "$D/memo.wav" /REC/MEMO0001.WAV >/dev/null || exit 1
# those that need the most of the card and of the processor: FLAC with 24 bits and 96 kHz, AAC with 320 kbit/s, Vorbis with 430
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.004:r=96000:c=white" -ac 2 -sample_fmt s32 -bits_per_raw_sample 24 "$D/long.flac" || exit 1
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.4:r=48000" -ac 2 -c:a aac -b:a 320k "$D/long.m4a" || exit 1
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.4:r=48000" -ac 2 -c:a wmav2 -b:a 320k "$D/long.wma" || exit 1
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=200:a=0.4:r=48000" -ac 2 -c:a libvorbis -q:a 10 "$D/long.ogg" || exit 1
# and one that leaves only a quarter of the processor's time to everything else: Monkey's Audio at the highest level
ffmpeg -v error -f lavfi -i "anoisesrc=seed=$NOISE:d=2:a=0.1:r=44100" -af atrim=end_sample=36864 -ac 2 "$D/part.wav" && python3 ape.py "$D/part.wav" "$D/long.ape" level=4000 per=36864 times=240 || exit 1
for k in flac m4a wma ogg ape; do
	truncate -s 400M "$D/$k.img" && mkfs.exfat "$D/$k.img" >/dev/null || exit 1
	f=()
	for i in $(seq -w 40); do f+=("$D/$([ "$i" -lt 3 ] && echo long.$k || echo short.mp3)" "/Music/Big folder/$i - A rather long song title number $i.$([ "$i" -lt 3 ] && echo $k || echo mp3)"); done
	for a in "Big folder" "Album B" "Album C" "Album D" "Album E"; do f+=("$D/cover.bmp" "/Music/$a/cover.bmp"); done
	for a in B C D E; do f+=("$D/short.mp3" "/Music/Album $a/one.mp3"); done
	./sim "$D/$k.img" put "${f[@]}" "$D/memo.wav" /REC/MEMO0001.WAV >/dev/null || exit 1
done
rep() { for ((i = 0; i < $1; i++)); do printf '%s' "$2"; done; }
w=wait:500,
start="wait:3500,play,${w}m,${w}m,${w}play,${w}play,wait:3000,play,wait:300,play,wait:2000," # M: the bar at the end, then the last folder
lists="back,${w}expect:screen=1,$(rep 200 down,wait:90,)$(rep 3 "back,${w}play,$w")back,$w$(rep 4 "m,$w")back,$w"
found="until:devices=1,$w" # the headphones: a player that has much to do sees them later
screens="$(rep 7 "next,$w")next,${w}play,${found}expect:screen=2,$(rep 2 "m,${w}expect:sel=0,play,wait:1000,expect:bt=0,play,until:devices=0,$found")play,wait:4000,expect:bt=5,back,$w" # Bluetooth on, off, connected
choose() { # every setting that asks and opens nothing, tile by tile
	for t in 0 1 2 3 4; do
		printf '%s' "expect:sel=$t,play,$w"
		for r in "${ROWS[@]}"; do
			[ "$(tile_of "$r")" = "$t" ] || continue
			case $r in style | own | card | copy | language | about | reset | leave) ;; *) printf '%s' "play,$w" ;; esac
			printf '%s' "down,$w"
		done
		printf '%s' "back,${w}next,$w"
	done
}
setup="expect:screen=0,down,$(rep 3 "${w}next,")${w}play,${w}expect:screen=6,$(choose)$(to style)play,${w}expect:screen=5,$(rep 5 "down,${w}play,$w")back,${w}expect:screen=6,back,${w}prev,$w$(to reset)play,${w}down,${w}play,${w}expect:text=Settings are reset,back,${w}back,wait:1000,"
# the song's options with "show in folder", fast scrolling, the recordings, and System with its question and both of its pages: the ring of This player turns, and USB recovery waits for a cable
own="wait:1000,m,${w}expect:screen=8,$(rep 6 "play,$w")down,$w$(rep 6 "play,$w")down,$w$(rep 4 "play,$w")down,$w$(rep 6 "play,$w")down,${w}down,$w$(rep 6 "play,$w")down,${w}down,${w}play,${w}expect:screen=1,$(rep 60 down,wait:90,)$(rep 60 m,wait:90,)back,$w$(rep 6 "next,$w")m,${w}back,${w}expect:screen=0,play,${w}expect:nent=6,expect:sel=4,next,${w}expect:sel=5,play,wait:1500,expect:nent=1,back,${w}back,${w}expect:screen=0,m,${w}next,${w}next,${w}play,${w}expect:screen=6,$(to reset)play,${w}expect:screen=9,play,${w}expect:screen=6,down,${w}play,$w$(rep 2 "down,$w")play,${w}expect:text=Plug it in$,wait:1000,back,${w}back,$w$(rep 2 "m,$w")play,wait:2000,expect:screen=12,$(rep 6 "m,$w")back,${w}back,${w}back,wait:1000,"
huge="wait:3500,play,${w}play,${w}play,wait:2500,back,${w}back,${w}down,${w}down,wait:3000,expect:sel=4,play,wait:2500,expect:screen=1,m,wait:2500,$(rep 400 m,wait:90,)$(rep 3 "wait:1000,down,")back,wait:1500,play,wait:2500,back,wait:1000,"
louder="$(rep 5 "$(rep 14 volup,wait:90,)$(rep 14 voldn,wait:90,)")" # held on the page of the song, where the volume is in the picture of the music
check "every screen" "" "$start$lists${screens}gaps:0"
check "settings" "" "$start$(rep 3 "back,$w")${setup}gaps:0"
check "settings, slow" "DRAW=14000 SECTOR=4000 WRITE=60000" "$start$(rep 3 "back,$w")${setup}gaps:0"
check "Next held on a new song" "" "${start}back,${w}down,${w}ladder:40,wait:800,ladder:837,wait:2000,gaps:0"
check "slow drawing" "DRAW=14000" "$start$lists${screens}gaps:0"
check "a computer that asks all the time" "USB=1 PC=1 ASK=1000" "$start$lists${screens}expect:answers>9000,gaps:0"
check "the same, slow drawing and card" "USB=1 PC=1 ASK=1000 DRAW=14000 SECTOR=4000 WRITE=60000" "$start$lists${screens}expect:answers>9000,gaps:0"
check "slow card" "SECTOR=4000 WRITE=60000" "$start$lists${screens}gaps:0"
case ${2:-exfat} in exfat) reads="6 10 15" ;; fat16) reads="6 10" ;; *) reads=6 ;; esac # a long scattered folder costs more on FAT
for ms in ${READS:-$reads}; do check "$ms ms a read" "SECTOR=${ms}000 WRITE=60000" "$start$lists${screens}gaps:0"; done
check "new screens" "" "$start${own}gaps:0"
check "new screens, slow card" "SECTOR=4000 WRITE=60000" "$start${own}gaps:0"
C=huge
check "3000 songs" "" "${huge}gaps:0"
check "3000 songs, slow card" "SECTOR=4000" "${huge}gaps:0"
check "3000 songs, slow drawing" "DRAW=14000" "${huge}gaps:0"
C=wav
check "uncompressed" "" "$start$lists${screens}gaps:0"
check "uncompressed, slow drawing" "DRAW=14000" "$start$lists${screens}gaps:0"
check "uncompressed, settings" "" "$start$(rep 3 "back,$w")${setup}gaps:0"
for C in flac m4a wma ogg ape; do
	E='' all="$start$lists${screens}gaps:0" some="$start$(rep 3 "back,$w")${setup}gaps:0"
	if [ $C = ape ]; then # the screens come later then
		E="DECODE=20500 " all=${all//$w/wait:1500,} some=${some//$w/wait:1500,}
	else
		check "$C, slow drawing" "DRAW=14000" "$all"
	fi
	check "$C" "$E" "$all"
	check "$C, slow card" "${E}SECTOR=4000 WRITE=60000" "$all"
	check "$C, settings" "$E" "$some"
	check "$C, louder and softer" "$E" "$start${louder}gaps:0"
done
# one that needs more than the processor can do at its usual speed, and the same share of the highest one
E="DECODE=41000 "
check "$C, heavier" "$E" "$all"
check "$C, heavier, slow card" "${E}SECTOR=4000 WRITE=60000" "$all"
check "$C, heavier, settings" "$E" "$some"
check "$C, heavier, louder and softer" "$E" "$start${louder}gaps:0"
# and any song that is heavy from one moment to the next, as where music begins after silence, and light again
C=wav
for us in 28000 34000 47000; do
	jumps="$(rep 6 "decode:$us,wait:700,down,wait:300,down,wait:900,decode:2000,wait:4300,")gaps:0"
	check "heavy at times, $us us" "" "$start$jumps"
	check "the same, in a list" "" "${start}back,$w$jumps"
	check "the same, on Home" "" "$start$(rep 3 "back,$w")next,$w$jumps"
	check "the same, slow drawing" "DRAW=14000" "$start$jumps"
done
# A new card gets its file for the settings while a song plays, and FatFs writes a new file in seven places. WMA with full packets: ffmpeg leaves half of each empty
ffmpeg -v error -i "$D/long.wma" -c copy -packet_size 3520 "$D/full.wma" || exit 1
for n in 8 64; do
	for f in long.mp3 long.m4a full.wma long.ogg; do
		C=new-$n-$f
		truncate -s $((n * 36))M "$D/$C.img" && mkfs.fat -F 32 -s $n "$D/$C.img" >/dev/null && ./sim "$D/$C.img" put "$D/$f" "/Music/one.${f#*.}" >/dev/null || exit 1
		check "a new card, clusters of $((n / 2)) KB, ${f#*.}" "DRAW=14000 SECTOR=4000 WRITE=60000" "wait:3500,$(rep 2 "play,$w")play,wait:3000,expect:playing=1,$(rep 3 back,wait:900,)wait:4500,expect:screen=0,gaps:0"
	done
done
C=card
for s in ${SEEDS:-1 2 3}; do check "random keys, seed $s" "SEED=$s KEYS=2,3,4,5,6,6,5,3,4,8,9,2,4,4,4" "${start}rand:${1:-600},wait:1000,gaps:0"; done
finish
