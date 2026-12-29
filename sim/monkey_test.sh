#!/bin/bash
# Random keys and events on cards of every kind. Checks that the highlight stays in the list and in sight, that parts
# drawn one by one add up to a full redraw, and that no sound starts unasked. monkey_test.sh [first seed [keys per run]]
cd "$(dirname "$0")" || exit 1
export ASAN_OPTIONS=detect_leaks=0 REDRAW=1 EVENTS=1
D=$(mktemp -d) && trap 'rm -rf "${D:?}"' EXIT
C=${CARDS:-$D} # CARDS=directory keeps the cards for the next time
[ -f "$C/many.img" ] || python3 - "$C" <<'P' || exit 1
import struct, subprocess, sys
D = sys.argv[1]
def wav(name, secs):
    n = int(22050 * secs) * 2
    open(f"{D}/{name}", "wb").write(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
def bmp(name, w, h, keep=1.0):
    px = bytes((x * 5 + y * 3 + c * 70) & 255 for y in range(h) for x in range(w) for c in range(3))
    open(f"{D}/{name}", "wb").write(b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + len(px), 0, 54, 40, w, h, 1, 24, 0, len(px), 0, 0, 0, 0) + px[:int(len(px) * keep)])
wav("s.wav", 1); wav("l.wav", 40)
bmp("cover.bmp", 96, 96); bmp("cut.bmp", 96, 96, .5); bmp("wall.bmp", 128, 160); bmp("cutwall.bmp", 128, 160, .6)
open(f"{D}/bad.wav", "wb").write(b"nothing" * 99)
open(f"{D}/theme.txt", "w").write("title = Küche & Wohnzimmer überall\naccent = #ff8800\naccent2 = #00ff88\ntext = red\nfoo\n= #112233\nbackground = #fff\npanel = #102030\n")
long = "Très longue chanson d'été à écouter très tard 日本語 "
def card(name, files):
    img = f"{D}/{name}.img"
    subprocess.run(["truncate", "-s", "200M", img], check=True)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", "1", img], check=True, stdout=subprocess.DEVNULL)
    a = [x for f, p in files for x in (f"{D}/{f}", p)]
    for i in range(0, len(a), 400):
        subprocess.run(["./sim", img, "put", *a[i:i + 400]], check=True, stdout=subprocess.DEVNULL)
card("empty", [])
card("few", [("l.wav", "/Song.wav"), ("cutwall.bmp", "/Style/wallpaper.bmp"), ("cutwall.bmp", "/Style/boot.bmp")])
card("one", [("l.wav", "/Music/Only one/Ünïcödé — song.wav"), ("cover.bmp", "/Music/Only one/cover.bmp")])
card("many", [("s.wav", f"/Music/Big/{i} {long}{i}.wav") for i in range(1, 640)]
     + [("s.wav", f"/Music/Long/{i:02} {long * 3}{'x' * 60}.wav") for i in range(40)]
     + [(["l.wav", "s.wav", "bad.wav"][i % 3], f"/Music/Folder {k} {long[:k * 9]}/Track {i}.wav") for k in range(5) for i in range(k * 3 + 1)]
     + [("s.wav", "/Music/Deep/A/B/C/song.wav"), ("cover.bmp", "/Music/Deep/cover.bmp"), ("cut.bmp", "/Music/Big/cover.bmp"), ("s.wav", "/Music/loose 1.wav"), ("s.wav", "/Music/loose 2.wav"),
        ("s.wav", "/REC/MEMO0001.WAV"), ("wall.bmp", "/Style/wallpaper.bmp"), ("theme.txt", "/Style/theme.txt")])
P
run() { # name, card, environment
	cp --reflink=auto "$C/$2.img" "$D/$1.img"
	o=$(env BAD="$D/$1.ppm" $3 timeout 110 ./sim "$D/$1.img" "wait:3500,rand:$N,wait:3000,expect:light" 2>&1)
	r=$?
	if [ $r = 0 ] || grep -qE '\[(POWER OFF|REBOOT)' <<<"$(tail -1 <<<"$o")" && [ $r != 124 ]; then echo "ok    $1  $(tail -1 <<<"$o")"; else echo "FAIL  $1  $(tail -1 <<<"$o")"; [ -n "$KEEP" ] && cp "$D/$1".*ppm "$KEEP"; fi
	rm -f "$D/$1.img"
}
s=${1:-1} N=${2:-600}
MENUS=KEYS=4,4,4,3,3,3,4,6,6,6,5,8,1,2,4,3
n=0
for card in empty few one many; do
	n=$((n + 1))
	for ((i = s; i < s + 3; i++)); do
		run "$card-$i" $card "SEED=$i BTPAIRED=$((i % 3))"
		run "$card-menus-$i" $card "SEED=$i BTPAIRED=1 $MENUS"
		run "many-for-$card-$i" many "SEED=$((i * 100 + n)) CARD=0 $MENUS"
	done &
done > >(tee "$D/out")
wait
! grep -q FAIL "$D/out"
